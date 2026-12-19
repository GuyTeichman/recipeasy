"""Managing manual tags (#174): rename (and change kind), merge one into another, delete, and count their uses.

A tag is used by recipes (`recipe_tag`, a foreign key) and by variants' patches (`add_tag` / `remove_tag`, an id
inside JSON with no foreign key). A merge or delete rewrites both in one transaction, so no patch is left naming a
tag that is gone: a merge points the operations at the kept tag, a delete drops them (adding or removing a tag that
no longer exists means nothing). A variant whose operations this version cannot read is never rewritten, so while
one may name the tag, the merge or delete is refused.

Every change rebuilds the resolved rows in the same transaction (`resolved.rebuild_all`): they hold each row's final
tag set and its tag names as search text.
"""

import json
import sqlite3
from dataclasses import dataclass

from recipeasy import db
from recipeasy.domain.catalogue import Tag
from recipeasy.domain.errors import InvalidFieldError, NameTakenError, NotFoundError, UnreadableError
from recipeasy.domain.names import name_key
from recipeasy.domain.patch import FORMAT_VERSION, AddTag, Operation, RemoveTag, dump_operations
from recipeasy.domain.variant import Variant
from recipeasy.repositories import resolved
from recipeasy.repositories.variants import variant_from_row

_NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"


@dataclass(frozen=True, slots=True)
class TagUsage:
    """How many recipes carry a tag, and how many variants' patches add or remove it."""

    tag_id: str
    recipes: int
    variants: int


def get_tag(conn: sqlite3.Connection, tag_id: str) -> Tag:
    """The stored tag with this id, or NotFoundError."""
    row = conn.execute('SELECT id, name, kind FROM tag WHERE id = ?', (tag_id,)).fetchone()
    if row is None:
        raise NotFoundError(f'no tag with id {tag_id}')
    return Tag(row['id'], row['name'], row['kind'])


def usage(conn: sqlite3.Connection) -> list[TagUsage]:
    """Every stored tag's uses, in the order `list_tags` gives the tags."""
    tags = conn.execute(
        'SELECT t.id, (SELECT count(*) FROM recipe_tag rt WHERE rt.tag_id = t.id) AS recipes '
        'FROM tag t ORDER BY t.name_key, t.id'
    ).fetchall()
    in_patches = _variants_by_tag(conn)
    return [TagUsage(row['id'], row['recipes'], len(in_patches.get(row['id'], ()))) for row in tags]


def update_tag(conn: sqlite3.Connection, tag: Tag) -> Tag:
    """Rename a tag or change its kind, keeping its id; NameTakenError if another tag has the name (merge instead)."""
    with db.transaction(conn):
        get_tag(conn, tag.id)
        key = name_key(tag.name)
        if not key:
            raise InvalidFieldError(('name',), 'name must not be blank')
        taken = conn.execute('SELECT name FROM tag WHERE name_key = ? AND id <> ?', (key, tag.id)).fetchone()
        if taken is not None:
            raise NameTakenError(f'{tag.name!r} is already the name of tag {taken["name"]!r}; merge the two instead')
        if not conn.execute('SELECT 1 FROM tag_kind WHERE key = ?', (tag.kind,)).fetchone():
            raise InvalidFieldError(('kind',), f'no tag kind {tag.kind!r}')
        conn.execute('UPDATE tag SET name = ?, name_key = ?, kind = ? WHERE id = ?', (tag.name, key, tag.kind, tag.id))
        resolved.rebuild_all(conn)
    return get_tag(conn, tag.id)


def merge_tag(conn: sqlite3.Connection, tag_id: str, into_id: str) -> Tag:
    """Move every recipe's and variant's use of a tag onto `into_id`, then delete it; return the kept tag.

    InvalidFieldError on `into` if it is the same tag or no tag; UnreadableError if a variant this version cannot
    read may use the tag.
    """
    with db.transaction(conn):
        merged = get_tag(conn, tag_id)
        if into_id == tag_id:
            raise InvalidFieldError(('into',), 'a tag cannot be merged into itself')
        if not conn.execute('SELECT 1 FROM tag WHERE id = ?', (into_id,)).fetchone():
            raise InvalidFieldError(('into',), f'no tag with id {into_id}')
        _refuse_unreadable_users(conn, merged)
        # Patches first: each is worked out against its base's tags as they are before the merge.
        for row in _variant_rows(conn, tag_id):
            variant = variant_from_row(row)  # every one is readable: refused above otherwise
            base_tags = {
                r['tag_id']
                for r in conn.execute('SELECT tag_id FROM recipe_tag WHERE recipe_id = ?', (row['base_recipe_id'],))
            }
            _store_operations(conn, variant, _merged_operations(variant.operations, base_tags, tag_id, into_id))
        # A recipe that already has both keeps the one row it has of the kept tag.
        conn.execute(
            'INSERT OR IGNORE INTO recipe_tag (recipe_id, tag_id) SELECT recipe_id, ? FROM recipe_tag WHERE tag_id = ?',
            (into_id, tag_id),
        )
        conn.execute('DELETE FROM tag WHERE id = ?', (tag_id,))  # its recipe_tag rows go with it (ON DELETE CASCADE)
        resolved.rebuild_all(conn)
    return get_tag(conn, into_id)


def delete_tag(conn: sqlite3.Connection, tag_id: str) -> None:
    """Delete a tag: off every recipe, and out of every variant's patch; UnreadableError as `merge_tag` says."""
    with db.transaction(conn):
        _refuse_unreadable_users(conn, get_tag(conn, tag_id))
        _drop_from_patches(conn, tag_id)
        conn.execute('DELETE FROM tag WHERE id = ?', (tag_id,))
        resolved.rebuild_all(conn)


def _drop_from_patches(conn: sqlite3.Connection, tag_id: str) -> None:
    """Drop every add_tag / remove_tag of `tag_id` from every patch (each is readable: refused before otherwise)."""
    for row in _variant_rows(conn, tag_id):
        variant = variant_from_row(row)
        kept = tuple(op for op in variant.operations if not _names_tag(op, tag_id))
        _store_operations(conn, variant, kept)


def _merged_operations(
    operations: tuple[Operation, ...], base_tags: set[str], merged: str, kept: str
) -> tuple[Operation, ...]:
    """A patch with tag `merged` folded into `kept`, so the variant has `kept` exactly when it had either before.

    Pointing each operation at `kept` is enough for most patches. It is not when both tags meet: a base with both
    and a patch removing only `merged` would lose `kept` too. Then the operations on either tag are replaced by the
    one, at most, that gives the right result. Only tag operations touch the tag set, so where it goes is free.
    """
    had = _final_has(operations, base_tags, {merged, kept})
    base_has = bool(base_tags & {merged, kept})
    pointed = tuple(op.model_copy(update={'tag_id': kept}) if _names_tag(op, merged) else op for op in operations)
    if _final_has(pointed, {kept} if base_has else set(), {kept}) == had:
        return pointed
    first = next(i for i, op in enumerate(operations) if _names_tag(op, merged) or _names_tag(op, kept))
    rest = [op for op in operations if not (_names_tag(op, merged) or _names_tag(op, kept))]
    needed: list[Operation] = []
    if had and not base_has:
        needed = [AddTag(op='add_tag', tag_id=kept)]
    elif not had and base_has:
        needed = [RemoveTag(op='remove_tag', tag_id=kept)]
    at = sum(1 for op in operations[:first] if not (_names_tag(op, merged) or _names_tag(op, kept)))
    return tuple(rest[:at] + needed + rest[at:])


def _final_has(operations: tuple[Operation, ...], start: set[str], tags: set[str]) -> bool:
    """Whether applying the tag operations to `start` leaves any of `tags` (all of which exist)."""
    current = set(start)
    for op in operations:
        if isinstance(op, AddTag):
            current.add(op.tag_id)
        elif isinstance(op, RemoveTag):
            current.discard(op.tag_id)
    return bool(current & tags)


def _names_tag(op: Operation, tag_id: str) -> bool:
    return isinstance(op, AddTag | RemoveTag) and op.tag_id == tag_id


def _store_operations(conn: sqlite3.Connection, variant: Variant, operations: tuple[Operation, ...]) -> None:
    """Store a patch's new operations; a patch left as it was is not written (nor its time stamped)."""
    if operations == variant.operations:
        return
    conn.execute(
        f'UPDATE variant SET format_version = ?, operations = ?, updated_at = {_NOW} WHERE id = ?',
        (FORMAT_VERSION, json.dumps(dump_operations(operations)), variant.id),
    )


def _refuse_unreadable_users(conn: sqlite3.Connection, tag: Tag) -> None:
    for row in _variant_rows(conn, tag.id):
        if _unreadable(row):
            raise UnreadableError(
                f'tag {tag.name!r} may be used by variant {row["name"]!r} of {row["title"]!r}, '
                'which this version cannot read'
            )


def _variant_rows(conn: sqlite3.Connection, tag_id: str) -> list[sqlite3.Row]:
    """Every variant whose stored operations mention `tag_id` anywhere: a superset of those that use it."""
    return conn.execute(
        'SELECT v.*, r.title FROM variant v JOIN recipe r ON r.id = v.base_recipe_id '
        'WHERE instr(v.operations, ?) > 0 ORDER BY v.id',
        (tag_id,),
    ).fetchall()


def _unreadable(row: sqlite3.Row) -> bool:
    try:
        variant_from_row(row)
    except UnreadableError:
        return True
    return False


def _variants_by_tag(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """For each tag id, the readable variants whose patch adds or removes it."""
    users: dict[str, set[str]] = {}
    for row in conn.execute('SELECT * FROM variant').fetchall():
        try:
            variant = variant_from_row(row)
        except UnreadableError:
            continue
        for op in variant.operations:
            if isinstance(op, AddTag | RemoveTag):
                users.setdefault(op.tag_id, set()).add(variant.id)
    return users
