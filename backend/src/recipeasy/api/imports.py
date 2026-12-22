"""REST endpoints for import jobs: capture from a URL, a file or typed text, review the draft, save or discard.

Every route is a plain `def`, so FastAPI runs it in its threadpool: a URL import blocks for up to the fetcher's
30 s without holding up the event loop, and at most `MAX_URL_IMPORTS` run at once (more get 429 rather than
tying up threads). Capture writes the original first, then inserts the job in a short transaction, so no
database lock is held during a fetch; a failed insert deletes the file again, and the start-up sweep removes one
left by a crash in between.
"""

import dataclasses
import logging
import math
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from recipeasy import imports, photos
from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.errors import CONFLICT, NOT_FOUND, TOO_LARGE, UNSUPPORTED, CodedError, CodedMessage, ErrorMessage
from recipeasy.api.recipe_photos import (
    PHOTO_MULTIPART_OVERHEAD,
    SERVED_PHOTO,
    PhotoFile,
    PhotoVersion,
    serve_photo,
    store_upload,
)
from recipeasy.api.recipe_requests import RecipeIn
from recipeasy.api.recipe_responses import RecipeOut, photo_version
from recipeasy.api.tags import TagKind
from recipeasy.domain import draft as draft_schema
from recipeasy.domain import model_draft, schema_org
from recipeasy.domain.catalogue import ItemSize, RegionKey
from recipeasy.domain.errors import InvalidFieldError, NotFoundError
from recipeasy.domain.extractor import DocumentRefusedError, ExtractionFailedError
from recipeasy.domain.html_text import page_text
from recipeasy.domain.ranges import QuantityTextError, quantity_from_text
from recipeasy.domain.recipe import MAX_ALIAS_LENGTH, MAX_ALIASES, MAX_EXTRA_YIELDS
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories import settings as settings_repo
from recipeasy.repositories.imports import ImportJob
from recipeasy.services import import_capture, model_budget, model_extraction
from recipeasy.services.import_capture import (  # noqa: F401 - re-exported: the reasons tests and the web read
    NO_RECIPE_DATA,
    NO_RECIPE_DATA_READ,
    NO_RECIPE_TEXT,
    NO_RECIPE_TEXT_READ,
)

router = APIRouter(prefix='/api/imports', tags=['imports'])
log = logging.getLogger(__name__)

MAX_URL_IMPORTS = 4
# The readable text of a page, as the review shows it beside the form; past this it is cut.
MAX_TEXT_SHOWN = 500_000
MAX_URL_CHARS = import_capture.MAX_URL_CHARS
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
ExtraYieldPart = Literal['quantity', 'unit', 'note', 'tin']
RecipePart = Literal[
    'title', 'description', 'yield_quantity', 'yield_unit', 'yield_label', 'servings_low', 'servings_high',
    'work_time_s', 'total_time_s', 'complexity', 'tin_size', 'source', 'notes', 'region',
]  # fmt: skip

_Text = Annotated[str | None, Field(max_length=draft_schema.MAX_TEXT)]
_Name = Annotated[str | None, Field(max_length=draft_schema.MAX_NAME)]
_Number = Annotated[float | None, Field(ge=0, allow_inf_nan=False)]
_Whole = Annotated[int | None, Field(ge=0)]
_TextItem = Annotated[str, Field(max_length=draft_schema.MAX_TEXT)]


# ---- the draft, version 1 (domain/draft.py is the authority; these describe it for the API) ----


class DraftCandidate(BaseModel):
    """A catalogue ingredient offered for a line's name that matched none, with how alike the names are."""

    model_config = ConfigDict(extra='forbid')

    ingredient_id: str
    score: float = Field(ge=0, le=1, allow_inf_nan=False, description='0 to 1; a suggestion, never a match')


class DraftRecipeOffer(BaseModel):
    """A recipe a line's name may be (#45): a saved one, or another import still in review. Exactly one."""

    model_config = ConfigDict(extra='forbid')

    recipe_id: str | None = None
    import_id: str | None = Field(default=None, description='An import still in review; saved, it becomes a recipe')


class OfferedRecipeOut(BaseModel):
    """The title of a recipe, or of an import in review, that a draft's line is offered."""

    recipe_id: str | None
    import_id: str | None = Field(description='An import still in review: to save before a line can use it')
    title: str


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
    sub_recipe_variant_id: str | None = Field(
        default=None, description='The variant of `sub_recipe_id` the cook linked, if any; never set by an import'
    )
    recipe_offers: list[DraftRecipeOffer] = Field(
        default_factory=list,
        max_length=draft_schema.MAX_OFFERS,
        description="Recipes whose title is the line's name, to offer as its sub-recipe; never linked by themselves",
    )
    optional: bool = False
    prep_note: _Text = None
    confidence: dict[LinePart, Level] = Field(default_factory=dict, description='A part with no entry is high')
    amount_in_brackets: bool = Field(
        default=False,
        description="Whether `quantity` is the text's lone bracketed amount in `unit`, not its leading number "
        "('1/2 tsp (3g)' kept as 3 g): a form can show the precise measure in its place. Worked out when the draft "
        'is served, never stored; ignored when sent',
    )
    checked: list[LinePart] = Field(
        default_factory=list,
        description='Parts the cook confirmed in the review (#220): no longer unsure; `confidence` is kept as read',
    )


def _amount_in_brackets(line: DraftLine) -> bool:
    """Whether the line's quantity is its text's bracketed amount in its unit, where the leading number says other."""
    if line.quantity is None or not line.quantity_text:
        return False
    try:
        in_unit = quantity_from_text(line.quantity_text, unit=line.unit)
        alone = quantity_from_text(line.quantity_text)
    except QuantityTextError:
        return False
    # Only text that gives the quantity in the line's unit backs it: a stale number beside edited text is no measure.
    return (
        in_unit is not None
        and math.isclose(in_unit, line.quantity, rel_tol=1e-6)
        and (alone is None or not math.isclose(alone, line.quantity, rel_tol=1e-6))
    )


def _served(draft: 'Draft') -> 'Draft':
    """The stored draft as served: each line saying whether its quantity is its text's bracketed amount."""
    lines = [line.model_copy(update={'amount_in_brackets': _amount_in_brackets(line)}) for line in draft.lines]
    return draft.model_copy(update={'lines': lines})


# Served, never stored: a draft sent back is stored without it.
_NOT_STORED = {'lines': {'__all__': {'amount_in_brackets'}}}


class DraftSuggestedInput(BaseModel):
    """An input a step seems to use, for the cook to confirm: a line its text names (#46), one or two or more to
    choose between, by index in `lines`; or an earlier step a model read it as using (#230), by index in `steps`.
    Exactly one of the two lists is filled."""

    model_config = ConfigDict(extra='forbid')

    lines: list[Annotated[int, Field(ge=0)]] = Field(
        default_factory=list,
        max_length=draft_schema.MAX_CHOICES,
        description="Indexes into the draft's `lines`; two or more when the text could mean any one of them",
    )
    steps: list[Annotated[int, Field(ge=0)]] = Field(
        default_factory=list,
        max_length=draft_schema.MAX_CHOICES,
        description="Indexes of earlier steps in the draft's `steps` whose output it uses (#230)",
    )
    mention: str = Field(max_length=draft_schema.MAX_NAME, description='The words of the step that named it')
    portion: Literal['½', '⅓', '⅔', '¼', '¾'] | None = Field(
        default=None, description='A fraction of the input the text says it uses ("half the butter"); null: the whole'
    )
    confidence: Level = Field(default='high', description='`low` for a choice between lines')


class DraftPortion(BaseModel):
    """How much of one of a draft step's inputs it uses, as typed (#220): a line or another step, by index."""

    model_config = ConfigDict(extra='forbid')

    line: _Whole = None
    step: _Whole = None
    text: str = Field(max_length=draft_schema.MAX_NAME)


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
        description='Lines or earlier steps it seems to use, for the cook to confirm; none is an input until confirmed',
    )
    checked: list[StepPart] = Field(
        default_factory=list,
        description='Parts the cook confirmed in the review (#220): no longer unsure; `confidence` is kept as read',
    )
    input_lines: list[Annotated[int, Field(ge=0)]] = Field(
        default_factory=list,
        max_length=draft_schema.MAX_LINES,
        description="What the cook made the step use (#220): indexes into the draft's `lines`",
    )
    input_steps: list[Annotated[int, Field(ge=0)]] = Field(
        default_factory=list, max_length=draft_schema.MAX_STEPS, description='Indexes of other steps in `steps`'
    )
    portions: list[DraftPortion] = Field(
        default_factory=list,
        max_length=draft_schema.MAX_LINES + draft_schema.MAX_STEPS,
        description='How much of an input it uses, as typed; checked when the recipe is saved',
    )


class DraftExtraYield(BaseModel):
    """An extra yield the import read (#259): the same batch in other terms. A range leaves the quantity unset."""

    model_config = ConfigDict(extra='forbid')

    quantity: _Number = Field(default=None, description='Unset for a range ("18 to 24 cupcakes"), kept in `note`')
    unit: _Name = None
    note: _Name = None
    tin: _Name = None
    confidence: dict[ExtraYieldPart, Level] = Field(default_factory=dict, description='A part with no entry is high')
    checked: list[ExtraYieldPart] = Field(default_factory=list, description='Parts the cook confirmed in the review')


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
    variant_of_import: str | None = Field(
        default=None, description='For a variant found beside its base in one original: the import holding the base'
    )
    variant_changes: list[_TextItem] = Field(
        default_factory=list,
        max_length=draft_schema.MAX_CHANGES,
        description="A variant's differences from its base, as the source writes them",
    )
    region_inferred: bool = Field(default=False, description='Whether `region` was inferred rather than chosen')
    region_clues: list[Annotated[str, Field(max_length=draft_schema.MAX_NAME)]] = Field(
        default_factory=list, max_length=draft_schema.MAX_CLUES, description='What the region was inferred from'
    )
    tags: list[DraftTag] = Field(default_factory=list, max_length=draft_schema.MAX_TAGS)
    extra_yields: list[DraftExtraYield] = Field(
        default_factory=list,
        max_length=MAX_EXTRA_YIELDS,
        description='The same batch in other terms, as read (#259); none in a draft stored before them',
    )
    aliases: list[Annotated[str, Field(max_length=MAX_ALIAS_LENGTH)]] = Field(
        default_factory=list,
        max_length=MAX_ALIASES,
        description='Other names the cook gave it in the review (#268); none in a draft stored before them',
    )
    alias_suggestions: list[Annotated[str, Field(max_length=MAX_ALIAS_LENGTH)]] = Field(
        default_factory=list,
        max_length=MAX_ALIASES,
        description=(
            'Other names the source gives the recipe (#270), only ever suggested: the cook adds each to `aliases` '
            'or none; none in a draft stored before them'
        ),
    )
    lines: list[DraftLine] = Field(default_factory=list, max_length=draft_schema.MAX_LINES)
    steps: list[DraftStep] = Field(default_factory=list, max_length=draft_schema.MAX_STEPS)
    confidence: dict[RecipePart, Level] = Field(default_factory=dict, description='A field with no entry is high')
    checked: list[RecipePart] = Field(
        default_factory=list,
        description='Parts the cook confirmed in the review (#220): no longer unsure; `confidence` is kept as read',
    )
    measured_weight_g: _Number = Field(default=None, description='What the whole recipe weighs, if the cook weighed it')
    source_language: str | None = Field(
        default=None,
        max_length=draft_schema.MAX_LANGUAGE,
        description='The language a model translated this draft from into English (#294), such as "Hebrew", for the '
        "review's note only: never saved with the recipe. Null when it was not translated",
    )


# ---- responses ----


class DuplicateOut(BaseModel):
    """Another import of the same original bytes or the same final URL."""

    id: str
    status: Literal['review', 'saved']
    recipe_id: str | None


class ExtractionOut(BaseModel):
    """Model extraction for this import (#45): off, or which model would read it, and whether it is reading it now."""

    state: Literal['off', 'available', 'running'] = Field(
        description='`off`: no provider is configured; `running`: a model is reading this import now'
    )
    provider: Literal['anthropic', 'ollama'] | None = Field(description='Null when off')
    model: str | None
    local: bool | None = Field(description='True: runs on this machine, so nothing leaves it and nothing is charged')
    translate: bool | None = Field(
        description='True: a reading translates the recipe into English (#294, the setting); null when off'
    )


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
    extracted_from: str | None = Field(
        description='The import this one was extracted from, when a model found several recipes in one original'
    )
    model_outcome: Literal['ok', 'invalid_output', 'no_recipe', 'refused', 'truncated'] | None = Field(
        description='What the last model extraction left; null if a model has not read it'
    )
    extraction: ExtractionOut
    offered_recipes: list[OfferedRecipeOut] = Field(
        default_factory=list, description="The title of each recipe or import the draft's lines are offered"
    )
    photo_url: str | None = Field(
        default=None,
        description='Where to GET the photo the cook added in the review, versioned like a recipe photo; saved with '
        'the recipe. Null if none',
    )
    suggested_photo_url: str | None = Field(
        default=None,
        description='Where to GET a photo offered for the recipe (#220): cut from the original where the model saw the '
        "dish, or the page's own photo. Never applied: the cook accepts or dismisses it. Null if none",
    )
    suggested_photo_note: str | None = Field(
        default=None, description="Why the page's photo could not be offered, in a line; null if nothing to say"
    )

    @classmethod
    def from_domain(
        cls, job: ImportJob, extraction: ExtractionOut, offered: list[OfferedRecipeOut] | None = None
    ) -> 'ImportJobOut':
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
            draft=_served(Draft.model_validate(job.draft)) if job.draft is not None else None,
            draft_raw=job.draft_raw,
            draft_problem=job.draft_problem,
            recipe_id=job.recipe_id,
            created_at=job.created_at,
            updated_at=job.updated_at,
            duplicates=[DuplicateOut(id=d.id, status=d.status, recipe_id=d.recipe_id) for d in job.duplicates],
            extracted_from=job.extracted_from,
            model_outcome=job.model_outcome,
            extraction=extraction,
            offered_recipes=offered or [],
            photo_url=None if job.photo is None else f'/api/imports/{job.id}/photo?v={photo_version(job.photo)}',
            suggested_photo_url=None
            if job.suggested_photo is None
            else f'/api/imports/{job.id}/suggested-photo?v={photo_version(job.suggested_photo)}',
            suggested_photo_note=job.suggested_photo_note,
        )


def _extraction(request: Request, conn: Connection, job_id: str) -> ExtractionOut:
    extractor = request.app.state.extractor
    if extractor is None:
        return ExtractionOut(state='off', provider=None, model=None, local=None, translate=None)
    running = request.app.state.extraction.job_id == job_id
    return ExtractionOut(
        state='running' if running else 'available',
        provider=extractor.provider,
        model=extractor.model,
        local=extractor.local,
        translate=settings_repo.translate_imports(conn),
    )


def _job_out(request: Request, conn: Connection, job_id: str) -> ImportJobOut:
    job = imports_repo.get_job(conn, job_id)
    if job.draft is None or job.status != 'review':
        return ImportJobOut.from_domain(job, _extraction(request, conn, job_id))
    # Offers are worked out now, not kept from extraction: an import read later in a batch, or one saved since,
    # is offered as it is now (the stored offers are replaced; nothing is written).
    recipes = imports_repo.offerable_recipes(conn, besides=job_id)
    draft = model_draft.offer_recipes(job.draft, recipes)
    titles = {(recipe.recipe_id, recipe.import_id): recipe.title for recipe in recipes}
    offered = {(offer['recipe_id'], offer['import_id']) for line in draft['lines'] for offer in line['recipe_offers']}
    out = [OfferedRecipeOut(recipe_id=key[0], import_id=key[1], title=titles[key]) for key in sorted(offered, key=str)]
    return ImportJobOut.from_domain(dataclasses.replace(job, draft=draft), _extraction(request, conn, job_id), out)


class ImportSummaryOut(BaseModel):
    """A job in review, as the list shows it."""

    id: str
    source_kind: SourceKind
    title: str | None = Field(description="The draft's title, else the file name, else the site's host name")
    created_at: str
    duplicates: int = Field(description='How many other imports, saved ones too, have the same original or final URL')
    variant_of_import: str | None = Field(
        description="The import holding this draft's base, for a variant found beside its base (#290)"
    )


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
    File(description='A PDF (at most 64 MiB), or a JPEG, PNG or WebP photo (at most 10 MiB); HTML is never uploaded'),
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
        job_id = import_capture.capture_url(
            conn, data_dir, body.url, fetch_page=request.app.state.fetch_page, fetch_image=request.app.state.fetch_image
        )
    except import_capture.CaptureError as exc:
        raise InvalidFieldError(('url',), str(exc)) from exc
    finally:
        slots.release()
    return _job_out(request, conn, job_id)


@router.post(
    '/file',
    dependencies=[Owner],
    status_code=201,
    responses=_TOO_LARGE | _UNSUPPORTED,
    # Refuses a larger body from its Content-Length, or while it streams in, before it is stored anywhere.
    max_body_size=imports.MAX_UPLOAD_BYTES + _MULTIPART_OVERHEAD,
)
def create_import_from_file(request: Request, conn: Connection, data_dir: DataDir, file: ImportFile) -> ImportJobOut:
    """Store an uploaded PDF or photo as a new import's original.

    The type is read from the content, never the file name, which is kept as display text only. A PDF is stored
    as uploaded and never opened; a photo is stored upright, at most 4096 px, with its metadata stripped. 413 if
    too large, 415 if not a PDF, JPEG, PNG or WebP file, 422 if empty. A PDF is copied to the data dir in chunks
    as it is read, so a large one is never held in memory whole.
    """
    try:
        job_id = import_capture.capture_upload(conn, data_dir, file.file, file.filename)
    except imports.EmptyOriginalError as exc:
        raise InvalidFieldError(('file',), str(exc)) from exc
    return _job_out(request, conn, job_id)


@router.post('/text', dependencies=[Owner], status_code=201, max_body_size=_MAX_TEXT_BODY)
def create_import_from_text(request: Request, conn: Connection, data_dir: DataDir, body: TextImportIn) -> ImportJobOut:
    """Store typed or pasted text (at most 100 000 characters) as a new import's original, and draft it. 422 if blank.

    The draft is read from the text's headings and ingredient lines (#173), every field marked unsure; with no
    ingredient list in the text there is no draft, and `draft_problem` says so.
    """
    try:
        job_id = import_capture.capture_text(conn, data_dir, body.text)
    except imports.OriginalError as exc:
        raise InvalidFieldError(('text',), str(exc)) from exc
    return _job_out(request, conn, job_id)


# ---- model extraction (#45) ----

_EXTRACT_ERRORS = {
    404: {'model': ErrorMessage, 'description': 'No such import, or its original is gone'},
    409: {
        'model': CodedMessage,
        'description': '`extraction_running`: another extraction is running; `has_draft`: the import has a draft '
        'and `replace` was not set; `is_sibling`: it was found in another import, read that one again; `changed`: '
        'it was edited while the model read it, and the reading was not stored; no code: the import is saved, or '
        'holds a draft from a newer Recipeasy',
    },
    422: {
        'model': CodedMessage,
        'description': '`document_refused`: the provider will not take this original; `over_import_cap`: reading it '
        'could cost more, or send more tokens, than one import may',
    },
    402: {'model': CodedMessage, 'description': "`over_budget`: it could pass this month's cap; nothing was sent"},
    502: {'model': CodedMessage, 'description': '`model_unreachable`, `model_auth` or `model_failed`; nothing changed'},
    503: {'model': CodedMessage, 'description': '`extraction_off`, or `model_busy` (with Retry-After)'},
}
_FAILURES = {'unreachable': 'model_unreachable', 'auth': 'model_auth', 'failed': 'model_failed', 'busy': 'model_busy'}


class ExtractionEstimate(BaseModel):
    """What reading an import with a paid model is likely to cost, beside this month's spend and cap (#45)."""

    likely_usd: float | None = Field(
        description='Worked out locally from the original (nothing is sent): its input and a typical reply. Null for '
        'a local model, which costs nothing'
    )
    month_spent_usd: float | None = Field(description="This calendar month's spend (UTC), settled and reserved")
    monthly_cap_usd: float | None


@router.get(
    '/{job_id}/extract/estimate',
    dependencies=[Owner],
    responses=NOT_FOUND | {503: {'model': CodedMessage, 'description': '`extraction_off`'}},
)
def estimate_extraction(request: Request, conn: Connection, data_dir: DataDir, job_id: str) -> ExtractionEstimate:
    """What the extract button shows before it is pressed: the likely cost, with nothing sent anywhere."""
    extractor = request.app.state.extractor
    if extractor is None:
        raise CodedError(503, 'extraction_off', 'Model extraction is off: set RECIPEASY_EXTRACT_PROVIDER to turn it on')
    imports_repo.get_job(conn, job_id)  # 404 for no such import, whatever the model
    likely = model_extraction.likely_usd(conn, data_dir, job_id, extractor, request.app.state.budget)
    if extractor.local:
        return ExtractionEstimate(likely_usd=None, month_spent_usd=None, monthly_cap_usd=None)
    budget = request.app.state.budget
    return ExtractionEstimate(
        likely_usd=likely,
        month_spent_usd=float(model_budget.month_spent_usd(conn)),
        monthly_cap_usd=float(budget.monthly_cap_usd),
    )


@router.post('/{job_id}/extract', dependencies=[Owner], responses=_EXTRACT_ERRORS)
def extract_import(
    request: Request, conn: Connection, data_dir: DataDir, job_id: str, replace: bool = False
) -> ImportJobOut:
    """Have the configured model read the import's original, and store what it read as the draft (#45).

    Runs only when asked, one at a time on this server, inside the request. What is sent is the original exactly: a
    photo as stored (metadata already stripped), a PDF as uploaded (its own metadata included), a page's readable text
    (never its markup), or the typed text; nothing else. The model only transcribes; the draft is read from its reply by
    our own parser, matcher and rules, every field at most medium. Several recipes in one original give one import each,
    sharing it (`extracted_from`). Model output that fails validation is kept as `draft_raw`. A failed call leaves the
    import as it was. `replace` must be set to overwrite a draft; a reading that finds recipes then also discards the
    other imports an earlier extraction made from it that are still in review, and skips recipes already saved from
    them. A reading that finds none keeps the draft, and says why in `draft_problem`.
    """
    extractor = request.app.state.extractor
    if extractor is None:
        raise CodedError(503, 'extraction_off', 'Model extraction is off: set RECIPEASY_EXTRACT_PROVIDER to turn it on')
    try:
        model_extraction.extract_job(
            conn, data_dir, job_id, extractor, slot=request.app.state.extraction, replace=replace,
            budget=request.app.state.budget,
        )  # fmt: skip
    except model_budget.BudgetExceededError as exc:
        raise CodedError(402, 'over_budget', str(exc)) from exc
    except model_budget.OverLimitError as exc:
        raise CodedError(422, 'over_import_cap', str(exc)) from exc
    except model_extraction.ExtractionRunningError as exc:
        raise CodedError(409, 'extraction_running', str(exc)) from exc
    except model_extraction.HasDraftError as exc:
        raise CodedError(409, 'has_draft', str(exc)) from exc
    except model_extraction.SiblingError as exc:
        raise CodedError(409, 'is_sibling', str(exc)) from exc
    except model_extraction.ChangedError as exc:
        raise CodedError(409, 'changed', str(exc)) from exc
    except DocumentRefusedError as exc:
        raise CodedError(422, 'document_refused', str(exc)) from exc
    except ExtractionFailedError as exc:
        status = 503 if exc.kind == 'busy' else 502
        headers = {'Retry-After': str(exc.retry_after_s)} if exc.retry_after_s is not None else None
        raise CodedError(status, _FAILURES[exc.kind], str(exc), headers=headers) from exc
    return _job_out(request, conn, job_id)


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
            variant_of_import=job.variant_of_import,
        )
        for job in imports_repo.list_jobs(conn)
    ]


@router.get('/{job_id}', dependencies=[Owner], responses=NOT_FOUND)
def get_import(request: Request, conn: Connection, job_id: str) -> ImportJobOut:
    """Read one import, with its draft and any other imports of the same original or final URL."""
    return _job_out(request, conn, job_id)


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
def update_import_draft(request: Request, conn: Connection, job_id: str, body: Draft) -> ImportJobOut:
    """Replace an import's draft with the reviewed one, which also drops any raw extractor output.

    409 once the import is saved, or if its stored draft was written by a newer Recipeasy.
    """
    imports_repo.update_draft(conn, job_id, body.model_dump(mode='json', exclude=_NOT_STORED))
    return _job_out(request, conn, job_id)


@router.post('/{job_id}/save', dependencies=[Owner], status_code=201, responses=NOT_FOUND | CONFLICT)
def save_import(conn: Connection, data_dir: DataDir, job_id: str, body: RecipeIn) -> RecipeOut:
    """Save the reviewed import as a new recipe, the body exactly as `POST /api/recipes` takes it.

    In one transaction the recipe is created and the import marked saved, its draft cleared; it and its original
    are kept for as long as the recipe is. 409 if it was saved already; 422 for any recipe rule, the import then
    left in review.
    """
    imports_repo.check_in_review(conn, job_id)  # 404 or 409 before the recipe is built (save_job checks again)
    recipe, minted = body.to_domain(str(uuid.uuid4()))
    saved = imports_repo.save_job(conn, job_id, recipe, minted_ids=minted)
    if saved.unused_photo is not None:  # a photo offered and never accepted (#220): only now that the save committed
        photos.remove(data_dir, saved.unused_photo)
    return RecipeOut.from_domain(saved.recipe)


@router.delete('/{job_id}', dependencies=[Owner], status_code=204, responses=NOT_FOUND | CONFLICT)
def discard_import(conn: Connection, data_dir: DataDir, job_id: str) -> Response:
    """Discard an import in review: its job and its original are deleted. 409 once saved (it goes with its recipe)."""
    discarded = imports_repo.discard_job(conn, job_id)
    # Only now that the delete has committed. No original: other jobs drafted from the same one still use it.
    if discarded.original is not None:
        imports.remove(data_dir, discarded.original)
    for photo in (discarded.photo, discarded.suggested_photo):
        if photo is not None:
            photos.remove(data_dir, photo)
    return Response(status_code=204)


# ---- a photo added in the review (#220) ----


@router.put(
    '/{job_id}/photo',
    dependencies=[Owner],
    responses=NOT_FOUND | CONFLICT | TOO_LARGE | UNSUPPORTED,
    # Refuses a larger body from its Content-Length, or while it streams in, before it is stored anywhere.
    max_body_size=photos.MAX_PHOTO_BYTES + PHOTO_MULTIPART_OVERHEAD,
)
def put_import_photo(
    request: Request, conn: Connection, data_dir: DataDir, job_id: str, file: PhotoFile
) -> ImportJobOut:
    """Add or replace the photo of an import in review, to be saved with its recipe.

    Checked and stored exactly as a recipe photo is (upright, at most 2048 px, sRGB, its metadata stripped). The import
    owns it until it is saved, when it becomes the recipe's photo; discarding the import deletes it. Saving progress
    keeps it. 409 once the import is saved; 413 if too large, 415 if not a JPEG, PNG or WebP image.
    """
    imports_repo.check_in_review(conn, job_id)  # a cheap 404 or 409, before the image is examined
    stored = store_upload(data_dir, file)
    try:
        previous = imports_repo.set_photo(conn, job_id, stored)
    except BaseException:
        photos.remove(data_dir, stored)  # the database never pointed at it: no orphan
        raise
    if previous is not None:
        photos.remove(data_dir, previous)  # only now that nothing refers to it
    return _job_out(request, conn, job_id)


@router.get('/{job_id}/photo', dependencies=[Owner], response_class=FileResponse, responses=SERVED_PHOTO | NOT_FOUND)
def get_import_photo(conn: Connection, data_dir: DataDir, job_id: str, v: PhotoVersion = None) -> FileResponse:
    """Download the photo added to an import in review; 404 if it has none. Cached for good only at its `photo_url`."""
    return serve_photo(data_dir, imports_repo.get_photo(conn, job_id), f'import {job_id} has no photo', v)


@router.delete('/{job_id}/photo', dependencies=[Owner], status_code=204, responses=NOT_FOUND | CONFLICT)
def delete_import_photo(conn: Connection, data_dir: DataDir, job_id: str) -> Response:
    """Remove the photo of an import in review and delete its file; 204 if it had none. 409 once saved."""
    previous = imports_repo.set_photo(conn, job_id, None)
    if previous is not None:
        photos.remove(data_dir, previous)  # only now that the change has committed
    return Response(status_code=204)


# ---- a photo suggested for the review (#220) ----


@router.get(
    '/{job_id}/suggested-photo', dependencies=[Owner], response_class=FileResponse, responses=SERVED_PHOTO | NOT_FOUND
)
def get_import_suggested_photo(
    conn: Connection, data_dir: DataDir, job_id: str, v: PhotoVersion = None
) -> FileResponse:
    """Download the photo offered for an import in review; 404 if none. Cached for good only at its URL."""
    stored = imports_repo.get_job(conn, job_id).suggested_photo
    return serve_photo(data_dir, stored, f'import {job_id} has no photo to suggest', v)


@router.post('/{job_id}/suggested-photo/accept', dependencies=[Owner], responses=NOT_FOUND | CONFLICT)
def accept_import_suggested_photo(request: Request, conn: Connection, data_dir: DataDir, job_id: str) -> ImportJobOut:
    """Use the photo offered as the import's photo, saved with its recipe; the photo it had before is deleted.

    Only ever on the cook's word: nothing applies a suggestion by itself. 404 if none is offered; 409 once saved.
    """
    previous = imports_repo.accept_suggested_photo(conn, job_id)
    if previous is not None:
        photos.remove(data_dir, previous)  # only now that nothing refers to it
    return _job_out(request, conn, job_id)


@router.delete('/{job_id}/suggested-photo', dependencies=[Owner], status_code=204, responses=NOT_FOUND | CONFLICT)
def dismiss_import_suggested_photo(conn: Connection, data_dir: DataDir, job_id: str) -> Response:
    """Turn down the photo offered, and its note: its file is deleted. 204 if none was offered; 409 once saved."""
    previous = imports_repo.dismiss_suggested_photo(conn, job_id)
    if previous is not None:
        photos.remove(data_dir, previous)
    return Response(status_code=204)
