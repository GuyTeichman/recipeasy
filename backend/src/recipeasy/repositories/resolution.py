"""Resolving and scaling stored recipes: the database side of `domain.resolution` and `domain.scaling`.

Reads what resolution looks up (recipes, variants, ingredients, tags), each recipe, variant and
ingredient at most once per call, all from one snapshot of the database (`db.read_snapshot`), so a
concurrent edit cannot leave a resolve half-way between two states; and hands it to the pure domain
functions. Nothing is written: recording a variant's stale operations is #29's, and the resolved-recipe
row #33's. `check_targets` refuses, on save, a variant with an operation that would be stale on its
base as it is now.
"""

import sqlite3
from collections.abc import Callable, Iterable

from recipeasy import db
from recipeasy.domain.catalogue import Tag
from recipeasy.domain.errors import InvalidFieldError, NotFoundError
from recipeasy.domain.patch import AddLine, Operation, StaleOperation, StaleReason
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.resolution import Library, ResolvedTree, apply_variant, resolve
from recipeasy.domain.scaling import ScaledTree, scale_resolved
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, variants
from recipeasy.repositories import recipes as recipe_repo


def library(conn: sqlite3.Connection) -> Library:
    """The lookups resolution needs, read lazily from the database and cached for this library's life."""
    tags = {row['id']: Tag(row['id'], row['name'], row['kind']) for row in conn.execute('SELECT * FROM tag')}
    variant_bases = {row['id']: row['base_recipe_id'] for row in conn.execute('SELECT id, base_recipe_id FROM variant')}
    return Library(
        recipe=_cached(lambda recipe_id: _or_none(recipe_repo.get_recipe, conn, recipe_id)),
        variant=_cached(lambda variant_id: variants.get_variant(conn, variant_id)),
        ingredient=_cached(lambda ingredient_id: _or_none(catalogue.get_ingredient, conn, ingredient_id)),
        tags=tags,
        variant_bases=variant_bases,
    )


def resolve_recipe(conn: sqlite3.Connection, recipe_id: str, variant_id: str | None = None) -> ResolvedTree:
    """Resolve a stored recipe, or one of its variants (`resolution.resolve`); NotFoundError if either is missing.

    ValueError if the variant is not one of the recipe's.
    """
    with db.read_snapshot(conn):
        recipe = recipe_repo.get_recipe(conn, recipe_id)
        variant = variants.get_variant(conn, variant_id) if variant_id is not None else None
        return resolve(recipe, variant, library(conn))


def scale_recipe(conn: sqlite3.Connection, recipe_id: str, factor: float) -> ScaledTree:
    """Return the recipe scaled by `factor` with its sub-recipes, resolved; NotFoundError if missing."""
    with db.read_snapshot(conn):  # the recipe and everything below it, as of one moment
        return scale_loaded(conn, recipe_repo.get_recipe(conn, recipe_id), factor)


def scale_loaded(
    conn: sqlite3.Connection, recipe: Recipe, factor: float, *, variant: Variant | None = None
) -> ScaledTree:
    """Resolve an already loaded recipe (or its `variant`) and scale it by `factor` with its sub-recipes.

    Each sub-recipe line is resolved with the variant it names. Raises ScalingError (SubRecipeCycleError
    included) for a tree that cannot be resolved or scaled.
    """
    with db.read_snapshot(conn):
        tree = resolve(recipe, variant, library(conn))
        leaveners = catalogue.leavening_ingredient_ids(conn)
    return scale_resolved(tree, factor, leavening_ingredient_ids=leaveners)


def stale_operations(conn: sqlite3.Connection, stored: Iterable[Variant]) -> dict[str, tuple[StaleOperation, ...]]:
    """Each variant's own operations that do not apply to its base as stored now, by variant id.

    Live, as resolution reports them for the variant itself; sub-recipe variants are not looked at.
    """
    with db.read_snapshot(conn):
        lookups = library(conn)
        return {
            variant.id: apply_variant(_recipe(lookups, variant.base_recipe_id), variant, lookups)[1]
            for variant in stored
        }


def check_targets(conn: sqlite3.Connection, variant: Variant) -> None:
    """Refuse a variant with an operation that would not apply to its base now: InvalidFieldError at the first.

    Operations apply in order, so one targeting what an earlier operation removed is refused too.
    """
    stale = stale_operations(conn, [variant])[variant.id]
    if stale:
        first = stale[0]
        field, message = _target_problem(first.operation, first.missing_id, first.reason)
        raise InvalidFieldError(('operations', first.index, *field), message)


_TARGET_FIELDS = {
    'line_id': 'line',
    'after_line_id': 'line',
    'step_id': 'step',
    'after_step_id': 'step',
    'tag_id': 'tag',
    'variant_id': 'variant',
}


def _target_problem(op: Operation, target: str, reason: StaleReason) -> tuple[tuple[str | int, ...], str]:
    """The field of `op` naming `target`, and why the operation cannot apply."""
    match reason:
        case StaleReason.ALREADY_PRESENT:
            what = 'line' if isinstance(op, AddLine) else 'step'
            return (what, 'id'), f'the recipe already has a {what} with id {target}; mint a new id'
        case StaleReason.OUT_OF_RANGE:
            return ('factor',), 'the rescaled amount is too large'
        case StaleReason.NOT_A_SUB_RECIPE_LINE:
            return ('line_id',), f'line {target} names no sub-recipe, so it has no variant to switch'
        case StaleReason.NOT_A_VARIANT_OF_THE_SUB_RECIPE:
            return ('variant_id',), f"variant {target} is not a variant of the line's sub-recipe"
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


def _recipe(lookups: Library, recipe_id: str) -> Recipe:
    found = lookups.recipe(recipe_id)
    if found is None:
        raise NotFoundError(f'no recipe with id {recipe_id}')
    return found


def _or_none[T](get: Callable[[sqlite3.Connection, str], T], conn: sqlite3.Connection, row_id: str) -> T | None:
    try:
        return get(conn, row_id)
    except NotFoundError:
        return None


def _cached[T](load: Callable[[str], T]) -> Callable[[str], T]:
    # A sub-recipe or ingredient used in several places is read once.
    found: dict[str, T] = {}

    def get(row_id: str) -> T:
        if row_id not in found:
            found[row_id] = load(row_id)
        return found[row_id]

    return get
