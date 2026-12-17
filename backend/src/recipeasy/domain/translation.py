"""Translation: a counted ingredient (eggs) shown as the cook's own items, "≈ 3 medium eggs (150 g)" (#67).

The kitchen region is the eggs the cook buys. A US recipe's 3 large eggs are 150 g of egg, which an EU
kitchen buys as 3 medium (153 g). Display only: stored grams, scaling and totals never change.

Which lines translate (`translate_line`), given a kitchen region:

- a line typed in a weight ("150 g egg"), whatever the recipe's region, even unknown: grams mean the
  same everywhere, so only the cook's egg sizes matter;
- a count weighed with its recipe region's own weight ("3 large eggs" in a US recipe) when that
  region is not the kitchen's. A count already in the kitchen's region, one of unknown region (its
  grams are unknown), or one weighed with a weight that holds everywhere (the cook's own figure) is
  already in the cook's eggs.

Never a range (one count cannot stand for both ends), a volume, an unmeasured line, or a free-text
unit; and only for an ingredient shown as a count (`display_as_count`) with a weight recorded for the
kitchen's region (eggs), since the kitchen region is about the eggs the cook buys.

How (`translate_count`), from the line's grams (scaled, if the view is):

1. For each size the kitchen has a weight for, round the count to a whole item (nobody halves an egg).
   A count of 0 is no candidate.
2. Keep a candidate only if its weight is within the tolerance (5 %) of the grams, inclusive.
3. The default size (L) wins whenever it is kept: it is the egg the cook most likely has. Otherwise the
   candidate with the smallest error, a tie going to the default size, then to the smaller size.

With no candidate there is no translation: the line is shown as entered. A count the app cannot stand
behind is never shown (CLAUDE.md rule 7).
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass

from recipeasy.domain.catalogue import Ingredient, ItemSize, Region
from recipeasy.domain.ranges import scaled_low_end
from recipeasy.domain.recipe import IngredientLine
from recipeasy.domain.units import Dimension, Unit, UnknownUnitError, get_unit

__all__ = ['TOLERANCE', 'Translation', 'region_tag', 'translate_count', 'translate_line']

# Decision H on #67: within 5 %, the translated eggs are as close as two eggs of one nominal size.
TOLERANCE = 0.05
# Float slack, so an error of exactly the tolerance (114 g for 120 g: 6/120) counts as within it.
_EPSILON = 1e-9
# A tie between two sizes goes to the smaller; an unsized weight (each) comes last, as it names no size.
_SIZE_ORDER = (ItemSize.S, ItemSize.M, ItemSize.L, ItemSize.XL, ItemSize.EACH)


@dataclass(frozen=True)
class Translation:
    """A line in the cook's own items: `count` items of `size`, which weigh `weight_g`."""

    count: int
    size: ItemSize
    weight_g: float


def translate_count(
    grams: float,
    kitchen_weights: Mapping[ItemSize, float],
    *,
    tolerance: float = TOLERANCE,
    default_size: ItemSize | None = ItemSize.L,
) -> Translation | None:
    """The whole count of the kitchen's items closest to `grams` (the default size first), or None if none fits."""
    if not (math.isfinite(grams) and grams > 0):
        return None
    candidates: list[tuple[float, Translation]] = []
    for size, weight in kitchen_weights.items():
        count = math.floor(grams / weight + 0.5)  # half up: 2.5 eggs is 3
        if count < 1:
            continue
        error = abs(count * weight - grams) / grams
        if error <= tolerance + _EPSILON:
            candidates.append((error, Translation(count, size, count * weight)))
    if not candidates:
        return None
    for _, translation in candidates:
        if translation.size == default_size:
            return translation
    return min(candidates, key=lambda c: (c[0], _SIZE_ORDER.index(c[1].size)))[1]


def translate_line(
    line: IngredientLine,
    ingredient: Ingredient,
    region: Region | None,
    kitchen: Region | None,
) -> Translation | None:
    """`line` (of a recipe of `region`) in the eggs of a `kitchen`, as the module describes; None if it stays."""
    if kitchen is None or not ingredient.display_as_count or line.quantity is None:
        return None
    # Only an ingredient weighed by region (eggs) translates: the kitchen region says nothing about a
    # clove of garlic, whose count must not appear or vanish with it.
    if not any(key_region == kitchen for _, key_region in ingredient.item_weights):
        return None
    if scaled_low_end(line.quantity_text, line.quantity, line.scaled_by) is not None:
        return None  # a range, readable or not
    unit = _unit(line)
    if unit is not None and unit.dimension is Dimension.MASS:
        grams = line.quantity * unit.factor
    elif region_tag(line, ingredient, region, kitchen) is not None:
        weight = ingredient.regional_weight(line.item_size, region)
        assert unit is not None and weight is not None  # a tagged line is a count with a regional weight
        grams = line.quantity * unit.factor * weight
    else:
        return None
    kitchen_weights = {
        size: weight for size in ItemSize if (weight := ingredient.weight_per_item(size, kitchen)) is not None
    }
    return translate_count(grams, kitchen_weights, default_size=ingredient.default_item_size)


def region_tag(
    line: IngredientLine, ingredient: Ingredient, region: Region | None, kitchen: Region | None
) -> Region | None:
    """The region a count's size means, when that is not the kitchen's: "2 extra large (US) eggs"; else None.

    Only a count weighed with its recipe region's own weight is tagged: grams have no region, a count of
    unknown region has no weight, and a weight that holds everywhere is the same in the cook's kitchen.
    """
    if kitchen is None or region is None or region == kitchen or line.quantity is None:
        return None
    unit = _unit(line)
    if unit is None or unit.dimension is not Dimension.COUNT:
        return None
    return region if ingredient.regional_weight(line.item_size, region) is not None else None


def _unit(line: IngredientLine) -> Unit | None:
    """The line's unit, a bare number being a count; None for a free-text unit ("handfuls")."""
    bare = line.unit is None or not line.unit.strip()
    try:
        return get_unit('piece' if bare else line.unit)
    except UnknownUnitError:
        return None
