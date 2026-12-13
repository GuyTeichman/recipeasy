"""Which variants' patches use a recipe, ingredient or variant, so deleting it can be refused.

A patch's ids live inside JSON and have no foreign keys, so what a patch uses is found by reading its
operations with `json_each`. Its own module so the recipe, catalogue and variant repositories can all use it.
"""

import sqlite3
from typing import Literal

from recipeasy.domain.names import name_key

# The JSON path of each field in a stored add_line / replace_line body, below the element. Format v1 is the only
# version; a later one that moves these fields must be matched here too.
_PATHS = {'ingredient_id': '.line.ingredient_id', 'sub_recipe_id': '.line.sub_recipe_id'}
_LINE_OPS = ('add_line', 'replace_line')


def variants_using(
    conn: sqlite3.Connection, field: Literal['ingredient_id', 'sub_recipe_id'], target_id: str
) -> list[str]:
    """The variants whose patch puts `target_id` in a line body's `field`, as "'name' of 'base title'", in order."""
    return _names(_using(conn, _LINE_OPS, _PATHS[field], target_id))


def variant_ids_using(
    conn: sqlite3.Connection, field: Literal['ingredient_id', 'sub_recipe_id'], target_id: str
) -> list[str]:
    """The ids of the variants whose patch puts `target_id` in a line body's `field`."""
    return [row['id'] for row in _using(conn, _LINE_OPS, _PATHS[field], target_id)]


def variants_switching_to(conn: sqlite3.Connection, variant_id: str) -> list[str]:
    """The variants whose patch switches a sub-recipe line to `variant_id`, as "'name' of 'base title'", in order."""
    return _names(_using(conn, ('switch_sub_variant',), '.variant_id', variant_id))


def variant_ids_switching_to(conn: sqlite3.Connection, variant_id: str) -> list[str]:
    """The ids of the variants whose patch switches a sub-recipe line to `variant_id`."""
    return [row['id'] for row in _using(conn, ('switch_sub_variant',), '.variant_id', variant_id)]


def in_use_message(what: str, users: list[str]) -> str:
    """The refusal for deleting `what` while the variants `users` (from `variants_using`) use it."""
    if len(users) == 1:
        return f'{what} is used by variant {users[0]}; remove it from that variant first'
    return f'{what} is used by variants {", ".join(users)}; remove it from them first'


def _using(conn: sqlite3.Connection, ops: tuple[str, ...], path: str, target_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        'SELECT DISTINCT v.id, v.name, r.title FROM variant v JOIN recipe r ON r.id = v.base_recipe_id, '
        'json_each(v.operations) AS op '
        # Read through the parent array at the element's path: an element that is no object (corrupt
        # data) then gives NULL, where json_extract(op.value, ...) would raise "malformed JSON".
        f"WHERE json_extract(v.operations, op.fullkey || '.op') IN ({', '.join('?' * len(ops))}) "
        'AND json_extract(v.operations, op.fullkey || ?) = ?',
        (*ops, path, target_id),
    ).fetchall()


def _names(rows: list[sqlite3.Row]) -> list[str]:
    ordered = sorted(rows, key=lambda row: (name_key(row['title']), name_key(row['name'])))
    return [f'{row["name"]!r} of {row["title"]!r}' for row in ordered]
