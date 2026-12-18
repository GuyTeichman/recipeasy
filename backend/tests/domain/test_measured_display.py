"""Tests for the baker's display (#169): pour, weigh or count, with spoons and grams for small amounts.

Expected values are worked out by hand from the exact unit definitions and the seeded USDA densities:
  1 US tsp = 4.92892159375 ml, 1 US tbsp = 14.78676478125 ml, 1 US cup = 236.5882365 ml;
  vanilla extract 0.879 g/ml, baking powder 0.933, whole milk 1.031, honey 1.433, all-purpose flour 0.528,
  salt 1.234. Grams are rounded by the display's own rules (10 g and up: whole; 1 to 10 g: nearest 0.5).
"""

import pytest

from recipeasy.domain.catalogue import MeasuredAs
from recipeasy.domain.display import DisplayNote, display_measured
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.scaling import scale

POUR, WEIGH, COUNT = MeasuredAs.POUR, MeasuredAs.WEIGH, MeasuredAs.COUNT
VANILLA, BAKING_POWDER, MILK, HONEY, FLOUR, SALT = 0.879, 0.933, 1.031, 1.433, 0.528, 1.234


def line(quantity, unit, text=None):
    return IngredientLine(id='l-1', position=0, quantity_text=text, quantity=quantity, unit=unit)


def shown(the_line, measured_as, density=None, **kwargs):
    """(text, grams beside it, note) as the baker's display gives them."""
    found = display_measured(the_line, measured_as, density=density, **kwargs)
    assert found is not None
    return found.shown.text, None if found.weight is None else found.weight.text, found.shown.note


# --- small amounts: a spoon and its grams ---------------------------------------------------------


def test_a_teaspoon_of_vanilla_shows_the_spoon_and_its_grams():
    # 4.929 ml x 0.879 = 4.33 g, nearer 4.5 than 4.
    assert shown(line(1, 'tsp', '1'), POUR, VANILLA) == ('1 tsp', '4.5 g', None)


def test_grams_of_baking_powder_show_the_nearest_spoon_and_the_grams_typed():
    # 3 / 0.933 = 3.215 ml = 0.652 tsp: ¾ tsp is 0.098 tsp away (15 %, within 20 %), ½ tsp 0.152.
    assert shown(line(3, 'g', '3'), WEIGH, BAKING_POWDER) == ('¾ tsp', '3 g', None)


def test_grams_of_a_pourable_liquid_under_a_tablespoon_show_a_spoon():
    # 5 / 1.031 = 4.850 ml = 0.984 tsp: 1 tsp, 1.6 % off.
    assert shown(line(5, 'g', '5'), POUR, MILK) == ('1 tsp', '5 g', None)


def test_a_tablespoon_is_under_the_threshold_and_shows_as_one():
    # 14.787 ml < 15 ml: 3 tsp is shown as 1 tbsp; 14.787 x 0.879 = 13.0 g.
    assert shown(line(1, 'tbsp', '1'), POUR, VANILLA) == ('1 tbsp', '13 g', None)


def test_15_ml_is_not_a_small_amount():
    assert shown(line(15, 'ml', '15'), POUR, VANILLA) == ('15 ml', None, None)


def test_no_spoon_within_tolerance_shows_grams_alone():
    # 2.3 / 1.234 = 1.864 ml = 0.378 tsp: ½ tsp is 32 % off, ¼ tsp 34 %: grams alone, 2.3 -> 2.5 g.
    found = display_measured(line(2.3, 'g', '2.3'), WEIGH, density=SALT)
    assert found is not None
    assert (found.shown.text, found.weight, found.small) == ('2.5 g', None, True)


def test_less_than_an_eighth_of_a_teaspoon_shows_grams_alone():
    # 0.3 / 1.234 = 0.243 ml = 0.049 tsp: ⅛ tsp would be 2½ times it.
    assert shown(line(0.3, 'g', '0.3'), WEIGH, SALT) == ('0.3 g', None, None)


def test_a_small_amount_scaled_down_shows_the_scaled_spoon():
    # 2 tsp x 0.25 = ½ tsp = 2.464 ml; x 0.879 = 2.17 g, nearer 2 than 2.5.
    recipe = Recipe(id='r-1', title='Sample', lines=(line(2, 'tsp', '2'),))
    scaled = scale(recipe, 0.25, leavening_ingredient_ids=frozenset()).recipe.lines[0]
    assert shown(scaled, POUR, VANILLA) == ('½ tsp', '2 g', None)


def test_a_range_of_spoons_shows_both_ends_and_both_weights():
    # 1 tsp = 4.33 g -> 4.5 g; 2 tsp = 9.858 ml (still under 15 ml) = 8.665 g -> 8.5 g.
    assert shown(line(2, 'tsp', '1-2'), POUR, VANILLA) == ('1–2 tsp', '4.5–8.5 g', None)


def test_a_small_volume_with_no_density_stays_as_typed_and_says_why():
    # Almond extract has no sourced density: no grams, so no conversion at all (rule 7).
    assert shown(line(1, 'tsp', '1'), POUR) == ('1 tsp', None, DisplayNote.MISSING_DENSITY)
    assert shown(line(3, 'ml', '3'), POUR) == ('3 ml', None, DisplayNote.MISSING_DENSITY)


def test_spoons_can_be_turned_off_for_a_share_of_a_total_that_has_none():
    assert shown(line(1, 'tsp', '1'), POUR, VANILLA, spoons=False) == ('5 ml', None, None)
    assert shown(line(3, 'g', '3'), WEIGH, BAKING_POWDER, spoons=False) == ('3 g', None, None)


# --- above the threshold: pour in ml, weigh in grams ------------------------------------------


def test_milk_in_millilitres_stays_in_millilitres():
    assert shown(line(250, 'ml', '250'), POUR, MILK) == ('250 ml', None, None)


def test_milk_in_grams_is_poured_in_millilitres():
    # 500 / 1.031 = 484.97 ml.
    assert shown(line(500, 'g', '500'), POUR, MILK) == ('485 ml', None, None)


def test_a_pourable_liquid_in_grams_with_no_density_stays_in_grams():
    assert shown(line(50, 'g', '50'), POUR) == ('50 g', None, None)


def test_a_pourable_liquid_with_no_density_stays_in_millilitres():
    assert shown(line(20, 'ml', '20'), POUR) == ('20 ml', None, None)


def test_honey_in_grams_stays_in_grams():
    assert shown(line(100, 'g', '100'), WEIGH, HONEY) == ('100 g', None, None)


def test_honey_by_volume_is_weighed():
    # 200 x 1.433 = 286.6 g.
    assert shown(line(200, 'ml', '200'), WEIGH, HONEY) == ('287 g', None, None)


def test_a_large_weighed_amount_stays_in_grams():
    # 2 cups = 473.18 ml x 0.528 = 249.84 g.
    assert shown(line(2, 'cup', '2'), WEIGH, FLOUR) == ('250 g', None, None)


def test_a_weighed_volume_with_no_density_stays_as_typed_and_says_why():
    assert shown(line(1, 'cup', '1'), WEIGH) == ('1 cup', None, DisplayNote.MISSING_DENSITY)


def test_a_count_is_weighed_by_its_weight_per_item():
    # Not a volume or a weight, so no spoon: 2 x 50 g.
    assert shown(line(2, None, '2'), COUNT, 1.027, weight_per_item=50.0) == ('100 g', None, None)


def test_an_unmeasured_line_has_nothing_to_show():
    assert display_measured(line(None, None, 'to taste'), POUR, density=MILK) is None


@pytest.mark.parametrize('measured_as', [POUR, WEIGH, COUNT])
def test_a_sub_recipe_multiple_is_shown_as_times_the_batch(measured_as):
    sub_recipe = IngredientLine(id='l-1', position=0, quantity_text='2', quantity=2, unit='x', sub_recipe_id='r-2')
    assert shown(sub_recipe, measured_as) == ('2×', None, None)


def test_a_spoon_exactly_at_the_tolerance_is_shown():
    # ⅝ tsp is 20 % from both ½ and ¾ tsp: on the edge, so a spoon is shown, the smaller on the tie. Through a
    # density (here a weight) the ratio may land a float error either side of 20 %: it is still on the edge.
    assert shown(line(0.625, 'tsp', '0.625'), POUR, VANILLA)[0] == '½ tsp'
    grams = 0.625 * 4.92892159375 * VANILLA
    assert shown(line(grams, 'g', str(grams)), POUR, VANILLA)[0] == '½ tsp'
    # Just past it, between ¼ and ½ tsp: 0.375 tsp is 33 % from either, so grams alone.
    assert shown(line(0.375, 'tsp', '0.375'), POUR, VANILLA)[1] is None
