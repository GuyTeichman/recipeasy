"""Tests for the normalised quantity of an ingredient line: grams or millilitres, or nothing.

Every expected value is worked out by hand in a comment next to it, not taken from the code.
Sample ingredients are invented.
"""

import pytest

from recipeasy.domain.catalogue import Ingredient, ItemSize, ItemWeight
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.recipe import IngredientLine, Recipe, normalise_line, validate_recipe

EGG = Ingredient(
    id='i-egg',
    name='Duck egg',
    default_item_size=ItemSize.M,
    item_weights={ItemSize.M: ItemWeight(70.0), ItemSize.L: ItemWeight(80.0)},
)
GARLIC = Ingredient(id='i-garlic', name='Black garlic')  # no weight per item recorded
SYRUP = Ingredient(id='i-syrup', name='Date syrup', density_g_per_ml=1.4)
OIL = Ingredient(id='i-oil', name='Pistachio oil')  # no density recorded


def line(quantity, unit, *, ingredient_id=None, sub_recipe_id=None, item_size=None):
    return IngredientLine(
        id='l1',
        position=0,
        quantity=quantity,
        unit=unit,
        ingredient_id=ingredient_id,
        sub_recipe_id=sub_recipe_id,
        item_size=item_size,
    )


def normalised(line_, ingredient):
    quantity = normalise_line(line_, ingredient)
    return None if quantity is None else (quantity.amount, quantity.unit.name)


def test_mass_normalises_to_grams():
    # 1.5 kg = 1500 g
    assert normalised(line(1.5, 'kg', ingredient_id=SYRUP.id), SYRUP) == (pytest.approx(1500.0), 'g')


def test_volume_normalises_to_millilitres_without_needing_density():
    # 2 US cups = 2 * 8 * 29.5735295625 ml = 473.176473 ml; normalising volume never crosses to weight.
    assert normalised(line(2, 'cups', ingredient_id=OIL.id), OIL) == (pytest.approx(473.176473), 'ml')


def test_counted_unit_uses_the_lines_item_size():
    # 2 large eggs * 80 g = 160 g
    assert normalised(line(2, 'eggs', ingredient_id=EGG.id, item_size='l'), EGG) == (pytest.approx(160.0), 'g')


def test_bare_count_uses_the_ingredients_default_size():
    # "3 duck eggs", no unit, no size: the default size is m, 3 * 70 g = 210 g
    assert normalised(line(3, None, ingredient_id=EGG.id), EGG) == (pytest.approx(210.0), 'g')


@pytest.mark.parametrize(
    ('line_', 'ingredient'),
    [
        (line(2, 'cloves', ingredient_id=GARLIC.id), GARLIC),  # no weight per item: never guessed
        (line(1, 'xl', ingredient_id=EGG.id, item_size='xl'), EGG),  # 'xl' is no unit
        (line(1, 'eggs', ingredient_id=EGG.id, item_size='s'), EGG),  # no weight for size s
        (line(1, 'cans', ingredient_id=SYRUP.id), SYRUP),  # free-text unit
        (line(None, 'g', ingredient_id=SYRUP.id), SYRUP),  # "to taste": no quantity
        (line(2, 'x', sub_recipe_id='r-sponge'), None),  # a multiple of a sub-recipe's yield
        (line(1, 'piece', sub_recipe_id='r-sponge'), None),  # a sub-recipe has no weight per item
    ],
)
def test_impossible_conversion_gives_no_normalised_quantity(line_, ingredient):
    assert normalise_line(line_, ingredient) is None


def test_sub_recipe_line_in_grams_normalises():
    # 400 g of a sub-recipe = 400 g
    assert normalised(line(400, 'g', sub_recipe_id='r-cream'), None) == (pytest.approx(400.0), 'g')


# ---- validation: a sub-recipe line is one multiple ----


@pytest.mark.parametrize('text', ['1-2', '1 to 2', 'about 1-2'])
def test_a_sub_recipe_line_whose_text_is_a_range_is_refused(text):
    sub = IngredientLine(id='l1', position=0, quantity_text=text, quantity=2, unit='x', sub_recipe_id='r-curd')
    with pytest.raises(InvalidFieldError) as error:
        validate_recipe(Recipe(id='r1', title='Tart', lines=(sub,)))
    assert error.value.loc == ('lines', 0, 'quantity_text')
    assert error.value.message == f'{text!r} is a range; a multiple of a recipe must be one number'


def test_a_sub_recipe_line_with_one_number_or_no_text_is_valid():
    lines = (
        IngredientLine(id='l1', position=0, quantity_text='1-1/2', quantity=1.5, unit='x', sub_recipe_id='r-a'),
        IngredientLine(id='l2', position=1, quantity_text=None, quantity=2, unit='x', sub_recipe_id='r-b'),
    )
    validate_recipe(Recipe(id='r1', title='Tart', lines=lines))  # no error
