"""Manual tags: finding and storing them, and managing them (#174): rename (and change kind), merge, delete, count uses.

A tag is used by recipes (`recipe_tag`, a foreign key) and by variants' patches (`add_tag` / `remove_tag`, an id
inside JSON with no foreign key). A merge or delete rewrites both in one transaction, so no patch is left naming a
tag that is gone: a merge points the operations at the kept tag, a delete drops them (adding or removing a tag that
no longer exists means nothing). A variant whose operations this version cannot read is never rewritten, so while
one may name the tag, the merge or delete is refused.

A recipe's save names its tags by name, so one sent from before a merge, delete or rename would store the old tag
again and put the recipe back on it. Each of them therefore raises the revision (#106) of the recipes that had the
tag, so that save is refused; `updated_at` stays, as nothing else of the recipe changed. A patch names a tag by id,
and one that is gone is refused.

Every change is a library write (`library_writes`) that rebuilds every resolved row in the same transaction: they hold
each row's final tag set and its tag names as search text.

Type tags form a hierarchy (#272, `domain.tag_hierarchy`): `tag_parent` links a tag to its parents. A save checks the
hierarchy's rules; a delete puts the tag's children under its parents, a merge moves its links onto the kept tag, and
a rename keeps them (they are by id). The resolved rows hold no ancestors: search walks the links when it filters,
so a link change needs no rebuild. `seed_starter_tags` adds the starter taxonomy (`recipeasy.starter_tags`).
"""

import json
import sqlite3
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from recipeasy import db
from recipeasy.domain.catalogue import Tag
from recipeasy.domain.errors import InvalidFieldError, NameTakenError, NotFoundError, UnreadableError
from recipeasy.domain.names import name_key
from recipeasy.domain.patch import AddTag, Operation, RemoveTag, dump_operations, patch_refs, version_needed
from recipeasy.domain.tag_hierarchy import DroppedLink, check_kind, check_parents, merge_links, reattach_children
from recipeasy.domain.variant import Variant
from recipeasy.repositories import library_writes, variants
from recipeasy.starter_tags import BATCHES, StarterBatch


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
            check_tags(conn, (Tag('', name, kind),))
        except InvalidFieldError as error:
            raise InvalidFieldError(('kind',), error.message) from None
        tag_id = store_tag(conn, Tag(str(uuid.uuid4()), name, kind))
        row = conn.execute('SELECT id, name, kind FROM tag WHERE id = ?', (tag_id,)).fetchone()
    return Tag(row['id'], row['name'], row['kind'])


def check_tags(conn: sqlite3.Connection, tags: tuple[Tag, ...]) -> None:
    """A tag is found by name key; one already stored must be named with its own kind."""
    for index, tag in enumerate(tags):
        row = conn.execute('SELECT name, kind FROM tag WHERE name_key = ?', (name_key(tag.name),)).fetchone()
        if row is not None and row['kind'] != tag.kind:
            raise InvalidFieldError(
                ('tags', index, 'kind'), f'tag {row["name"]!r} already exists with kind {row["kind"]!r}'
            )
        if row is None and not conn.execute('SELECT 1 FROM tag_kind WHERE key = ?', (tag.kind,)).fetchone():
            raise InvalidFieldError(('tags', index, 'kind'), f'no tag kind {tag.kind!r}')


def store_tag(conn: sqlite3.Connection, tag: Tag) -> str:
    """The id of the stored tag with this name key, storing `tag` first if there is none."""
    key = name_key(tag.name)
    with library_writes.library_write(conn) as write:
        write.no_rows()  # a new tag is on no recipe yet: the save putting it on one says so
        row = conn.execute('SELECT id FROM tag WHERE name_key = ?', (key,)).fetchone()
        if row is not None:
            return row['id']
        conn.execute(
            'INSERT INTO tag (id, name, name_key, kind) VALUES (?, ?, ?, ?)', (tag.id, tag.name, key, tag.kind)
        )
        return tag.id


def restore_tags(conn: sqlite3.Connection, tags: Iterable[Tag]) -> None:
    """Store manual tags from an export with their ids; the caller checked their name keys are distinct."""
    with library_writes.library_write(conn) as write:
        write.everything()
        conn.executemany(
            'INSERT INTO tag (id, name, name_key, kind) VALUES (?, ?, ?, ?)',
            [(tag.id, tag.name, name_key(tag.name), tag.kind) for tag in tags],
        )


def usage(conn: sqlite3.Connection) -> list[TagUsage]:
    """Every stored tag's uses, in the order `list_tags` gives the tags."""
    tags = conn.execute(
        'SELECT t.id, (SELECT count(*) FROM recipe_tag rt WHERE rt.tag_id = t.id) AS recipes '
        'FROM tag t ORDER BY t.name_key, t.id'
    ).fetchall()
    in_patches = _variants_by_tag(conn)
    return [TagUsage(row['id'], row['recipes'], len(in_patches.get(row['id'], ()))) for row in tags]


def links(conn: sqlite3.Connection) -> dict[str, tuple[str, ...]]:
    """Every type tag with parents -> its parents' ids, each tag's parents ordered by the name key of their names."""
    found: dict[str, list[str]] = {}
    rows = conn.execute(
        'SELECT tp.tag_id, tp.parent_id FROM tag_parent tp JOIN tag p ON p.id = tp.parent_id '
        'ORDER BY tp.tag_id, p.name_key, p.id'
    )
    for row in rows:
        found.setdefault(row['tag_id'], []).append(row['parent_id'])
    return {child: tuple(parents) for child, parents in found.items()}


def _all_tags(conn: sqlite3.Connection) -> dict[str, Tag]:
    return {
        row['id']: Tag(row['id'], row['name'], row['kind']) for row in conn.execute('SELECT id, name, kind FROM tag')
    }


def _replace_links(conn: sqlite3.Connection, new: Mapping[str, Sequence[str]]) -> None:
    """Store `new` as the whole hierarchy (a few hundred rows at most)."""
    conn.execute('DELETE FROM tag_parent')
    restore_links(conn, new)


def restore_links(conn: sqlite3.Connection, new: Mapping[str, Sequence[str]]) -> None:
    """Store links as given, the caller having checked them (`domain.tag_hierarchy`)."""
    conn.executemany(
        'INSERT INTO tag_parent (tag_id, parent_id) VALUES (?, ?)',
        [(child, parent) for child, parents in new.items() for parent in parents],
    )


def update_tag(conn: sqlite3.Connection, tag: Tag, parents: Sequence[str] | None = None) -> Tag:
    """Rename a tag, change its kind, or set its parents (None keeps them), keeping its id.

    NameTakenError if another tag has the name (merge instead); InvalidFieldError at `parents` or `kind` for a
    hierarchy rule the change would break (`domain.tag_hierarchy`).
    """
    with library_writes.library_write(conn) as write:
        write.everything()
        stored = get_tag(conn, tag.id)
        key = name_key(tag.name)
        if not key:
            raise InvalidFieldError(('name',), 'name must not be blank')
        taken = conn.execute('SELECT name FROM tag WHERE name_key = ? AND id <> ?', (key, tag.id)).fetchone()
        if taken is not None:
            raise NameTakenError(f'{tag.name!r} is already the name of tag {taken["name"]!r}; merge the two instead')
        if not conn.execute('SELECT 1 FROM tag_kind WHERE key = ?', (tag.kind,)).fetchone():
            raise InvalidFieldError(('kind',), f'no tag kind {tag.kind!r}')
        current = links(conn)
        if parents is not None:
            check_parents(tag, parents, current, _all_tags(conn) | {tag.id: tag})
        check_kind(tag, current.get(tag.id, ()) if parents is None else parents, current)
        conn.execute('UPDATE tag SET name = ?, name_key = ?, kind = ? WHERE id = ?', (tag.name, key, tag.kind, tag.id))
        if key != name_key(stored.name):  # else the old name still finds this tag
            _raise_revisions(conn, tag.id)
        if parents is not None:
            conn.execute('DELETE FROM tag_parent WHERE tag_id = ?', (tag.id,))
            restore_links(conn, {tag.id: parents})
    return get_tag(conn, tag.id)


def merge_tag(conn: sqlite3.Connection, tag_id: str, into_id: str) -> tuple[Tag, tuple[DroppedLink, ...]]:
    """Move every recipe's and variant's use of a tag, and its links, onto `into_id`, then delete it.

    Returns the kept tag and the links not carried over (`domain.tag_hierarchy.merge_links`). InvalidFieldError on
    `into` if it is the same tag or no tag; UnreadableError if a variant this version cannot read may use the tag;
    LimitReachedError if the links would break a cap of the hierarchy.
    """
    with library_writes.library_write(conn) as write:
        write.everything()
        merged = get_tag(conn, tag_id)
        if into_id == tag_id:
            raise InvalidFieldError(('into',), 'a tag cannot be merged into itself')
        if not conn.execute('SELECT 1 FROM tag WHERE id = ?', (into_id,)).fetchone():
            raise InvalidFieldError(('into',), f'no tag with id {into_id}')
        _refuse_unreadable_users(conn, merged)
        merged_links, dropped = merge_links(links(conn), tag_id, into_id, _all_tags(conn))
        # Patches first: each is worked out against its base's tags as they are before the merge.
        for row in _variant_rows(conn, tag_id):
            variant = variants.variant_from_row(row)  # every one is readable: refused above otherwise
            base_tags = {
                r['tag_id']
                for r in conn.execute('SELECT tag_id FROM recipe_tag WHERE recipe_id = ?', (row['base_recipe_id'],))
            }
            _store_operations(conn, variant, _merged_operations(variant.operations, base_tags, tag_id, into_id))
        _raise_revisions(conn, tag_id)
        # A recipe that already has both keeps the one row it has of the kept tag.
        conn.execute(
            'INSERT OR IGNORE INTO recipe_tag (recipe_id, tag_id) SELECT recipe_id, ? FROM recipe_tag WHERE tag_id = ?',
            (into_id, tag_id),
        )
        conn.execute('DELETE FROM tag WHERE id = ?', (tag_id,))  # its recipe_tag rows go with it (ON DELETE CASCADE)
        _replace_links(conn, merged_links)
    return get_tag(conn, into_id), dropped


def delete_tag(conn: sqlite3.Connection, tag_id: str) -> None:
    """Delete a tag: off every recipe, out of every variant's patch, its children put under its parents.

    UnreadableError as `merge_tag` says; LimitReachedError if a child would pass the hierarchy's cap on parents.
    """
    with library_writes.library_write(conn) as write:
        write.everything()
        _refuse_unreadable_users(conn, get_tag(conn, tag_id))
        reattached = reattach_children(links(conn), tag_id, _all_tags(conn))
        _drop_from_patches(conn, tag_id)
        _raise_revisions(conn, tag_id)
        conn.execute('DELETE FROM tag WHERE id = ?', (tag_id,))
        _replace_links(conn, reattached)


def seed_starter_tags(conn: sqlite3.Connection, batch: StarterBatch) -> None:
    """A batch's migration seed (0029, 0033), by its rule: its tags whose id and name are free, and their links.

    A starter tag whose name (by name key) any tag has already is skipped, never merged, renamed or retyped. A link
    is made only between tags this adds, or between one of them and a starter tag of an earlier batch still as
    seeded (its id, name and type kind), so none touches a tag of the cook's; and only where the hierarchy's caps
    allow it, else that tag goes without the parent. Run again, it adds nothing: every starter tag is then there by
    id, or skipped. For the import's seed catch-up.
    """
    with library_writes.library_write(conn) as write:
        write.no_rows()  # new tags, on no recipe
        added: set[str] = set()
        for entry in batch.tags:
            key = name_key(entry.name)
            if conn.execute('SELECT 1 FROM tag WHERE id = ? OR name_key = ?', (entry.id, key)).fetchone():
                continue
            conn.execute(
                "INSERT INTO tag (id, name, name_key, kind) VALUES (?, ?, ?, 'type')", (entry.id, entry.name, key)
            )
            added.add(entry.key)
        stored = _all_tags(conn)
        earlier = [entry for before in BATCHES[: BATCHES.index(batch)] for entry in before.tags]
        usable = {entry.key: entry.id for entry in batch.tags if entry.key in added} | {
            entry.key: entry.id for entry in earlier if stored.get(entry.id) == Tag(entry.id, entry.name, 'type')
        }
        wanted = [(entry.key, parent) for entry in batch.tags for parent in entry.parents] + list(batch.links)
        current = {child: list(parents) for child, parents in links(conn).items()}
        for child, parent in wanted:
            if child not in usable or parent not in usable:
                continue
            child_id, parent_id = usable[child], usable[parent]
            parents = [*current.get(child_id, ()), parent_id]
            try:
                check_parents(stored[child_id], parents, current, stored)
            except InvalidFieldError:
                continue  # no room for this parent (3 already, or a path too deep): the tag goes without it
            restore_links(conn, {child_id: [parent_id]})
            current[child_id] = parents


def _raise_revisions(conn: sqlite3.Connection, tag_id: str) -> None:
    """Raise the revision of every recipe that has the tag; call it before the tag goes."""
    conn.execute(
        'UPDATE recipe SET revision = revision + 1 WHERE id IN (SELECT recipe_id FROM recipe_tag WHERE tag_id = ?)',
        (tag_id,),
    )


def _drop_from_patches(conn: sqlite3.Connection, tag_id: str) -> None:
    """Drop every add_tag / remove_tag of `tag_id` from every patch (each is readable: refused before otherwise)."""
    for row in _variant_rows(conn, tag_id):
        variant = variants.variant_from_row(row)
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
    return any(ref.kind == 'tag' and ref.target_id == tag_id for ref in patch_refs((op,)))


def _store_operations(conn: sqlite3.Connection, variant: Variant, operations: tuple[Operation, ...]) -> None:
    """Store a patch's new operations; a patch left as it was is not written (nor its time stamped)."""
    if operations == variant.operations:
        return
    conn.execute(
        f'UPDATE variant SET format_version = ?, operations = ?, updated_at = {db.NOW} WHERE id = ?',
        (version_needed(operations), json.dumps(dump_operations(operations)), variant.id),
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
        variants.variant_from_row(row)
    except UnreadableError:
        return True
    return False


def _variants_by_tag(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """For each tag id, the readable variants whose patch adds or removes it."""
    users: dict[str, set[str]] = {}
    for row in conn.execute('SELECT * FROM variant').fetchall():
        try:
            variant = variants.variant_from_row(row)
        except UnreadableError:
            continue
        for ref in patch_refs(variant.operations):
            if ref.kind == 'tag':
                users.setdefault(ref.target_id, set()).add(variant.id)
    return users
