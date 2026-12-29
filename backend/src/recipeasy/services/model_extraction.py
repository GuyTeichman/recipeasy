"""Model extraction for an import job (#45): the document that is sent, one call at a time, and what a reply leaves.

`extract_job` is the one entry point, for the HTTP route and a batch command alike. A reply with several recipes
fills the job with the first and gives each further one a sibling job sharing the same original
(`extracted_from`); a variant names its base's job, and a line naming another recipe is offered it, never linked.

What is sent is exactly the job's original, or its text: a photo as stored (re-encoded, its metadata already
stripped), a PDF as uploaded (its own metadata included; to a model on this PC its scanned pages or its text, #442), a
page's readable text (never its markup), or the typed text. Nothing else: no other recipe, no catalogue, no setting
(the translation setting, #294, only picks which of the two prompts it is sent under). The reply is untrusted until
`model_draft.parse_reply` has checked it.
"""

import dataclasses
import hashlib
import itertools
import json
import logging
import math
import sqlite3
import threading
import time
import traceback
import unicodedata
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from recipeasy import batch_import, db, imports, locks, pdf_pages, photos
from recipeasy.config import Settings
from recipeasy.domain import draft as draft_schema
from recipeasy.domain import model_draft, schema_org, step_input_reading
from recipeasy.domain.errors import ConflictError, NotFoundError, UnreadableError
from recipeasy.domain.extractor import (
    DocumentRefusedError,
    ExtractionFailedError,
    Extractor,
    LocalExtractor,
    ModelDocument,
    ModelReply,
    PaidExtractor,
    Provider,
    ReadBy,
    cost_microusd,
)
from recipeasy.domain.html_text import page_text
from recipeasy.domain.ingredient_matching import fold
from recipeasy.domain.model_draft import RecipeName, StepPhotoBox
from recipeasy.domain.photo_box import PhotoBox
from recipeasy.domain.variant import clean_source
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories import settings as settings_repo
from recipeasy.repositories.imports import ImportJob, StepPhotoOffer
from recipeasy.services import model_budget, photo_suggestion
from recipeasy.services.import_capture import captured_steps, prepare_draft

log = logging.getLogger(__name__)

# The most parts a long PDF is sent in, so that a hostile one can't make it split, count and send without end.
MAX_PARTS = 50

Outcome = Literal['ok', 'invalid_output', 'no_recipe', 'refused', 'truncated']

NO_RECIPE = 'The model found no recipe in this file'
REFUSED = 'The model declined this file'
TRUNCATED = 'The recipe was too long for one extraction; fill in the rest by hand'
UNREADABLE = 'The model output could not be read: {}'
UNREADABLE_BUG = 'The model output could not be read'


# What holds the model (#583): an import's reading, tag suggestions, or another process on this data dir: a batch
# import (`recipeasy-batch-import`), or one that does not say (a server, or an older batch run).
BusyKind = Literal['import_reading', 'tag_suggestions', 'batch_import', 'other_process']
# Which program holds the lock file, as it writes it beside the lock.
Program = Literal['server', 'batch']

RUNNING = 'another extraction is running; try again when it finishes'
BATCH_RUNNING = 'a batch import on this PC is using the model; try again when it finishes'
OTHER_RUNNING = 'another program on this PC is using the model; try again when it finishes'


@dataclass(frozen=True)
class Busy:
    """What holds the model, and for how many whole seconds so far (None when it is not known); for a tag suggestion
    run (#584), the batch it is asking about, of how many."""

    kind: BusyKind
    import_id: str | None = None
    elapsed_s: int | None = None
    batch: int | None = None
    batches: int | None = None


class ExtractionRunningError(ConflictError):
    """Another extraction is running; this one was not started. `busy` says what holds the model, if it is known."""

    def __init__(self, message: str = RUNNING, busy: Busy | None = None) -> None:
        super().__init__(message)
        self.busy = busy


class HasDraftError(ConflictError):
    """The job already has a draft (or raw output) and replacing it was not asked for."""


class SiblingError(ConflictError):
    """The job was found in another job's original: that one is read again, never the sibling alone."""


class ChangedError(ConflictError):
    """The job changed (an edit, a save) while the model read it: the reply is not stored over the change."""


def build_extractor(settings: Settings, provider: Provider) -> Extractor:
    """One reader as the settings have it (`services.readers` keeps them); ExtractionFailedError if a price is missing.

    `Settings` refuses a Claude model of no known price only when Claude is the server's own choice.
    """
    if provider == 'anthropic':
        from recipeasy.providers.anthropic import AnthropicExtractor

        try:
            price = settings.anthropic_price()
        except KeyError:
            raise ExtractionFailedError(
                'failed',
                f'No price is known for {settings.anthropic_model}: set RECIPEASY_ANTHROPIC_PRICE_INPUT_USD and '
                '_OUTPUT_USD so the cost caps can work',
            ) from None
        key = settings.anthropic_api_key
        return AnthropicExtractor(
            model=settings.anthropic_model,
            price=price,
            api_key=key.get_secret_value() if key is not None else None,
            timeout_s=settings.model_timeout_s,
        )
    from recipeasy.providers.ollama import OllamaExtractor

    return OllamaExtractor(
        model=settings.ollama_model,
        text_model=settings.ollama_text_model,
        host=settings.ollama_host,
        timeout_s=settings.ollama_timeout_s,
    )


@dataclass(frozen=True)
class _Held:
    job_id: str
    kind: BusyKind
    since: float  # on the slot's monotonic clock
    batch: tuple[int, int] | None = None  # a tag suggestion run's batch, of how many (#584)


class ExtractionSlot:
    """At most one extraction at a time on this server, which job it is for, and since when (#583).

    `program` is what the lock file across processes says holds it: a batch run makes its own slot with 'batch'."""

    def __init__(self, *, program: Program = 'server', clock: Callable[[], float] = time.monotonic) -> None:
        self._lock = threading.Lock()
        self.program: Program = program
        self.clock = clock
        self.job_id: str | None = None
        self._held: _Held | None = None
        # Held for a background reading (#360) that has claimed its import: that reading's state, its end stored a
        # moment before its thread gives the slot back, then says whether the model is still at it (#565).
        self.reading = False

    @contextmanager
    def hold(self, job_id: str, *, kind: BusyKind = 'import_reading') -> Generator[None]:
        """Run the block as the one extraction; ExtractionRunningError at once if another is running."""
        if not self.take(job_id, kind=kind):
            raise ExtractionRunningError(busy=self.holder())
        try:
            yield
        finally:
            self.give_back()

    def take(self, job_id: str, *, kind: BusyKind = 'import_reading', batch: tuple[int, int] | None = None) -> bool:
        """Take the slot for `job_id` if it is free; False at once if not. A background reading (#360) takes it in the
        request and gives it back from its own thread, so it is a plain lock, which any thread may release. A tag
        suggestion run (#584) names the `batch` it asks about, of how many."""
        if not self._lock.acquire(blocking=False):
            return False
        self.reading = False
        self.job_id = job_id
        self._held = _Held(job_id, kind, self.clock(), batch)
        return True

    def give_back(self) -> None:
        """Free the slot `take` took."""
        self._held = None
        self.job_id = None
        self.reading = False
        self._lock.release()

    def holder(self) -> Busy | None:
        """What holds the slot now, and for how long; None while it is free. A look that may be a moment old."""
        held = self._held  # one read: the record is replaced whole, never changed
        if held is None:
            return None
        elapsed = max(0, math.floor(self.clock() - held.since))
        batch, batches = held.batch if held.batch is not None else (None, None)
        return Busy(held.kind, held.job_id if held.kind == 'import_reading' else None, elapsed, batch, batches)

    def busy_with(self, job_id: str) -> bool:
        """Whether the slot alone says the model is at `job_id`: held for it, and not by a claimed reading."""
        # Without the lock, a look that may be a moment old either way: `reading` first, as `give_back` clears `job_id`
        # before it. A reading marked interrupted at shutdown (`ReadingJobs.stop`) while its thread still holds the
        # slot is shown ended, as it is.
        reading = self.reading
        return not reading and self.job_id == job_id


LOCK_FILENAME = '.recipeasy-extraction.lock'
# Written beside the lock by whoever holds it (#583): which program, since when, so that another can say so. Read only
# while the lock is held; removed when it is let go. Not data: nothing else reads it, and a backup leaves it out.
HOLDER_FILENAME = '.recipeasy-extraction.holder'


def wall_clock() -> datetime:
    """Now, in UTC: the one clock two processes share."""
    return datetime.now(UTC)


@contextmanager
def across_processes(data_dir: Path, *, program: Program = 'server') -> Generator[None]:
    """One extraction at a time on this data dir, whatever process runs it (the server, a batch run): an OS lock
    on a file in the data dir, let go if the process dies. ExtractionRunningError at once if another holds it, saying
    what holds it as far as its holder file tells (`other_holder`)."""
    try:
        with locks.exclusive_file(data_dir / LOCK_FILENAME):
            _remove_holder(data_dir)  # a leftover (a crash's) must not speak for this holder if the write fails
            _write_holder(data_dir, program)
            try:
                yield
            finally:
                _remove_holder(data_dir)
    except locks.LockHeldError as exc:
        busy = other_holder(data_dir)
        message = BATCH_RUNNING if busy.kind == 'batch_import' else OTHER_RUNNING
        raise ExtractionRunningError(message, busy) from exc


def _write_holder(data_dir: Path, program: Program) -> None:
    record = json.dumps({'program': program, 'started_at': wall_clock().isoformat()})
    path = data_dir / HOLDER_FILENAME
    try:
        path.write_text(record, encoding='utf-8')
    except OSError:  # only what a refusal says is lost: the lock itself is held
        log.warning('could not write %s', path, exc_info=True)


def _remove_holder(data_dir: Path) -> None:
    try:
        (data_dir / HOLDER_FILENAME).unlink(missing_ok=True)
    except OSError:
        log.warning('could not remove %s', data_dir / HOLDER_FILENAME, exc_info=True)


# Longer than any model call holds the lock: a holder file older than this is a leftover, not believed.
MAX_HELD_S = 24 * 60 * 60


def other_holder(data_dir: Path) -> Busy:
    """What another process holding the lock says it is: a batch import, or another program, with how long it has
    held it. A holder that wrote nothing readable (an older version, a crash's leftover) is another program, of no known
    start; so is one that says it began over a day ago (`MAX_HELD_S`)."""
    unknown = Busy('other_process')
    try:
        record = json.loads((data_dir / HOLDER_FILENAME).read_text(encoding='utf-8'))
        started = datetime.fromisoformat(record['started_at'])
        program = record['program']
    except (OSError, ValueError, TypeError, KeyError):
        return unknown
    if started.tzinfo is None:
        return unknown
    elapsed = max(0, math.floor((wall_clock() - started).total_seconds()))
    if elapsed > MAX_HELD_S:  # no model call takes a day: a leftover the holder could not replace, not its record
        return unknown
    return Busy('batch_import' if program == 'batch' else 'other_process', None, elapsed)


@contextmanager
def one_at_a_time(
    slot: ExtractionSlot, data_dir: Path, what: str, *, kind: BusyKind = 'import_reading'
) -> Generator[None]:
    """Run the block as the one use of the model, on this server and across processes on this data dir; `what` is the
    import being read, or a name for a call about none, of `kind`. ExtractionRunningError at once if another runs."""
    with slot.hold(what, kind=kind), across_processes(data_dir, program=slot.program):
        yield


def settle_abandoned(
    conn: sqlite3.Connection, data_dir: Path, *, interrupt: Callable[[sqlite3.Connection], object] | None = None
) -> int:
    """Settle, at their reservation, the paid calls a crash left pending; how many. Only while no extraction is
    running on this data dir (the lock is free): a batch run mid-call elsewhere keeps its row to settle itself.
    `interrupt` runs first, lock or not: the server marks its readings left going on as interrupted (#360). Only the
    server claims a reading (a batch run never does), so one left going on at its start is its own, ended."""
    if interrupt is not None:
        interrupt(conn)
    try:
        with locks.exclusive_file(data_dir / LOCK_FILENAME):
            pdf_pages.sweep(data_dir)  # a private PDF's copy left mid-split
            return model_budget.settle_abandoned(conn)
    except locks.LockHeldError:
        return 0


def document_for(job: ImportJob, data_dir: Path, *, translate: bool = False) -> ModelDocument:
    """The document a job sends: its original as stored, or a page's readable text, to be translated into English or
    not (#294). NotFoundError if it is gone."""
    path = imports.locate(data_dir, job.original_path)
    if path is None:
        raise NotFoundError(f'the original of import {job.id} is missing')
    data = path.read_bytes()
    if job.media_type == 'application/pdf':
        return ModelDocument('pdf', job.media_type, data=data, translate=translate)
    if job.media_type.startswith('image/'):
        return ModelDocument('image', job.media_type, data=data, translate=translate)
    if job.media_type == 'text/plain':
        text = data.decode('utf-8', errors='replace')
    else:
        # A page: its title and body as plain text, with every tag, script and style removed.
        text = page_text(schema_org.decode_page(data, job.charset))
    # Cleaned like any draft string (control and direction characters out), then inside the delimiters every
    # provider sends text in: wrapped here, once, so no provider can forget it.
    wrapped = model_draft.wrap_text(draft_schema.clean_text(text))
    return ModelDocument('text', 'text/plain', text=wrapped, translate=translate)


def likely_usd(
    conn: sqlite3.Connection, data_dir: Path, job_id: str, extractor: Extractor, budget: model_budget.Budget
) -> float | None:
    """What reading an import usually costs, worked out here from its original: nothing is sent, and a PDF is not
    opened. A long PDF counts each part it would go in, with its own prompt and reply. None for a local model (free).
    NotFoundError if there is no such import, or its original is gone."""
    if extractor.local:
        return None
    paid: PaidExtractor = extractor  # pyright: ignore[reportAssignmentType]  # not local, so paid: the one other kind
    document = document_for(imports_repo.get_job(conn, job_id), data_dir)
    parts = 1
    if document.kind == 'text':
        content = math.ceil(len(document.text) / 2)  # a token is 2 characters or more
    elif document.kind == 'pdf':
        pages = batch_import.estimate_pdf_pages(document.data)
        content = pages * batch_import.PDF_PAGE_TOKENS
        per_request = max(paid.max_pdf_pages, 2)
        by_pages = math.ceil((pages - 1) / (per_request - 1))
        parts = max(1, math.ceil(content / budget.max_input_tokens), by_pages, _parts_by_size(paid, document))
    else:
        content = batch_import.PHOTO_TOKENS
    tokens_in = parts * batch_import.PROMPT_TOKENS + content
    tokens_out = parts * model_budget.TYPICAL_OUTPUT_TOKENS
    # Then the step inputs, asked over the draft read (#484): once, for the one recipe most readings find.
    likely = cost_microusd(paid.price, tokens_in, tokens_out) + model_budget.likely_step_inputs_microusd(paid.price)
    return float(model_budget.usd(likely))


@dataclass(frozen=True)
class ReadReply:
    """What a reply leaves: drafts (each with its base's index), or raw text and its problem, or a problem."""

    outcome: Outcome
    drafts: tuple[dict[str, Any], ...] = ()
    bases: tuple[int | None, ...] = ()
    notes: tuple[str | None, ...] = ()  # what the cook must know beside each draft (a variant, text cut)
    photos: tuple[PhotoBox | None, ...] = ()  # where each recipe's dish photo is, as the model said (#220)
    step_photos: tuple[tuple[StepPhotoBox, ...], ...] = ()  # and where each recipe's step photos are (#310)
    read_by: tuple[ReadBy | None, ...] = ()  # who read each draft (#462): the parts of a PDF may differ
    # (recipe, from 1; what; why) for each box refused as read (#246)
    refused_photos: tuple[tuple[int, str, str], ...] = ()
    raw: str | None = None
    problem: str | None = None
    left_out: str | None = None  # of a reading with no draft, the pages it was not sent (#585), said after `problem`


def read_reply(reply: ModelReply, *, translated: bool = False) -> ReadReply:
    """A reply checked and mapped into drafts (version 1); anything that fails is kept as raw text with why. Only a
    `translated` reading's drafts say what language they were translated from (#294)."""
    if reply.stop == 'refusal':
        return ReadReply('refused', problem=REFUSED)
    if reply.stop == 'max_tokens':
        return ReadReply('truncated', raw=reply.text, problem=TRUNCATED)
    try:
        parsed = model_draft.parse_reply(reply.text, translated=translated)
        drafts = model_draft.drafts_from_reply(parsed)
    except (model_draft.ModelReplyError, draft_schema.DraftError) as exc:
        return ReadReply('invalid_output', raw=reply.text, problem=UNREADABLE.format(exc))
    except Exception as exc:  # a bug in our reading: the reply, paid for, is still kept for the cook
        # The frames only, never the exception's message, which may quote the reply.
        frames = ''.join(traceback.format_tb(exc.__traceback__))
        log.error('a model reply could not be read: %s\n%s', type(exc).__name__, frames)
        return ReadReply('invalid_output', raw=reply.text, problem=UNREADABLE_BUG)
    if not drafts:
        return ReadReply('no_recipe', problem=NO_RECIPE)
    bases = tuple(model_draft.variant_base(parsed, index) for index in range(len(drafts)))
    notes = tuple(model_draft.review_note(parsed, index) for index in range(len(drafts)))
    boxes = tuple(recipe.photo for recipe in parsed.recipes)
    refused: list[tuple[int, str, str]] = []
    for n, recipe in enumerate(parsed.recipes, 1):
        refused += [(n, 'dish', recipe.photo_problem)] if recipe.photo_problem else []
        refused += [(n, 'step', why) for why in recipe.step_photo_problems]
    return ReadReply(
        'ok',
        drafts=tuple(drafts),
        bases=bases,
        notes=notes,
        photos=boxes,
        step_photos=tuple(recipe.step_photos for recipe in parsed.recipes),
        refused_photos=tuple(refused),
    )


@dataclass(frozen=True)
class Extracted:
    """What an extraction left: its outcome, the jobs holding its drafts (this job first), and any problem."""

    outcome: Outcome
    job_ids: list[str]
    problem: str | None


# Where a reading keeps what it sends, beside its replies (never a digest: those are hex).
PLAN = '_plan'
RetrySends = Literal['nothing', 'steps', 'original']


class KeptReplies:
    """The replies of one background reading (#360), kept on its import as they arrive, by a digest of what was sent.

    Kept before they are parsed, so that a failure after one arrived (a bug, a crash, the server stopping) is tried
    again from it, with no second call or charge. A request is the same one when everything sent is: reader, model,
    prompt choice and document.
    """

    def __init__(self, conn: sqlite3.Connection, job_id: str) -> None:
        self._conn, self._job_id = conn, job_id
        self._replies = imports_repo.kept_replies(conn, job_id)

    @staticmethod
    def key(extractor: Extractor, document: ModelDocument) -> str:
        """A digest of everything a call sends."""
        digest = hashlib.sha256()
        said = {
            'provider': extractor.provider,
            'model': getattr(extractor, 'model', None),
            'text_model': getattr(extractor, 'text_model', None),
            'kind': document.kind,
            'media_type': document.media_type,
            'translate': document.translate,
            'task': document.task,
        }
        digest.update(json.dumps(said, sort_keys=True, default=str).encode())
        for part in (document.data, document.text.encode('utf-8', 'surrogatepass'), *document.pages):
            digest.update(len(part).to_bytes(8, 'big'))
            digest.update(part)
        return digest.hexdigest()

    def get(self, extractor: Extractor, document: ModelDocument) -> ModelReply | None:
        """The reply kept for this very request, or None."""
        found = self._replies.get(self.key(extractor, document))
        if not isinstance(found, dict):
            return None
        try:
            fields: dict[str, Any] = {**found, 'translated_by': tuple(found.get('translated_by', ()))}
            return ModelReply(**fields)
        except TypeError:  # kept by another version, of another shape: sent again
            return None

    def check_running(self) -> None:
        """ReadingStoppedError if the reading was stopped (marked failed) or its import is gone."""
        try:
            running = imports_repo.get_reading(self._conn, self._job_id).state == 'running'
        except NotFoundError:
            running = False
        if not running:
            raise imports_repo.ReadingStoppedError(f'the reading of import {self._job_id} was stopped')

    def put(self, extractor: Extractor, document: ModelDocument, reply: ModelReply) -> None:
        """Keep a reply that just arrived, in its own short write."""
        stored = dataclasses.asdict(reply)
        key = self.key(extractor, document)
        imports_repo.keep_reply(self._conn, self._job_id, key, stored)
        self._replies[key] = stored

    @staticmethod
    def said(extractor: Extractor, translate: bool) -> dict[str, Any]:
        """What a retry must ask as this reading did for its kept replies to stand: reader, models, prompt."""
        return {
            'provider': extractor.provider,
            'model': getattr(extractor, 'model', None),
            'text_model': getattr(extractor, 'text_model', None),
            'translate': translate,
        }

    def plan(self, extractor: Extractor, translate: bool, documents: list[ModelDocument]) -> None:
        """Keep what this reading sends, once its parts are known: a retry is free only if all of it was answered."""
        plan = {'said': self.said(extractor, translate), 'parts': [self.key(extractor, d) for d in documents]}
        self._put_plan(plan | {'steps': False})

    def steps_asked(self) -> None:
        """Note that each draft's step-inputs question (#484) was asked: a retry from here asks nothing more."""
        plan = self._replies.get(PLAN)
        if isinstance(plan, dict):
            self._put_plan(plan | {'steps': True})

    def _put_plan(self, plan: dict[str, Any]) -> None:
        try:
            imports_repo.keep_reply(self._conn, self._job_id, PLAN, plan)
        except Exception:  # noqa: BLE001 - only what a retry would say it costs depends on it, and says more then
            log.exception('the plan of a reading could not be kept')
            return
        self._replies[PLAN] = plan

    @classmethod
    def retry_sends(cls, replies: dict[str, Any], extractor: Extractor, translate: bool) -> RetrySends:
        """What trying a failed reading again sends now (#360): `nothing` when every reply it needs is kept, for the
        same reader, models and prompt; `steps` when only the step-inputs question is left; `original` otherwise."""
        plan = replies.get(PLAN)
        if not isinstance(plan, dict):
            return 'original'
        plan = cast(dict[str, Any], plan)  # decoded JSON: an object's keys are strings
        if plan.get('said') != cls.said(extractor, translate):
            return 'original'
        parts = plan.get('parts')
        if not isinstance(parts, list) or not parts:
            return 'original'
        if not all(isinstance(replies.get(key), dict) for key in cast(list[Any], parts)):  # decoded JSON, as the plan
            return 'original'
        return 'nothing' if plan.get('steps') is True else 'steps'


def extract_job(
    conn: sqlite3.Connection,
    data_dir: Path,
    job_id: str,
    extractor: Extractor,
    *,
    slot: ExtractionSlot,
    replace: bool = False,
    budget: model_budget.Budget | None = None,
) -> Extracted:
    """Send a job's original (or its text) to the model and store what comes back on the job, and on new siblings.

    Raises, leaving the job as it was: ExtractionRunningError while another runs; NotFoundError (no job, or its
    original is gone); ConflictError once saved; HasDraftError if it has a draft or raw output and `replace` is
    False; `DocumentRefusedError` if the provider will not take it; `ExtractionFailedError` if the call failed.
    With `replace`, the siblings an earlier extraction made that are still in review are discarded.

    A paid (cloud) provider needs `budget`: the call's exact input is counted (free) and its worst case reserved
    against the caps before it is sent, raising `model_budget.OverLimitError` or `BudgetExceededError` unsent.
    """
    if not extractor.local and budget is None:
        raise ValueError('a paid model needs a budget: pass budget=Budget.from_settings(settings)')
    with one_at_a_time(slot, data_dir, job_id):
        return read_held(conn, data_dir, job_id, extractor, replace=replace, budget=budget)


def check_readable(job: ImportJob, *, replace: bool) -> None:
    """Raise why the job may not be read now, as `extract_job` says; nothing is sent or written."""
    if job.status != 'review':
        raise ConflictError(f'import {job.id} has already been saved')
    if job.extracted_from is not None:
        raise SiblingError(f'import {job.id} was found in import {job.extracted_from}; read that one again instead')
    if job.draft_version is not None and job.draft_version != draft_schema.DRAFT_VERSION:
        raise UnreadableError(f'the draft of import {job.id} was written by a newer Recipeasy; it is not overwritten')
    if not replace and (job.draft_version is not None or job.draft_raw is not None):
        raise HasDraftError(f'import {job.id} already has a draft; replace it to extract again')


def read_held(
    conn: sqlite3.Connection,
    data_dir: Path,
    job_id: str,
    extractor: Extractor,
    *,
    replace: bool = False,
    budget: model_budget.Budget | None = None,
    kept: KeptReplies | None = None,
) -> Extracted:
    """`extract_job`'s work, with the extraction slot and its file lock already held by the caller.

    With `kept` (a reading run as a background job, #360), each reply is kept the moment it arrives, and one kept for
    the same request before is read again instead of sending it; what is read is stored only while that reading is
    still running (`imports_repo.finish_reading`), and marks it done in the same transaction.
    """
    if not extractor.local and budget is None:
        raise ValueError('a paid model needs a budget: pass budget=Budget.from_settings(settings)')
    job = imports_repo.get_job(conn, job_id)
    check_readable(job, replace=replace)
    has_draft = job.draft_version is not None or job.draft_raw is not None
    before = imports_repo.draft_state(conn, job_id)
    # Read now, so a reading is sent under the prompt the setting names when it starts (#294).
    document = document_for(job, data_dir, translate=settings_repo.translate_imports(conn))
    if _parts_by_size(extractor, document) == 1 and not (extractor.local and document.kind == 'pdf'):
        extractor.check(document)  # else each part is checked as it is split off, or read out of the PDF
    parts = _parts(extractor, document, data_dir, budget)
    if kept is not None:
        kept.plan(extractor, document.translate, [part.document for part in parts])
    reads: list[tuple[Part, ReadReply]] = []
    stopped: str | None = None
    for part in parts:
        try:
            reads.append((part, _read_part(conn, extractor, part, job_id, budget, kept)))
        except (ExtractionFailedError, model_budget.BudgetExceededError) as exc:
            if not any(read.outcome == 'ok' for _, read in reads):
                raise
            if isinstance(exc, ExtractionFailedError) and exc.kind == 'auth':
                # The draft says it plainly; whoever runs the server needs the setting (#477).
                log.warning('import %s: model call refused part-way: %s', job_id, exc.for_server)
            # Some parts are read and paid for: keep them, and say which pages were not.
            stopped = (
                f'Pages {part.first}–{parts[-1].last} were not read: {str(exc).rstrip(".")}. '
                'Reading the import again reads all of it.'
            )
            break
    read = _join(reads, stopped)
    # Matched and suggested before the transaction (it reads the catalogue), then each draft's step inputs asked
    # of the same model (#484): what it answers only adds to the rules' suggestions, and its failure loses nothing.
    drafts = [prepare_draft(conn, job.id, draft) for draft in read.drafts]
    if kept is not None:
        kept.check_running()  # a reading stopped meanwhile asks nothing more, at a cost
    drafts = [_with_step_inputs(conn, extractor, draft, job.id, budget, kept) for draft in drafts]
    if kept is not None:
        kept.steps_asked()
    # Cut before the transaction (the PDF worker may take a while); deleted again if nothing comes to own them.
    suggested = _suggested_photos(document, read, data_dir, job_id)
    try:
        return _store(
            conn, data_dir, job, read, drafts, before=before, has_draft=has_draft, suggested=suggested,
            reading=kept is not None,
        )  # fmt: skip
    except BaseException:
        for found in suggested or []:
            for path in found.paths:
                photos.remove(data_dir, path)
        raise


# How long cutting the photos of one reading may go on (each PDF worker run has its own limit, a page needs
# two): past it, the boxes left give no suggestion and the reading is stored all the same.
PHOTO_BUDGET_S = 120.0


@dataclass(frozen=True)
class Suggested:
    """The photos cut for one draft, already stored: its dish (#220), and its steps' (#310)."""

    dish: str | None
    steps: list[StepPhotoOffer]

    @property
    def paths(self) -> list[str]:
        """Every file of it."""
        return ([] if self.dish is None else [self.dish]) + [offer.path for offer in self.steps]


def _suggested_photos(document: ModelDocument, read: ReadReply, data_dir: Path, job_id: str) -> list[Suggested] | None:
    """The photos cut for each draft, stored, by draft; None for a text document, whose suggestions (from its page, at
    capture) a reading leaves alone. A box that gives none is logged with why (#246). Every dish is cut before any
    step, all within one budget, and the steps' in page order, so that a page's image is not read again for each box."""
    if document.kind not in ('image', 'pdf') or not document.data:
        return None
    stored: list[str] = []
    reads = photo_suggestion.PdfReads()  # each page read by the worker once
    started, stopped = time.monotonic(), False

    def cut(box: PhotoBox, recipe: int, what: str) -> str | None:
        nonlocal stopped
        if not stopped and time.monotonic() - started >= PHOTO_BUDGET_S:
            stopped = True  # each worker run has its own time limit; this bounds them all, before the store
            log.info('import %s: no more photos cut: past the %.0f s budget', job_id, PHOTO_BUDGET_S)
        if stopped:
            return None
        try:
            if document.kind == 'image':
                prepared = photo_suggestion.from_photo(document.data, box)
            else:
                prepared = photo_suggestion.from_pdf(document.data, box, data_dir, reads)
            stored.append(photos.save(data_dir, prepared))
            return stored[-1]
        except photo_suggestion.NoSuggestion as exc:
            log.info('import %s: recipe %d: no %s cut: %s', job_id, recipe, what, exc)
        except Exception:  # a suggestion is optional: the reading, paid for, is stored all the same
            log.warning('a photo of an import could not be cut', exc_info=True)
        return None

    try:
        dishes = [box and cut(box, n, 'dish photo') for n, box in enumerate(read.photos, 1)]
        wanted = [(n, i, photo) for n, boxes in enumerate(read.step_photos) for i, photo in enumerate(boxes)]
        cuts = {
            (n, i): cut(photo.box, n + 1, f'photo of step {photo.step + 1}')
            for n, i, photo in sorted(wanted, key=lambda entry: entry[2].box.page or 0)
        }
        steps: list[list[StepPhotoOffer]] = [[] for _ in read.step_photos]
        for n, i, photo in wanted:  # offered in the order the model gave
            if (path := cuts[n, i]) is not None:
                steps[n].append(StepPhotoOffer(photo.step, path, photo.best_guess))
    except BaseException:
        for path in stored:
            photos.remove(data_dir, path)
        raise
    return [Suggested(dish, offers) for dish, offers in zip(dishes, steps, strict=True)]


@dataclass(frozen=True)
class Part:
    """What one call sends: the whole document, or pages `first` to `last` of a long PDF; its counted input."""

    document: ModelDocument
    first: int | None = None
    last: int | None = None
    tokens: int | None = None  # counted for a paid model; None for a local one
    note: str | None = None  # what the cook must know of what was sent (#442), in the app's own words
    # The pages of a scan that were not sent (#585): beside every draft, as any of them may go on past them, or beside
    # a reading that found none.
    left_out: str | None = None


def _parts(
    extractor: Extractor, document: ModelDocument, data_dir: Path, budget: model_budget.Budget | None
) -> list[Part]:
    """The calls to make: the whole document, or for a paid model a long PDF in parts; checked against the caps. For a
    local model a PDF goes as its text or its scanned pages (`local_part`).

    A PDF is opened (pdf_pages, in its own process) only when it must be: when it is over the input a request may
    send, or the API will not count it whole (over its page limit). Parts share their edge page, so a recipe running
    across it is whole in one of them. OverLimitError, unsent, if a part or all of them are over a per-import cap.
    """
    if extractor.local or budget is None:
        if document.kind != 'pdf':
            return [Part(document)]
        local: LocalExtractor = extractor  # pyright: ignore[reportAssignmentType]  # local: `read_held` refuses a paid one with no budget
        part = local_part(document, data_dir, max_scans=local.max_scan_pages)
        extractor.check(part.document)
        return [part]
    paid: PaidExtractor = extractor  # pyright: ignore[reportAssignmentType]  # not local, so paid: the one other kind
    pricing = model_budget.CallPricing(paid.price, paid.fallback_price)
    whole: int | None = None
    refused: ExtractionFailedError | None = None
    by_size = _parts_by_size(paid, document)
    if by_size == 1:  # a PDF too large to send whole is never counted whole either: the count is a request too
        try:
            whole = paid.count_input_tokens(document)
        except ExtractionFailedError as exc:
            if document.kind != 'pdf' or exc.kind != 'failed':
                raise
            refused = exc
        else:
            if document.kind != 'pdf' or whole <= budget.max_input_tokens:
                model_budget.check_import(budget, pricing, whole)
                return [Part(document, tokens=whole)]
    try:
        pages = pdf_pages.count(document.data, data_dir)
    except pdf_pages.PdfPagesError as exc:
        if refused is not None and exc.unreadable:
            raise refused from None  # not a PDF we can read either: the API's answer says more
        if refused is None:
            model_budget.check_import(budget, pricing, whole or 0)  # over the input limit: says so
        raise DocumentRefusedError(f'{exc}, so it could not be sent in parts') from exc
    ranges = _even_ranges(pages, paid.max_pdf_pages, whole, budget.max_input_tokens, min_parts=by_size)
    try:
        parts = _fit(paid, document.data, ranges, data_dir, budget, pricing, translate=document.translate)
    except pdf_pages.PdfPagesError as exc:
        raise DocumentRefusedError(f'{exc}, so it could not be sent in parts') from exc
    model_budget.check_parts(budget, pricing, [part.tokens or 0 for part in parts])
    return parts


DROPPED_CHARACTER = (
    'The PDF does not say what one of its characters is. It was taken for an icon, but may be a fraction: check for an '
    'ingredient with no amount.'
)
FIRST_PAGES = (
    'Only pages 1–{last} of {total} were read: the recipe may go on after page {last}, so check it against the '
    'original, or read it with Claude.'
)
UNREAD_PICTURES = (
    'Read from the text of the PDF: anything written only in its pictures is not here, and a small one may be a '
    'fraction. Check the amounts.'
)


def local_part(document: ModelDocument, data_dir: Path, *, max_scans: int) -> Part:
    """A PDF as a model takes it that reads only pictures and text (#442): the picture each page is, when every page is
    a scan, or its text, when every page has some. Read in the PDF worker; nothing is rendered.

    Whole or not at all, but for a scan of more than `max_scans` pages: its first `max_scans` are sent, and
    `left_out` names the pages that are not (#585). DocumentRefusedError for a PDF of both kinds, with a page that is
    neither (blank ones aside) or a scan whose picture cannot be read (of those to be sent). It names the pages it is
    refused for.
    """
    try:
        pages = pdf_pages.read_pages(document.data, data_dir, max_scans=max_scans)
    except pdf_pages.PdfPagesError as exc:
        raise DocumentRefusedError(f'{exc}, so the local model was sent nothing') from exc
    used = [(number, page) for number, page in enumerate(pages, 1) if not page.blank]
    left_out = None
    if len(used) > max_scans and all(page.scanned for _, page in used):
        # Only a scan is cut: a mix of scans and text is refused below, whatever its length. The worker read the
        # pictures of the first `max_scans` scans; the rest of the checks are of those alone.
        used = used[:max_scans]
        left_out = FIRST_PAGES.format(last=used[-1][0], total=len(pages))
    scans = [page.scan for _, page in used if page.scan is not None]
    if used and len(scans) == len(used):
        try:
            pictures = tuple(photos.prepare(scan).data for scan in scans)
        except photos.PhotoError as exc:
            raise DocumentRefusedError(f'a scanned page could not be read: {exc}') from exc
        return Part(dataclasses.replace(document, kind='scan', data=b'', pages=pictures), left_out=left_out)
    cut = sum(len(page.text) for _, page in used) >= pdf_pages.MAX_PAGE_TEXT  # far too long: `check` says so
    odd = next((number for number, page in used if page.odd), None)
    if odd is not None and not cut:
        raise DocumentRefusedError(
            f'page {odd} has a character this PDF does not give the meaning of, which may be a fraction in an amount: '
            'read it with Claude, or import a photo of each page'
        )
    # Why it is not read: a page that is neither, a scan beside pages of text, or a scan whose picture is not plain.
    neither = [number for number, page in used if not page.text and not page.scanned and not cut]
    scanned = [number for number, page in used if page.scanned and not cut]
    unread = [number for number, page in used if page.scanned and page.scan is None and not cut]
    if neither or not used or (scanned and len(scanned) < len(used)):
        if not used:
            why = 'it has no page with anything on it'
        elif neither:
            why = _pages(neither, 'is neither', 'are neither')
        else:  # a picture, not a scan: it may be a small one alone on its page
            why = _pages(scanned, 'is a picture and the rest text', 'are pictures and the rest text')
        raise DocumentRefusedError(
            f'the local model reads a PDF whose pages are all scans or all text, and here {why}: read it with Claude, '
            'or import a photo of each page'
        )
    if unread:
        raise DocumentRefusedError(
            _pages(unread, 'is a scan whose picture', 'are scans whose pictures')
            + ' could not be read: read it with Claude, or import a photo of each page'
        )
    written = '\n\n'.join(page.text for _, page in used)
    if is_right_to_left(written):
        raise DocumentRefusedError(
            'the text of this PDF is written from right to left, and a PDF does not say where the numbers in such text '
            'belong: import the web page by its address, or a photo of each page'
        )
    text = model_draft.wrap_text(draft_schema.clean_text(written))
    notes = [UNREAD_PICTURES] if any(page.pictures for _, page in used) else []
    if any(page.dropped for _, page in used):
        notes.append(DROPPED_CHARACTER)
    note = ' '.join(notes) or None
    return Part(dataclasses.replace(document, kind='text', media_type='text/plain', data=b'', text=text), note=note)


def _pages(numbers: list[int], one: str, many: str) -> str:
    """'page 3 is …', 'pages 1 and 2 are …', and of more than five 'pages 1, 2, 3, 4, 5 and more are …'."""
    if len(numbers) == 1:
        return f'page {numbers[0]} {one}'
    named = [str(n) for n in numbers[:5]]
    listed = f'{", ".join(named)} and more' if len(numbers) > 5 else f'{", ".join(named[:-1])} and {named[-1]}'
    return f'pages {listed} {many}'


def is_right_to_left(text: str) -> bool:
    """Whether a tenth or more of the letters are Hebrew, Arabic or the like: a PDF holds those as they lie on the page,
    in pieces, so "2 כוסות קמח (280 גרם)" can come out with its amounts moved."""
    letters = [unicodedata.bidirectional(char) in ('R', 'AL') for char in text if char.isalpha()]
    return sum(letters) * 10 >= max(len(letters), 1)


def _parts_by_size(extractor: Extractor, document: ModelDocument) -> int:
    """How many parts a PDF's bytes alone call for, at the least: 1 unless it is over what one request may carry."""
    limit = None if extractor.local else getattr(extractor, 'max_pdf_bytes', None)
    if document.kind != 'pdf' or limit is None or document.size <= limit:
        return 1
    return math.ceil(document.size / limit)


def _even_ranges(
    pages: int, per_request: int, tokens: int | None, max_tokens: int, *, min_parts: int = 1
) -> list[tuple[int, int]]:
    """Page ranges of about equal length, each sharing its last page with the next, as few as the limits allow."""
    if pages == 1:
        return [(1, 1)]
    if per_request < 2:
        raise ValueError('parts share a page, so a request must take at least 2 pages')
    by_pages = 1 if pages <= per_request else math.ceil((pages - 1) / (per_request - 1))
    by_tokens = math.ceil(tokens / max_tokens) if tokens else 1
    count = min(max(by_pages, by_tokens, min_parts), pages - 1)
    edges = [1 + round(index * (pages - 1) / count) for index in range(count + 1)]
    return list(itertools.pairwise(edges))


def _fit(
    extractor: PaidExtractor,
    data: bytes,
    ranges: list[tuple[int, int]],
    data_dir: Path,
    budget: model_budget.Budget,
    pricing: model_budget.CallPricing,
    *,
    translate: bool = False,
) -> list[Part]:
    """Split the PDF into `ranges`, count each part, and halve any still over the input or byte limit until all fit.

    Bounded: never more than MAX_PARTS parts, each page range counted once, and halving stops as soon as what is
    already counted (a part over the limit costs at least what it would whole) could not fit the import cap.
    """
    max_tokens = budget.max_input_tokens
    fitted: dict[tuple[int, int], Part] = {}
    pending = ranges
    while pending:
        if len(fitted) + len(pending) > MAX_PARTS:
            raise model_budget.OverLimitError(
                f'it would take more than {MAX_PARTS} parts to send; one import may send at most {MAX_PARTS} '
                '(RECIPEASY_MODEL_MAX_INPUT_TOKENS sets how large a part may be)'
            )
        over: list[tuple[int, int, int]] = []
        for (first, last), part in zip(pending, pdf_pages.split(data, pending, data_dir), strict=True):
            document = ModelDocument('pdf', 'application/pdf', data=part, translate=translate)
            if extractor.max_pdf_bytes is not None and len(part) > extractor.max_pdf_bytes and first != last:
                over.append((first, last, 0))  # too large to send, so to count: halved, its tokens not yet known
                continue
            extractor.check(document)  # a single page too large to send is refused here
            tokens = extractor.count_input_tokens(document)
            if tokens <= max_tokens:
                fitted[first, last] = Part(document, first, last, tokens)
            elif first == last:
                raise model_budget.OverLimitError(
                    f'page {first} alone is {tokens:,} tokens; one request may send at most {max_tokens:,} '
                    '(RECIPEASY_MODEL_MAX_INPUT_TOKENS)'
                )
            else:
                over.append((first, last, tokens))
        lower_bound = [part.tokens or 0 for part in fitted.values()] + [tokens for _, _, tokens in over]
        model_budget.check_total(budget, pricing, lower_bound)
        halves: list[tuple[int, int]] = []
        for first, last, _ in over:
            middle = (first + last) // 2
            for half in ((first, first), (last, last)) if last - first == 1 else ((first, middle), (middle, last)):
                inside = any(a <= half[0] and half[1] <= b for a, b in fitted)
                if not inside and half not in halves:
                    halves.append(half)
        pending = halves
    return [fitted[key] for key in sorted(fitted)]


def charged_call[Read](
    conn: sqlite3.Connection,
    extractor: Extractor,
    document: ModelDocument,
    *,
    tokens: int | None,
    job_id: str | None,
    budget: model_budget.Budget | None,
    read: Callable[[ModelReply], tuple[Read, Outcome]],
    kept: KeptReplies | None = None,
) -> tuple[ModelReply, Read, Outcome]:
    """Send one document, its worst case reserved first for a paid model and settled after; the reply, and what `read`
    makes of it, with the outcome the ledger records.

    Every call to a model goes through here, whatever it asks. `tokens` is the exact input, counted for a paid model
    and None for a local one. Hold the extraction slot (`one_at_a_time`) around it.

    With `kept` (#360), the reply is kept the moment it arrives, before `read` parses it; and a reply kept for this very
    request is read instead of sending it, with nothing reserved or charged (`tokens` is then not needed).
    """
    if kept is not None and (reply := kept.get(extractor, document)) is not None:
        found, outcome = read(reply)
        return reply, found, outcome
    usage_id = None
    if not extractor.local:
        if budget is None or tokens is None:
            raise ValueError('a paid call needs a budget and its counted input')
        paid: PaidExtractor = extractor  # pyright: ignore[reportAssignmentType]  # not local, so paid: the one other kind
        pricing = model_budget.CallPricing(paid.price, paid.fallback_price)
        usage_id = model_budget.reserve(conn, budget, pricing, paid.provider, paid.model, tokens, job_id, document.task)
    try:
        reply = extractor.extract(document)
    except ExtractionFailedError as exc:
        if usage_id is not None:
            # Refused at the door (key, rate limit, a bad request), or failed before any output: not charged. No
            # answer (a time-out, a reply cut off): it may have been read and charged, so its reservation stands.
            cost = None if exc.kind == 'unreachable' else 0
            model_budget.settle(conn, usage_id, cost_microusd=cost, input_tokens=None, output_tokens=None,
                                outcome='error')  # fmt: skip
        raise
    except BaseException:
        if usage_id is not None:
            model_budget.settle(conn, usage_id, cost_microusd=None, input_tokens=None, output_tokens=None,
                                outcome='error')  # fmt: skip
        raise
    if kept is not None:
        try:
            kept.put(extractor, document, reply)
        except Exception:  # noqa: BLE001 - keeping it is for a retry: the reply, paid for, is read all the same
            log.exception('a model reply could not be kept for trying again')
    found, outcome = read(reply)
    if usage_id is not None:
        model_budget.settle(
            conn, usage_id, cost_microusd=model_budget.reply_cost(extractor, reply),  # pyright: ignore[reportArgumentType]  # reserved: paid
            input_tokens=reply.input_tokens, output_tokens=reply.output_tokens, outcome=outcome,
        )  # fmt: skip
    return reply, found, outcome


def _with_step_inputs(
    conn: sqlite3.Connection,
    extractor: Extractor,
    draft: dict[str, Any],
    job_id: str,
    budget: model_budget.Budget | None,
    kept: KeptReplies | None = None,
) -> dict[str, Any]:
    """The draft with what the model reads each step to use set beside the rules' suggestions (#484), in one more call
    over the draft read; the draft as it was if there is nothing to ask, or the call or its reply fails.

    Counted and capped as every call is (`charged_call`), for this import. Never fails the reading, which is paid for:
    the rules' suggestions stand.
    """
    if not step_input_reading.wanted(draft):
        return draft
    document = step_input_reading.document_for(draft)

    def on_reply(reply: ModelReply) -> tuple[list[list[step_input_reading.ModelUse]] | None, Outcome]:
        if reply.stop == 'refusal':
            return None, 'refused'
        if reply.stop == 'max_tokens':
            return None, 'truncated'
        try:
            return step_input_reading.parse_reply(reply.text, draft), 'ok'
        except model_draft.ModelReplyError:
            return None, 'invalid_output'

    try:
        extractor.check(document)
        known = kept is not None and kept.get(extractor, document) is not None  # read again: nothing is counted
        tokens: int | None = None
        if not (extractor.local or known):
            paid: PaidExtractor = extractor  # pyright: ignore[reportAssignmentType]  # not local, so paid: the one other kind
            tokens = paid.count_input_tokens(document)
        reply, uses, outcome = charged_call(
            conn, extractor, document, tokens=tokens, job_id=job_id, budget=budget, read=on_reply, kept=kept
        )
    except (
        DocumentRefusedError,
        ExtractionFailedError,
        model_budget.BudgetExceededError,
        model_budget.OverLimitError,
    ) as exc:
        # Never the content: only what identifies the call, and why it was not answered, in the app's own words.
        log.warning('import %s: the step inputs were not asked of the model: %s', job_id, type(exc).__name__)
        return draft
    except Exception:  # noqa: BLE001 - a bug here may never cost the cook the reading, paid for already
        log.exception('import %s: asking the model for the step inputs failed', job_id)
        return draft
    log.info(
        'import %s: %s %s read the step inputs: %s, %s in / %s out tokens',
        job_id, extractor.provider, reply.model, outcome, reply.input_tokens, reply.output_tokens,
    )  # fmt: skip
    if uses is None:
        return draft
    try:
        merged = step_input_reading.merge(draft, uses)
        draft_schema.validate_draft(merged)
    except Exception:  # noqa: BLE001 - a bug in merging may never cost the cook the draft read
        log.exception('import %s: merging the step inputs failed', job_id)
        return draft
    return merged


def _read_part(
    conn: sqlite3.Connection,
    extractor: Extractor,
    part: Part,
    job_id: str,
    budget: model_budget.Budget | None,
    kept: KeptReplies | None = None,
) -> ReadReply:
    """Send one part of an import; what its reply leaves."""

    def on_reply(reply: ModelReply) -> tuple[ReadReply, Outcome]:
        read = _on_whole_pages(read_reply(reply, translated=part.document.translate), part)
        read = _with_left_out(_with_notes(read, reply.note, part.note), part.left_out)
        by = _read_by(extractor.provider, reply)
        return dataclasses.replace(read, read_by=(by,) * len(read.drafts)), read.outcome

    reply, read, _ = charged_call(
        conn, extractor, part.document, tokens=part.tokens, job_id=job_id, budget=budget, read=on_reply, kept=kept
    )
    # Never the content: only what identifies the call.
    log.info(
        'import %s%s: %s %s read it: %s, %s in / %s out tokens, %d recipe(s)',
        job_id, '' if part.first is None else f' pages {part.first}-{part.last}', extractor.provider, reply.model,
        read.outcome, reply.input_tokens, reply.output_tokens, len(read.drafts),
    )  # fmt: skip
    for recipe, what, why in read.refused_photos:  # fixed words and checked numbers only: never the reply's text
        where = '' if part.first is None else f' pages {part.first}-{part.last}'
        log.info('import %s%s: recipe %d: the %s photo box is refused: %s', job_id, where, recipe, what, why)
    return read


MAX_MODEL_NAME = 200  # as long as Settings takes one


def _read_by(provider: Provider, reply: ModelReply) -> ReadBy | None:
    """The models a reply came from, their names cleaned like any text from outside; None if none is left to name."""

    def clean(name: str) -> str:
        return ' '.join(draft_schema.clean_text(name).split())[:MAX_MODEL_NAME].strip()

    model = clean(reply.model)
    translators = tuple(name for name in map(clean, reply.translated_by) if name)
    return ReadBy(provider, model, translators) if model else None


def _with_notes(read: ReadReply, *said: str | None) -> ReadReply:
    """The reading with what the app says of how it was done (#442) beside its first draft."""
    said = tuple(note for note in said if note)
    if not said or not read.notes:
        return read
    first = ' '.join(note for note in (read.notes[0], *said) if note)
    return dataclasses.replace(read, notes=(first, *read.notes[1:]))


def _with_left_out(read: ReadReply, said: str | None) -> ReadReply:
    """The reading with what was not sent (#585) beside each of its drafts, or after why it has none."""
    if said is None:
        return read
    if read.outcome != 'ok':
        return dataclasses.replace(read, left_out=said)
    return dataclasses.replace(read, notes=tuple(f'{note} {said}' if note else said for note in read.notes))


def _after(problem: str | None, said: str | None) -> str | None:
    """`said` after `problem` as a sentence of its own; either alone if the other is None."""
    text = (problem or '').strip()
    if said is None or not text:
        return said or problem
    return f'{text.rstrip(".")}. {said}'


def _on_whole_pages(read: ReadReply, part: Part) -> ReadReply:
    """The reading with each photo's page counted in the whole PDF, not the part sent; a page past the part, none."""
    if part.first is None or not read.photos:
        return read
    first = part.first
    pages = part.last - first + 1 if part.last is not None else 0

    def moved(box: PhotoBox | None) -> PhotoBox | None:
        if box is None or box.page is None or box.page > pages:
            return None
        return dataclasses.replace(box, page=first + box.page - 1)

    step_photos = tuple(
        tuple(dataclasses.replace(photo, box=box) for photo in found if (box := moved(photo.box)) is not None)
        for found in read.step_photos
    )
    return dataclasses.replace(read, photos=tuple(moved(box) for box in read.photos), step_photos=step_photos)


def _join(reads: list[tuple[Part, ReadReply]], stopped: str | None) -> ReadReply:
    """One reading from the parts': their recipes in page order, and beside the first draft which pages found
    nothing or were not read.

    Parts share only their edge page, so only the last recipe of a part and the first of the next can be the same
    one; when their titles match, the fuller copy is kept, or of two as full the one linked to its
    base. Recipes of the same name anywhere else are kept, both.
    A variant whose base turns out to be a variant itself (each part saw a different side) stands alone instead.
    """
    if len(reads) == 1 and stopped is None:
        return reads[0][1]
    problems = [
        f'Pages {part.first}–{part.last}: {(read.problem or "").rstrip(".")}.'
        for part, read in reads
        if read.outcome != 'ok'
    ]
    if stopped is not None:
        problems.append(stopped)
    said = ' '.join(problems) or None
    found = [read for _, read in reads if read.outcome == 'ok']
    if not found:
        # Prefer a part whose paid reply is kept as raw text for the cook; its pages are named.
        _, read = next(((p, r) for p, r in reads if r.raw is not None), reads[0])
        return ReadReply(read.outcome, raw=read.raw, problem=said)
    entries: list[
        tuple[dict[str, Any], int | None, str | None, PhotoBox | None, tuple[StepPhotoBox, ...], ReadBy | None]
    ] = []
    replaced: dict[int, int] = {}  # a draft found twice, at a shared page -> the one kept
    previous_last: int | None = None
    for read in found:
        offset = len(entries)
        for index, draft in enumerate(read.drafts):
            base = read.bases[index]
            base = None if base is None else offset + base
            found_there = (read.photos[index], read.step_photos[index], read.read_by[index])
            entries.append((draft, base, read.notes[index], *found_there))
        if previous_last is not None and read.drafts:
            first = offset
            title = fold(entries[first][0]['title'] or '')
            if title and title == fold(entries[previous_last][0]['title'] or ''):
                if _copy_rank(entries[first]) > _copy_rank(entries[previous_last]):
                    replaced[previous_last] = first
                else:
                    replaced[first] = previous_last
        if read.drafts:
            previous_last = len(entries) - 1

    def final(index: int) -> int:
        while index in replaced:
            index = replaced[index]
        return index

    kept = [index for index in range(len(entries)) if index not in replaced]
    position = {index: new for new, index in enumerate(kept)}
    bases: list[int | None] = []
    for index in kept:
        base = entries[index][1]
        base = None if base is None else position[final(base)]
        bases.append(None if base == position[index] else base)
    drafts = tuple(entries[index][0] for index in kept)
    # As model_draft holds for one reply: a complete variant that a changes-only one builds on is a recipe of its
    # own (`_keep_bases`), and a base is a whole recipe, never a variant (`_check_variant`).
    built_on = {base for base, draft in zip(bases, drafts, strict=True) if not draft['variant_complete']}
    linked = bases
    bases = [None if draft['variant_complete'] and i in built_on else bases[i] for i, draft in enumerate(drafts)]
    bases = [None if base is not None and bases[base] is not None else base for base in bases]
    notes = [entries[index][2] for index in kept]
    for i, draft in enumerate(drafts):
        if draft['variant_complete'] and linked[i] is not None and bases[i] is None:
            # No longer offered as a variant: only what else its note says still holds.
            notes[i] = model_draft.CUT_NOTE if model_draft.CUT_NOTE in (notes[i] or '') else None
    if said is not None:
        notes[0] = said if notes[0] is None else f'{notes[0]} {said}'
    boxes = tuple(entries[index][3] for index in kept)
    steps = tuple(entries[index][4] for index in kept)
    read_by = tuple(entries[index][5] for index in kept)
    return ReadReply(
        'ok', drafts=drafts, bases=tuple(bases), notes=tuple(notes), photos=boxes, step_photos=steps, read_by=read_by,
        problem=said,
    )  # fmt: skip


# What a draft says of itself for being read as a variant or not (a variant is offered no aliases), not of the recipe.
_KIND_FIELDS = ('variant_complete', 'variant_cut_off', 'alias_suggestions')


def _copy_rank(entry: tuple[Any, ...]) -> tuple[int, bool]:
    """Which of two copies of a recipe to keep: the fuller, then the one linked to its base (#320)."""
    draft, base = entry[0], entry[1]
    recipe = {field: value for field, value in draft.items() if field not in _KIND_FIELDS}
    return len(json.dumps(recipe, default=str, ensure_ascii=False)), base is not None


def _steps_in_place(job: ImportJob, drafts: Sequence[dict[str, Any]], data_dir: Path) -> bool:
    """Whether each step photo of the job can stay at its step's place in the new draft (#310).

    It must be the only one (of several, the first may be another recipe) and have as many steps, and the stored
    draft's steps must still be, in order and words, the ones the photos were matched with: the model reads the
    original's order, so after the cook's own changes the same place may be another step.
    """
    if not job.step_photos or job.draft is None or len(drafts) != 1:
        return False
    if len(job.draft['steps']) != len(drafts[0]['steps']):
        return False
    return [step['text'] for step in job.draft['steps']] == captured_steps(job, data_dir)


def _sources(job: ImportJob, read: ReadReply) -> list[str | None]:
    """The source of each recipe read (#331), as the model gives none: the page's address, true of all it holds.

    One the cook typed is kept for the recipe it was typed for and its variants only, since it may credit a person: the
    recipe with the stored draft's title, or the only one there is besides variants. Else it is let go, not guessed.
    """
    address = job.final_url or job.source_url
    sources = [address] * len(read.drafts)
    typed = clean_source((job.draft or {}).get('source'))
    if job.draft is None or typed is None or typed == address:
        return sources
    title = fold(job.draft['title'] or '')
    named = [i for i, draft in enumerate(read.drafts) if title and fold(draft['title'] or '') == title]
    own = named or [i for i, base in enumerate(read.bases) if base is None]
    if len(own) == 1:
        sources = [typed if own[0] in (i, base) else address for i, base in enumerate(read.bases)]
    return sources


def _store(
    conn: sqlite3.Connection,
    data_dir: Path,
    job: ImportJob,
    read: ReadReply,
    drafts: list[dict[str, Any]],
    *,
    before: tuple[Any, ...],
    has_draft: bool,
    suggested: list[Suggested] | None = None,
    reading: bool = False,
) -> Extracted:
    """Store what a reply left on the job (and new siblings), the model's outcome noted on each, in one transaction.

    `drafts` are the reply's, matched and suggested (`prepare_draft`, `_with_step_inputs`).

    Only a reply with recipes replaces anything: one that found none, was refused, cut off or unreadable leaves a
    job's draft, with who read it (#462), and its siblings as they were, and only says why. A recipe already saved
    from a sibling is skipped.
    ChangedError, storing nothing, if the job changed while the model read it. With `reading` (a background job, #360),
    its reading is marked done in the same transaction, and ReadingStoppedError, storing nothing, if it was stopped.

    `suggested` holds the photos already stored for each draft, or None to leave suggestions alone: each job stored is
    offered its own, those it was offered before deleted, and any for a draft skipped deleted too. Its step photos go
    with the draft replaced (#310), accepted ones too. Left alone (a page read again, often to translate it), they are
    on the same steps of the new draft, by place, if `_steps_in_place`; else on none, for the cook to place or dismiss.
    """
    in_place = suggested is None and read.outcome == 'ok' and _steps_in_place(job, read.drafts, data_dir)
    sources = _sources(job, read)
    unused: list[str] = []
    existing = imports_repo.saved_recipe_names(conn)
    with db.transaction(conn):
        if reading:
            imports_repo.finish_reading(conn, job.id)
        if imports_repo.draft_state(conn, job.id) != before:
            raise ChangedError(f'import {job.id} changed while the model read it; its reading was not stored')
        if read.outcome != 'ok':
            problem = _after(read.problem, read.left_out)
            if read.raw is not None and not has_draft:
                imports_repo.attach_raw(conn, job.id, read.raw, problem or '')
            elif has_draft:
                imports_repo.note_problem(conn, job.id, read.problem or '')
                if read.left_out is not None:  # once: the draft kept may say it already, read from the same pages
                    imports_repo.note_problem(conn, job.id, read.left_out)
            else:
                imports_repo.attach_problem(conn, job.id, problem or '')
            imports_repo.record_model_outcome(conn, job.id, read.outcome)
            return Extracted(read.outcome, [job.id], problem)
        discarded = imports_repo.discard_siblings_in_review(conn, job.id)
        saved = {fold(title) for title in imports_repo.saved_sibling_titles(conn, job.id)}
        ids: list[str | None] = [job.id]
        for draft in drafts[1:]:
            skip = fold(draft['title'] or '') in saved
            ids.append(None if skip else imports_repo.create_sibling(conn, job.id))
        if in_place and job.draft is not None:  # in place only over a stored draft
            for step, was in zip(drafts[0]['steps'], job.draft['steps'], strict=True):
                step['photos'] = was['photos']
        for index, draft in enumerate(drafts):
            job_id = ids[index]
            if job_id is None:
                continue
            base = read.bases[index]
            draft['variant_of_import'] = ids[base] if base is not None else None
            draft['source'] = sources[index]
            siblings = [
                RecipeName(other['title'], import_id=other_id)
                for other, other_id in zip(drafts, ids, strict=True)
                if other_id is not None and other_id != job_id and other['title']
            ]
            imports_repo.attach_extraction(conn, job_id, model_draft.offer_recipes(draft, existing + siblings))
            if (note := read.notes[index]) is not None:
                imports_repo.note_problem(conn, job_id, note)
            imports_repo.record_model_outcome(conn, job_id, read.outcome)
            imports_repo.set_read_by(conn, job_id, read.read_by[index])
            if suggested is not None:
                previous = imports_repo.set_suggested_photo(conn, job_id, suggested[index].dish)
                unused += [previous] if previous is not None else []
                unused += imports_repo.set_step_photos(conn, job_id, suggested[index].steps)
        if suggested is not None:
            for found, job_id in zip(suggested, ids, strict=True):
                unused += found.paths if job_id is None else []
    for photo in discarded + unused:  # only now that nothing refers to them
        photos.remove(data_dir, photo)
    stored = [job_id for job_id in ids if job_id is not None]
    return Extracted(read.outcome, stored, read.problem)
