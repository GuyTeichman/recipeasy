"""Quantity checks (#143): leavening, salt and yeast judged as a share of the recipe's flour weight.

Every gram figure is worked out by hand from the seeded USDA densities and the unit table, never taken
from the code: a US tsp is 4.92892 ml and a tbsp 14.7868 ml; baking soda and baking powder are
0.933 g/ml, salt 1.234 g/ml, active dry yeast 0.812 g/ml and all-purpose flour 0.528 g/ml. The Israeli
spoons are 5 and 15 ml. All recipes are invented.
"""

import pytest

from recipeasy.domain.quantity_checks import (
    BAKING_POWDER,
    BAKING_SODA,
    FLOUR_IDS,
    RANGES,
    SALT,
    YEAST,
    QuantityCheck,
    WeighedLine,
    check_quantities,
)
from recipeasy.domain.units import get_unit

ALL_PURPOSE = '6739b077-67da-449a-8c97-5a0254029b13'
BREAD = 'e3710840-4774-4b9f-adc0-640d6e334df5'
RYE = '5dc57c83-4634-488d-a54e-8c8124b04bd3'
SELF_RISING = '32711eeb-2e01-4e51-ada1-df6347d73dd2'
CORNSTARCH = 'f530a322-7bd0-4051-a45b-de8dcb1c78e8'
SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'

TSP, TBSP = get_unit('us_tsp'), get_unit('us_tbsp')

# Salt is judged only beside a leavening: 1/4 tsp of soda (1.15 g) is no hint at any flour weight used with it.


def flour(grams, key='flour', ingredient_id=ALL_PURPOSE):
    return WeighedLine(key=key, ingredient_id=ingredient_id, grams=grams, quantity=grams, unit=get_unit('g'))


def line(key, ingredient_id, grams, quantity=None, unit=None):
    return WeighedLine(key=key, ingredient_id=ingredient_id, grams=grams, quantity=quantity, unit=unit)


QUARTER_TSP_SODA = WeighedLine(key='leaven', ingredient_id=BAKING_SODA, grams=1.15, quantity=0.25, unit=TSP)


def only_hint(result: QuantityCheck):
    assert len(result.hints) == 1, result.hints
    return result.hints[0]


# ---- the table ------------------------------------------------------------------------------------


def test_the_flours_are_the_six_seeded_wheat_and_rye_flours():
    assert len(FLOUR_IDS) == 6
    assert {ALL_PURPOSE, BREAD, RYE, SELF_RISING} <= FLOUR_IDS
    assert CORNSTARCH not in FLOUR_IDS


def test_every_range_cites_its_source():
    assert set(RANGES) == {BAKING_SODA, BAKING_POWDER, SALT, YEAST}
    for found in RANGES.values():
        assert found.source.strip()
        assert found.high > 0


# ---- too much is a hint, with the unit slip it may be ---------------------------------------------


def test_a_tablespoon_of_soda_in_250_g_flour_is_a_hint_that_asks_about_a_teaspoon():
    # 1 tbsp soda: 14.7868 ml x 0.933 = 13.796 g; 13.796 / 250 = 5.52 %, above 2 x 1.8 % = 3.6 %.
    # As 1 tsp: 4.5987 g, 1.84 %, inside 1.8 % with the 10 % margin (1.98 %).
    result = check_quantities([flour(250), line('soda', BAKING_SODA, 13.796, 1, TBSP)])
    assert result.flour_g == pytest.approx(250)
    assert result.checked == ['soda']
    assert result.not_checked_reason is None
    hint = only_hint(result)
    assert hint.keys == ['soda']
    assert hint.ingredient_id == BAKING_SODA
    assert hint.share == pytest.approx(0.05518, abs=1e-4)
    assert (hint.typical_low, hint.typical_high) == (0.009, 0.018)
    assert hint.source == RANGES[BAKING_SODA].source
    assert hint.suggestion is not None
    assert (hint.suggestion.quantity, hint.suggestion.unit) == (1, 'us_tsp')
    assert hint.suggestion.share == pytest.approx(0.01839, abs=1e-4)


def test_three_tablespoons_of_soda_is_a_hint_with_no_question_when_teaspoons_are_still_too_much():
    # 3 tbsp: 41.388 g, 16.6 %. As 3 tsp: 13.796 g, 5.5 %, still above 1.98 %.
    hint = only_hint(check_quantities([flour(250), line('soda', BAKING_SODA, 41.388, 3, TBSP)]))
    assert hint.share == pytest.approx(0.16555, abs=1e-4)
    assert hint.suggestion is None


def test_three_quarters_of_a_teaspoon_of_soda_is_no_hint():
    # 3/4 tsp: 3.6967 ml x 0.933 = 3.449 g, 1.38 %: inside the typical range.
    result = check_quantities([flour(250), line('soda', BAKING_SODA, 3.449, 0.75, TSP)])
    assert result.hints == []
    assert result.checked == ['soda']


def test_in_500_g_flour_one_tablespoon_of_soda_is_under_the_threshold_and_two_are_over():
    # 1 tsp (4.5987 g) in 500 g is 0.92 %. 1 tbsp (13.796 g) is 2.76 %: above the typical 1.8 % but under
    # the hint's 2 x 1.8 % = 3.6 %, which a tablespoon passes only below 383 g of flour (13.796 / 0.036).
    assert check_quantities([flour(500), line('soda', BAKING_SODA, 4.5987, 1, TSP)]).hints == []
    assert check_quantities([flour(500), line('soda', BAKING_SODA, 13.796, 1, TBSP)]).hints == []
    # 2 tbsp (27.59 g) in 500 g is 5.52 %, a hint; as 2 tsp, 1.84 %: the question.
    hint = only_hint(check_quantities([flour(500), line('soda', BAKING_SODA, 27.592, 2, TBSP)]))
    assert hint.share == pytest.approx(0.05518, abs=1e-4)
    assert hint.suggestion is not None
    assert (hint.suggestion.quantity, hint.suggestion.unit) == (2, 'us_tsp')


def test_a_tablespoon_of_salt_in_250_g_flour_asks_about_a_teaspoon():
    # 1 tbsp salt: 14.7868 x 1.234 = 18.247 g, 7.30 %, above 2 x 2.5 % = 5 %. As 1 tsp: 6.082 g, 2.43 %.
    hint = only_hint(check_quantities([flour(250), QUARTER_TSP_SODA, line('salt', SALT, 18.247, 1, TBSP)]))
    assert hint.share == pytest.approx(0.07299, abs=1e-4)
    assert hint.typical_low is None
    assert hint.typical_high == 0.025
    assert hint.suggestion is not None
    assert (hint.suggestion.quantity, hint.suggestion.unit) == (1, 'us_tsp')
    assert hint.suggestion.share == pytest.approx(0.02433, abs=1e-4)


def test_two_teaspoons_of_baking_powder_in_250_g_flour_is_no_hint():
    # 2 tsp: 9.197 g, 3.68 %, inside 1.8-4.6 %.
    assert check_quantities([flour(250), line('bp', BAKING_POWDER, 9.197, 2, TSP)]).hints == []


def test_yeast_in_500_g_flour():
    # 1 tbsp active dry yeast: 14.7868 x 0.812 = 12.007 g, 2.40 %: no hint.
    assert check_quantities([flour(500), line('yeast', YEAST, 12.007, 1, TBSP)]).hints == []
    # 3 tbsp: 36.021 g, 7.20 %, above 2 x 3 % = 6 %. As 3 tsp: 12.007 g, 2.40 %: the question.
    hint = only_hint(check_quantities([flour(500), line('yeast', YEAST, 36.021, 3, TBSP)]))
    assert hint.share == pytest.approx(0.07204, abs=1e-4)
    assert hint.suggestion is not None
    assert (hint.suggestion.quantity, hint.suggestion.unit) == (3, 'us_tsp')


def test_exactly_twice_the_typical_high_is_not_a_hint():
    # 9 g of salt in 180 g of flour is 5 %, exactly 2 x 2.5 %: the hint fires only above it.
    assert check_quantities([flour(180), QUARTER_TSP_SODA, line('salt', SALT, 9, 9, get_unit('g'))]).hints == []
    assert len(check_quantities([flour(180), QUARTER_TSP_SODA, line('salt', SALT, 9.1, 9.1, get_unit('g'))]).hints) == 1


def test_an_amount_in_grams_has_no_unit_to_swap():
    # 15 g of soda in 250 g is 6 %: a hint, but no spoon was written, so no question.
    hint = only_hint(check_quantities([flour(250), line('soda', BAKING_SODA, 15, 15, get_unit('g'))]))
    assert hint.suggestion is None


def test_a_cup_of_salt_asks_about_a_tablespoon():
    # 1 cup salt: 236.588 x 1.234 = 291.95 g in 5000 g flour is 5.84 %, above 5 %. As 1 tbsp: 18.247 g,
    # 0.36 %: inside "up to 2.5 %".
    hint = only_hint(
        check_quantities([flour(5000), QUARTER_TSP_SODA, line('salt', SALT, 291.95, 1, get_unit('us_cup'))])
    )
    assert hint.suggestion is not None
    assert (hint.suggestion.quantity, hint.suggestion.unit) == (1, 'us_tbsp')


def test_an_israeli_tablespoon_of_soda_asks_about_an_israeli_teaspoon():
    # 1 כף: 15 ml x 0.933 = 13.995 g, 5.60 %. As 1 כפית: 4.665 g, 1.87 %, inside 1.98 %.
    hint = only_hint(check_quantities([flour(250), line('soda', BAKING_SODA, 13.995, 1, get_unit('il_tbsp'))]))
    assert hint.share == pytest.approx(0.05598, abs=1e-4)
    assert hint.suggestion is not None
    assert (hint.suggestion.quantity, hint.suggestion.unit) == (1, 'il_tsp')


# ---- the flour anchor ----------------------------------------------------------------------------


def test_tiny_flour_puts_the_hint_on_both_lines_with_no_question():
    # 2 tsp flour: 9.8578 ml x 0.528 = 5.205 g. 1 tsp baking powder 4.5987 g is 88 % of it.
    result = check_quantities(
        [
            WeighedLine(key='flour', ingredient_id=ALL_PURPOSE, grams=5.205, quantity=2, unit=TSP),
            line('bp', BAKING_POWDER, 4.5987, 1, TSP),
        ]
    )
    hint = only_hint(result)
    assert hint.keys == ['bp', 'flour']
    assert hint.share == pytest.approx(0.8835, abs=1e-3)
    assert hint.suggestion is None


def test_flour_split_over_two_lines_counts_as_one_total():
    split = check_quantities(
        [flour(125, 'bread', BREAD), flour(125, 'rye', RYE), line('soda', BAKING_SODA, 13.796, 1, TBSP)]
    )
    whole = check_quantities([flour(250), line('soda', BAKING_SODA, 13.796, 1, TBSP)])
    assert split.flour_g == pytest.approx(250)
    assert split.hints == whole.hints


def test_self_rising_flour_counts_as_flour_and_cornstarch_does_not():
    with_self_rising = check_quantities([flour(250, ingredient_id=SELF_RISING), line('soda', BAKING_SODA, 13.796)])
    assert with_self_rising.flour_g == pytest.approx(250)
    assert len(with_self_rising.hints) == 1
    with_cornstarch = check_quantities([flour(250, ingredient_id=CORNSTARCH), line('soda', BAKING_SODA, 13.796)])
    assert with_cornstarch.flour_g is None
    assert with_cornstarch.hints == []
    assert with_cornstarch.checked == []
    assert with_cornstarch.not_checked_reason == 'no_flour'


def test_flour_with_no_grams_leaves_everything_unchecked():
    # "1 bag flour": a free-text unit, so its grams are unknown and no share can be worked out.
    result = check_quantities(
        [flour(None), flour(250, 'more', BREAD), line('soda', BAKING_SODA, 41.388, 3, TBSP)]  # type: ignore[arg-type]
    )
    assert result.flour_g is None
    assert result.hints == []
    assert result.checked == []
    assert result.not_checked_reason == 'flour_weight_unknown'


def test_zero_flour_is_no_flour_weight():
    result = check_quantities([flour(0), line('soda', BAKING_SODA, 4.5987, 1, TSP)])
    assert result.hints == []
    assert result.not_checked_reason == 'no_flour'


def test_a_recipe_with_nothing_to_check_says_nothing():
    # A sugar syrup: no flour, but no checked ingredient either, so there is nothing to say "not checked" about.
    result = check_quantities([line('sugar', SUGAR, 200, 200, get_unit('g'))])
    assert result == QuantityCheck(flour_g=None, checked=[], not_checked_reason=None, hints=[])


def test_a_checked_ingredient_with_no_grams_is_listed_as_unweighed():
    # "1 packet yeast": an amount, but no weight to judge, so the review can say it was not checked.
    result = check_quantities([flour(250), line('yeast', YEAST, None, 1, None), line('soda', BAKING_SODA, 2.3)])
    assert result.checked == ['soda']
    assert result.unweighed == ['yeast']
    assert result.hints == []
    assert result.not_checked_reason is None


def test_salt_is_not_judged_without_a_leavening():
    # A stew: 100 g of flour to dredge and 8 g of salt (8 %) is no dough, so nothing is said either way.
    result = check_quantities([flour(100), line('salt', SALT, 8, 8, get_unit('g'))])
    assert result == QuantityCheck(flour_g=None, checked=[], not_checked_reason=None, hints=[])
    # Beside yeast it is a dough: 8 % is above 5 %, a hint.
    assert len(check_quantities([flour(100), line('yeast', YEAST, 1), line('salt', SALT, 8)]).hints) == 1


def test_a_flour_total_too_large_for_a_float_is_unknown():
    result = check_quantities([flour(1e308, 'a'), flour(1e308, 'b'), line('soda', BAKING_SODA, 5)])
    assert result.flour_g is None
    assert result.not_checked_reason == 'flour_weight_unknown'


def test_an_ingredient_not_in_the_table_is_not_checked():
    # A cook-created "Kosher salt" has its own id: only the seeded salt is checked.
    result = check_quantities([flour(250), line('kosher', 'a-cook-created-salt', 50, 50, get_unit('g'))])
    assert result.checked == []
    assert result.hints == []
    assert result.not_checked_reason is None


def test_each_line_is_judged_on_its_own():
    # Two lines of soda, each 1 tsp (4.5987 g, 1.84 % of 250 g): neither is a hint.
    result = check_quantities(
        [flour(250), line('a', BAKING_SODA, 4.5987, 1, TSP), line('b', BAKING_SODA, 4.5987, 1, TSP)]
    )
    assert result.checked == ['a', 'b']
    assert result.hints == []
