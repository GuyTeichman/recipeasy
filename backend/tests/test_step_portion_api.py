"""Step input portions through the API (#76): sent as typed text or as kind and value, read back, flagged, shown.

State is built through the API (ingredients, then a recipe), with an invented recipe. Expected values and
strings are worked out by hand in the comments.
"""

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


def ingredient(client, body) -> dict:
    """The ingredient named in `body`, created the first time it is asked for."""
    found = client.get('/api/ingredients/lookup', params={'name': body['name']})
    return found.json() if found.status_code == 200 else post(client, '/api/ingredients', body)


def slice_body(client, *, portions=((), (), ())) -> dict:
    """A damson slice: 400 g jam, 2 cups milk, 3 eggs; spread jam, warm milk, top with the rest and step 1."""
    jam = ingredient(client, {'name': 'Damson jam'})
    milk = ingredient(client, {'name': 'Oat drink', 'density_g_per_ml': 1.03})
    egg = ingredient(client, {'name': 'Bantam egg'})
    spread, warm, top = portions
    return {
        'title': 'Damson slice',
        'lines': [
            {'ingredient_id': jam['id'], 'quantity_text': '400 g', 'unit': 'g'},
            {'ingredient_id': milk['id'], 'quantity_text': '2', 'unit': 'cup'},
            {'ingredient_id': egg['id'], 'quantity_text': '3'},
        ],
        'steps': [
            {'text': 'Spread half the jam.', 'input_lines': [0], 'portions': list(spread)},
            {'text': 'Warm some milk and beat in the eggs.', 'input_lines': [1, 2], 'portions': list(warm)},
            {'text': 'Top with the rest.', 'input_lines': [0], 'input_steps': [0], 'portions': list(top)},
        ],
    }


# A recipe's own fields, every one required in a PUT.
META = (
    'title',
    'description',
    'yield_quantity',
    'yield_unit',
    'yield_label',
    'work_time_s',
    'total_time_s',
    'complexity',
    'tin_size',
    'source',
    'notes',
    'region',
    'region_inferred',
    'servings_low',
    'servings_high',
    'measured_weight_g',
)


def create(client, **kwargs) -> dict:
    return post(client, '/api/recipes', slice_body(client, **kwargs))


def test_portions_typed_as_text_are_read_and_returned_by_input_id(client):
    recipe = create(
        client,
        portions=(
            [{'line': 0, 'text': '½'}],
            [{'line': 1, 'text': '½ cup'}, {'line': 2, 'text': '2 eggs'}],
            [{'step': 0, 'text': '1/3'}],
        ),
    )
    jam, milk, eggs = (line['id'] for line in recipe['lines'])
    spread, warm, top = recipe['steps']
    assert spread['portions'] == {jam: {'kind': 'fraction', 'value': 0.5, 'text': '½'}}
    assert warm['portions'] == {
        milk: {'kind': 'amount', 'value': 0.5, 'text': '½ cup'},
        eggs: {'kind': 'amount', 'value': 2.0, 'text': '2 pieces'},  # a bare count, read back in pieces
    }
    assert top['portions'] == {spread['id']: {'kind': 'fraction', 'value': pytest.approx(1 / 3), 'text': '⅓'}}
    assert recipe['warnings'] == []
    assert client.get(f'/api/recipes/{recipe["id"]}').json() == recipe


def test_an_amount_in_another_unit_is_stored_in_the_lines(client):
    # 4 fl oz = half a US cup (8 fl oz)
    recipe = create(client, portions=([], [{'line': 1, 'text': '4 fl oz'}], []))
    assert recipe['steps'][1]['portions'][recipe['lines'][1]['id']]['value'] == pytest.approx(0.5)


def test_a_portion_is_sent_as_text_only(client):
    # One way in: the text, which is read against its line (and converted); never a raw kind and value
    response = client.post(
        '/api/recipes', json=slice_body(client, portions=([{'line': 0, 'kind': 'amount', 'value': 150}], [], []))
    )
    assert response.status_code == 422, response.text


def test_an_input_with_no_portion_is_left_out(client):
    recipe = create(client)
    assert [step['portions'] for step in recipe['steps']] == [{}, {}, {}]


def test_a_put_keeps_changes_and_clears_portions(client):
    recipe = create(client, portions=([{'line': 0, 'text': '½'}], [], []))
    body = slice_body(client) | {key: recipe[key] for key in META} | {'tags': []}  # ids from the stored recipe
    body['lines'] = [
        {
            key: line[key]
            for key in (
                'id',
                'group_label',
                'quantity_text',
                'unit',
                'item_size',
                'ingredient_id',
                'sub_recipe_id',
                'sub_recipe_variant_id',
                'optional',
                'prep_note',
            )
        }
        for line in recipe['lines']
    ]
    for step, stored in zip(body['steps'], recipe['steps'], strict=True):
        step |= {'id': stored['id'], 'duration_s': None, 'temperature': None, 'temperature_unit': None}
        step.setdefault('input_steps', [])
    body['steps'][2]['portions'] = [{'line': 0, 'text': '100 g'}]
    response = client.put(f'/api/recipes/{recipe["id"]}', json=body)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert [step['portions'] for step in saved['steps']] == [
        {},
        {},
        {recipe['lines'][0]['id']: {'kind': 'amount', 'value': 100.0, 'text': '100 g'}},
    ]


def test_a_put_must_send_the_portions(client):
    recipe = create(client)
    body = {
        **{key: recipe[key] for key in META},
        'lines': [],
        'tags': [],
        'steps': [
            {
                'text': 'Spread.',
                'duration_s': None,
                'temperature': None,
                'temperature_unit': None,
                'input_lines': [],
                'input_steps': [],
            }
        ],
    }
    response = client.put(f'/api/recipes/{recipe["id"]}', json=body)
    assert response.status_code == 422
    assert ['body', 'steps', 0, 'portions'] in [error['loc'] for error in response.json()['detail']]


def test_overused_portions_are_saved_with_a_warning(client):
    # ½ of the jam + 300 g of its 400 g = 0.5 + 0.75 = 1.25, past the whole
    response = client.post(
        '/api/recipes',
        json=slice_body(client, portions=([{'line': 0, 'text': '½'}], [], [{'line': 0, 'text': '300 g'}])),
    )
    assert response.status_code == 201, response.text
    recipe = response.json()
    assert recipe['warnings'] == [
        {'target': 'line', 'target_id': recipe['lines'][0]['id'], 'reason': 'portion_overused', 'index': None}
    ]


@pytest.mark.parametrize(
    ('portion', 'step', 'field', 'message'),
    [
        ({'line': 0, 'text': '2'}, 0, 'text', 'at most 1'),
        ({'line': 0, 'text': '½ cup'}, 0, 'text', "can't be converted"),  # cups of a line in grams
        ({'line': 0, 'text': 'some'}, 0, 'text', 'gives no amount'),
        ({'step': 0, 'text': '100 g'}, 2, 'text', 'fraction'),
        ({'step': 0, 'text': '1e-05'}, 2, 'text', 'exponent'),
        ({'line': 0, 'text': '2-3 g'}, 0, 'text', 'range'),
        ({'line': 1, 'text': '½'}, 0, 'line', 'not an input'),  # the milk is no input of the spreading step
        ({'step': 1, 'text': '½'}, 2, 'step', 'not an input'),
        ({'line': 7, 'text': '½'}, 0, 'line', 'not an input'),
    ],
)
def test_a_portion_that_cannot_be_stored_is_a_422_on_its_field(client, portion, step, field, message):
    portions = [[], [], []]
    portions[step] = [portion]
    response = client.post('/api/recipes', json=slice_body(client, portions=tuple(portions)))
    assert response.status_code == 422, response.text
    error = response.json()['detail'][0]
    assert error['loc'] == ['body', 'steps', step, 'portions', 0, field]
    assert message in error['msg']


@pytest.mark.parametrize(
    'portion',
    [
        {'text': '½'},  # neither a line nor a step
        {'line': 0, 'step': 0, 'text': '½'},  # both
        {'line': 0},  # no portion
        {'line': 0, 'text': '½', 'kind': 'fraction', 'value': 0.5},  # no other field
    ],
)
def test_a_portion_names_one_input_and_its_text(client, portion):
    response = client.post('/api/recipes', json=slice_body(client, portions=([portion], [], [])))
    assert response.status_code == 422, response.text
    assert response.json()['detail'][0]['loc'][:5] == ['body', 'steps', 0, 'portions', 0]


# ---- the view ----


def view(client, recipe, **params):
    response = client.get(f'/api/recipes/{recipe["id"]}/view', params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_view_shows_a_fraction_with_the_amount_it_comes_to(client):
    recipe = create(client, portions=([{'line': 0, 'text': '½'}], [], [{'step': 0, 'text': '1/3'}]))
    jam = recipe['lines'][0]['id']
    shown = view(client, recipe, factor=1.5)
    # 400 g x 1.5 = 600 g; ½ of it = 300 g. The fraction stays ½.
    assert shown['steps'][0]['portions'] == {
        jam: {
            'kind': 'fraction',
            'value': 0.5,
            'text': '½',
            'display_name': 'damson jam',
            'amount_text': '300 g',
            'weight_text': None,
        }
    }
    # A step's output has no amount to show.
    assert shown['steps'][2]['portions'] == {
        recipe['steps'][0]['id']: {
            'kind': 'fraction',
            'value': pytest.approx(1 / 3),
            'text': '⅓',
            'display_name': None,
            'amount_text': None,
            'weight_text': None,
        }
    }


def test_the_view_scales_an_amount_as_the_line_is(client):
    recipe = create(client, portions=([], [{'line': 1, 'text': '½ cup'}], []))
    milk = recipe['lines'][1]['id']
    # ½ cup x 1.5 = ¾ cup, as entered
    assert view(client, recipe, factor=1.5, units='as_entered')['steps'][1]['portions'] == {
        milk: {
            'kind': 'amount',
            'value': 0.75,
            'text': '¾ cup',
            'display_name': 'oat drink',
            'amount_text': None,
            'weight_text': None,
        }
    }
    # in grams: ¾ US cup = 6 x 29.5735295625 ml = 177.441177 ml x 1.03 g/ml = 182.77 g, shown whole
    assert view(client, recipe, factor=1.5)['steps'][1]['portions'][milk]['text'] == '183 g'


def test_a_whole_fraction_reads_all(client):
    recipe = create(client, portions=([{'line': 0, 'text': '1'}], [], []))
    portion = view(client, recipe)['steps'][0]['portions'][recipe['lines'][0]['id']]
    assert (portion['text'], portion['amount_text']) == ('all', '400 g')


def test_the_view_flags_an_overused_line_and_step_output(client):
    # jam: ½ + 300 g of 400 g = 1.25. Step 1's output: ¾ to step 3 only, not overused.
    recipe = create(
        client,
        portions=([{'line': 0, 'text': '½'}], [], [{'line': 0, 'text': '300 g'}, {'step': 0, 'text': '¾'}]),
    )
    shown = view(client, recipe)
    assert shown['lines'][0]['flags'] == ['portion_overused']
    assert [step['flags'] for step in shown['steps']] == [[], [], []]
