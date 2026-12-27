"""Quantity checks (#143): an amount far outside what recipes use, as a hint for the cook, never a correction.

Leavening, salt and yeast are judged as a share of the recipe's flour weight, the baker's percentage
bakers judge them by. Each range is kept here, keyed by the seeded ingredient's id, with its source;
a cook-created ingredient is not checked (a nut flour is not wheat, and the table cannot know). A line
is a hint only above twice its typical high, so a teaspoon written as a tablespoon (x3) is caught and
ordinary variation is not. Salt is judged only beside a leavening or yeast, in a dough or batter: flour
for dredging says nothing about a stew's salt. Too little is never a hint: whipped eggs, a pre-ferment
or self-rising flour make a small amount right.

Nothing here changes a value (rule 7). When the flour weight is unknown, nothing is checked and the
result says so, so that silence is never read as "looks fine".
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from recipeasy.domain.units import UNITS, Unit

__all__ = [
    'BAKING_POWDER',
    'BAKING_SODA',
    'FLOUR_IDS',
    'HINT_FACTOR',
    'NotCheckedReason',
    'QuantityCheck',
    'QuantityHint',
    'RANGES',
    'SALT',
    'SWAP_MARGIN',
    'Suggestion',
    'TypicalRange',
    'WeighedLine',
    'YEAST',
    'check_quantities',
]

BAKING_SODA = '33b406e9-619c-4cfd-8344-1da1fdb8a231'
BAKING_POWDER = '7d0b4883-eb0e-46f9-b29c-65b6dd10fd4b'
SALT = 'be21422c-776d-4669-9c6b-7eebef36f62b'
YEAST = '5050b32b-81b3-4a50-bb3b-e4fae162369b'  # active dry

# The seed's wheat and rye flours: all-purpose, bread, whole wheat, cake, self-rising, rye. Starches
# and oats are not flour here: a share of cornstarch says nothing about how much soda a batter needs.
FLOUR_IDS: frozenset[str] = frozenset(
    {
        '6739b077-67da-449a-8c97-5a0254029b13',
        'e3710840-4774-4b9f-adc0-640d6e334df5',
        '58a973c5-610b-4b4d-af6f-98bb585ab0a8',
        '71ebd429-28c7-464e-b8bc-46356e0dfd41',
        '32711eeb-2e01-4e51-ada1-df6347d73dd2',
        '5dc57c83-4634-488d-a54e-8c8124b04bd3',
    }
)

HINT_FACTOR = 2.0
"""A line is a hint above this many times its typical high."""

SWAP_MARGIN = 0.1
"""How far outside the typical range a swapped unit may land and still be asked about.

1 tbsp of soda in 250 g of flour, as 1 tsp, is 1.84 %: just above the 1.8 % top, and surely the slip.
"""

SUSPECT_FLOUR_SHARE = 0.5
"""At this share or more the flour amount is as likely wrong as the line, so the hint names both."""


@dataclass(frozen=True)
class TypicalRange:
    """What recipes usually use, as a share of the flour weight; `low` None is "up to `high`"."""

    low: float | None
    high: float
    source: str


# A US cup of all-purpose flour is 125 g (USDA) and a tsp of soda or baking powder 4.6 g (USDA), so
# 1/4 tsp per cup is 0.92 %, 1/2 tsp 1.84 % and 1 1/4 tsp 4.6 %.
RANGES: dict[str, TypicalRange] = {
    BAKING_SODA: TypicalRange(
        0.009,
        0.018,
        '¼–½ tsp per cup of flour: Shirley Corriher’s rule of ¼ tsp (Miami Herald, 2021), ½ tsp with buttermilk',
    ),
    BAKING_POWDER: TypicalRange(
        0.018,
        0.046,
        '½–1¼ tsp per cup of flour: King Arthur, “Substitute for self-rising flour” (½–1 tsp); '
        'Shirley Corriher (1–1¼ tsp)',
    ),
    SALT: TypicalRange(
        None,
        0.025,
        'Up to 2.5 % of the flour: King Arthur, “Baker’s percentage” (2 %); Wikipedia, “Baker percentage” (2 %); '
        'King Arthur’s professional brioche formula (2.5 %). Cakes and cookies use less',
    ),
    # Bread doughs use about 1-1.25 %; enriched doughs more. King Arthur's professional brioche is 7 % yeast,
    # which as fresh yeast is 2.9 % active dry (Red Star: a 0.6 oz cake of fresh yeast is one 1/4 oz packet of
    # dry, 2.4 : 1). That is the top here.
    YEAST: TypicalRange(
        None,
        0.03,
        'Up to 3 % of the flour: bread uses about 1–1.25 % (King Arthur, “Baker’s percentage”); '
        'King Arthur’s professional brioche uses 7 % yeast, about 2.9 % as active dry '
        '(Red Star: 0.6 oz fresh yeast = ¼ oz dry)',
    ),
}

_RAISING = frozenset({BAKING_SODA, BAKING_POWDER, YEAST})

# The spoon or cup a slip most likely meant: the next smaller measure of the same system. Only
# smaller, because only too much is a hint.
_SMALLER: dict[str, Unit] = {
    'us_tbsp': UNITS['us_tsp'],
    'us_cup': UNITS['us_tbsp'],
    'il_tbsp': UNITS['il_tsp'],
    'il_cup': UNITS['il_tbsp'],
}

NotCheckedReason = Literal['no_flour', 'flour_weight_unknown']


@dataclass(frozen=True)
class WeighedLine:
    """A recipe line with its weight worked out by the caller; `grams` None when it can't be without guessing."""

    key: str
    ingredient_id: str
    grams: float | None
    quantity: float | None = None
    unit: Unit | None = None


@dataclass(frozen=True)
class Suggestion:
    """The same number in the next smaller unit, which lands inside the typical range: a question, not a fix."""

    quantity: float
    unit: str
    share: float


@dataclass(frozen=True)
class QuantityHint:
    """A line whose amount is far above what recipes use. `keys` names the line, and the flour lines too
    when the share is so large the flour may be what is wrong."""

    keys: list[str]
    ingredient_id: str
    share: float
    typical_low: float | None
    typical_high: float
    source: str
    suggestion: Suggestion | None


@dataclass(frozen=True)
class QuantityCheck:
    """The hints, the flour weight they were judged against, which lines were checked, and why none were."""

    flour_g: float | None
    checked: list[str]
    not_checked_reason: NotCheckedReason | None
    hints: list[QuantityHint]
    # Lines of a checked ingredient with an amount but no known weight (a free-text unit, no density), judged
    # against a known flour weight: the review says they were not checked rather than nothing.
    unweighed: list[str] = field(default_factory=list[str])


def check_quantities(lines: Sequence[WeighedLine]) -> QuantityCheck:
    """Check each line of a checked ingredient against the recipe's flour weight; never changes a line."""
    # Salt is judged only in a dough or batter, which the table knows by its leavening or yeast: flour for
    # dredging or thickening says nothing about how much salt a stew takes.
    baking = any(line.ingredient_id in _RAISING for line in lines)
    to_check = [line for line in lines if line.ingredient_id in RANGES and (baking or line.ingredient_id != SALT)]
    flour = [line for line in lines if line.ingredient_id in FLOUR_IDS]
    if not to_check:
        return QuantityCheck(flour_g=None, checked=[], not_checked_reason=None, hints=[])
    # One flour line of unknown weight makes the total unknown: a partial total would overstate every share.
    if any(line.grams is None for line in flour):
        return QuantityCheck(flour_g=None, checked=[], not_checked_reason='flour_weight_unknown', hints=[])
    flour_g = sum(line.grams for line in flour if line.grams is not None)
    if not math.isfinite(flour_g):
        return QuantityCheck(flour_g=None, checked=[], not_checked_reason='flour_weight_unknown', hints=[])
    if flour_g <= 0:
        return QuantityCheck(flour_g=None, checked=[], not_checked_reason='no_flour', hints=[])

    checked: list[str] = []
    hints: list[QuantityHint] = []
    unweighed: list[str] = []
    for line in to_check:
        if line.grams is None:
            unweighed.append(line.key)
            continue
        checked.append(line.key)
        typical = RANGES[line.ingredient_id]
        share = line.grams / flour_g
        if share <= HINT_FACTOR * typical.high:
            continue
        if share >= SUSPECT_FLOUR_SHARE:
            keys, suggestion = [line.key, *(f.key for f in flour)], None
        else:
            keys, suggestion = [line.key], _suggestion(line, share, typical)
        hints.append(
            QuantityHint(
                keys=keys,
                ingredient_id=line.ingredient_id,
                share=share,
                typical_low=typical.low,
                typical_high=typical.high,
                source=typical.source,
                suggestion=suggestion,
            )
        )
    return QuantityCheck(flour_g=flour_g, checked=checked, not_checked_reason=None, hints=hints, unweighed=unweighed)


def _suggestion(line: WeighedLine, share: float, typical: TypicalRange) -> Suggestion | None:
    """The next smaller unit, if the same number in it lands inside the typical range (with the margin)."""
    if line.unit is None or line.quantity is None or line.unit.name not in _SMALLER:
        return None
    smaller = _SMALLER[line.unit.name]
    swapped = share * smaller.factor / line.unit.factor
    low = 0.0 if typical.low is None else typical.low * (1 - SWAP_MARGIN)
    if not low <= swapped <= typical.high * (1 + SWAP_MARGIN):
        return None
    return Suggestion(quantity=line.quantity, unit=smaller.name, share=swapped)
