"""Tests for the baker's display (#169): pour, weigh or count, with spoons and grams for small amounts.

Expected values are worked out by hand from the exact unit definitions and the seeded USDA densities:
  1 US tsp = 4.92892159375 ml, 1 US tbsp = 14.78676478125 ml, 1 US cup = 236.5882365 ml;
  vanilla extract 0.879 g/ml, baking powder 0.933, whole milk 1.031, honey 1.433, all-purpose flour 0.528,
  salt 1.234. Grams are rounded by the display's own rules (10 g and up: whole; 1 to 10 g: nearest 0.5).
"""

import pytest

from recipeasy.domain.catalogue import MeasuredAs
from recipeasy.domain.display import DisplayNote, DisplayPreference, display_count_first, display_measured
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


@pytest.mark.parametrize(
    ('quantity', 'unit'),
    [(1, 'כף'), (1, 'cuillère à soupe'), (3, 'כפיות')],  # 15 ml each, where 1 US tbsp is 14.787 ml
)
def test_a_tablespoon_of_15_ml_shows_as_one_too(quantity, unit):
    # Sugar at 0.845 g/ml: 15 ml is 12.675 g -> 13 g; 15 / 4.929 = 3.04 tsp, so the nearest spoon is 3 tsp = 1 tbsp.
    assert shown(line(quantity, unit), WEIGH, 0.845) == ('1 tbsp', '13 g', None)
    assert shown(line(quantity, unit), WEIGH, 0.845, preference=DisplayPreference.IMPERIAL) == ('1 tbsp', None, None)


def test_a_sixth_of_six_15_ml_tablespoons_shows_as_one():
    recipe = Recipe(id='r-1', title='Sample', lines=(line(6, 'כף', '6'),))
    scaled = scale(recipe, 1 / 6, leavening_ingredient_ids=frozenset()).recipe.lines[0]
    assert shown(scaled, WEIGH, 0.845) == ('1 tbsp', '13 g', None)


def test_more_than_a_tablespoon_of_15_ml_is_not_a_small_amount():
    # 1.25 x 15 = 18.75 ml x 0.845 = 15.84 g -> 16 g.
    assert shown(line(1.25, 'כף'), WEIGH, 0.845) == ('16 g', None, None)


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


# --- Imperial (#169 follow-up): the same rule in ounces, pounds, US cups and spoons ------------------------------
#
# 1 oz = 28.349523125 g, 1 lb = 16 oz, 1 US cup = 236.5882365 ml, 1 US fl oz = 29.5735295625 ml. Ounces are rounded
# to 0.1 (half up); a cup is shown when one of ¼ ⅓ ½ ⅔ ¾ (or whole) is within 10 %, else fluid ounces.

IMPERIAL = DisplayPreference.IMPERIAL


def imperial(the_line, measured_as, density=None, **kwargs):
    return shown(the_line, measured_as, density, preference=IMPERIAL, **kwargs)


def test_flour_is_weighed_in_ounces():
    # 250 / 28.3495 = 8.818 oz.
    assert imperial(line(250, 'g', '250'), WEIGH, FLOUR) == ('8.8 oz', None, None)


def test_a_pound_and_over_is_pounds_and_ounces():
    # 1000 g = 35.274 oz -> 35.3 = 2 lb 3.3 oz; 453.59237 g is 16.0 oz exactly: 1 lb.
    assert imperial(line(1000, 'g', '1000'), WEIGH, FLOUR) == ('2 lb 3.3 oz', None, None)
    assert imperial(line(1, 'lb', '1'), WEIGH, FLOUR) == ('1 lb', None, None)
    # 500 g = 17.637 oz -> 17.6 = 1 lb 1.6 oz.
    assert imperial(line(500, 'g', '500'), WEIGH) == ('1 lb 1.6 oz', None, None)


def test_flour_by_volume_is_weighed_in_ounces():
    # 2 cups = 473.18 ml x 0.528 = 249.84 g = 8.813 oz.
    assert imperial(line(2, 'cup', '2'), WEIGH, FLOUR) == ('8.8 oz', None, None)


def test_honey_is_weighed_in_ounces():
    # 100 g = 3.527 oz; 200 ml x 1.433 = 286.6 g = 10.110 oz.
    assert imperial(line(100, 'g', '100'), WEIGH, HONEY) == ('3.5 oz', None, None)
    assert imperial(line(200, 'ml', '200'), WEIGH, HONEY) == ('10.1 oz', None, None)


def test_milk_is_poured_in_cups():
    # 240 ml = 1.014 cups; 250 ml = 1.057 cups (5.7 % over 1 cup, within 10 %); 500 g / 1.031 = 484.97 ml = 2.050 cups.
    assert imperial(line(240, 'ml', '240'), POUR, MILK) == ('1 cup', None, None)
    assert imperial(line(250, 'ml', '250'), POUR, MILK) == ('1 cup', None, None)
    assert imperial(line(500, 'g', '500'), POUR, MILK) == ('2 cups', None, None)
    # 80 ml = 0.338 cups: ⅓ cup, 1.4 % off.
    assert imperial(line(80, 'ml', '80'), POUR, MILK) == ('⅓ cup', None, None)


def test_a_volume_no_cup_fits_is_poured_in_fluid_ounces():
    # 207 ml = 0.875 cups: ¾ and 1 cup are both 14 % off. 207 / 29.5735 = 7.0 fl oz.
    assert imperial(line(207, 'ml', '207'), POUR, MILK) == ('7 fl oz', None, None)
    # 20 ml of almond extract (no density: a volume needs none) = 0.68 fl oz -> 0.7.
    assert imperial(line(20, 'ml', '20'), POUR) == ('0.7 fl oz', None, None)


def test_a_poured_range_shows_cups_at_both_ends():
    # 250 ml = 1 cup (as above); 300 ml = 1.268 cups: 1¼, 1.4 % off.
    assert imperial(line(300, 'ml', '250-300'), POUR, MILK) == ('1–1¼ cups', None, None)


def test_a_small_amount_shows_the_spoon_alone():
    # The spoons as in Metric; ounces at this size (0.15 oz) would mean nothing to a cook, so none are shown.
    assert imperial(line(1, 'tsp', '1'), POUR, VANILLA) == ('1 tsp', None, None)
    assert imperial(line(3, 'g', '3'), WEIGH, BAKING_POWDER) == ('¾ tsp', None, None)


def test_a_small_amount_with_no_spoon_shows_ounces_to_one_decimal():
    # 2.3 g salt: no spoon within 20 % (as in Metric); 2.3 / 28.3495 = 0.081 oz -> 0.1 oz.
    assert imperial(line(2.3, 'g', '2.3'), WEIGH, SALT) == ('0.1 oz', None, None)


def test_a_scaled_amount_is_converted_at_its_scaled_size():
    # 2 cups flour x 1.5 = 3 cups = 709.76 ml x 0.528 = 374.76 g = 13.219 oz; 1 cup milk x 0.5 = ½ cup.
    flour = scale(
        Recipe(id='r-1', title='Sample', lines=(line(2, 'cup', '2'),)), 1.5, leavening_ingredient_ids=frozenset()
    )
    assert imperial(flour.recipe.lines[0], WEIGH, FLOUR) == ('13.2 oz', None, None)
    milk = scale(
        Recipe(id='r-2', title='Sample', lines=(line(1, 'cup', '1'),)), 0.5, leavening_ingredient_ids=frozenset()
    )
    assert imperial(milk.recipe.lines[0], POUR, MILK) == ('½ cup', None, None)


def test_imperial_never_converts_without_a_ratio():
    # As in Metric: a small volume with no density stays as typed with its note, a weighed volume with none too,
    # and a count with no weight per item.
    assert imperial(line(1, 'tsp', '1'), POUR) == ('1 tsp', None, DisplayNote.MISSING_DENSITY)
    assert imperial(line(1, 'cup', '1'), WEIGH) == ('1 cup', None, DisplayNote.MISSING_DENSITY)
    assert imperial(line(2, None, '2'), WEIGH) == ('2', None, DisplayNote.MISSING_WEIGHT_PER_ITEM)
    # A poured weight with no density: its weight in ounces, which needs no ratio.
    assert imperial(line(50, 'g', '50'), POUR) == ('1.8 oz', None, None)


def test_a_count_with_a_weight_is_weighed_in_ounces():
    # 2 x 50 g = 100 g = 3.527 oz.
    assert imperial(line(2, None, '2'), WEIGH, weight_per_item=50.0) == ('3.5 oz', None, None)


def test_count_first_gives_the_weight_in_ounces():
    # 3 x 50 g = 150 g = 5.291 oz.
    found = display_count_first(line(3, None, '3'), weight_per_item=50.0, preference=IMPERIAL)
    assert found is not None
    assert (found.count.text, found.weight.text) == ('3', '5.3 oz')


def test_a_range_below_the_smallest_ounce_step_says_no_more_than_it():
    # 1-3 g, no density: 0.035 oz -> "<0.1", 0.106 oz -> 0.1. Not "<0.1–0.1 oz": as display_line collapses it.
    assert imperial(line(3, 'g', '1-3'), WEIGH) == ('0.1 oz', None, None)
