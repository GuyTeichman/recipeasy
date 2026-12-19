"""REST endpoints for import jobs: capture from a URL, a file or typed text, review the draft, save or discard.

Every route is a plain `def`, so FastAPI runs it in its threadpool: a URL import blocks for up to the fetcher's
30 s without holding up the event loop, and at most `MAX_URL_IMPORTS` run at once (more get 429 rather than
tying up threads). Capture writes the original first, then inserts the job in a short transaction, so no
database lock is held during a fetch; a failed insert deletes the file again, and the start-up sweep removes one
left by a crash in between.
"""

import copy
import logging
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from recipeasy import imports
from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.errors import CONFLICT, NOT_FOUND, ErrorMessage
from recipeasy.api.recipes import RecipeIn, RecipeOut, TagKind
from recipeasy.domain import draft as draft_schema
from recipeasy.domain import ingredient_matching, schema_org, step_inputs, text_recipe
from recipeasy.domain.catalogue import ItemSize, RegionKey
from recipeasy.domain.errors import InvalidFieldError, NotFoundError
from recipeasy.domain.html_text import page_heading, page_text
from recipeasy.domain.ingredient_matching import CatalogueEntry, IngredientIndex
from recipeasy.fetcher import FetchedPage, FetchError
from recipeasy.repositories import catalogue as catalogue_repo
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories.imports import ImportJob

router = APIRouter(prefix='/api/imports', tags=['imports'])
log = logging.getLogger(__name__)

MAX_URL_IMPORTS = 4
NO_RECIPE_DATA = (
    'the page has no schema.org Recipe data, and no ingredient list could be found in its text; '
    'fill the recipe in by hand beside the original'
)
NO_RECIPE_TEXT = 'no ingredient list could be found in the text; fill the recipe in by hand beside the original'
NO_RECIPE_TEXT_READ = 'the text could not be read into a draft; fill the recipe in by hand beside the original'
NO_RECIPE_DATA_READ = (
    "the page's schema.org Recipe data could not be read; fill the recipe in by hand beside the original"
)
# The readable text of a page, as the review shows it beside the form; past this it is cut.
MAX_TEXT_SHOWN = 500_000
MAX_URL_CHARS = 2048
# Room for the multipart boundaries and part headers around the file itself.
_MULTIPART_OVERHEAD = 64 * 1024
# Typed text is at most 100 000 characters, each at most 6 bytes of JSON (a \uXXXX escape).
_MAX_TEXT_BODY = 6 * imports.MAX_TEXT_CHARS + _MULTIPART_OVERHEAD
# A stored draft is at most 1 MiB of JSON; escapes and whitespace in the request may make it a few times that.
_MAX_DRAFT_BODY = 4 * draft_schema.MAX_DRAFT_CHARS

_TOO_MANY = {429: {'model': ErrorMessage, 'description': f'{MAX_URL_IMPORTS} URL imports are already running'}}
_TOO_LARGE = {413: {'model': ErrorMessage, 'description': 'More bytes than the limit for its kind'}}
_UNSUPPORTED = {415: {'model': ErrorMessage, 'description': 'Not a PDF, JPEG, PNG or WebP file'}}
_BINARY = {'schema': {'type': 'string', 'format': 'binary'}}
_SERVED = {
    200: {
        'description': 'The original: a page or typed text as plain text, a PDF or an image as its own type',
        'content': {
            'text/plain': {'schema': {'type': 'string'}},
            'application/pdf': _BINARY,
            'image/jpeg': _BINARY,
            'image/png': _BINARY,
            'image/webp': _BINARY,
        },
    }
}

SourceKind = Literal['url', 'file', 'text']
Level = Literal['high', 'medium', 'low']
LinePart = Literal['quantity', 'unit', 'item_size', 'name', 'prep_note', 'optional', 'ingredient']
StepPart = Literal['text', 'duration_s', 'temperature', 'temperature_unit']
RecipePart = Literal[
    'title', 'description', 'yield_quantity', 'yield_unit', 'yield_label', 'servings_low', 'servings_high',
    'work_time_s', 'total_time_s', 'complexity', 'tin_size', 'source', 'notes', 'region',
]  # fmt: skip

_Text = Annotated[str | None, Field(max_length=draft_schema.MAX_TEXT)]
_Name = Annotated[str | None, Field(max_length=draft_schema.MAX_NAME)]
_Number = Annotated[float | None, Field(ge=0, allow_inf_nan=False)]
_Whole = Annotated[int | None, Field(ge=0)]


# ---- the draft, version 1 (domain/draft.py is the authority; these describe it for the API) ----


class DraftCandidate(BaseModel):
    """A catalogue ingredient offered for a line's name that matched none, with how alike the names are."""

    model_config = ConfigDict(extra='forbid')

    ingredient_id: str
    score: float = Field(ge=0, le=1, allow_inf_nan=False, description='0 to 1; a suggestion, never a match')


class DraftLine(BaseModel):
    """An ingredient line of a draft: the line as written, and what was read from it (any part may be unset)."""

    model_config = ConfigDict(extra='forbid')

    text: str = Field(max_length=draft_schema.MAX_LINE_LENGTH, description='The line as written')
    status: Literal['parsed', 'unparsed'] = Field(
        default='parsed', description='`unparsed`: kept only as its text, to fix by hand'
    )
    group_label: _Name = None
    quantity_text: _Name = None
    quantity: _Number = None
    unit: _Name = None
    item_size: ItemSize | None = None
    name: _Name = Field(default=None, description='The ingredient as named in the source')
    ingredient_id: str | None = Field(
        default=None,
        description='The catalogue ingredient it matched; null if none. How sure the match is: `confidence.ingredient`',
    )
    candidates: list[DraftCandidate] = Field(
        default_factory=list,
        max_length=draft_schema.MAX_CANDIDATES,
        description='Ingredients to offer when the name matched none (several alike, or only similar), best first',
    )
    new_ingredient_name: _Name = Field(
        default=None, description='The name proposed for a new ingredient when none matched; never created by itself'
    )
    sub_recipe_id: str | None = None
    optional: bool = False
    prep_note: _Text = None
    confidence: dict[LinePart, Level] = Field(default_factory=dict, description='A part with no entry is high')


class DraftSuggestedInput(BaseModel):
    """A line a step's text seems to use (#46): one line, or two or more to choose between, by index in `lines`."""

    model_config = ConfigDict(extra='forbid')

    lines: list[Annotated[int, Field(ge=0)]] = Field(
        min_length=1,
        max_length=draft_schema.MAX_CHOICES,
        description="Indexes into the draft's `lines`; two or more when the text could mean any one of them",
    )
    mention: str = Field(max_length=draft_schema.MAX_NAME, description='The words of the step that named it')
    portion: Literal['½', '⅓', '⅔', '¼', '¾'] | None = Field(
        default=None, description='A fraction of the line the text says it uses ("half the butter"); null: the whole'
    )
    confidence: Level = Field(default='high', description='`low` for a choice between lines')


class DraftStep(BaseModel):
    """A step of a draft."""

    model_config = ConfigDict(extra='forbid')

    text: str = Field(max_length=draft_schema.MAX_TEXT)
    duration_s: _Whole = None
    temperature: Annotated[float | None, Field(allow_inf_nan=False)] = None
    temperature_unit: Literal['C', 'F'] | None = None
    confidence: dict[StepPart, Level] = Field(default_factory=dict, description='A part with no entry is high')
    suggested_inputs: list[DraftSuggestedInput] = Field(
        default_factory=list,
        max_length=draft_schema.MAX_SUGGESTIONS,
        description='Lines the text seems to use, for the cook to confirm; none is an input until confirmed',
    )


class DraftTag(BaseModel):
    """A manual tag a draft proposes."""

    model_config = ConfigDict(extra='forbid')

    name: str = Field(max_length=draft_schema.MAX_NAME)
    kind: TagKind


class Draft(BaseModel):
    """An import's draft (version 1): a recipe as `RecipeIn` has it, but looser; every field may be empty.

    At most 500 lines, 200 steps and 50 tags; every string is stored cleaned of control characters and bidi
    overrides. Nothing is checked against the catalogue until the reviewed recipe is saved.
    """

    model_config = ConfigDict(extra='forbid')

    title: _Name = None
    description: _Text = None
    yield_quantity: _Number = None
    yield_unit: _Name = None
    yield_label: _Name = None
    servings_low: _Whole = None
    servings_high: _Whole = None
    work_time_s: _Whole = None
    total_time_s: _Whole = None
    complexity: _Whole = None
    tin_size: _Name = None
    source: _Text = None
    notes: _Text = None
    region: RegionKey | None = None
    image_url: Annotated[
        str | None, Field(max_length=draft_schema.MAX_URL, pattern=r'^[Hh][Tt][Tt][Pp][Ss]?://[^\s<>"]+$')
    ] = Field(default=None, description="The source's picture, an http(s) address kept as text; never fetched")
    region_inferred: bool = Field(default=False, description='Whether `region` was inferred rather than chosen')
    region_clues: list[Annotated[str, Field(max_length=draft_schema.MAX_NAME)]] = Field(
        default_factory=list, max_length=draft_schema.MAX_CLUES, description='What the region was inferred from'
    )
    tags: list[DraftTag] = Field(default_factory=list, max_length=draft_schema.MAX_TAGS)
    lines: list[DraftLine] = Field(default_factory=list, max_length=draft_schema.MAX_LINES)
    steps: list[DraftStep] = Field(default_factory=list, max_length=draft_schema.MAX_STEPS)
    confidence: dict[RecipePart, Level] = Field(default_factory=dict, description='A field with no entry is high')


# ---- responses ----


class DuplicateOut(BaseModel):
    """Another import of the same original bytes or the same final URL."""

    id: str
    status: Literal['review', 'saved']
    recipe_id: str | None


class ImportJobOut(BaseModel):
    """An import job: where it came from, its original, and its draft (or the raw output that failed validation)."""

    id: str
    status: Literal['review', 'saved']
    source_kind: SourceKind
    source_url: str | None = Field(description='The URL as the cook entered it')
    final_url: str | None = Field(description='The URL the page was fetched from, after redirects')
    original_name: str | None = Field(description="The uploaded file's name, as display text only")
    original_url: str = Field(description='Where to GET the stored original')
    media_type: str = Field(description='The type of the original, read from its content')
    charset: str | None = Field(description="A fetched page's declared charset")
    size_bytes: int = Field(description='Of the stored original (a photo is stored re-encoded)')
    sha256: str = Field(description='Of the original as received')
    draft_version: int | None
    draft: Draft | None = Field(description='Null when there is none yet, or it is shown as `draft_raw`')
    draft_raw: str | None = Field(description='Extractor output that failed validation, or a draft this version '
                                  'cannot read, to fix by hand')  # fmt: skip
    draft_problem: str | None = Field(
        description='Why there is no draft, in plain words: `draft_raw` failed validation, or the original held '
        'nothing to read (a page without schema.org Recipe data)'
    )
    recipe_id: str | None = Field(description='The recipe it was saved as')
    created_at: str
    updated_at: str
    duplicates: list[DuplicateOut] = Field(description='Other imports of the same original or the same final URL')

    @classmethod
    def from_domain(cls, job: ImportJob) -> 'ImportJobOut':
        """Describe a stored job, giving its original's URL rather than its stored path."""
        return cls(
            id=job.id,
            status=job.status,
            source_kind=job.source_kind,
            source_url=job.source_url,
            final_url=job.final_url,
            original_name=job.original_name,
            original_url=f'/api/imports/{job.id}/original',
            media_type=job.media_type,
            charset=job.charset,
            size_bytes=job.size_bytes,
            sha256=job.sha256,
            draft_version=job.draft_version,
            draft=Draft.model_validate(job.draft) if job.draft is not None else None,
            draft_raw=job.draft_raw,
            draft_problem=job.draft_problem,
            recipe_id=job.recipe_id,
            created_at=job.created_at,
            updated_at=job.updated_at,
            duplicates=[DuplicateOut(id=d.id, status=d.status, recipe_id=d.recipe_id) for d in job.duplicates],
        )


class ImportSummaryOut(BaseModel):
    """A job in review, as the list shows it."""

    id: str
    source_kind: SourceKind
    title: str | None = Field(description="The draft's title, else the file name, else the site's host name")
    created_at: str
    duplicates: int = Field(description='How many other imports, saved ones too, have the same original or final URL')


# ---- requests ----


class UrlImportIn(BaseModel):
    """A web page to import."""

    model_config = ConfigDict(extra='forbid')

    url: str = Field(min_length=1, max_length=MAX_URL_CHARS, description='A public http(s) address')


class TextImportIn(BaseModel):
    """Typed or pasted text to import."""

    model_config = ConfigDict(extra='forbid')

    text: str = Field(max_length=imports.MAX_TEXT_CHARS)


ImportFile = Annotated[
    UploadFile,
    File(description='A PDF (at most 20 MiB), or a JPEG, PNG or WebP photo (at most 10 MiB); HTML is never uploaded'),
]


# ---- capture ----


@router.post(
    '/url',
    dependencies=[Owner],
    status_code=201,
    responses=_TOO_MANY,
    max_body_size=MAX_URL_CHARS * 6 + _MULTIPART_OVERHEAD,
)
def create_import_from_url(request: Request, conn: Connection, data_dir: DataDir, body: UrlImportIn) -> ImportJobOut:
    """Fetch a public web page and store it as a new import's original.

    Only the page itself is fetched (see the fetcher's rules: public addresses, ports 80 and 443, at most 5
    redirects, 5 MiB, 30 s); nothing it links to is. 422 at `url` with the reason if it is refused or fails, with
    no job and no file left behind; 429 while 4 URL imports are already running.
    """
    slots = request.app.state.url_imports
    if not slots.acquire(blocking=False):
        raise HTTPException(429, f'{MAX_URL_IMPORTS} URL imports are already running; try again when one finishes')
    # The slot is held through extraction too, which is the costly part after the fetch.
    try:
        return _import_url(request, conn, data_dir, body)
    finally:
        slots.release()


def _import_url(request: Request, conn: Connection, data_dir: DataDir, body: UrlImportIn) -> ImportJobOut:
    try:
        page = request.app.state.fetch_page(body.url)
    except FetchError as exc:
        raise InvalidFieldError(('url',), str(exc)) from exc
    if len(page.url) > MAX_URL_CHARS:
        raise InvalidFieldError(('url',), f'the page redirected to an address over {MAX_URL_CHARS} characters long')
    try:
        original = imports.prepare_page(page.body, page.media_type, page.charset)
    except imports.OriginalError as exc:
        raise InvalidFieldError(('url',), str(exc)) from exc
    job_id = _store(conn, data_dir, original, source_kind='url', source_url=body.url, final_url=page.url)
    _extract_page(conn, job_id, page)
    return ImportJobOut.from_domain(imports_repo.get_job(conn, job_id))


@router.post(
    '/file',
    dependencies=[Owner],
    status_code=201,
    responses=_TOO_LARGE | _UNSUPPORTED,
    # Refuses a larger body from its Content-Length, or while it streams in, before it is stored anywhere.
    max_body_size=imports.MAX_UPLOAD_BYTES + _MULTIPART_OVERHEAD,
)
def create_import_from_file(conn: Connection, data_dir: DataDir, file: ImportFile) -> ImportJobOut:
    """Store an uploaded PDF or photo as a new import's original.

    The type is read from the content, never the file name, which is kept as display text only. A PDF is stored
    as uploaded and never opened; a photo is stored upright, at most 4096 px, with its metadata stripped. 413 if
    too large, 415 if not a PDF, JPEG, PNG or WebP file, 422 if empty.
    """
    data = file.file.read(imports.MAX_UPLOAD_BYTES + 1)
    try:
        original = imports.prepare_upload(data)
    except imports.EmptyOriginalError as exc:
        raise InvalidFieldError(('file',), str(exc)) from exc
    name = imports.display_name(file.filename)
    job_id = _store(conn, data_dir, original, source_kind='file', original_name=name)
    return ImportJobOut.from_domain(imports_repo.get_job(conn, job_id))


@router.post('/text', dependencies=[Owner], status_code=201, max_body_size=_MAX_TEXT_BODY)
def create_import_from_text(conn: Connection, data_dir: DataDir, body: TextImportIn) -> ImportJobOut:
    """Store typed or pasted text (at most 100 000 characters) as a new import's original, and draft it. 422 if blank.

    The draft is read from the text's headings and ingredient lines (#173), every field marked unsure; with no
    ingredient list in the text there is no draft, and `draft_problem` says so.
    """
    try:
        original = imports.prepare_text(body.text)
    except imports.OriginalError as exc:
        raise InvalidFieldError(('text',), str(exc)) from exc
    job_id = _store(conn, data_dir, original, source_kind='text')
    _extract_text(conn, job_id, body.text, title=None, source=None, no_draft=NO_RECIPE_TEXT)
    return ImportJobOut.from_domain(imports_repo.get_job(conn, job_id))


def _store(conn: Connection, data_dir: DataDir, original: imports.PreparedOriginal, **source: str | None) -> str:
    """Write the original, then insert its job and return its id; the file is deleted again if the insert fails."""
    stored = imports.save(data_dir, original)
    try:
        job_id = imports_repo.create_job(
            conn,
            original_path=stored,
            media_type=original.media_type,
            charset=original.charset,
            size_bytes=len(original.data),
            sha256=original.sha256,
            **source,
        )
    except BaseException:
        imports.remove(data_dir, stored)  # the database never pointed at it: no orphan
        raise
    # Never the content, the file name or the URL (whose query may carry a token): only what identifies the job.
    log.info('import %s: %s, %d bytes, %s', job_id, source['source_kind'], len(original.data), original.media_type)
    return job_id


def _extract_page(conn: Connection, job_id: str, page: FetchedPage) -> None:
    """Draft the page's schema.org Recipe data into the job, else its readable text (#41, #173); else record why.

    A page with neither keeps no draft, for model extraction (#45) or the cook to fill in by hand. The extractors
    are pure and bounded; should one still fail, the job keeps no draft rather than the capture failing.
    """
    try:
        draft = schema_org.page_draft(page.body, page.charset, page.url)
    except Exception:  # noqa: BLE001 - untrusted input; the stored original is still worth reviewing by hand
        log.exception('import %s: reading the schema.org data failed', job_id)
        imports_repo.attach_problem(conn, job_id, NO_RECIPE_DATA_READ)
        return
    if draft is None:
        log.info('import %s: no schema.org Recipe data; reading its text', job_id)
        try:
            document = schema_org.decode_page(page.body, page.charset)
            text, title = page_text(document), page_heading(document)
        except Exception:  # noqa: BLE001 - untrusted input; the stored original is still worth reviewing by hand
            log.exception('import %s: reading the page text failed', job_id)
            imports_repo.attach_problem(conn, job_id, NO_RECIPE_TEXT_READ)
            return
        _extract_text(conn, job_id, text, title=title, source=page.url, no_draft=NO_RECIPE_DATA)
        return
    log.info('import %s: schema.org Recipe with %d lines, %d steps', job_id, len(draft['lines']), len(draft['steps']))
    _attach_draft(conn, job_id, draft)


def _extract_text(
    conn: Connection, job_id: str, text: str, *, title: str | None, source: str | None, no_draft: str
) -> None:
    """Draft plain text into the job (#173): typed text, or a page's readable text; without one, record `no_draft`."""
    try:
        found = text_recipe.text_draft(text, title=title, source=source)
        draft = None if found.draft is None else draft_schema.validate_draft(found.draft)
    except Exception:  # noqa: BLE001 - untrusted input; the stored original is still worth reviewing by hand
        log.exception('import %s: reading the text failed', job_id)
        imports_repo.attach_problem(conn, job_id, NO_RECIPE_TEXT_READ)
        return
    if draft is None:
        log.info('import %s: no ingredient list in the text', job_id)
        imports_repo.attach_problem(conn, job_id, no_draft)
        return
    log.info('import %s: text with %d lines, %d steps', job_id, len(draft['lines']), len(draft['steps']))
    _attach_draft(conn, job_id, draft)


def _attach_draft(conn: Connection, job_id: str, draft: dict) -> None:
    """Match the draft's lines to the catalogue (#43), suggest its steps' inputs (#46), and store it on the job."""
    try:
        catalogue = catalogue_repo.catalogue_entries(conn)
    except Exception:  # noqa: BLE001 - reading the catalogue may never cost the cook the draft
        log.exception('import %s: reading the catalogue failed', job_id)
        catalogue = []
    draft = _match_ingredients(job_id, draft, catalogue)
    imports_repo.attach_extraction(conn, job_id, _suggest_step_inputs(job_id, draft, catalogue))


def _match_ingredients(job_id: str, draft: dict, catalogue: list[CatalogueEntry]) -> dict:
    """The draft with its lines matched to the catalogue as it is now (#43); unmatched if matching fails.

    The matched draft must still pass validation (matching adds to every line, and a draft near 1 MiB could go
    over): one that does not is dropped for the unmatched one, so matching can never cost the cook the draft.
    """
    try:
        matched = ingredient_matching.match_draft(copy.deepcopy(draft), IngredientIndex(catalogue))
        draft_schema.validate_draft(matched)
    except Exception:  # noqa: BLE001 - the draft is still worth reviewing, its names matched by hand
        log.exception('import %s: matching ingredients failed', job_id)
        return draft
    return matched


def _suggest_step_inputs(job_id: str, draft: dict, catalogue: list[CatalogueEntry]) -> dict:
    """The draft with each step's suggested inputs (#46); without any if suggesting fails or overfills it.

    Like matching, suggesting may never cost the cook the draft: the steps are then left as plain text.
    """
    try:
        suggested = step_inputs.suggest_step_inputs(copy.deepcopy(draft), catalogue)
        draft_schema.validate_draft(suggested)
    except Exception:  # noqa: BLE001 - plain-text steps, linked by hand, are still a full review
        log.exception('import %s: suggesting step inputs failed', job_id)
        return draft
    return suggested


# ---- review ----


@router.get('', dependencies=[Owner])
def list_imports(conn: Connection) -> list[ImportSummaryOut]:
    """List the imports in review, newest first."""
    return [
        ImportSummaryOut(
            id=job.id,
            source_kind=job.source_kind,
            title=job.title,
            created_at=job.created_at,
            duplicates=job.duplicates,
        )
        for job in imports_repo.list_jobs(conn)
    ]


@router.get('/{job_id}', dependencies=[Owner], responses=NOT_FOUND)
def get_import(conn: Connection, job_id: str) -> ImportJobOut:
    """Read one import, with its draft and any other imports of the same original or final URL."""
    return ImportJobOut.from_domain(imports_repo.get_job(conn, job_id))


@router.get('/{job_id}/original', dependencies=[Owner], response_class=FileResponse, responses=_SERVED | NOT_FOUND)
def get_import_original(conn: Connection, data_dir: DataDir, job_id: str) -> FileResponse:
    """Download an import's original. A fetched page is sent as plain text, never as HTML; 404 if its file is gone."""
    job = imports_repo.get_job(conn, job_id)
    # locate() accepts only a path the app itself wrote, so no other file in the data dir is ever served.
    path = imports.locate(data_dir, job.original_path)
    if path is None:
        raise NotFoundError(f'the original of import {job_id} is missing')
    headers = {'X-Content-Type-Options': 'nosniff', 'Content-Disposition': 'inline'}
    if job.media_type != 'application/pdf':
        # Defence in depth: even opened directly, nothing in an original may run or load anything.
        headers['Content-Security-Policy'] = "default-src 'none'; sandbox"
    return FileResponse(path, media_type=imports.served_media_type(job.media_type, job.charset), headers=headers)


@router.get(
    '/{job_id}/text',
    dependencies=[Owner],
    response_class=PlainTextResponse,
    responses={200: {'content': {'text/plain': {'schema': {'type': 'string'}}}}} | NOT_FOUND,
)
def get_import_text(conn: Connection, data_dir: DataDir, job_id: str) -> PlainTextResponse:
    """Read an import's original as plain text, for the review: a page's readable text, or the typed text.

    A page's text is its title and body with every tag, script and style removed, never its markup; at most
    500 000 characters. 404 for a PDF or a photo, which have no text to read, or if the original is gone.
    """
    job = imports_repo.get_job(conn, job_id)
    if job.media_type not in (*imports.PAGE_MEDIA_TYPES, 'text/plain'):
        raise NotFoundError(f'the original of import {job_id} is not text')
    path = imports.locate(data_dir, job.original_path)
    if path is None:
        raise NotFoundError(f'the original of import {job_id} is missing')
    data = path.read_bytes()
    if job.media_type == 'text/plain':
        text = data.decode('utf-8', errors='replace')
    else:
        text = page_text(schema_org.decode_page(data, job.charset))
    headers = {'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': "default-src 'none'; sandbox"}
    # Cleaned like a draft's text: no controls or bidi overrides reach the review screen.
    return PlainTextResponse(draft_schema.clean_text(text[:MAX_TEXT_SHOWN]), headers=headers)


@router.put('/{job_id}/draft', dependencies=[Owner], responses=NOT_FOUND | CONFLICT, max_body_size=_MAX_DRAFT_BODY)
def update_import_draft(conn: Connection, job_id: str, body: Draft) -> ImportJobOut:
    """Replace an import's draft with the reviewed one, which also drops any raw extractor output.

    409 once the import is saved, or if its stored draft was written by a newer Recipeasy.
    """
    imports_repo.update_draft(conn, job_id, body.model_dump(mode='json'))
    return ImportJobOut.from_domain(imports_repo.get_job(conn, job_id))


@router.post('/{job_id}/save', dependencies=[Owner], status_code=201, responses=NOT_FOUND | CONFLICT)
def save_import(conn: Connection, job_id: str, body: RecipeIn) -> RecipeOut:
    """Save the reviewed import as a new recipe, the body exactly as `POST /api/recipes` takes it.

    In one transaction the recipe is created and the import marked saved, its draft cleared; it and its original
    are kept for as long as the recipe is. 409 if it was saved already; 422 for any recipe rule, the import then
    left in review.
    """
    imports_repo.check_in_review(conn, job_id)  # 404 or 409 before the recipe is built (save_job checks again)
    recipe, minted = body.to_domain(str(uuid.uuid4()))
    return RecipeOut.from_domain(imports_repo.save_job(conn, job_id, recipe, minted_ids=minted))


@router.delete('/{job_id}', dependencies=[Owner], status_code=204, responses=NOT_FOUND | CONFLICT)
def discard_import(conn: Connection, data_dir: DataDir, job_id: str) -> Response:
    """Discard an import in review: its job and its original are deleted. 409 once saved (it goes with its recipe)."""
    stored = imports_repo.discard_job(conn, job_id)
    imports.remove(data_dir, stored)  # only now that the delete has committed
    return Response(status_code=204)
