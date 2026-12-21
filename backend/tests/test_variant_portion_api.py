"""Step input portions in a variant's patch through the API (#76 with #32): sent as typed text, stored as ADR-0003 says.

The variant editor holds a portion as the text a cook types; the stored patch holds `{kind, value, unit}`.
The variant API reads the text against the line as the patch leaves it at that operation, the way the recipe
API reads a step's portions, and stores the body. State is built through the API with an invented recipe;
expected values are worked out by hand in the comments.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from recipeasy.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def post(client, path, body):
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def slice_(client):
    """A damson slice: 400 g jam, 2 cups milk, 3 eggs; spread half the jam, warm the milk with the eggs, top."""
    jam = post(client, '/api/ingredients', {'name': 'Damson jam'})
    milk = post(client, '/api/ingredients', {'name': 'Oat drink', 'density_g_per_ml': 1.03})
    egg = post(client, '/api/ingredients', {'name': 'Bantam egg'})
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Damson slice',
            'lines': [
                {'ingredient_id': jam['id'], 'quantity_text': '400 g', 'unit': 'g'},
                {'ingredient_id': milk['id'], 'quantity_text': '2', 'unit': 'cup'},
                {'ingredient_id': egg['id'], 'quantity_text': '3'},
            ],
            'steps': [
                {'text': 'Spread half the jam.', 'input_lines': [0], 'portions': [{'line': 0, 'text': '½'}]},
                {'text': 'Warm the milk and beat in the eggs.', 'input_lines': [1, 2]},
                {'text': 'Top with the rest.', 'input_lines': [0], 'input_steps': [0]},
            ],
        },
    )


def path(recipe) -> str:
    return f'/api/recipes/{recipe["id"]}/variants'


def ids(recipe):
    return [line['id'] for line in recipe['lines']], [step['id'] for step in recipe['steps']]


def warm_step(recipe, portions) -> dict:
    """A replace_step of the warming step taking the milk and the eggs, with these portions by input id."""
    (_, milk, eggs), (_, warm, _) = ids(recipe)
    return {
        'op': 'replace_step',
        'step_id': warm,
        'step': {'text': 'Warm some milk; beat in the eggs.', 'input_line_ids': [milk, eggs], 'portions': portions},
    }


def test_portion_text_in_a_step_body_is_stored_as_kind_value_and_the_lines_unit(client, slice_):
    (_, milk, eggs), _ = ids(slice_)
    op = warm_step(slice_, {milk: {'text': '½ cup'}, eggs: {'text': '2 eggs'}})
    variant = post(client, path(slice_), {'name': 'lighter', 'operations': [op]})
    # ½ cup of a cup line: 0.5 cup; 2 of a bare count: 2, unit null.
    stored = variant['operations'][0]['step']['portions']
    assert stored == {
        milk: {'kind': 'amount', 'value': 0.5, 'unit': 'cup'},
        eggs: {'kind': 'amount', 'value': 2.0, 'unit': None},
    }
    assert client.get(f'{path(slice_)}/{variant["id"]}').json()['operations'] == variant['operations']
    resolved = client.get(f'{path(slice_)}/{variant["id"]}/resolved').json()
    assert resolved['steps'][1]['portions'] == {
        milk: {'kind': 'amount', 'value': 0.5, 'text': '½ cup'},
        eggs: {'kind': 'amount', 'value': 2.0, 'text': '2 pieces'},
    }


def test_a_fraction_of_a_line_or_an_earlier_step_is_stored_without_a_unit(client, slice_):
    (jam, _, _), (spread, _, _) = ids(slice_)
    added = str(uuid.uuid4())
    op = {
        'op': 'add_step',
        'after_step_id': spread,
        'step': {
            'id': added,
            'text': 'Ripple in more jam.',
            'input_line_ids': [jam],
            'input_step_ids': [spread],
            'portions': {jam: {'text': '1/4'}, spread: {'text': '½'}},
        },
    }
    variant = post(client, path(slice_), {'name': 'rippled', 'operations': [op]})
    assert variant['operations'][0]['step']['portions'] == {
        jam: {'kind': 'fraction', 'value': 0.25},
        spread: {'kind': 'fraction', 'value': 0.5},
    }


def test_an_amount_is_read_against_the_line_as_the_patch_leaves_it(client, slice_):
    (_, milk, eggs), _ = ids(slice_)
    # The milk becomes 500 ml before the step: ½ l of it is 500 ml, stored in ml.
    milk_line = slice_['lines'][1]
    replace_milk = {
        'op': 'replace_line',
        'line_id': milk,
        'line': {'ingredient_id': milk_line['ingredient_id'], 'quantity_text': '500 ml', 'unit': 'ml'},
    }
    op = warm_step(slice_, {milk: {'text': '½ l'}})
    variant = post(client, path(slice_), {'name': 'metric', 'operations': [replace_milk, op]})
    assert variant['operations'][1]['step']['portions'] == {milk: {'kind': 'amount', 'value': 500.0, 'unit': 'ml'}}


def test_a_stored_portion_body_is_taken_as_is_and_a_save_sends_back_what_it_read(client, slice_):
    (_, milk, _), _ = ids(slice_)
    op = warm_step(slice_, {milk: {'kind': 'amount', 'value': 120, 'unit': 'ml'}})
    variant = post(client, path(slice_), {'name': 'stored', 'operations': [op]})
    assert variant['operations'][0]['step']['portions'] == {milk: {'kind': 'amount', 'value': 120.0, 'unit': 'ml'}}
    response = client.put(
        f'{path(slice_)}/{variant["id"]}', json={'name': 'stored', 'operations': variant['operations']}
    )
    assert response.status_code == 200, response.text
    assert response.json()['operations'] == variant['operations']


def test_the_resolved_text_sent_back_stores_the_same_amount(client, slice_):
    (_, milk, _), _ = ids(slice_)
    # 1/3 cup is no exact decimal; its text must read back to the very same float.
    first = post(client, path(slice_), {'name': 'third', 'operations': [warm_step(slice_, {milk: {'text': '⅓ cup'}})]})
    resolved = client.get(f'{path(slice_)}/{first["id"]}/resolved').json()
    text = resolved['steps'][1]['portions'][milk]['text']
    again = client.put(
        f'{path(slice_)}/{first["id"]}',
        json={'name': 'third', 'operations': [warm_step(slice_, {milk: {'text': text}})]},
    )
    assert again.status_code == 200, again.text
    assert again.json()['operations'] == first['operations']


@pytest.mark.parametrize(
    ('which', 'text', 'message'),
    [
        ('eggs', '100 g', "can't be converted"),  # grams of a bare count: never guessed
        ('milk', '3', 'at most 1'),  # a bare number is a fraction
        ('step', '1 cup', 'output has no amount'),
    ],
)
def test_portion_text_that_gives_no_portion_is_a_422_at_its_text(client, slice_, which, text, message):
    (jam, milk, eggs), (spread, warm, _) = ids(slice_)
    if which == 'step':
        op = {
            'op': 'replace_step',
            'step_id': warm,
            'step': {
                'text': 'Warm.',
                'input_line_ids': [milk],
                'input_step_ids': [spread],
                'portions': {spread: {'text': text}},
            },
        }
        input_id = spread
    else:
        input_id = {'eggs': eggs, 'milk': milk}[which]
        op = warm_step(slice_, {input_id: {'text': text}})
    response = client.post(path(slice_), json={'name': 'broken', 'operations': [op]})
    assert response.status_code == 422, response.text
    [error] = response.json()['detail']
    assert error['loc'] == ['body', 'operations', 0, 'step', 'portions', input_id, 'text']
    assert message in error['msg']
    assert client.get(path(slice_)).json() == []


def test_portion_text_of_something_not_an_input_is_a_422(client, slice_):
    (jam, _, _), _ = ids(slice_)
    response = client.post(path(slice_), json={'name': 'x', 'operations': [warm_step(slice_, {jam: {'text': '½'}})]})
    assert response.status_code == 422, response.text


# ---- a save refused for a step's amount that cannot follow its line (review of #112) ----


def milk_line(recipe, quantity_text, unit) -> dict:
    """A replace_line of the milk with this amount, keeping its ingredient."""
    (_, milk, _), _ = ids(recipe)
    body = {'ingredient_id': recipe['lines'][1]['ingredient_id'], 'quantity_text': quantity_text, 'unit': unit}
    return {'op': 'replace_line', 'line_id': milk, 'line': body}


def refusal(client, recipe, operations) -> dict:
    response = client.post(path(recipe), json={'name': 'refused', 'operations': operations})
    assert response.status_code == 422, response.text
    [error] = response.json()['detail']
    return error


def test_a_line_change_a_steps_amount_cannot_follow_is_refused_at_the_lines_unit(client, slice_):
    (_, milk, _), _ = ids(slice_)
    # The step takes ½ cup of milk; the milk then becomes grams: cups to grams needs a density, never guessed.
    error = refusal(client, slice_, [warm_step(slice_, {milk: {'text': '½ cup'}}), milk_line(slice_, '500 g', 'g')])
    assert error['loc'] == ['body', 'operations', 1, 'line', 'unit']
    assert error['msg'] == 'a step takes an amount of this line that cannot be put in its new unit; give it a fraction'


def test_a_steps_amount_that_cannot_be_put_in_its_lines_unit_is_refused_at_that_portion(client, slice_):
    (_, milk, _), _ = ids(slice_)
    # Stored as 0.5 cup, but the milk is in grams by then.
    stored = {milk: {'kind': 'amount', 'value': 0.5, 'unit': 'cup'}}
    error = refusal(client, slice_, [milk_line(slice_, '500 g', 'g'), warm_step(slice_, stored)])
    assert error['loc'] == ['body', 'operations', 1, 'step', 'portions', milk]
    # Shown on the portion's field, so it names no id.
    assert error['msg'] == "this amount cannot be put in the line's unit; give a fraction"


def test_an_amount_of_a_line_left_with_no_quantity_is_refused_saying_so(client, slice_):
    (_, milk, _), _ = ids(slice_)
    # The milk becomes "to taste", same unit: the step's ½ cup has nothing to be an amount of.
    error = refusal(
        client, slice_, [warm_step(slice_, {milk: {'text': '½ cup'}}), milk_line(slice_, 'to taste', 'cup')]
    )
    assert error['loc'] == ['body', 'operations', 1, 'line', 'quantity_text']
    assert error['msg'] == 'a step takes an amount of this line, which then has none; give it a fraction'
    stored = {milk: {'kind': 'amount', 'value': 0.5, 'unit': 'cup'}}
    error = refusal(client, slice_, [milk_line(slice_, 'to taste', 'cup'), warm_step(slice_, stored)])
    assert error['loc'] == ['body', 'operations', 1, 'step', 'portions', milk]
    assert error['msg'] == 'the line has no amount to take this amount from; give a fraction'


def test_amounts_too_large_for_their_lines_unit_are_refused_where_they_overflow(client, slice_):
    (_, milk, _), _ = ids(slice_)
    huge = {milk: {'kind': 'amount', 'value': 1e306, 'unit': 'l'}}
    # 1e306 l is 1e309 ml once the milk is in ml: infinite, no amount.
    error = refusal(client, slice_, [milk_line(slice_, '500 ml', 'ml'), warm_step(slice_, huge)])
    assert error['loc'] == ['body', 'operations', 1, 'step', 'portions', milk]
    assert error['msg'] == "this amount would be too large or too small in the line's unit"
    # 1e306 cups of a cup line is taken as it is; the milk then moves to ml (about 2.4e308 ml): infinite there.
    cups = {milk: {'kind': 'amount', 'value': 1e306, 'unit': 'cup'}}
    error = refusal(client, slice_, [warm_step(slice_, cups), milk_line(slice_, '500 ml', 'ml')])
    assert error['loc'] == ['body', 'operations', 1, 'line', 'unit']
    assert error['msg'] == "a step's amount of this line would then be too large or too small in its new unit"


def test_a_rescale_that_overflows_a_steps_amount_says_so_at_its_factor(client, slice_):
    (_, milk, _), _ = ids(slice_)
    # ×1000 of 1e306 cups is infinite: the line's 2 cups are fine, the step's amount is not.
    huge = {milk: {'kind': 'amount', 'value': 1e306, 'unit': 'cup'}}
    error = refusal(client, slice_, [warm_step(slice_, huge), {'op': 'rescale_line', 'line_id': milk, 'factor': 1000}])
    assert error['loc'] == ['body', 'operations', 1, 'factor']
    assert error['msg'] == "the rescaled amount, or a step's amount of the line, would be too large or too small"


def test_a_portion_sent_as_both_text_and_a_body_is_a_422_at_the_portion(client, slice_):
    (_, milk, _), _ = ids(slice_)
    both = {milk: {'text': '½ cup', 'kind': 'amount', 'value': 1, 'unit': 'cup'}}
    response = client.post(path(slice_), json={'name': 'x', 'operations': [warm_step(slice_, both)]})
    assert response.status_code == 422, response.text
    # Read as typed text (it has a text), whose extra fields are refused, at that one form named plainly.
    locs = [error['loc'] for error in response.json()['detail']]
    prefix = ['body', 'operations', 0, 'replace_step', 'step', 'portions', milk, 'as_text']
    assert sorted(locs) == [[*prefix, 'kind'], [*prefix, 'unit'], [*prefix, 'value']]
