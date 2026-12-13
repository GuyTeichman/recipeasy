"""Stale-patch detection (#29): which of a variant's operations no longer apply to its base, and its stored status.

A variant's `status` column is `needs_review` exactly when some operation of its patch is stale
(`resolution.stale_operations`). It is rewritten whenever that can change through a save: when the
variant is created or updated (`variants`), and when its base is edited (`recipes.update_recipe`
calls `recheck_variants` inside its own transaction). The broken operations themselves are not
stored: they are recomputed on read by `get_review`, so they can never disagree with the patch and
base they describe, and storing them needs no schema change. The stored status is what a listing
(or search, or the resolved-recipe rows) can read without resolving every variant.

Each variant's own patch is checked against its own base; a sub-recipe variant it switches to has
its own status.
"""

import sqlite3

from recipeasy.domain.patch import StaleOperation
from recipeasy.domain.resolution import stale_operations
from recipeasy.domain.variant import Variant, VariantReview, status_for
from recipeasy.repositories import recipes, resolution, variants


def get_review(conn: sqlite3.Connection, variant_id: str) -> VariantReview:
    """A variant's status and the operations of its patch that broke, by their place in it; NotFoundError if missing.

    Worked out from the patch and the base as they are now, so it is current even if something other
    than a save (a row written by an older version, say) left the stored status behind.
    """
    variant = variants.get_variant(conn, variant_id)
    return VariantReview.of(variant.id, broken_operations(conn, variant))


def broken_operations(conn: sqlite3.Connection, variant: Variant) -> tuple[StaleOperation, ...]:
    """The operations of `variant`'s patch (stored or about to be) that cannot apply to its stored base."""
    base = recipes.get_recipe(conn, variant.base_recipe_id)
    return stale_operations(base, variant, resolution.library(conn))


def recheck_variants(conn: sqlite3.Connection, base_recipe_id: str) -> None:
    """Rewrite the status of every variant of this base from its patch; call it in the transaction that edits the base.

    Only the status changes: the patch is kept as written for the cook to fix, and `updated_at`,
    which records the cook's own edits to the variant, is left alone.
    """
    ids = [row['id'] for row in conn.execute('SELECT id FROM variant WHERE base_recipe_id = ?', (base_recipe_id,))]
    if not ids:
        return
    base = recipes.get_recipe(conn, base_recipe_id)
    library = resolution.library(conn)  # read once for all the base's variants
    for variant_id in ids:
        variant = variants.get_variant(conn, variant_id)
        status = status_for(stale_operations(base, variant, library))
        conn.execute('UPDATE variant SET status = ? WHERE id = ? AND status <> ?', (status, variant_id, status))
