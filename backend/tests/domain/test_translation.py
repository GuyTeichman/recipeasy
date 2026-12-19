"""Translating counted eggs into the cook's own (#67, PR 5): `translate_count` and `translate_line`.

Every expected value is worked out by hand from the addendum's tables, with the stored weights:
US egg S/M/L/XL 38/44/50/56 g, white L 33 g, yolk L 17 g; EU egg M/L 51/60 g, white M/L 34/40 g,
yolk M/L 17/20 g; and a 5 % tolerance. Each size's count is the grams over its weight, rounded to a
whole egg; a candidate is kept if its weight is within 5 % of the grams, inclusive.
"""

import pytest

from recipeasy.domain.catalogue import Ingredient, ItemSize, ItemWeight, MeasuredAs
from recipeasy.domain.recipe import IngredientLine
from recipeasy.domain.translation import (
    Translation,
    count_text,
    region_tag,
    translate_count,
    translate_line,
    translate_total,
)

S, M, L, XL, EACH = ItemSize.S, ItemSize.M, ItemSize.L, ItemSize.XL, ItemSize.EACH

US_EGG = {S: 38.0, M: 44.0, L: 50.0, XL: 56.0}
EU_EGG = {M: 51.0, L: 60.0}
EU_WHITE = {M: 34.0, L: 40.0}
US_WHITE = {L: 33.0}


# --- translate_count: the addendum's table ----------------------------------------------------


@pytest.mark.parametrize(
    ('grams', 'weights', 'expected'),
    [
        # 1 large (US), EU kitchen: M 1 x 51 = 51 (+2 %); L 0.83 -> 1 x 60 = 60 (+20 %).
        (50, EU_EGG, Translation(1, M, 51)),
        # 3 large (US) = 150 g: M 2.94 -> 3 x 51 = 153 (+2 %); L 2.5 is no whole egg, 2 or 3 L is 20 % off.
        (150, EU_EGG, Translation(3, M, 153)),
        # 6 large (US) = 300 g: L 5 x 60 = 300 (0 %) beats M 5.88 -> 6 x 51 = 306 (+2 %).
        (300, EU_EGG, Translation(5, L, 300)),
        # 2 large (EU) = 120 g, US kitchen: S 3.16 -> 3 x 38 = 114, exactly -5 %, inside the limit.
        # (M 3 x 44 = 132, +10 %; L 2 x 50 = 100, -17 %; XL 2 x 56 = 112, -7 %.)
        (120, US_EGG, Translation(3, S, 114)),
        # 3 medium (EU) = 153 g, US kitchen: L 3 x 50 = 150 (-2 %), the cook's usual large egg.
        # (4 S is 152 g, -0.7 %, closer; but the default size wins whenever it fits: see translate_count.)
        (153, US_EGG, Translation(3, L, 150)),
        # Whites, EU kitchen: "4 egg whites" (US) = 132 g. L 3.3 -> 3 x 40 = 120 (-9 %); M 3.88 -> 4 x 34 = 136 (+3 %).
        (132, EU_WHITE, Translation(4, M, 136)),
        # "120 g egg white": L 3 x 40 = 120, exact.
        (120, EU_WHITE, Translation(3, L, 120)),
    ],
)
def test_translates_to_the_closest_whole_count_within_five_percent(grams, weights, expected):
    assert translate_count(grams, weights, default_size=L) == expected


@pytest.mark.parametrize(
    ('grams', 'weights'),
    [
        # 2 extra-large (US) = 112 g: M 2 x 51 = 102 (-9 %), L 2 x 60 = 120 (+7 %). Neither is close enough.
        (112, EU_EGG),
        # "90 g egg white": L 2 x 40 = 80 (-11 %), M 2.65 -> 3 x 34 = 102 (+13 %).
        (90, EU_WHITE),
        # 20 g of egg rounds to no egg at all in any size: a count of 0 is never a translation.
        (20, EU_EGG),
        # No weights for the kitchen: nothing to translate to.
        (150, {}),
        # Nothing to translate.
        (0, EU_EGG),
    ],
)
def test_no_translation_without_a_close_enough_whole_count(grams, weights):
    assert translate_count(grams, weights, default_size=L) is None


def test_the_default_size_wins_whenever_it_fits_even_if_another_is_closer():
    # 153 g, US kitchen: 4 S = 152 g (-0.7 %) is closer than 3 L = 150 g (-2 %), but L fits, so L.
    # The addendum's table is the intended rule ("L first"); its "smallest error" wording was not.
    translated = translate_count(153, US_EGG, default_size=L)
    assert translated == Translation(3, L, 150)
    assert translated != Translation(4, S, 152)


def test_a_us_kitchen_translates_whites_to_large_only():
    # US whites have only an L weight, 33 g. EU "3 medium whites" = 102 g: 3.09 -> 3 x 33 = 99 (-3 %).
    assert translate_count(102, US_WHITE, default_size=L) == Translation(3, L, 99)
    # EU "2 large whites" = 80 g: 2.42 -> 2 x 33 = 66 (-17.5 %). No M to fall back on: none.
    assert translate_count(80, US_WHITE, default_size=L) is None


def test_the_tolerance_is_a_parameter():
    # 112 g at 10 %: L 2 x 60 = 120 (+7.1 %) fits; M 2 x 51 = 102 (-8.9 %) fits too, but further off.
    assert translate_count(112, EU_EGG, tolerance=0.10, default_size=L) == Translation(2, L, 120)


def test_without_the_default_size_fitting_the_smallest_error_wins_and_a_tie_goes_to_the_default():
    # No L, so the closest: 100 g at S 40 / M 25 -> 2.5 -> 3 x 40 = 120 (+20 %) is out; 4 x 25 = 100 exact.
    assert translate_count(100, {S: 40.0, M: 25.0}, default_size=L) == Translation(4, M, 100)
    # A tie (both 0 % off): the default size wins whatever the order.
    assert translate_count(100, {M: 25.0, L: 50.0}, default_size=M) == Translation(4, M, 100)
    assert translate_count(100, {L: 50.0, M: 25.0}, default_size=L) == Translation(2, L, 100)


# --- translate_line: which lines translate ------------------------------------------------------


def _weights(table):
    return {key: ItemWeight(grams) for key, grams in table.items()}


EGG = Ingredient(
    id='egg',
    name='Sample egg',
    default_item_size=L,
    measured_as=MeasuredAs.COUNT,
    item_weights=_weights({(S, 'us'): 38, (M, 'us'): 44, (L, 'us'): 50, (XL, 'us'): 56, (M, 'eu'): 51, (L, 'eu'): 60}),
)


def line(quantity, unit=None, item_size=None, *, quantity_text=None, scaled_by=1.0):
    return IngredientLine(
        id='line',
        position=0,
        quantity_text=quantity_text if quantity_text is not None else f'{quantity:g}',
        quantity=quantity,
        unit=unit,
        item_size=item_size,
        scaled_by=scaled_by,
        ingredient_id='egg',
        ingredient_name='Sample egg',
    )


def test_a_us_count_translates_in_an_eu_kitchen():
    # "3 large eggs" (US) = 150 g -> 3 medium (153 g).
    assert translate_line(line(3, item_size=L), EGG, region='us', kitchen='eu') == Translation(3, M, 153)
    # Unsized "6 eggs": the default size, L, US 50 g = 300 g -> 5 large (300 g).
    assert translate_line(line(6, 'eggs'), EGG, region='us', kitchen='eu') == Translation(5, L, 300)


def test_an_eu_count_translates_in_a_us_kitchen():
    # "2 large eggs" (EU) = 120 g -> 3 small (114 g).
    assert translate_line(line(2, item_size=L), EGG, region='eu', kitchen='us') == Translation(3, S, 114)


def test_a_count_with_no_close_size_is_not_translated():
    # "2 extra-large eggs" (US) = 112 g: none in an EU kitchen.
    assert translate_line(line(2, item_size=XL), EGG, region='us', kitchen='eu') is None


def test_a_count_already_in_the_kitchens_eggs_is_not_translated():
    assert translate_line(line(3, item_size=L), EGG, region='eu', kitchen='eu') is None


def test_a_count_from_a_recipe_of_unknown_region_is_not_translated():
    # Its grams are unknown (which egg is meant is unknown), so there is nothing to stand behind.
    assert translate_line(line(3, item_size=L), EGG, region=None, kitchen='eu') is None


def test_nothing_translates_without_a_kitchen_region():
    assert translate_line(line(150, 'g'), EGG, region='us', kitchen=None) is None
    assert translate_line(line(3, item_size=L), EGG, region='us', kitchen=None) is None


def test_a_line_in_grams_translates_whatever_the_recipes_region():
    # "150 g egg" -> 3 medium (153 g), in a recipe of any region or none.
    for region in ('us', 'eu', None):
        assert translate_line(line(150, 'g'), EGG, region=region, kitchen='eu') == Translation(3, M, 153)
    # 0.15 kg is the same 150 g.
    assert translate_line(line(0.15, 'kg'), EGG, region=None, kitchen='eu') == Translation(3, M, 153)


def test_a_scaled_count_translates_from_its_scaled_grams():
    # "3 large eggs" (US) x 1.5 = 4.5 eggs = 225 g. EU: M 4.41 -> 4 x 51 = 204 (-9 %);
    # L 3.75 -> 4 x 60 = 240 (+6.7 %). None fits at 5 %.
    assert translate_line(line(4.5, item_size=L, quantity_text='3', scaled_by=1.5), EGG, 'us', 'eu') is None
    # x 2 = 6 large = 300 g -> 5 large (300 g).
    assert translate_line(line(6, item_size=L, quantity_text='3', scaled_by=2), EGG, 'us', 'eu') == Translation(
        5, L, 300
    )


def test_lines_that_are_not_translated():
    # A range: one count cannot stand for both ends.
    assert translate_line(line(3, item_size=L, quantity_text='2-3'), EGG, 'us', 'eu') is None
    # A volume: not typed in grams, and not a count.
    assert translate_line(line(0.5, 'cup'), EGG, 'us', 'eu') is None
    # Unmeasured, and a free-text unit.
    assert translate_line(line(None, quantity_text='some'), EGG, 'us', 'eu') is None
    assert translate_line(line(2, 'handfuls'), EGG, 'us', 'eu') is None
    # An ingredient not shown as a count.
    plain = Ingredient(id='egg', name='Sample egg', item_weights=EGG.item_weights, default_item_size=L)
    assert translate_line(line(150, 'g'), plain, 'us', 'eu') is None


def test_a_count_whose_weight_holds_everywhere_is_not_translated():
    # The cook's own region-free large egg of 52 g: a recipe's "3 large eggs" already means the cook's eggs.
    own = Ingredient(
        id='egg',
        name='Sample egg',
        default_item_size=L,
        measured_as=MeasuredAs.COUNT,
        item_weights=_weights({L: 52, (M, 'eu'): 51}),
    )
    assert translate_line(line(3, item_size=L), own, region='us', kitchen='eu') is None


# --- region_tag: which counts say whose eggs they are -----------------------------------------


def test_a_count_weighed_in_another_region_than_the_kitchens_is_tagged_with_it():
    assert region_tag(line(2, item_size=XL), EGG, region='us', kitchen='eu') == 'us'
    assert region_tag(line(6, 'eggs'), EGG, region='us', kitchen='eu') == 'us'
    assert region_tag(line(2, item_size=L), EGG, region='eu', kitchen='us') == 'eu'
    # A range of counts is still a count from that region.
    assert region_tag(line(3, quantity_text='2-3'), EGG, region='us', kitchen='eu') == 'us'


def test_lines_without_a_region_tag():
    assert region_tag(line(2, item_size=L), EGG, region='eu', kitchen='eu') is None  # the kitchen's own
    assert region_tag(line(2, item_size=L), EGG, region='us', kitchen=None) is None  # no kitchen
    assert region_tag(line(2, item_size=L), EGG, region=None, kitchen='eu') is None  # unknown region
    assert region_tag(line(150, 'g'), EGG, region='us', kitchen='eu') is None  # grams have no region
    # EU has no XL weight: the line is unweighed in an EU recipe, so there is nothing regional to tag.
    assert region_tag(line(1, item_size=XL), EGG, region='eu', kitchen='us') is None


def test_an_ingredient_with_no_weight_for_the_kitchens_region_is_not_translated():
    # Garlic shown as a count, a clove 5 g for every region: "15 g garlic" is 3 cloves, but the kitchen
    # region is about eggs, and garlic's count must not appear or vanish with it.
    garlic = Ingredient(
        id='garlic', name='Sample garlic', measured_as=MeasuredAs.COUNT, item_weights=_weights({EACH: 5})
    )
    assert translate_line(line(15, 'g'), garlic, region='us', kitchen='eu') is None


def test_a_tie_between_two_non_default_sizes_goes_to_the_smaller_and_each_comes_last():
    # 60 g: S 30 x 2 = 60 and EACH 20 x 3 = 60 are both exact; no L. The sized egg wins.
    assert translate_count(60, {EACH: 20.0, S: 30.0}, default_size=L) == Translation(2, S, 60)


# --- translate_total: a summed total, whole first, then a half, then one decimal (#66) -------------


@pytest.mark.parametrize(
    ('grams', 'expected'),
    [
        # A whole count that fits wins, as for a line: 150 g is 3 M (153 g, +2 %), never 2½ L (150 g, 0 %).
        (150, Translation(3, M, 153)),
        # 75 g: whole L 1.25 -> 1 = 60 (-20 %), M 1.47 -> 1 = 51 (-32 %): none. Halves: L 1.25 -> 1½ = 90 (+20 %),
        # M 1.47 -> 1½ = 76.5 (+2 %): 1½ M.
        (75, Translation(1.5, M, 76.5, per_item=2)),
        # 94 g: whole L 1.57 -> 2 = 120 (+28 %), M 1.84 -> 2 = 102 (+8.5 %): none. Halves: L 1.57 -> 1½ = 90
        # (-4.3 %) fits, and L is the default: 1½ L (M 1.84 -> 2 is +8.5 % anyway).
        (94, Translation(1.5, L, 90, per_item=2)),
        # 220 g: whole L 3.67 -> 4 = 240 (+9.1 %), M 4.31 -> 4 = 204 (-7.3 %): none. Halves: L 3.67 -> 3½ = 210
        # (-4.5 %): 3½ L.
        (220, Translation(3.5, L, 210, per_item=2)),
        # 110 g: whole L 1.83 -> 2 = 120 (+9.1 %), M 2.16 -> 2 = 102 (-7.3 %); halves give the same 2 L and 2 M,
        # so no half fits. One decimal: L 1.83 -> 1.8 = 108 (-1.8 %), the default size: 1.8 L.
        (110, Translation(1.8, L, 108, per_item=10)),
        # 20 g: no whole egg; halves L 0.33 -> ½ = 30 (+50 %), M 0.39 -> ½ = 25.5 (+28 %). One decimal is shown
        # whatever its error, the grams beside it: L 0.33 -> 0.3 = 18.
        (20, Translation(0.3, L, 18, per_item=10)),
    ],
)
def test_a_total_is_a_whole_count_else_a_half_else_one_decimal(grams, expected):
    found = translate_total(grams, EU_EGG, default_size=L)
    assert found == expected
    assert found.weight_g == pytest.approx(expected.weight_g)


def test_a_total_too_small_for_a_tenth_of_an_egg_is_not_translated():
    # 2 g: L 0.033 and M 0.039 both round to 0.0 eggs.
    assert translate_total(2, EU_EGG, default_size=L) is None
    assert translate_total(150, {}, default_size=L) is None


@pytest.mark.parametrize(
    ('count', 'text'),
    [(3, '3'), (3.0, '3'), (1.5, '1\u00bd'), (0.5, '\u00bd'), (1.8, '1.8'), (0.3, '0.3'), (12.5, '12\u00bd')],
)
def test_a_count_reads_as_a_whole_a_half_or_one_decimal(count, text):
    assert count_text(count) == text
