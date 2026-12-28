"""Quantity display: turn a stored quantity into what a cook should read, per display preference.

Preferences (the caller passes one in; storing it per user is not this module's job):

- AS_ENTERED: keep the unit's system. Never converts cups to grams or ounces to millilitres.
- METRIC_WEIGHT: mass and volume in g/kg; volume needs the ingredient's density, counted items
  its weight per item.
- METRIC_VOLUME: mass and volume in ml/l; mass needs the density. Counted items stay counts,
  because a volume of eggs is not something anyone measures.
- IMPERIAL: only `display_measured`'s, the baker's rule in ounces, pounds, US cups, fl oz and spoons (ounces
  to 0.1; cups on ¼ ⅓ ½ ⅔ ¾ within `CUP_TOLERANCE`). To `display_line` it is as entered.

If the conversion a preference asks for is impossible (no density, no weight per item), the
quantity is shown as entered and `note` says why. It is never guessed (AGENTS.md rule 7).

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
   two-thirds and three-quarters. Quarts and gallons use the same grid: a quarter quart is a whole
   cup, too coarse a step (⅓ quart would show as ¼, 25 % low).
5. Other imperial units (oz, lb, fl oz, pints) snap to the nearest quarter: ¼ ½ ¾. Under a pound, only exact
   quarters stay in pounds; any other weight is in ounces: 0.125 lb is "2 oz", where "¼ lb" would be twice as much.
6. Counted items (eggs, cloves, pieces, sticks) are whole or ½.
7. Fractions are Unicode vulgar fractions, joined to the whole part: "1½ cups". A tie between two
   fractions goes to the larger one.
8. A nonzero amount is never shown as zero. If it rounds to 0, it shows as "less than the
   smallest step" ("<0.1 g", "<⅛ tsp", "<½ egg") with `less_than` set and `amount` that step.
   Zero itself shows as "0 g".
9. From 1e15 up, which no kitchen has but saving accepts, a number is shown with an exponent and not rounded:
   "1e+305 kg". If converting it gives more than a float holds, it is shown as entered, with no note.

Labels: metric and abbreviated units (mg, g, kg, ml, cl, dl, l, tsp, tbsp, oz, lb, fl oz) never pluralise;
word units (cup, pint, quart, gallon, egg, clove, piece, stick) take an "s" above 1 ("½ cup", "1 cup", "1½ cups").
Unqualified US units are shown without "US"; UK ones are labelled "UK".

Ingredient lines (`display_line`) are shown from `quantity`, `unit` and `scaled_by`, never from the
typed `quantity_text`, which is stale once a line is scaled. The text is read only for a range's
low end ("2-3": `quantity` holds the high end, 3), which is scaled by `scaled_by` here. The text
must be the typed form of `quantity` and `unit` (see `ranges`): its numbers are read in `unit`.

- Each end is converted and rounded on its own by the rules above: "1-2 eggs" x 1.5 -> "1½–3 eggs".
- Both ends are shown in one unit, the one the high end's rounding picks, so the range reads as a
  range: 900-1200 g -> "0.9–1.2 kg", not "900 g–1.2 kg". The low end is rounded in that unit, to
  0.01 kg or l. If that would show it as "<0.01", it keeps its own unit instead, since "<0.01–1 kg"
  hides the amount: 1-1000 g -> "1 g–1 kg". Only metric units are re-chosen by size, so only they
  need this.
- The label follows the high end ("½–1 cup", "1–2 cups"). If both ends show the same amount, one
  amount is shown ("1 egg", not "1–1 egg"; "⅛ tsp", not "<⅛–⅛ tsp").
- A range that cannot be read ("about 1-2 cups"), or whose low end is above its high end ("3-2"),
  is shown by its high end, the most you'll need, with note UNREADABLE_RANGE so the missing low
  end is never silent; scaling flags the same lines. That note takes the place of a conversion
  note: an unconverted amount is visible from its unit, a dropped low end is not.
- "1-1/2" is the US way of writing one and a half, not the range 1 to ½.
- A bare count ("3 lemons", no unit) is shown as a number alone ("4½"); the ingredient name
  supplies the noun. Converted to grams it gets its unit ("300 g"). So does a count whose unit is
  `piece`, or the name's own noun ("2 eggs" of Egg, which would otherwise read "2 eggs Egg"), once
  `name_follows_count` strips its unit's word (#124); the name is then inflected for the count.
- An amount typed in two units ("1 lb 2 oz", 1.125 lb) is shown as typed when shown as entered: "1/2 cup 2 tbsp".
  Scaled it is in both units, "2 lb 4 oz", never "1¼ lb", the larger one whole. The smaller is rounded as its unit
  is where that is finer than a cook measures (ounces, grams); a volume in cups or spoons must be exact, and under 16
  of the smaller, or it is shown as if typed in the larger alone: "1/3 cup 1 tbsp" x 3 is "1 cup 3 tbsp", but x 2
  (12⅔ tbsp) "¾ cup".
- A sub-recipe multiple (unit "x", any other spelling of it, or a bare number on a sub-recipe line)
  is shown as times the batch, "3×", to 0.01 with trailing zeros
  dropped ("2.5×", "0.75×", "<0.01×"), and never converted: a batch is not a count, so 0.75× must
  not round to 1.
- A unit the table does not know ("cans", "sprigs", or a sub-recipe's own yield unit, "6 cookies" of
  24 cookies) is shown only once scaling has scaled it: "2 cans" x 2 -> "4 cans", "2-3 sprigs" x 1.5
  -> "3–4½ sprigs". The number is rounded as a count (whole or ½), like any amount a cook counts out,
  never converted, and the unit kept as typed. Unscaled, such a line raises UnknownUnitError: its
  typed text is still current, so show that, followed by its unit (`typed_amount`), unless the text already
  ends in the unit's word: "2 sprigs" typed with the unit "sprigs" reads "2 sprigs", not "2 sprigs sprigs"
  (#148), its case and number folded ("1 sprig" of a "sprigs" line).
- Count first (`display_count_first`): an ingredient bought by the piece (eggs) reads better as a count,
  so under metric weight a line of it entered as a count shows the count as entered with its grams beside
  it, "3 large eggs (150 g)". The count is rounded as a count (whole or ½), the grams as any weight, both
  from the same (scaled) quantity, so a fractional count may read "4" beside the 195 g of 3.9 eggs (scaling
  flags it). A line typed in grams or a volume, or whose weight per item is unknown,
  is not shown count first: the caller shows it as `display_line` does.
- As a baker measures (`display_measured`, #169): the default display, metric weight, shows each line as its
  ingredient is measured: weighed in grams, poured in millilitres (a weight with no density stays in grams), or
  counted (eggs, `display_count_first`). A weight or volume under 15 ml (`SMALL_BELOW_ML`), or 1 tbsp of
  exactly that, is shown as the nearest US spoon, ⅛ tsp to 1 tbsp on the spoon grid of rule 3, with its real grams
  beside it ("¾ tsp (3 g)"), if that spoon is within `SPOON_TOLERANCE` (20 %) of the real amount; else as grams
  alone. 20 % is the widest gap in the grid from ½ tsp up (⅝ tsp is 20 % from ½ and from ¾), so only amounts under
  ½ tsp, where spoon sizes double, can miss one.
  With no density a small volume stays as typed, with the missing-density note: its grams are unknown.
- Servings are whole people, so each end is rounded *down* (``display_servings``), and shown as
  what follows "Serves": 12.5 servings is "12", never 13, since the batch does not make the
  thirteenth. A value within float error of a whole number is that number (6 x 5/6 is 5, not 4).
  Equal ends show one number ("5"). A low end under one with a high end of one or more shows only
  the high end ("up to 1"); both under one is "less than 1", never "0".
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from fractions import Fraction

from recipeasy.domain.catalogue import MeasuredAs, UnknownWeight
from recipeasy.domain.inflection import fold_unit
from recipeasy.domain.ranges import compound_amount, form_amount_text, plain_number, scaled_low_end
from recipeasy.domain.recipe import IngredientLine, asks_for_multiple, is_multiple_unit
from recipeasy.domain.units import (
    GRAM,
    MILLILITRE,
    Dimension,
    MissingDensityError,
    MissingWeightPerItemError,
    Quantity,
    Unit,
    UnknownUnitError,
    convert,
    get_unit,
)

__all__ = [
    'CountFirst',
    'DisplayNote',
    'DisplayPreference',
    'DisplayQuantity',
    'DisplayRange',
    'Measured',
    'SMALL_BELOW_ML',
    'SPOON_TOLERANCE',
    'CUP_TOLERANCE',
    'display_count_first',
    'display_free_text',
    'display_line',
    'display_measured',
    'display_multiple',
    'display_quantity',
    'display_servings',
    'entered_amount',
    'name_follows_count',
    'number_text',
    'typed_amount',
    'whole_servings',
]


class DisplayPreference(StrEnum):
    """How a user wants quantities shown."""

    AS_ENTERED = 'as_entered'
    METRIC_WEIGHT = 'metric_weight'
    METRIC_VOLUME = 'metric_volume'
    # As a baker measures (`display_measured`), in ounces, pounds, US cups and spoons. Shown as "Imperial"; metric
    # weight, the same rule in grams and millilitres, is shown as "Metric". To `display_line` it is as entered.
    IMPERIAL = 'imperial'


class DisplayNote(StrEnum):
    """Why a quantity is not shown as asked: as entered instead of in the preferred units, or without its range."""

    MISSING_DENSITY = 'missing_density'
    MISSING_WEIGHT_PER_ITEM = 'missing_weight_per_item'
    REGION_UNKNOWN = 'region_unknown'  # the weight per item depends on the recipe's region, which is unknown
    UNREADABLE_RANGE = 'unreadable_range'  # only the high end is shown: the low end is unreadable or above it


@dataclass(frozen=True)
class DisplayQuantity:
    """What to show: the rounded amount, its unit, and the formatted text."""

    amount: float  # the value shown; the smallest step when `less_than` is set
    unit: Unit
    text: str
    # `text` without its unit's label: "<⅛", "1½", "0.9", "3×"; all of it for an amount in two units ("1 lb 2 oz").
    # A range joins it to its other end and a count the name follows shows it alone, so neither reads it back out
    # of `text`. Not compared: `text` says it already.
    number: str = field(compare=False)
    less_than: bool = False  # a nonzero amount below the smallest step, shown as "<step"
    note: DisplayNote | None = None  # set when the preference could not be honoured


@dataclass(frozen=True)
class DisplayRange:
    """A typed range ("2-3 eggs") as shown: each end rounded, both in one unit, and the formatted text."""

    low: DisplayQuantity
    high: DisplayQuantity
    text: str  # "4–6 eggs"; one amount when both ends round the same
    number: str = field(compare=False)  # `text` without the high end's label: "4–6"
    note: DisplayNote | None = None  # set when the preference could not be honoured (for both ends)


@dataclass(frozen=True)
class CountFirst:
    """A counted line shown count first: the count as entered and what it weighs, for "3 large eggs (150 g)"."""

    count: DisplayQuantity | DisplayRange  # as entered: "3", "4½ eggs", "2–3 eggs"
    weight: DisplayQuantity | DisplayRange  # in grams, rounded as any weight: "150 g", "100–150 g"


@dataclass(frozen=True)
class Measured:
    """A line as a baker measures it (`display_measured`): what to show, and the grams beside a spoon."""

    shown: DisplayQuantity | DisplayRange  # "¾ tsp", "250 ml", "287 g", or as typed with a note
    weight: DisplayQuantity | DisplayRange | None = None  # the real grams beside a spoon: "3 g"; None otherwise
    small: bool = False  # under 15 ml, or 1 tbsp of it, whether or not a spoon fits


SMALL_BELOW_ML = 15.0
"""A volume under this is a small amount, shown in spoons: 1 US tbsp (14.8 ml) is one, 15 ml is not.

An amount measured in spoons counts at exactly 15 ml too: a metric tablespoon (Israeli, French) is that much."""

SPOON_TOLERANCE = 0.2
"""How far from the real amount the nearest spoon may be, as a share of it, to be shown beside the grams."""

CUP_TOLERANCE = 0.1
"""In Imperial, how far from the real volume the nearest friendly cup (¼ ⅓ ½ ⅔ ¾, whole) may be; else fl oz."""

_EXPONENT_FROM = 1e15
"""Amounts from here up are shown with an exponent ("1e+308 g"), not rounded to a step: a float holds 15 digits, so the
300 more it would take to write one out are not the cook's. No kitchen has one, but saving accepts it (#327)."""

_MOST_OF_SMALLER = 16
"""How many of the smaller unit an amount in two may have: 15 tbsp or 15 oz, but no cook counts out 25 teaspoons."""

_KILOGRAM = get_unit('kg')
_PIECE = get_unit('piece')
_LITRE = get_unit('l')
# Not in the unit table, which holds only what converts; built here for showing a sub-recipe multiple.
_MULTIPLE = Unit('x', Dimension.COUNT, 1.0)

# (singular, plural) display labels by canonical unit name.
_LABELS: dict[str, tuple[str, str]] = {
    'g': ('g', 'g'),
    'kg': ('kg', 'kg'),
    'lb': ('lb', 'lb'),
    'oz': ('oz', 'oz'),
    'mg': ('mg', 'mg'),
    'ml': ('ml', 'ml'),
    'l': ('l', 'l'),
    'dl': ('dl', 'dl'),
    'cl': ('cl', 'cl'),
    'us_tsp': ('tsp', 'tsp'),
    'us_tbsp': ('tbsp', 'tbsp'),
    'us_fl_oz': ('fl oz', 'fl oz'),
    'us_cup': ('cup', 'cups'),
    'us_pint': ('pint', 'pints'),
    'us_quart': ('quart', 'quarts'),
    'us_gallon': ('gallon', 'gallons'),
    'uk_fl_oz': ('UK fl oz', 'UK fl oz'),
    'uk_cup': ('UK cup', 'UK cups'),
    'uk_pint': ('UK pint', 'UK pints'),
    'uk_quart': ('UK quart', 'UK quarts'),
    'uk_gallon': ('UK gallon', 'UK gallons'),
    # The Israeli spoons are the metric 15 and 5 ml ones, a cook's "tbsp" and "tsp" (1.4 % above the US ones).
    'il_tsp': ('tsp', 'tsp'),
    'il_tbsp': ('tbsp', 'tbsp'),
    'il_cup': ('Israeli cup', 'Israeli cups'),
    'piece': ('piece', 'pieces'),
    'clove': ('clove', 'cloves'),
    'egg': ('egg', 'eggs'),
    'stick': ('stick', 'sticks'),
}

_COUNT_UNITS = frozenset({'piece', 'clove', 'egg', 'stick'})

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
    'us_quart': _CUP_FRACTIONS,
    'uk_quart': _CUP_FRACTIONS,
    'us_gallon': _CUP_FRACTIONS,
    'uk_gallon': _CUP_FRACTIONS,
    'il_tsp': _SPOON_FRACTIONS,
    'il_tbsp': _SPOON_FRACTIONS,
    'il_cup': _CUP_FRACTIONS,
}

_TSP = get_unit('us_tsp')
_TBSP = get_unit('us_tbsp')
_OUNCE = get_unit('oz')
_POUND = get_unit('lb')
_CUP = get_unit('us_cup')
_FL_OZ = get_unit('us_fl_oz')
# The units that are spoons, whose 1 tbsp is a small amount whether it holds 14.8 or 15 ml.
_SPOON_UNITS = frozenset({'us_tsp', 'us_tbsp', 'il_tsp', 'il_tbsp'})
_CUP_STEPS = (Fraction(1, 4), Fraction(1, 3), Fraction(1, 2), Fraction(2, 3), Fraction(3, 4))
# Every spoon amount from ⅛ tsp to 3 tsp (1 tbsp), in teaspoons: whole ones plus a spoon-set fraction.
_SPOONS = tuple(whole + part for whole in range(3) for part in (Fraction(0), *_SPOON_FRACTIONS) if whole + part > 0) + (
    Fraction(3),
)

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
    weight_unknown: UnknownWeight | None = None,
) -> DisplayQuantity:
    """Convert `quantity` to the preferred units where possible, then round and format it.

    `density` and `weight_per_item` must be positive when given: invalid values raise ValueError,
    they are not treated as missing, so bad stored data fails loudly instead of showing a note.
    `weight_unknown` says why `weight_per_item` is missing (``Ingredient.unknown_weight_reason``): it
    picks the note when a conversion needs the weight, REGION_UNKNOWN or MISSING_WEIGHT_PER_ITEM.
    """
    return _format(*_convert(quantity, preference, density, weight_per_item, weight_unknown))


def display_line(
    line: IngredientLine,
    preference: DisplayPreference,
    *,
    density: float | None = None,
    weight_per_item: float | None = None,
    weight_unknown: UnknownWeight | None = None,
) -> DisplayQuantity | DisplayRange | None:
    """Show a line's current amount, scaled ranges included; None for an unmeasured line ("to taste").

    A line that is not a range is shown exactly as `display_quantity` shows its quantity, with the same
    conversion arguments. A sub-recipe multiple is shown as "3×". A unit the unit table does not know
    ("cans") raises UnknownUnitError while the line is unscaled (its typed text is still current); once
    scaled, it is shown as a count in that unit ("4 cans", "9 cookies").
    """
    if line.quantity is None:
        return None
    if asks_for_multiple(line):
        return _format_multiple(line.quantity)
    bare = line.unit is None or not line.unit.strip()
    try:
        unit = _PIECE if line.unit is None or bare else get_unit(line.unit)
    except UnknownUnitError:
        if line.scaled_by == 1:
            raise
        assert line.unit is not None  # a line with no unit is a piece: get_unit was never asked
        if (shown := _free_text_range(line)) is not None:
            return shown
        shown = display_free_text(line.quantity, line.unit.strip())
        low_end = scaled_low_end(line.quantity_text, line.quantity, line.scaled_by)
        # As for a known unit: a range shown by its high end alone says so.
        return replace(shown, note=DisplayNote.UNREADABLE_RANGE) if low_end is not None else shown
    converted, note = _convert(Quantity(line.quantity, unit), preference, density, weight_per_item, weight_unknown)
    low_end = scaled_low_end(line.quantity_text, line.quantity, line.scaled_by)
    if converted.unit == unit and _preferred_unit(unit.dimension, preference) != unit:  # as entered
        if (in_parts := _in_parts(line, unit, note)) is not None:
            return in_parts
    # Both ends in ounces, unless both suit pounds.
    if low_end is not None and not math.isnan(low_end) and converted.unit == _POUND and converted.amount < 1:
        ends = (_in_ounces(converted), _in_ounces(Quantity(low_end, _POUND)))
        if any(end.unit == _OUNCE for end in ends):
            unit, low_end, converted = _OUNCE, low_end * 16, Quantity(converted.amount * 16, _OUNCE)
    high = _format(converted, note)
    if low_end is not None and math.isnan(low_end):
        high = replace(high, note=DisplayNote.UNREADABLE_RANGE)
    if low_end is None or math.isnan(low_end):
        return _unlabelled(high) if bare else high
    low_quantity, note = _convert(Quantity(low_end, unit), preference, density, weight_per_item, weight_unknown)
    low = _format(low_quantity, note, force_large=high.unit in (_KILOGRAM, _LITRE), keep_pounds=True)
    if bare:
        low, high = _unlabelled(low), _unlabelled(high)
    if low.unit != high.unit:  # a low end too small for the high end's kg or l keeps its own unit
        text, number = f'{low.text}\u2013{high.text}', f'{low.text}\u2013{high.number}'
        return DisplayRange(low=low, high=high, text=text, number=number, note=high.note)
    # "<⅛–⅛ tsp" says no more than "⅛ tsp".
    if low.number == high.number or (low.less_than and low.amount == high.amount):
        return DisplayRange(low=low, high=high, text=high.text, number=high.number, note=high.note)
    text, number = f'{low.number}\u2013{high.text}', f'{low.number}\u2013{high.number}'
    return DisplayRange(low=low, high=high, text=text, number=number, note=high.note)


def _in_parts(line: IngredientLine, unit: Unit, note: DisplayNote | None) -> DisplayQuantity | None:
    """A line typed in two units, "1 lb 2 oz": as typed, or scaled in both of them ("2 lb 4 oz").

    None for any other line, for a scaled amount the two do not show well (module docstring), and for a line whose
    number is not the text's sum: saved before the two were summed, it is what its number says.
    """
    parts = None if line.quantity_text is None else compound_amount(line.quantity_text, line.unit)
    # (A line with no text has no parts: the text is checked again only for the type checker.)
    if parts is None or line.quantity_text is None or parts.unit != unit:
        return None
    if line.quantity is None or line.quantity >= _EXPONENT_FROM:
        return None
    if not math.isclose(parts.quantity * line.scaled_by, line.quantity, rel_tol=1e-6):
        return None
    if math.isclose(line.scaled_by, 1):
        text = line.quantity_text[: parts.end].strip()
        return DisplayQuantity(amount=line.quantity, unit=unit, text=text, number=text, note=note)
    ratio = unit.factor / parts.smaller.factor
    whole = math.floor(line.quantity)
    left = (line.quantity - whole) * ratio
    rest = _format(Quantity(left, parts.smaller))
    if math.isclose(rest.amount * rest.unit.factor, unit.factor):  # 15.9 oz rounds to 16: another pound
        whole, left, rest = whole + 1, left - ratio, _format(Quantity(0.0, parts.smaller))
    if unit.dimension is Dimension.VOLUME and unit.system != 'metric':
        exact = math.isclose(rest.amount, left, rel_tol=1e-6, abs_tol=1e-6 * ratio) and not rest.less_than
        if not exact or rest.amount >= _MOST_OF_SMALLER:
            return None
    if whole == 0:
        return replace(rest, note=note)
    larger = _make(float(whole), unit, number_text, note)
    if rest.amount == 0 or rest.less_than:
        return larger
    text = f'{larger.text} {rest.text}'
    return replace(larger, text=text, number=text)


def display_measured(
    line: IngredientLine,
    measured_as: MeasuredAs,
    *,
    density: float | None = None,
    weight_per_item: float | None = None,
    weight_unknown: UnknownWeight | None = None,
    spoons: bool = True,
    preference: DisplayPreference = DisplayPreference.METRIC_WEIGHT,
) -> Measured | None:
    """Show a line as a baker measures it, in Metric or Imperial (`preference`); None for an unmeasured line.

    A small amount (`_is_small`: up to 1 tbsp) is shown as the nearest spoon, when the density gives one
    within `SPOON_TOLERANCE` of the real amount: in Metric with its grams beside it, "¾ tsp (3 g)", in Imperial alone
    (a tenth of an ounce means nothing to a cook). With no spoon close enough it is shown by its weight alone. Without
    a density a small volume stays as typed, with the note that its weight is unknown. Anything else is poured
    (millilitres; in Imperial US cups, else fluid ounces) or weighed (grams; in Imperial ounces, pounds from 1 lb) as
    `measured_as` says, a weight with no density staying a weight. A count is weighed by its weight per item (in
    Imperial; Metric shows it as `display_line` does), and multiples and free-text units are shown as `display_line`
    shows them in metric weight; a line counted first (eggs) is the caller's (`display_count_first`). Whatever
    cannot be converted without a guess is shown as entered with its note (rule 7). `spoons` False shows a small
    amount as a larger one is: a share of a total shown with no spoon.
    """
    if line.quantity is None:
        return None
    imperial = preference is DisplayPreference.IMPERIAL
    weigh = DisplayPreference.METRIC_WEIGHT
    unit = _measured_unit(line)
    if unit is None:  # a count, a multiple or a free-text unit: as metric weight shows it (and raises for it)
        counted = _count_unit(line) if imperial and weight_per_item is not None else None
        if counted is not None and weight_per_item is not None:
            per_item = weight_per_item
            in_ounces = _each_end(line, counted, lambda items: _ounces(items * per_item))
            if in_ounces is not None:
                return Measured(in_ounces)
        return Measured(_shown(line, weigh, density, weight_per_item, weight_unknown))
    millilitres = _millilitres(line.quantity * unit.factor, unit, density)
    if spoons and millilitres is not None and _is_small(millilitres, unit):
        if density is None:  # a volume with no weight: as typed, never converted (rule 7)
            typed = _shown(line, DisplayPreference.AS_ENTERED)
            return Measured(replace(typed, note=typed.note or DisplayNote.MISSING_DENSITY), small=True)
        known = density
        spoon = _each_end(line, unit, lambda base: _spoon(_millilitres(base, unit, known)))
        if imperial:
            if spoon is None:
                spoon = _each_end(line, unit, lambda base: _ounces(_grams(base, unit, known)))
            assert spoon is not None  # with a density, every weight and volume has ounces
            return Measured(spoon, small=True)
        grams = _shown(line, weigh, density)
        if spoon is None:
            return Measured(grams, small=True)
        return Measured(replace(spoon, note=grams.note), weight=grams, small=True)
    if measured_as is MeasuredAs.POUR:
        if imperial:
            poured = _each_end(line, unit, lambda base: _poured(_millilitres(base, unit, density)))
            if poured is not None:
                return Measured(poured)
        else:
            poured = _shown(line, DisplayPreference.METRIC_VOLUME, density)
            if poured.note is not DisplayNote.MISSING_DENSITY:
                return Measured(poured)
        # A weight with no density: its weight is as good as a volume, and needs no note.
    if imperial:
        weighed = _each_end(line, unit, lambda base: _ounces(_grams(base, unit, density)))
        if weighed is not None:
            return Measured(weighed)
    return Measured(_shown(line, weigh, density, weight_per_item, weight_unknown))


def _is_small(millilitres: float, unit: Unit) -> bool:
    """Whether an amount typed in `unit` is a small one: under `SMALL_BELOW_ML`, or a tablespoon of exactly that."""
    if millilitres < SMALL_BELOW_ML:
        return True
    return unit.name in _SPOON_UNITS and math.isclose(millilitres, SMALL_BELOW_ML)


def _shown(
    line: IngredientLine,
    preference: DisplayPreference,
    density: float | None = None,
    weight_per_item: float | None = None,
    weight_unknown: UnknownWeight | None = None,
) -> DisplayQuantity | DisplayRange:
    shown = display_line(
        line, preference, density=density, weight_per_item=weight_per_item, weight_unknown=weight_unknown
    )
    assert shown is not None  # a measured line always shows something
    return shown


def _measured_unit(line: IngredientLine) -> Unit | None:
    """The line's unit when it is a weight or a volume; None for a count, a multiple or a free-text unit."""
    if asks_for_multiple(line) or line.unit is None or not line.unit.strip():
        return None
    try:
        unit = get_unit(line.unit)
    except UnknownUnitError:
        return None
    return None if unit.dimension is Dimension.COUNT else unit


def _count_unit(line: IngredientLine) -> Unit | None:
    """The line's count unit (a bare number being a piece); None for a weight, a volume, a multiple or free text."""
    if asks_for_multiple(line):
        return None
    if line.unit is None or not line.unit.strip():
        return _PIECE
    try:
        unit = get_unit(line.unit)
    except UnknownUnitError:
        return None
    return unit if unit.dimension is Dimension.COUNT else None


def _millilitres(base: float, unit: Unit, density: float | None) -> float | None:
    """An amount in `unit`'s base (g or ml) as millilitres; None for grams with no density."""
    if unit.dimension is Dimension.VOLUME:
        return base
    return None if density is None else base / density


def _grams(base: float, unit: Unit, density: float | None) -> float | None:
    """An amount in `unit`'s base (g or ml) as grams; None for millilitres with no density."""
    if unit.dimension is Dimension.MASS:
        return base
    return None if density is None else base * density


def _each_end(
    line: IngredientLine, unit: Unit, show: Callable[[float], DisplayQuantity | None]
) -> DisplayQuantity | DisplayRange | None:
    """The line shown by `show` (from an amount in `unit`'s base), a range at both ends; None if an end can't be.

    An unreadable range is shown by its high end, with the note that says so.
    """
    assert line.quantity is not None
    high = show(line.quantity * unit.factor)
    low_end = scaled_low_end(line.quantity_text, line.quantity, line.scaled_by)
    if high is None or low_end is None:
        return high
    if math.isnan(low_end):
        return replace(high, note=DisplayNote.UNREADABLE_RANGE)
    low = show(low_end * unit.factor)
    if low is None:
        return None
    if low.text == high.text or (low.less_than and low.amount == high.amount):  # "<0.1–0.1 oz" says "0.1 oz"
        return DisplayRange(low=low, high=high, text=high.text, number=high.number)
    low_number, low_label = low.text.split(' ', 1)
    _, high_label = high.text.split(' ', 1)
    # "1–1¼ cups", "4.4–8.8 oz"; a label holding a number ("1 lb 2 oz") or a different unit keeps each end whole.
    shared = low_label.rstrip('s') == high_label.rstrip('s') and not any(c.isdigit() for c in high_label)
    low_part = low_number if shared else low.text
    return DisplayRange(
        low=low, high=high, text=f'{low_part}\u2013{high.text}', number=f'{low_part}\u2013{high.number}'
    )


def _spoon(millilitres: float | None) -> DisplayQuantity | None:
    """The measuring spoon nearest `millilitres`, from ⅛ tsp to 1 tbsp; None if it is more than the tolerance off.

    Teaspoons step as the spoon set does (whole, ⅛ ¼ ½ ¾); three of them are shown as the tablespoon they make.
    """
    if millilitres is None or millilitres <= 0:
        return None
    teaspoons = millilitres / _TSP.factor
    best = min(_SPOONS, key=lambda c: abs(float(c) - teaspoons))
    # The tolerance is inclusive; the small slack keeps an amount exactly on it (⅝ tsp, reached through a density)
    # from missing by a float error.
    if abs(float(best) - teaspoons) > SPOON_TOLERANCE * teaspoons * (1 + 1e-9):
        return None
    if best == 3:
        return _make(1.0, _TBSP, _fraction_text, None, value=Fraction(1))
    return _make(float(best), _TSP, _fraction_text, None, value=best)


def _ounces(grams: float | None) -> DisplayQuantity | None:
    """Grams as ounces to 0.1 (half up), "8.8 oz"; from 16 oz as pounds and ounces, "2 lb 3.3 oz"; None for None.

    A tenth of an ounce (2.8 g) is what an imperial kitchen scale reads. A nonzero amount that rounds to 0 (under
    0.05 oz) is "<0.1 oz". None too for more grams than a float holds.
    """
    if grams is None or grams == math.inf:
        return None
    _require_amount(grams)
    ounces = _round_half_up(grams / _OUNCE.factor, '0.1')
    if ounces == 0 and grams > 0:
        return DisplayQuantity(amount=0.1, unit=_OUNCE, text='<0.1 oz', number='<0.1', less_than=True)
    if ounces >= _EXPONENT_FROM:
        number = number_text(float(ounces) / 16)
        return DisplayQuantity(amount=float(ounces), unit=_OUNCE, text=f'{number} lb', number=number)
    if ounces < 16:
        number = number_text(float(ounces))
        return DisplayQuantity(amount=float(ounces), unit=_OUNCE, text=f'{number} oz', number=number)
    pounds, rest = divmod(ounces, 16)
    if rest == 0:
        return DisplayQuantity(amount=float(ounces), unit=_OUNCE, text=f'{pounds:f} lb', number=f'{pounds:f}')
    text = f'{pounds:f} lb {number_text(float(rest))} oz'
    return DisplayQuantity(amount=float(ounces), unit=_OUNCE, text=text, number=text)


def _poured(millilitres: float | None) -> DisplayQuantity | None:
    """A volume in US cups, when ¼ ⅓ ½ ⅔ ¾ or whole is within `CUP_TOLERANCE`, else in US fluid ounces.

    Fluid ounces are rounded as millilitres are (whole from 10, 0.5 from 1, 0.1 below). None for None,
    and for more than a float holds.
    """
    if millilitres is None or millilitres == math.inf:
        return None
    _require_amount(millilitres)
    cups = millilitres / _CUP.factor
    whole = math.floor(cups)
    candidates = [whole + part for part in (Fraction(0), *_CUP_STEPS, Fraction(1)) if whole + part > 0]
    best = min(candidates, key=lambda c: abs(float(c) - cups))
    if cups > 0 and abs(float(best) - cups) <= CUP_TOLERANCE * cups * (1 + 1e-9):
        return _make(float(best), _CUP, _fraction_text, None, value=best)
    fluid = millilitres / _FL_OZ.factor
    rounded = _round_half_up(fluid, '1' if fluid >= 10 else '0.5' if fluid >= 1 else '0.1')
    if rounded == 0 and fluid > 0:
        return DisplayQuantity(amount=0.1, unit=_FL_OZ, text='<0.1 fl oz', number='<0.1', less_than=True)
    number = number_text(float(rounded))
    return DisplayQuantity(amount=float(rounded), unit=_FL_OZ, text=f'{number} fl oz', number=number)


def display_count_first(
    line: IngredientLine,
    *,
    weight_per_item: float | None,
    preference: DisplayPreference = DisplayPreference.METRIC_WEIGHT,
) -> CountFirst | None:
    """A line entered as a count, shown count first with its weight (in oz under Imperial); None for no such line.

    None for a line in grams or a volume (shown as entered under metric weight anyway), an unmeasured
    line, a multiple, a free-text unit, or a count whose weight per item is unknown (or its weight too large for a
    float): the caller then shows it as `display_line` does, with its note.
    """
    if line.quantity is None or weight_per_item is None or asks_for_multiple(line):
        return None
    bare = line.unit is None or not line.unit.strip()
    try:
        unit = _PIECE if line.unit is None or bare else get_unit(line.unit)
    except UnknownUnitError:
        return None
    if unit.dimension is not Dimension.COUNT:
        return None
    per_item = weight_per_item
    if line.quantity * unit.factor * per_item == math.inf:
        return None
    weight = (
        _each_end(line, unit, lambda items: _ounces(items * per_item))
        if preference is DisplayPreference.IMPERIAL
        else display_line(line, DisplayPreference.METRIC_WEIGHT, weight_per_item=weight_per_item)
    )
    count = display_line(line, DisplayPreference.AS_ENTERED)
    assert weight is not None and count is not None  # measured, known count unit: never None
    return CountFirst(count=count, weight=weight)


def name_follows_count(
    shown: DisplayQuantity | DisplayRange, name: str
) -> tuple[DisplayQuantity | DisplayRange, float] | None:
    """`shown` without its unit's word, and the count that decides the name's number, when the name follows it.

    The ingredient's name follows its count directly ("3 lemons", "2 large eggs") for a bare count, the unit
    `piece`, or a count unit whose word is the name's last word ("2 eggs" of Egg, "3 cloves" of Garlic clove).
    The count is the amount shown, a range's high end, "<½" counting as ½. None for any other amount
    (grams, cups, a multiple, "3 cloves" of Garlic), whose unit carries its own plural.
    """
    high = shown.high if isinstance(shown, DisplayRange) else shown
    unit = high.unit
    if unit.dimension is not Dimension.COUNT or unit.name not in _LABELS:
        return None
    if unit != _PIECE and name.rpartition(' ')[2].casefold() not in {label.casefold() for label in _LABELS[unit.name]}:
        return None
    if isinstance(shown, DisplayRange):
        bare = replace(shown, low=_number_only(shown.low), high=_number_only(shown.high), text=shown.number)
    else:
        bare = _number_only(shown)
    return bare, high.amount


def _number_only(shown: DisplayQuantity) -> DisplayQuantity:
    return replace(shown, text=shown.number)


def display_servings(low: float | None, high: float | None) -> str | None:
    """How many a recipe serves, to follow "Serves": "12–15", whole, rounded down; None if unknown (see servings)."""
    low_whole, high_whole = whole_servings(low, high)
    if low_whole is None:
        return None
    if low_whole >= 1:
        return f'{low_whole}' if high_whole is None else f'{low_whole}\u2013{high_whole}'
    if high_whole is not None and high_whole >= 1:
        return f'up to {high_whole}'
    return 'less than 1'


def whole_servings(low: float | None, high: float | None) -> tuple[int | None, int | None]:
    """Each end of a (scaled) number of servings rounded down to whole servings, as ``display_servings`` rounds.

    Ends equal once rounded are one number: the high end is then None. Under one serving is 0.
    """
    low_whole = None if low is None else _whole_down(low)
    high_whole = None if high is None else _whole_down(high)
    return (low_whole, None if high_whole == low_whole else high_whole)


def _whole_down(value: float) -> int:
    """`value` rounded down to a whole number, unless it is already whole up to float error."""
    nearest = round(value)
    return nearest if math.isclose(value, nearest, rel_tol=1e-9) else math.floor(value)


def display_multiple(amount: float) -> DisplayQuantity:
    """How many times a recipe is made, as a cook reads it: "3×", "0.75×", "<0.01×" (see rule on multiples)."""
    return _format_multiple(amount)


def display_yield(amount: float, unit_name: str) -> str:
    """What a recipe makes: a known unit is rounded like any quantity ("1.2 kg"), a free-text one to 0.01.

    As entered: a yield has no single ingredient whose density could convert it.
    """
    try:
        unit = get_unit(unit_name)
    except UnknownUnitError:
        # "31.25 biscuits" says what the arithmetic gives; rounding it to 31 would hide that.
        return f'{number_text(amount)} {unit_name}'
    return display_quantity(Quantity(amount, unit), DisplayPreference.AS_ENTERED).text


def _format_multiple(amount: float) -> DisplayQuantity:
    """A batch multiple to 0.01: "3×", "0.75×"; a nonzero one below that is "<0.01×"."""
    _require_amount(amount)
    rounded = _round_half_up(amount, '0.01')
    if rounded == 0 and amount > 0:
        return DisplayQuantity(amount=0.01, unit=_MULTIPLE, text='<0.01\u00d7', number='<0.01\u00d7', less_than=True)
    # The times sign is no unit label: it stays with the number.
    number = f'{number_text(float(rounded))}\u00d7'
    return DisplayQuantity(amount=float(rounded), unit=_MULTIPLE, text=number, number=number)


def _free_text_range(line: IngredientLine) -> DisplayRange | None:
    """A scaled range in a free-text unit, both ends kept: "1–2 sprigs"; None if the line is no readable range."""
    assert line.quantity is not None and line.unit is not None  # display_line asks only for a measured line in a unit
    low_end = scaled_low_end(line.quantity_text, line.quantity, line.scaled_by)
    if low_end is None or math.isnan(low_end):
        return None
    unit_text = line.unit.strip()
    low, high = display_free_text(low_end, unit_text), display_free_text(line.quantity, unit_text)
    if low.number == high.number:
        return DisplayRange(low=low, high=high, text=high.text, number=high.number, note=None)
    text, number = f'{low.number}\u2013{high.text}', f'{low.number}\u2013{high.number}'
    return DisplayRange(low=low, high=high, text=text, number=number, note=None)


def display_free_text(amount: float, unit_text: str) -> DisplayQuantity:
    """A count in a free-text unit, as a scaled line in it is shown, kept as typed: "9 cookies", "7½ Cookies"."""
    _require_amount(amount)
    unit = Unit(unit_text, Dimension.COUNT, 1.0)
    shown = _format_fraction(Quantity(amount, unit), _HALVES, None)
    # Rebuilt from the number so a typed unit is never swapped for a table label.
    return replace(shown, text=f'{shown.number} {unit_text}')


def typed_amount(typed: str, unit: str | None, quantity: float | None = None) -> str:
    """The typed amount followed by its unit, unless the text already names it ("2 sprigs", "1 cup"; #148).

    The API takes an amount typed with its unit ("2 sprigs", unit "sprigs"; the parser stores "1 cup" with the unit
    `us_cup`), so the unit is added only when the typed text does not say it already:

    - a free-text unit when the text ends in its word, compared as `fold_unit` folds it: case and plural ("1 sprig"
      of a "sprigs" line, "2 bay leaves" of a "bay leaf" one), brackets and a full stop aside;
    - a known unit when a word or two of the text name a unit of the same kind ("2 tablespoons" of `us_tbsp`, "2 fl
      oz" of `us_fl_oz`, "1 cup" of `uk_cup`: the cook's word, the line's unit saying which cup). Otherwise its
      label follows, never its id: "2 cups", singular when `quantity` is 1 or less ("1/2 UK cup").
    """
    if unit is None or not unit.strip():
        return typed
    words = [word.strip('().,') for word in typed.split()]
    try:
        known = get_unit(unit)
    except UnknownUnitError:
        unit_words = unit.split()
        tail = words[-len(unit_words) :]
        if len(tail) == len(unit_words) and fold_unit(' '.join(tail)) == fold_unit(unit):
            return typed
        return f'{typed} {unit.strip()}'
    if any(_names_unit_like(span, known) for span in _spans(words, 3)):
        return typed
    labels = _LABELS.get(known.name)
    if labels is None:
        return f'{typed} {unit.strip()}'
    return f'{typed} {labels[0] if quantity is not None and quantity <= 1 else labels[1]}'


def entered_amount(line: IngredientLine) -> str | None:
    """An unscaled line's amount in a few words, to compare with another: as typed, never rounded or converted, with
    its unit unless the text has words: "175 g" for "175 g", and for "175" in g. None without an amount.

    A quantity taken from the text's brackets is said as the review form shows it ("3 g" for "1/2 tsp (3g)"). A count
    ("3" of eggs) and a multiple keep the number alone. The web says the other side of the comparison by the same rule
    (`amountInWords`, web/src/recipe-form/amountText.ts); `tests/fixtures/amounts/worded.json` holds both to it.
    """
    text = form_amount_text(line.quantity_text, line.quantity, line.unit)
    if not text:
        if line.quantity is None:
            return None
        text = plain_number(line.quantity)
    unit = (line.unit or '').strip()
    if not unit or any(char.isalpha() for char in text) or is_multiple_unit(unit) or unit.casefold() in _COUNT_UNITS:
        return text
    one, many = _LABELS.get(unit, (unit, unit))
    return f'{text} {one if line.quantity is not None and line.quantity <= 1 else many}'


def _spans(words: list[str], longest: int) -> list[str]:
    """Every run of up to `longest` consecutive words, joined by a space."""
    return [' '.join(words[i : i + n]) for n in range(1, longest + 1) for i in range(len(words) - n + 1)]


def _names_unit_like(text: str, unit: Unit) -> bool:
    """Whether `text` is `unit`, or its US, UK or Israeli twin ("cup" for a UK cup): the cook's word for its unit."""
    try:
        named = get_unit(text)
    except UnknownUnitError:
        return False
    if named == unit:
        return True
    named_label, unit_label = _LABELS.get(named.name), _LABELS.get(unit.name)
    return (
        named_label is not None
        and unit_label is not None
        and _plain_label(named_label[0]) == _plain_label(unit_label[0])
    )


def _plain_label(label: str) -> str:
    """A unit label without the system it names: "cup" of "UK cup" and "Israeli cup"."""
    return label.removeprefix('UK ').removeprefix('Israeli ')


def _require_amount(amount: float) -> None:
    if not (math.isfinite(amount) and amount >= 0):
        raise ValueError(f'amount must be finite and not negative, got {amount!r}')


def _unlabelled(shown: DisplayQuantity) -> DisplayQuantity:
    """A bare count without the placeholder 'piece' label; converted amounts keep their unit."""
    if shown.unit != _PIECE:
        return shown
    return replace(shown, text=shown.number)


def _convert(
    quantity: Quantity,
    preference: DisplayPreference,
    density: float | None,
    weight_per_item: float | None,
    weight_unknown: UnknownWeight | None = None,
) -> tuple[Quantity, DisplayNote | None]:
    """The quantity in the preferred unit, or as entered with a note saying why it could not be."""
    _require_amount(quantity.amount)
    target = _preferred_unit(quantity.unit.dimension, preference)
    if target is None:
        return quantity, None
    try:
        converted = convert(quantity, target, density=density, weight_per_item=weight_per_item)
    except MissingDensityError:
        return quantity, DisplayNote.MISSING_DENSITY
    except MissingWeightPerItemError:
        if weight_unknown is UnknownWeight.REGION_UNKNOWN:
            return quantity, DisplayNote.REGION_UNKNOWN
        return quantity, DisplayNote.MISSING_WEIGHT_PER_ITEM
    # Too large for a float once converted (1e308 ml of honey in grams): as entered, which its unit says.
    return (converted if converted.amount != math.inf else quantity), None


def _preferred_unit(dimension: Dimension, preference: DisplayPreference) -> Unit | None:
    """The unit to convert to, or None to keep the quantity's own unit."""
    match preference:
        case DisplayPreference.METRIC_WEIGHT:
            return GRAM
        case DisplayPreference.METRIC_VOLUME:
            return None if dimension is Dimension.COUNT else MILLILITRE
        case DisplayPreference.AS_ENTERED | DisplayPreference.IMPERIAL:  # imperial is `display_measured`'s
            return None


def _in_ounces(quantity: Quantity) -> Quantity:
    """Pounds under one that are no exact quarter, in ounces (rule 5); any other quantity as it is."""
    quarters = quantity.amount * 4
    if quantity.unit != _POUND or quantity.amount >= 1 or math.isclose(quarters, round(quarters), rel_tol=1e-9):
        return quantity
    return Quantity(quantity.amount * _POUND.factor / _OUNCE.factor, _OUNCE)


def _format(
    quantity: Quantity, note: DisplayNote | None = None, *, force_large: bool = False, keep_pounds: bool = False
) -> DisplayQuantity:
    # `force_large` puts a metric quantity in kg/l whatever its size, unless it would read "<0.01". `keep_pounds`
    # leaves a range's low end in the pounds of its high end.
    if not keep_pounds:
        quantity = _in_ounces(quantity)
    unit = quantity.unit
    if unit.dimension is not Dimension.COUNT and unit.name not in _FRACTIONS_BY_UNIT:
        return _format_metric(quantity, note, force_large)
    return _format_fraction(quantity, _FRACTIONS_BY_UNIT.get(unit.name, _HALVES), note)


def _round_half_up(value: float, step: str) -> Decimal:
    """Round to a multiple of `step`, ties away from zero; Decimal avoids 2.25 -> 2.0 float surprises."""
    if value >= _EXPONENT_FROM:
        return Decimal(repr(value))  # quantize would need more digits than Decimal keeps, and raise
    step_d = Decimal(step)
    return (Decimal(repr(value)) / step_d).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step_d


def _format_metric(quantity: Quantity, note: DisplayNote | None, force_large: bool = False) -> DisplayQuantity:
    # Metric units (mg, g, kg, ml, cl, dl, l): re-chosen by size from the base amount (rules 1, 2, 8).
    is_mass = quantity.unit.dimension is Dimension.MASS
    small_unit, large_unit = (GRAM, _KILOGRAM) if is_mass else (MILLILITRE, _LITRE)
    base = quantity.amount * quantity.unit.factor
    if base == math.inf:  # 1e308 kg has no grams a float can hold: in its own unit
        return _make(quantity.amount, quantity.unit, number_text, note)
    step = '1' if base >= 10 else '0.5' if base >= 1 else '0.1'
    rounded = _round_half_up(base, step)
    in_large = _round_half_up(base / large_unit.factor, '0.01')
    if rounded >= 1000 or (force_large and not (in_large == 0 and base > 0)):
        return _make(float(in_large), large_unit, number_text, note)
    if rounded == 0 and base > 0:
        return _make(0.1, small_unit, number_text, note, less_than=True)
    return _make(float(rounded), small_unit, number_text, note)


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
    number = f'{"<" if less_than else ""}{to_text(amount if value is None else value)}'
    singular, plural = _LABELS.get(unit.name, (unit.name, unit.name))
    label = plural if amount > 1 or amount == 0 else singular
    return DisplayQuantity(
        amount=amount, unit=unit, text=f'{number} {label}', number=number, less_than=less_than, note=note
    )


def number_text(amount: float | Fraction) -> str:
    """'125', '2.5', '1.25': at most two decimals, no trailing zeros, and no exponent below `_EXPONENT_FROM`."""
    if amount >= _EXPONENT_FROM:
        return f'{float(amount):.15g}'
    return f'{amount:.2f}'.rstrip('0').rstrip('.')


def _fraction_text(value: float | Fraction) -> str:
    """'2', '½', '1⅓' from an exact whole-plus-fraction value."""
    if value >= _EXPONENT_FROM:
        return number_text(value)
    value = Fraction(value)
    whole = math.floor(value)
    part = value - whole
    if part == 0:
        return str(whole)
    return f'{whole or ""}{_VULGAR[part]}'
