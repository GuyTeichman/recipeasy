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

Ingredient lines (`display_line`) are shown from `quantity`, `unit` and `scaled_by`, never from the
typed `quantity_text`, which is stale once a line is scaled. The text is read only for a range's
low end ("2-3": `quantity` holds the high end, 3), which is scaled by `scaled_by` here:

- Each end is converted and rounded on its own by the rules above: "1-2 eggs" x 1.5 -> "1½–3 eggs".
- Both ends are shown in one unit, the one the high end's rounding picks, so the range reads as a
  range: 900-1200 g -> "0.9–1.2 kg", not "900 g–1.2 kg". The low end is rounded in that unit (to
  0.01 kg or l, "<0.01" if smaller). Only metric units are re-chosen by size, so only they need it.
- The label follows the high end ("½–1 cup", "1–2 cups"); if both ends round to the same amount,
  one amount is shown ("1 egg", not "1–1 egg").
- A range the text has but that cannot be read is shown by its high end, the most you'll need;
  scaling flags it for review.
- A bare count ("3 lemons", no unit) is shown as a number alone ("4½"); the ingredient name
  supplies the noun. Converted to grams it gets its unit ("300 g").
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from fractions import Fraction

from recipeasy.domain.ranges import range_low_end
from recipeasy.domain.recipe import IngredientLine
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

__all__ = ['DisplayNote', 'DisplayPreference', 'DisplayQuantity', 'DisplayRange', 'display_line', 'display_quantity']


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


@dataclass(frozen=True)
class DisplayRange:
    """A typed range ("2-3 eggs") as shown: each end rounded, both in one unit, and the formatted text."""

    low: DisplayQuantity
    high: DisplayQuantity
    text: str  # "4–6 eggs"; one amount when both ends round the same
    note: DisplayNote | None = None  # set when the preference could not be honoured (for both ends)


_KILOGRAM = get_unit('kg')
_PIECE = get_unit('piece')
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
    return _format(*_convert(quantity, preference, density, weight_per_item))


def display_line(
    line: IngredientLine,
    preference: DisplayPreference,
    *,
    density: float | None = None,
    weight_per_item: float | None = None,
) -> DisplayQuantity | DisplayRange | None:
    """Show a line's current amount, scaled ranges included; None for an unmeasured line ("to taste").

    A line that is not a range is shown exactly as `display_quantity` shows its quantity. A unit
    the unit table does not know ("cans") raises UnknownUnitError: scaling never changes such a
    line, so its typed text is still current.
    """
    if line.quantity is None:
        return None
    bare = line.unit is None or not line.unit.strip()
    unit = _PIECE if bare else get_unit(line.unit)
    high = _format(*_convert(Quantity(line.quantity, unit), preference, density, weight_per_item))
    low_typed = range_low_end(line.quantity_text)
    if low_typed is None or math.isnan(low_typed):
        return _unlabelled(high) if bare else high
    low_quantity, note = _convert(Quantity(low_typed * line.scaled_by, unit), preference, density, weight_per_item)
    low = _format(low_quantity, note, large=high.unit in (_KILOGRAM, _LITRE))
    if bare:
        low, high = _unlabelled(low), _unlabelled(high)
    # Numbers never contain a space, so the first word of a text is its number ("<⅛", "0.9", "1½").
    low_number, high_number = low.text.split(' ', 1)[0], high.text.split(' ', 1)[0]
    text = high.text if low_number == high_number else f'{low_number}\u2013{high.text}'
    return DisplayRange(low=low, high=high, text=text, note=high.note)


def _unlabelled(shown: DisplayQuantity) -> DisplayQuantity:
    """A bare count without the placeholder 'piece' label; converted amounts keep their unit."""
    if shown.unit != _PIECE:
        return shown
    return replace(shown, text=shown.text.split(' ', 1)[0])


def _convert(
    quantity: Quantity, preference: DisplayPreference, density: float | None, weight_per_item: float | None
) -> tuple[Quantity, DisplayNote | None]:
    """The quantity in the preferred unit, or as entered with a note saying why it could not be."""
    if not (math.isfinite(quantity.amount) and quantity.amount >= 0):
        raise ValueError(f'amount must be finite and not negative, got {quantity.amount!r}')
    target = _preferred_unit(quantity.unit.dimension, preference)
    if target is None:
        return quantity, None
    try:
        return convert(quantity, target, density=density, weight_per_item=weight_per_item), None
    except MissingDensityError:
        return quantity, DisplayNote.MISSING_DENSITY
    except MissingWeightPerItemError:
        return quantity, DisplayNote.MISSING_WEIGHT_PER_ITEM


def _preferred_unit(dimension: Dimension, preference: DisplayPreference) -> Unit | None:
    """The unit to convert to, or None to keep the quantity's own unit."""
    match preference:
        case DisplayPreference.METRIC_WEIGHT:
            return GRAM
        case DisplayPreference.METRIC_VOLUME:
            return None if dimension is Dimension.COUNT else MILLILITRE
        case DisplayPreference.AS_ENTERED:
            return None


def _format(quantity: Quantity, note: DisplayNote | None = None, *, large: bool | None = None) -> DisplayQuantity:
    # `large` forces a metric quantity into kg/l (True) or g/ml (False); None chooses by size.
    unit = quantity.unit
    if unit.dimension is not Dimension.COUNT and unit.name not in _FRACTIONS_BY_UNIT:
        return _format_metric(quantity, note, large)
    return _format_fraction(quantity, _FRACTIONS_BY_UNIT.get(unit.name, _HALVES), note)


def _round_half_up(value: float, step: str) -> Decimal:
    """Round to a multiple of `step`, ties away from zero; Decimal avoids 2.25 -> 2.0 float surprises."""
    step_d = Decimal(step)
    return (Decimal(repr(value)) / step_d).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step_d


def _format_metric(quantity: Quantity, note: DisplayNote | None, large: bool | None = None) -> DisplayQuantity:
    # Metric units (g, kg, ml, l): re-chosen by size from the base amount (rules 1, 2, 8).
    is_mass = quantity.unit.dimension is Dimension.MASS
    small_unit, large_unit = (GRAM, _KILOGRAM) if is_mass else (MILLILITRE, _LITRE)
    base = quantity.amount * quantity.unit.factor
    step = '1' if base >= 10 else '0.5' if base >= 1 else '0.1'
    rounded = _round_half_up(base, step)
    if large is None:
        large = rounded >= 1000
    if large:
        in_large = _round_half_up(base / large_unit.factor, '0.01')
        if in_large == 0 and base > 0:
            return _make(0.01, large_unit, _decimal_text, note, less_than=True)
        return _make(float(in_large), large_unit, _decimal_text, note)
    if rounded == 0 and base > 0:
        return _make(0.1, small_unit, _decimal_text, note, less_than=True)
    return _make(float(rounded), small_unit, _decimal_text, note)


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
