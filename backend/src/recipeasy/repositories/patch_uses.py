"""Which variants' patches use a recipe, ingredient, variant or tag, so deleting it can be refused.

A patch's ids live inside JSON and have no foreign keys. Where in a patch each kind of reference sits is known only
to `domain.patch.patch_refs` (#367): this module loads the stored patches and asks it, never the JSON itself. Its own
module so the recipe, catalogue, variant and check repositories can all use it.
"""

import json
import sqlite3
from collections.abc import Collection
from dataclasses import dataclass

from recipeasy.domain.names import name_key
from recipeasy.domain.patch import Operation, PatchRef, RefKind, parse_leniently, patch_refs


@dataclass(frozen=True)
class StoredPatch:
    """A variant's stored patch, read for what it refers to (`patch.parse_leniently`), with its name and base's."""

    variant_id: str
    name: str
    base_title: str
    operations: tuple[Operation, ...]
    refs: tuple[PatchRef, ...]
    unread_ids: frozenset[str]

    def may_use(self, kind: RefKind, target_id: str) -> bool:
        """Whether the patch refers to `target_id` as `kind`, or may: an operation this version cannot read names it."""
        return target_id in self.unread_ids or any(ref.kind == kind and ref.target_id == target_id for ref in self.refs)


def stored_patches(
    conn: sqlite3.Connection, mentioning: Collection[str] | None = None, *, base_recipe_id: str | None = None
) -> list[StoredPatch]:
    """Every variant's patch, in the order the variants were stored; with `mentioning`, only those whose stored text
    holds one of these ids, a cheap superset of the patches referring to any of them; with `base_recipe_id`, only
    that recipe's variants'."""
    query = (
        'SELECT v.id, v.name, v.format_version, v.operations, r.title FROM variant v '
        'JOIN recipe r ON r.id = v.base_recipe_id WHERE 1'
    )
    params: list[str] = []
    if mentioning is not None:
        # An id is a uuid, which JSON writes as itself, so a patch naming it holds it as text.
        query += ' AND EXISTS (SELECT 1 FROM json_each(?) m WHERE instr(v.operations, m.value) > 0)'
        params.append(json.dumps(list(mentioning)))
    if base_recipe_id is not None:
        query += ' AND v.base_recipe_id = ?'
        params.append(base_recipe_id)
    patches: list[StoredPatch] = []
    for row in conn.execute(f'{query} ORDER BY v.rowid', params):
        read = parse_leniently(json.loads(row['operations']), row['format_version'])
        patches.append(
            StoredPatch(
                row['id'], row['name'], row['title'], read.operations, patch_refs(read.operations), read.unread_ids
            )
        )
    return patches


def variants_using(conn: sqlite3.Connection, kind: RefKind, target_id: str) -> list[str]:
    """The variants whose patch uses `target_id` as `kind`, as "'name' of 'base title'", in order.

    An ingredient or sub-recipe is used by a line body, a variant by a switch to it, a tag by adding or removing it. A
    patch this version cannot wholly read uses whatever its unreadable operations name.
    """
    users = [patch for patch in stored_patches(conn, [target_id]) if patch.may_use(kind, target_id)]
    ordered = sorted(users, key=lambda patch: (name_key(patch.base_title), name_key(patch.name)))
    return [f'{patch.name!r} of {patch.base_title!r}' for patch in ordered]


def variant_ids_using(conn: sqlite3.Connection, kind: RefKind, target_id: str) -> list[str]:
    """The ids of the variants whose patch uses `target_id` as `kind`, as `variants_using` finds them."""
    return [patch.variant_id for patch in stored_patches(conn, [target_id]) if patch.may_use(kind, target_id)]


def in_use_message(what: str, users: list[str]) -> str:
    """The refusal for deleting `what` while the variants `users` (from `variants_using`) use it."""
    if len(users) == 1:
        return f'{what} is used by variant {users[0]}; remove it from that variant first'
    return f'{what} is used by variants {", ".join(users)}; remove it from them first'
