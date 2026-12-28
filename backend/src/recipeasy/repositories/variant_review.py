"""Stale-patch detection (#29): which of a variant's operations no longer apply to its base, and its stored status.

A variant's `status` column is `needs_review` exactly when some operation of its own patch is stale
(`resolution.stale_operations`), or its patch cannot be read at all. It is rewritten in the
transaction of every save that can change that: creating or updating the variant (`variants`),
editing its base (`recipes.update_recipe` calls `recheck_variants`), and changing an ingredient's
weights (`catalogue.update_ingredient` calls `recheck_ingredient_users`: a rescale can overflow once a
line's grams grow). Deleting a recipe, ingredient or variant a patch uses is refused instead.

The broken operations themselves are not stored: `get_review` recomputes them, so they can never
disagree with the patch and base they describe, and storing them needs no schema change. The stored
status is what a listing (or search, or the resolved-recipe rows) can read without resolving.

Each variant's status is about its own patch. Whether a recipe's derived tags show is about its
whole resolved tree: `derived_tags_hidden`.
"""

import json
import sqlite3
from collections import Counter
from collections.abc import Iterable

from recipeasy.domain.errors import InvalidFieldError, UnreadableError
from recipeasy.domain.patch import (
    AddLine,
    AddStep,
    AddTag,
    Operation,
    RemoveTag,
    ReplaceLine,
    ReplaceStep,
    StaleOperation,
    StaleReason,
)
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.resolution import Library, lines_after, stale_operations
from recipeasy.domain.variant import Variant, VariantReview, VariantStatus, status_for
from recipeasy.repositories import patch_uses, recipes, resolution, variants


def get_review(conn: sqlite3.Connection, variant_id: str) -> VariantReview:
    """A variant's status and the operations of its patch that broke, by their place in it; NotFoundError if missing.

    Worked out from the patch and the base as they are now, so it is current even if something other
    than a save (a row written by an older version, say) left the stored status behind.
    """
    variant = variants.get_variant(conn, variant_id)
    return VariantReview.of(variant.id, broken_operations(conn, variant))


def derived_tags_hidden(conn: sqlite3.Connection, recipe_id: str, variant_id: str | None = None) -> bool:
    """Whether derived diet/allergen tags must be hidden for this recipe or its variant (see `ResolvedTree`).

    True when any patch in its resolved tree, its own or a sub-recipe variant's, has a stale operation.
    Errors as `resolution.resolve_recipe`.
    """
    return resolution.resolve_recipe(conn, recipe_id, variant_id).derived_tags_hidden


def broken_operations(
    conn: sqlite3.Connection, variant: Variant, *, base: Recipe | None = None, library: Library | None = None
) -> tuple[StaleOperation, ...]:
    """The operations of `variant`'s patch (stored or about to be) that cannot apply to its stored base.

    Pass `base` and `library` to check several variants of one base without reading them again.
    """
    if base is None:
        base = recipes.get_recipe(conn, variant.base_recipe_id)
    return stale_operations(base, variant, library if library is not None else resolution.library(conn))


def recheck_variants(conn: sqlite3.Connection, base_recipe_id: str) -> None:
    """Rewrite the status of every variant of this base; call it in the transaction that edits the base."""
    _recheck(conn, conn.execute('SELECT * FROM variant WHERE base_recipe_id = ?', (base_recipe_id,)))


def recheck_ingredient_users(conn: sqlite3.Connection, ingredient_id: str) -> None:
    """Rewrite the status of every variant whose resolution reads this ingredient's weights.

    Those of a base with a line of it, and those whose own patch adds or puts in a line of it. Call it
    in the transaction that changes the ingredient.
    """
    in_patches = patch_uses.variant_ids_using(conn, 'ingredient', ingredient_id)
    rows = conn.execute(
        'SELECT * FROM variant WHERE base_recipe_id IN (SELECT recipe_id FROM ingredient_line WHERE ingredient_id = ?) '
        'OR id IN (SELECT value FROM json_each(?))',
        (ingredient_id, json.dumps(in_patches)),
    )
    _recheck(conn, rows)


def recheck_variant_ids(conn: sqlite3.Connection, variant_ids: Iterable[str]) -> None:
    """Rewrite the status of these variants; call it in the transaction that changed what they read."""
    _recheck(
        conn,
        conn.execute(
            'SELECT * FROM variant WHERE id IN (SELECT value FROM json_each(?))', (json.dumps(list(variant_ids)),)
        ),
    )


def check_save(conn: sqlite3.Connection, variant: Variant, previous: Variant | None) -> None:
    """Refuse a variant about to be saved with an operation it would newly break: InvalidFieldError at the first.

    Broken means stale on its base as it is now (operations apply in order, so one targeting what an
    earlier one removed counts), or a `remove_tag` that could change nothing: a misspelt target must
    not become a silent no-op (ADR-0003). Only operations `previous` (the stored version) did not
    already have broken are refused, so a variant a base edit broke can still be renamed, fixed bit by
    bit, or sent back unchanged. On create, `previous` is None and every problem is new.

    A `remove_tag` a base edit left with nothing to remove is kept, but refused when newly added. That
    is the one place this check and the status differ, by design: the status counts only stale
    operations, and such a no-op is harmless once saved, while a new one is most likely a typo.
    """
    known: Counter[str] = (
        Counter(_key(op) for _, op, _, _ in _problems(conn, previous)) if previous is not None else Counter()
    )
    for index, op, field, message in _problems(conn, variant):
        if known[_key(op)]:
            known[_key(op)] -= 1
            continue
        raise InvalidFieldError(('operations', index, *field), message)


def _problems(conn: sqlite3.Connection, variant: Variant) -> list[tuple[int, Operation, tuple[str | int, ...], str]]:
    """Each stale operation of `variant`, or `remove_tag` with no effect, in patch order, with its field and why."""
    base = recipes.get_recipe(conn, variant.base_recipe_id)
    library = resolution.library(conn)
    found = [
        (
            stale.index,
            stale.operation,
            *_target_problem(
                stale.operation,
                stale.missing_id,
                stale.reason,
                no_quantity=_no_quantity(base, variant, stale, library),
            ),
        )
        for stale in stale_operations(base, variant, library)
    ]
    tags = {tag.id for tag in base.tags}
    for index, op in enumerate(variant.operations):
        if isinstance(op, AddTag):
            tags.add(op.tag_id)
        elif isinstance(op, RemoveTag) and op.tag_id not in tags:
            exists = conn.execute('SELECT 1 FROM tag WHERE id = ?', (op.tag_id,)).fetchone() is not None
            message = (
                f'{base.title!r} has no tag {op.tag_id} to remove' if exists else f'there is no tag with id {op.tag_id}'
            )
            found.append((index, op, ('tag_id',), message))
        elif isinstance(op, RemoveTag):
            tags.discard(op.tag_id)  # removed: removing it again would change nothing
    return sorted(found, key=lambda problem: problem[0])


def _no_quantity(base: Recipe, variant: Variant, stale: StaleOperation, library: Library) -> bool:
    """Whether a step's amount could not follow its line because the line has no quantity there (#76).

    Saving stores a line body's quantity explicitly, so a replacement's own body says; a step operation
    looks at the line as the operations before it leave it.
    """
    op = stale.operation
    if stale.reason != StaleReason.AMOUNT_NOT_CONVERTIBLE:
        return False
    if isinstance(op, ReplaceLine):
        return op.line.quantity is None
    line = lines_after(base, variant.operations[: stale.index], library).get(stale.missing_id)
    return line is not None and line.quantity is None


def _key(op: Operation) -> str:
    """An operation's identity wherever it sits in the patch: its stored form."""
    return json.dumps(op.model_dump(mode='json', exclude_unset=True), sort_keys=True)


_TARGET_FIELDS = {
    'line_id': 'line',
    'after_line_id': 'line',
    'step_id': 'step',
    'after_step_id': 'step',
    'tag_id': 'tag',
    'variant_id': 'variant',
}


def _target_problem(
    op: Operation, target: str, reason: StaleReason, *, no_quantity: bool = False
) -> tuple[tuple[str | int, ...], str]:
    """The field of a stale `op` naming `target`, and why it cannot apply.

    `no_quantity`: a step's amount of the line could not follow it because the line has no quantity there.
    A step's portion is shown on its field, so those messages name no id.
    """
    match reason:
        case StaleReason.ALREADY_PRESENT:
            what = 'line' if isinstance(op, AddLine) else 'step'
            return (what, 'id'), f'the recipe already has a {what} with id {target}; mint a new id'
        # A step's amount of a line must follow it into the line's unit, and stay an amount (#76).
        case StaleReason.AMOUNT_NOT_CONVERTIBLE if isinstance(op, ReplaceLine) and no_quantity:
            return (
                'line',
                'quantity_text',
            ), 'a step takes an amount of this line, which then has none; give it a fraction'
        case StaleReason.AMOUNT_NOT_CONVERTIBLE if isinstance(op, ReplaceStep | AddStep) and no_quantity:
            return ('step', 'portions', target), 'the line has no amount to take this amount from; give a fraction'
        case StaleReason.AMOUNT_NOT_CONVERTIBLE if isinstance(op, ReplaceLine):
            return (
                'line',
                'unit',
            ), 'a step takes an amount of this line that cannot be put in its new unit; give it a fraction'
        case StaleReason.AMOUNT_NOT_CONVERTIBLE if isinstance(op, ReplaceStep | AddStep):
            return (
                'step',
                'portions',
                target,
            ), "this amount cannot be put in the line's unit; give a fraction"
        case StaleReason.OUT_OF_RANGE if isinstance(op, ReplaceLine):
            return ('line', 'unit'), "a step's amount of this line would then be too large or too small in its new unit"
        case StaleReason.OUT_OF_RANGE if isinstance(op, ReplaceStep | AddStep):
            return (
                'step',
                'portions',
                target,
            ), "this amount would be too large or too small in the line's unit"
        case StaleReason.OUT_OF_RANGE:
            return ('factor',), "the rescaled amount, or a step's amount of the line, would be too large or too small"
        case StaleReason.NOT_A_SUB_RECIPE_LINE:
            return ('line_id',), f'line {target} names no sub-recipe, so it has no variant to switch'
        case StaleReason.NOT_A_VARIANT_OF_THE_SUB_RECIPE:
            return ('variant_id',), f"variant {target} is not a variant of the line's sub-recipe"
        case _:
            pass  # a missing target, an input that is not earlier, or a guard above not met: worked out below
    if reason == StaleReason.MISSING:
        for name, what in _TARGET_FIELDS.items():
            if getattr(op, name, None) == target:
                return (name,), f'the recipe has no {what} with id {target} at this point of the patch'
    step = getattr(op, 'step', None)  # an added or replaced step's inputs
    for name, what in (('input_line_ids', 'line'), ('input_step_ids', 'step')):
        ids = getattr(step, name, [])
        if target in ids:
            loc = ('step', name, ids.index(target))
            if reason == StaleReason.INPUT_NOT_EARLIER:
                return loc, f'step {target} does not come before this step'
            return loc, f'the recipe has no {what} with id {target} at this point of the patch'
    # A line body naming an ingredient or sub-recipe that is gone: saving refuses those at the body already.
    return (), f'nothing with id {target} to apply this operation to'


def _recheck(conn: sqlite3.Connection, rows: Iterable[sqlite3.Row]) -> None:
    """Rewrite each variant row's status from its patch.

    Only the status changes: the patch is kept as written for the cook to fix, and `updated_at`, which
    records the cook's own edits to the variant, is left alone. A patch that cannot be read (written
    by a newer version, or corrupt) is marked `needs_review`, never allowed to block the save.
    """
    rows = list(rows)
    if not rows:
        return
    library = resolution.library(conn)  # read once, its recipes cached, for all of them
    for row in rows:
        status: VariantStatus
        try:
            variant = variants.variant_from_row(row)
        except UnreadableError:
            status = 'needs_review'
        else:
            base = library.recipe(variant.base_recipe_id)  # never None: a base with variants cannot be deleted
            status = 'needs_review' if base is None else status_for(stale_operations(base, variant, library))
        conn.execute('UPDATE variant SET status = ? WHERE id = ? AND status <> ?', (status, row['id'], status))
