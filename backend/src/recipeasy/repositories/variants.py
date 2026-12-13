"""Variants: named patches on a base recipe, stored as JSON operations with their patch format version.

Operations are written in the current format (`patch.FORMAT_VERSION`) and validated, and upgraded
from an older format, on read. On save, every line body a patch adds or puts in place passes the
rules a recipe's own line does (`patch.prepare_line_body`, then the recipe repository's database
checks, cycles included) and is stored normalised. The status is not taken from the caller: every
save works it out from the patch against the base (`variant_review`, #29), `needs_review` when an
operation cannot apply.
"""

import json
import sqlite3
from dataclasses import replace

from recipeasy import db
from recipeasy.domain.errors import CycleError, InUseError, InvalidFieldError, NameTakenError, NotFoundError
from recipeasy.domain.names import name_key
from recipeasy.domain.patch import (
    FORMAT_VERSION,
    AddLine,
    Operation,
    ReplaceLine,
    SwitchSubVariant,
    dump_operations,
    line_from_body,
    parse_operations,
    prepare_line_body,
)
from recipeasy.domain.variant import Variant, VariantStatus, status_for
from recipeasy.repositories import patch_uses, recipes, variant_review

_NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"


def get_variant(conn: sqlite3.Connection, variant_id: str) -> Variant:
    """Return the variant with this id, or raise NotFoundError."""
    row = conn.execute('SELECT * FROM variant WHERE id = ?', (variant_id,)).fetchone()
    if row is None:
        raise NotFoundError(f'no variant with id {variant_id}')
    return variant_from_row(row)


def list_variants(conn: sqlite3.Connection, base_recipe_id: str) -> list[Variant]:
    """Return the variants of a recipe, ordered by the name key of their name; NotFoundError if there is no recipe."""
    _base_title(conn, base_recipe_id)
    rows = conn.execute('SELECT * FROM variant WHERE base_recipe_id = ?', (base_recipe_id,)).fetchall()
    return sorted((variant_from_row(row) for row in rows), key=lambda variant: (name_key(variant.name), variant.id))


def create_variant(conn: sqlite3.Connection, variant: Variant) -> Variant:
    """Store a new variant of an existing recipe; return it as stored, its status worked out from its patch."""
    with db.transaction(conn):
        base_title = _base_title(conn, variant.base_recipe_id)
        key = _checked_name_key(conn, variant, base_title)
        operations = _prepared(conn, variant, base_title)
        status = _status(conn, variant, operations)
        conn.execute(
            'INSERT INTO variant (id, base_recipe_id, name, name_key, format_version, operations, status) '
            'VALUES (?, ?, ?, ?, ?, ?, ?)',
            (
                variant.id,
                variant.base_recipe_id,
                variant.name,
                key,
                FORMAT_VERSION,
                json.dumps(dump_operations(operations)),
                status,
            ),
        )
        return get_variant(conn, variant.id)


def update_variant(conn: sqlite3.Connection, variant: Variant) -> Variant:
    """Replace a stored variant's name and operations; return it as stored. Its base never changes.

    Its status is worked out again from the patch, so fixing the operations a base edit broke clears it.
    """
    with db.transaction(conn):
        stored = get_variant(conn, variant.id)
        if variant.base_recipe_id != stored.base_recipe_id:
            # Its operations target the base's line and step ids, which mean nothing on another recipe.
            raise InvalidFieldError(('base_recipe_id',), "a variant's base recipe cannot be changed")
        base_title = _base_title(conn, variant.base_recipe_id)
        key = _checked_name_key(conn, variant, base_title)
        operations = _prepared(conn, variant, base_title)
        recipes.check_variant_weight_still_serves_users(conn, variant.id, variant.name, stored.operations, operations)
        status = _status(conn, variant, operations)
        conn.execute(
            'UPDATE variant SET name = ?, name_key = ?, format_version = ?, operations = ?, status = ?, '
            f'updated_at = {_NOW} WHERE id = ?',
            (
                variant.name,
                key,
                FORMAT_VERSION,
                json.dumps(dump_operations(operations)),
                status,
                variant.id,
            ),
        )
        return get_variant(conn, variant.id)


def delete_variant(conn: sqlite3.Connection, variant_id: str) -> None:
    """Delete a variant; refused with InUseError, naming them, while a line or another variant's patch uses it.

    Its operations are not read, so a row whose patch cannot be parsed can still be deleted.
    """
    with db.transaction(conn):
        variant = conn.execute('SELECT name, base_recipe_id FROM variant WHERE id = ?', (variant_id,)).fetchone()
        if variant is None:
            raise NotFoundError(f'no variant with id {variant_id}')
        users = conn.execute(
            'SELECT DISTINCT r.title FROM ingredient_line l JOIN recipe r ON r.id = l.recipe_id '
            'WHERE l.sub_recipe_variant_id = ? ORDER BY r.title',
            (variant_id,),
        ).fetchall()
        if users:
            names = ', '.join(repr(row['title']) for row in users)
            base_title = _base_title(conn, variant['base_recipe_id'])
            raise InUseError(
                f'variant {variant["name"]!r} of {base_title!r} is used by {names}; '
                'switch them to another variant first'
            )
        if switchers := patch_uses.variants_switching_to(conn, variant_id):
            # Their switch would go stale with no save to mark them: refused, like the other uses of a patch.
            base_title = _base_title(conn, variant['base_recipe_id'])
            raise InUseError(patch_uses.in_use_message(f'variant {variant["name"]!r} of {base_title!r}', switchers))
        conn.execute('DELETE FROM variant WHERE id = ?', (variant_id,))


def _prepared(conn: sqlite3.Connection, variant: Variant, base_title: str) -> tuple[Operation, ...]:
    """The variant's operations with every line body checked and normalised; InvalidFieldError or CycleError if not."""
    prepared = []
    for index, op in enumerate(variant.operations):
        if isinstance(op, AddLine | ReplaceLine):
            loc = ('operations', index, 'line')
            line_id = op.line.id if isinstance(op, AddLine) else op.line_id
            body = op.line
            if body.sub_recipe_id is not None:
                row = conn.execute('SELECT yield_unit FROM recipe WHERE id = ?', (body.sub_recipe_id,)).fetchone()
                if row is None:
                    raise InvalidFieldError((*loc, 'sub_recipe_id'), f'no recipe with id {body.sub_recipe_id}')
                body = prepare_line_body(body, sub_recipe_yield_unit=row['yield_unit'], loc=loc)
            else:
                body = prepare_line_body(body, sub_recipe_yield_unit=None, loc=loc)
            recipes.check_line_references(
                conn,
                line_from_body(body, line_id),
                loc,
                recipe_id=variant.base_recipe_id,
                recipe_title=base_title,
                variant_id=variant.id,
            )
            op = op.model_copy(update={'line': body})
        elif isinstance(op, SwitchSubVariant):
            if op.variant_id is not None:
                _check_switch_cycle(conn, variant, op.variant_id, base_title)
            # An amount line switched to a variant must still have a factor, as a stored line choosing it must.
            recipes.check_switch_amount(
                conn, variant.base_recipe_id, op.line_id, op.variant_id, ('operations', index, 'variant_id')
            )
        prepared.append(op)
    return tuple(prepared)


def _status(conn: sqlite3.Connection, variant: Variant, operations: tuple[Operation, ...]) -> VariantStatus:
    """`needs_review` if some of these operations, about to be stored, cannot apply to the variant's base."""
    return status_for(variant_review.broken_operations(conn, replace(variant, operations=operations)))


def _check_switch_cycle(conn: sqlite3.Connection, variant: Variant, switch_to: str, base_title: str) -> None:
    """Refuse switching a line to a variant that contains this variant or its base: it would contain itself."""
    if not recipes.reaches(conn, [switch_to], [variant.base_recipe_id, variant.id]):
        return  # also when `switch_to` does not exist: resolution reports that as stale
    row = conn.execute(
        'SELECT v.name, r.title FROM variant v JOIN recipe r ON r.id = v.base_recipe_id WHERE v.id = ?', (switch_to,)
    ).fetchone()
    raise CycleError(
        f'variant {row["name"]!r} of {row["title"]!r} already contains {base_title!r}, '
        f'so variant {variant.name!r} cannot switch to it'
    )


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


def variant_from_row(row: sqlite3.Row) -> Variant:
    """A variant from its table row; InvalidFieldError if its operations cannot be read."""
    return Variant(
        id=row['id'],
        base_recipe_id=row['base_recipe_id'],
        name=row['name'],
        operations=parse_operations(json.loads(row['operations']), row['format_version']),
        status=row['status'],
        created_at=row['created_at'],
        updated_at=row['updated_at'],
    )
