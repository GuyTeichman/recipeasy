"""REST endpoints for import jobs: capture from a URL, a file or typed text, review the draft, save or discard.

Every route is a plain `def`, so FastAPI runs it in its threadpool: a URL import blocks for up to the fetcher's
30 s without holding up the event loop, and at most `MAX_URL_IMPORTS` run at once (more get 429 rather than
tying up threads). Capture writes the original first, then inserts the job in a short transaction, so no
database lock is held during a fetch; a failed insert deletes the file again, and the start-up sweep removes one
left by a crash in between.
"""

import dataclasses
import logging
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from recipeasy import imports, photos
from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.errors import (
    IMPORT_READING,
    NOT_FOUND,
    TOO_LARGE,
    UNSUPPORTED,
    CodedError,
    CodedMessage,
    ErrorMessage,
    Responses,
)
from recipeasy.api.model_errors import ExtractionRunningOut, ReaderChoice, ReaderNamed, model_call_errors, reader_for
from recipeasy.api.recipe_fields import Id
from recipeasy.api.recipe_photos import (
    PHOTO_MULTIPART_OVERHEAD,
    SERVED_PHOTO,
    PhotoFile,
    PhotoVersion,
    serve_photo,
    store_upload,
)
from recipeasy.api.recipe_requests import RecipeIn, StepIn
from recipeasy.api.recipe_responses import RecipeOut, photo_version
from recipeasy.domain import draft as draft_schema
from recipeasy.domain import model_draft, schema_org
from recipeasy.domain.draft import MAX_IMPORT_STEP_PHOTOS, NOT_STORED, Draft, DraftLine
from recipeasy.domain.errors import InvalidFieldError, NotFoundError
from recipeasy.domain.extractor import Extractor, model_names
from recipeasy.domain.html_text import page_text
from recipeasy.domain.ingredient_parser import assumed_parts
from recipeasy.domain.limits import MAX_URL
from recipeasy.domain.ranges import amount_in_brackets, range_low_end
from recipeasy.domain.recipe import MAX_STEP_PHOTOS
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories import settings as settings_repo
from recipeasy.repositories.imports import ImportJob, ImportStepPhoto, ModelOutcome, SourceKind
from recipeasy.services import import_capture, model_budget, model_extraction, reading_jobs

# Re-exported (`X as X`): the reasons tests and the web read.
from recipeasy.services.import_capture import NO_RECIPE_DATA as NO_RECIPE_DATA
from recipeasy.services.import_capture import NO_RECIPE_DATA_READ as NO_RECIPE_DATA_READ
from recipeasy.services.import_capture import NO_RECIPE_TEXT as NO_RECIPE_TEXT
from recipeasy.services.import_capture import NO_RECIPE_TEXT_READ as NO_RECIPE_TEXT_READ

router = APIRouter(prefix='/api/imports', tags=['imports'])
log = logging.getLogger(__name__)

MAX_URL_IMPORTS = 4
# The readable text of a page, as the review shows it beside the form; past this it is cut.
MAX_TEXT_SHOWN = 500_000
# Room for the multipart boundaries and part headers around the file itself.
_MULTIPART_OVERHEAD = 64 * 1024
# Typed text is at most 100 000 characters, each at most 6 bytes of JSON (a \uXXXX escape).
_MAX_TEXT_BODY = 6 * imports.MAX_TEXT_CHARS + _MULTIPART_OVERHEAD
# A stored draft is at most 1 MiB of JSON; escapes and whitespace in the request may make it a few times that.
_MAX_DRAFT_BODY = 4 * draft_schema.MAX_DRAFT_CHARS

_TOO_MANY: Responses = {
    429: {'model': ErrorMessage, 'description': f'{MAX_URL_IMPORTS} URL imports are already running'}
}
_TOO_LARGE: Responses = {413: {'model': ErrorMessage, 'description': 'More bytes than the limit for its kind'}}
_UNSUPPORTED: Responses = {415: {'model': ErrorMessage, 'description': 'Not a PDF, JPEG, PNG or WebP file'}}
_BINARY = {'schema': {'type': 'string', 'format': 'binary'}}
_SERVED: Responses = {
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

# ---- responses ----


class OfferedRecipeOut(BaseModel):
    """The title of a recipe, or of an import in review, that a draft's line is offered."""

    recipe_id: str | None
    import_id: str | None = Field(description='An import still in review: to save before a line can use it')
    title: str


def _amount_in_brackets(line: DraftLine) -> bool:
    """Whether the line's quantity is its text's bracketed amount in its unit, where the leading number says other."""
    return amount_in_brackets(line.quantity_text, line.quantity, line.unit)


def _range_low(line: DraftLine) -> float | None:
    """The low end of the line's amount when it is a range its quantity is the high end of."""
    low = range_low_end(line.quantity_text)
    return low if low is not None and line.quantity is not None and low < line.quantity else None


def _served(draft: Draft) -> Draft:
    """The stored draft as served, each line with what is worked out from it (`draft.WORKED_OUT`)."""
    lines = [
        line.model_copy(
            update={
                'amount_in_brackets': _amount_in_brackets(line),
                'assumed': assumed_parts(line.text),
                'range_low': _range_low(line),
            }
        )
        for line in draft.lines
    ]
    return draft.model_copy(update={'lines': lines})


class DuplicateOut(BaseModel):
    """Another import of the same original bytes or the same final URL."""

    id: str
    status: Literal['review', 'saved']
    recipe_id: str | None


class ExtractionOut(BaseModel):
    """Model extraction for this import (#45): off, or the default reader (`GET /api/readers` has them all), and whether
    one is reading it now."""

    state: Literal['off', 'available', 'running'] = Field(
        description='`off`: no provider is configured; `running`: a model is reading this import now'
    )
    provider: Literal['anthropic', 'ollama'] | None = Field(description='Null when off')
    model: str | None
    local: bool | None = Field(description='True: runs on this machine, so nothing leaves it and nothing is charged')
    translate: bool | None = Field(
        description='True: a reading translates the recipe into English (#294, the setting); null when off'
    )


class ReadingOut(BaseModel):
    """A model's reading of the import, run as a background job (#360): poll `GET .../reading` while it goes on."""

    state: Literal['queued', 'running', 'done', 'failed'] | None = Field(
        description='`queued` and `running`: it goes on, and the import cannot be changed meanwhile (409 '
        '`import_reading`); `done`: what it read is stored (`model_outcome` says what that was); `failed`: see '
        '`error`. '
        'Null if no reading was run this way'
    )
    provider: Literal['anthropic', 'ollama'] | None = Field(description='The reader it was asked of')
    error: str | None = Field(description='Why it failed, in plain words; null unless failed')
    error_code: str | None = Field(
        description='What failed, as the read request would have answered: `over_budget`, `over_import_cap`, '
        '`document_refused`, `model_unreachable`, `model_auth`, `model_failed`, `model_busy`, `extraction_running`, '
        '`interrupted` (the server stopped), `changed`, `has_draft`, `failed` (a fault on the server), ...'
    )
    started_at: str | None
    finished_at: str | None = Field(description='Null while it goes on')
    retry_sends: Literal['nothing', 'steps', 'original'] | None = Field(
        description='What trying a failed reading again sends now; null unless failed. `nothing`: every reply it '
        'needs had arrived, for the same reader, models and translating setting, and is read again at no cost; '
        "`steps`: the reading's reply is read again, and the step-inputs question (#484) may be asked, at its own "
        '(small) cost; `original`: the original is sent again, at its likely cost'
    )

    @classmethod
    def from_domain(
        cls, reading: imports_repo.Reading, retry_sends: model_extraction.RetrySends | None = None
    ) -> 'ReadingOut':
        """Describe a stored reading; `retry_sends` only counts for a failed one."""
        return cls(
            state=reading.state,
            provider=reading.provider,
            error=reading.error,
            error_code=reading.error_code,
            started_at=reading.started_at,
            finished_at=reading.finished_at,
            retry_sends=(retry_sends or 'original') if reading.state == 'failed' else None,
        )


def _reading_out(request: Request, conn: Connection, job_id: str) -> 'ReadingOut':
    """The import's reading, ended first if nothing reads it any more, with what a retry would send now."""
    reading = request.app.state.readings.reconcile(conn, job_id)
    if reading.state != 'failed' or reading.provider is None:
        return ReadingOut.from_domain(reading)
    try:
        extractor = request.app.state.readers.get(conn, reading.provider)
    except Exception:  # noqa: BLE001 - a reader not set up now: trying again says so; nothing kept is free then
        extractor = None
    sends: model_extraction.RetrySends = 'original'
    if extractor is not None:
        replies = imports_repo.kept_replies(conn, job_id)
        sends = model_extraction.KeptReplies.retry_sends(replies, extractor, settings_repo.translate_imports(conn))
    return ReadingOut.from_domain(reading, sends)


class ReadByOut(BaseModel):
    """Who read an import's draft (#462): the model that was used, whatever is chosen in Settings now."""

    provider: Literal['anthropic', 'ollama'] = Field(description='`ollama`: the models on this PC')
    model: str = Field(description='The model that read the original. Text from outside: show it as text')
    translated_by: list[str] = Field(
        description='The models that then translated it, on this PC; empty if nothing was translated apart'
    )


class ImportStepPhotoOut(BaseModel):
    """A photo suggested for a step of an import in review (#310)."""

    id: str = Field(description="As the draft's `steps.N.photos` name it")
    url: str = Field(description='Where to GET it, versioned like a recipe photo')
    best_guess: bool = Field(
        description='True: paired with its step by what it shows and its order alone, with no number or caption'
    )
    accepted: bool = Field(description='True: saved with the step it is on; else deleted when the import is saved')

    @classmethod
    def from_domain(cls, job_id: str, photo: ImportStepPhoto) -> 'ImportStepPhotoOut':
        """Describe a stored photo by its URL rather than its path."""
        return cls(
            id=photo.id,
            url=f'/api/imports/{job_id}/step-photos/{photo.id}?v={photo_version(photo.path)}',
            best_guess=photo.best_guess,
            accepted=photo.accepted,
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
        'nothing to read (a page without schema.org Recipe data). Beside a draft, a note on it: the lines of a typed '
        'text it leaves out, or why a later reading left nothing'
    )
    recipe_id: str | None = Field(description='The recipe it was saved as')
    created_at: str
    updated_at: str
    duplicates: list[DuplicateOut] = Field(description='Other imports of the same original or the same final URL')
    extracted_from: str | None = Field(
        description='The import this one was extracted from, when a model found several recipes in one original'
    )
    model_outcome: ModelOutcome | None = Field(
        description='What the last model extraction left; null if a model has not read it'
    )
    model_read_at: str | None = Field(description='When that reading ended; null if a model has not read it')
    read_by: ReadByOut | None = Field(
        description='Who read the draft (#462); a later reading that left none does not change it. Null if '
        'no model read it, or it is not known which: it was read before this was recorded, or kept over a newer '
        'reading (`model_outcome` is then `ok`)'
    )
    extraction: ExtractionOut
    reading: ReadingOut = Field(description='The last reading run as a background job (#360)')
    offered_recipes: list[OfferedRecipeOut] = Field(
        default_factory=list[OfferedRecipeOut],
        description="The title of each recipe or import the draft's lines are offered",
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
    step_photos: list[ImportStepPhotoOut] = Field(
        default_factory=list[ImportStepPhotoOut],
        description="Photos suggested for the recipe's steps (#310), each on the draft step whose `photos` names it; "
        'one on no step (its step was removed, or the draft read again) is to be moved to a step, made the '
        "import's photo or dismissed. Never applied: the cook accepts or dismisses each. Saving "
        'as a variant keeps none, accepted ones too',
    )

    @classmethod
    def from_domain(
        cls,
        job: ImportJob,
        extraction: ExtractionOut,
        offered: list[OfferedRecipeOut] | None = None,
        reading: ReadingOut | None = None,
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
            model_read_at=job.model_extracted_at,
            read_by=None
            if job.read_by is None
            else ReadByOut(
                provider=job.read_by.provider,
                model=job.read_by.model,
                translated_by=list(job.read_by.translated_by),
            ),
            extraction=extraction,
            reading=reading or ReadingOut.from_domain(job.reading),
            offered_recipes=offered or [],
            photo_url=None if job.photo is None else f'/api/imports/{job.id}/photo?v={photo_version(job.photo)}',
            suggested_photo_url=None
            if job.suggested_photo is None
            else f'/api/imports/{job.id}/suggested-photo?v={photo_version(job.suggested_photo)}',
            suggested_photo_note=job.suggested_photo_note,
            step_photos=[ImportStepPhotoOut.from_domain(job.id, photo) for photo in job.step_photos],
        )


def _extraction(request: Request, conn: Connection, job_id: str) -> ExtractionOut:
    default = request.app.state.readers.describe(conn)
    if default is None:
        return ExtractionOut(state='off', provider=None, model=None, local=None, translate=None)
    running = request.app.state.extraction.busy_with(job_id) or imports_repo.get_reading(conn, job_id).going_on
    return ExtractionOut(
        state='running' if running else 'available',
        provider=default.provider,
        model=model_names(default),
        local=default.local,
        translate=settings_repo.translate_imports(conn),
    )


def _job_out(request: Request, conn: Connection, job_id: str) -> ImportJobOut:
    # Looked at first: a reading that ends between the two must not show as ended without its draft, as a failed one.
    reading = _reading_out(request, conn, job_id)
    extraction = _extraction(request, conn, job_id)
    job = imports_repo.get_job(conn, job_id)
    if job.reading.state != reading.state:  # it ended between the two: as it is now, the model with it (#565)
        reading = _reading_out(request, conn, job_id)
        extraction = _extraction(request, conn, job_id)
    if job.draft is None or job.status != 'review':
        return ImportJobOut.from_domain(job, extraction, reading=reading)
    # Offers are worked out now, not kept from extraction: an import read later in a batch, or one saved since,
    # is offered as it is now (the stored offers are replaced; nothing is written).
    recipes = imports_repo.offerable_recipes(conn, besides=job_id)
    draft = model_draft.offer_recipes(job.draft, recipes)
    titles = {(recipe.recipe_id, recipe.import_id): recipe.title for recipe in recipes}
    offered = {(offer['recipe_id'], offer['import_id']) for line in draft['lines'] for offer in line['recipe_offers']}
    out = [OfferedRecipeOut(recipe_id=key[0], import_id=key[1], title=titles[key]) for key in sorted(offered, key=str)]
    return ImportJobOut.from_domain(dataclasses.replace(job, draft=draft), extraction, out, reading)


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

    url: str = Field(min_length=1, max_length=MAX_URL, description='A public http(s) address')


class TextImportIn(BaseModel):
    """Typed or pasted text to import."""

    model_config = ConfigDict(extra='forbid')

    text: str = Field(max_length=imports.MAX_TEXT_CHARS)


class ImportSaveStep(StepIn):
    """A step of a reviewed import, with the import's photos on it."""

    photos: list[Id] = Field(
        default_factory=list,
        max_length=MAX_STEP_PHOTOS,
        description="The import's step photos on this step (#310), by id, in order, as the draft's step has them. The "
        'accepted ones become its photos; the rest are deleted',
    )


class ImportSaveIn(RecipeIn):
    """A reviewed import to save: a new recipe, its steps naming the import's photos on them."""

    # Narrows RecipeIn.steps: an invariant override to pyright (reportIncompatibleVariableOverride), sound for Pydantic,
    # which validates each model class on its own.
    steps: list[ImportSaveStep] = Field(  # pyright: ignore[reportIncompatibleVariableOverride]
        default_factory=list[ImportSaveStep]
    )
    updated_at: str | None = Field(
        default=None, description="The import's `updated_at` as it was reviewed; a draft stored since is a 409"
    )


class ImportStepPhotosAcceptIn(BaseModel):
    """Photos suggested for an import's steps, to use."""

    model_config = ConfigDict(extra='forbid')

    photo_ids: list[Id] = Field(max_length=MAX_IMPORT_STEP_PHOTOS)


# A write that names the version of the draft it began from: its 409 is that, or one of the usual conflicts.
IMPORT_CONFLICT: Responses = {
    409: {
        'model': CodedMessage | ErrorMessage,
        'description': '`import_changed` (its draft was stored since `updated_at`); `import_reading`: a model is '
        'reading this import, or the one it was found in, and it can be changed once the reading ends; or another '
        'conflict',
    }
}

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
    max_body_size=MAX_URL * 6 + _MULTIPART_OVERHEAD,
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

_EXTRACT_ERRORS: Responses = {
    404: {'model': ErrorMessage, 'description': 'No such import'},
    409: {
        'model': ExtractionRunningOut | CodedMessage | ErrorMessage,
        'description': '`extraction_running`: the model is in use, by a reading of this import or another, or else '
        '(`busy` says what, and since when); `has_draft`: the import '
        'has a draft and `replace` was not set; `is_sibling`: it was found in another import, read that one again; no '
        'code: the import is saved, or holds a draft from a newer Recipeasy',
    },
    502: {'model': CodedMessage, 'description': '`model_failed`: the reader is not set up; nothing was sent'},
    503: {'model': CodedMessage, 'description': '`extraction_off`'},
}
_RETRY_ERRORS: Responses = _EXTRACT_ERRORS | {
    409: {
        'model': ExtractionRunningOut | CodedMessage | ErrorMessage,
        'description': '`not_failed`: the last reading did not fail; else as `POST .../extract`',
    },
}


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
def estimate_extraction(
    request: Request, conn: Connection, data_dir: DataDir, job_id: str, reader: ReaderChoice = None
) -> ExtractionEstimate:
    """What the extract button shows before it is pressed: the likely cost, with nothing sent anywhere."""
    extractor = reader_for(request, conn, reader)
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


@router.post('/{job_id}/extract', dependencies=[Owner], status_code=202, responses=_EXTRACT_ERRORS)
def extract_import(
    request: Request,
    conn: Connection,
    job_id: str,
    reader: ReaderNamed,
    replace: bool = False,
) -> ReadingOut:
    """Start a model reading the import's original, to store what it read as the draft (#45); 202 at once (#360).

    The model is `reader`; if it fails, no other is tried. The reading runs in the background, one at a time on this
    server: poll `GET .../reading` until it is `done` or `failed`, then read the import. Meanwhile the import cannot be
    edited, saved or discarded (409 `import_reading`). What it may not start for is answered at once, with nothing
    sent; what fails once it runs (the cost caps, the provider) is the reading's `error`, with its `error_code`.

    What is sent is the original exactly: a photo as stored (metadata already stripped), a PDF as uploaded (its own
    metadata included), a page's readable text (never its markup), or the typed text; nothing else. The model only
    transcribes; the draft is read from its reply by our own parser, matcher and rules, every field at most medium.
    Several recipes in one original give one import each, sharing it (`extracted_from`). Model output that fails
    validation is kept as `draft_raw`. A failed reading leaves the import as it was. `replace` must be set to overwrite
    a draft; a reading that finds recipes then also discards the other imports an earlier extraction made from it that
    are still in review, and skips recipes already saved from them. A reading that finds none keeps the draft, and says
    why in `draft_problem`.
    """
    extractor = reader_for(request, conn, reader)
    return _start_reading(request, conn, job_id, extractor, replace=replace, retry=False)


@router.post('/{job_id}/extract/retry', dependencies=[Owner], status_code=202, responses=_RETRY_ERRORS)
def retry_extraction(request: Request, conn: Connection, job_id: str) -> ReadingOut:
    """Try a failed reading again (#360): with the same reader and `replace` as it was asked; 202 at once.

    The replies that had arrived before it failed are read again, and nothing is sent or charged for them; what is
    left is sent, at its likely cost (`retry_sends` says which; `GET .../extract/estimate`). 409 `not_failed` if the
    last reading did not fail.
    """
    reading = imports_repo.get_reading(conn, job_id)
    if reading.state != 'failed' or reading.provider is None:
        raise CodedError(409, 'not_failed', f'the last reading of import {job_id} did not fail; nothing to try again')
    extractor = reader_for(request, conn, reading.provider)
    return _start_reading(request, conn, job_id, extractor, replace=reading.replace, retry=True)


def _start_reading(
    request: Request, conn: Connection, job_id: str, extractor: Extractor, *, replace: bool, retry: bool
) -> ReadingOut:
    try:
        with model_call_errors(conn):
            started = request.app.state.readings.start(
                conn, job_id, extractor, replace=replace, budget=request.app.state.budget, retry=retry
            )
    except reading_jobs.NotFailedError as exc:
        raise CodedError(409, 'not_failed', str(exc)) from exc
    except model_extraction.HasDraftError as exc:
        raise CodedError(409, 'has_draft', str(exc)) from exc
    except model_extraction.SiblingError as exc:
        raise CodedError(409, 'is_sibling', str(exc)) from exc
    return ReadingOut.from_domain(started)


@router.get('/{job_id}/reading', dependencies=[Owner], responses=NOT_FOUND)
def get_import_reading(request: Request, conn: Connection, job_id: str) -> ReadingOut:
    """The state of the import's reading (#360), to poll while it goes on: a few columns, nothing worked out."""
    return _reading_out(request, conn, job_id)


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


class ArticleIntroductionOut(BaseModel):
    """What an imported page offers as the recipe's description (#311): its article's introduction, and the recipe
    data's own description to go back to."""

    introduction: str | None = Field(
        description="The article's introduction as plain text, its paragraphs parted by a blank line; never applied "
        'by itself. Null for an original that is no page, or a page with none'
    )
    description: str | None = Field(
        description="The page's recipe data's own description, as the import first read it, whatever the draft holds "
        'now. Null for an original that is no page, or recipe data with none'
    )


@router.get('/{job_id}/introduction', dependencies=[Owner], responses=NOT_FOUND)
def get_import_introduction(conn: Connection, data_dir: DataDir, job_id: str) -> ArticleIntroductionOut:
    """Read an imported page's article introduction and its recipe data's description from its stored original; 404
    if the original is gone.

    Read again on each request, never stored, so the review can offer either whatever the saved draft holds.
    """
    job = imports_repo.get_job(conn, job_id)
    try:
        choice = import_capture.description_choice(job, data_dir)
    except FileNotFoundError:
        raise NotFoundError(f'the original of import {job_id} is missing') from None
    return ArticleIntroductionOut(introduction=choice.introduction, description=choice.description)


@router.put(
    '/{job_id}/draft', dependencies=[Owner], responses=NOT_FOUND | IMPORT_CONFLICT, max_body_size=_MAX_DRAFT_BODY
)
def update_import_draft(
    request: Request,
    conn: Connection,
    job_id: str,
    body: Draft,
    updated_at: Annotated[
        str | None, Query(description="The import's `updated_at` the edit began from; a draft stored since is a 409")
    ] = None,
    model_read_at: Annotated[
        str | None,
        Query(
            description="The import's `model_read_at` the edit began from, empty for null (#465): when a model has "
            'read the import since, `read_by` is cleared, as it names that reading and not the one of this draft'
        ),
    ] = None,
) -> ImportJobOut:
    """Replace an import's draft with the reviewed one, which also drops any raw extractor output.

    409 once the import is saved, or if its stored draft was written by a newer Recipeasy; `import_changed` if another
    draft was stored since `updated_at` (#378). Moving a step photo (#310)
    is an edit here, of the steps' `photos`; an id the import has no photo of (dismissed meanwhile) is dropped. A step
    sent without `photos` keeps those of the stored step at its place, as long as the number of steps is the same;
    else they are on no step, still the import's.
    """
    document = body.model_dump(mode='json', exclude=NOT_STORED)
    for step, sent in zip(document['steps'], body.steps, strict=True):
        if 'photos' not in sent.model_fields_set:
            del step['photos']
    imports_repo.update_draft(conn, job_id, document, updated_at=updated_at, model_read_at=model_read_at)
    return _job_out(request, conn, job_id)


@router.post('/{job_id}/save', dependencies=[Owner], status_code=201, responses=NOT_FOUND | IMPORT_CONFLICT)
def save_import(conn: Connection, data_dir: DataDir, job_id: str, body: ImportSaveIn) -> RecipeOut:
    """Save the reviewed import as a new recipe, the body as `POST /api/recipes` takes it, with each step's photos.

    In one transaction the recipe is created and the import marked saved, its draft cleared; it and its original
    are kept for as long as the recipe is. 409 if it was saved already; 422 for any recipe rule, the import then
    left in review; 409 `import_changed` if its draft was stored since the body's `updated_at`.

    A step's accepted photos (#310), named in its `photos`, become its own; any other suggested photo is deleted. 422 at
    `step_photos` while an accepted one is on no step sent, and at a step's `photos` for one the import does not have.
    """
    imports_repo.check_in_review(conn, job_id)  # 404 or 409 before the recipe is built (save_job checks again)
    recipe, minted = body.to_domain(str(uuid.uuid4()))
    saved = imports_repo.save_job(
        conn,
        job_id,
        recipe,
        minted_ids=minted,
        step_photos=[s.photos for s in body.steps],
        updated_at=body.updated_at,
    )
    for photo in saved.unused_photos:  # offered and never accepted (#220, #310): only now that the save committed
        photos.remove(data_dir, photo)
    return RecipeOut.from_domain(saved.recipe)


@router.delete('/{job_id}', dependencies=[Owner], status_code=204, responses=NOT_FOUND | IMPORT_READING)
def discard_import(conn: Connection, data_dir: DataDir, job_id: str) -> Response:
    """Discard an import in review: its job and its original are deleted. 409 once saved (it goes with its recipe)."""
    discarded = imports_repo.discard_job(conn, job_id)
    # Only now that the delete has committed. No original: other jobs drafted from the same one still use it.
    if discarded.original is not None:
        imports.remove(data_dir, discarded.original)
    for photo in discarded.photos:
        photos.remove(data_dir, photo)
    return Response(status_code=204)


# ---- a photo added in the review (#220) ----


@router.put(
    '/{job_id}/photo',
    dependencies=[Owner],
    responses=NOT_FOUND | IMPORT_READING | TOO_LARGE | UNSUPPORTED,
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


@router.delete('/{job_id}/photo', dependencies=[Owner], status_code=204, responses=NOT_FOUND | IMPORT_READING)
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


@router.post('/{job_id}/suggested-photo/accept', dependencies=[Owner], responses=NOT_FOUND | IMPORT_READING)
def accept_import_suggested_photo(request: Request, conn: Connection, data_dir: DataDir, job_id: str) -> ImportJobOut:
    """Use the photo offered as the import's photo, saved with its recipe; the photo it had before is deleted.

    Only ever on the cook's word: nothing applies a suggestion by itself. 404 if none is offered; 409 once saved.
    """
    previous = imports_repo.accept_suggested_photo(conn, job_id)
    if previous is not None:
        photos.remove(data_dir, previous)  # only now that nothing refers to it
    return _job_out(request, conn, job_id)


@router.delete('/{job_id}/suggested-photo', dependencies=[Owner], status_code=204, responses=NOT_FOUND | IMPORT_READING)
def dismiss_import_suggested_photo(conn: Connection, data_dir: DataDir, job_id: str) -> Response:
    """Turn down the photo offered, and its note: its file is deleted. 204 if none was offered; 409 once saved."""
    previous = imports_repo.dismiss_suggested_photo(conn, job_id)
    if previous is not None:
        photos.remove(data_dir, previous)
    return Response(status_code=204)


# ---- photos suggested for its steps (#310) ----


@router.get(
    '/{job_id}/step-photos/{photo_id}',
    dependencies=[Owner],
    response_class=FileResponse,
    responses=SERVED_PHOTO | NOT_FOUND,
)
def get_import_step_photo(
    conn: Connection, data_dir: DataDir, job_id: str, photo_id: str, v: PhotoVersion = None
) -> FileResponse:
    """Download a photo suggested for a step of an import in review. Cached for good only at its URL."""
    stored = imports_repo.get_step_photo(conn, job_id, photo_id).path
    return serve_photo(data_dir, stored, f'import {job_id} has no step photo {photo_id}', v)


@router.post('/{job_id}/step-photos/accept', dependencies=[Owner], responses=NOT_FOUND | IMPORT_READING)
def accept_import_step_photos(
    request: Request, conn: Connection, job_id: str, body: ImportStepPhotosAcceptIn
) -> ImportJobOut:
    """Use several of the photos suggested for the import's steps at once: the caller names them, since the steps in its
    form may be ahead of the stored draft. One that is gone is passed over.

    As accepting one, it leaves the draft and `updated_at` alone: edits not yet saved stand. 409 once saved.
    """
    imports_repo.accept_step_photos(conn, job_id, body.photo_ids)
    return _job_out(request, conn, job_id)


@router.post('/{job_id}/step-photos/{photo_id}/accept', dependencies=[Owner], responses=NOT_FOUND | IMPORT_READING)
def accept_import_step_photo(request: Request, conn: Connection, job_id: str, photo_id: str) -> ImportJobOut:
    """Use a photo suggested for a step: it is saved with the step it is on. 404 if there is none; 409 once saved."""
    imports_repo.accept_step_photo(conn, job_id, photo_id)
    return _job_out(request, conn, job_id)


@router.post(
    '/{job_id}/step-photos/{photo_id}/make-import-photo', dependencies=[Owner], responses=NOT_FOUND | IMPORT_READING
)
def make_step_photo_import_photo(
    request: Request, conn: Connection, data_dir: DataDir, job_id: str, photo_id: str
) -> ImportJobOut:
    """Use a photo suggested for a step, accepted or not, as the import's photo instead (#437): it is saved with the
    recipe, and is on no step any more. The photo the import had, and one still offered for it, are deleted.

    As accepting one, it leaves the draft and `updated_at` alone: edits not yet saved stand. 404 if there is none; 409
    once saved.
    """
    for replaced in imports_repo.make_step_photo_main(conn, job_id, photo_id):
        photos.remove(data_dir, replaced)  # only now that nothing refers to it
    return _job_out(request, conn, job_id)


@router.delete(
    '/{job_id}/step-photos/{photo_id}', dependencies=[Owner], status_code=204, responses=NOT_FOUND | IMPORT_READING
)
def dismiss_import_step_photo(conn: Connection, data_dir: DataDir, job_id: str, photo_id: str) -> Response:
    """Turn down a photo suggested for a step, or take back one accepted: its file is deleted. 204 if it was gone
    already; 409 once saved."""
    removed = imports_repo.dismiss_step_photo(conn, job_id, photo_id)
    if removed is not None:
        photos.remove(data_dir, removed)
    return Response(status_code=204)
