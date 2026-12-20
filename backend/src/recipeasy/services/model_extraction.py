"""Model extraction for an import job (#45): the document that is sent, one call at a time, and what a reply leaves.

`extract_job` is the one entry point, for the HTTP route and a batch command alike. A reply with several recipes
fills the job with the first and gives each further one a sibling job sharing the same original
(`extracted_from`); a variant names its base's job, and a line naming another recipe is offered it, never linked.

What is sent is exactly the job's original, or its text: a photo as stored (re-encoded, its metadata already
stripped), a PDF as uploaded, a page's readable text (never its markup), or the typed text. Nothing else: no other
recipe, no catalogue, no setting. The reply is untrusted until `model_draft.parse_reply` has checked it.
"""

import logging
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from recipeasy import db, imports
from recipeasy.config import Settings
from recipeasy.domain import draft as draft_schema
from recipeasy.domain import model_draft, schema_org
from recipeasy.domain.errors import ConflictError, NotFoundError
from recipeasy.domain.extractor import ExtractionFailedError, Extractor, ModelDocument, ModelReply, PaidExtractor
from recipeasy.domain.html_text import page_text
from recipeasy.domain.model_draft import RecipeName
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories.imports import ImportJob
from recipeasy.services import model_budget
from recipeasy.services.import_capture import prepare_draft

log = logging.getLogger(__name__)

Outcome = Literal['ok', 'invalid_output', 'no_recipe', 'refused', 'truncated']

NO_RECIPE = 'The model found no recipe in this file'
REFUSED = 'The model declined this file'
TRUNCATED = 'The recipe was too long for one extraction; fill in the rest by hand'
UNREADABLE = 'The model output could not be read: {}'


class ExtractionRunningError(ConflictError):
    """Another extraction is running; this one was not started."""


class HasDraftError(ConflictError):
    """The job already has a draft (or raw output) and replacing it was not asked for."""


def build_extractor(settings: Settings) -> Extractor | None:
    """The provider configured in `RECIPEASY_EXTRACT_PROVIDER`; None when model extraction is off (`none`)."""
    if settings.extract_provider == 'anthropic':
        from recipeasy.providers.anthropic import AnthropicExtractor  # the SDK loads only when Claude is chosen

        key = settings.anthropic_api_key
        return AnthropicExtractor(
            model=settings.anthropic_model,
            price=settings.anthropic_price(),
            api_key=key.get_secret_value() if key is not None else None,
            timeout_s=settings.model_timeout_s,
        )
    return None


class ExtractionSlot:
    """At most one extraction at a time on this server, and which job it is for."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.job_id: str | None = None

    @contextmanager
    def hold(self, job_id: str) -> Iterator[None]:
        """Run the block as the one extraction; ExtractionRunningError at once if another is running."""
        if not self._lock.acquire(blocking=False):
            raise ExtractionRunningError('another extraction is running; try again when it finishes')
        self.job_id = job_id
        try:
            yield
        finally:
            self.job_id = None
            self._lock.release()


def document_for(job: ImportJob, data_dir: Path) -> ModelDocument:
    """The document a job sends: its original as stored, or a page's readable text. NotFoundError if it is gone."""
    path = imports.locate(data_dir, job.original_path)
    if path is None:
        raise NotFoundError(f'the original of import {job.id} is missing')
    data = path.read_bytes()
    if job.media_type == 'application/pdf':
        return ModelDocument('pdf', job.media_type, data=data)
    if job.media_type.startswith('image/'):
        return ModelDocument('image', job.media_type, data=data)
    if job.media_type == 'text/plain':
        return ModelDocument('text', 'text/plain', text=data.decode('utf-8', errors='replace'))
    # A page: its title and body as plain text, with every tag, script and style removed.
    text = page_text(schema_org.decode_page(data, job.charset))
    return ModelDocument('text', 'text/plain', text=draft_schema.clean_text(text))


@dataclass(frozen=True)
class ReadReply:
    """What a reply leaves: drafts (each with its base's index), or raw text and its problem, or a problem."""

    outcome: Outcome
    drafts: tuple[dict[str, Any], ...] = ()
    bases: tuple[int | None, ...] = ()
    raw: str | None = None
    problem: str | None = None


def read_reply(reply: ModelReply) -> ReadReply:
    """A reply checked and mapped into drafts (version 1); anything that fails is kept as raw text with why."""
    if reply.stop == 'refusal':
        return ReadReply('refused', problem=REFUSED)
    if reply.stop == 'max_tokens':
        return ReadReply('truncated', raw=reply.text, problem=TRUNCATED)
    try:
        parsed = model_draft.parse_reply(reply.text)
        drafts = model_draft.drafts_from_reply(parsed)
    except (model_draft.ModelReplyError, draft_schema.DraftError) as exc:
        return ReadReply('invalid_output', raw=reply.text, problem=UNREADABLE.format(exc))
    if not drafts:
        return ReadReply('no_recipe', problem=NO_RECIPE)
    bases = tuple(model_draft.variant_base(parsed, index) for index in range(len(drafts)))
    return ReadReply('ok', drafts=tuple(drafts), bases=bases)


@dataclass(frozen=True)
class Extracted:
    """What an extraction left: its outcome, the jobs holding its drafts (this job first), and any problem."""

    outcome: Outcome
    job_ids: list[str]
    problem: str | None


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
    with slot.hold(job_id):
        job = imports_repo.get_job(conn, job_id)
        if job.status != 'review':
            raise ConflictError(f'import {job_id} has already been saved')
        if not replace and (job.draft is not None or job.draft_raw is not None):
            raise HasDraftError(f'import {job_id} already has a draft; replace it to extract again')
        document = document_for(job, data_dir)
        extractor.check(document)
        usage_id = _reserve(conn, extractor, document, job_id, budget)
        try:
            reply = extractor.extract(document)
        except ExtractionFailedError as exc:
            if usage_id is not None:
                # Refused at the door (key, rate limit, a bad request): not charged. Unreachable or timed out: it
                # may have been read and charged, so its reservation stands as its cost.
                cost = None if exc.kind == 'unreachable' else 0
                model_budget.settle(conn, usage_id, cost_microusd=cost, input_tokens=None, output_tokens=None,
                                    outcome='error')  # fmt: skip
            raise
        except BaseException:
            if usage_id is not None:
                model_budget.settle(conn, usage_id, cost_microusd=None, input_tokens=None, output_tokens=None,
                                    outcome='error')  # fmt: skip
            raise
        read = read_reply(reply)
        if usage_id is not None:
            model_budget.settle(
                conn, usage_id, cost_microusd=model_budget.reply_cost(extractor, reply),  # type: ignore[arg-type]
                input_tokens=reply.input_tokens, output_tokens=reply.output_tokens, outcome=read.outcome,
            )  # fmt: skip
        # Never the content: only what identifies the call.
        log.info(
            'import %s: %s %s read it: %s, %s in / %s out tokens, %d recipe(s)',
            job_id, extractor.provider, reply.model, read.outcome, reply.input_tokens, reply.output_tokens,
            len(read.drafts),
        )  # fmt: skip
        return _store(conn, job, read, replace=replace)


def _reserve(
    conn: sqlite3.Connection,
    extractor: Extractor,
    document: ModelDocument,
    job_id: str,
    budget: model_budget.Budget | None,
) -> str | None:
    """Count a paid call's input and reserve its worst case; None for a local model (free, never reserved)."""
    if extractor.local or budget is None:
        return None
    paid: PaidExtractor = extractor  # type: ignore[assignment]
    tokens = paid.count_input_tokens(document)
    pricing = model_budget.CallPricing(paid.price, paid.fallback_price)
    return model_budget.reserve(conn, budget, pricing, paid.provider, paid.model, tokens, job_id)


def _store(conn: sqlite3.Connection, job: ImportJob, read: ReadReply, *, replace: bool) -> Extracted:
    """Store what a reply left on the job (and new siblings), the model's outcome noted on each, in one transaction."""
    drafts = [prepare_draft(conn, job.id, draft) for draft in read.drafts]  # reads the catalogue; no write yet
    titles = imports_repo.recipe_titles(conn)
    with db.transaction(conn):
        if replace:
            imports_repo.discard_siblings_in_review(conn, job.id)
        ids = [job.id] + [imports_repo.create_sibling(conn, job.id) for _ in drafts[1:]]
        if read.outcome == 'ok':
            existing = [RecipeName(title, recipe_id=recipe_id) for recipe_id, title in titles]
            for index, draft in enumerate(drafts):
                base = read.bases[index]
                draft['variant_of_import'] = ids[base] if base is not None else None
                siblings = [
                    RecipeName(other['title'], import_id=ids[i])
                    for i, other in enumerate(drafts)
                    if i != index and other['title']
                ]
                imports_repo.attach_extraction(conn, ids[index], model_draft.offer_recipes(draft, existing + siblings))
        elif read.raw is not None:
            imports_repo.attach_raw(conn, job.id, read.raw, read.problem or '')
        else:
            imports_repo.attach_problem(conn, job.id, read.problem or '')
        for job_id in ids:
            imports_repo.record_model_outcome(conn, job_id, read.outcome)
    return Extracted(read.outcome, ids, read.problem)
