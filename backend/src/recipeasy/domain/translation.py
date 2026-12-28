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
behind is never shown (AGENTS.md rule 7).

A shopping-list total (#66) sums the eggs of several recipes and regions, and may land between whole
eggs; forcing it to one would hide up to half an egg. So a total (`translate_total`) is a whole count by
the rule above if one fits; else the nearest half by the same rule ("1½ medium"); else, where even a
half is more than 5 % off, one decimal ("1.8 large"), the default size first, at any error. Its grams are
always shown beside it, so no amount is lost.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass

from recipeasy.domain.catalogue import Ingredient, ItemSize, Region
from recipeasy.domain.display import number_text
from recipeasy.domain.ranges import scaled_low_end
from recipeasy.domain.recipe import IngredientLine
from recipeasy.domain.units import Dimension, Unit, UnknownUnitError, get_unit

__all__ = [
    'TOLERANCE',
    'Translation',
    'count_text',
    'kitchen_weights',
    'region_tag',
    'translate_count',
    'translate_line',
    'translate_total',
]

# Decision H on #67: within 5 %, the translated eggs are as close as two eggs of one nominal size.
TOLERANCE = 0.05
# Float slack, so an error of exactly the tolerance (114 g for 120 g: 6/120) counts as within it.
_EPSILON = 1e-9
# A tie between two sizes goes to the smaller; an unsized weight (each) comes last, as it names no size.
_SIZE_ORDER = (ItemSize.S, ItemSize.M, ItemSize.L, ItemSize.XL, ItemSize.EACH)


@dataclass(frozen=True)
class Translation:
    """A line in the cook's own items: `count` items of `size`, which weigh `weight_g`; `count` is a whole number
    of items for a line, and a multiple of 1 / `per_item` (a half, a tenth) for a total."""

    count: float
    size: ItemSize
    weight_g: float
    per_item: int = 1


def translate_count(
    grams: float,
    kitchen_weights: Mapping[ItemSize, float],
    *,
    tolerance: float = TOLERANCE,
    default_size: ItemSize | None = ItemSize.L,
    per_item: int = 1,
) -> Translation | None:
    """The count of the kitchen's items closest to `grams` (the default size first), or None if none fits.

    The count is whole, or with `per_item` a multiple of its fraction of an item (2: halves, 10: tenths).
    """
    if not (math.isfinite(grams) and grams > 0):
        return None
    candidates: list[tuple[float, Translation]] = []
    for size, weight in kitchen_weights.items():
        exact = grams / weight * per_item
        if exact < 0.5 or exact == math.inf:
            continue
        steps = math.floor(exact + 0.5)  # half up: 2.5 eggs is 3
        # A count by division, not steps x 0.1, so a tenth reads exactly (0.3, never 0.30000000000000004).
        count = steps / per_item if per_item != 1 else steps
        error = abs(count * weight - grams) / grams
        if error <= tolerance + _EPSILON:
            candidates.append((error, Translation(count, size, count * weight, per_item)))
    if not candidates:
        return None
    for _, translation in candidates:
        if translation.size == default_size:
            return translation
    return min(candidates, key=lambda c: (c[0], _SIZE_ORDER.index(c[1].size)))[1]


def translate_total(
    grams: float, kitchen_weights: Mapping[ItemSize, float], *, default_size: ItemSize | None = ItemSize.L
) -> Translation | None:
    """A summed total in the kitchen's items: a whole count if one fits, else a half, else a tenth at any error.

    None only when even a tenth of an item is too much (2 g of egg), or the kitchen has no weights.
    """
    # Past a half, a tenth of an egg is shown whatever its error: the grams beside it are what counts.
    for per_item, tolerance in ((1, TOLERANCE), (2, TOLERANCE), (10, math.inf)):
        found = translate_count(
            grams, kitchen_weights, tolerance=tolerance, default_size=default_size, per_item=per_item
        )
        if found is not None:
            return found
    return None


def count_text(count: float) -> str:
    """A translated count as read: '3', '1½', '½', else one decimal ('1.8')."""
    if float(count).is_integer():
        return number_text(count)
    if float(count * 2).is_integer():
        whole = int(count)
        return f'{whole}\u00bd' if whole else '\u00bd'
    return f'{count:.1f}'


def kitchen_weights(ingredient: Ingredient, kitchen: Region) -> dict[ItemSize, float]:
    """The weight of each size of `ingredient` the kitchen has one for: its region's own, else one for everywhere."""
    return {size: weight for size in ItemSize if (weight := ingredient.weight_per_item(size, kitchen)) is not None}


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
    return translate_count(grams, kitchen_weights(ingredient, kitchen), default_size=ingredient.default_item_size)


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
    unit = line.unit
    try:
        return get_unit(unit if unit is not None and unit.strip() else 'piece')  # a bare number is a count
    except UnknownUnitError:
        return None
