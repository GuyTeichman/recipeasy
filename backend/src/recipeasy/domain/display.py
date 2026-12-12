"""Quantity display: turn a stored quantity into what a cook should read, per display preference.

Preferences (the caller passes one in; storing it per user is not this module's job):

- AS_ENTERED: keep the unit's system. Never converts cups to grams or ounces to millilitres.
- METRIC_WEIGHT: mass and volume in g/kg; volume needs the ingredient's density, counted items
  its weight per item.
- METRIC_VOLUME: mass and volume in ml/l; mass needs the density. Counted items stay counts,
  because a volume of eggs is not something anyone measures.

If the conversion a preference asks for is impossible (no density, no weight per item), the
quantity is shown as entered and `note` says why. It is never guessed (CLAUDE.md rule 7).

Rounding rules (rounding is half-up, not half-to-even, so 2.25 g shows as 2.5 g):

1. Metric mass and volume are rounded in g or ml, by size:
   - 10 and above: whole numbers. Kitchen scales read 1 g; jugs are coarser than 1 ml.
   - 1 to 10: nearest 0.5. Here (salt, yeast, baking powder) half a gram is 5 % or more.
   - below 1: nearest 0.1, what a pocket scale reads (saffron, xanthan gum).
2. If that gives 1000 or more, it is shown in kg or l instead, to 0.01 (10 g or 10 ml, at most
   1 %), trailing zeros dropped: 1250 g -> "1.25 kg". Metric units are always re-chosen this way,
   even as entered (0.25 kg -> "250 g"): g vs kg is presentation, not a change of system.
3. Spoons (tsp, tbsp) snap to the nearest of ⅛ ¼ ½ ¾, the sizes in a measuring-spoon set.
   There is no ⅓ spoon, so 0.33 tbsp shows as ¼ tbsp.
4. Cups (US and UK) snap to the nearest of ⅛ ¼ ⅓ ½ ⅔ ¾: measuring cups plus the common
   two-thirds and three-quarters.
5. Other imperial units (oz, lb, fl oz, pints) snap to the nearest quarter: ¼ ½ ¾.
6. Counted items (eggs, cloves, pieces) are whole or ½.
7. Fractions are Unicode vulgar fractions, joined to the whole part: "1½ cups". A tie between two
   fractions goes to the larger one.
8. A nonzero amount is never shown as zero. If it rounds to 0, it shows as "less than the
   smallest step" ("<0.1 g", "<⅛ tsp", "<½ egg") with `less_than` set and `amount` that step.
   Zero itself shows as "0 g".

Labels: metric and abbreviated units (g, kg, ml, l, tsp, tbsp, oz, lb, fl oz) never pluralise;
word units (cup, pint, egg, clove, piece) take an "s" above 1 ("½ cup", "1 cup", "1½ cups").
Unqualified US units are shown without "US"; UK ones are labelled "UK".
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from fractions import Fraction

from recipeasy.domain.units import (
    GRAM,
    MILLILITRE,
    Dimension,
    MissingDensityError,
    MissingWeightPerItemError,
    Quantity,
    Unit,
    convert,
    get_unit,
)

__all__ = ['DisplayNote', 'DisplayPreference', 'DisplayQuantity', 'display_quantity']


class DisplayPreference(StrEnum):
    """How a user wants quantities shown."""

    AS_ENTERED = 'as_entered'
    METRIC_WEIGHT = 'metric_weight'
    METRIC_VOLUME = 'metric_volume'


class DisplayNote(StrEnum):
    """Why a quantity is shown as entered instead of in the preferred units."""

    MISSING_DENSITY = 'missing_density'
    MISSING_WEIGHT_PER_ITEM = 'missing_weight_per_item'


@dataclass(frozen=True)
class DisplayQuantity:
    """What to show: the rounded amount, its unit, and the formatted text."""

    amount: float  # the value shown; the smallest step when `less_than` is set
    unit: Unit
    text: str
    less_than: bool = False  # a nonzero amount below the smallest step, shown as "<step"
    note: DisplayNote | None = None  # set when the preference could not be honoured


_KILOGRAM = get_unit('kg')
_LITRE = get_unit('l')

# (singular, plural) display labels by canonical unit name.
_LABELS: dict[str, tuple[str, str]] = {
    'g': ('g', 'g'),
    'kg': ('kg', 'kg'),
    'lb': ('lb', 'lb'),
    'oz': ('oz', 'oz'),
    'ml': ('ml', 'ml'),
    'l': ('l', 'l'),
    'us_tsp': ('tsp', 'tsp'),
    'us_tbsp': ('tbsp', 'tbsp'),
    'us_fl_oz': ('fl oz', 'fl oz'),
    'us_cup': ('cup', 'cups'),
    'us_pint': ('pint', 'pints'),
    'uk_fl_oz': ('UK fl oz', 'UK fl oz'),
    'uk_cup': ('UK cup', 'UK cups'),
    'uk_pint': ('UK pint', 'UK pints'),
    'piece': ('piece', 'pieces'),
    'clove': ('clove', 'cloves'),
    'egg': ('egg', 'eggs'),
}

_SPOON_FRACTIONS = (Fraction(1, 8), Fraction(1, 4), Fraction(1, 2), Fraction(3, 4))
_CUP_FRACTIONS = (Fraction(1, 8), Fraction(1, 4), Fraction(1, 3), Fraction(1, 2), Fraction(2, 3), Fraction(3, 4))
_QUARTERS = (Fraction(1, 4), Fraction(1, 2), Fraction(3, 4))
_HALVES = (Fraction(1, 2),)

_FRACTIONS_BY_UNIT: dict[str, tuple[Fraction, ...]] = {
    'us_tsp': _SPOON_FRACTIONS,
    'us_tbsp': _SPOON_FRACTIONS,
    'us_cup': _CUP_FRACTIONS,
    'uk_cup': _CUP_FRACTIONS,
    'oz': _QUARTERS,
    'lb': _QUARTERS,
    'us_fl_oz': _QUARTERS,
    'uk_fl_oz': _QUARTERS,
    'us_pint': _QUARTERS,
    'uk_pint': _QUARTERS,
}

_VULGAR = {
    Fraction(1, 8): '⅛',
    Fraction(1, 4): '¼',
    Fraction(1, 3): '⅓',
    Fraction(1, 2): '½',
    Fraction(2, 3): '⅔',
    Fraction(3, 4): '¾',
}


def display_quantity(
    quantity: Quantity,
    preference: DisplayPreference,
    *,
    density: float | None = None,
    weight_per_item: float | None = None,
) -> DisplayQuantity:
    """Convert `quantity` to the preferred units where possible, then round and format it.

    `density` and `weight_per_item` must be positive when given: invalid values raise ValueError,
    they are not treated as missing, so bad stored data fails loudly instead of showing a note.
    """
    if not (math.isfinite(quantity.amount) and quantity.amount >= 0):
        raise ValueError(f'amount must be finite and not negative, got {quantity.amount!r}')
    dimension = quantity.unit.dimension
    target = _preferred_unit(dimension, preference)
    if target is None:
        return _format(quantity)
    try:
        converted = convert(quantity, target, density=density, weight_per_item=weight_per_item)
    except MissingDensityError:
        return _format(quantity, DisplayNote.MISSING_DENSITY)
    except MissingWeightPerItemError:
        return _format(quantity, DisplayNote.MISSING_WEIGHT_PER_ITEM)
    return _format(converted)


def _preferred_unit(dimension: Dimension, preference: DisplayPreference) -> Unit | None:
    """The unit to convert to, or None to keep the quantity's own unit."""
    match preference:
        case DisplayPreference.METRIC_WEIGHT:
            return GRAM
        case DisplayPreference.METRIC_VOLUME:
            return None if dimension is Dimension.COUNT else MILLILITRE
        case DisplayPreference.AS_ENTERED:
            return None


def _format(quantity: Quantity, note: DisplayNote | None = None) -> DisplayQuantity:
    unit = quantity.unit
    if unit.dimension is not Dimension.COUNT and unit.name not in _FRACTIONS_BY_UNIT:
        return _format_metric(quantity, note)
    return _format_fraction(quantity, _FRACTIONS_BY_UNIT.get(unit.name, _HALVES), note)


def _round_half_up(value: float, step: str) -> Decimal:
    """Round to a multiple of `step`, ties away from zero; Decimal avoids 2.25 -> 2.0 float surprises."""
    step_d = Decimal(step)
    return (Decimal(repr(value)) / step_d).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step_d


def _format_metric(quantity: Quantity, note: DisplayNote | None) -> DisplayQuantity:
    # Metric units (g, kg, ml, l): re-chosen by size from the base amount (rules 1, 2, 8).
    is_mass = quantity.unit.dimension is Dimension.MASS
    small, large = (GRAM, _KILOGRAM) if is_mass else (MILLILITRE, _LITRE)
    base = quantity.amount * quantity.unit.factor
    step = '1' if base >= 10 else '0.5' if base >= 1 else '0.1'
    rounded = _round_half_up(base, step)
    if rounded >= 1000:
        return _make(float(_round_half_up(base / large.factor, '0.01')), large, _decimal_text, note)
    if rounded == 0 and base > 0:
        return _make(0.1, small, _decimal_text, note, less_than=True)
    return _make(float(rounded), small, _decimal_text, note)


def _format_fraction(quantity: Quantity, fractions: tuple[Fraction, ...], note: DisplayNote | None) -> DisplayQuantity:
    # Units measured in kitchen fractions (rules 3-8).
    amount = quantity.amount
    whole = math.floor(amount)
    part = amount - whole
    # Nearest candidate; on a tie the larger wins (max of the negated distance, then the value).
    candidates = (Fraction(0), *fractions, Fraction(1))
    best = max(candidates, key=lambda c: (-abs(float(c) - part), c))
    snapped = whole + best
    if snapped == 0 and amount > 0:
        return _make(float(fractions[0]), quantity.unit, _fraction_text, note, less_than=True)
    return _make(float(snapped), quantity.unit, _fraction_text, note, value=snapped)


def _make(
    amount: float,
    unit: Unit,
    to_text: Callable[[float | Fraction], str],
    note: DisplayNote | None,
    *,
    less_than: bool = False,
    value: Fraction | None = None,
) -> DisplayQuantity:
    # `value` is the exact fraction when there is one, so ⅓ is not formatted from 0.333...
    number = to_text(amount if value is None else value)
    singular, plural = _LABELS.get(unit.name, (unit.name, unit.name))
    label = plural if amount > 1 or amount == 0 else singular
    text = f'{"<" if less_than else ""}{number} {label}'
    return DisplayQuantity(amount=amount, unit=unit, text=text, less_than=less_than, note=note)


def _decimal_text(amount: float | Fraction) -> str:
    """'125', '2.5', '1.25': no trailing zeros, no exponent."""
    return f'{amount:.2f}'.rstrip('0').rstrip('.')


def _fraction_text(value: float | Fraction) -> str:
    """'2', '½', '1⅓' from an exact whole-plus-fraction value."""
    value = Fraction(value)
    whole = math.floor(value)
    part = value - whole
    if part == 0:
        return str(whole)
    return f'{whole or ""}{_VULGAR[part]}'
