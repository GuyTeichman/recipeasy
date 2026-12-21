"""Recipes with their ingredient lines, steps, step inputs, step photos and manual tags.

A save is one transaction: the recipe row, its lines (with their normalised quantities), steps,
step inputs and tags are all written, or none are. Lines and steps keep their stable ids across
edits and reordering; their order is their position in the recipe's tuples. A sub-recipe multiple is
stored with unit 'x', however it was spelled ("batch", "×", or a bare number), its typed text kept.
A step's photos are written only by the step photo functions, and belong to the step: a save keeps them
with the step's id, and a step deleted takes its photos with it.
"""

import json
import math
import sqlite3
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import NamedTuple

from recipeasy import db
from recipeasy.domain.catalogue import Region, Tag
from recipeasy.domain.errors import (
    CycleError,
    IdTakenError,
    InUseError,
    InvalidFieldError,
    LimitReachedError,
    NotFoundError,
    RevisionChangedError,
)
from recipeasy.domain.names import name_key
from recipeasy.domain.patch import Operation, meta_overrides, parse_operations
from recipeasy.domain.recipe import (
    ExtraYield,
    IngredientLine,
    Portion,
    Recipe,
    Step,
    StepPhoto,
    normalise_line,
    normalise_multiple,
    recipe_name_key,
    validate_recipe,
)
from recipeasy.domain.scaling import IncompatibleYieldError, NoYieldError, is_weight_unit, sub_recipe_factor
from recipeasy.repositories import catalogue, patch_uses, resolved, variant_review
from recipeasy.repositories.lines import normalised_columns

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
_NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
# What every write to a recipe's own data sets, in the same statement (#106).
_STAMP = f'updated_at = {_NOW}, revision = revision + 1'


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
    with db.transaction(conn):
        if conn.execute('SELECT 1 FROM recipe WHERE id = ?', (recipe.id,)).fetchone() is not None:
            raise IdTakenError(f'a recipe with id {recipe.id} already exists')
        _check(conn, recipe, minted_ids)
        columns = ', '.join(_WRITABLE)
        conn.execute(
            f'INSERT INTO recipe (id, {columns}) VALUES (?, {", ".join("?" * len(_WRITABLE))})',
            (recipe.id, *_recipe_values(recipe)),
        )
        _write_contents(conn, recipe)
        resolved.rebuild_all(conn)
        return get_recipe(conn, recipe.id)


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
    with db.transaction(conn):
        if conn.execute('SELECT 1 FROM recipe WHERE id = ?', (recipe.id,)).fetchone() is None:
            raise NotFoundError(f'no recipe with id {recipe.id}')
        check_revision(conn, recipe.id, expected_revision)
        if keep_extra_yields:
            recipe = replace(recipe, extra_yields=_extra_yields(conn, [recipe.id]).get(recipe.id, ()))
        if keep_aliases:
            recipe = replace(recipe, aliases=aliases_of(conn, [recipe.id]).get(recipe.id, ()))
        try:
            _check(conn, recipe, minted_ids)
        except InvalidFieldError as exc:
            if keep_aliases and exc.loc[:1] == ('aliases',):
                # The client sent no aliases, so it cannot show a problem on one: a kept alias can only clash with
                # the new title, so the title is where it is said.
                message = f'{recipe.title!r} is already another name of this recipe: remove it there first'
                raise InvalidFieldError(('title',), message) from exc
            raise
        _check_yield_still_serves_users(conn, recipe)
        assignments = ', '.join(f'{column} = ?' for column in _WRITABLE)
        conn.execute(f'UPDATE recipe SET {assignments}, {_STAMP} WHERE id = ?', (*_recipe_values(recipe), recipe.id))
        # Read before the steps go: deleting a step deletes its photo rows with it (ON DELETE CASCADE).
        dropped = conn.execute(
            'SELECT p.path FROM step_photo p JOIN step s ON s.id = p.step_id '
            'WHERE s.recipe_id = ? AND s.id NOT IN (SELECT value FROM json_each(?))',
            (recipe.id, json.dumps([step.id for step in recipe.steps])),
        ).fetchall()
        _write_contents(conn, recipe)
        # A removed line or step may be one a variant's patch targets: mark those variants in this same save.
        variant_review.recheck_variants(conn, recipe.id)
        resolved.rebuild_all(conn)  # its parents' rows read it too
        return SavedRecipe(get_recipe(conn, recipe.id), [row['path'] for row in dropped])


def delete_recipe(conn: sqlite3.Connection, recipe_id: str) -> list[str]:
    """Delete a recipe and what it owns; refused with InUseError while it has variants, or a recipe or patch uses it.

    Its import job, if it was imported, goes with it (ON DELETE CASCADE). Returns the stored paths of its photo,
    its step photos and its import original, for the caller to delete once this has committed.
    """
    with db.transaction(conn):
        recipe = get_recipe(conn, recipe_id)
        _check_has_no_variants(conn, recipe)
        if users := patch_uses.variants_using(conn, 'sub_recipe_id', recipe_id):
            raise InUseError(patch_uses.in_use_message(f'recipe {recipe.title!r}', users))
        paths = [recipe.photo] if recipe.photo is not None else []
        paths += [photo.path for step in recipe.steps for photo in step.photos]
        # An original is deleted with its job, unless another job drafted from it still uses it (#45). A job going with
        # this recipe too (a variant's import records its base, #275) keeps nothing: it is deleted in the same cascade.
        paths += [
            row[0]
            for row in conn.execute(
                'SELECT DISTINCT original_path FROM import_job AS job WHERE recipe_id = ? AND NOT EXISTS '
                '(SELECT 1 FROM import_job AS other '
                'WHERE other.original_path = job.original_path AND other.id != job.id '
                'AND other.recipe_id IS NOT job.recipe_id)',
                (recipe_id,),
            )
        ]
        try:
            conn.execute('DELETE FROM recipe WHERE id = ?', (recipe_id,))
        except sqlite3.IntegrityError as exc:
            # The schema refuses the delete (NO ACTION foreign key); name the users for a useful message.
            users = conn.execute(
                'SELECT DISTINCT r.title FROM ingredient_line l JOIN recipe r ON r.id = l.recipe_id '
                'WHERE l.sub_recipe_id = ? ORDER BY r.title',
                (recipe_id,),
            ).fetchall()
            names = ', '.join(repr(row['title']) for row in users)
            whom = 'that recipe' if len(users) == 1 else 'them'
            raise InUseError(
                f'recipe {recipe.title!r} is a sub-recipe of {names}; remove it from {whom} first'
            ) from exc
        resolved.rebuild_all(conn)
        return paths


def _check_has_no_variants(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Refuse to delete a base that has variants, naming them: deleting them is the user's call (#27)."""
    rows = conn.execute('SELECT name, name_key FROM variant WHERE base_recipe_id = ?', (recipe.id,)).fetchall()
    if not rows:
        return
    names = ', '.join(repr(row['name']) for row in sorted(rows, key=lambda row: row['name_key']))
    what, them = ('a variant', 'it') if len(rows) == 1 else ('variants', 'them')
    raise InUseError(f'recipe {recipe.title!r} has {what} {names}; delete {them} first')


def get_photo(conn: sqlite3.Connection, recipe_id: str) -> str | None:
    """Return the recipe's stored photo path, or None if it has none; NotFoundError if there is no recipe."""
    row = conn.execute('SELECT photo FROM recipe WHERE id = ?', (recipe_id,)).fetchone()
    if row is None:
        raise NotFoundError(f'no recipe with id {recipe_id}')
    return row['photo']


def photo_paths(conn: sqlite3.Connection) -> set[str]:
    """Every stored photo path a recipe, step, variant or import in review (its own or suggested) refers to: what
    the start-up sweep keeps, a backup copies."""
    # Leave a table out and the sweep deletes its live photos at the next start (#176 added variants, #220 imports).
    rows = conn.execute(
        'SELECT photo FROM recipe WHERE photo IS NOT NULL UNION SELECT path FROM step_photo '
        'UNION SELECT photo FROM variant WHERE photo IS NOT NULL '
        'UNION SELECT photo FROM import_job WHERE photo IS NOT NULL '
        'UNION SELECT suggested_photo FROM import_job WHERE suggested_photo IS NOT NULL'
    )
    return {row[0] for row in rows}


def set_photo(
    conn: sqlite3.Connection, recipe_id: str, photo: str | None, *, expected_revision: int | None = None
) -> str | None:
    """Point the recipe at a stored photo path, or at none; return the path it had before.

    Committed when this returns (unless called inside an enclosing transaction), so the caller can then
    delete the old file knowing the database no longer refers to it. Refused as `check_revision` says.
    """
    with db.transaction(conn):
        previous = get_photo(conn, recipe_id)
        check_revision(conn, recipe_id, expected_revision)
        if previous != photo:
            conn.execute(f'UPDATE recipe SET photo = ?, {_STAMP} WHERE id = ?', (photo, recipe_id))
        return previous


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


# ---- step photos ----

MAX_STEP_PHOTOS = 6
_KEEP = object()  # update_step_photo: leave the caption as it is


def check_step_photo_room(conn: sqlite3.Connection, recipe_id: str, step_id: str) -> None:
    """Refuse with NotFoundError if the recipe has no such step, LimitReachedError if it has MAX_STEP_PHOTOS."""
    _check_room(conn, recipe_id, step_id)


def add_step_photo(
    conn: sqlite3.Connection, recipe_id: str, step_id: str, photo: StepPhoto, *, expected_revision: int | None = None
) -> None:
    """Store a photo after the step's others; a blank caption is stored as none.

    Committed when this returns (unless called inside an enclosing transaction). Refused as
    `check_step_photo_room` and `check_revision` refuse, checked again here inside the write lock.
    """
    with db.transaction(conn):
        count = _check_room(conn, recipe_id, step_id)
        check_revision(conn, recipe_id, expected_revision)
        conn.execute(
            'INSERT INTO step_photo (id, step_id, position, path, caption) VALUES (?, ?, ?, ?, ?)',
            (photo.id, step_id, count, photo.path, _caption(photo.caption)),
        )
        _touch(conn, recipe_id)


def get_step_photo(conn: sqlite3.Connection, recipe_id: str, step_id: str, photo_id: str) -> StepPhoto:
    """Return the photo of this recipe's step with this id, or raise NotFoundError."""
    row = conn.execute(
        'SELECT p.id, p.path, p.caption FROM step_photo p JOIN step s ON s.id = p.step_id '
        'WHERE p.id = ? AND p.step_id = ? AND s.recipe_id = ?',
        (photo_id, step_id, recipe_id),
    ).fetchone()
    if row is None:
        raise NotFoundError(f'step {step_id} of recipe {recipe_id} has no photo {photo_id}')
    return StepPhoto(row['id'], row['path'], row['caption'])


def update_step_photo(
    conn: sqlite3.Connection,
    recipe_id: str,
    step_id: str,
    photo_id: str,
    *,
    caption: str | None | object = _KEEP,
    position: int | None = None,
    expected_revision: int | None = None,
) -> None:
    """Change a photo's caption (None or blank clears it) and/or move it to `position`, shifting the others."""
    with db.transaction(conn):
        get_step_photo(conn, recipe_id, step_id, photo_id)
        check_revision(conn, recipe_id, expected_revision)
        if caption is not _KEEP:
            conn.execute('UPDATE step_photo SET caption = ? WHERE id = ?', (_caption(caption), photo_id))
        if position is not None:
            order = [row[0] for row in conn.execute(_PHOTO_ORDER, (step_id,))]
            if not 0 <= position < len(order):
                raise InvalidFieldError(('position',), f'position must be 0 to {len(order) - 1}, not {position}')
            order.remove(photo_id)
            order.insert(position, photo_id)
            _renumber(conn, step_id, order)
        if caption is not _KEEP or position is not None:  # asked to change nothing, it writes nothing
            _touch(conn, recipe_id)


def delete_step_photo(
    conn: sqlite3.Connection, recipe_id: str, step_id: str, photo_id: str, *, expected_revision: int | None = None
) -> str:
    """Delete a photo, closing the gap it leaves; return its stored path for the caller to delete once committed."""
    with db.transaction(conn):
        photo = get_step_photo(conn, recipe_id, step_id, photo_id)
        check_revision(conn, recipe_id, expected_revision)
        conn.execute('DELETE FROM step_photo WHERE id = ?', (photo_id,))
        _renumber(conn, step_id, [row[0] for row in conn.execute(_PHOTO_ORDER, (step_id,))])
        _touch(conn, recipe_id)
        return photo.path


_PHOTO_ORDER = 'SELECT id FROM step_photo WHERE step_id = ? ORDER BY position'


def _check_room(conn: sqlite3.Connection, recipe_id: str, step_id: str) -> int:
    """The number of photos the step has; refused as `check_step_photo_room` says."""
    if conn.execute('SELECT 1 FROM step WHERE id = ? AND recipe_id = ?', (step_id, recipe_id)).fetchone() is None:
        raise NotFoundError(f'recipe {recipe_id} has no step {step_id}')
    count = conn.execute('SELECT count(*) FROM step_photo WHERE step_id = ?', (step_id,)).fetchone()[0]
    if count >= MAX_STEP_PHOTOS:
        raise LimitReachedError(f'a step has at most {MAX_STEP_PHOTOS} photos; remove one first')
    return count


def _renumber(conn: sqlite3.Connection, step_id: str, order: list[str]) -> None:
    """Give the step's photos positions 0, 1, 2, … in `order`."""
    # Park every position below zero first, so UNIQUE (step_id, position) cannot trip half-way through.
    conn.execute('UPDATE step_photo SET position = -1 - position WHERE step_id = ?', (step_id,))
    conn.executemany('UPDATE step_photo SET position = ? WHERE id = ?', [(i, pid) for i, pid in enumerate(order)])


def _caption(caption: str | None) -> str | None:
    """A caption as stored: None when there is none or it is blank (the name key drops invisible characters too)."""
    return caption if caption is not None and name_key(caption) else None


def _touch(conn: sqlite3.Connection, recipe_id: str) -> None:
    conn.execute(f'UPDATE recipe SET {_STAMP} WHERE id = ?', (recipe_id,))


def _with_multiples_normalised(conn: sqlite3.Connection, recipe: Recipe) -> Recipe:
    """The recipe with every sub-recipe multiple's unit stored as 'x', so display and scaling read one form."""

    def normalised(line: IngredientLine) -> IngredientLine:
        if line.sub_recipe_id is None:
            return line
        # Its sub-recipe's yield unit decides whether "1 batch" is a multiple or a share of that yield.
        row = conn.execute('SELECT yield_unit FROM recipe WHERE id = ?', (line.sub_recipe_id,)).fetchone()
        return normalise_multiple(replace(line, sub_recipe_yield_unit=row['yield_unit'] if row else None))

    return replace(recipe, lines=tuple(normalised(line) for line in recipe.lines))


# ---- checks before writing ----


def _check(conn: sqlite3.Connection, recipe: Recipe, minted_ids: Collection[str]) -> None:
    """Refuse the save, naming the field, before anything is written."""
    validate_recipe(recipe)
    _check_ids(conn, recipe.id, 'ingredient_line', 'lines', 'line', recipe.lines, minted_ids)
    _check_ids(conn, recipe.id, 'step', 'steps', 'step', recipe.steps, minted_ids)
    for index, line in enumerate(recipe.lines):
        if line.ingredient_id is not None and not _exists(conn, 'ingredient', line.ingredient_id):
            raise InvalidFieldError(('lines', index, 'ingredient_id'), f'no ingredient with id {line.ingredient_id}')
        if line.sub_recipe_id is not None and not _exists(conn, 'recipe', line.sub_recipe_id):
            raise InvalidFieldError(('lines', index, 'sub_recipe_id'), f'no recipe with id {line.sub_recipe_id}')
        if line.sub_recipe_variant_id is not None:
            _check_variant_of_sub_recipe(conn, index, line)
    _check_normalised(conn, recipe)
    _check_cycles(conn, recipe)
    _check_sub_recipe_amounts(conn, recipe)
    _check_tags(conn, recipe.tags)
    _check_names(conn, recipe)


def _check_names(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Refuse a name another recipe has (#268): an alias that is another's title or alias, a title another's alias.

    Compared by `recipe_name_key`. Titles may repeat, as they always could; only an alias makes a name one recipe's.
    """
    others = conn.execute(
        'SELECT r.title, a.alias_key FROM recipe r LEFT JOIN recipe_alias a ON a.recipe_id = r.id WHERE r.id != ?',
        (recipe.id,),
    ).fetchall()
    titles = {recipe_name_key(row['title']): row['title'] for row in others}
    aliased = {row['alias_key']: row['title'] for row in others if row['alias_key'] is not None}
    title_key = recipe_name_key(recipe.title)
    if title_key in aliased:
        raise InvalidFieldError(('title',), f'{recipe.title!r} is another name of {aliased[title_key]!r}')
    for index, alias in enumerate(recipe.aliases):
        key = recipe_name_key(alias)
        if key in aliased:
            raise InvalidFieldError(('aliases', index), f'{alias!r} is already another name of {aliased[key]!r}')
        if key in titles:
            raise InvalidFieldError(('aliases', index), f'{alias!r} is the title of {titles[key]!r}')


def _check_ids(
    conn: sqlite3.Connection,
    recipe_id: str,
    table: str,
    field: str,
    kind: str,
    items: tuple[IngredientLine, ...] | tuple[Step, ...],
    minted_ids: Collection[str],
) -> None:
    """Every id must be newly minted or already belong to this recipe: stable ids are the app's, never the client's."""
    for index, item in enumerate(items):
        if item.id in minted_ids:
            continue
        row = conn.execute(f'SELECT recipe_id FROM {table} WHERE id = ?', (item.id,)).fetchone()
        if row is None:
            raise InvalidFieldError(
                (field, index, 'id'), f'no {kind} with id {item.id}; leave the id out for a new {kind}'
            )
        if row['recipe_id'] != recipe_id:
            raise InvalidFieldError((field, index, 'id'), f'{kind} {item.id} belongs to another recipe')


def _check_variant_of_sub_recipe(conn: sqlite3.Connection, index: int, line: IngredientLine) -> None:
    """A line's variant must exist and be a variant of the line's own sub-recipe."""
    row = conn.execute(
        'SELECT v.name, v.base_recipe_id, r.title FROM variant v JOIN recipe r ON r.id = v.base_recipe_id '
        'WHERE v.id = ?',
        (line.sub_recipe_variant_id,),
    ).fetchone()
    loc = ('lines', index, 'sub_recipe_variant_id')
    if row is None:
        raise InvalidFieldError(loc, f'no variant with id {line.sub_recipe_variant_id}')
    if row['base_recipe_id'] != line.sub_recipe_id:
        sub_title = conn.execute('SELECT title FROM recipe WHERE id = ?', (line.sub_recipe_id,)).fetchone()['title']
        raise InvalidFieldError(
            loc, f'{row["name"]!r} is a variant of {row["title"]!r}, not of the sub-recipe {sub_title!r}'
        )


def check_line_references(
    conn: sqlite3.Connection,
    line: IngredientLine,
    loc: tuple[str | int, ...],
    *,
    recipe_id: str,
    recipe_title: str,
    variant_id: str | None = None,
) -> None:
    """The database checks a line must pass to be part of the recipe `recipe_id`, refused at `loc` + the field.

    Its ingredient or sub-recipe exists; its grams are finite; its sub-recipe is not that recipe and
    does not contain it; its amount suits the sub-recipe's yield. A variant's patch lines pass them too,
    with `variant_id` naming that variant, which the sub-recipe must not contain either.
    """
    if line.ingredient_id is not None and not _exists(conn, 'ingredient', line.ingredient_id):
        raise InvalidFieldError((*loc, 'ingredient_id'), f'no ingredient with id {line.ingredient_id}')
    if line.sub_recipe_id is not None and not _exists(conn, 'recipe', line.sub_recipe_id):
        raise InvalidFieldError((*loc, 'sub_recipe_id'), f'no recipe with id {line.sub_recipe_id}')
    # A variant's line is weighed in its base's region: no patch operation changes the region.
    region = conn.execute('SELECT region FROM recipe WHERE id = ?', (recipe_id,)).fetchone()
    _check_line_normalised(conn, line, loc, region['region'] if region is not None else None)
    _check_cycle(conn, line, recipe_id, recipe_title, variant_id)
    _check_sub_recipe_amount(conn, line, loc)


def _check_normalised(conn: sqlite3.Connection, recipe: Recipe) -> None:
    for index, line in enumerate(recipe.lines):
        _check_line_normalised(conn, line, ('lines', index), recipe.region)


def _check_line_normalised(
    conn: sqlite3.Connection, line: IngredientLine, loc: tuple[str | int, ...], region: Region | None
) -> None:
    """Refuse a quantity too large to express in grams or millilitres, weighed in `region`: infinity is no amount."""
    ingredient = catalogue.get_ingredient(conn, line.ingredient_id) if line.ingredient_id is not None else None
    normalised = normalise_line(line, ingredient, region=region)
    if normalised is not None and not math.isfinite(normalised.amount):
        amount = f'{line.quantity:g} {line.unit}' if line.unit is not None else f'{line.quantity:g}'
        raise InvalidFieldError((*loc, 'quantity'), f'{amount} is too large to convert to {normalised.unit.name}')


def _check_cycles(conn: sqlite3.Connection, recipe: Recipe) -> None:
    for line in recipe.lines:
        _check_cycle(conn, line, recipe.id, recipe.title)


# What a recipe or variant contains, one step at a time, as resolution would follow it. Nodes are recipe
# and variant ids (both uuids, so they never clash). A recipe contains each of its lines' sub-recipes and
# the variants those lines choose. A variant contains what its base does (conservatively, even lines
# its patch removes), the sub-recipes its patch's line bodies name, and the variants it switches to.
# Patch elements are read through the parent array (`v.operations` at `o.fullkey`), so an element that
# is no object gives NULLs instead of a "malformed JSON" error.
_CONTAINS = """
WITH RECURSIVE
  op(variant_id, kind, sub_recipe_id, switch_to) AS (
    SELECT v.id,
           json_extract(v.operations, o.fullkey || '.op'),
           json_extract(v.operations, o.fullkey || '.line.sub_recipe_id'),
           json_extract(v.operations, o.fullkey || '.variant_id')
    FROM variant v, json_each(v.operations) AS o
  ),
  edge(src, dst) AS (
    SELECT recipe_id, sub_recipe_id FROM ingredient_line WHERE sub_recipe_id IS NOT NULL
    UNION ALL SELECT recipe_id, sub_recipe_variant_id FROM ingredient_line WHERE sub_recipe_variant_id IS NOT NULL
    UNION ALL SELECT id, base_recipe_id FROM variant
    UNION ALL SELECT variant_id, sub_recipe_id FROM op
      WHERE kind IN ('add_line', 'replace_line') AND sub_recipe_id IS NOT NULL
    UNION ALL SELECT variant_id, switch_to FROM op WHERE kind = 'switch_sub_variant' AND switch_to IS NOT NULL
  ),
  down(id) AS (
    SELECT value FROM json_each(?)
    UNION SELECT edge.dst FROM edge JOIN down ON edge.src = down.id
  )
SELECT 1 FROM down WHERE id IN (SELECT value FROM json_each(?)) LIMIT 1
"""


def reaches(conn: sqlite3.Connection, starts: Collection[str], targets: Collection[str]) -> bool:
    """Whether any recipe or variant in `starts` contains any in `targets` at some depth, as stored now."""
    # UNION (not UNION ALL) in the walk stops on repeats, so a loop already stored cannot hang it.
    return conn.execute(_CONTAINS, (json.dumps(list(starts)), json.dumps(list(targets)))).fetchone() is not None


def _check_cycle(
    conn: sqlite3.Connection, line: IngredientLine, recipe_id: str, recipe_title: str, variant_id: str | None = None
) -> None:
    """Refuse a sub-recipe that is the recipe `recipe_id`, or already contains it (or `variant_id`) at any depth.

    A line choosing a variant also contains what that variant's patch adds and switches to.
    """
    if line.sub_recipe_id is None:
        return
    if line.sub_recipe_id == recipe_id:
        raise CycleError(f'recipe {recipe_title!r} cannot be a sub-recipe of itself')
    starts = [line.sub_recipe_id] + ([line.sub_recipe_variant_id] if line.sub_recipe_variant_id else [])
    targets = [recipe_id] + ([variant_id] if variant_id else [])
    if reaches(conn, starts, targets):
        what = repr(conn.execute('SELECT title FROM recipe WHERE id = ?', (line.sub_recipe_id,)).fetchone()[0])
        if line.sub_recipe_variant_id is not None:
            row = conn.execute('SELECT name FROM variant WHERE id = ?', (line.sub_recipe_variant_id,)).fetchone()
            if row is not None:
                what += f' (variant {row["name"]!r})'
        raise CycleError(f'{what} already contains {recipe_title!r}, so it cannot be a sub-recipe of {recipe_title!r}')


def _check_sub_recipe_amounts(conn: sqlite3.Connection, recipe: Recipe) -> None:
    for index, line in enumerate(recipe.lines):
        _check_sub_recipe_amount(conn, line, ('lines', index))


def _check_sub_recipe_amount(conn: sqlite3.Connection, line: IngredientLine, loc: tuple[str | int, ...]) -> None:
    """A sub-recipe line takes a multiple, an amount its sub-recipe's yield (or, for a weight, its measured weight)
    converts to, or nothing ("as needed")."""
    if line.sub_recipe_id is None:
        return
    sub = conn.execute(
        'SELECT title, yield_quantity, yield_unit, measured_weight_g FROM recipe WHERE id = ?', (line.sub_recipe_id,)
    ).fetchone()
    weight = variant_measured_weight(conn, line.sub_recipe_variant_id, sub['measured_weight_g'])
    problem = _amount_problem(
        line.quantity,
        line.unit,
        sub['title'],
        sub['yield_quantity'],
        sub['yield_unit'],
        weight,
        extra_yield_pairs(conn, line.sub_recipe_id),
    )
    if problem is not None:
        field, message = problem
        raise InvalidFieldError((*loc, field), message)


def variant_measured_weight(
    conn: sqlite3.Connection,
    variant_id: str | None,
    base_weight: float | None,
    operations: Sequence[Operation] | None = None,
) -> float | None:
    """The measured weight of a sub-recipe as its variant `variant_id` resolves it (None: the sub-recipe itself).

    The base's `base_weight`, unless the variant's set_meta overrides it, folded as resolution folds it
    (``patch.meta_overrides``). `operations` are the variant's, read from the database when not given; a
    variant that is gone, or whose stored patch cannot be read, is taken as its base.
    """
    if variant_id is None:
        return base_weight
    if operations is None:
        row = conn.execute('SELECT format_version, operations FROM variant WHERE id = ?', (variant_id,)).fetchone()
        if row is None:
            return base_weight
        try:
            operations = parse_operations(json.loads(row['operations']), row['format_version'])
        except ValueError:  # InvalidFieldError, or JSON that is no patch: never block a check on corrupt data
            return base_weight
    return meta_overrides(operations).get('measured_weight_g', base_weight)


@dataclass(frozen=True)
class _AmountUser:
    """A line asking for an amount of a recipe: whose it is, its amount, and the variant of the recipe it takes."""

    name: str  # "'Trifle'", or "variant 'Light' of 'Cake'"
    in_variant: bool
    quantity: float | None
    unit: str | None
    variant_id: str | None


# A patch's switch_sub_variant, with the stored line it switches (its amount) and the variant it switches to.
# Elements are read through the parent array, so one that is no object gives NULLs.
_SWITCHES = """
SELECT v.name, b.title, l.quantity, l.unit, l.sub_recipe_id,
       json_extract(v.operations, o.fullkey || '.variant_id') AS switch_to
FROM variant v JOIN recipe b ON b.id = v.base_recipe_id, json_each(v.operations) AS o
JOIN ingredient_line l ON l.id = json_extract(v.operations, o.fullkey || '.line_id')
WHERE json_extract(v.operations, o.fullkey || '.op') = 'switch_sub_variant'
"""


def _amount_users(conn: sqlite3.Connection, recipe_id: str) -> list[_AmountUser]:
    """Every line asking for an amount of the recipe `recipe_id`, of any of its variants or of itself."""
    users = [
        _AmountUser(repr(row['title']), False, row['quantity'], row['unit'], row['sub_recipe_variant_id'])
        for row in conn.execute(
            'SELECT r.title, l.quantity, l.unit, l.sub_recipe_variant_id FROM ingredient_line l '
            'JOIN recipe r ON r.id = l.recipe_id WHERE l.sub_recipe_id = ?',
            (recipe_id,),
        )
    ]
    # Patch line bodies name no variant: a patch chooses one only with switch_sub_variant.
    users += [
        _AmountUser(f'variant {row["name"]!r} of {row["title"]!r}', True, row['quantity'], row['unit'], None)
        for row in conn.execute(
            'SELECT v.name, b.title, '
            "json_extract(v.operations, o.fullkey || '.line.quantity') AS quantity, "
            "json_extract(v.operations, o.fullkey || '.line.unit') AS unit "
            'FROM variant v JOIN recipe b ON b.id = v.base_recipe_id, json_each(v.operations) AS o '
            "WHERE json_extract(v.operations, o.fullkey || '.op') IN ('add_line', 'replace_line') "
            "AND json_extract(v.operations, o.fullkey || '.line.sub_recipe_id') = ?",
            (recipe_id,),
        )
    ]
    users += [
        _AmountUser(
            f'variant {row["name"]!r} of {row["title"]!r}', True, row['quantity'], row['unit'], row['switch_to']
        )
        for row in conn.execute(f'{_SWITCHES} AND l.sub_recipe_id = ?', (recipe_id,))
    ]
    return users


def _variant_users(conn: sqlite3.Connection, variant_id: str) -> list[_AmountUser]:
    """Every line asking for an amount of the variant `variant_id`: lines choosing it, and patches switching to it."""
    users = [
        _AmountUser(repr(row['title']), False, row['quantity'], row['unit'], variant_id)
        for row in conn.execute(
            'SELECT r.title, l.quantity, l.unit FROM ingredient_line l JOIN recipe r ON r.id = l.recipe_id '
            'WHERE l.sub_recipe_variant_id = ?',
            (variant_id,),
        )
    ]
    users += [
        _AmountUser(f'variant {row["name"]!r} of {row["title"]!r}', True, row['quantity'], row['unit'], variant_id)
        for row in conn.execute(
            f"{_SWITCHES} AND json_extract(v.operations, o.fullkey || '.variant_id') = ?", (variant_id,)
        )
    ]
    return users


ExtraPairs = tuple[tuple[float, str], ...]
Yield = tuple[float | None, str | None, Callable[[_AmountUser], float | None], ExtraPairs]
"""A yield quantity and unit, the measured weight a given user's line takes the recipe at, and its extra yields."""


def _stranded(users: list[_AmountUser], title: str, old: Yield, new: Yield) -> list[_AmountUser]:
    """The users whose amount converted under `old` and no longer does under `new`."""

    def problem(user: _AmountUser, yield_: Yield) -> tuple[str, str] | None:
        quantity, unit = user.quantity, user.unit
        return _amount_problem(quantity, unit, title, yield_[0], yield_[1], yield_[2](user), yield_[3])

    return [user for user in users if problem(user, old) is None and problem(user, new) is not None]


def _refuse_stranding(stranded: list[_AmountUser], what: str, changed: str, *, weigh: str | None) -> None:
    """Raise InUseError naming the stranded users, in order; `weigh` names what a measured weight would serve."""
    if not stranded:
        return
    names = sorted({user.name for user in stranded if not user.in_variant})
    names += sorted({user.name for user in stranded if user.in_variant})
    count = len(names)
    takes = 'takes' if count == 1 else 'take'
    if not any(user.in_variant for user in stranded):
        which = 'that recipe' if count == 1 else 'those recipes'
    else:
        which = 'it' if count == 1 else 'them'
    # A weight amount converts through a measured weight whatever the yield: say so when that would help.
    hint = ''
    if weigh is not None and any(is_weight_unit(user.unit) for user in stranded):
        hint = f', or give {weigh} a measured weight'
    raise InUseError(
        f'{", ".join(names)} {takes} an amount of {what} that its new {changed} cannot be converted to or scaled '
        f'from; change {which} first (a multiple, unit "x", works with any yield){hint}'
    )


def _check_yield_still_serves_users(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Refuse a yield, extra yield or measured weight change that strands an amount line: it converted before and no
    longer does ("3 cups" of a buttercream whose 6 cups extra yield is removed, #257).

    The line may be another recipe's, or in a variant's patch (named "variant 'name' of 'base title'"), as a
    line body or a line it switches to one of this recipe's variants. A weight amount of a recipe whose
    yield is not a weight relies on its measured weight, so removing that is refused the same way; a line
    whose chosen variant sets its own weight does not rely on the base's.
    """
    old = conn.execute(
        'SELECT yield_quantity, yield_unit, measured_weight_g FROM recipe WHERE id = ?', (recipe.id,)
    ).fetchone()
    old_weight, new_weight = old['measured_weight_g'], recipe.measured_weight_g
    old_yield = (old['yield_quantity'], old['yield_unit'])
    new_yield = (recipe.yield_quantity, recipe.yield_unit)
    old_extras = extra_yield_pairs(conn, recipe.id)
    new_extras = tuple((extra.quantity, extra.unit) for extra in recipe.extra_yields)
    if (*old_yield, old_weight, old_extras) == (*new_yield, new_weight, new_extras):
        return  # an edit that keeps the yields never blocks on a line stranded before this rule

    def weight(base_weight: float | None) -> Callable[[_AmountUser], float | None]:
        return lambda user: variant_measured_weight(conn, user.variant_id, base_weight)

    stranded = _stranded(
        _amount_users(conn, recipe.id),
        recipe.title,
        (*old_yield, weight(old_weight), old_extras),
        (*new_yield, weight(new_weight), new_extras),
    )
    changed = (
        ('yield', old_yield != new_yield),
        ('extra yields', old_extras != new_extras),
        ('measured weight', old_weight != new_weight),
    )
    what = ' and '.join(name for name, differs in changed if differs)
    weigh = repr(recipe.title) if new_weight is None else None
    _refuse_stranding(stranded, repr(recipe.title), what, weigh=weigh)


def check_variant_weight_still_serves_users(
    conn: sqlite3.Connection, variant_id: str, name: str, old: Sequence[Operation], new: Sequence[Operation]
) -> None:
    """Refuse a variant edit whose new measured weight strands an amount line that takes that variant.

    The line may choose the variant itself, or be switched to it by another variant's patch. InUseError names them.
    """
    base = conn.execute(
        'SELECT r.id, r.title, r.yield_quantity, r.yield_unit, r.measured_weight_g FROM variant v '
        'JOIN recipe r ON r.id = v.base_recipe_id WHERE v.id = ?',
        (variant_id,),
    ).fetchone()
    old_weight = variant_measured_weight(conn, variant_id, base['measured_weight_g'], old)
    new_weight = variant_measured_weight(conn, variant_id, base['measured_weight_g'], new)
    if old_weight == new_weight:
        return
    yield_ = (base['yield_quantity'], base['yield_unit'])
    extras = extra_yield_pairs(conn, base['id'])
    title = f'variant {name!r} of {base["title"]!r}'
    stranded = _stranded(
        _variant_users(conn, variant_id),
        base['title'],
        (*yield_, lambda _: old_weight, extras),
        (*yield_, lambda _: new_weight, extras),
    )
    _refuse_stranding(stranded, title, 'measured weight', weigh=None)


def check_switch_amount(
    conn: sqlite3.Connection, base_recipe_id: str, line_id: str, switch_to: str | None, loc: tuple[str | int, ...]
) -> None:
    """Refuse switching a stored amount line of `base_recipe_id` to a variant its amount cannot be taken from.

    Nothing is checked when the line is gone or names another recipe: resolution reports that switch as stale.
    """
    line = conn.execute(
        'SELECT l.quantity, l.unit, l.sub_recipe_id, s.title, s.yield_quantity, s.yield_unit, s.measured_weight_g '
        'FROM ingredient_line l JOIN recipe s ON s.id = l.sub_recipe_id WHERE l.id = ? AND l.recipe_id = ?',
        (line_id, base_recipe_id),
    ).fetchone()
    if line is None:
        return
    if switch_to is not None:
        target = conn.execute('SELECT base_recipe_id FROM variant WHERE id = ?', (switch_to,)).fetchone()
        if target is None or target['base_recipe_id'] != line['sub_recipe_id']:
            return
    weight = variant_measured_weight(conn, switch_to, line['measured_weight_g'])
    problem = _amount_problem(
        line['quantity'],
        line['unit'],
        line['title'],
        line['yield_quantity'],
        line['yield_unit'],
        weight,
        extra_yield_pairs(conn, line['sub_recipe_id']),
    )
    if problem is not None:
        raise InvalidFieldError(loc, problem[1])


def _amount_problem(
    quantity: float | None,
    unit: str | None,
    title: str,
    yield_quantity: float | None,
    yield_unit: str | None,
    measured_weight_g: float | None,
    extra_yields: ExtraPairs = (),
) -> tuple[str, str] | None:
    """The field at fault and why `quantity` `unit` of the sub-recipe `title` has no factor; None if it has one."""
    if quantity is None:
        return None  # "as needed": no amount, so no factor to lose
    amount = f'{quantity:g} {unit}' if unit is not None and unit.strip() else f'{quantity:g}'
    # A weight would convert through a measured weight, which the sub-recipe does not have (yet).
    weigh = f', or give {title!r} a measured weight' if is_weight_unit(unit) else ''
    try:
        factor = sub_recipe_factor(
            quantity,
            unit,
            yield_quantity=yield_quantity,
            yield_unit=yield_unit,
            measured_weight_g=measured_weight_g,
            extra_yields=extra_yields,
        )
    except NoYieldError:
        return 'unit', (
            f'{title!r} has no yield quantity to take {amount} from; ask for a multiple (unit "x") instead{weigh}'
        )
    except IncompatibleYieldError:
        yields = [(yield_quantity, yield_unit)] if yield_quantity is not None and yield_unit is not None else []
        yields += list(extra_yields)
        said = ' or '.join(f'{q:g} {u}' for q, u in yields)
        units = ' or '.join(dict.fromkeys(u for _, u in yields))
        return 'unit', (
            f'{title!r} yields {said}, which {amount} cannot be converted to without '
            f'guessing; ask for a multiple (unit "x") or an amount in {units}{weigh}'
        )
    # A factor of infinity or 0 (1e10 cups of a 1e-300 cup yield) is no number of batches to scale by.
    if not (factor > 0 and math.isfinite(factor)):
        return 'quantity', f'{amount} of {title!r} is out of range for its yield ({factor:g} batches)'
    return None


def _check_tags(conn: sqlite3.Connection, tags: tuple[Tag, ...]) -> None:
    """A tag is found by name key; one already stored must be named with its own kind."""
    for index, tag in enumerate(tags):
        row = conn.execute('SELECT name, kind FROM tag WHERE name_key = ?', (name_key(tag.name),)).fetchone()
        if row is not None and row['kind'] != tag.kind:
            raise InvalidFieldError(
                ('tags', index, 'kind'), f'tag {row["name"]!r} already exists with kind {row["kind"]!r}'
            )
        if row is None and not conn.execute('SELECT 1 FROM tag_kind WHERE key = ?', (tag.kind,)).fetchone():
            raise InvalidFieldError(('tags', index, 'kind'), f'no tag kind {tag.kind!r}')


def list_tags(conn: sqlite3.Connection) -> list[Tag]:
    """Every stored manual tag, ordered by the name key of its name."""
    rows = conn.execute('SELECT id, name, kind FROM tag ORDER BY name_key, id').fetchall()
    return [Tag(row['id'], row['name'], row['kind']) for row in rows]


def ensure_tag(conn: sqlite3.Connection, name: str, kind: str) -> Tag:
    """The stored tag with this name key, storing a new one first if there is none.

    InvalidFieldError on `kind` if the name is stored with another kind, as a recipe save refuses it.
    """
    with db.transaction(conn):
        try:
            _check_tags(conn, (Tag('', name, kind),))
        except InvalidFieldError as error:
            raise InvalidFieldError(('kind',), error.message) from None
        tag_id = _tag_id(conn, Tag(str(uuid.uuid4()), name, kind))
        row = conn.execute('SELECT id, name, kind FROM tag WHERE id = ?', (tag_id,)).fetchone()
    return Tag(row['id'], row['name'], row['kind'])


# ---- restoring an export (#49) ----


def restore_tags(conn: sqlite3.Connection, tags: Iterable[Tag]) -> None:
    """Store manual tags from an export with their ids; the caller checked their name keys are distinct."""
    conn.executemany(
        'INSERT INTO tag (id, name, name_key, kind) VALUES (?, ?, ?, ?)',
        [(tag.id, tag.name, name_key(tag.name), tag.kind) for tag in tags],
    )


def restore_recipes(
    conn: sqlite3.Connection, recipes: Sequence[Recipe], *, step_photo_created: Mapping[str, str] | None = None
) -> None:
    """Store recipes from an export with their ids, timestamps, photo paths and step photos, as one transaction.

    Every recipe row goes in first, so a line can name any of them as a sub-recipe; then each recipe's lines,
    steps, step inputs and tags are written as a save writes them, sub-recipe multiples stored as 'x' and
    normalised quantities worked out again from the catalogue. The caller has checked each recipe as a save
    does (`validate_recipe`) and the references and cycles across the whole export. Lines are stored without
    their sub-recipe variant, which need not exist yet: `restore_line_variants` sets them once the variants
    do. Resolved rows are not rebuilt. `step_photo_created` gives step photos' timestamps by id; one not in it is
    stamped now.
    """
    created = step_photo_created or {}
    with db.transaction(conn):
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
            lines = tuple(replace(line, sub_recipe_variant_id=None) for line in recipe.lines)
            _write_contents(conn, _with_multiples_normalised(conn, replace(recipe, lines=lines)))
            conn.executemany(
                'INSERT INTO step_photo (id, step_id, position, path, caption, created_at) '
                "VALUES (?, ?, ?, ?, ?, coalesce(?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now')))",
                [
                    (photo.id, step.id, position, photo.path, _caption(photo.caption), created.get(photo.id))
                    for step in recipe.steps
                    for position, photo in enumerate(step.photos)
                ],
            )


def restore_line_variants(conn: sqlite3.Connection, recipes: Iterable[Recipe]) -> None:
    """Set the sub-recipe variant of each restored line that has one; call it once the variants are stored."""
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


def _recipe_values(recipe: Recipe) -> tuple:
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
        conn.execute('INSERT INTO recipe_tag (recipe_id, tag_id) VALUES (?, ?)', (recipe.id, _tag_id(conn, tag)))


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


def _extra_yields(conn: sqlite3.Connection, recipe_ids: Collection[str]) -> dict[str, tuple[ExtraYield, ...]]:
    """The stored extra yields of each of `recipe_ids` that has any, in order."""
    found: dict[str, list[ExtraYield]] = {}
    for row in conn.execute(
        'SELECT recipe_id, quantity, unit, note, tin FROM recipe_extra_yield '
        'WHERE recipe_id IN (SELECT value FROM json_each(?)) ORDER BY recipe_id, position',
        (json.dumps(list(recipe_ids)),),
    ):
        found.setdefault(row['recipe_id'], []).append(
            ExtraYield(quantity=row['quantity'], unit=row['unit'], note=row['note'], tin=row['tin'])
        )
    return {recipe_id: tuple(extras) for recipe_id, extras in found.items()}


def extra_yield_pairs(conn: sqlite3.Connection, recipe_id: str) -> ExtraPairs:
    """The recipe's stored extra yields as (quantity, unit), in order: what a line's amount is taken against."""
    return tuple((extra.quantity, extra.unit) for extra in _extra_yields(conn, [recipe_id]).get(recipe_id, ()))


def _portion_values(step: Step, input_id: str) -> tuple[str | None, float | None]:
    """The portion columns of one of the step's inputs: kind and value, or two nulls for the whole."""
    portion = step.portion(input_id)
    return (None, None) if portion is None else (portion.kind, portion.value)


def _write_rows(
    conn: sqlite3.Connection, recipe_id: str, table: str, columns: tuple[str, ...], rows: list[tuple[str, tuple]]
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


def _line_values(conn: sqlite3.Connection, line: IngredientLine, region: Region | None) -> tuple:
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


def _step_values(step: Step) -> tuple:
    return (step.text, step.duration_s, step.temperature, step.temperature_unit)


def _tag_id(conn: sqlite3.Connection, tag: Tag) -> str:
    """The id of the stored tag with this name key, storing `tag` first if there is none."""
    key = name_key(tag.name)
    row = conn.execute('SELECT id FROM tag WHERE name_key = ?', (key,)).fetchone()
    if row is not None:
        return row['id']
    conn.execute('INSERT INTO tag (id, name, name_key, kind) VALUES (?, ?, ?, ?)', (tag.id, tag.name, key, tag.kind))
    return tag.id


# ---- reading ----


def _load_recipes(conn: sqlite3.Connection, where: str, params: tuple) -> list[Recipe]:
    """Read recipes matching `where` with their lines, steps, inputs, step photos and tags, in six queries in all."""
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
    extras = _extra_yields(conn, {row['id'] for row in rows} | sub_ids)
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
    # A line choosing a variant takes that variant's measured weight, as scaling the resolved tree does.
    weight = variant_measured_weight(conn, row['sub_recipe_variant_id'], row['sub_recipe_measured_weight_g'])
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
        sub_recipe_yield_quantity=row['sub_recipe_yield_quantity'],
        sub_recipe_yield_unit=row['sub_recipe_yield_unit'],
        sub_recipe_measured_weight_g=weight,
        sub_recipe_extra_yields=tuple(
            (extra.quantity, extra.unit) for extra in extras.get(row['sub_recipe_id'], ()) if row['sub_recipe_id']
        ),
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


def _exists(conn: sqlite3.Connection, table: str, row_id: str) -> bool:
    return conn.execute(f'SELECT 1 FROM {table} WHERE id = ?', (row_id,)).fetchone() is not None
