"""Tests for quantity display: unit preference, rounding, fractions and labels.

Expected values are worked out by hand from the exact unit definitions (see test_units.py):
  1 US cup = 236.5882365 ml, 1 US tbsp = 14.78676478125 ml, 1 US tsp = 4.92892159375 ml,
  1 oz = 28.349523125 g, 1 lb = 453.59237 g, 1 UK cup = 284.130625 ml.
"""

import pytest

from recipeasy.domain.display import (
    DisplayNote,
    DisplayPreference,
    DisplayQuantity,
    DisplayRange,
    display_count_first,
    display_line,
    display_multiple,
    display_quantity,
    display_servings,
    typed_amount,
    whole_servings,
)
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.scaling import FlagReason, FlagTarget, ScalingFlag, scale
from recipeasy.domain.units import UNITS, Quantity, UnknownUnitError, get_unit

AS_ENTERED = DisplayPreference.AS_ENTERED
METRIC_WEIGHT = DisplayPreference.METRIC_WEIGHT
METRIC_VOLUME = DisplayPreference.METRIC_VOLUME


def q(amount, unit_name):
    return Quantity(amount, get_unit(unit_name))


def text(amount, unit_name, preference=AS_ENTERED, **kwargs):
    return display_quantity(q(amount, unit_name), preference, **kwargs).text


# --- metric rounding: grams --------------------------------------------------------------------


@pytest.mark.parametrize(
    ('grams', 'expected'),
    [
        # >= 10 g: whole grams (a kitchen scale reads 1 g).
        (125.39, '125 g'),
        (125.5, '126 g'),  # half rounds up, not to even
        (10.2, '10 g'),
        (999.4, '999 g'),
        # 1-10 g: nearest 0.5 g (salt, yeast: 0.5 g is >= 5 % there).
        (2.3, '2.5 g'),  # 2.3 is 0.2 from 2.5, 0.3 from 2.0
        (2.2, '2 g'),
        (2.25, '2.5 g'),  # half-step rounds up
        (7, '7 g'),
        (9.8, '10 g'),
        (1, '1 g'),
        # < 1 g: nearest 0.1 g (saffron, xanthan on a pocket scale).
        (0.34, '0.3 g'),
        (0.25, '0.3 g'),
        (0.97, '1 g'),
        (0.05, '0.1 g'),
    ],
)
def test_grams_rounding(grams, expected):
    assert text(grams, 'g') == expected


@pytest.mark.parametrize(
    ('grams', 'expected'),
    [
        # >= 1000 g after rounding: kilograms to 0.01 kg (10 g, <= 1 %), trailing zeros dropped.
        (1000, '1 kg'),
        (999.6, '1 kg'),  # rounds to 1000 g, so it is shown as kg
        (1250, '1.25 kg'),
        (1234, '1.23 kg'),
        (1235, '1.24 kg'),  # half rounds up
        (1500, '1.5 kg'),
        (12345, '12.35 kg'),  # 12.345 -> 12.35
    ],
)
def test_large_mass_switches_to_kilograms(grams, expected):
    assert text(grams, 'g') == expected


def test_kilograms_as_entered_that_are_small_are_shown_in_grams():
    # 0.25 kg = 250 g; g vs kg is chosen by size, within the metric system.
    assert text(0.25, 'kg') == '250 g'


def test_tiny_nonzero_mass_is_never_shown_as_zero():
    result = display_quantity(q(0.02, 'g'), AS_ENTERED)
    assert result.text == '<0.1 g'
    assert result.less_than is True
    assert result.amount == 0.1
    assert result.unit == get_unit('g')


def test_zero_is_shown_as_zero():
    result = display_quantity(q(0, 'g'), AS_ENTERED)
    assert result.text == '0 g'
    assert result.less_than is False
    assert result.amount == 0


# --- metric rounding: millilitres ---------------------------------------------------------------


@pytest.mark.parametrize(
    ('ml', 'expected'),
    [
        (236.5882365, '237 ml'),
        (12.4, '12 ml'),
        (4.92892159375, '5 ml'),  # 1 tsp: 0.5 ml step -> 5.0
        (1.23, '1 ml'),  # 1/4 tsp: 1.23 -> 1.0
        (2.46, '2.5 ml'),
        (0.62, '0.6 ml'),  # 1/8 tsp: 0.616 -> 0.6
        (1000, '1 l'),
        (1500, '1.5 l'),
        (2365.882365, '2.37 l'),
    ],
)
def test_millilitre_rounding(ml, expected):
    assert text(ml, 'ml') == expected


def test_tiny_nonzero_volume_is_never_shown_as_zero():
    result = display_quantity(q(0.01, 'ml'), AS_ENTERED)
    assert (result.text, result.less_than, result.amount) == ('<0.1 ml', True, 0.1)


# --- fractions: spoons, cups, imperial ----------------------------------------------------------


@pytest.mark.parametrize(
    ('amount', 'expected'),
    [
        (1, '1 tsp'),
        (0.5, '½ tsp'),
        (0.25, '¼ tsp'),
        (0.125, '⅛ tsp'),
        (0.75, '¾ tsp'),
        (1.5, '1½ tsp'),
        (2, '2 tsp'),
        (0.3, '¼ tsp'),  # 0.05 from ¼, 0.2 from ½; spoon sets have no ⅓
        (0.4, '½ tsp'),  # 0.1 from ½, 0.15 from ¼
        (0.95, '1 tsp'),  # 0.05 from 1, 0.2 from ¾
        (2.9, '3 tsp'),
        (0.0625, '⅛ tsp'),  # exactly halfway between 0 and ⅛: ties go up
    ],
)
def test_teaspoons_snap_to_spoon_fractions(amount, expected):
    assert text(amount, 'tsp') == expected


def test_tablespoons_use_spoon_fractions():
    assert text(1.75, 'tbsp') == '1¾ tbsp'
    assert text(0.33, 'tbsp') == '¼ tbsp'  # no ⅓ spoon: 0.08 from ¼, 0.17 from ½


def test_tiny_spoon_amount_is_less_than_the_smallest_fraction():
    # 0.05 tsp is nearer 0 than ⅛, but it is not nothing.
    result = display_quantity(q(0.05, 'tsp'), AS_ENTERED)
    assert (result.text, result.less_than, result.amount) == ('<⅛ tsp', True, 0.125)


@pytest.mark.parametrize(
    ('amount', 'expected'),
    [
        (1, '1 cup'),
        (2, '2 cups'),
        (0.5, '½ cup'),
        (1 / 3, '⅓ cup'),
        (0.333, '⅓ cup'),
        (2 / 3, '⅔ cup'),
        (0.25, '¼ cup'),
        (0.75, '¾ cup'),
        (0.125, '⅛ cup'),
        (1.5, '1½ cups'),
        (2.6, '2⅔ cups'),  # 0.067 from ⅔, 0.1 from ½
        (1.3, '1⅓ cups'),  # 0.033 from ⅓, 0.05 from ¼
    ],
)
def test_cups_snap_to_measuring_cup_fractions(amount, expected):
    assert text(amount, 'cup') == expected


@pytest.mark.parametrize(
    ('amount', 'unit', 'expected'),
    [
        # A quarter quart is a whole cup, too coarse a step; quarts use the cup grid ⅛ ¼ ⅓ ½ ⅔ ¾.
        (1, 'quart', '1 quart'),
        (1 / 3, 'quart', '⅓ quart'),  # 1 qt x ⅓: exactly ⅓, not ¼
        (2 / 3, 'quart', '⅔ quart'),
        (0.1, 'quart', '⅛ quart'),  # 0.025 from ⅛, 0.1 from 0
        (0.05, 'quart', '<⅛ quart'),  # 0.05 from 0, 0.075 from ⅛
        (1.3, 'quart', '1⅓ quarts'),  # 0.033 from ⅓, 0.05 from ¼
        (0.75, 'uk quart', '¾ UK quart'),
        (2, 'uk quart', '2 UK quarts'),
    ],
)
def test_quarts_snap_to_cup_fractions(amount, unit, expected):
    assert text(amount, unit) == expected


def test_uk_cups_are_labelled_as_uk():
    assert text(1, 'uk cup') == '1 UK cup'
    assert text(1.5, 'uk cup') == '1½ UK cups'


@pytest.mark.parametrize(
    ('amount', 'unit', 'expected'),
    [
        (2.3, 'oz', '2¼ oz'),
        (1.6, 'lb', '1½ lb'),  # 0.1 from ½, 0.15 from ¾
        (0.4, 'fl oz', '½ fl oz'),
        (1, 'uk fl oz', '1 UK fl oz'),
        (1, 'pint', '1 pint'),
        (2.5, 'pint', '2½ pints'),
        (0.5, 'uk pint', '½ UK pint'),
    ],
)
def test_imperial_units_snap_to_quarters(amount, unit, expected):
    assert text(amount, unit) == expected


def test_fraction_amount_is_the_snapped_value():
    result = display_quantity(q(0.3, 'cup'), AS_ENTERED)  # 0.033 from ⅓, 0.05 from ¼
    assert result.text == '⅓ cup'
    assert result.amount == pytest.approx(1 / 3)
    assert result.unit == get_unit('cup')
    assert result.less_than is False
    assert result.note is None


# --- counted items ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('amount', 'unit', 'expected'),
    [
        (1, 'egg', '1 egg'),
        (3, 'egg', '3 eggs'),
        (0.5, 'egg', '½ egg'),
        (1.5, 'egg', '1½ eggs'),
        (2.2, 'egg', '2 eggs'),
        (2.3, 'egg', '2½ eggs'),  # 0.2 from ½, 0.3 from 0
        (1, 'clove', '1 clove'),
        (4, 'clove', '4 cloves'),
        (1, 'piece', '1 piece'),
        (2, 'piece', '2 pieces'),
    ],
)
def test_counted_items_are_whole_or_half(amount, unit, expected):
    assert text(amount, unit) == expected


def test_tiny_count_is_less_than_half():
    result = display_quantity(q(0.2, 'egg'), AS_ENTERED)
    assert (result.text, result.less_than) == ('<½ egg', True)


# --- preference: metric weight ------------------------------------------------------------------


def test_metric_weight_converts_volume_with_density():
    # 1 US cup flour at 0.53 g/ml -> 236.5882365 * 0.53 = 125.3917653 g -> '125 g'
    result = display_quantity(q(1, 'cup'), METRIC_WEIGHT, density=0.53)
    assert result == DisplayQuantity(
        amount=125, unit=get_unit('g'), text='125 g', number='125', less_than=False, note=None
    )


def test_metric_weight_converts_imperial_mass_without_density():
    # 8 oz = 8 * 28.349523125 = 226.796185 g -> '227 g'
    assert text(8, 'oz', METRIC_WEIGHT) == '227 g'
    # 2.5 lb = 1133.980925 g -> 1.133980925 kg -> '1.13 kg'
    assert text(2.5, 'lb', METRIC_WEIGHT) == '1.13 kg'


def test_metric_weight_converts_counted_items_with_weight_per_item():
    # 3 eggs at 50 g each = 150 g
    assert text(3, 'egg', METRIC_WEIGHT, weight_per_item=50) == '150 g'


def test_metric_weight_small_spoon_amount():
    # 1/4 tsp salt at 1.2 g/ml -> 4.92892159375 / 4 * 1.2 = 1.478676478 g -> 0.5 g step -> '1.5 g'
    assert text(0.25, 'tsp', METRIC_WEIGHT, density=1.2) == '1.5 g'


def test_metric_weight_without_density_falls_back_to_as_entered_with_a_note():
    result = display_quantity(q(1.5, 'cup'), METRIC_WEIGHT)
    assert result == DisplayQuantity(
        amount=1.5, unit=get_unit('cup'), text='1½ cups', number='1½', less_than=False, note=DisplayNote.MISSING_DENSITY
    )


def test_metric_weight_without_weight_per_item_falls_back_with_a_note():
    result = display_quantity(q(3, 'egg'), METRIC_WEIGHT)
    assert result == DisplayQuantity(
        amount=3,
        unit=get_unit('egg'),
        text='3 eggs',
        number='3',
        less_than=False,
        note=DisplayNote.MISSING_WEIGHT_PER_ITEM,
    )


# --- preference: metric volume ------------------------------------------------------------------


def test_metric_volume_converts_cups_and_spoons():
    # 1 cup = 236.5882365 ml -> '237 ml'; 1 tbsp = 14.786... ml -> '15 ml'
    assert text(1, 'cup', METRIC_VOLUME) == '237 ml'
    assert text(1, 'tbsp', METRIC_VOLUME) == '15 ml'
    # 1 UK pint = 568.26125 ml -> '568 ml'; 2 UK pints = 1136.5225 ml -> '1.14 l'
    assert text(1, 'uk pint', METRIC_VOLUME) == '568 ml'
    assert text(2, 'uk pint', METRIC_VOLUME) == '1.14 l'
    # 1 US quart = 946.352946 ml -> '946 ml'; 1 UK quart = 1136.5225 ml -> '1.14 l'
    assert text(1, 'quart', METRIC_VOLUME) == '946 ml'
    assert text(1, 'uk quart', METRIC_VOLUME) == '1.14 l'


def test_metric_volume_converts_mass_with_density():
    # 200 g honey at 1.42 g/ml -> 140.8450704 ml -> '141 ml'
    assert text(200, 'g', METRIC_VOLUME, density=1.42) == '141 ml'


def test_metric_volume_without_density_falls_back_with_a_note():
    result = display_quantity(q(200, 'g'), METRIC_VOLUME)
    assert result == DisplayQuantity(
        amount=200, unit=get_unit('g'), text='200 g', number='200', less_than=False, note=DisplayNote.MISSING_DENSITY
    )


def test_metric_volume_keeps_counted_items_as_counts():
    # A volume of eggs is not a kitchen measure; counts stay counts, and that is not a fallback.
    result = display_quantity(q(2, 'egg'), METRIC_VOLUME, density=1.03, weight_per_item=50)
    assert (result.text, result.note) == ('2 eggs', None)


# --- preference: as entered ---------------------------------------------------------------------


def test_as_entered_never_converts_across_systems():
    result = display_quantity(q(1, 'cup'), AS_ENTERED, density=0.53)
    assert (result.text, result.unit, result.note) == ('1 cup', get_unit('cup'), None)
    assert text(8, 'oz') == '8 oz'


# --- labels and input checks --------------------------------------------------------------------


@pytest.mark.parametrize('name', sorted(UNITS))
def test_every_unit_has_a_display_label(name):
    # A new unit must get a label here rather than leak its internal name ('us_tsp').
    shown = text(2, name)
    assert '_' not in shown


@pytest.mark.parametrize('amount', [-1, float('nan'), float('inf')])
def test_rejects_negative_or_non_finite_amounts(amount):
    with pytest.raises(ValueError):
        display_quantity(q(amount, 'g'), AS_ENTERED)


@pytest.mark.parametrize('density', [0.0, -0.5, float('nan')])
def test_invalid_density_raises_rather_than_being_treated_as_missing(density):
    with pytest.raises(ValueError):
        display_quantity(q(1, 'cup'), METRIC_WEIGHT, density=density)


def test_invalid_weight_per_item_raises_rather_than_being_treated_as_missing():
    with pytest.raises(ValueError):
        display_quantity(q(2, 'egg'), METRIC_WEIGHT, weight_per_item=0.0)


# --- ingredient lines: scaled amounts and ranges ---------------------------------------------------
#
# Lines are scaled through the real scale() operation, so quantity and scaled_by are what a caller
# would hold; every expected string is worked out by hand from the rounding rules above.

NO_LEAVENERS = frozenset()


def ingredient(quantity, unit, text=None, line_id='l-1'):
    return IngredientLine(id=line_id, position=0, quantity_text=text, quantity=quantity, unit=unit)


def scaled(line, factor):
    """The line as scale() leaves it after scaling a one-line recipe by `factor`."""
    recipe = Recipe(id='r-1', title='Sample', lines=(line,))
    return scale(recipe, factor, leavening_ingredient_ids=NO_LEAVENERS).recipe.lines[0]


def line_text(line, preference=AS_ENTERED, **kwargs):
    return display_line(line, preference, **kwargs).text


def test_scaled_egg_range_shows_both_ends_scaled():
    # 2-3 eggs x 2: low 2 x 2 = 4, high 3 x 2 = 6, both whole.
    result = display_line(scaled(ingredient(3, 'egg', '2\u20133'), 2), AS_ENTERED)
    assert isinstance(result, DisplayRange)
    assert result.text == '4\u20136 eggs'
    assert (result.low.amount, result.high.amount) == (4, 6)
    assert result.low.unit == result.high.unit == get_unit('egg')
    assert result.note is None


def test_scaled_egg_range_with_half_low_end_and_its_flag():
    # 1-2 eggs x 1.5: low 1.5 -> "1½" (eggs are whole or ½), high 3; scale() flags the half egg.
    line = ingredient(2, 'egg', '1-2')
    result = scale(Recipe(id='r-1', title='Sample', lines=(line,)), 1.5, leavening_ingredient_ids=NO_LEAVENERS)
    assert result.flags == (ScalingFlag(FlagTarget.LINE, 'l-1', FlagReason.FRACTIONAL_COUNT),)
    assert line_text(result.recipe.lines[0]) == '1\u00bd\u20133 eggs'


@pytest.mark.parametrize(
    ('quantity', 'unit', 'text', 'factor', 'expected'),
    [
        (3, 'tbsp', '2\u20133', 2, '4\u20136 tbsp'),  # 2-3 tbsp x 2 = 4-6 tbsp
        (1, 'cup', '1/2-1', 1, '\u00bd\u20131 cup'),  # unscaled; label follows the high end: 1 cup
        (1, 'cup', '\u00bd to 1', 2, '1\u20132 cups'),  # 0.5-1 cup x 2 = 1-2 cups
        (
            3,
            'egg',
            '1 1/2-3 large',
            0.5,
            '1\u20131\u00bd eggs',
        ),  # 1.5-3 x 0.5 = 0.75-1.5; 0.75 ties ½ and 1, larger wins
        (600, 'g', '400-600', 1.5, '600\u2013900 g'),  # 400-600 g x 1.5 = 600-900 g
        (300, 'g', '250-300', 1.25, '313\u2013375 g'),  # 312.5 g rounds half up to 313; 375 g
        (4, 'tsp', '1-4', 0.05, '<\u215b\u2013\u00bc tsp'),  # 0.05 tsp is nearer 0 than ⅛: "<⅛"; 0.2 tsp -> ¼ (not ⅛)
    ],
)
def test_range_ends_are_scaled_and_rounded_separately(quantity, unit, text, factor, expected):
    assert line_text(scaled(ingredient(quantity, unit, text), factor)) == expected


def test_range_ends_share_the_high_ends_metric_unit():
    # 450-600 g x 2 = 900-1200 g. 1200 g >= 1000 shows as 1.2 kg, so 900 g is shown in kg too: 0.9 kg.
    result = display_line(scaled(ingredient(600, 'g', '450-600'), 2), AS_ENTERED)
    assert result.text == '0.9\u20131.2 kg'
    assert (result.low.amount, result.low.unit) == (0.9, get_unit('kg'))
    assert (result.high.amount, result.high.unit) == (1.2, get_unit('kg'))


def test_shared_unit_also_applies_to_volume():
    # 750-1000 ml: 1000 ml shows as 1 l, so 750 ml shows as 0.75 l.
    assert line_text(ingredient(1000, 'ml', '750-1000')) == '0.75\u20131 l'


@pytest.mark.parametrize(
    ('quantity', 'text', 'expected'),
    [
        # 1 g in kg is 0.001, below the 0.01 kg step: "<0.01–1 kg" hides it, so 1 g keeps its own unit.
        (1000, '1-1000', '1 g\u20131 kg'),
        # 3 g is 0.003 kg, also below 0.01 kg: 3 g stays in g; 1500 g -> 1.5 kg.
        (1500, '3-1500', '3 g\u20131.5 kg'),
        # 5 g is 0.005 kg, which rounds half up to 0.01 kg: not "<", so the shared unit holds.
        (1500, '5-1500', '0.01\u20131.5 kg'),
    ],
)
def test_low_end_too_small_for_the_shared_unit_keeps_its_own(quantity, text, expected):
    result = display_line(ingredient(quantity, 'g', text), AS_ENTERED)
    assert result.text == expected
    assert not result.low.less_than


def test_range_converted_to_metric_weight():
    # 1-2 cups at 0.5 g/ml: 236.5882365 ml x 0.5 = 118.29 g -> 118 g; 473.18 ml x 0.5 = 236.59 g -> 237 g.
    assert line_text(ingredient(2, 'cup', '1-2'), METRIC_WEIGHT, density=0.5) == '118\u2013237 g'


def test_egg_range_converted_to_metric_weight():
    # 2-3 eggs at 50 g each = 100-150 g.
    assert line_text(ingredient(3, 'egg', '2-3'), METRIC_WEIGHT, weight_per_item=50) == '100\u2013150 g'


def test_range_that_cannot_be_converted_is_shown_as_entered_with_a_note():
    result = display_line(ingredient(2, 'cup', '1-2'), METRIC_WEIGHT)
    assert (result.text, result.note) == ('1\u20132 cups', DisplayNote.MISSING_DENSITY)


def test_range_whose_ends_round_to_the_same_amount_shows_one_amount():
    # 1-1.2 eggs: 1 -> 1, 1.2 -> 1 (eggs are whole or ½); "1–1 egg" would read as a typo.
    result = display_line(ingredient(1.2, 'egg', '1-1.2'), AS_ENTERED)
    assert isinstance(result, DisplayRange)
    assert result.text == '1 egg'


@pytest.mark.parametrize(
    ('quantity', 'unit', 'text', 'factor', 'expected'),
    [
        (2, 'egg', 'a-2', 2, '4 eggs'),  # 2 eggs x 2 = 4 eggs
        (2, 'cup', 'about 1-2 cups', 2, '4 cups'),  # 2 cups x 2 = 4 cups
        (1, 'cup', '.5-1', 2, '2 cups'),  # 1 cup x 2 = 2 cups
        (1, 'cup', '~1/2-1', 1, '1 cup'),  # unscaled: still no readable low end
        # A low end above the high end is not a range either.
        (2, 'egg', '3-2', 1, '2 eggs'),
        (800, 'g', '1500-800', 1, '800 g'),
        (800, 'g', '1500-800', 2, '1.6 kg'),  # 800 g x 2 = 1600 g -> 1.6 kg
    ],
)
def test_unreadable_range_shows_its_high_end_with_a_note(quantity, unit, text, factor, expected):
    # The high end is the most you'll need; the note says a low end was there but could not be shown.
    result = display_line(scaled(ingredient(quantity, unit, text), factor), AS_ENTERED)
    assert isinstance(result, DisplayQuantity)
    assert (result.text, result.note) == (expected, DisplayNote.UNREADABLE_RANGE)


def test_unreadable_bare_count_range_keeps_its_note():
    # "a-3 lemons", no unit: 3 x 2 = 6, shown as "6" with the note.
    result = display_line(scaled(ingredient(3, None, 'a-3'), 2), AS_ENTERED)
    assert (result.text, result.note) == ('6', DisplayNote.UNREADABLE_RANGE)


@pytest.mark.parametrize(
    ('quantity', 'unit', 'text', 'factor', 'expected'),
    [
        # 1-2 tsp x 0.05 = 0.05-0.1 tsp: 0.05 is nearer 0 than ⅛ ("<⅛"); 0.1 is nearer ⅛ than 0 (⅛).
        (2, 'tsp', '1-2', 0.05, '\u215b tsp'),
        # 0.04-0.1 g: 0.04 rounds to 0.0 ("<0.1"); 0.1 g stays 0.1 g.
        (0.1, 'g', '0.04-0.1', 1, '0.1 g'),
    ],
)
def test_less_than_low_end_equal_to_the_high_end_collapses(quantity, unit, text, factor, expected):
    # "<⅛–⅛ tsp" says nothing "⅛ tsp" does not.
    assert line_text(scaled(ingredient(quantity, unit, text), factor)) == expected


@pytest.mark.parametrize(
    ('quantity', 'text', 'factor', 'expected'),
    [
        # US mixed numbers: "1-1/2" is one and a half, not 1 to ½.
        (1.5, '1-1/2 cups', 1, '1\u00bd cups'),
        (1.5, '1-1/2 cups', 2, '3 cups'),  # 1½ x 2 = 3
        (2, '1-1/2 - 2 cups', 1, '1\u00bd\u20132 cups'),  # 1½ to 2
        (2, '1-1/2-2', 2, '3\u20134 cups'),  # 1½-2 x 2 = 3-4, no spaces
    ],
)
def test_hyphenated_mixed_number_is_one_number(quantity, text, factor, expected):
    result = display_line(scaled(ingredient(quantity, 'cup', text), factor), AS_ENTERED)
    assert (result.text, result.note) == (expected, None)


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('250g-300g', '250\u2013300 g'),  # a unit on both ends
        ('250 g - 300 g', '250\u2013300 g'),
        ('250g-300', '250\u2013300 g'),
    ],
)
def test_range_with_units_on_its_ends(text, expected):
    result = display_line(ingredient(300, 'g', text), AS_ENTERED)
    assert (result.text, result.note) == (expected, None)


@pytest.mark.parametrize(
    ('line', 'preference', 'kwargs'),
    [
        (ingredient(225, 'g', '225 g'), AS_ENTERED, {}),
        (ingredient(1.5, 'cup', '1 1/2 cups'), METRIC_WEIGHT, {'density': 0.53}),
        (ingredient(1.5, 'cup', '1 1/2 cups'), METRIC_WEIGHT, {}),  # falls back with a note
        (ingredient(2, 'egg', '2'), METRIC_WEIGHT, {'weight_per_item': 50}),
        (ingredient(0.25, 'kg', None), METRIC_VOLUME, {'density': 1.0}),
        (ingredient(1, 'tsp', '2 extra-large'), AS_ENTERED, {}),  # a hyphen in a word is not a range
    ],
)
def test_non_range_line_renders_exactly_as_display_quantity(line, preference, kwargs):
    expected = display_quantity(Quantity(line.quantity, get_unit(line.unit)), preference, **kwargs)
    assert display_line(line, preference, **kwargs) == expected


def test_scaled_line_is_shown_from_its_quantity_not_its_typed_text():
    # "1 1/2 cups" x 2 = 3 cups; the typed text is now stale and must not appear.
    line = scaled(ingredient(1.5, 'cup', '1 1/2 cups'), 2)
    assert line.quantity_text == '1 1/2 cups'
    assert line_text(line) == '3 cups'
    # 225 g x 1.5 = 337.5 g, half up to 338 g.
    assert line_text(scaled(ingredient(225, 'g', '225 g'), 1.5)) == '338 g'


def test_scaled_range_is_not_shown_from_its_typed_text():
    # "2-3 tbsp" x 1.5 = 3-4.5 tbsp -> "3–4½ tbsp", not "2-3".
    assert line_text(scaled(ingredient(3, 'tbsp', '2-3 tbsp'), 1.5)) == '3\u20134\u00bd tbsp'


@pytest.mark.parametrize('unit', [None, '', '  '])
def test_bare_count_shows_a_number_without_a_label(unit):
    # "3 lemons" has no unit; the ingredient name supplies the noun. 3 x 1.5 = 4.5 -> "4½".
    assert line_text(scaled(ingredient(3, unit, '3'), 1.5)) == '4\u00bd'


def test_bare_count_range():
    # "2-3 lemons" x 1.5 = 3-4.5 -> "3–4½".
    assert line_text(scaled(ingredient(3, None, '2-3'), 1.5)) == '3\u20134\u00bd'


def test_bare_count_converted_to_metric_weight_gets_its_unit():
    # 3 lemons at 100 g each = 300 g.
    assert line_text(ingredient(3, None, '3'), METRIC_WEIGHT, weight_per_item=100) == '300 g'


def test_unmeasured_line_has_no_amount_to_show():
    assert display_line(ingredient(None, None, 'to taste'), AS_ENTERED) is None


def test_unscaled_free_text_unit_cannot_be_displayed():
    # "2 cans" as stored: its typed text is still current, so the caller shows that.
    with pytest.raises(UnknownUnitError):
        display_line(ingredient(2, 'cans', '2 cans'), AS_ENTERED)


@pytest.mark.parametrize(
    ('line', 'factor', 'expected'),
    [
        (ingredient(2, 'cans', '2'), 2, '4 cans'),  # 2 x 2 = 4, the unit word kept as typed
        (ingredient(3, 'sprigs', '2-3'), 1.5, '3–4½ sprigs'),  # 2 x 1.5 = 3, 3 x 1.5 = 4.5
        (ingredient(1, 'bunch', '1'), 0.5, '½ bunch'),  # 1 x 0.5 = 0.5: a count's half
        (ingredient(2, 'cans', '2'), 1.4, '3 cans'),  # 2 x 1.4 = 2.8, nearest whole or ½ is 3
        (ingredient(2, 'cans', '2'), 1 / 3, '½ cans'),  # 2 / 3 = 0.67, nearer ½ than 1
    ],
)
def test_scaled_free_text_unit_is_shown_as_a_count(line, factor, expected):
    # Whole or ½, as a counted unit and a scaled share of a free-text yield are; never converted.
    for preference in DisplayPreference:
        assert line_text(scaled(line, factor), preference) == expected


def test_unreadable_scaled_free_text_range_shows_its_high_end_with_a_note():
    # "about 2-3 sprigs" x 2: only the high end is known, 3 x 2 = 6; the missing low end is never silent.
    shown = display_line(scaled(ingredient(3, 'sprigs', 'about 2-3'), 2), AS_ENTERED)
    assert shown.text == '6 sprigs'
    assert shown.note is DisplayNote.UNREADABLE_RANGE


def test_sticks_show_as_entered_and_weigh_through_the_each_weight():
    # As entered keeps the cook's word; metric weight is 2 x 113 g (USDA butter stick) = 226 g.
    assert text(1, 'stick') == '1 stick'
    assert text(2, 'sticks') == '2 sticks'
    assert text(1.5, 'stick') == '1½ sticks'
    assert text(2, 'sticks', METRIC_WEIGHT, weight_per_item=113) == '226 g'


@pytest.mark.parametrize(
    ('amount', 'unit', 'expected'),
    [
        # Gallons use the quart (cup-fraction) grid.
        (1, 'gallon', '1 gallon'),
        (1 / 3, 'gallon', '⅓ gallon'),
        (2.5, 'gallon', '2½ gallons'),
        (0.75, 'uk gallon', '¾ UK gallon'),
        (2, 'uk gallon', '2 UK gallons'),
    ],
)
def test_gallons_snap_to_cup_fractions(amount, unit, expected):
    assert text(amount, unit) == expected


@pytest.mark.parametrize(
    ('amount', 'unit', 'expected'),
    [
        # Metric units are re-chosen by size even as entered (rule 2), in decimals.
        (2, 'dl', '200 ml'),
        (1.5, 'dl', '150 ml'),
        (15, 'dl', '1.5 l'),
        (5, 'cl', '50 ml'),
        (2.5, 'cl', '25 ml'),
        (1500, 'mg', '1.5 g'),
        (250, 'mg', '0.3 g'),  # 0.25 g -> nearest 0.1, half up
        (2500000, 'mg', '2.5 kg'),
    ],
)
def test_dl_cl_and_mg_show_as_metric_decimals(amount, unit, expected):
    assert text(amount, unit) == expected


def test_gallons_dl_cl_and_mg_convert_to_metric():
    # 1 US gal = 3785.411784 ml -> '3.79 l'; 1 UK gal = 4546.09 ml -> '4.55 l'
    assert text(1, 'gallon', METRIC_VOLUME) == '3.79 l'
    assert text(1, 'uk gallon', METRIC_VOLUME) == '4.55 l'
    # 1 dl of a 1.03 g/ml milk = 103 g; 3 cl of water = 30 g
    assert text(1, 'dl', METRIC_WEIGHT, density=1.03) == '103 g'
    assert text(3, 'cl', METRIC_WEIGHT, density=1.0) == '30 g'
    # 500 mg of a 1.42 g/ml honey = 0.352 ml -> '0.4 ml'
    assert text(500, 'mg', METRIC_VOLUME, density=1.42) == '0.4 ml'


# --- sub-recipe multiples and free-text units --------------------------------------------------


def sub_line(quantity, unit, text=None, yield_quantity=24, yield_unit='cookies'):
    return IngredientLine(
        id='l-sub',
        position=0,
        quantity_text=text,
        quantity=quantity,
        unit=unit,
        sub_recipe_id='r-sub',
        sub_recipe_yield_quantity=yield_quantity,
        sub_recipe_yield_unit=yield_unit,
    )


@pytest.mark.parametrize(
    ('quantity', 'factor', 'expected'),
    [
        (2, 1, '2\u00d7'),  # as typed: 2x
        (2, 1.5, '3\u00d7'),  # 2 x 1.5 = 3x
        (2, 1.25, '2.5\u00d7'),  # 2 x 1.25 = 2.5x
        (1, 0.75, '0.75\u00d7'),  # a batch multiple is not a count: 0.75 stays 0.75, not ½ or 1
        (1, 1 / 3, '0.33\u00d7'),  # 0.333... to 0.01
        (1, 0.004, '<0.01\u00d7'),  # never shown as zero
    ],
)
def test_multiple_shows_as_times(quantity, factor, expected):
    line = sub_line(quantity, 'x', f'{quantity}')
    assert line_text(scaled(line, factor) if factor != 1 else line) == expected


@pytest.mark.parametrize('preference', list(DisplayPreference))
def test_multiple_is_never_converted(preference):
    assert line_text(scaled(sub_line(2, ' X ', '2'), 1.5), preference) == '3\u00d7'


def test_tiny_multiple_is_less_than():
    result = display_line(scaled(sub_line(1, 'x', '1'), 0.004), AS_ENTERED)
    assert (result.amount, result.less_than) == (0.01, True)


@pytest.mark.parametrize(
    ('factor', 'expected'),
    [
        (1.5, '9 Cookies'),  # 6 x 1.5 = 9; the typed unit is kept as typed
        (1.25, '7\u00bd Cookies'),  # 6 x 1.25 = 7.5, a count: whole or ½
        (1.3, '8 Cookies'),  # 6 x 1.3 = 7.8, nearest whole or ½ is 8
        (0.05, '\u00bd Cookies'),  # 6 x 0.05 = 0.3, nearer ½ than 0
        (0.02, '<\u00bd Cookies'),  # 6 x 0.02 = 0.12 would round to 0: never shown as zero
    ],
)
def test_scaled_free_text_share_of_a_yield_shows_its_count(factor, expected):
    line = scaled(sub_line(6, 'Cookies', '6 Cookies'), factor)
    assert line.scaled_by != 1  # scale() did scale it: "6 Cookies" is a share of a 24-cookie batch
    assert line_text(line) == expected


def test_unscaled_free_text_sub_recipe_line_still_cannot_be_displayed():
    with pytest.raises(UnknownUnitError):
        display_line(sub_line(6, 'Cookies', '6 Cookies'), AS_ENTERED)


def test_x_on_an_ingredient_line_is_still_an_unknown_unit():
    with pytest.raises(UnknownUnitError):
        display_line(ingredient(2, 'x', '2 x'), AS_ENTERED)
    # Scaled, it is a free-text count, not a multiple: 2 x 1.25 = 2.5, "2½ x", not "2.5×".
    assert line_text(scaled(ingredient(2, 'x', '2'), 1.25)) == '2½ x'


@pytest.mark.parametrize('unit', ['×', 'batch', 'Recipes', 'times', None, ' '])
def test_spelled_or_bare_multiple_shows_as_times(unit):
    # "½ batch" x 1.5 = 0.75x; a bare "½" on a sub-recipe line is a multiple too, not half a piece.
    assert line_text(scaled(sub_line(0.5, unit, '½'), 1.5)) == '0.75×'


# --- dual units: the parenthesised amount stored --------------------------------------------------


def test_parenthesised_amount_stored_is_shown_from_the_quantity():
    # "1 stick (113g)" stored as 113 g, x 2 = 226 g.
    assert line_text(scaled(ingredient(113, 'g', '1 stick (113g)'), 2)) == '226 g'


def test_leading_range_is_still_read_when_it_is_the_stored_amount():
    # Stored as 2 cups: the range 1-2 cups is the stored amount; x 1.5 = 1½-3 cups.
    assert line_text(scaled(ingredient(2, 'cup', '1-2 cups (475 ml)'), 1.5)) == '1½–3 cups'


@pytest.mark.parametrize(
    ('factor', 'text'),
    [(3, '3\u00d7'), (0.75, '0.75\u00d7'), (2.5, '2.5\u00d7'), (0.005, '0.01\u00d7'), (0.002, '<0.01\u00d7')],
)
def test_display_multiple_shows_a_factor_to_a_hundredth(factor, text):
    # 0.005 rounds half up to 0.01; 0.002 rounds to 0, which would hide a real amount.
    assert display_multiple(factor).text == text


def test_a_scaled_free_text_range_keeps_both_ends():
    # Half of "2-4 sprigs" (a step's share of it): 1 to 2 sprigs, as a range in a known unit keeps both ends.
    half = IngredientLine(id='l-thyme', position=0, quantity_text='2-4', quantity=2.0, unit='sprigs', scaled_by=0.5)
    shown = display_line(half, AS_ENTERED)
    assert shown.text == '1\u20132 sprigs'
    assert (shown.low.amount, shown.high.amount) == (1.0, 2.0)


# ---- servings (#75): whole numbers, rounded down, never more than the amount gives ----


@pytest.mark.parametrize(
    ('low', 'high', 'expected'),
    [
        (8, None, '8'),
        (8, 10, '8–10'),
        (12, 15, '12–15'),  # 8-10 at x1.5
        (4, 4, '4'),  # equal ends are one number
        (12.5, None, '12'),  # 8.33... x 1.5: half a serving is not a serving
        (2.4, 3.0, '2–3'),  # 8-10 x 0.3
        (4.9999999999, 6.2, '5–6'),  # whole up to float error: 6 x (5/6) is 5, not 4
        (5.5, 5.9, '5'),  # both ends round down to 5
        (0.4, 1.5, 'up to 1'),  # the low end is under one serving: only the high end can be claimed
        (0.6, None, 'less than 1'),
        (0.3, 0.75, 'less than 1'),
        (None, None, None),
    ],
)
def test_servings_display_as_whole_numbers_rounded_down(low, high, expected):
    assert display_servings(low, high) == expected


@pytest.mark.parametrize(
    ('low', 'high', 'expected'),
    [
        (12.5, None, (12, None)),
        (2.4, 3.0, (2, 3)),
        (4.9999999999, 6.2, (5, 6)),
        (0.6, None, (0, None)),  # under one serving: 0, never rounded up to 1
        (5.5, 5.9, (5, None)),  # equal once rounded: one number, as display shows it
        (4, 4, (4, None)),
        (None, None, (None, None)),
    ],
)
def test_whole_servings_round_each_end_down_and_collapse_equal_ends(low, high, expected):
    assert whole_servings(low, high) == expected


# ---- count first (#67): "3 large eggs (150 g)" for an ingredient shown as a count ----
#
# Grams are worked out by hand from the weight per item passed in (50 g, the US large egg).

EGG_G = 50.0


def test_a_bare_count_is_shown_count_first_with_its_grams():
    # 3 x 50 g = 150 g; a bare count keeps no unit label, the name supplies the noun.
    shown = display_count_first(ingredient(3, None, '3'), weight_per_item=EGG_G)
    assert shown is not None
    assert shown.count.text == '3'
    assert shown.weight.text == '150 g'
    assert shown.count.note is None and shown.weight.note is None


def test_a_count_in_eggs_keeps_its_unit_label():
    shown = display_count_first(ingredient(2, 'eggs', '2'), weight_per_item=EGG_G)
    assert (shown.count.text, shown.weight.text) == ('2 eggs', '100 g')


def test_a_scaled_count_is_rounded_as_a_count_and_its_grams_follow_the_scaled_amount():
    # 3 eggs x 1.5 = 4.5 eggs -> "4½ eggs"; 4.5 x 50 g = 225 g.
    shown = display_count_first(scaled(ingredient(3, 'egg', '3'), 1.5), weight_per_item=EGG_G)
    assert (shown.count.text, shown.weight.text) == ('4\u00bd eggs', '225 g')


def test_a_count_range_shows_both_ends_in_each_form():
    # 2-3 eggs: 2 x 50 = 100 g, 3 x 50 = 150 g.
    shown = display_count_first(ingredient(3, 'egg', '2-3'), weight_per_item=EGG_G)
    assert isinstance(shown.count, DisplayRange) and isinstance(shown.weight, DisplayRange)
    assert (shown.count.text, shown.weight.text) == ('2\u20133 eggs', '100\u2013150 g')


def test_a_line_typed_in_grams_is_not_shown_count_first():
    assert display_count_first(ingredient(150, 'g', '150'), weight_per_item=EGG_G) is None


def test_a_line_typed_in_a_volume_is_not_shown_count_first():
    assert display_count_first(ingredient(0.5, 'cup', '1/2'), weight_per_item=EGG_G) is None


def test_a_count_whose_weight_is_unknown_is_not_shown_count_first():
    # No weight per item: the caller shows it as today, as entered with its note.
    assert display_count_first(ingredient(3, None, '3'), weight_per_item=None) is None


def test_an_unmeasured_line_is_not_shown_count_first():
    assert display_count_first(ingredient(None, None, 'to taste'), weight_per_item=EGG_G) is None


def test_a_free_text_unit_is_not_shown_count_first():
    assert display_count_first(ingredient(2, 'handfuls', '2'), weight_per_item=EGG_G) is None


# --- a typed amount that already names its free-text unit (#148) --------------------------------


@pytest.mark.parametrize(
    ('typed', 'unit', 'expected'),
    [
        ('2', 'sprigs', '2 sprigs'),  # the number alone: the unit follows it
        ('2 sprigs', 'sprigs', '2 sprigs'),  # already says it: not "2 sprigs sprigs"
        ('3 handfuls', 'handfuls', '3 handfuls'),
        ('1 sprig', 'sprigs', '1 sprig'),  # singular typed, plural unit: one word, as typed
        ('2 sprigs', 'sprig', '2 sprigs'),  # and the other way round
        ('2-3 sprigs', 'sprigs', '2-3 sprigs'),  # a range, kept as typed
        ('2 Sprigs', 'sprigs', '2 Sprigs'),  # case folded
        ('2 bay leaves', 'bay leaf', '2 bay leaves'),  # an irregular plural, a unit of two words
        ('2 bunches', 'bunch', '2 bunches'),
        ('2 small', 'sprigs', '2 small sprigs'),  # other words: the unit still follows
        ('2 sprigs', None, '2 sprigs'),  # no unit
        ('2', '  ', '2'),  # a blank unit
    ],
)
def test_a_typed_amount_names_its_unit_once(typed, unit, expected):
    assert typed_amount(typed, unit) == expected


@pytest.mark.parametrize(
    ('typed', 'unit', 'quantity', 'expected'),
    [
        # The parser stores the typed words with the unit table's id: the words already name it, so they stand alone.
        ('1 cup', 'us_cup', 1, '1 cup'),
        ('2 tablespoons', 'us_tbsp', 2, '2 tablespoons'),
        ('2 oz.', 'oz', 2, '2 oz.'),  # its full stop aside
        ('2 fl oz', 'us_fl_oz', 2, '2 fl oz'),  # "fl oz" is the volume, not "oz" the weight
        ('150 g', 'g', 150, '150 g'),
        ('1 cup', 'uk_cup', 1, '1 cup'),  # a cup, as the cook wrote it: the line's own unit says which
        # A number alone takes the unit's label, never its id: singular at 1 or less, else plural.
        ('1', 'us_cup', 1, '1 cup'),
        ('2', 'us_cup', 2, '2 cups'),
        ('1/2', 'uk_cup', 0.5, '1/2 UK cup'),
        ('2-3', 'us_tbsp', 3, '2-3 tbsp'),
        ('250', 'g', 250, '250 g'),
        # A bracketed amount in another unit does not name the line's own.
        ('1 (113 g)', 'stick', 1, '1 (113 g) stick'),
        ('2 (sprigs)', 'sprigs', 2, '2 (sprigs)'),  # free text in brackets, its brackets aside
    ],
)
def test_a_typed_amount_names_a_known_unit_once_by_its_label(typed, unit, quantity, expected):
    assert typed_amount(typed, unit, quantity) == expected


@pytest.mark.parametrize(
    ('line', 'factor', 'expected'),
    [
        (ingredient(2, 'sprigs', '2 sprigs'), 1.5, '3 sprigs'),  # 2 x 1.5 = 3, rebuilt from the number
        (ingredient(3, 'handfuls', '3 handfuls'), 1.5, '4½ handfuls'),  # 3 x 1.5 = 4.5
        (ingredient(1, 'sprigs', '1 sprig'), 1.5, '1½ sprigs'),  # 1 x 1.5 = 1.5, in the line's unit
        (ingredient(3, 'sprigs', '2-3 sprigs'), 1.5, '3–4½ sprigs'),  # 2 x 1.5 = 3, 3 x 1.5 = 4.5
    ],
)
def test_a_scaled_amount_typed_with_its_unit_names_it_once(line, factor, expected):
    assert line_text(scaled(line, factor)) == expected


# --- the Israeli cup and spoons (#181) -----------------------------------------------------------


@pytest.mark.parametrize(
    ('typed', 'unit', 'quantity', 'expected'),
    [
        # Hebrew words name the line's unit: shown as the cook wrote them.
        ('1 כוס', 'il_cup', 1, '1 כוס'),
        ('חצי כוס', 'il_cup', 0.5, 'חצי כוס'),
        ('כוס וחצי', 'il_cup', 1.5, 'כוס וחצי'),
        ('2 כפות', 'il_tbsp', 2, '2 כפות'),
        ('1 cup', 'il_cup', 1, '1 cup'),  # an English word for it, the line's unit saying which cup
        # A number alone takes the label: an Israeli cup is said to be one; its spoons are a cook's tbsp and tsp.
        ('1', 'il_cup', 1, '1 Israeli cup'),
        ('2', 'il_cup', 2, '2 Israeli cups'),
        ('2', 'il_tbsp', 2, '2 tbsp'),
        ('1/2', 'il_tsp', 0.5, '1/2 tsp'),
    ],
)
def test_a_typed_israeli_amount_names_its_unit_once(typed, unit, quantity, expected):
    assert typed_amount(typed, unit, quantity) == expected


@pytest.mark.parametrize(
    ('quantity', 'unit', 'text', 'factor', 'expected'),
    [
        (1.5, 'il_cup', 'כוס וחצי', 2, '3 Israeli cups'),  # 1½ x 2 = 3
        (0.5, 'il_cup', 'חצי כוס', 1.5, '\u00be Israeli cup'),  # ½ x 1.5 = ¾, a cup fraction
        (1, 'il_tbsp', '1 כף', 1.5, '1\u00bd tbsp'),  # 1 x 1.5 = 1½
    ],
)
def test_a_scaled_israeli_amount_is_shown_by_its_label(quantity, unit, text, factor, expected):
    result = display_line(scaled(ingredient(quantity, unit, text), factor), AS_ENTERED)
    assert result.text == expected


def test_an_israeli_cup_shows_as_240_ml_under_metric_volume():
    # 1½ Israeli cups = 1.5 x 240 = 360 ml.
    assert display_line(ingredient(1.5, 'il_cup', 'כוס וחצי'), METRIC_VOLUME).text == '360 ml'


# --- absurdly large amounts (#327) -------------------------------------------------------------


@pytest.mark.parametrize(
    ('amount', 'unit', 'preference', 'kwargs', 'expected'),
    [
        (999_999_999_999_999, 'cup', AS_ENTERED, {}, '999999999999999 cups'),  # the last written out
        (1e15, 'cup', AS_ENTERED, {}, '1e+15 cups'),
        (1e27, 'g', AS_ENTERED, {}, '1e+24 kg'),  # past the 28 digits Decimal keeps
        (1e308, 'kg', METRIC_WEIGHT, {}, '1e+308 kg'),  # 1e311 g is more than a float holds: as entered
        (1e308, 'egg', METRIC_WEIGHT, {'weight_per_item': 50}, '1e+308 eggs'),  # 5e309 g is too
        (1e308, 'ml', METRIC_WEIGHT, {'density': 0.5}, '5e+304 kg'),
    ],
)
def test_an_absurdly_large_amount_is_shown_with_an_exponent(amount, unit, preference, kwargs, expected):
    assert text(amount, unit, preference, **kwargs) == expected


def test_a_count_whose_weight_is_too_large_is_not_shown_count_first():
    assert display_count_first(ingredient(1e308, 'egg', None), weight_per_item=50) is None
    # 1e300 x 50 g = 5e301 g = 5e298 kg.
    shown = display_count_first(ingredient(1e300, 'egg', None), weight_per_item=50)
    assert (shown.count.text, shown.weight.text) == ('1e+300 eggs', '5e+298 kg')


@pytest.mark.parametrize(
    ('pounds', 'shown'),
    [
        (0.125, '2 oz'),  # not ¼ lb, twice as much
        (1 / 3, '5¼ oz'),  # 5.33
        (0.9, '14½ oz'),  # 14.4
        (0.01, '¼ oz'),  # 0.16
        (0.005, '<¼ oz'),  # 0.08
        (0.25, '¼ lb'),
        (0.5, '½ lb'),
        (0.75, '¾ lb'),
        (1.0, '1 lb'),
    ],
)
def test_under_a_pound_only_a_quarter_a_half_and_three_quarters_are_in_pounds(pounds, shown):
    assert text(pounds, 'lb', AS_ENTERED) == shown


def test_a_range_under_a_pound_has_both_ends_in_one_unit():
    def shown(typed, high):
        return display_line(
            IngredientLine(id='l', position=0, quantity_text=typed, quantity=high, unit='lb'), AS_ENTERED
        )

    assert shown('1/8-1/4', 0.25).text == '2\u20134 oz'
    assert shown('1/4-1/2', 0.5).text == '¼\u2013½ lb'
    assert shown('1/2-1', 1).text == '½\u20131 lb'


# ---- an amount typed in two units ----


@pytest.mark.parametrize(
    ('typed', 'unit', 'quantity', 'scaled_by', 'shown'),
    [
        ('1 lb 2 oz', 'lb', 1.125, 1, '1 lb 2 oz'),
        ('1 lb 2 oz', 'lb', 1.125, 2, '2 lb 4 oz'),  # 18 oz x 2 = 36 = 32 + 4
        ('1 lb 2 oz', 'lb', 1.125, 0.5, '9 oz'),
        ('1 lb 8 oz', 'lb', 1.5, 2, '3 lb'),
        ('1 lb 2 oz', 'lb', 1.125, 1 / 3, '6 oz'),
        ('1 lb 2 oz', 'lb', 1.125, 8 / 9, '1 lb'),  # 16 oz, a float error short of the pound
        ('1 cup 2 tbsp', 'us_cup', 1.125, 3, '3 cups 6 tbsp'),
        # As typed until it is scaled: never the first number's fraction in the smaller unit.
        ('1/2 cup 2 tbsp', 'us_cup', 0.625, 1, '1/2 cup 2 tbsp'),
        ('1/3 cup 1 tbsp', 'us_cup', 1 / 3 + 1 / 16, 1, '1/3 cup 1 tbsp'),
        ('1½ lb 3 oz (765 g)', 'lb', 1.6875, 1, '1½ lb 3 oz'),
        ('0 lb 2 oz', 'lb', 0.125, 1, '0 lb 2 oz'),
        # Scaled, in both only where both are exact and the smaller is under 16 of its unit.
        ('1 1/2 cups 1 tbsp', 'us_cup', 1.5625, 2, '3 cups 2 tbsp'),
        ('1/3 cup 1 tbsp', 'us_cup', 1 / 3 + 1 / 16, 3, '1 cup 3 tbsp'),
        ('1/2 cup 2 tbsp', 'us_cup', 0.625, 0.5, '5 tbsp'),
        ('1/3 cup 1 tbsp', 'us_cup', 1 / 3 + 1 / 16, 2, '¾ cup'),  # 12⅔ tbsp is no spoon: 0.79 cup, as one unit shows
        ('1 cup 1/2 tsp', 'us_cup', 1 + 0.5 / 48, 0.75, '¾ cup'),  # 36.375 tsp
        ('1 cup 1 tsp', 'us_cup', 1 + 1 / 48, 1.5, '1½ cups'),  # 1 cup and 25.5 tsp
        ('1½ lb 3 oz', 'lb', 1.6875, 2, '3 lb 6 oz'),
        ('1 lb 2 oz', 'lb', 1.125, 0.33, '6 oz'),  # 5.94 oz, to the quarter ounce; not ¼ lb
        ('2 kg 300 g', 'kg', 2.3, 2, '4 kg 600 g'),
        ('2 kg 300 g', 'kg', 2.3, 1, '2 kg 300 g'),
        ('1 lb 2 oz', 'lb', 1, 1, '1 lb'),  # stored before the two were summed: its number, not its text
    ],
)
def test_an_amount_in_two_units_is_shown_in_both_as_entered(typed, unit, quantity, scaled_by, shown):
    entered = IngredientLine(
        id='l', position=0, quantity_text=typed, quantity=quantity * scaled_by, unit=unit, scaled_by=scaled_by
    )
    assert display_line(entered, AS_ENTERED).text == shown


def test_an_amount_in_two_units_is_converted_as_one():
    entered = IngredientLine(id='l', position=0, quantity_text='1 lb 2 oz', quantity=1.125, unit='lb')
    assert display_line(entered, METRIC_WEIGHT).text == '510 g'  # 18 x 28.349523125 = 510.29
    kilos = IngredientLine(id='l', position=0, quantity_text='2 kg 300 g', quantity=2.3, unit='kg')
    assert display_line(kilos, METRIC_WEIGHT).text == '2.3 kg'
