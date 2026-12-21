"""Import jobs: a capture's stored original, its draft, and its review status, until it is saved or discarded.

A job is created in `review`. Saving it creates the recipe and marks the job `saved` in one transaction, clearing
the draft (the recipe is now the truth) and keeping the row and its original as provenance for as long as the
recipe lives. Discarding deletes the row; the caller deletes the original's file once that has committed.

The draft is JSON (`domain/draft.py`), not tables, so the ingredient and sub-recipe ids in it are not foreign keys:
saving re-checks every reference through `recipes.create_recipe`, and a read shows an id that no longer exists as
unmatched (null).
"""

import json
import sqlite3
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Any, NamedTuple
from urllib.parse import urlsplit

from recipeasy import db
from recipeasy.domain.draft import (
    DRAFT_VERSION,
    MAX_DRAFT_CHARS,
    DraftError,
    clean_text,
    dump_draft,
    parse_draft_text,
    validate_draft,
)
from recipeasy.domain.errors import ConflictError, InvalidFieldError, NotFoundError, UnreadableError
from recipeasy.domain.model_draft import RecipeName
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.variant import Variant
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.repositories import variants as variants_repo

_NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
MAX_PROBLEM_CHARS = 1000


@dataclass(frozen=True)
class Duplicate:
    """Another job with the same original bytes or the same final URL."""

    id: str
    status: str
    recipe_id: str | None


@dataclass(frozen=True)
class ImportJob:
    """One import job as stored, its draft read and checked, with the other jobs it duplicates."""

    id: str
    status: str
    source_kind: str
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
    model_outcome: str | None = None
    # A photo the cook added in the review (#220), stored under photos/; it becomes the recipe's when saved.
    photo: str | None = None
    # A photo offered for it (#220), cut from its original or fetched from its page; the cook accepts or dismisses it.
    suggested_photo: str | None = None
    suggested_photo_note: str | None = None  # why a page's photo could not be offered


@dataclass(frozen=True)
class JobSummary:
    """A job in review as the list shows it: a title from its draft, else its file name, else its site."""

    id: str
    source_kind: str
    title: str | None
    created_at: str
    duplicates: int  # other jobs with the same original bytes or the same final URL, saved ones too
    variant_of_import: str | None = None  # the job holding its base, for a variant read beside it


def create_job(
    conn: sqlite3.Connection,
    *,
    source_kind: str,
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
    their photos and suggested photos (#220), for the caller to delete once this has committed."""
    with db.transaction(conn):
        rows = conn.execute(
            "DELETE FROM import_job WHERE extracted_from = ? AND status = 'review' RETURNING photo, suggested_photo",
            (job_id,),
        ).fetchall()
        return [path for row in rows for path in row if path is not None]


def get_job(conn: sqlite3.Connection, job_id: str) -> ImportJob:
    """Read one job; NotFoundError if there is none."""
    with db.read_snapshot(conn):
        row = _row(conn, job_id)
        draft_version, draft, raw, problem = _read_draft(conn, row)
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
        photo=row['photo'],
        suggested_photo=row['suggested_photo'],
        suggested_photo_note=row['suggested_photo_note'],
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


def _title(row: sqlite3.Row) -> str | None:
    if isinstance(row['draft_title'], str) and row['draft_title'].strip():
        return row['draft_title']
    if row['original_name'] is not None:
        return row['original_name']
    url = row['final_url'] or row['source_url']
    return urlsplit(url).hostname if url else None


def original_paths(conn: sqlite3.Connection) -> set[str]:
    """Every stored original some job refers to."""
    return {row[0] for row in conn.execute('SELECT original_path FROM import_job')}


def update_draft(conn: sqlite3.Connection, job_id: str, document: Any) -> None:
    """Replace a job's draft with `document`, validated and cleaned; any raw extractor output is dropped.

    InvalidFieldError where the draft breaks the schema; ConflictError once the job is saved; UnreadableError if
    the stored draft is of a version this Recipeasy does not know, which is never overwritten.
    """
    try:
        draft = validate_draft(document)
    except DraftError as exc:
        raise InvalidFieldError(exc.loc, exc.message) from exc
    with db.transaction(conn):
        _writable(conn, job_id)
        _set_draft(conn, job_id, dump_draft(draft), DRAFT_VERSION, None, None)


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
        f'UPDATE import_job SET model_outcome = ?, model_extracted_at = {_NOW}, updated_at = {_NOW} WHERE id = ?',
        (outcome, job_id),
    )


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
    """Note why a later extraction left nothing, keeping the draft (or raw output) the job already has (#45)."""
    with db.transaction(conn):
        _writable(conn, job_id)
        conn.execute(
            f'UPDATE import_job SET draft_problem = ?, updated_at = {_NOW} WHERE id = ?',
            (clean_text(problem)[:MAX_PROBLEM_CHARS], job_id),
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
    """NotFoundError if there is no such job, ConflictError if it is already saved."""
    _in_review(conn, job_id)


class SavedJob(NamedTuple):
    """The recipe a saved job became, and a suggested photo it never took, to delete once the save has committed."""

    recipe: Recipe
    unused_photo: str | None


def save_job(conn: sqlite3.Connection, job_id: str, recipe: Recipe, *, minted_ids: Collection[str]) -> SavedJob:
    """Create the reviewed recipe and mark the job saved, in one transaction; return the recipe as stored.

    Every rule for a recipe applies (`recipes.create_recipe`). ConflictError if the job is saved already,
    including by a concurrent save; then nothing is written.
    """
    with db.transaction(conn):
        row = _in_review(conn, job_id)
        photo, unused = row['photo'], row['suggested_photo']
        saved = recipes_repo.create_recipe(conn, recipe, minted_ids=minted_ids)
        _mark_saved(conn, job_id, saved.id)
        if photo is None:
            return SavedJob(saved, unused)
        # The photo added in the review (#220) moves to the recipe with it: one file, one owner, at every moment
        # another connection can see. The recipe is created with it, so its revision stays the first.
        conn.execute('UPDATE recipe SET photo = ? WHERE id = ?', (photo, saved.id))
        return SavedJob(recipes_repo.get_recipe(conn, saved.id), unused)


class SavedVariantJob(NamedTuple):
    """The variant a saved job became, and a suggested photo it never took, to delete once the save has committed."""

    variant: Variant
    unused_photo: str | None


def save_job_as_variant(conn: sqlite3.Connection, job_id: str, create: Callable[[], Variant]) -> SavedVariantJob:
    """Create the variant `create` stores and mark the job saved, in one transaction; return the variant as stored.

    The job records the variant's base as the recipe it was saved as: the schema links a saved job to a recipe only
    (#275), and a variant lives no longer than its base, so the job and its original go when the base does. The photo
    added in the review becomes the variant's own, as a recipe's import gives the recipe its photo. ConflictError if
    the job is saved already; then nothing is written.
    """
    with db.transaction(conn):
        row = _in_review(conn, job_id)
        photo, unused = row['photo'], row['suggested_photo']
        variant = create()
        _mark_saved(conn, job_id, variant.base_recipe_id)
        if photo is not None:
            # One file, one owner, at every moment another connection can see: the job's column is cleared above.
            conn.execute('UPDATE variant SET photo = ? WHERE id = ?', (photo, variant.id))
            variant = variants_repo.get_variant(conn, variant.id)
        return SavedVariantJob(variant, unused)


def _mark_saved(conn: sqlite3.Connection, job_id: str, recipe_id: str) -> None:
    # One statement: the CHECKs hold `saved` and `recipe_id` together and a saved job without a draft.
    cursor = conn.execute(
        f"UPDATE import_job SET status = 'saved', recipe_id = ?, draft = NULL, draft_version = NULL, "
        f'draft_raw = NULL, draft_problem = NULL, photo = NULL, '
        f"suggested_photo = NULL, suggested_photo_note = NULL, updated_at = {_NOW} WHERE id = ? AND status = 'review'",
        (recipe_id, job_id),
    )
    if cursor.rowcount != 1:
        raise ConflictError(f'import {job_id} has already been saved')


class Discarded(NamedTuple):
    """The files a discarded job leaves for the caller to delete once the delete has committed."""

    original: str | None  # None while another job drafted from the same original still refers to it
    photo: str | None  # the photo the cook added in the review (#220), if any
    suggested_photo: str | None  # the photo offered and never accepted (#220), if any


def discard_job(conn: sqlite3.Connection, job_id: str) -> Discarded:
    """Delete a job in review; return its original's and its photo's stored paths, to delete once this has committed.

    ConflictError for a saved job: its original goes with its recipe.
    """
    with db.transaction(conn):
        row = _in_review(conn, job_id)
        conn.execute("DELETE FROM import_job WHERE id = ? AND status = 'review'", (job_id,))
        shared = conn.execute('SELECT 1 FROM import_job WHERE original_path = ?', (row['original_path'],)).fetchone()
        return Discarded(None if shared else row['original_path'], row['photo'], row['suggested_photo'])


def get_photo(conn: sqlite3.Connection, job_id: str) -> str | None:
    """The stored path of the photo added to a job in review (#220), or None; NotFoundError if there is no job."""
    return _row(conn, job_id)['photo']


def set_photo(conn: sqlite3.Connection, job_id: str, photo: str | None) -> str | None:
    """Point a job in review at a stored photo path, or at none; return the path it had before, for the caller to
    delete once this has committed. NotFoundError, or ConflictError once saved (the photo is then the recipe's)."""
    with db.transaction(conn):
        previous = _in_review(conn, job_id)['photo']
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
        row = _in_review(conn, job_id)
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
        previous = _in_review(conn, job_id)['suggested_photo']
        conn.execute(
            'UPDATE import_job SET suggested_photo = NULL, suggested_photo_note = NULL WHERE id = ?', (job_id,)
        )
        return previous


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
        f'UPDATE import_job SET draft = ?, draft_version = ?, draft_raw = ?, draft_problem = ?, updated_at = {_NOW} '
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
    # A problem beside a draft: a later model reading that left nothing, the draft kept (#45).
    return version, _unmatch_missing(conn, draft), None, row['draft_problem']


def _unmatch_missing(conn: sqlite3.Connection, draft: dict[str, Any]) -> dict[str, Any]:
    """The draft with every ingredient, sub-recipe or sub-recipe variant id that no longer exists set to null.

    An ingredient match lost this way reads as unmatched, low; a candidate since deleted is no longer offered.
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
    return draft
