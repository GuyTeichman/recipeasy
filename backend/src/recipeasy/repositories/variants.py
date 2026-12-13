"""Variants: named patches on a base recipe, stored as JSON operations with their patch format version.

Operations are written in the current format (`patch.FORMAT_VERSION`) and validated, and upgraded
from an older format, on read. Nothing here applies a patch or checks its targets against the base:
that is resolution (#28) and stale detection (#29).
"""

import json
import sqlite3

from recipeasy import db
from recipeasy.domain.errors import InUseError, InvalidFieldError, NameTakenError, NotFoundError
from recipeasy.domain.names import name_key
from recipeasy.domain.patch import FORMAT_VERSION, dump_operations, parse_operations
from recipeasy.domain.variant import Variant

_NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"


def get_variant(conn: sqlite3.Connection, variant_id: str) -> Variant:
    """Return the variant with this id, or raise NotFoundError."""
    row = conn.execute('SELECT * FROM variant WHERE id = ?', (variant_id,)).fetchone()
    if row is None:
        raise NotFoundError(f'no variant with id {variant_id}')
    return _variant(row)


def list_variants(conn: sqlite3.Connection, base_recipe_id: str) -> list[Variant]:
    """Return the variants of a recipe, ordered by the name key of their name; NotFoundError if there is no recipe."""
    _base_title(conn, base_recipe_id)
    rows = conn.execute('SELECT * FROM variant WHERE base_recipe_id = ?', (base_recipe_id,)).fetchall()
    return sorted((_variant(row) for row in rows), key=lambda variant: (name_key(variant.name), variant.id))


def create_variant(conn: sqlite3.Connection, variant: Variant) -> Variant:
    """Store a new variant of an existing recipe; return it as stored."""
    with db.transaction(conn):
        base_title = _base_title(conn, variant.base_recipe_id)
        key = _checked_name_key(conn, variant, base_title)
        conn.execute(
            'INSERT INTO variant (id, base_recipe_id, name, name_key, format_version, operations, status) '
            'VALUES (?, ?, ?, ?, ?, ?, ?)',
            (
                variant.id,
                variant.base_recipe_id,
                variant.name,
                key,
                FORMAT_VERSION,
                json.dumps(dump_operations(variant.operations)),
                variant.status,
            ),
        )
        return get_variant(conn, variant.id)


def update_variant(conn: sqlite3.Connection, variant: Variant) -> Variant:
    """Replace a stored variant's name, operations and status; return it as stored. Its base never changes."""
    with db.transaction(conn):
        stored = get_variant(conn, variant.id)
        if variant.base_recipe_id != stored.base_recipe_id:
            # Its operations target the base's line and step ids, which mean nothing on another recipe.
            raise InvalidFieldError(('base_recipe_id',), "a variant's base recipe cannot be changed")
        key = _checked_name_key(conn, variant, _base_title(conn, variant.base_recipe_id))
        conn.execute(
            'UPDATE variant SET name = ?, name_key = ?, format_version = ?, operations = ?, status = ?, '
            f'updated_at = {_NOW} WHERE id = ?',
            (
                variant.name,
                key,
                FORMAT_VERSION,
                json.dumps(dump_operations(variant.operations)),
                variant.status,
                variant.id,
            ),
        )
        return get_variant(conn, variant.id)


def delete_variant(conn: sqlite3.Connection, variant_id: str) -> None:
    """Delete a variant; refused with InUseError, naming the recipes, while a sub-recipe line uses it."""
    with db.transaction(conn):
        variant = get_variant(conn, variant_id)
        users = conn.execute(
            'SELECT DISTINCT r.title FROM ingredient_line l JOIN recipe r ON r.id = l.recipe_id '
            'WHERE l.sub_recipe_variant_id = ? ORDER BY r.title',
            (variant_id,),
        ).fetchall()
        if users:
            names = ', '.join(repr(row['title']) for row in users)
            base_title = _base_title(conn, variant.base_recipe_id)
            raise InUseError(
                f'variant {variant.name!r} of {base_title!r} is used by {names}; switch them to another variant first'
            )
        conn.execute('DELETE FROM variant WHERE id = ?', (variant_id,))


def _base_title(conn: sqlite3.Connection, recipe_id: str) -> str:
    row = conn.execute('SELECT title FROM recipe WHERE id = ?', (recipe_id,)).fetchone()
    if row is None:
        raise NotFoundError(f'no recipe with id {recipe_id}')
    return row['title']


def _checked_name_key(conn: sqlite3.Connection, variant: Variant, base_title: str) -> str:
    """The variant's name key, refused if blank or taken by another variant of the same base."""
    key = name_key(variant.name)
    if not key:
        raise InvalidFieldError(('name',), 'name must not be blank')
    taken = conn.execute(
        'SELECT name FROM variant WHERE base_recipe_id = ? AND name_key = ? AND id <> ?',
        (variant.base_recipe_id, key, variant.id),
    ).fetchone()
    if taken:
        raise NameTakenError(f'{base_title!r} already has a variant named {taken["name"]!r}')
    return key


def _variant(row: sqlite3.Row) -> Variant:
    return Variant(
        id=row['id'],
        base_recipe_id=row['base_recipe_id'],
        name=row['name'],
        operations=parse_operations(json.loads(row['operations']), row['format_version']),
        status=row['status'],
        created_at=row['created_at'],
        updated_at=row['updated_at'],
    )
