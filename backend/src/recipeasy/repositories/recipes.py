"""Recipes with their ingredient lines, steps, step inputs, step photos and manual tags.

A save is one transaction: the recipe row, its lines (with their normalised quantities), steps,
step inputs and tags are all written, or none are. Lines and steps keep their stable ids across
edits and reordering; their order is their position in the recipe's tuples. A sub-recipe multiple is
stored with unit 'x', however it was spelled ("batch", "×", or a bare number), its typed text kept.
The checks before a save are in `recipe_checks` and `sub_recipe_amounts`, the photos in `recipe_photos`.
"""

import hashlib
import json
import sqlite3
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Literal, NamedTuple
from urllib.parse import urlsplit

from recipeasy import db
from recipeasy.domain.catalogue import Region, Tag
from recipeasy.domain.errors import (
    DeletionChangedError,
    IdTakenError,
    InUseError,
    InvalidFieldError,
    NotFoundError,
    RevisionChangedError,
)
from recipeasy.domain.names import name_key
from recipeasy.domain.recipe import (
    ExtraYield,
    IngredientLine,
    Portion,
    Recipe,
    Step,
    StepPhoto,
    normalise_multiple,
    recipe_name_key,
)
from recipeasy.repositories import (
    catalogue,
    library_writes,
    patch_uses,
    recipe_checks,
    recipe_photos,
    tags,
    variant_review,
)
from recipeasy.repositories.lines import normalised_columns
from recipeasy.repositories.sub_recipe_amounts import (
    Yields,
    check_switched_lines_read_the_same,
    check_yield_still_serves_users,
    extra_yields_of,
    variant_meta,
    variant_yields,
)

if TYPE_CHECKING:  # for its type only: repositories.imports imports this module
    from recipeasy.repositories.imports import SourceKind

# Everything a client writes in a recipe body. `photo` is not among them: `set_photo` sets it, and an update keeps it.
_WRITABLE = (
    'title',
    'description',
    'yield_quantity',
    'yield_unit',
    'yield_label',
    'work_time_s',
    'total_time_s',
    'complexity',
    'tin_size',
    'servings_low',
    'servings_high',
    'measured_weight_g',
    'source',
    'notes',
    'region',
    'region_inferred',
)
# Without `position`, which is written from the item's place in the recipe's tuple.
_LINE_COLUMNS = (
    'group_label',
    'quantity_text',
    'quantity',
    'unit',
    'item_size',
    'normalised_quantity',
    'normalised_unit',
    'ingredient_id',
    'sub_recipe_id',
    'sub_recipe_variant_id',
    'optional',
    'prep_note',
)
_STEP_COLUMNS = ('text', 'duration_s', 'temperature', 'temperature_unit')
# What every write to a recipe's own data sets, in the same statement (#106); tags added in bulk (`add_type_tags`)
# raise only the revision.
STAMP = f'updated_at = {db.NOW}, revision = revision + 1'


def get_recipe(conn: sqlite3.Connection, recipe_id: str) -> Recipe:
    """Return the recipe with this id, with its lines, steps and tags, or raise NotFoundError."""
    found = _load_recipes(conn, 'WHERE id = ?', (recipe_id,))
    if not found:
        raise NotFoundError(f'no recipe with id {recipe_id}')
    return found[0]


def list_recipes(conn: sqlite3.Connection) -> list[Recipe]:
    """Return every recipe, ordered by the name key of its title."""
    # Sorted in Python: the name key folds case and accents beyond ASCII, which COLLATE NOCASE does not.
    return sorted(_load_recipes(conn, '', ()), key=lambda recipe: (name_key(recipe.title), recipe.id))


def create_recipe(conn: sqlite3.Connection, recipe: Recipe, *, minted_ids: Collection[str]) -> Recipe:
    """Store a new recipe; return it as stored, with normalised quantities filled in.

    `minted_ids` are the line and step ids the caller has just generated for new items. A new recipe
    owns no lines or steps yet, so every line and step id must be among them. An id some recipe already has is
    refused with IdTakenError: a client that proposed the id and retries a create gets that, not a second recipe.
    """
    recipe = _with_multiples_normalised(conn, recipe)
    with library_writes.library_write(conn) as write:
        write.recipes(recipe.id)
        if conn.execute('SELECT 1 FROM recipe WHERE id = ?', (recipe.id,)).fetchone() is not None:
            raise IdTakenError(f'a recipe with id {recipe.id} already exists')
        recipe_checks.check(conn, recipe, minted_ids)
        columns = ', '.join(_WRITABLE)
        conn.execute(
            f'INSERT INTO recipe (id, {columns}) VALUES (?, {", ".join("?" * len(_WRITABLE))})',
            (recipe.id, *_recipe_values(recipe)),
        )
        _write_contents(conn, recipe)
        return get_recipe(conn, recipe.id)


def check_new(conn: sqlite3.Connection, recipe: Recipe, *, minted_ids: Collection[str]) -> None:
    """InvalidFieldError if `create_recipe` would refuse the recipe; nothing is written."""
    recipe_checks.check(conn, _with_multiples_normalised(conn, recipe), minted_ids)


class SavedRecipe(NamedTuple):
    """A recipe as stored after an edit, and the photo files the edit left unreferenced."""

    recipe: Recipe
    removed_photos: list[str]


def update_recipe(
    conn: sqlite3.Connection,
    recipe: Recipe,
    *,
    minted_ids: Collection[str],
    expected_revision: int | None = None,
    keep_extra_yields: bool = False,
    keep_aliases: bool = False,
) -> SavedRecipe:
    """Replace a stored recipe's fields, lines, steps and tags; return it as stored, with the photo paths it dropped.

    A line or step whose id the recipe already has is updated in place (same id, new position and
    fields, its photos kept); one with an id in `minted_ids` is added; the recipe's lines and steps left
    out are deleted, a step with its photos. Their stored paths are returned for the caller to delete once
    this has committed. Any other id, including one belonging to another recipe, is refused with
    InvalidFieldError. The recipe's variants are re-checked in the same transaction: one whose patch no
    longer applies cleanly is marked `needs_review`, and one that now does, `ok`
    (`variant_review.recheck_variants`). With `expected_revision`, a recipe at any other revision is refused with
    RevisionChangedError before anything is checked or written. With `keep_extra_yields`, the recipe keeps the extra
    yields it has stored, whatever `recipe` holds (sent by a client from before them, which knows of none); with
    `keep_aliases`, likewise its aliases (#268).
    """
    recipe = _with_multiples_normalised(conn, recipe)
    with library_writes.library_write(conn) as write:
        write.recipes(recipe.id)  # its parents' rows read it too: the rebuild takes them in
        if conn.execute('SELECT 1 FROM recipe WHERE id = ?', (recipe.id,)).fetchone() is None:
            raise NotFoundError(f'no recipe with id {recipe.id}')
        check_revision(conn, recipe.id, expected_revision)
        if keep_extra_yields:
            recipe = replace(recipe, extra_yields=extra_yields_of(conn, [recipe.id]).get(recipe.id, ()))
        if keep_aliases:
            recipe = replace(recipe, aliases=aliases_of(conn, [recipe.id]).get(recipe.id, ()))
        try:
            recipe_checks.check(conn, recipe, minted_ids, before=get_recipe(conn, recipe.id))
        except InvalidFieldError as exc:
            if keep_aliases and exc.loc[:1] == ('aliases',):
                # The client sent no aliases, so it cannot show a problem on one: a kept alias can only clash with
                # the new title, so the title is where it is said.
                message = f'{recipe.title!r} is already another name of this recipe: remove it there first'
                raise InvalidFieldError(('title',), message) from exc
            raise
        check_yield_still_serves_users(conn, recipe)
        check_switched_lines_read_the_same(conn, recipe)
        recipe_checks.check_variants_keep_their_yields(conn, recipe)
        assignments = ', '.join(f'{column} = ?' for column in _WRITABLE)
        conn.execute(f'UPDATE recipe SET {assignments}, {STAMP} WHERE id = ?', (*_recipe_values(recipe), recipe.id))
        # Read before the steps go: deleting a step deletes its photo rows with it (ON DELETE CASCADE).
        dropped = conn.execute(
            'SELECT p.path FROM step_photo p JOIN step s ON s.id = p.step_id '
            'WHERE s.recipe_id = ? AND s.id NOT IN (SELECT value FROM json_each(?))',
            (recipe.id, json.dumps([step.id for step in recipe.steps])),
        ).fetchall()
        _write_contents(conn, recipe)
        # A removed line or step may be one a variant's patch targets: mark those variants in this same save.
        variant_review.recheck_variants(conn, recipe.id)
        return SavedRecipe(get_recipe(conn, recipe.id), [row['path'] for row in dropped])


class TagAddition(NamedTuple):
    """Type tags to add to a recipe, if it is still at the revision they were chosen for."""

    recipe_id: str
    revision: int
    tag_ids: tuple[str, ...]


AdditionStatus = Literal['added', 'changed', 'gone', 'tag_gone']
"""Added (or there already); or not, as the recipe changed since, or was deleted, or a tag is no longer a type tag."""


def add_type_tags(conn: sqlite3.Connection, additions: Sequence[TagAddition]) -> list[AdditionStatus]:
    """Add type tags to many recipes (#288), each only if it is at its expected revision; what became of each, in order.

    Nothing else of a recipe changes but its revision; the tags it has stay. Its `updated_at` stays too, as when a tag
    is merged or deleted: tagging many old recipes at once must not put them first on the newest-first shelves. A recipe
    gets all of its tags or none, and one refused holds up no other. One that has them all is 'added' whatever its
    revision, with nothing written: the answer to an earlier try may have been lost. One library write, its derived rows
    rebuilt once at the end.
    """
    done: list[AdditionStatus] = []
    with library_writes.library_write(conn) as write:
        write.no_rows()  # until a recipe gets its tags
        for recipe_id, revision, tag_ids in additions:
            row = conn.execute('SELECT revision FROM recipe WHERE id = ?', (recipe_id,)).fetchone()
            wanted = set(tag_ids)
            known, had = conn.execute(
                'SELECT count(*), count(rt.tag_id) FROM tag t '
                'LEFT JOIN recipe_tag rt ON rt.tag_id = t.id AND rt.recipe_id = ? '
                "WHERE t.kind = 'type' AND t.id IN (SELECT value FROM json_each(?))",
                (recipe_id, json.dumps(sorted(wanted))),
            ).fetchone()
            if row is None:
                done.append('gone')
            elif had == len(wanted):
                done.append('added')
            elif row['revision'] != revision:
                done.append('changed')
            elif known != len(wanted):
                done.append('tag_gone')
            else:
                conn.executemany(
                    'INSERT OR IGNORE INTO recipe_tag (recipe_id, tag_id) VALUES (?, ?)',
                    [(recipe_id, tag_id) for tag_id in sorted(wanted)],
                )
                conn.execute('UPDATE recipe SET revision = revision + 1 WHERE id = ?', (recipe_id,))
                variant_review.recheck_variants(conn, recipe_id)  # as any save of a base does
                write.recipes(recipe_id)
                done.append('added')
    return done


class DeletedImport(NamedTuple):
    """An import job deleted with a recipe: 'url', 'file' or 'text', and its file's name or its page's host."""

    source_kind: 'SourceKind'
    name: str | None  # none for typed text or an unnamed file


class Deletion(NamedTuple):
    """What deleting a recipe takes with it beyond its own rows, or why it is refused."""

    revision: int
    photo: str | None  # stored paths, as in `step_photos` and `originals`
    step_photos: tuple[str, ...]
    imports: tuple[DeletedImport, ...]  # what it, and any variant it had, was imported from
    originals: tuple[str, ...]
    originals_kept: int  # of those imports, for an import of something else that shares them
    fingerprint: str  # of the recipe's revision and exactly these photos, imports and originals, the kept ones too
    refusal: str | None


def _host_of(url: str | None) -> str | None:
    """A stored page address's host; an empty or missing address as it is."""
    return url and urlsplit(url).hostname


def deletion(conn: sqlite3.Connection, recipe_id: str) -> Deletion:
    """What `delete_recipe` would delete now, or why it would refuse; NotFoundError if there is no such recipe."""
    with db.read_snapshot(conn):
        recipe = get_recipe(conn, recipe_id)
        # An original is deleted with its job, unless another job drafted from it still uses it (#45). A job going with
        # this recipe too (a variant's import records its base, #275) keeps nothing: it is deleted in the same cascade.
        jobs = conn.execute(
            'SELECT id, source_kind, original_name, coalesce(final_url, source_url) AS url, original_path, EXISTS '
            '(SELECT 1 FROM import_job AS other '
            'WHERE other.original_path = job.original_path AND other.id != job.id '
            'AND other.recipe_id IS NOT job.recipe_id) AS shared '
            'FROM import_job AS job WHERE recipe_id = ? ORDER BY created_at, rowid',
            (recipe_id,),
        ).fetchall()
        step_photos = tuple(photo.path for step in recipe.steps for photo in step.photos)
        originals = tuple(dict.fromkeys(job['original_path'] for job in jobs if not job['shared']))
        kept = tuple(dict.fromkeys(job['original_path'] for job in jobs if job['shared']))
        # The revision alone would miss the imports: one saved as a variant deleted since, or gone from an original.
        listed = [recipe.id, recipe.revision, recipe.photo, step_photos, [job['id'] for job in jobs], originals, kept]
        return Deletion(
            revision=recipe.revision,
            photo=recipe.photo,
            step_photos=step_photos,
            imports=tuple(
                DeletedImport(job['source_kind'], job['original_name'] or _host_of(job['url'])) for job in jobs
            ),
            originals=originals,
            originals_kept=len(kept),
            fingerprint=hashlib.sha256(json.dumps(listed).encode()).hexdigest(),
            refusal=_deletion_refusal(conn, recipe),
        )


def delete_recipe(conn: sqlite3.Connection, recipe_id: str, *, expected_fingerprint: str | None = None) -> list[str]:
    """Delete a recipe and what it owns; refused with InUseError while it has variants, or a recipe or patch uses it.

    Its import job, if it was imported, goes with it (ON DELETE CASCADE). Returns the stored paths of its photo,
    its step photos and its import original, for the caller to delete once this has committed. DeletionChangedError
    if it would not delete what `expected_fingerprint` was read for (`deletion`).
    """
    with library_writes.library_write(conn) as write:
        write.recipes(recipe_id)
        gone = deletion(conn, recipe_id)
        if gone.refusal is not None:
            raise InUseError(gone.refusal)
        if expected_fingerprint not in (None, gone.fingerprint):
            raise DeletionChangedError('the recipe, or what would be deleted with it, has changed since it was read')
        conn.execute('DELETE FROM recipe WHERE id = ?', (recipe_id,))
        return [*([] if gone.photo is None else [gone.photo]), *gone.step_photos, *gone.originals]


def _deletion_refusal(conn: sqlite3.Connection, recipe: Recipe) -> str | None:
    """Why a recipe cannot be deleted, naming what uses it; None if it can."""
    # A base's variants are the user's to delete (#27).
    rows = conn.execute('SELECT name, name_key FROM variant WHERE base_recipe_id = ?', (recipe.id,)).fetchall()
    if rows:
        names = ', '.join(repr(row['name']) for row in sorted(rows, key=lambda row: row['name_key']))
        what, them = ('a variant', 'it') if len(rows) == 1 else ('variants', 'them')
        return f'recipe {recipe.title!r} has {what} {names}; delete {them} first'
    if users := patch_uses.variants_using(conn, 'sub_recipe', recipe.id):
        return patch_uses.in_use_message(f'recipe {recipe.title!r}', users)
    # The schema refuses these too (a NO ACTION foreign key), but could not say which they are.
    rows = conn.execute(
        'SELECT DISTINCT r.title FROM ingredient_line l JOIN recipe r ON r.id = l.recipe_id '
        'WHERE l.sub_recipe_id = ? ORDER BY r.title',
        (recipe.id,),
    ).fetchall()
    if rows:
        names = ', '.join(repr(row['title']) for row in rows)
        whom = 'that recipe' if len(rows) == 1 else 'them'
        return f'recipe {recipe.title!r} is a sub-recipe of {names}; remove it from {whom} first'
    return None


def check_revision(conn: sqlite3.Connection, recipe_id: str, expected: int | None) -> None:
    """Refuse with RevisionChangedError, carrying the recipe as stored, unless it is at revision `expected`.

    None expects nothing (an unconditional write). The recipe must exist. Called inside a write's transaction, it
    holds the write lock, so nothing can change the recipe between this check and the write.
    """
    if expected is None:
        return
    row = conn.execute('SELECT revision FROM recipe WHERE id = ?', (recipe_id,)).fetchone()
    if row is None:
        raise NotFoundError(f'no recipe with id {recipe_id}')
    if row['revision'] != expected:
        raise RevisionChangedError(get_recipe(conn, recipe_id))


def _with_multiples_normalised(conn: sqlite3.Connection, recipe: Recipe, *, skip_variants: bool = False) -> Recipe:
    """The recipe with every sub-recipe multiple's unit stored as 'x', so display and scaling read one form.

    `skip_variants`: lines choosing a variant are left as they are (an export's, read against variants not stored yet).
    """

    def normalised(line: IngredientLine) -> IngredientLine:
        if line.sub_recipe_id is None or (skip_variants and line.sub_recipe_variant_id is not None):
            return line
        # Its sub-recipe's yield unit decides whether "1 batch" is a multiple or a share of that yield: the unit of the
        # variant it chooses, when that sets its own yield (patch v2).
        row = conn.execute('SELECT yield_unit FROM recipe WHERE id = ?', (line.sub_recipe_id,)).fetchone()
        unit = variant_meta(conn, line.sub_recipe_variant_id).get('yield_unit', row['yield_unit'] if row else None)
        return normalise_multiple(replace(line, sub_recipe_yield_unit=unit))

    return replace(recipe, lines=tuple(normalised(line) for line in recipe.lines))


# ---- restoring an export (#49) ----


def restore_recipes(
    conn: sqlite3.Connection, recipes: Sequence[Recipe], *, step_photo_created: Mapping[str, str] | None = None
) -> None:
    """Store recipes from an export with their ids, timestamps, photo paths and step photos, as one library write.

    Every recipe row goes in first, so a line can name any of them as a sub-recipe; then each recipe's lines,
    steps, step inputs and tags are written as a save writes them, sub-recipe multiples stored as 'x' and
    normalised quantities worked out again from the catalogue. The caller has checked each recipe as a save
    does (`validate_recipe`) and the references and cycles across the whole export. Lines are stored without
    their sub-recipe variant, which need not exist yet: `restore_line_variants` sets them once the variants
    do. Every resolved row is rebuilt at the end of the outermost library write. `step_photo_created` gives step
    photos' timestamps by id; one not in it is stamped now.
    """
    created = step_photo_created or {}
    with library_writes.library_write(conn) as write:
        write.everything()
        columns = ', '.join(_WRITABLE)
        conn.executemany(
            f'INSERT INTO recipe (id, {columns}, photo, created_at, updated_at, revision) '
            f'VALUES (?, {", ".join("?" * len(_WRITABLE))}, ?, ?, ?, ?)',
            [
                (recipe.id, *_recipe_values(recipe), recipe.photo)
                + (recipe.created_at, recipe.updated_at, recipe.revision)
                for recipe in recipes
            ],
        )
        for recipe in recipes:
            # A line choosing a variant keeps the unit the caller read against that variant's yield (#287): the
            # variant is not stored yet, so its own yield unit cannot be read here.
            normalised = _with_multiples_normalised(conn, recipe, skip_variants=True)
            lines = tuple(replace(line, sub_recipe_variant_id=None) for line in normalised.lines)
            _write_contents(conn, replace(recipe, lines=lines))
            conn.executemany(
                'INSERT INTO step_photo (id, step_id, position, path, caption, created_at) '
                f'VALUES (?, ?, ?, ?, ?, coalesce(?, {db.NOW}))',
                [
                    (
                        photo.id,
                        step.id,
                        position,
                        photo.path,
                        recipe_photos.stored_caption(photo.caption),
                        created.get(photo.id),
                    )
                    for step in recipe.steps
                    for position, photo in enumerate(step.photos)
                ],
            )


def restore_line_variants(conn: sqlite3.Connection, recipes: Iterable[Recipe]) -> None:
    """Set the sub-recipe variant of each restored line that has one; call it once the variants are stored."""
    with library_writes.library_write(conn) as write:
        write.everything()
        conn.executemany(
            'UPDATE ingredient_line SET sub_recipe_variant_id = ? WHERE id = ?',
            [
                (line.sub_recipe_variant_id, line.id)
                for recipe in recipes
                for line in recipe.lines
                if line.sub_recipe_variant_id is not None
            ],
        )


# ---- writing ----


def _recipe_values(recipe: Recipe) -> tuple[object, ...]:
    return tuple(getattr(recipe, column) for column in _WRITABLE)


def _write_contents(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Bring the stored lines, steps, step inputs and tags in line with `recipe`, keeping ids."""
    # Inputs are rewritten wholesale: they have no id of their own for anything to point at.
    conn.execute('DELETE FROM step_input WHERE recipe_id = ?', (recipe.id,))
    _write_rows(
        conn,
        recipe.id,
        'ingredient_line',
        _LINE_COLUMNS,
        [(line.id, _line_values(conn, line, recipe.region)) for line in recipe.lines],
    )
    _write_rows(conn, recipe.id, 'step', _STEP_COLUMNS, [(step.id, _step_values(step)) for step in recipe.steps])
    for step in recipe.steps:
        # Inserted in the step's order; reads return them by rowid, so that order is kept.
        conn.executemany(
            'INSERT INTO step_input (recipe_id, step_id, line_id, from_step_id, portion_kind, portion_value) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            [(recipe.id, step.id, line_id, None, *_portion_values(step, line_id)) for line_id in step.input_line_ids]
            + [
                (recipe.id, step.id, None, from_step_id, *_portion_values(step, from_step_id))
                for from_step_id in step.input_step_ids
            ],
        )
    _write_extra_yields(conn, recipe)
    _write_aliases(conn, recipe)
    conn.execute('DELETE FROM recipe_tag WHERE recipe_id = ?', (recipe.id,))
    for tag in recipe.tags:
        conn.execute('INSERT INTO recipe_tag (recipe_id, tag_id) VALUES (?, ?)', (recipe.id, tags.store_tag(conn, tag)))


def _write_extra_yields(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Rewrite the recipe's extra yields at positions 0, 1, 2, … in list order; they have no id of their own."""
    conn.execute('DELETE FROM recipe_extra_yield WHERE recipe_id = ?', (recipe.id,))
    conn.executemany(
        'INSERT INTO recipe_extra_yield (recipe_id, position, quantity, unit, note, tin) VALUES (?, ?, ?, ?, ?, ?)',
        [
            (recipe.id, position, extra.quantity, extra.unit, extra.note, extra.tin)
            for position, extra in enumerate(recipe.extra_yields)
        ],
    )


def _write_aliases(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Rewrite the recipe's aliases at positions 0, 1, 2, … in list order, each with its key."""
    conn.execute('DELETE FROM recipe_alias WHERE recipe_id = ?', (recipe.id,))
    conn.executemany(
        'INSERT INTO recipe_alias (recipe_id, position, alias, alias_key) VALUES (?, ?, ?, ?)',
        [(recipe.id, position, alias, recipe_name_key(alias)) for position, alias in enumerate(recipe.aliases)],
    )


def aliases_of(conn: sqlite3.Connection, recipe_ids: Collection[str]) -> dict[str, tuple[str, ...]]:
    """The stored aliases of each of `recipe_ids` that has any, in order (#268)."""
    found: dict[str, list[str]] = {}
    for row in conn.execute(
        'SELECT recipe_id, alias FROM recipe_alias WHERE recipe_id IN (SELECT value FROM json_each(?)) '
        'ORDER BY recipe_id, position',
        (json.dumps(list(recipe_ids)),),
    ):
        found.setdefault(row['recipe_id'], []).append(row['alias'])
    return {recipe_id: tuple(aliases) for recipe_id, aliases in found.items()}


def _portion_values(step: Step, input_id: str) -> tuple[str | None, float | None]:
    """The portion columns of one of the step's inputs: kind and value, or two nulls for the whole."""
    portion = step.portion(input_id)
    return (None, None) if portion is None else (portion.kind, portion.value)


def _write_rows(
    conn: sqlite3.Connection,
    recipe_id: str,
    table: str,
    columns: tuple[str, ...],
    rows: list[tuple[str, tuple[object, ...]]],
) -> None:
    """Upsert a recipe's lines or steps by id at positions 0, 1, 2, … in list order; delete the ones not given."""
    kept = json.dumps([row_id for row_id, _ in rows])
    conn.execute(
        f'DELETE FROM {table} WHERE recipe_id = ? AND id NOT IN (SELECT value FROM json_each(?))', (recipe_id, kept)
    )
    # Move the kept rows to negative positions first, so UNIQUE (recipe_id, position) cannot trip
    # half-way through a reorder (two rows swapping places).
    conn.execute(f'UPDATE {table} SET position = -1 - position WHERE recipe_id = ?', (recipe_id,))
    existing = {row[0] for row in conn.execute(f'SELECT id FROM {table} WHERE recipe_id = ?', (recipe_id,))}
    assignments = ', '.join(f'{column} = ?' for column in ('position', *columns))
    placeholders = ', '.join('?' * (len(columns) + 3))
    for position, (row_id, values) in enumerate(rows):
        if row_id in existing:
            conn.execute(f'UPDATE {table} SET {assignments} WHERE id = ?', (position, *values, row_id))
        else:
            conn.execute(
                f'INSERT INTO {table} (id, recipe_id, position, {", ".join(columns)}) VALUES ({placeholders})',
                (row_id, recipe_id, position, *values),
            )


def _line_values(conn: sqlite3.Connection, line: IngredientLine, region: Region | None) -> tuple[object, ...]:
    """A line's columns in `_LINE_COLUMNS` order, with its normalised quantity computed now in its recipe's `region`."""
    # Whatever normalised value the caller sent is ignored: it is derived from quantity and unit only.
    ingredient = catalogue.get_ingredient(conn, line.ingredient_id) if line.ingredient_id is not None else None
    return (
        line.group_label,
        line.quantity_text,
        line.quantity,
        line.unit,
        line.item_size,
        *normalised_columns(line, ingredient, region),
        line.ingredient_id,
        line.sub_recipe_id,
        line.sub_recipe_variant_id,
        int(line.optional),
        line.prep_note,
    )


def _step_values(step: Step) -> tuple[object, ...]:
    return (step.text, step.duration_s, step.temperature, step.temperature_unit)


# ---- reading ----


def _load_recipes(conn: sqlite3.Connection, where: str, params: tuple[object, ...]) -> list[Recipe]:
    """Read recipes matching `where` with all that belongs to them: one query per kind (lines, steps, tags, ...),
    however many recipes there are."""
    rows = conn.execute(
        f'SELECT id, {", ".join(_WRITABLE)}, photo, created_at, updated_at, revision FROM recipe {where}', params
    ).fetchall()
    if not rows:
        return []
    ids = json.dumps([row['id'] for row in rows])
    in_recipes = 'recipe_id IN (SELECT value FROM json_each(?))'
    lines = _group(
        conn.execute(
            f'SELECT l.*, i.name AS ingredient_name, s.yield_quantity AS sub_recipe_yield_quantity, '
            f's.yield_unit AS sub_recipe_yield_unit, s.measured_weight_g AS sub_recipe_measured_weight_g '
            f'FROM ingredient_line l '
            f'LEFT JOIN ingredient i ON i.id = l.ingredient_id LEFT JOIN recipe s ON s.id = l.sub_recipe_id '
            f'WHERE l.{in_recipes} ORDER BY l.position',
            (ids,),
        )
    )
    steps = _group(conn.execute(f'SELECT * FROM step WHERE {in_recipes} ORDER BY position', (ids,)))
    inputs: dict[str, _Inputs] = {}
    for row in conn.execute(f'SELECT * FROM step_input WHERE {in_recipes} ORDER BY rowid', (ids,)):
        line_ids, step_ids, portions = inputs.setdefault(row['step_id'], _Inputs([], [], []))
        input_id = row['line_id'] if row['line_id'] is not None else row['from_step_id']
        (line_ids if row['line_id'] is not None else step_ids).append(input_id)
        if row['portion_kind'] is not None:
            portions.append((input_id, Portion(row['portion_kind'], row['portion_value'])))
    step_photos: dict[str, list[StepPhoto]] = {}
    for row in conn.execute(
        f'SELECT p.step_id, p.id, p.path, p.caption FROM step_photo p JOIN step s ON s.id = p.step_id '
        f'WHERE s.{in_recipes} ORDER BY p.step_id, p.position',
        (ids,),
    ):
        step_photos.setdefault(row['step_id'], []).append(StepPhoto(row['id'], row['path'], row['caption']))
    # The recipes' own extra yields, and their sub-recipes', which each sub-recipe line's amount is taken against.
    sub_ids = {line['sub_recipe_id'] for group in lines.values() for line in group if line['sub_recipe_id']}
    extras = extra_yields_of(conn, {row['id'] for row in rows} | sub_ids)
    aliases = aliases_of(conn, [row['id'] for row in rows])
    tags = _group(
        conn.execute(
            f'SELECT rt.recipe_id, t.id, t.name, t.kind FROM recipe_tag rt JOIN tag t ON t.id = rt.tag_id '
            f'WHERE rt.{in_recipes} ORDER BY t.name_key',
            (ids,),
        )
    )
    return [
        Recipe(
            id=row['id'],
            **{column: row[column] for column in _WRITABLE if column != 'region_inferred'},
            region_inferred=bool(row['region_inferred']),
            photo=row['photo'],
            created_at=row['created_at'],
            updated_at=row['updated_at'],
            revision=row['revision'],
            extra_yields=extras.get(row['id'], ()),
            aliases=aliases.get(row['id'], ()),
            lines=tuple(_line(conn, line, extras) for line in lines.get(row['id'], [])),
            steps=tuple(
                _step(step, inputs.get(step['id'], _Inputs([], [], [])), step_photos.get(step['id'], []))
                for step in steps.get(row['id'], [])
            ),
            tags=tuple(Tag(tag['id'], tag['name'], tag['kind']) for tag in tags.get(row['id'], [])),
        )
        for row in rows
    ]


def _group(rows: Iterable[sqlite3.Row]) -> dict[str, list[sqlite3.Row]]:
    grouped: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        grouped.setdefault(row['recipe_id'], []).append(row)
    return grouped


def _line(conn: sqlite3.Connection, row: sqlite3.Row, extras: Mapping[str, tuple[ExtraYield, ...]]) -> IngredientLine:
    # A line choosing a variant takes that variant's yields and measured weight, as scaling the resolved tree does.
    base = Yields(
        row['sub_recipe_yield_quantity'],
        row['sub_recipe_yield_unit'],
        row['sub_recipe_measured_weight_g'],
        tuple((extra.quantity, extra.unit) for extra in extras.get(row['sub_recipe_id'], ()) if row['sub_recipe_id']),
    )
    yields = variant_yields(conn, row['sub_recipe_variant_id'], base)
    return IngredientLine(
        id=row['id'],
        position=row['position'],
        group_label=row['group_label'],
        quantity_text=row['quantity_text'],
        quantity=row['quantity'],
        unit=row['unit'],
        item_size=row['item_size'],
        normalised_quantity=row['normalised_quantity'],
        normalised_unit=row['normalised_unit'],
        ingredient_id=row['ingredient_id'],
        ingredient_name=row['ingredient_name'],
        sub_recipe_id=row['sub_recipe_id'],
        sub_recipe_variant_id=row['sub_recipe_variant_id'],
        sub_recipe_yield_quantity=yields.quantity,
        sub_recipe_yield_unit=yields.unit,
        sub_recipe_measured_weight_g=yields.measured_weight_g,
        sub_recipe_extra_yields=yields.extras,
        optional=bool(row['optional']),
        prep_note=row['prep_note'],
    )


class _Inputs(NamedTuple):
    """A step's inputs as read: line ids, step ids, and the portions of those that have one, in input order."""

    line_ids: list[str]
    step_ids: list[str]
    portions: list[tuple[str, Portion]]


def _step(row: sqlite3.Row, inputs: _Inputs, step_photos: list[StepPhoto]) -> Step:
    return Step(
        photos=tuple(step_photos),
        id=row['id'],
        position=row['position'],
        text=row['text'],
        duration_s=row['duration_s'],
        temperature=row['temperature'],
        temperature_unit=row['temperature_unit'],
        input_line_ids=tuple(inputs.line_ids),
        input_step_ids=tuple(inputs.step_ids),
        # In input order (lines, then steps), as written; not the order they were given in.
        portions=tuple(inputs.portions),
    )
