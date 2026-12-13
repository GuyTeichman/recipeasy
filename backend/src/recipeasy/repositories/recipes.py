"""Recipes with their ingredient lines, steps, step inputs and manual tags.

A save is one transaction: the recipe row, its lines (with their normalised quantities), steps,
step inputs and tags are all written, or none are. Lines and steps keep their stable ids across
edits and reordering; their order is their position in the recipe's tuples.
"""

import json
import sqlite3
from collections.abc import Collection, Iterable

from recipeasy import db
from recipeasy.domain.catalogue import Tag
from recipeasy.domain.errors import CycleError, InUseError, InvalidFieldError, NotFoundError
from recipeasy.domain.names import name_key
from recipeasy.domain.recipe import IngredientLine, Recipe, Step, validate_recipe
from recipeasy.repositories import catalogue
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
    'source',
    'notes',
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
    'optional',
    'prep_note',
)
_STEP_COLUMNS = ('text', 'duration_s', 'temperature', 'temperature_unit')
_NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"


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
    owns no lines or steps yet, so every line and step id must be among them.
    """
    with db.transaction(conn):
        _check(conn, recipe, minted_ids)
        columns = ', '.join(_WRITABLE)
        conn.execute(
            f'INSERT INTO recipe (id, {columns}) VALUES (?, {", ".join("?" * len(_WRITABLE))})',
            (recipe.id, *_recipe_values(recipe)),
        )
        _write_contents(conn, recipe)
        return get_recipe(conn, recipe.id)


def update_recipe(conn: sqlite3.Connection, recipe: Recipe, *, minted_ids: Collection[str]) -> Recipe:
    """Replace a stored recipe's fields, lines, steps and tags; return it as stored.

    A line or step whose id the recipe already has is updated in place (same id, new position and
    fields); one with an id in `minted_ids` is added; the recipe's lines and steps left out are deleted.
    Any other id, including one belonging to another recipe, is refused with InvalidFieldError.
    """
    with db.transaction(conn):
        if conn.execute('SELECT 1 FROM recipe WHERE id = ?', (recipe.id,)).fetchone() is None:
            raise NotFoundError(f'no recipe with id {recipe.id}')
        _check(conn, recipe, minted_ids)
        assignments = ', '.join(f'{column} = ?' for column in _WRITABLE)
        conn.execute(
            f'UPDATE recipe SET {assignments}, updated_at = {_NOW} WHERE id = ?', (*_recipe_values(recipe), recipe.id)
        )
        _write_contents(conn, recipe)
        return get_recipe(conn, recipe.id)


def delete_recipe(conn: sqlite3.Connection, recipe_id: str) -> str | None:
    """Delete a recipe and what it owns; refused with InUseError while another recipe uses it as a sub-recipe.

    Returns the recipe's stored photo path, if any, for the caller to delete once this has committed.
    """
    with db.transaction(conn):
        recipe = get_recipe(conn, recipe_id)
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
            raise InUseError(f'recipe {recipe.title!r} is a sub-recipe of {names}; remove it from them first') from exc
        return recipe.photo


def get_photo(conn: sqlite3.Connection, recipe_id: str) -> str | None:
    """Return the recipe's stored photo path, or None if it has none; NotFoundError if there is no recipe."""
    row = conn.execute('SELECT photo FROM recipe WHERE id = ?', (recipe_id,)).fetchone()
    if row is None:
        raise NotFoundError(f'no recipe with id {recipe_id}')
    return row['photo']


def photo_paths(conn: sqlite3.Connection) -> set[str]:
    """Every stored photo path some recipe refers to."""
    return {row['photo'] for row in conn.execute('SELECT photo FROM recipe WHERE photo IS NOT NULL')}


def set_photo(conn: sqlite3.Connection, recipe_id: str, photo: str | None) -> str | None:
    """Point the recipe at a stored photo path, or at none; return the path it had before.

    Committed when this returns (unless called inside an enclosing transaction), so the caller can then
    delete the old file knowing the database no longer refers to it.
    """
    with db.transaction(conn):
        previous = get_photo(conn, recipe_id)
        if previous != photo:
            conn.execute(f'UPDATE recipe SET photo = ?, updated_at = {_NOW} WHERE id = ?', (photo, recipe_id))
        return previous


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
    _check_cycles(conn, recipe)
    _check_tags(conn, recipe.tags)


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


def _check_cycles(conn: sqlite3.Connection, recipe: Recipe) -> None:
    """Refuse a sub-recipe that is this recipe, or already contains it at any depth."""
    for line in recipe.lines:
        if line.sub_recipe_id is None:
            continue
        if line.sub_recipe_id == recipe.id:
            raise CycleError(f'recipe {recipe.title!r} cannot be a sub-recipe of itself')
        # Walk down from the proposed sub-recipe through the sub-recipes stored so far; meeting this
        # recipe means the sub-recipe contains it. UNION (not UNION ALL) stops on repeats.
        contains = conn.execute(
            'WITH RECURSIVE down(id) AS ('
            '  SELECT ?'
            '  UNION SELECT l.sub_recipe_id FROM ingredient_line l JOIN down ON l.recipe_id = down.id'
            '  WHERE l.sub_recipe_id IS NOT NULL'
            ') SELECT 1 FROM down WHERE id = ?',
            (line.sub_recipe_id, recipe.id),
        ).fetchone()
        if contains:
            sub_title = conn.execute('SELECT title FROM recipe WHERE id = ?', (line.sub_recipe_id,)).fetchone()[0]
            raise CycleError(
                f'{sub_title!r} already contains {recipe.title!r}, so it cannot be a sub-recipe of {recipe.title!r}'
            )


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
        [(line.id, _line_values(conn, line)) for line in recipe.lines],
    )
    _write_rows(conn, recipe.id, 'step', _STEP_COLUMNS, [(step.id, _step_values(step)) for step in recipe.steps])
    for step in recipe.steps:
        # Inserted in the step's order; reads return them by rowid, so that order is kept.
        conn.executemany(
            'INSERT INTO step_input (recipe_id, step_id, line_id, from_step_id) VALUES (?, ?, ?, ?)',
            [(recipe.id, step.id, line_id, None) for line_id in step.input_line_ids]
            + [(recipe.id, step.id, None, from_step_id) for from_step_id in step.input_step_ids],
        )
    conn.execute('DELETE FROM recipe_tag WHERE recipe_id = ?', (recipe.id,))
    for tag in recipe.tags:
        conn.execute('INSERT INTO recipe_tag (recipe_id, tag_id) VALUES (?, ?)', (recipe.id, _tag_id(conn, tag)))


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


def _line_values(conn: sqlite3.Connection, line: IngredientLine) -> tuple:
    """A line's columns in `_LINE_COLUMNS` order, with its normalised quantity computed now."""
    # Whatever normalised value the caller sent is ignored: it is derived from quantity and unit only.
    ingredient = catalogue.get_ingredient(conn, line.ingredient_id) if line.ingredient_id is not None else None
    return (
        line.group_label,
        line.quantity_text,
        line.quantity,
        line.unit,
        line.item_size,
        *normalised_columns(line, ingredient),
        line.ingredient_id,
        line.sub_recipe_id,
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
    """Read recipes matching `where` with their lines, steps, inputs and tags, in five queries in all."""
    rows = conn.execute(
        f'SELECT id, {", ".join(_WRITABLE)}, photo, created_at, updated_at FROM recipe {where}', params
    ).fetchall()
    if not rows:
        return []
    ids = json.dumps([row['id'] for row in rows])
    in_recipes = 'recipe_id IN (SELECT value FROM json_each(?))'
    lines = _group(
        conn.execute(
            f'SELECT l.*, i.name AS ingredient_name FROM ingredient_line l LEFT JOIN ingredient i '
            f'ON i.id = l.ingredient_id WHERE l.{in_recipes} ORDER BY l.position',
            (ids,),
        )
    )
    steps = _group(conn.execute(f'SELECT * FROM step WHERE {in_recipes} ORDER BY position', (ids,)))
    inputs: dict[str, tuple[list[str], list[str]]] = {}
    for row in conn.execute(f'SELECT * FROM step_input WHERE {in_recipes} ORDER BY rowid', (ids,)):
        line_ids, step_ids = inputs.setdefault(row['step_id'], ([], []))
        if row['line_id'] is not None:
            line_ids.append(row['line_id'])
        else:
            step_ids.append(row['from_step_id'])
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
            **{column: row[column] for column in _WRITABLE},
            photo=row['photo'],
            created_at=row['created_at'],
            updated_at=row['updated_at'],
            lines=tuple(_line(line) for line in lines.get(row['id'], [])),
            steps=tuple(_step(step, inputs.get(step['id'], ([], []))) for step in steps.get(row['id'], [])),
            tags=tuple(Tag(tag['id'], tag['name'], tag['kind']) for tag in tags.get(row['id'], [])),
        )
        for row in rows
    ]


def _group(rows: Iterable[sqlite3.Row]) -> dict[str, list[sqlite3.Row]]:
    grouped: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        grouped.setdefault(row['recipe_id'], []).append(row)
    return grouped


def _line(row: sqlite3.Row) -> IngredientLine:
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
        optional=bool(row['optional']),
        prep_note=row['prep_note'],
    )


def _step(row: sqlite3.Row, inputs: tuple[list[str], list[str]]) -> Step:
    return Step(
        id=row['id'],
        position=row['position'],
        text=row['text'],
        duration_s=row['duration_s'],
        temperature=row['temperature'],
        temperature_unit=row['temperature_unit'],
        input_line_ids=tuple(inputs[0]),
        input_step_ids=tuple(inputs[1]),
    )


def _exists(conn: sqlite3.Connection, table: str, row_id: str) -> bool:
    return conn.execute(f'SELECT 1 FROM {table} WHERE id = ?', (row_id,)).fetchone() is not None
