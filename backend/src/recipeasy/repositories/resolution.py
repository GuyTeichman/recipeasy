"""Resolving and scaling stored recipes: the database side of `domain.resolution` and `domain.scaling`.

Reads what resolution looks up (recipes, variants, ingredients, tags), each recipe, variant and
ingredient at most once per call, all from one snapshot of the database (`db.read_snapshot`), so a
concurrent edit cannot leave a resolve half-way between two states; and hands it to the pure domain
functions. Nothing is written: a variant's status is kept by `variant_review` (#29), and the
resolved-recipe rows are `repositories.resolved`'s.
"""

import sqlite3
from collections.abc import Callable

from recipeasy import db
from recipeasy.domain.catalogue import Tag
from recipeasy.domain.errors import NotFoundError
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.resolution import Library, ResolvedTree, resolve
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
