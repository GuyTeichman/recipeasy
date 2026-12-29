"""Import jobs: a capture's stored original, its draft, and its review status, until it is saved or discarded.

A job is created in `review`. Saving it creates the recipe and marks the job `saved` in one transaction, clearing
the draft (the recipe is now the truth) and keeping the row and its original as provenance for as long as the
recipe lives. Discarding deletes the row; the caller deletes the original's file once that has committed.

The draft is JSON (`domain/draft.py`), not tables, so the ingredient and sub-recipe ids in it are not foreign keys:
saving re-checks every reference through `recipes.create_recipe`, and a read shows an id that no longer exists as
unmatched (null).

The photos suggested for its steps (#310) are rows of `import_step_photo`. The draft alone says which step each is for
(`steps.N.photos`, ids in order), the table alone whether it was accepted, so accepting or dismissing one never writes
the draft: a cook's unsaved edits and a model's reading in flight both stand. An id the import has no photo of (one
dismissed since) is dropped when a draft is read or written. A photo no step names (its step was removed) stays the
import's, for the cook to put on another step or dismiss: saving a recipe is refused while an accepted one is on none.
"""

import json
import sqlite3
import uuid
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple
from urllib.parse import urlsplit

from recipeasy import db
from recipeasy.domain.draft import (
    DRAFT_VERSION,
    MAX_DRAFT_CHARS,
    MAX_IMPORT_STEP_PHOTOS,
    DraftError,
    clean_text,
    dump_draft,
    parse_draft_text,
    validate_draft,
)
from recipeasy.domain.errors import (
    ConflictError,
    ImportChangedError,
    ImportReadingError,
    InvalidFieldError,
    NotFoundError,
    UnreadableError,
)
from recipeasy.domain.extractor import Provider, ReadBy
from recipeasy.domain.model_draft import RecipeName
from recipeasy.domain.recipe import MAX_STEP_PHOTOS, Recipe, StepPhoto
from recipeasy.domain.variant import Variant
from recipeasy.repositories import recipe_photos as photos_repo
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.repositories import variants as variants_repo

MAX_PROBLEM_CHARS = 1000


# What the `import_job` table's CHECK constraints allow (migrations 0014 and 0021), so a row read back is one of these.
JobStatus = Literal['review', 'saved']
SourceKind = Literal['url', 'file', 'text']
ModelOutcome = Literal['ok', 'invalid_output', 'no_recipe', 'refused', 'truncated']


@dataclass(frozen=True)
class Duplicate:
    """Another job with the same original bytes or the same final URL."""

    id: str
    status: JobStatus
    recipe_id: str | None


@dataclass(frozen=True)
class ImportStepPhoto:
    """A photo suggested for a step of an import in review (#310); which step, its draft says."""

    id: str
    path: str
    accepted: bool
    best_guess: bool  # paired with its step by its look and order alone


class StepPhotoOffer(NamedTuple):
    """A photo already stored, to offer for the draft's step at index `step` (#310)."""

    step: int
    path: str
    best_guess: bool


ReadingState = Literal['queued', 'running', 'done', 'failed']
# A reading in these states holds the import (#360): it may not be edited, saved or discarded meanwhile.
READING = ('queued', 'running')


@dataclass(frozen=True)
class Reading:
    """A model's reading of an import, run as a background job (#360); `state` None if none was ever run so."""

    state: ReadingState | None = None
    provider: Provider | None = None
    replace: bool = False
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None
    error_code: str | None = None

    @property
    def going_on(self) -> bool:
        """Whether it is queued or running."""
        return self.state in READING


@dataclass(frozen=True)
class ImportJob:
    """One import job as stored, its draft read and checked, with the other jobs it duplicates."""

    id: str
    status: JobStatus
    source_kind: SourceKind
    source_url: str | None
    final_url: str | None
    original_name: str | None
    original_path: str
    media_type: str
    charset: str | None
    size_bytes: int
    sha256: str
    draft_version: int | None
    draft: dict[str, Any] | None
    draft_raw: str | None
    draft_problem: str | None
    recipe_id: str | None
    created_at: str
    updated_at: str
    duplicates: tuple[Duplicate, ...]
    # The job this one was extracted from, when a model found several recipes in one original (#45): both share it.
    extracted_from: str | None = None
    # What the last model extraction left (#45): ok, invalid_output, no_recipe, refused or truncated; None if none ran.
    model_outcome: ModelOutcome | None = None
    model_extracted_at: str | None = None  # when that was
    # Who read the draft (#462); None if no model did, or one did before this was stored.
    read_by: ReadBy | None = None
    # A photo the cook added in the review (#220), stored under photos/; it becomes the recipe's when saved.
    photo: str | None = None
    # A photo offered for it (#220), cut from its original or fetched from its page; the cook accepts or dismisses it.
    suggested_photo: str | None = None
    suggested_photo_note: str | None = None  # why a page's photo could not be offered
    step_photos: tuple[ImportStepPhoto, ...] = ()  # suggested for its steps (#310), in the order they were found
    reading: Reading = Reading()  # the last model reading run as a background job (#360)


@dataclass(frozen=True)
class JobSummary:
    """A job in review as the list shows it: a title from its draft, else its file name, else its site."""

    id: str
    source_kind: SourceKind
    title: str | None
    created_at: str
    duplicates: int  # other jobs with the same original bytes or the same final URL, saved ones too
    variant_of_import: str | None = None  # the job holding its base, for a variant read beside it


def create_job(
    conn: sqlite3.Connection,
    *,
    source_kind: SourceKind,
    original_path: str,
    media_type: str,
    size_bytes: int,
    sha256: str,
    charset: str | None = None,
    source_url: str | None = None,
    final_url: str | None = None,
    original_name: str | None = None,
    extracted_from: str | None = None,
) -> str:
    """Store a new job in review, with no draft yet, for an original already written; return its id."""
    job_id = str(uuid.uuid4())
    conn.execute(
        'INSERT INTO import_job (id, source_kind, source_url, final_url, original_name, original_path, media_type, '
        'charset, size_bytes, sha256, extracted_from) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (job_id, source_kind, source_url, final_url, original_name, original_path, media_type, charset, size_bytes,
         sha256, extracted_from),
    )  # fmt: skip
    return job_id


def create_sibling(conn: sqlite3.Connection, job_id: str) -> str:
    """Store a new job in review for another recipe found in a job's original, sharing its file; return its id."""
    with db.transaction(conn):
        row = _in_review(conn, job_id)
        return create_job(
            conn,
            source_kind=row['source_kind'],
            original_path=row['original_path'],
            media_type=row['media_type'],
            size_bytes=row['size_bytes'],
            sha256=row['sha256'],
            charset=row['charset'],
            source_url=row['source_url'],
            final_url=row['final_url'],
            original_name=row['original_name'],
            extracted_from=job_id,
        )


def discard_siblings_in_review(conn: sqlite3.Connection, job_id: str) -> list[str]:
    """Delete the jobs still in review that were extracted from `job_id` (their original is its original); return
    every photo they had (their own and suggested ones), for the caller to delete once this has committed."""
    with db.transaction(conn):
        steps = conn.execute(
            'SELECT p.path FROM import_step_photo p JOIN import_job j ON j.id = p.import_job_id '
            "WHERE j.extracted_from = ? AND j.status = 'review'",
            (job_id,),
        ).fetchall()
        rows = conn.execute(
            "DELETE FROM import_job WHERE extracted_from = ? AND status = 'review' RETURNING photo, suggested_photo",
            (job_id,),
        ).fetchall()
        return [path for row in (*rows, *steps) for path in row if path is not None]


def get_job(conn: sqlite3.Connection, job_id: str) -> ImportJob:
    """Read one job; NotFoundError if there is none."""
    with db.read_snapshot(conn):
        row = _row(conn, job_id)
        draft_version, draft, raw, problem = _read_draft(conn, row)
        step_photos = _step_photos(conn, job_id)
        duplicates = conn.execute(
            'SELECT id, status, recipe_id FROM import_job '
            'WHERE id != ? AND original_path != ? AND (sha256 = ? OR (final_url IS NOT NULL AND final_url = ?)) '
            'ORDER BY created_at, rowid',
            (job_id, row['original_path'], row['sha256'], row['final_url']),
        ).fetchall()
    return ImportJob(
        id=row['id'],
        status=row['status'],
        source_kind=row['source_kind'],
        source_url=row['source_url'],
        final_url=row['final_url'],
        original_name=row['original_name'],
        original_path=row['original_path'],
        media_type=row['media_type'],
        charset=row['charset'],
        size_bytes=row['size_bytes'],
        sha256=row['sha256'],
        draft_version=draft_version,
        draft=draft,
        draft_raw=raw,
        draft_problem=problem,
        recipe_id=row['recipe_id'],
        created_at=row['created_at'],
        updated_at=row['updated_at'],
        duplicates=tuple(Duplicate(d['id'], d['status'], d['recipe_id']) for d in duplicates),
        extracted_from=row['extracted_from'],
        model_outcome=row['model_outcome'],
        model_extracted_at=row['model_extracted_at'],
        read_by=_read_by(row),
        photo=row['photo'],
        suggested_photo=row['suggested_photo'],
        suggested_photo_note=row['suggested_photo_note'],
        step_photos=step_photos,
        reading=_reading(row),
    )


def list_jobs(conn: sqlite3.Connection) -> list[JobSummary]:
    """The jobs in review, newest first."""
    rows = conn.execute(
        'SELECT id, source_kind, original_name, source_url, final_url, created_at, '
        "CASE WHEN draft_version = ? THEN json_extract(draft, '$.title') END AS draft_title, "
        "CASE WHEN draft_version = ? THEN json_extract(draft, '$.variant_of_import') END AS variant_of_import, "
        # The same test as get_job's list of duplicates, counted per job (sha256 is indexed).
        '(SELECT count(*) FROM import_job AS other WHERE other.id != job.id '
        'AND other.original_path != job.original_path AND (other.sha256 = job.sha256 '
        'OR (job.final_url IS NOT NULL AND other.final_url = job.final_url))) AS duplicates '
        "FROM import_job AS job WHERE status = 'review' ORDER BY created_at DESC, rowid DESC",
        (DRAFT_VERSION, DRAFT_VERSION),
    ).fetchall()
    return [
        JobSummary(
            row['id'],
            row['source_kind'],
            _title(row),
            row['created_at'],
            row['duplicates'],
            row['variant_of_import'] if isinstance(row['variant_of_import'], str) else None,
        )
        for row in rows
    ]


def job_title(conn: sqlite3.Connection, job_id: str) -> str | None:
    """The job's title as the list shows it (`JobSummary.title`); None if it has none, or there is no such job."""
    row = conn.execute(
        'SELECT original_name, source_url, final_url, '
        "CASE WHEN draft_version = ? THEN json_extract(draft, '$.title') END AS draft_title "
        'FROM import_job WHERE id = ?',
        (DRAFT_VERSION, job_id),
    ).fetchone()
    return None if row is None else _title(row)


def _title(row: sqlite3.Row) -> str | None:
    if isinstance(row['draft_title'], str) and row['draft_title'].strip():
        return row['draft_title']
    if row['original_name'] is not None:
        return row['original_name']
    url: str | None = row['final_url'] or row['source_url']
    return urlsplit(url).hostname if url else None


def original_paths(conn: sqlite3.Connection) -> set[str]:
    """Every stored original some job refers to."""
    return {row[0] for row in conn.execute('SELECT original_path FROM import_job')}


def update_draft(
    conn: sqlite3.Connection,
    job_id: str,
    document: Any,
    *,
    updated_at: str | None = None,
    model_read_at: str | None = None,
) -> None:
    """Replace a job's draft with `document`, validated and cleaned; any raw extractor output is dropped.

    InvalidFieldError where the draft breaks the schema; ConflictError once the job is saved; UnreadableError if
    the stored draft is of a version this Recipeasy does not know, which is never overwritten.

    Steps that do not say their `photos` (a client that knows nothing of them, #310) keep those stored, by place, when
    the draft still has as many steps.

    With `updated_at`, the version the edit began from: ImportChangedError if the draft was stored since, unless it is
    this very draft (sent again, its first answer lost), which is left as it is.

    `model_read_at` is the reading the draft goes on from, '' for none (#465; None: not said). When another ended since,
    who read the stored draft is not who read this one: that is cleared, as only the last reading's name is known.

    A note beside the draft (lines of the text it left out) stays, as it is still true; why there was no draft goes.
    """
    try:
        draft = validate_draft(document)
    except DraftError as exc:
        raise InvalidFieldError(exc.loc, exc.message) from exc
    unsaid = [i for i, step in enumerate(document.get('steps') or ()) if 'photos' not in step]
    with db.transaction(conn):
        row = _writable(conn, job_id)
        _not_reading(conn, row)
        if unsaid and row['draft'] is not None:
            _keep_stored_photos(parse_draft_text(row['draft']), draft, unsaid)
        _keep_own_photos(conn, job_id, draft)
        if updated_at is not None and updated_at != row['updated_at']:
            if row['draft'] == dump_draft(draft):
                return
            raise _changed(job_id)
        note = row['draft_problem'] if row['draft'] is not None else None
        _set_draft(conn, job_id, dump_draft(draft), DRAFT_VERSION, None, note)
        if model_read_at is not None and model_read_at != (row['model_extracted_at'] or ''):
            set_read_by(conn, job_id, None)


def _changed(job_id: str) -> ImportChangedError:
    return ImportChangedError(f'import {job_id} was changed elsewhere since this page opened it')


def attach_extraction(conn: sqlite3.Connection, job_id: str, output: Any) -> None:
    """Store an extractor's output as the job's draft if it passes validation, else as raw text with its problem.

    `output` is the extracted document, or JSON text of it (a model's answer). Output that fails is kept, cut to
    the column's limit, for the cook to fix by hand beside an empty form.
    """
    try:
        draft = parse_draft_text(output) if isinstance(output, str) else validate_draft(output)
        values = (dump_draft(draft), DRAFT_VERSION, None, None)
    except DraftError as exc:
        raw = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False, default=str)
        # Shown to the cook as text: cleaned like a draft's strings, then cut to the column's limit.
        values = (None, None, clean_text(raw)[:MAX_DRAFT_CHARS], clean_text(str(exc))[:MAX_PROBLEM_CHARS])
    with db.transaction(conn):
        _writable(conn, job_id)
        _set_draft(conn, job_id, *values)


def attach_raw(conn: sqlite3.Connection, job_id: str, raw: str, problem: str) -> None:
    """Keep output that could not be read as a draft as raw text, with why, for the cook to fix by hand."""
    values = (None, None, clean_text(raw)[:MAX_DRAFT_CHARS], clean_text(problem)[:MAX_PROBLEM_CHARS])
    with db.transaction(conn):
        _writable(conn, job_id)
        _set_draft(conn, job_id, *values)


def record_model_outcome(conn: sqlite3.Connection, job_id: str, outcome: str) -> None:
    """Note that a model has read the job, and what that left (#45), so it is never sent twice by accident."""
    conn.execute(
        f'UPDATE import_job SET model_outcome = ?, model_extracted_at = {db.NOW}, updated_at = {db.NOW} WHERE id = ?',
        (outcome, job_id),
    )


def set_read_by(conn: sqlite3.Connection, job_id: str, read_by: ReadBy | None) -> None:
    """Store who read the draft (#462), in the same transaction as that draft; None: not known."""
    provider = models = None
    if read_by is not None:
        provider = read_by.provider
        used = {'model': read_by.model, 'translated_by': read_by.translated_by}
        models = json.dumps(used, ensure_ascii=False)
    conn.execute('UPDATE import_job SET read_provider = ?, read_models = ? WHERE id = ?', (provider, models, job_id))


def _read_by(row: sqlite3.Row) -> ReadBy | None:
    used = json.loads(row['read_models'] or '{}')
    if not used.get('model'):
        return None
    return ReadBy(row['read_provider'], used['model'], tuple(used.get('translated_by', ())))


def saved_recipe_names(conn: sqlite3.Connection) -> list[RecipeName]:
    """Every saved recipe's names, its title and aliases (#268), for offering recipes a draft's lines may name (#45)."""
    rows = conn.execute('SELECT id, title FROM recipe ORDER BY title, id').fetchall()
    aliases = recipes_repo.aliases_of(conn, [row['id'] for row in rows])
    return [RecipeName(row['title'], recipe_id=row['id'], aliases=aliases.get(row['id'], ())) for row in rows]


def offerable_recipes(conn: sqlite3.Connection, *, besides: str) -> list[RecipeName]:
    """What a draft's lines may be offered as sub-recipes: every saved recipe (by its title and aliases, #268), then
    every other import in review whose draft has a title (oldest first), never the job `besides` itself. Three
    queries, read once per request.

    A job once saved is no longer in review, and its recipe is among the saved ones, so an offer of it turns into
    the recipe; a job discarded is gone.
    """
    with db.read_snapshot(conn):
        saved = saved_recipe_names(conn)
        rows = conn.execute(
            "SELECT id, json_extract(draft, '$.title') AS title FROM import_job "
            "WHERE status = 'review' AND draft_version = ? AND id != ? ORDER BY created_at, rowid",
            (DRAFT_VERSION, besides),
        ).fetchall()
    drafts = [RecipeName(row['title'], import_id=row['id']) for row in rows
              if isinstance(row['title'], str) and row['title'].strip()]  # fmt: skip
    return saved + drafts


def attach_problem(conn: sqlite3.Connection, job_id: str, problem: str) -> None:
    """Record that an extractor found nothing to draft, and why: the job keeps no draft, for the cook to fill in."""
    with db.transaction(conn):
        _writable(conn, job_id)
        _set_draft(conn, job_id, None, None, None, clean_text(problem)[:MAX_PROBLEM_CHARS])


def note_problem(conn: sqlite3.Connection, job_id: str, problem: str) -> None:
    """Note something beside the draft (or raw output) the job already has, after any note there is (#45).

    Such as the lines a typed text's draft left out, or why a later extraction left nothing. Of notes too long
    together, the first is cut.
    """
    problem = clean_text(problem)[:MAX_PROBLEM_CHARS]
    with db.transaction(conn):
        before = (_writable(conn, job_id)['draft_problem'] or '').strip()
        if before and problem not in before:
            before = before if before.endswith(('.', '!', '?')) else f'{before}.'
            room = max(0, MAX_PROBLEM_CHARS - len(problem) - 1)
            problem = f'{before[:room].rstrip()} {problem}'.strip()
        elif before:
            problem = before
        conn.execute(
            f'UPDATE import_job SET draft_problem = ?, updated_at = {db.NOW} WHERE id = ?',
            (problem, job_id),
        )


def draft_state(conn: sqlite3.Connection, job_id: str) -> tuple[Any, ...]:
    """What a job's review holds now, to tell whether it changed meanwhile (an edit while a model read it)."""
    row = _row(conn, job_id)
    return tuple(row[key] for key in ('status', 'draft_version', 'draft', 'draft_raw', 'draft_problem', 'updated_at'))


def saved_sibling_titles(conn: sqlite3.Connection, job_id: str) -> list[str]:
    """The titles of the recipes saved from jobs extracted from `job_id` (#45), so reading it again skips them.

    A job saved as a variant records its base (#275), not the variant, so the names of that base's variants count
    too: a sibling saved as a variant is not drafted again. (A variant of the same base made by hand under a sibling's
    title is skipped as well: the library already has a recipe of that name.)
    """
    saved = " WHERE import_job.extracted_from = ? AND import_job.status = 'saved'"
    return [
        row[0]
        for row in conn.execute(
            'SELECT recipe.title FROM import_job JOIN recipe ON recipe.id = import_job.recipe_id' + saved + ' UNION '
            'SELECT variant.name FROM import_job JOIN variant ON variant.base_recipe_id = import_job.recipe_id' + saved,
            (job_id, job_id),
        )
    ]


def check_in_review(conn: sqlite3.Connection, job_id: str) -> None:
    """NotFoundError if there is no such job, ConflictError if it is already saved, ImportReadingError while a model
    reads it (#360)."""
    _editable(conn, job_id)


# ---- a model's reading, as a background job (#360) ----
#
# Each write is one short statement or transaction: the model call and the file work run outside them all.

MAX_READING_ERROR = 1000
MAX_READING_CODE = 40


def claim_reading(conn: sqlite3.Connection, job_id: str, provider: Provider, *, replace: bool, retry: bool) -> bool:
    """Claim the import's one reading, `queued`, in one statement; False if it is queued or running already (or, to
    `retry`, if the last one did not fail). A retry keeps the replies a failed one received; else they are let go."""
    going_on = ', '.join(f"'{state}'" for state in READING)
    claimable = "reading_state = 'failed'" if retry else f'(reading_state IS NULL OR reading_state NOT IN ({going_on}))'
    cursor = conn.execute(
        f"UPDATE import_job SET reading_state = 'queued', reading_provider = ?, reading_replace = ?, "
        f'reading_started_at = {db.NOW}, reading_finished_at = NULL, reading_error = NULL, reading_error_code = NULL, '
        f'reading_replies = CASE WHEN ? THEN reading_replies END '
        f"WHERE id = ? AND status = 'review' AND {claimable}",
        (provider, int(replace), int(retry), job_id),
    )
    return cursor.rowcount == 1


def start_reading(conn: sqlite3.Connection, job_id: str) -> bool:
    """Mark a queued reading running; False if it is no longer queued (stopped meanwhile, or the import is gone)."""
    cursor = conn.execute(
        "UPDATE import_job SET reading_state = 'running' WHERE id = ? AND reading_state = 'queued'", (job_id,)
    )
    return cursor.rowcount == 1


def finish_reading(conn: sqlite3.Connection, job_id: str) -> None:
    """Mark a running reading done, its kept replies let go; inside the transaction that stores what it read.
    ReadingStoppedError if it is no longer running (marked failed by a stop meanwhile): nothing may be stored."""
    cursor = conn.execute(
        f"UPDATE import_job SET reading_state = 'done', reading_finished_at = {db.NOW}, reading_replies = NULL "
        "WHERE id = ? AND reading_state = 'running'",
        (job_id,),
    )
    if cursor.rowcount != 1:
        raise ReadingStoppedError(f'the reading of import {job_id} was stopped; what it read is not stored')


class ReadingStoppedError(ConflictError):
    """The reading was marked failed (the server stopping) or its import is gone: what it read is not stored."""


def fail_reading(conn: sqlite3.Connection, job_id: str, code: str, error: str) -> bool:
    """Mark a queued or running reading failed, with why; False if none was going on (it ended, or the import is gone).
    Its kept replies stay, for a retry."""
    going_on = ', '.join(f"'{state}'" for state in READING)
    cursor = conn.execute(
        f"UPDATE import_job SET reading_state = 'failed', reading_finished_at = {db.NOW}, reading_error = ?, "
        f'reading_error_code = ? WHERE id = ? AND reading_state IN ({going_on})',
        (clean_text(error)[:MAX_READING_ERROR], code[:MAX_READING_CODE], job_id),
    )
    return cursor.rowcount == 1


def interrupt_readings(conn: sqlite3.Connection, code: str, error: str) -> int:
    """Mark every reading still queued or running failed, with why (a stop or a crash ended it); how many."""
    going_on = ', '.join(f"'{state}'" for state in READING)
    cursor = conn.execute(
        f"UPDATE import_job SET reading_state = 'failed', reading_finished_at = {db.NOW}, reading_error = ?, "
        f'reading_error_code = ? WHERE reading_state IN ({going_on})',
        (clean_text(error)[:MAX_READING_ERROR], code[:MAX_READING_CODE]),
    )
    return cursor.rowcount


def keep_reply(conn: sqlite3.Connection, job_id: str, key: str, reply: dict[str, Any]) -> None:
    """Keep a reply the moment it arrives, under `key` (a digest of what was sent), before it is parsed: one statement.
    While the reading runs, or once it was marked failed under it (the server stopping): a retry reads it then."""
    conn.execute(
        "UPDATE import_job SET reading_replies = json_set(coalesce(reading_replies, '{}'), '$.\"' || ? || '\"', "
        "json(?)) WHERE id = ? AND reading_state IN ('running', 'failed')",
        (key, json.dumps(reply, ensure_ascii=False), job_id),
    )


def kept_replies(conn: sqlite3.Connection, job_id: str) -> dict[str, dict[str, Any]]:
    """The replies kept for the import's reading, by key; empty if none."""
    row = conn.execute('SELECT reading_replies FROM import_job WHERE id = ?', (job_id,)).fetchone()
    if row is None or row[0] is None:
        return {}
    found = json.loads(row[0])
    # Parsed JSON narrows only to dict[Unknown, Unknown]; keep_reply writes nothing but objects under string keys.
    return found if isinstance(found, dict) else {}  # pyright: ignore[reportUnknownVariableType]


def get_reading(conn: sqlite3.Connection, job_id: str) -> Reading:
    """The import's reading; NotFoundError if there is no such import."""
    return _reading(_row(conn, job_id))


def _reading(row: sqlite3.Row) -> Reading:
    return Reading(
        state=row['reading_state'],
        provider=row['reading_provider'],
        replace=bool(row['reading_replace']),
        started_at=row['reading_started_at'],
        finished_at=row['reading_finished_at'],
        error=row['reading_error'],
        error_code=row['reading_error_code'],
    )


class SavedJob(NamedTuple):
    """The recipe a saved job became, and the suggested photos it never took, to delete once the save has committed."""

    recipe: Recipe
    unused_photos: tuple[str, ...]


def save_job(
    conn: sqlite3.Connection,
    job_id: str,
    recipe: Recipe,
    *,
    minted_ids: Collection[str],
    step_photos: Sequence[Sequence[str]] = (),
    updated_at: str | None = None,
) -> SavedJob:
    """Create the reviewed recipe and mark the job saved, in one transaction; return the recipe as stored.

    Every rule for a recipe applies (`recipes.create_recipe`). ConflictError if the job is saved already,
    including by a concurrent save; then nothing is written. Nor is it if the draft was stored since `updated_at`,
    the version the recipe was reviewed from (ImportChangedError; None: not checked).

    `step_photos` lists, for each of the recipe's steps in order, the ids of the import's photos on it (#310). The
    accepted ones become the step's photos, in that order; the rest are never kept. InvalidFieldError for an id that is
    not this import's, or while an accepted photo is on no step: it is never dropped without a word.
    """
    with db.transaction(conn):
        row = _editable(conn, job_id)
        if updated_at is not None and updated_at != row['updated_at']:
            raise _changed(job_id)
        photo, unused = row['photo'], row['suggested_photo']
        kept = accepted_by_step(conn, job_id, step_photos)
        saved = recipes_repo.create_recipe(conn, recipe, minted_ids=minted_ids)
        dropped = _drop_step_photos(conn, job_id)
        _mark_saved(conn, job_id, saved.id)
        # The photos of the review (#220, #310) move to the recipe with it: one file, one owner, at every moment
        # another connection can see. The recipe is created with them, so its revision stays the first.
        if photo is not None:
            conn.execute('UPDATE recipe SET photo = ? WHERE id = ?', (photo, saved.id))
        moved = {p.path for step in kept for p in step}
        for step, step_photo in zip(recipe.steps, kept, strict=False):
            photos_repo.give_step_photos(conn, step.id, step_photo)
        unused_paths = [path for path in dropped if path not in moved] + ([unused] if unused is not None else [])
        return SavedJob(recipes_repo.get_recipe(conn, saved.id), tuple(unused_paths))


def accepted_by_step(
    conn: sqlite3.Connection, job_id: str, step_photos: Sequence[Sequence[str]]
) -> list[list[StepPhoto]]:
    """The accepted photos on each step; refused as `save_job` says."""
    own = {photo.id: photo for photo in _step_photos(conn, job_id)}
    seen: set[str] = set()
    kept: list[list[StepPhoto]] = []
    for s, ids in enumerate(step_photos):
        kept.append([])
        for i, photo_id in enumerate(ids):
            loc = ('steps', s, 'photos', i)
            if photo_id not in own:
                raise InvalidFieldError(loc, 'this photo is no longer one of the import; take it off the step')
            if photo_id in seen:
                raise InvalidFieldError(loc, 'this photo is on another step already')
            seen.add(photo_id)
            if own[photo_id].accepted:
                kept[-1].append(StepPhoto(photo_id, own[photo_id].path, None))
    lost = sum(photo.accepted and photo.id not in seen for photo in own.values())
    if lost:
        what = 'a photo you chose to use is' if lost == 1 else f'{lost} photos you chose to use are'
        way_out = "move it to a step, use it as the recipe's photo, or remove it"
        raise InvalidFieldError(('step_photos',), f'{what} on no step: {way_out}')
    return kept


class SavedVariantJob(NamedTuple):
    """The variant a saved job became, and the photos it did not take, to delete once the save has committed."""

    variant: Variant
    unused_photos: tuple[str, ...]


def save_job_as_variant(conn: sqlite3.Connection, job_id: str, create: Callable[[], Variant]) -> SavedVariantJob:
    """Create the variant `create` stores and mark the job saved, in one transaction; return the variant as stored.

    The job records the variant's base as the recipe it was saved as: the schema links a saved job to a recipe only
    (#275), and a variant lives no longer than its base, so the job and its original go when the base does. The photo
    added in the review becomes the variant's own, as a recipe's import gives the recipe its photo. A variant's own
    steps can't hold photos, so its step photos, accepted ones too, are never kept (#310): the review says so first.
    ConflictError if the job is saved already; then nothing is written.
    """
    with db.transaction(conn):
        row = _editable(conn, job_id)
        photo, suggested = row['photo'], row['suggested_photo']
        variant = create()
        unused = _drop_step_photos(conn, job_id) + ([suggested] if suggested is not None else [])
        _mark_saved(conn, job_id, variant.base_recipe_id)
        if photo is not None:
            # One file, one owner, at every moment another connection can see: the job's column is cleared above.
            conn.execute('UPDATE variant SET photo = ? WHERE id = ?', (photo, variant.id))
            variant = variants_repo.get_variant(conn, variant.id)
        return SavedVariantJob(variant, tuple(unused))


def _mark_saved(conn: sqlite3.Connection, job_id: str, recipe_id: str) -> None:
    # One statement: the CHECKs hold `saved` and `recipe_id` together and a saved job without a draft.
    cursor = conn.execute(
        f"UPDATE import_job SET status = 'saved', recipe_id = ?, draft = NULL, draft_version = NULL, "
        f'draft_raw = NULL, draft_problem = NULL, photo = NULL, suggested_photo = NULL, suggested_photo_note = NULL, '
        f"reading_replies = NULL, updated_at = {db.NOW} WHERE id = ? AND status = 'review'",
        (recipe_id, job_id),
    )
    if cursor.rowcount != 1:
        raise ConflictError(f'import {job_id} has already been saved')


class Discarded(NamedTuple):
    """The files a discarded job leaves for the caller to delete once the delete has committed."""

    original: str | None  # None while another job drafted from the same original still refers to it
    photos: tuple[str, ...]  # its own photo and every one suggested, for the dish or a step (#220, #310)


def discard_job(conn: sqlite3.Connection, job_id: str) -> Discarded:
    """Delete a job in review; return its original's and its photos' stored paths, to delete once this has committed.

    ConflictError for a saved job: its original goes with its recipe.
    """
    with db.transaction(conn):
        row = _editable(conn, job_id)
        steps = _drop_step_photos(conn, job_id)
        conn.execute("DELETE FROM import_job WHERE id = ? AND status = 'review'", (job_id,))
        shared = conn.execute('SELECT 1 FROM import_job WHERE original_path = ?', (row['original_path'],)).fetchone()
        photos = [path for path in (row['photo'], row['suggested_photo'], *steps) if path is not None]
        return Discarded(None if shared else row['original_path'], tuple(photos))


def get_photo(conn: sqlite3.Connection, job_id: str) -> str | None:
    """The stored path of the photo added to a job in review (#220), or None; NotFoundError if there is no job."""
    return _row(conn, job_id)['photo']


def set_photo(conn: sqlite3.Connection, job_id: str, photo: str | None) -> str | None:
    """Point a job in review at a stored photo path, or at none; return the path it had before, for the caller to
    delete once this has committed. NotFoundError, or ConflictError once saved (the photo is then the recipe's)."""
    with db.transaction(conn):
        previous = _editable(conn, job_id)['photo']
        if previous != photo:
            # `updated_at` is left alone: it dates the draft, and `draft_state` compares it, so a photo changed while
            # a model reads the original must not make its reading look stale.
            conn.execute('UPDATE import_job SET photo = ? WHERE id = ?', (photo, job_id))
        return previous


def set_suggested_photo(
    conn: sqlite3.Connection, job_id: str, photo: str | None, note: str | None = None
) -> str | None:
    """Offer a stored photo for a job in review (#220), or none with `note` saying why; return the one offered before,
    for the caller to delete once this has committed. Like `set_photo`, it leaves `updated_at` (the draft's) alone."""
    with db.transaction(conn):
        previous = _in_review(conn, job_id)['suggested_photo']
        conn.execute(
            'UPDATE import_job SET suggested_photo = ?, suggested_photo_note = ? WHERE id = ?',
            (photo, None if note is None else note[:500] or None, job_id),
        )
        return None if previous == photo else previous


def accept_suggested_photo(conn: sqlite3.Connection, job_id: str) -> str | None:
    """Make the photo offered the job's own (#220), only when the cook says so; return the photo it replaces, for the
    caller to delete once this has committed. NotFoundError if none is offered; ConflictError once saved."""
    with db.transaction(conn):
        row = _editable(conn, job_id)
        if row['suggested_photo'] is None:
            raise NotFoundError(f'import {job_id} has no photo to suggest')
        conn.execute(
            'UPDATE import_job SET photo = suggested_photo, suggested_photo = NULL, suggested_photo_note = NULL '
            'WHERE id = ?',
            (job_id,),
        )
        return row['photo']


def dismiss_suggested_photo(conn: sqlite3.Connection, job_id: str) -> str | None:
    """Drop the photo offered (#220), and its note; return its path, to delete once this has committed."""
    with db.transaction(conn):
        previous = _editable(conn, job_id)['suggested_photo']
        conn.execute(
            'UPDATE import_job SET suggested_photo = NULL, suggested_photo_note = NULL WHERE id = ?', (job_id,)
        )
        return previous


# ---- photos suggested for its steps (#310) ----


def set_step_photos(conn: sqlite3.Connection, job_id: str, offers: Sequence[StepPhotoOffer]) -> list[str]:
    """Offer these stored photos for a job's steps, in place of any it had; return the paths nothing refers to now
    (those replaced, and any not taken), for the caller to delete once this has committed.

    Each is put on its step in the stored draft, in the order given. Not taken: one for a step the draft does not
    have, past MAX_STEP_PHOTOS a step or MAX_IMPORT_STEP_PHOTOS in all, or any if the job has no draft. This writes the
    draft, so it belongs with storing one (a capture, a model's reading), before a cook can have it open.
    """
    with db.transaction(conn):
        row = _writable(conn, job_id)
        unused = _drop_step_photos(conn, job_id)
        if row['draft'] is None or not offers:
            return unused + [offer.path for offer in offers]
        draft = parse_draft_text(row['draft'])
        for step in draft['steps']:
            step['photos'] = []
        taken: list[tuple[str, StepPhotoOffer]] = []
        for offer in offers:
            steps = draft['steps']
            on_step = steps[offer.step]['photos'] if 0 <= offer.step < len(steps) else None
            if on_step is None or len(on_step) >= MAX_STEP_PHOTOS or len(taken) >= MAX_IMPORT_STEP_PHOTOS:
                unused.append(offer.path)
                continue
            photo_id = str(uuid.uuid4())
            on_step.append(photo_id)
            taken.append((photo_id, offer))
        text = dump_draft(draft)
        if len(text) > MAX_DRAFT_CHARS:  # no room for the ids: a suggestion never costs the draft
            return unused + [offer.path for _, offer in taken]
        conn.executemany(
            'INSERT INTO import_step_photo (id, import_job_id, path, best_guess) VALUES (?, ?, ?, ?)',
            [(photo_id, job_id, offer.path, int(offer.best_guess)) for photo_id, offer in taken],
        )
        conn.execute(f'UPDATE import_job SET draft = ?, updated_at = {db.NOW} WHERE id = ?', (text, job_id))
        return unused


def get_step_photo(conn: sqlite3.Connection, job_id: str, photo_id: str) -> ImportStepPhoto:
    """One photo suggested for a job's steps; NotFoundError if this job has none of that id."""
    _row(conn, job_id)
    photo = next((photo for photo in _step_photos(conn, job_id) if photo.id == photo_id), None)
    if photo is None:
        raise NotFoundError(f'import {job_id} has no step photo {photo_id}')
    return photo


def accept_step_photo(conn: sqlite3.Connection, job_id: str, photo_id: str) -> None:
    """Mark one photo accepted: saved with its step. Like `set_photo`, it leaves the draft and `updated_at` alone.
    NotFoundError if the job has none of that id; ConflictError once saved."""
    with db.transaction(conn):
        _editable(conn, job_id)
        get_step_photo(conn, job_id, photo_id)
        conn.execute("UPDATE import_step_photo SET state = 'accepted' WHERE id = ?", (photo_id,))


def accept_step_photos(conn: sqlite3.Connection, job_id: str, photo_ids: Sequence[str]) -> None:
    """Mark these photos accepted, as `accept_step_photo` does one; an id the job has no photo of is passed over."""
    with db.transaction(conn):
        _editable(conn, job_id)
        conn.executemany(
            "UPDATE import_step_photo SET state = 'accepted' WHERE id = ? AND import_job_id = ?",
            [(photo_id, job_id) for photo_id in photo_ids],
        )


def dismiss_step_photo(conn: sqlite3.Connection, job_id: str, photo_id: str) -> str | None:
    """Drop one photo, accepted or not; return its path, to delete once this has committed, or None if it was gone.
    The draft may still name it: read, it no longer does."""
    with db.transaction(conn):
        _editable(conn, job_id)
        row = conn.execute(
            'DELETE FROM import_step_photo WHERE id = ? AND import_job_id = ? RETURNING path', (photo_id, job_id)
        ).fetchone()
        return None if row is None else row['path']


def make_step_photo_main(conn: sqlite3.Connection, job_id: str, photo_id: str) -> list[str]:
    """Make one step photo, accepted or not, the job's own photo, and no step's (#437): the same file, so it has one
    owner at every moment. Return the paths it replaces (the job's photo, and one still offered for it), to delete once
    this has committed. Like `dismiss_step_photo`, it leaves the draft and `updated_at` alone. NotFoundError if the job
    has none of that id; ConflictError once saved."""
    with db.transaction(conn):
        row = _editable(conn, job_id)
        photo = get_step_photo(conn, job_id, photo_id)
        conn.execute('DELETE FROM import_step_photo WHERE id = ?', (photo_id,))
        conn.execute(
            'UPDATE import_job SET photo = ?, suggested_photo = NULL, suggested_photo_note = NULL WHERE id = ?',
            (photo.path, job_id),
        )
        return [path for path in (row['photo'], row['suggested_photo']) if path is not None]


def _step_photos(conn: sqlite3.Connection, job_id: str) -> tuple[ImportStepPhoto, ...]:
    rows = conn.execute(
        'SELECT id, path, state, best_guess FROM import_step_photo WHERE import_job_id = ? ORDER BY rowid', (job_id,)
    )
    return tuple(
        ImportStepPhoto(row['id'], row['path'], row['state'] == 'accepted', bool(row['best_guess'])) for row in rows
    )


def _drop_step_photos(conn: sqlite3.Connection, job_id: str) -> list[str]:
    rows = conn.execute('DELETE FROM import_step_photo WHERE import_job_id = ? RETURNING path', (job_id,)).fetchall()
    return [row['path'] for row in rows]


def _keep_stored_photos(stored: dict[str, Any], draft: dict[str, Any], steps: Sequence[int]) -> None:
    """Give these steps of the draft the photos the stored one has at their place, but any another step now names."""
    if len(stored['steps']) != len(draft['steps']):
        return
    named = {photo_id for step in draft['steps'] for photo_id in step['photos']}
    for i in steps:
        draft['steps'][i]['photos'] = [p for p in stored['steps'][i]['photos'] if p not in named]


def _keep_own_photos(conn: sqlite3.Connection, job_id: str, draft: dict[str, Any]) -> None:
    """Take off the draft's steps every photo id this job has no photo of: dismissed since, or never its own."""
    if any(step['photos'] for step in draft['steps']):
        own = {photo.id for photo in _step_photos(conn, job_id)}
        for step in draft['steps']:
            step['photos'] = [photo_id for photo_id in step['photos'] if photo_id in own]


def _row(conn: sqlite3.Connection, job_id: str) -> sqlite3.Row:
    row = conn.execute('SELECT * FROM import_job WHERE id = ?', (job_id,)).fetchone()
    if row is None:
        raise NotFoundError(f'no import with id {job_id}')
    return row


def _in_review(conn: sqlite3.Connection, job_id: str) -> sqlite3.Row:
    row = _row(conn, job_id)
    if row['status'] != 'review':
        raise ConflictError(f'import {job_id} has already been saved')
    return row


def _editable(conn: sqlite3.Connection, job_id: str) -> sqlite3.Row:
    """The job's row if the cook may change it: in review, and no model reading it now (#360)."""
    return _not_reading(conn, _in_review(conn, job_id))


def _not_reading(conn: sqlite3.Connection, row: sqlite3.Row) -> sqlite3.Row:
    """The row, unless a reading goes on of it or of the import it was found in: reading that one again with
    `replace` discards or rewrites its siblings, so they are held as it is (#360)."""
    if row['reading_state'] in READING:
        raise ImportReadingError(
            f'import {row["id"]} is being read by the model; it can be changed once the reading ends'
        )
    parent = row['extracted_from']
    if parent is not None:
        found = conn.execute('SELECT reading_state FROM import_job WHERE id = ?', (parent,)).fetchone()
        if found is not None and found[0] in READING:
            raise ImportReadingError(
                f'import {parent}, where import {row["id"]} was found, is being read by the model; it can be changed '
                'once the reading ends'
            )
    return row


def _writable(conn: sqlite3.Connection, job_id: str) -> sqlite3.Row:
    """The job's row if its draft may be written: in review, and holding no draft of a version this one cannot read."""
    row = _in_review(conn, job_id)
    if row['draft_version'] is not None and row['draft_version'] != DRAFT_VERSION:
        raise UnreadableError(
            f'the draft of import {job_id} was written by a newer Recipeasy (draft version {row["draft_version"]})'
            '; it is not overwritten'
        )
    return row


def _set_draft(
    conn: sqlite3.Connection,
    job_id: str,
    draft: str | None,
    version: int | None,
    raw: str | None,
    problem: str | None,
) -> None:
    conn.execute(
        f'UPDATE import_job SET draft = ?, draft_version = ?, draft_raw = ?, draft_problem = ?, updated_at = {db.NOW} '
        'WHERE id = ?',
        (draft, version, raw, problem, job_id),
    )


def _read_draft(
    conn: sqlite3.Connection, row: sqlite3.Row
) -> tuple[int | None, dict[str, Any] | None, str | None, str | None]:
    """The job's (draft version, draft, raw text, problem) as a read shows them.

    A draft of an unknown version, or one that no longer passes validation, is shown as raw text with the
    reason, never guessed at.
    """
    version, stored = row['draft_version'], row['draft']
    if stored is None:
        return None, None, row['draft_raw'], row['draft_problem']
    if version != DRAFT_VERSION:
        return version, None, stored, f'this draft was written by a newer Recipeasy (draft version {version})'
    try:
        draft = parse_draft_text(stored)
    except DraftError as exc:
        return version, None, stored, str(exc)[:MAX_PROBLEM_CHARS]
    _keep_own_photos(conn, row['id'], draft)
    # A problem beside a draft: a later model reading that left nothing, the draft kept (#45).
    return version, _unmatch_missing(conn, draft), None, row['draft_problem']


def _unmatch_missing(conn: sqlite3.Connection, draft: dict[str, Any]) -> dict[str, Any]:
    """The draft with every ingredient, sub-recipe or sub-recipe variant id that no longer exists set to null.

    An ingredient match lost this way reads as unmatched, low; a candidate since deleted is no longer offered. A line
    that lost only its variant is left on the recipe itself, which the cook did not choose: low, and no longer checked.
    """
    lines = draft['lines']
    for column, table in (('ingredient_id', 'ingredient'), ('sub_recipe_id', 'recipe')):
        ids = {line[column] for line in lines if line[column] is not None}
        if column == 'ingredient_id':
            ids |= {c['ingredient_id'] for line in lines for c in line['candidates']}
        if not ids:
            continue
        found = {
            row[0]
            for row in conn.execute(
                f'SELECT id FROM {table} WHERE id IN (SELECT value FROM json_each(?))', (json.dumps(sorted(ids)),)
            )
        }
        for line in lines:
            if line[column] is not None and line[column] not in found:
                line[column] = None
                if column == 'ingredient_id':
                    line['confidence']['ingredient'] = 'low'
                else:
                    line['sub_recipe_variant_id'] = None  # a variant goes with its recipe
            if column == 'ingredient_id':
                line['candidates'] = [c for c in line['candidates'] if c['ingredient_id'] in found]
    # A variant since deleted, or no longer of that recipe, leaves the line linked to the recipe itself.
    for line in lines:
        variant = line['sub_recipe_variant_id']
        if (
            variant is not None
            and conn.execute(
                'SELECT 1 FROM variant WHERE id = ? AND base_recipe_id = ?', (variant, line['sub_recipe_id'])
            ).fetchone()
            is None
        ):
            line['sub_recipe_variant_id'] = None
            line['confidence']['ingredient'] = 'low'
            line['checked'] = [part for part in line['checked'] if part != 'ingredient']
    return draft
