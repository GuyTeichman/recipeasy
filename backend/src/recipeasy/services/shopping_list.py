"""The shopping list pages: the chosen recipes loaded, resolved and scaled, and their list as shown (#66).

Reads what the list needs, in one snapshot of the database, and hands it to the domain: `shopping` adds it up and
`shopping_display` says how it reads. A list for one recipe is a list for several with one chosen.
"""

import sqlite3
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass

from recipeasy import db
from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.display import DisplayPreference
from recipeasy.domain.errors import NotFoundError
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.resolution import Library, ResolvedTree, resolve
from recipeasy.domain.scaling import ScaledTree, scale_factor, scale_resolved
from recipeasy.domain.shopping import FlaggedSubRecipe, combined_shopping_list
from recipeasy.domain.shopping_display import ShownItem, StaleVariant, shown_items, stale_variants
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, recipes, resolution, settings, variants

__all__ = ['Chosen', 'Listed', 'ShoppingListPage', 'shopping_list_page']


@dataclass(frozen=True)
class Chosen:
    """A recipe, or one of its variants, to shop for, scaled by `factor` or to a target yield."""

    recipe_id: str
    variant_id: str | None = None
    factor: float | None = None
    yield_amount: float | None = None
    yield_unit: str | None = None


@dataclass(frozen=True)
class Listed:
    """A chosen recipe as listed: what it is, resolved, and scaled by `factor`."""

    recipe: Recipe  # as stored
    variant: Variant | None
    factor: float
    resolved: ResolvedTree
    tree: ScaledTree


@dataclass(frozen=True)
class ShoppingListPage:
    """One list for the chosen recipes (`sources`, in the order asked for), its amounts in `units`."""

    units: DisplayPreference
    sources: tuple[Listed, ...]
    items: tuple[ShownItem, ...]
    flagged: tuple[FlaggedSubRecipe, ...]
    needs_review: tuple[StaleVariant, ...]


def shopping_list_page(
    conn: sqlite3.Connection, chosen: Sequence[Chosen], units: DisplayPreference, *, at: tuple[str, ...] = ()
) -> ShoppingListPage:
    """One shopping list for the chosen recipes and variants, each scaled on its own.

    NotFoundError if a recipe, or a variant of that recipe, is missing; BadScaleError for a scale that cannot be used,
    located by the recipe's place under `at` when that is given; ScalingError for a tree that cannot be resolved or
    scaled, or for amounts that add up to more than can be shown.
    """
    with db.read_snapshot(conn):
        library = resolution.library(conn)
        leaveners = catalogue.leavening_ingredient_ids(conn)
        listed = tuple(
            _listed(conn, wanted, library, leaveners, (*at, index) if at else ()) for index, wanted in enumerate(chosen)
        )
        ingredient = _ingredients(conn)
        kitchen = settings.kitchen_region(conn)
        found = combined_shopping_list([source.tree for source in listed], ingredient, kitchen)
        categories = {category.id: category for category in catalogue.list_categories(conn)}
        return ShoppingListPage(
            units=units,
            sources=listed,
            items=shown_items(found.items, units, ingredient, kitchen, categories),
            flagged=found.flagged,
            needs_review=stale_variants(
                [source.resolved for source in listed], lambda variant_id: variants.get_variant(conn, variant_id).name
            ),
        )


def _listed(
    conn: sqlite3.Connection, wanted: Chosen, library: Library, leaveners: Collection[str], at: tuple[str | int, ...]
) -> Listed:
    """Load, resolve and scale one chosen recipe or variant, as the recipe page does."""
    recipe = recipes.get_recipe(conn, wanted.recipe_id)
    variant = (
        None
        if wanted.variant_id is None
        else variants.get_variant(conn, wanted.variant_id, base_recipe_id=wanted.recipe_id)
    )
    resolved = resolve(recipe, variant, library)
    # A target yield is taken against the variant's own yields where it sets them (#287), as on the page.
    factor = scale_factor(
        resolved.recipe,
        wanted.factor,
        wanted.yield_amount,
        wanted.yield_unit,
        leavening_ingredient_ids=leaveners,
        at=at,
    )
    tree = scale_resolved(resolved, factor, leavening_ingredient_ids=leaveners)
    return Listed(recipe, variant, factor, resolved, tree)


def _ingredients(conn: sqlite3.Connection) -> Callable[[str], Ingredient | None]:
    """Look an ingredient up by id, each once; None for one that is gone."""
    found: dict[str, Ingredient | None] = {}

    def ingredient(ingredient_id: str) -> Ingredient | None:
        if ingredient_id not in found:
            try:
                found[ingredient_id] = catalogue.get_ingredient(conn, ingredient_id)
            except NotFoundError:
                found[ingredient_id] = None
        return found[ingredient_id]

    return ingredient
