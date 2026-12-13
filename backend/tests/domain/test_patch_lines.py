"""A patch's line bodies pass the same per-line rules and normalisation as a recipe's own lines.

`prepare_line_body` is run on save for every add_line and replace_line body. Errors point at the body's
field under the location the caller gives. Sample ids and recipes are invented, and expected values
are worked out by hand.
"""

import pytest

from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.patch import LineBody, prepare_line_body

SUGAR = '00000000-0000-4000-8000-000000000002'
FLOUR_ID = '00000000-0000-4000-8000-000000000011'
LOC = ('operations', 3, 'line')


def ingredient(**fields) -> LineBody:
    return LineBody.model_validate({'ingredient_id': FLOUR_ID, **fields})


def sub_recipe(**fields) -> LineBody:
    return LineBody.model_validate({'sub_recipe_id': SUGAR, **fields})


def prepare(body: LineBody, yield_unit: str | None = None) -> LineBody:
    return prepare_line_body(body, sub_recipe_yield_unit=yield_unit, loc=LOC)


def refused_on(body: LineBody, yield_unit: str | None = None) -> tuple[str | int, ...]:
    with pytest.raises(InvalidFieldError) as error:
        prepare(body, yield_unit)
    return error.value.loc


# ---- the per-line rules ----


def test_a_range_on_a_sub_recipe_line_is_refused():
    # A factor is one number: "2-3" batches would pass for an exact 3.
    assert refused_on(sub_recipe(quantity_text='2-3', quantity=3, unit='x')) == (*LOC, 'quantity_text')


def test_text_that_disagrees_with_the_quantity_is_refused():
    # Typed "200" but stored 300 g: display reads the text, so it would show the wrong amount.
    assert refused_on(ingredient(quantity_text='200', quantity=300, unit='g')) == (*LOC, 'quantity_text')


def test_a_number_typed_with_no_quantity_is_a_missing_quantity():
    assert refused_on(ingredient(quantity_text='200', quantity=None, unit='g')) == (*LOC, 'quantity')


def test_a_bare_sub_recipe_number_whose_text_names_a_unit_is_refused():
    # "3 pieces" with no unit would silently become 3 whole recipes.
    assert refused_on(sub_recipe(quantity_text='3 pieces', quantity=3)) == (*LOC, 'unit')


def test_a_multiple_whose_text_names_an_amount_is_refused():
    # "400 g" typed on a multiple would be 400 whole recipes.
    assert refused_on(sub_recipe(quantity_text='400 g', quantity=400, unit='x')) == (*LOC, 'unit')


def test_a_valid_body_comes_back_unchanged():
    body = ingredient(quantity_text='2-3', quantity=3, unit='tbsp', prep_note='heaped')
    assert prepare(body) == body


# ---- normalisation ----


@pytest.mark.parametrize('unit', ['batch', 'times', '×', 'recipes'])
def test_a_multiples_spelling_is_stored_as_x(unit):
    prepared = prepare(sub_recipe(quantity_text='2', quantity=2, unit=unit))
    assert (prepared.quantity, prepared.unit, prepared.quantity_text) == (2, 'x', '2')  # typed text kept


def test_a_bare_sub_recipe_number_is_a_multiple():
    # "½" cardamom sugar is half the recipe.
    prepared = prepare(sub_recipe(quantity_text='½', quantity=0.5))
    assert (prepared.quantity, prepared.unit) == (0.5, 'x')


def test_batch_of_a_recipe_yielding_batches_is_a_share_not_a_multiple():
    # "1 batch" of a recipe making 2 batches is half of it, so the word is kept.
    prepared = prepare(sub_recipe(quantity_text='1', quantity=1, unit='batch'), yield_unit='batches')
    assert prepared.unit == 'batch'


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('2-3', 3),  # a range's high end
        ('1 1/2', 1.5),
        ('a pinch', None),  # no number: no quantity
    ],
)
def test_a_left_out_quantity_is_read_from_the_text(text, expected):
    prepared = prepare(ingredient(quantity_text=text, unit='tsp'))
    assert prepared.quantity == expected
    assert 'quantity' in prepared.model_fields_set  # stored explicitly, so reading it back needs no text parsing


def test_a_stand_in_amount_gives_the_quantity_in_the_lines_unit():
    # "1 stick (113 g)" on a line in g is 113 g.
    assert prepare(ingredient(quantity_text='1 stick (113 g)', unit='g')).quantity == 113


@pytest.mark.parametrize(
    'body',
    [
        ingredient(quantity_text='1,000', unit='g'),  # a thousand, or one?
        ingredient(quantity_text='3-2'),  # low end above the high end
        sub_recipe(quantity_text='1-2', unit='x'),  # a sub-recipe takes one number
    ],
)
def test_text_that_gives_no_usable_quantity_is_refused_on_the_text(body):
    assert refused_on(body) == (*LOC, 'quantity_text')


def test_a_quantity_given_as_null_is_not_read_from_the_text():
    # Sent explicitly, it is checked, not replaced: "a pinch" with no quantity is fine.
    prepared = prepare(ingredient(quantity_text='a pinch', quantity=None))
    assert prepared.quantity is None
