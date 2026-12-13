"""How many times a sub-recipe line takes its sub-recipe: a multiple directly, an amount over the yield.

Every expected value is worked out by hand in a comment next to it, not taken from the code.
Sample recipes are invented.
"""

import pytest

from recipeasy.domain.scaling import IncompatibleYieldError, NoYieldError, sub_recipe_factor


def approx(value):
    return pytest.approx(value, rel=1e-12)


@pytest.mark.parametrize(
    'unit', ['x', 'X', ' x ', '\u00d7', 'times', 'Recipe', 'recipes', 'batch', 'Batches', None, '', ' ']
)
def test_a_multiple_is_the_factor_itself(unit):
    # "2x sponge", "2 batches", or a bare "2": two whole sponges, whatever the sponge yields.
    assert sub_recipe_factor(2, unit, yield_quantity=1, yield_unit='kg') == 2


@pytest.mark.parametrize(
    ('quantity', 'unit', 'yield_quantity', 'yield_unit', 'expected'),
    [
        (1, 'batch', 2, 'batches', 0.5),  # the yield is counted in batches: 1 of 2 is half the recipe
        (1, 'Batches', 4, 'batch', 0.25),  # singular and plural are one word
        (3, 'recipes', 6, 'Recipe', 0.5),
        (1, 'batch', 2, 'kg', 1),  # a yield in kg: "1 batch" is one whole recipe
        (1, 'batch', 2, 'recipes', 1),  # a yield in recipes is not in batches: still a multiple
    ],
)
def test_a_multiple_word_that_is_the_yield_unit_is_a_share_of_the_yield(
    quantity, unit, yield_quantity, yield_unit, expected
):
    assert sub_recipe_factor(quantity, unit, yield_quantity=yield_quantity, yield_unit=yield_unit) == approx(expected)


@pytest.mark.parametrize(('yield_quantity', 'yield_unit'), [(None, None), (24, 'cookies')])
def test_a_multiple_needs_no_convertible_yield(yield_quantity, yield_unit):
    assert sub_recipe_factor(0.5, 'x', yield_quantity=yield_quantity, yield_unit=yield_unit) == 0.5


@pytest.mark.parametrize(
    ('quantity', 'unit', 'yield_quantity', 'yield_unit', 'expected'),
    [
        (400, 'g', 1, 'kg', 0.4),  # 400 g of 1000 g
        (400, 'g', 800, 'g', 0.5),  # 400 / 800
        (1, 'lb', 1, 'kg', 0.45359237),  # 1 lb = 453.59237 g, of 1000 g
        (250, 'ml', 1, 'l', 0.25),  # 250 ml of 1000 ml
        (1, 'cup', 2, 'us_cup', 0.5),  # an alias of the yield's own unit
        (6, 'cookies', 24, 'cookies', 0.25),  # free text, same word: 6 of 24
        (6, 'Cookies', 24, 'cookies', 0.25),  # free text compares case-insensitively
        (3, 'pieces', 12, 'pieces', 0.25),  # pieces must be named: a bare number is a multiple
    ],
)
def test_an_amount_is_divided_by_the_yield_in_the_same_unit(quantity, unit, yield_quantity, yield_unit, expected):
    assert sub_recipe_factor(quantity, unit, yield_quantity=yield_quantity, yield_unit=yield_unit) == approx(expected)


@pytest.mark.parametrize(
    ('unit', 'yield_unit'),
    [
        ('g', 'cookies'),  # weight of a counted, free-text yield: unknown
        ('g', 'l'),  # weight of a volume yield: no density for a whole recipe, so never guessed
        ('cookie', 'cookies'),  # free text matches only itself
        ('cans', 'g'),  # an unknown unit converts to nothing
    ],
)
def test_an_amount_the_yield_cannot_be_converted_to_is_refused(unit, yield_unit):
    with pytest.raises(IncompatibleYieldError):
        sub_recipe_factor(400, unit, yield_quantity=24, yield_unit=yield_unit)


@pytest.mark.parametrize('yield_unit', [None, 'g'])
def test_an_amount_of_a_recipe_without_a_yield_quantity_is_refused(yield_unit):
    with pytest.raises(NoYieldError):
        sub_recipe_factor(400, 'g', yield_quantity=None, yield_unit=yield_unit)


@pytest.mark.parametrize('quantity', [0, -1, float('nan'), float('inf')])
def test_quantity_must_be_positive_and_finite(quantity):
    with pytest.raises(ValueError, match='quantity'):
        sub_recipe_factor(quantity, 'x', yield_quantity=None, yield_unit=None)
