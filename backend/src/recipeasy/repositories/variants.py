"""Variants: named patches on a base recipe, stored as JSON operations with their patch format version.

Operations are validated and written in the lowest format version that holds them (`patch.version_needed`, #287), and
upgraded from an older format on read. On save, every line body a patch adds or puts in place passes the
rules a recipe's own line does (`patch.prepare_line_body`, then the recipe repository's database
checks, cycles included) and is stored normalised. The status is not taken from the caller: every
save works it out from the patch against the base (`variant_review`, #29), `needs_review` when an
operation cannot apply.

A row whose operations cannot be read (written by a newer Recipeasy, in a format version this one
does not know, or corrupt) raises UnreadableError (a 409 over HTTP) from `get_variant`,
`list_variants` and `update_variant`, so it is never overwritten. `list_variant_entries` lists it
beside the readable ones, and `delete_variant` still deletes it unless a recipe line uses it.
"""

import json
import sqlite3
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace

from recipeasy import db
from recipeasy.domain.errors import (
    CycleError,
    InUseError,
    InvalidFieldError,
    NameTakenError,
    NotFoundError,
    UnreadableError,
)
from recipeasy.domain.names import name_key
from recipeasy.domain.patch import (
    AddLine,
    Operation,
    ReplaceLine,
    SwitchSubVariant,
    dump_operations,
    line_from_body,
    own_details,
    parse_operations,
    prepare_line_body,
    record_base_was,
    version_needed,
)
from recipeasy.domain.recipe import Recipe, check_name_length
from recipeasy.domain.variant import Variant, VariantStatus, clean_source, status_for
from recipeasy.repositories import library_writes, patch_uses, recipe_checks, sub_recipe_amounts, variant_review


def get_variant(conn: sqlite3.Connection, variant_id: str, *, base_recipe_id: str | None = None) -> Variant:
    """Return the variant with this id (of `base_recipe_id`, when given), or raise NotFoundError.

    UnreadableError if its operations cannot be read.
    """
    return variant_from_row(_row(conn, variant_id, base_recipe_id))


@dataclass(frozen=True)
class VariantEntry:
    """A variant as listed: `variant` is None, and `unreadable_reason` says why, when its patch cannot be read."""

    id: str
    name: str
    created_at: str
    updated_at: str
    variant: Variant | None
    unreadable_reason: str | None
    photo: str | None  # its own, read from the row: an unreadable variant can have one too


def list_variant_entries(conn: sqlite3.Connection, base_recipe_id: str) -> list[VariantEntry]:
    """Every variant of a recipe, readable or not, ordered as `list_variants`; NotFoundError if there is no recipe."""
    _base_title(conn, base_recipe_id)
    rows = conn.execute('SELECT * FROM variant WHERE base_recipe_id = ?', (base_recipe_id,)).fetchall()
    entries: list[VariantEntry] = []
    for row in sorted(rows, key=lambda row: (row['name_key'], row['id'])):
        try:
            variant, reason = variant_from_row(row), None
        except UnreadableError as error:
            variant, reason = None, str(error)
        entries.append(
            VariantEntry(row['id'], row['name'], row['created_at'], row['updated_at'], variant, reason, row['photo'])
        )
    return entries


def list_variants(conn: sqlite3.Connection, base_recipe_id: str) -> list[Variant]:
    """Return the variants of a recipe, ordered by the name key of their name; NotFoundError if there is no recipe."""
    _base_title(conn, base_recipe_id)
    rows = conn.execute('SELECT * FROM variant WHERE base_recipe_id = ?', (base_recipe_id,)).fetchall()
    return sorted((variant_from_row(row) for row in rows), key=lambda variant: (name_key(variant.name), variant.id))


def create_variant(conn: sqlite3.Connection, variant: Variant) -> Variant:
    """Store a new variant of an existing recipe; return it as stored, its status worked out from its patch.

    InvalidFieldError at the first operation it would break (`variant_review.check_save`): nothing is stored then.
    """
    with library_writes.library_write(conn) as write:
        write.recipes(variant.base_recipe_id)  # its row, and those of recipes whose lines or patches use its base
        base_title = _base_title(conn, variant.base_recipe_id)
        key = _checked_name_key(conn, variant, base_title)
        recipe_checks.check_patch_texts(conn, variant)
        operations = record_base_was(
            _prepared(conn, variant, base_title), _own_detail_base(conn, variant.base_recipe_id)
        )
        recipe_checks.check_variant_yields(conn, variant, operations)
        status = _status(conn, variant, operations)
        conn.execute(
            'INSERT INTO variant (id, base_recipe_id, name, name_key, format_version, operations, status, source) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (
                variant.id,
                variant.base_recipe_id,
                variant.name,
                key,
                version_needed(operations),
                json.dumps(dump_operations(operations)),
                status,
                clean_source(variant.source),
            ),
        )
        stored = get_variant(conn, variant.id)
        variant_review.check_save(conn, stored, previous=None)
        return stored


def restore_variant(
    conn: sqlite3.Connection,
    variant: Variant,
    *,
    format_version: int | None = None,
    operations: Sequence[object] | None = None,
) -> None:
    """Store a variant from an export with its id and timestamps, in the caller's transaction (#49).

    Its photo is the stored path the caller saved the file under. Its operations are written in the lowest format
    version that holds them, as a save writes them, unless `operations` gives the stored form to keep (with its
    `format_version`): a patch this Recipeasy cannot read is kept as it was, for a newer version to read. The
    caller has checked the patch as a save would. Its status is stored as 'ok': the caller works it out once every
    variant is stored (`variant_review.recheck_variant_ids`). Every row is rebuilt at the end of the outermost library
    write.
    """
    if operations is None or format_version is None:
        stored, format_version = dump_operations(variant.operations), version_needed(variant.operations)
    else:
        stored = operations
    with library_writes.library_write(conn) as write:
        write.everything()
        _insert_restored(conn, variant, format_version, stored)


def _insert_restored(conn: sqlite3.Connection, variant: Variant, format_version: int, stored: Sequence[object]) -> None:
    conn.execute(
        'INSERT INTO variant (id, base_recipe_id, name, name_key, format_version, operations, status, photo, '
        "source, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'ok', ?, ?, ?, ?)",
        (
            variant.id,
            variant.base_recipe_id,
            variant.name,
            name_key(variant.name),
            format_version,
            json.dumps(stored),
            variant.photo,
            clean_source(variant.source),
            variant.created_at,
            variant.updated_at,
        ),
    )


def update_variant(conn: sqlite3.Connection, variant: Variant, *, keep_own: Sequence[str] = ()) -> Variant:
    """Replace a stored variant's name, operations and source; return it as stored. Its base never changes.

    Its status is worked out again from the patch, so fixing the operations a base edit broke clears it.
    InvalidFieldError at the first operation it would newly break (`variant_review.check_save`): nothing is stored then.

    Each own detail's `base_was` is written as `patch.record_base_was` says: kept when the detail is sent back
    unchanged, the base's value now when it is new or changed, or named in `keep_own` (the cook's "keep mine", #287
    Q4), which must name details the patch sets (InvalidFieldError at `details.<i>` if not).
    """
    with library_writes.library_write(conn) as write:
        write.recipes(variant.base_recipe_id)  # its row, and those of recipes whose lines or patches choose it
        stored = get_variant(conn, variant.id)
        if variant.base_recipe_id != stored.base_recipe_id:
            # Its operations target the base's line and step ids, which mean nothing on another recipe.
            raise InvalidFieldError(('base_recipe_id',), "a variant's base recipe cannot be changed")
        base_title = _base_title(conn, variant.base_recipe_id)
        key = _checked_name_key(conn, variant, base_title, before=stored.name)
        recipe_checks.check_patch_texts(conn, variant, kept=stored.operations, kept_source=stored.source)
        _check_keep_own(variant, keep_own)
        operations = record_base_was(
            _prepared(conn, variant, base_title, kept=stored.operations),
            _own_detail_base(conn, variant.base_recipe_id),
            kept=stored.operations,
            keep_own=keep_own,
        )
        recipe_checks.check_variant_yields(conn, variant, operations, kept=stored.operations)
        sub_recipe_amounts.check_variant_yields_still_serve_users(
            conn, variant.id, variant.name, stored.operations, operations
        )
        status = _status(conn, variant, operations)
        conn.execute(
            'UPDATE variant SET name = ?, name_key = ?, format_version = ?, operations = ?, status = ?, source = ?, '
            f'updated_at = {db.NOW} WHERE id = ?',
            (
                variant.name,
                key,
                version_needed(operations),
                json.dumps(dump_operations(operations)),
                status,
                clean_source(variant.source),
                variant.id,
            ),
        )
        updated = get_variant(conn, variant.id)
        variant_review.check_save(conn, updated, previous=stored)
        return updated


def delete_variant(conn: sqlite3.Connection, variant_id: str, *, base_recipe_id: str | None = None) -> str | None:
    """Delete a variant (of `base_recipe_id`, when given); refused with InUseError, naming them, while a recipe
    line uses it, or another variant's patch switches to it. Returns its photo's stored path, or None, for the caller
    to delete once this has committed.

    A row whose patch cannot be read can still be deleted while patches switch to it, since nothing could
    otherwise fix it; those variants are then marked `needs_review`, their switch now stale. A recipe line
    using it still refuses the delete: switch the line first.
    """
    with library_writes.library_write(conn) as write:
        variant = _row(conn, variant_id, base_recipe_id)
        write.recipes(variant['base_recipe_id'])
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
        switchers = patch_uses.variants_using(conn, 'variant', variant_id)
        if switchers and _readable(variant):
            # Their switch would go stale with no save to mark them: refused, like the other uses of a patch.
            base_title = _base_title(conn, variant['base_recipe_id'])
            raise InUseError(patch_uses.in_use_message(f'variant {variant["name"]!r} of {base_title!r}', switchers))
        switcher_ids = patch_uses.variant_ids_using(conn, 'variant', variant_id)
        conn.execute('DELETE FROM variant WHERE id = ?', (variant_id,))
        variant_review.recheck_variant_ids(conn, switcher_ids)
        return variant['photo']


def get_variant_photo(conn: sqlite3.Connection, variant_id: str, *, base_recipe_id: str) -> str | None:
    """The variant's own stored photo path, or None; NotFoundError if `base_recipe_id` has no such variant.

    Read from the row, so it works for a variant whose patch cannot be read too.
    """
    return _row(conn, variant_id, base_recipe_id)['photo']


def set_variant_photo(
    conn: sqlite3.Connection, variant_id: str, photo: str | None, *, base_recipe_id: str
) -> str | None:
    """Point the variant at a stored photo path, or at none; return the path it had before.

    Committed when this returns (unless called inside an enclosing transaction), so the caller can then delete the
    old file knowing the database no longer refers to it. Only `photo` and `updated_at` are written: the patch, even
    one this Recipeasy cannot read, stays exactly as stored, and the base's revision is not touched (a variant row is
    not the base's own data).
    """
    with db.transaction(conn):
        previous = get_variant_photo(conn, variant_id, base_recipe_id=base_recipe_id)
        if previous != photo:
            conn.execute(f'UPDATE variant SET photo = ?, updated_at = {db.NOW} WHERE id = ?', (photo, variant_id))
        return previous


def _check_keep_own(variant: Variant, keep_own: Sequence[str]) -> None:
    """Refuse a "keep mine" for a detail the variant does not set for itself: it has no own value to keep."""
    own = own_details(variant.operations)
    for index, detail in enumerate(keep_own):
        if detail not in own:
            raise InvalidFieldError(
                ('details', index), f'variant {variant.name!r} does not set its own {detail}: there is nothing to keep'
            )


def _own_detail_base(conn: sqlite3.Connection, recipe_id: str) -> Recipe:
    """The stored base with the details a variant can set for itself (`patch.OWN_DETAILS`), for its `base_was`."""
    row = conn.execute(
        'SELECT title, description, notes, tin_size, yield_quantity, yield_unit, yield_label FROM recipe WHERE id = ?',
        (recipe_id,),
    ).fetchone()
    return Recipe(
        id=recipe_id,
        title=row['title'],
        description=row['description'],
        notes=row['notes'],
        tin_size=row['tin_size'],
        yield_quantity=row['yield_quantity'],
        yield_unit=row['yield_unit'],
        yield_label=row['yield_label'],
        extra_yields=sub_recipe_amounts.extra_yields_of(conn, [recipe_id]).get(recipe_id, ()),
    )


def _readable(row: sqlite3.Row) -> bool:
    try:
        variant_from_row(row)
    except UnreadableError:
        return False
    return True


def _prepared(
    conn: sqlite3.Connection, variant: Variant, base_title: str, *, kept: tuple[Operation, ...] = ()
) -> tuple[Operation, ...]:
    """The variant's operations with every line body checked and normalised; InvalidFieldError or CycleError if not.

    An operation exactly as in `kept` (the stored version) skips the database checks: what it names may
    have changed since it was saved (a sub-recipe since edited to contain the base), and refusing it then
    would stop a variant being sent back as read. New and changed bodies are checked in full, but for an amount
    (text, number and unit) the base or the stored version has: it is read as a stored one (`validate_recipe`),
    whatever else of the line changed.
    """
    unchanged = Counter(_stored_form(op) for op in kept)
    amounts = _stored_amounts(conn, variant.base_recipe_id, kept)
    prepared: list[Operation] = []
    new: set[int] = set()  # the places of the operations that are not as stored
    for index, op in enumerate(variant.operations):
        if isinstance(op, AddLine | ReplaceLine):
            loc = ('operations', index, 'line')
            line_id = op.line.id if isinstance(op, AddLine) else op.line_id
            body = op.line
            as_stored = (
                'quantity' in body.model_fields_set and (body.quantity_text, body.quantity, body.unit) in amounts
            )
            if body.sub_recipe_id is not None:
                row = conn.execute('SELECT yield_unit FROM recipe WHERE id = ?', (body.sub_recipe_id,)).fetchone()
                if row is None:
                    raise InvalidFieldError((*loc, 'sub_recipe_id'), f'no recipe with id {body.sub_recipe_id}')
                body = prepare_line_body(body, sub_recipe_yield_unit=row['yield_unit'], loc=loc, stored=as_stored)
            else:
                body = prepare_line_body(body, sub_recipe_yield_unit=None, loc=loc, stored=as_stored)
            op = op.model_copy(update={'line': body})
            if _take(unchanged, op):
                prepared.append(op)
                continue
            new.add(index)
            recipe_checks.check_line_references(
                conn,
                line_from_body(body, line_id),
                loc,
                recipe_id=variant.base_recipe_id,
                recipe_title=base_title,
                variant_id=variant.id,
            )
        elif isinstance(op, SwitchSubVariant) and not _take(unchanged, op):
            new.add(index)
            if op.variant_id is not None:
                _check_switch_cycle(conn, variant, op.variant_id, base_title)
        prepared.append(op)
    # An amount line switched to a variant must still have a factor, as a stored line choosing it must: taken as it
    # ends up once the patch is applied (#287), where its switch, or the body the patch puts in, is new. A stored line
    # only switched is taken at its stored amount; one the patch puts in, at its body, against the variant it then
    # takes (a switch in the patch, before or after, or a replaced line's own choice).
    lines = sub_recipe_amounts.patch_lines(conn, prepared)
    for line_id, switch in lines.switched.items():
        if switch.at in new:
            sub_recipe_amounts.check_switch_amount(
                conn, variant.base_recipe_id, line_id, switch.variant_id, ('operations', switch.at, 'variant_id')
            )
    for line_id, line in lines.put_in.items():
        if line.variant_id is None or not new & {line.body_at, line.switch_at}:
            continue
        at = ('operations', line.switch_at, 'variant_id') if line.switch_at is not None else None
        sub_recipe_amounts.check_switch_amount(
            conn,
            variant.base_recipe_id,
            line_id,
            line.variant_id,
            at or ('operations', line.body_at, 'line', 'unit'),
            body=line.body,
        )
    return tuple(prepared)


def _stored_amounts(
    conn: sqlite3.Connection, base_recipe_id: str, kept: tuple[Operation, ...]
) -> set[tuple[str | None, float | None, str | None]]:
    """The amounts, as (text, number, unit), of the base's lines and of those the stored version puts in."""
    rows = conn.execute(
        'SELECT quantity_text, quantity, unit FROM ingredient_line WHERE recipe_id = ?', (base_recipe_id,)
    )
    bodies = (op.line for op in kept if isinstance(op, AddLine | ReplaceLine))
    return {tuple(row) for row in rows} | {(body.quantity_text, body.quantity, body.unit) for body in bodies}


def _stored_form(op: Operation) -> str:
    """An operation as stored, for comparing one sent back with the stored version's."""
    return json.dumps(dump_operations([op])[0], sort_keys=True)


def _take(unchanged: Counter[str], op: Operation) -> bool:
    """Whether `op` is one of the stored version's operations not yet matched; matches it if so."""
    key = _stored_form(op)
    if unchanged[key]:
        unchanged[key] -= 1
        return True
    return False


def _status(conn: sqlite3.Connection, variant: Variant, operations: tuple[Operation, ...]) -> VariantStatus:
    """`needs_review` if some of these operations, about to be stored, cannot apply to the variant's base."""
    return status_for(variant_review.broken_operations(conn, replace(variant, operations=operations)))


def _check_switch_cycle(conn: sqlite3.Connection, variant: Variant, switch_to: str, base_title: str) -> None:
    """Refuse switching a line to a variant that contains this variant or its base: it would contain itself."""
    if not recipe_checks.reaches(conn, [switch_to], [variant.base_recipe_id, variant.id]):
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


def _checked_name_key(conn: sqlite3.Connection, variant: Variant, base_title: str, *, before: str | None = None) -> str:
    """The variant's name key, refused if blank, too long (unless it is `before`, its stored name, unchanged) or taken
    by another variant of the same base."""
    key = name_key(variant.name)
    if not key:
        raise InvalidFieldError(('name',), 'name must not be blank')
    if before is None or variant.name.strip() != before.strip():
        check_name_length(variant.name, ('name',))
    taken = conn.execute(
        'SELECT name FROM variant WHERE base_recipe_id = ? AND name_key = ? AND id <> ?',
        (variant.base_recipe_id, key, variant.id),
    ).fetchone()
    if taken:
        raise NameTakenError(f'{base_title!r} already has a variant named {taken["name"]!r}')
    return key


def _row(conn: sqlite3.Connection, variant_id: str, base_recipe_id: str | None) -> sqlite3.Row:
    """The variant's row; NotFoundError if there is none, or it is another recipe's than `base_recipe_id`."""
    row = conn.execute('SELECT * FROM variant WHERE id = ?', (variant_id,)).fetchone()
    if row is None or (base_recipe_id is not None and row['base_recipe_id'] != base_recipe_id):
        what = f'no variant with id {variant_id}'
        raise NotFoundError(what if base_recipe_id is None else f'{what} of recipe {base_recipe_id}')
    return row


def variant_from_row(row: sqlite3.Row) -> Variant:
    """A variant from its table row; UnreadableError if its operations cannot be read."""
    try:
        operations = parse_operations(json.loads(row['operations']), row['format_version'])
    except InvalidFieldError as error:
        # Never a 422: the request is fine, the stored row is what this version cannot read.
        raise UnreadableError(f'variant {row["name"]!r} cannot be read: {error.message}') from error
    return Variant(
        id=row['id'],
        base_recipe_id=row['base_recipe_id'],
        name=row['name'],
        operations=operations,
        status=row['status'],
        photo=row['photo'],
        source=row['source'],
        created_at=row['created_at'],
        updated_at=row['updated_at'],
    )
