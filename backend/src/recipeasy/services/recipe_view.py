"""The recipe page (`GET .../view`): a stored recipe or variant loaded, resolved, scaled and shown.

Reads what the page needs and hands it to the domain (`recipe_display.shown_recipe`), which decides what it says.
"""

import sqlite3
from dataclasses import dataclass, replace

from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.derived_tags import DerivedTags
from recipeasy.domain.display import DisplayPreference
from recipeasy.domain.patch import own_yields
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.recipe_display import ShownRecipe, shown_recipe
from recipeasy.domain.regions import RegionInference, infer_region
from recipeasy.domain.scaling import scale_factor
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, resolution, resolved, settings

__all__ = ['RecipePage', 'recipe_page']


@dataclass(frozen=True)
class RecipePage:
    """A recipe (or variant) as its page shows it, scaled by `factor`, its amounts in `units`."""

    base: Recipe  # as stored: a variant has its base's region, and no patch changes it
    factor: float
    units: DisplayPreference
    shown: ShownRecipe
    region_suggestion: RegionInference  # from the base's own text
    derived_tags: DerivedTags | None  # as resolved, unscaled; None when hidden
    unrecorded_flags: tuple[resolved.UnrecordedFlags, ...]  # why a derived tag is unknown


def recipe_page(
    conn: sqlite3.Connection,
    recipe: Recipe,
    variant: Variant | None,
    factor: float | None,
    yield_amount: float | None,
    yield_unit: str | None,
    units: DisplayPreference,
) -> RecipePage:
    """The page of a stored recipe, or of its `variant` resolved, scaled by `factor` or to a target yield.

    BadScaleError for a scale that cannot be used; ScalingError for a tree that cannot be resolved or scaled.
    """
    # A target yield is taken against the variant's own yields and measured weight where it sets them (#287).
    leaveners = catalogue.leavening_ingredient_ids(conn)
    target = recipe if variant is None else replace(recipe, **own_yields(variant.operations))
    top_factor = scale_factor(target, factor, yield_amount, yield_unit, leavening_ingredient_ids=leaveners)
    ingredients: dict[str, Ingredient] = {}

    def ingredient(ingredient_id: str | None) -> Ingredient | None:
        if ingredient_id is None:
            return None
        if ingredient_id not in ingredients:
            ingredients[ingredient_id] = catalogue.get_ingredient(conn, ingredient_id)
        return ingredients[ingredient_id]

    variant_id = None if variant is None else variant.id
    tree = resolution.scale_loaded(conn, recipe, top_factor, variant=variant)
    return RecipePage(
        base=recipe,
        factor=top_factor,
        units=units,
        shown=shown_recipe(tree, units, ingredient, settings.kitchen_region(conn)),
        region_suggestion=infer_region(recipe.lines, recipe.steps, ()),
        derived_tags=resolved.derived_tags(conn, recipe.id, variant_id),
        unrecorded_flags=resolved.unrecorded_flags(conn, recipe.id, variant_id),
    )
