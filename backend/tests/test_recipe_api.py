"""REST endpoints for recipes: /api/recipes.

Every test drives a real app over a really migrated database and builds its state through the API
itself (create ingredients, create a recipe, then update it), with invented recipes and ingredients.
Expected values are worked out by hand in comments, not read from the code.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from recipeasy.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def post_ingredient(client, name, **body):
    response = client.post('/api/ingredients', json={'name': name, **body})
    assert response.status_code == 201, response.text
    return response.json()


def post_recipe(client, title='Quince tart', **body):
    response = client.post('/api/recipes', json={'title': title, **body})
    assert response.status_code == 201, response.text
    return response.json()


def replace_body(recipe, **changes):
    """A full PUT body for a stored recipe: every field, with lines and steps keeping their ids."""
    lines = [
        {
            k: v
            for k, v in line.items()
            if k not in ('ingredient_name', 'normalised_quantity', 'normalised_unit', 'scaled_by', 'sub_recipe_factor')
        }
        for line in recipe['lines']
    ]
    line_index = {line['id']: index for index, line in enumerate(recipe['lines'])}
    step_index = {step['id']: index for index, step in enumerate(recipe['steps'])}
    steps = [
        {
            'id': step['id'],
            'text': step['text'],
            'duration_s': step['duration_s'],
            'temperature': step['temperature'],
            'temperature_unit': step['temperature_unit'],
            'input_lines': [line_index[i] for i in step['input_line_ids']],
            'input_steps': [step_index[i] for i in step['input_step_ids']],
            'portions': [],  # these tests' recipes take the whole of each input
        }
        for step in recipe['steps']
    ]
    body = {
        key: recipe[key]
        for key in (
            'title',
            'description',
            'yield_quantity',
            'yield_unit',
            'yield_label',
            'work_time_s',
            'total_time_s',
            'complexity',
            'tin_size',
            'servings_low',
            'servings_high',
            'measured_weight_g',
            'source',
            'notes',
            'region',
            'region_inferred',
        )
    }
    body |= {'lines': lines, 'steps': steps, 'tags': [{'name': t['name'], 'kind': t['kind']} for t in recipe['tags']]}
    return body | changes


def line(ingredient_id, quantity, unit, **fields):
    return {'ingredient_id': ingredient_id, 'quantity': quantity, 'unit': unit, **fields}


@pytest.fixture
def ghee(client):
    return post_ingredient(client, 'Brown-butter ghee', density_g_per_ml=0.9)


@pytest.fixture
def egg(client):
    return post_ingredient(
        client, 'Bantam egg', default_item_size='m', item_weights={'m': {'weight_g': 40.0}, 'l': {'weight_g': 48.0}}
    )


# ---- create and read ----


def test_create_recipe_returns_it_with_ids_and_normalised_quantities(client, ghee, egg):
    body = {
        'title': 'Bantam custard',
        'description': 'Small and rich.',
        'yield_quantity': 4,
        'yield_unit': 'ramekins',
        'tin_size': '4 ramekins',
        'work_time_s': 900,
        'total_time_s': 3000,
        'complexity': 3,
        'source': 'invented',
        'notes': 'Chill overnight.',
        'lines': [
            line(ghee['id'], 3, 'tbsp', quantity_text='3', prep_note='melted', group_label='Custard'),
            line(egg['id'], 5, None, quantity_text='5', item_size='l', optional=False),
        ],
        'steps': [
            {'text': 'Whisk the ghee into the eggs.', 'input_lines': [0, 1]},
            {
                'text': 'Bake in a water bath.',
                'duration_s': 1800,
                'temperature': 150,
                'temperature_unit': 'C',
                'input_steps': [0],
            },
        ],
        'tags': [{'name': 'Dessert', 'kind': 'type'}],
    }
    response = client.post('/api/recipes', json=body)

    assert response.status_code == 201, response.text
    recipe = response.json()
    uuid.UUID(recipe['id'], version=4)
    assert recipe['photo_url'] is None
    assert recipe['created_at'] == recipe['updated_at']
    for key in (
        'title',
        'description',
        'yield_quantity',
        'yield_unit',
        'yield_label',
        'tin_size',
        'work_time_s',
        'total_time_s',
        'complexity',
        'source',
        'notes',
    ):
        assert recipe[key] == body.get(key), key
    ghee_line, egg_line = recipe['lines']
    for created in recipe['lines']:
        assert created['id'] == created['id'].lower()
        uuid.UUID(created['id'], version=4)
    assert ghee_line == {
        'id': ghee_line['id'],
        'group_label': 'Custard',
        'quantity_text': '3',
        'quantity': 3,
        'unit': 'tbsp',
        'item_size': None,
        'ingredient_id': ghee['id'],
        'ingredient_name': 'Brown-butter ghee',
        'sub_recipe_id': None,
        'sub_recipe_variant_id': None,
        'optional': False,
        'prep_note': 'melted',
        # 3 US tbsp = 3 * 14.78676478125 ml = 44.36029434375 ml
        'normalised_quantity': pytest.approx(44.36029434375),
        'normalised_unit': 'ml',
        'scaled_by': 1,  # stored, so never scaled
        'sub_recipe_factor': None,
    }
    # 5 large bantam eggs * 48 g = 240 g
    assert (egg_line['item_size'], egg_line['normalised_quantity'], egg_line['normalised_unit']) == ('l', 240, 'g')
    whisk, bake = recipe['steps']
    assert whisk['input_line_ids'] == [ghee_line['id'], egg_line['id']]
    assert whisk['input_step_ids'] == []
    assert bake == {
        'id': bake['id'],
        'text': 'Bake in a water bath.',
        'duration_s': 1800,
        'temperature': 150,
        'temperature_unit': 'C',
        'photos': [],  # a new step has none; they are added through the step photo endpoints
        'input_line_ids': [],
        'input_step_ids': [whisk['id']],
        'portions': {},  # it takes the whole of each input
    }
    assert [(t['name'], t['kind']) for t in recipe['tags']] == [('Dessert', 'type')]
    assert client.get(f'/api/recipes/{recipe["id"]}').json() == recipe


def test_minimal_recipe_needs_only_a_title(client):
    recipe = post_recipe(client, 'Toast')
    assert (recipe['lines'], recipe['steps'], recipe['tags'], recipe['yield_quantity']) == ([], [], [], None)


def test_list_recipes_gives_summaries_ordered_by_title(client, ghee):
    post_recipe(client, 'rhubarb fool', lines=[line(ghee['id'], 10, 'g')], tags=[{'name': 'Pudding', 'kind': 'type'}])
    post_recipe(client, 'Apple crumble', yield_label='one dish')

    response = client.get('/api/recipes')

    assert response.status_code == 200
    summaries = response.json()
    assert [s['title'] for s in summaries] == ['Apple crumble', 'rhubarb fool']
    assert summaries[0]['yield_label'] == 'one dish'
    assert [t['name'] for t in summaries[1]['tags']] == ['Pudding']
    assert 'lines' not in summaries[1] and 'steps' not in summaries[1]


def test_get_missing_recipe_is_404(client):
    response = client.get(f'/api/recipes/{uuid.uuid4()}')
    assert response.status_code == 404
    assert 'no recipe' in response.json()['detail']


# ---- update ----


def test_put_reorders_and_edits_keeping_ids_and_adds_new_ones(client, ghee, egg):
    created = post_recipe(
        client,
        lines=[line(ghee['id'], 50, 'g'), line(egg['id'], 2, None)],
        steps=[{'text': 'Mix.', 'input_lines': [0, 1]}, {'text': 'Bake.', 'input_steps': [0]}],
    )
    ghee_id, egg_id = (item['id'] for item in created['lines'])
    mix_id, bake_id = (item['id'] for item in created['steps'])

    body = replace_body(created)
    body['lines'] = [
        body['lines'][1] | {'quantity': 3},  # egg first, now 3
        line(
            ghee['id'],
            1,
            'cup',
            prep_note='new line',
            group_label=None,
            quantity_text='1',
            item_size=None,
            sub_recipe_id=None,
            sub_recipe_variant_id=None,
            optional=False,
        ),
        body['lines'][0],
    ]
    body['steps'] = [
        {
            'text': 'Warm the ghee.',
            'duration_s': None,
            'temperature': None,
            'temperature_unit': None,
            'input_lines': [2],
            'input_steps': [],
            'portions': [],
        },
        body['steps'][0] | {'input_lines': [2, 0, 1], 'input_steps': [0]},
        body['steps'][1] | {'text': 'Bake until set.', 'input_steps': [1]},
    ]
    response = client.put(f'/api/recipes/{created["id"]}', json=body)

    assert response.status_code == 200, response.text
    saved = response.json()
    new_line_id = saved['lines'][1]['id']
    assert [item['id'] for item in saved['lines']] == [egg_id, new_line_id, ghee_id]
    assert new_line_id not in (egg_id, ghee_id)
    uuid.UUID(new_line_id, version=4)
    # 3 bantam eggs at the default size m: 3 * 40 g = 120 g
    assert (saved['lines'][0]['quantity'], saved['lines'][0]['normalised_quantity']) == (3, 120)
    # 1 US cup = 8 * 29.5735295625 ml = 236.5882365 ml
    assert saved['lines'][1]['normalised_quantity'] == pytest.approx(236.5882365)
    warm_id = saved['steps'][0]['id']
    assert [item['id'] for item in saved['steps']] == [warm_id, mix_id, bake_id]
    assert saved['steps'][0]['input_line_ids'] == [ghee_id]
    assert saved['steps'][1]['input_line_ids'] == [ghee_id, egg_id, new_line_id]
    assert saved['steps'][1]['input_step_ids'] == [warm_id]
    assert (saved['steps'][2]['text'], saved['steps'][2]['input_step_ids']) == ('Bake until set.', [mix_id])
    assert client.get(f'/api/recipes/{created["id"]}').json() == saved


def test_put_removes_lines_and_steps_left_out(client, ghee, egg):
    created = post_recipe(client, lines=[line(ghee['id'], 50, 'g'), line(egg['id'], 2, None)], steps=[{'text': 'Mix.'}])
    body = replace_body(created)
    body['lines'] = body['lines'][1:]
    body['steps'] = []
    saved = client.put(f'/api/recipes/{created["id"]}', json=body).json()
    assert [item['id'] for item in saved['lines']] == [created['lines'][1]['id']]
    assert saved['steps'] == []


def test_put_with_a_line_id_of_another_recipe_is_refused(client, ghee):
    other = post_recipe(client, 'Medlar jelly', lines=[line(ghee['id'], 5, 'g')])
    mine = post_recipe(client, lines=[line(ghee['id'], 50, 'g')])
    body = replace_body(mine)
    body['lines'].append(replace_body(other)['lines'][0])

    response = client.put(f'/api/recipes/{mine["id"]}', json=body)

    assert response.status_code == 422
    (error,) = response.json()['detail']
    assert error['loc'] == ['body', 'lines', 1, 'id']
    assert 'another recipe' in error['msg']
    assert client.get(f'/api/recipes/{other["id"]}').json() == other
    assert client.get(f'/api/recipes/{mine["id"]}').json() == mine


def test_put_with_a_step_id_of_another_recipe_is_refused(client):
    other = post_recipe(client, 'Medlar jelly', steps=[{'text': 'Strain overnight.'}])
    mine = post_recipe(client)
    body = replace_body(mine, steps=replace_body(other)['steps'])
    response = client.put(f'/api/recipes/{mine["id"]}', json=body)
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'steps', 0, 'id']


def test_put_with_an_unknown_line_id_is_refused(client, ghee):
    mine = post_recipe(client)
    body = replace_body(
        mine,
        lines=[
            replace_body(post_recipe(client, 'x', lines=[line(ghee['id'], 1, 'g')]))['lines'][0]
            | {'id': str(uuid.uuid4())}
        ],
    )
    response = client.put(f'/api/recipes/{mine["id"]}', json=body)
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'id']


def test_put_requires_every_field(client, ghee):
    created = post_recipe(client, notes='keep me', lines=[line(ghee['id'], 50, 'g')], steps=[{'text': 'Mix.'}])
    body = replace_body(created)
    del body['notes']
    del body['lines'][0]['prep_note']
    del body['steps'][0]['input_steps']

    response = client.put(f'/api/recipes/{created["id"]}', json=body)

    assert response.status_code == 422
    missing = {tuple(e['loc']) for e in response.json()['detail'] if e['type'] == 'missing'}
    assert missing == {('body', 'notes'), ('body', 'lines', 0, 'prep_note'), ('body', 'steps', 0, 'input_steps')}
    assert client.get(f'/api/recipes/{created["id"]}').json()['notes'] == 'keep me'


def test_photo_cannot_be_written_through_put(client):
    created = post_recipe(client)
    response = client.put(f'/api/recipes/{created["id"]}', json=replace_body(created) | {'photo': 'x.jpg'})
    assert response.status_code == 422  # the photo is not written through this endpoint (#18)


def test_put_missing_recipe_is_404(client):
    created = post_recipe(client)
    response = client.put(f'/api/recipes/{uuid.uuid4()}', json=replace_body(created))
    assert response.status_code == 404


# ---- validation: 422 with field paths ----


@pytest.mark.parametrize(
    ('body', 'loc'),
    [
        ({'title': '  '}, ['body', 'title']),
        ({'title': 'Tart', 'complexity': 11}, ['body', 'complexity']),
        ({'title': 'Tart', 'work_time_s': -1}, ['body', 'work_time_s']),
        ({'title': 'Tart', 'yield_quantity': 0, 'yield_unit': 'g'}, ['body', 'yield_quantity']),
        ({'title': 'Tart', 'yield_quantity': 2}, ['body', 'yield_unit']),
        ({'title': 'Tart', 'yield_unit': 'slices'}, ['body', 'yield_quantity']),
        ({'title': 'Tart', 'yield_quantity': 2, 'yield_unit': 'g', 'yield_label': 'two'}, ['body', 'yield_label']),
        ({'title': 'Tart', 'work_time_s': 600, 'total_time_s': 60}, ['body', 'total_time_s']),
        ({'title': 'Tart', 'colour': 'red'}, ['body', 'colour']),
        ({'title': 'Tart', 'lines': [{'quantity': 1, 'unit': 'g'}]}, ['body', 'lines', 0, 'ingredient_id']),
        ({'title': 'Tart', 'lines': [{'ingredient_id': 'nope', 'quantity': -2}]}, ['body', 'lines', 0, 'quantity']),
        (
            {'title': 'Tart', 'lines': [{'ingredient_id': 'nope', 'item_size': 'huge'}]},
            ['body', 'lines', 0, 'item_size'],
        ),
        ({'title': 'Tart', 'lines': [{'ingredient_id': 'nope'}]}, ['body', 'lines', 0, 'ingredient_id']),
        ({'title': 'Tart', 'lines': [{'id': str(uuid.uuid4()), 'ingredient_id': 'nope'}]}, ['body', 'lines', 0, 'id']),
        ({'title': 'Tart', 'steps': [{'text': ''}]}, ['body', 'steps', 0, 'text']),
        ({'title': 'Tart', 'steps': [{'text': 'Bake.', 'temperature': 180}]}, ['body', 'steps', 0, 'temperature_unit']),
        ({'title': 'Tart', 'steps': [{'text': 'Mix.', 'input_lines': [0]}]}, ['body', 'steps', 0, 'input_lines', 0]),
        (
            {'title': 'Tart', 'steps': [{'text': 'Mix.', 'input_steps': [1]}, {'text': 'Bake.'}]},
            ['body', 'steps', 0, 'input_steps', 0],
        ),
        ({'title': 'Tart', 'steps': [{'text': 'Mix.', 'input_steps': [0]}]}, ['body', 'steps', 0, 'input_steps', 0]),
        ({'title': 'Tart', 'tags': [{'name': 'Dessert', 'kind': 'diet'}]}, ['body', 'tags', 0, 'kind']),
        (
            {'title': 'Tart', 'tags': [{'name': 'Dessert', 'kind': 'type'}, {'name': 'dessert', 'kind': 'type'}]},
            ['body', 'tags', 1, 'name'],
        ),
    ],
)
def test_invalid_body_is_422_with_the_field_path(client, body, loc):
    response = client.post('/api/recipes', json=body)
    assert response.status_code == 422, response.text
    assert loc in [error['loc'] for error in response.json()['detail']]
    assert client.get('/api/recipes').json() == []


def test_line_input_index_out_of_range_names_the_index(client, ghee):
    body = {'title': 'Tart', 'lines': [line(ghee['id'], 1, 'g')], 'steps': [{'text': 'Mix.', 'input_lines': [0, 1]}]}
    response = client.post('/api/recipes', json=body)
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'steps', 0, 'input_lines', 1]


# ---- sub-recipes: cycles and deletion ----


def test_cycle_through_sub_recipes_is_409(client):
    cream = post_recipe(client, 'Cream')
    sponge = post_recipe(client, 'Sponge', lines=[{'sub_recipe_id': cream['id'], 'quantity': 1, 'unit': 'x'}])
    cake = post_recipe(client, 'Layer cake', lines=[{'sub_recipe_id': sponge['id'], 'quantity': 2, 'unit': 'x'}])
    body = replace_body(
        cream,
        lines=[
            {
                'sub_recipe_id': cake['id'],
                'quantity': 1,
                'unit': 'x',
                'id': None,
                'group_label': None,
                'quantity_text': None,
                'item_size': None,
                'ingredient_id': None,
                'sub_recipe_variant_id': None,
                'optional': False,
                'prep_note': None,
            }
        ],
    )

    response = client.put(f'/api/recipes/{cream["id"]}', json=body)

    assert response.status_code == 409
    assert 'Layer cake' in response.json()['detail']
    assert client.get(f'/api/recipes/{cream["id"]}').json() == cream


def sub_line(sub_recipe_id, quantity, unit, **fields):
    """A full PUT line for a new sub-recipe line."""
    return {
        'id': None,
        'group_label': None,
        'quantity_text': None,
        'quantity': quantity,
        'unit': unit,
        'item_size': None,
        'ingredient_id': None,
        'sub_recipe_id': sub_recipe_id,
        'sub_recipe_variant_id': None,
        'optional': False,
        'prep_note': None,
    } | fields


def test_recipe_containing_itself_is_409(client):
    cream = post_recipe(client, 'Cream')
    response = client.put(
        f'/api/recipes/{cream["id"]}', json=replace_body(cream, lines=[sub_line(cream['id'], 1, 'x')])
    )
    assert response.status_code == 409
    assert 'Cream' in response.json()['detail']
    assert client.get(f'/api/recipes/{cream["id"]}').json() == cream


def test_sub_recipe_lines_give_their_factor(client, ghee):
    cream = post_recipe(client, 'Cream', yield_quantity=1, yield_unit='kg')
    sponge = post_recipe(client, 'Sponge', yield_label='one 20 cm sponge')
    cake = post_recipe(
        client,
        'Layer cake',
        lines=[
            {'sub_recipe_id': sponge['id'], 'quantity': 2, 'unit': 'x'},  # a multiple: 2
            {'sub_recipe_id': cream['id'], 'quantity': 400, 'unit': 'g'},  # 400 g of 1000 g: 0.4
            line(ghee['id'], 10, 'g'),  # not a sub-recipe: null
        ],
    )
    assert [ln['sub_recipe_factor'] for ln in cake['lines']] == [2, pytest.approx(0.4), None]
    assert client.get(f'/api/recipes/{cake["id"]}').json() == cake


def test_sub_recipe_factor_follows_a_changed_yield(client):
    cream = post_recipe(client, 'Cream', yield_quantity=1, yield_unit='kg')
    cake = post_recipe(client, 'Layer cake', lines=[{'sub_recipe_id': cream['id'], 'quantity': 400, 'unit': 'g'}])
    response = client.put(f'/api/recipes/{cream["id"]}', json=replace_body(cream, yield_quantity=800, yield_unit='g'))
    assert response.status_code == 200, response.text
    # 400 g of 800 g is half the cream.
    assert client.get(f'/api/recipes/{cake["id"]}').json()['lines'][0]['sub_recipe_factor'] == pytest.approx(0.5)


def test_amount_the_sub_recipe_yield_cannot_convert_to_is_422_on_the_unit(client):
    cookies = post_recipe(client, 'Shortbread', yield_quantity=24, yield_unit='cookies')
    response = client.post(
        '/api/recipes',
        json={'title': 'Trifle', 'lines': [{'sub_recipe_id': cookies['id'], 'quantity': 400, 'unit': 'g'}]},
    )
    assert response.status_code == 422
    (error,) = response.json()['detail']
    assert error['loc'] == ['body', 'lines', 0, 'unit']
    assert 'Shortbread' in error['msg'] and 'cookies' in error['msg']


def test_sub_recipe_line_without_a_quantity_is_saved_as_needed(client):
    ganache = post_recipe(client, 'Ganache', yield_quantity=300, yield_unit='g')
    cake = post_recipe(
        client, 'Cake', lines=[{'sub_recipe_id': ganache['id'], 'quantity_text': 'as needed', 'optional': True}]
    )
    (stored,) = cake['lines']
    assert (stored['quantity'], stored['unit'], stored['quantity_text']) == (None, None, 'as needed')
    assert stored['sub_recipe_factor'] is None  # no amount, so no factor


def test_number_typed_with_a_null_quantity_is_422_on_the_quantity(client, ghee):
    # Left out, the quantity would be read from the text; sent as null, it says there is none.
    response = client.post(
        '/api/recipes',
        json={'title': 'Tart', 'lines': [{'ingredient_id': ghee['id'], 'quantity_text': '1 cup', 'quantity': None}]},
    )
    assert response.status_code == 422
    (error,) = response.json()['detail']
    assert error['loc'] == ['body', 'lines', 0, 'quantity']
    assert error['msg'] == "'1 cup' reads 1, but the quantity is missing"
    assert 'None' not in error['msg']


@pytest.mark.parametrize(('unit', 'text'), [('\u00d7', '\u00bd \u00d7'), ('recipe', '1/2 recipe'), (None, '\u00bd')])
def test_spelled_or_bare_multiple_is_stored_as_x(client, unit, text):
    ganache = post_recipe(client, 'Ganache', yield_quantity=300, yield_unit='g')
    cake = post_recipe(
        client, 'Cake', lines=[{'sub_recipe_id': ganache['id'], 'quantity': 0.5, 'unit': unit, 'quantity_text': text}]
    )
    (stored,) = cake['lines']
    assert (stored['quantity'], stored['unit'], stored['quantity_text'], stored['sub_recipe_factor']) == (
        0.5,
        'x',
        text,
        0.5,  # half the ganache
    )


def test_quantity_too_large_to_normalise_is_422_on_the_quantity(client, ghee):
    # 1e308 lb x 453.59237 g/lb overflows a float: refused rather than stored as infinity.
    response = client.post('/api/recipes', json={'title': 'Tart', 'lines': [line(ghee['id'], 1e308, 'lb')]})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity']


def test_amount_whose_factor_is_infinite_is_422_on_the_quantity(client):
    sponge = post_recipe(client, 'Sponge', yield_quantity=1e-300, yield_unit='cups')
    response = client.post(
        '/api/recipes',
        json={'title': 'Cake', 'lines': [{'sub_recipe_id': sponge['id'], 'quantity': 1e10, 'unit': 'cups'}]},
    )  # 1e10 / 1e-300 = 1e310 batches: beyond the largest float
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity']


def test_sub_recipe_factor_is_rounded_to_ten_significant_digits(client):
    cream = post_recipe(client, 'Cream', yield_quantity=0.8, yield_unit='kg')
    cake = post_recipe(client, 'Cake', lines=[{'sub_recipe_id': cream['id'], 'quantity': 0.3, 'unit': 'kg'}])
    # 0.3 / 0.8 = 0.375, which floats compute as 0.37499999999999994.
    assert cake['lines'][0]['sub_recipe_factor'] == 0.375


@pytest.mark.parametrize(('text', 'quantity', 'unit'), [('1 stick (113g)', 113, 'g'), ('2 cups (475 ml)', 475, 'ml')])
def test_dual_unit_text_is_saved_as_its_parenthesised_amount(client, ghee, text, quantity, unit):
    created = post_recipe(client, lines=[line(ghee['id'], quantity, unit, quantity_text=text)])
    assert (created['lines'][0]['quantity_text'], created['lines'][0]['quantity']) == (text, quantity)


def test_dual_unit_text_matching_neither_amount_is_422(client, ghee):
    response = client.post(
        '/api/recipes',
        json={'title': 'Tart', 'lines': [line(ghee['id'], 200, 'g', quantity_text='1 stick (113g)')]},
    )
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity_text']


def test_changing_a_yield_an_amount_line_relies_on_is_409(client):
    cream = post_recipe(client, 'Cream', yield_quantity=1, yield_unit='kg')
    post_recipe(client, 'Layer cake', lines=[{'sub_recipe_id': cream['id'], 'quantity': 400, 'unit': 'g'}])
    response = client.put(
        f'/api/recipes/{cream["id"]}', json=replace_body(cream, yield_quantity=30, yield_unit='rosettes')
    )
    assert response.status_code == 409
    assert 'Layer cake' in response.json()['detail']
    assert client.get(f'/api/recipes/{cream["id"]}').json() == cream


def test_delete_recipe_is_204_then_404(client, ghee):
    created = post_recipe(client, lines=[line(ghee['id'], 1, 'g')])
    assert client.delete(f'/api/recipes/{created["id"]}').status_code == 204
    assert client.get(f'/api/recipes/{created["id"]}').status_code == 404
    assert client.delete(f'/api/recipes/{created["id"]}').status_code == 404


def test_delete_recipe_used_as_a_sub_recipe_is_409(client):
    sponge = post_recipe(client, 'Sponge')
    post_recipe(client, 'Layer cake', lines=[{'sub_recipe_id': sponge['id'], 'quantity': 2, 'unit': 'x'}])
    post_recipe(client, 'Trifle', lines=[{'sub_recipe_id': sponge['id'], 'quantity': 1, 'unit': 'x'}])
    response = client.delete(f'/api/recipes/{sponge["id"]}')
    assert response.status_code == 409
    assert "'Layer cake', 'Trifle'" in response.json()['detail']
    assert client.get(f'/api/recipes/{sponge["id"]}').status_code == 200


# ---- OpenAPI ----


def test_every_recipe_endpoint_is_in_the_openapi_schema_with_its_models(client):
    schema = client.get('/openapi.json').json()
    paths = schema['paths']

    def response_ref(path, method, status):
        content = paths[path][method]['responses'][status]['content']['application/json']['schema']
        return content.get('$ref') or content['items']['$ref']

    assert response_ref('/api/recipes', 'get', '200').endswith('/RecipeSummaryOut')
    assert response_ref('/api/recipes', 'post', '201').endswith('/RecipeOut')
    assert response_ref('/api/recipes/{recipe_id}', 'get', '200').endswith('/RecipeOut')
    assert response_ref('/api/recipes/{recipe_id}', 'put', '200').endswith('/RecipeOut')
    assert '204' in paths['/api/recipes/{recipe_id}']['delete']['responses']
    for method in ('get', 'put', 'delete'):
        assert '404' in paths['/api/recipes/{recipe_id}'][method]['responses']
    for method in ('put', 'delete'):
        assert '409' in paths['/api/recipes/{recipe_id}'][method]['responses']
    assert '422' in paths['/api/recipes']['post']['responses']
    request = paths['/api/recipes/{recipe_id}']['put']['requestBody']['content']['application/json']['schema']
    assert request['$ref'].endswith('/RecipeReplace')
    models = schema['components']['schemas']
    assert {'RecipeCreate', 'RecipeReplace', 'RecipeOut', 'RecipeSummaryOut', 'LineOut', 'StepOut', 'TagOut'} <= set(
        models
    )
    assert set(models['RecipeReplace']['required']) >= {'title', 'notes', 'lines', 'steps', 'tags'}


def test_put_with_stale_range_text_is_422_on_quantity_text(client, egg):
    created = post_recipe(client, lines=[line(egg['id'], 3, None, quantity_text='2-3')])
    body = replace_body(created)
    body['lines'][0]['quantity'] = 4

    response = client.put(f'/api/recipes/{created["id"]}', json=body)

    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity_text']
    body['lines'][0]['quantity_text'] = '3-4'
    saved = client.put(f'/api/recipes/{created["id"]}', json=body).json()
    # 4 bantam eggs at the default size m: 4 * 40 g = 160 g
    assert (saved['lines'][0]['quantity_text'], saved['lines'][0]['normalised_quantity']) == ('3-4', 160)


@pytest.mark.parametrize(
    ('text', 'quantity', 'unit'),
    [
        ('1,5', 1.5, 'kg'),  # decimal comma
        ('0,5 l', 0.5, 'l'),
        ('1-1/2 cups', 1.5, 'cups'),  # US hyphenated mixed number
        ('100g-150g', 150, 'g'),  # unit on both ends; the high end is the quantity
        ('1,000', 1000, 'g'),  # a thousand or one: unreadable, so accepted as free text
        ('1.000 g', 1000, 'g'),
    ],
)
def test_quantity_text_read_with_confidence_or_not_at_all_is_saved(client, ghee, text, quantity, unit):
    created = post_recipe(client, lines=[line(ghee['id'], quantity, unit, quantity_text=text)])
    assert (created['lines'][0]['quantity_text'], created['lines'][0]['quantity']) == (text, quantity)


@pytest.mark.parametrize(('text', 'quantity'), [('3 cups', 2), ('1-2', 5)])
def test_quantity_text_confidently_disagreeing_is_refused(client, ghee, text, quantity):
    response = client.post(
        '/api/recipes', json={'title': 'Tart', 'lines': [line(ghee['id'], quantity, 'cups', quantity_text=text)]}
    )
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity_text']


# ---- a quantity derived from the typed text ----


def text_line(ingredient_id, quantity_text, unit, **fields):
    """A line sent with its typed text and no `quantity`, for the server to derive it."""
    return {'ingredient_id': ingredient_id, 'quantity_text': quantity_text, 'unit': unit, **fields}


def test_line_without_quantity_gets_it_from_its_text(client, ghee, egg):
    created = post_recipe(
        client,
        lines=[
            text_line(ghee['id'], '1 1/2 kg', 'kg'),
            text_line(egg['id'], '2-3', None),
            text_line(ghee['id'], 'a pinch', None),
        ],
    )

    got = [(x['quantity_text'], x['quantity'], x['normalised_quantity']) for x in created['lines']]
    # 1.5 kg = 1500 g; a range stores its high end: 3 bantam eggs at size m, 3 * 40 g = 120 g; no number, no quantity
    assert got == [('1 1/2 kg', 1.5, 1500), ('2-3', 3, 120), ('a pinch', None, None)]


def test_put_line_without_quantity_gets_it_from_its_new_text(client, ghee):
    created = post_recipe(client, lines=[line(ghee['id'], 100, 'g', quantity_text='100 g')])
    body = replace_body(created)
    body['lines'][0]['quantity_text'] = '150-200 g'
    del body['lines'][0]['quantity']

    saved = client.put(f'/api/recipes/{created["id"]}', json=body)

    assert saved.status_code == 200, saved.text
    got = saved.json()['lines'][0]
    assert (got['id'], got['quantity_text'], got['quantity'], got['normalised_quantity']) == (
        created['lines'][0]['id'],
        '150-200 g',
        200,
        200,
    )


@pytest.mark.parametrize(
    ('text', 'message'),
    [
        ('1,000 g', "'1,000 g' reads 1000 or 1: write 1000, or 1 for the decimal"),
        ('3-2', "the range '3-2' has its low end 3 above its high end 2"),
        ('0 g', "'0 g' reads 0: a quantity must be above zero"),
    ],
)
def test_text_that_cannot_give_a_quantity_is_422_on_quantity_text(client, ghee, text, message):
    response = client.post('/api/recipes', json={'title': 'Tart', 'lines': [text_line(ghee['id'], text, 'g')]})

    assert response.status_code == 422
    assert response.json()['detail'] == [
        {'type': 'value_error', 'loc': ['body', 'lines', 0, 'quantity_text'], 'msg': message}
    ]


def test_sub_recipe_line_text_must_be_one_number(client):
    curd = post_recipe(client, 'Test curd')
    response = client.post(
        '/api/recipes',
        json={'title': 'Tart', 'lines': [{'sub_recipe_id': curd['id'], 'quantity_text': '1-2', 'unit': 'x'}]},
    )

    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity_text']
    ok = post_recipe(client, 'Tart', lines=[{'sub_recipe_id': curd['id'], 'quantity_text': '1/2', 'unit': 'x'}])
    assert ok['lines'][0]['quantity'] == 0.5


def test_explicit_null_quantity_is_still_checked_against_the_text(client, ghee):
    # Sending quantity: null says "no quantity"; text with a number then names a missing quantity.
    response = client.post(
        '/api/recipes', json={'title': 'Tart', 'lines': [line(ghee['id'], None, 'g', quantity_text='2 g')]}
    )
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity']


def test_explicit_quantity_keeps_unreadable_text_as_typed(client, ghee):
    # An import (or a client re-saving an unchanged line) may know the number free text can't give.
    created = post_recipe(client, lines=[line(ghee['id'], 3, 'g', quantity_text='2 to about 3 g')])
    assert (created['lines'][0]['quantity_text'], created['lines'][0]['quantity']) == ('2 to about 3 g', 3)


# ---- normalised quantities follow the ingredient ----


def ingredient_replace(ingredient, **changes):
    return {k: v for k, v in ingredient.items() if k != 'id'} | changes


def test_deleting_an_ingredients_item_weight_clears_normalised_quantities(client, egg):
    recipe = post_recipe(client, lines=[line(egg['id'], 5, None)])
    assert recipe['lines'][0]['normalised_quantity'] == 200  # 5 bantam eggs at size m * 40 g

    response = client.put(
        f'/api/ingredients/{egg["id"]}', json=ingredient_replace(egg, item_weights={'l': {'weight_g': 48.0}})
    )
    assert response.status_code == 200, response.text

    stored = client.get(f'/api/recipes/{recipe["id"]}').json()['lines'][0]
    assert (stored['normalised_quantity'], stored['normalised_unit']) == (None, None)  # unknown, never 200 g


def test_changing_an_ingredients_default_size_or_weight_recomputes_its_lines(client, egg):
    first = post_recipe(client, 'Custard', lines=[line(egg['id'], 5, None)])
    second = post_recipe(client, 'Omelette', lines=[line(egg['id'], 2, 'eggs', item_size='m')])

    client.put(
        f'/api/ingredients/{egg["id"]}',
        json=ingredient_replace(
            egg, default_item_size='l', item_weights={'m': {'weight_g': 45.0}, 'l': {'weight_g': 50.0}}
        ),
    )

    # 5 eggs now default to size l: 5 * 50 g = 250 g; 2 eggs of size m: 2 * 45 g = 90 g
    assert client.get(f'/api/recipes/{first["id"]}').json()['lines'][0]['normalised_quantity'] == 250
    assert client.get(f'/api/recipes/{second["id"]}').json()['lines'][0]['normalised_quantity'] == 90


def test_recording_a_missing_weight_fills_in_normalised_quantities(client):
    garlic = post_ingredient(client, 'Smoked garlic')
    recipe = post_recipe(client, lines=[line(garlic['id'], 3, 'cloves')])
    assert recipe['lines'][0]['normalised_quantity'] is None

    client.put(
        f'/api/ingredients/{garlic["id"]}',
        json=ingredient_replace(
            client.get(f'/api/ingredients/{garlic["id"]}').json(), item_weights={'each': {'weight_g': 6.0}}
        ),
    )

    stored = client.get(f'/api/recipes/{recipe["id"]}').json()['lines'][0]
    assert (stored['normalised_quantity'], stored['normalised_unit']) == (18, 'g')  # 3 cloves * 6 g


@pytest.mark.parametrize(
    ('body', 'loc'),
    [
        ({'title': 'Tart', 'work_time_s': 10**20}, ['body', 'work_time_s']),
        ({'title': 'Tart', 'total_time_s': 366 * 86400 + 1}, ['body', 'total_time_s']),
        ({'title': 'Tart', 'steps': [{'text': 'Prove.', 'duration_s': 10**20}]}, ['body', 'steps', 0, 'duration_s']),
    ],
)
def test_duration_beyond_366_days_is_422(client, body, loc):
    response = client.post('/api/recipes', json=body)
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == loc


def test_duration_of_exactly_366_days_is_saved(client):
    # 366 days * 86400 s = 31 622 400 s: a year-long cure is the longest a recipe step plausibly takes.
    recipe = post_recipe(client, total_time_s=31_622_400, steps=[{'text': 'Age.', 'duration_s': 31_622_400}])
    assert (recipe['total_time_s'], recipe['steps'][0]['duration_s']) == (31_622_400, 31_622_400)


# ---- reading typed quantity text, for a form ----


@pytest.mark.parametrize(
    ('params', 'expected'),
    [
        ({'text': '1 1/2 cups', 'unit': 'us_cup'}, {'quantity': 1.5, 'problem': None}),
        ({'text': '2-3'}, {'quantity': 3, 'problem': None}),
        ({'text': 'a pinch'}, {'quantity': None, 'problem': None}),
        ({'text': '2 to about 3'}, {'quantity': None, 'problem': None}),
        (
            {'text': '1,000'},
            {'quantity': None, 'problem': "'1,000' reads 1000 or 1: write 1000, or 1 for the decimal"},
        ),
        (
            {'text': '1-2', 'sub_recipe': 'true'},
            {
                'quantity': None,
                'problem': "'1-2' is a range; a sub-recipe line takes a single amount or multiple, not a range",
            },
        ),
    ],
)
def test_read_quantity_text_says_what_a_line_would_store(client, params, expected):
    response = client.get('/api/quantity-text', params=params)
    assert response.status_code == 200, response.text
    assert response.json() == expected | {'text_unit': None}


@pytest.mark.parametrize(
    ('params', 'quantity'),
    [
        ({'text': '1/2 tsp (3g)', 'unit': 'g'}, 3),  # the lone bracketed amount in grams stands in
        ({'text': '1/2 tsp (3g)', 'unit': 'us_tsp'}, 0.5),
        ({'text': '1/2c (100g)', 'unit': 'g'}, 100),
        ({'text': '6 fl oz', 'unit': 'us_fl_oz'}, 6),
        ({'text': '2', 'unit': 'g'}, 2),
        ({'text': '2-3', 'unit': 'g'}, 3),  # ranges as before: the high end
    ],
)
def test_read_quantity_text_reads_in_the_line_unit(client, params, quantity):
    response = client.get('/api/quantity-text', params=params)
    assert response.status_code == 200, response.text
    assert response.json() == {'quantity': quantity, 'problem': None, 'text_unit': None}


def test_read_quantity_text_refuses_text_in_another_unit_as_saving_does(client, ghee):
    reading = client.get('/api/quantity-text', params={'text': '1/2 cup', 'unit': 'g'}).json()
    problem = "'1/2 cup' is in cup, but the line's unit is g: set the unit to cup, or type the amount in g"
    assert reading == {'quantity': None, 'problem': problem, 'text_unit': 'us_cup'}
    response = client.post('/api/recipes', json={'title': 'Tart', 'lines': [text_line(ghee['id'], '1/2 cup', 'g')]})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity_text']
    assert response.json()['detail'][0]['msg'] == problem


def test_a_unit_typed_on_a_line_with_none_is_refused_never_lost(client, ghee, egg):
    # #228: "200 g" with the unit left at none saved 200 (pieces), shown as "200 flours", the g lost.
    problem = "'200 g' is in g, but the line has no unit: set the unit to g"
    reading = client.get('/api/quantity-text', params={'text': '200 g'}).json()
    assert reading == {'quantity': None, 'problem': problem, 'text_unit': 'g'}
    response = client.post('/api/recipes', json={'title': 'Tart', 'lines': [text_line(ghee['id'], '200 g', None)]})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity_text']
    assert response.json()['detail'][0]['msg'] == problem
    # A count word is a count: "2 eggs" with no unit is 2.
    created = post_recipe(client, lines=[text_line(egg['id'], '2 eggs', None)])
    assert (created['lines'][0]['quantity'], created['lines'][0]['unit']) == (2, None)


def test_edited_dual_unit_text_saves_its_bracketed_amount_or_is_refused(client, ghee):
    # The import read "Salt 1/2 tsp (3g)" as 3 g. Its text edited, the form sends the text alone.
    created = post_recipe(client, lines=[line(ghee['id'], 3, 'g', quantity_text='1/2 tsp (3g)')])
    body = replace_body(created)
    del body['lines'][0]['quantity']
    body['lines'][0]['quantity_text'] = '1/2 tsp (3 g)'  # the bracket kept: still 3 g, not 0.5 g
    saved = client.put(f'/api/recipes/{created["id"]}', json=body)
    assert saved.status_code == 200, saved.text
    assert (saved.json()['lines'][0]['quantity'], saved.json()['lines'][0]['unit']) == (3, 'g')
    body = replace_body(saved.json())
    del body['lines'][0]['quantity']
    body['lines'][0]['quantity_text'] = '1/2 tsp'  # the bracket gone: 0.5 would be 0.5 g, so refused
    refused = client.put(f'/api/recipes/{created["id"]}', json=body)
    assert refused.status_code == 422
    assert refused.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity_text']


def test_a_stored_line_sent_back_with_its_quantity_saves_as_before(client, ghee):
    # A line stored with its number (by the API, or before this check) is never read from its text again:
    # sent back as read, "1/2 cup" with 0.5 in g saves unchanged, as it always did.
    created = post_recipe(client, lines=[line(ghee['id'], 0.5, 'g', quantity_text='1/2 cup')])
    saved = client.put(f'/api/recipes/{created["id"]}', json=replace_body(created))
    assert saved.status_code == 200, saved.text
    assert (saved.json()['lines'][0]['quantity'], saved.json()['lines'][0]['quantity_text']) == (0.5, '1/2 cup')


@pytest.mark.parametrize('text', ['1' * 400, '1' * 400 + '/2'])
def test_text_that_would_overflow_a_float_is_422_never_a_500(client, ghee, text):
    # Past the 200-character cap these never reach the reader; under it no float overflows (the
    # domain refuses a non-finite reading anyway, see test_ranges.py).
    for quantity in ({}, {'quantity': 5}):
        response = client.post(
            '/api/recipes', json={'title': 'Tart', 'lines': [text_line(ghee['id'], text, 'g') | quantity]}
        )
        assert response.status_code == 422, response.text
        assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity_text']
    assert client.get('/api/quantity-text', params={'text': text}).status_code == 422


def test_quantity_text_is_capped_at_200_characters(client, ghee):
    ok = post_recipe(client, lines=[text_line(ghee['id'], 'a' * 200, None)])
    assert len(ok['lines'][0]['quantity_text']) == 200

    response = client.post('/api/recipes', json={'title': 'Tart', 'lines': [text_line(ghee['id'], 'a' * 201, None)]})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity_text']
    assert client.get('/api/quantity-text', params={'text': 'a' * 201}).status_code == 422


def test_put_quantity_text_is_capped_too(client, ghee):
    created = post_recipe(client, lines=[text_line(ghee['id'], '100 g', 'g')])
    body = replace_body(created)
    body['lines'][0]['quantity_text'] = 'a' * 201
    response = client.put(f'/api/recipes/{created["id"]}', json=body)
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity_text']


def test_dual_unit_text_alone_is_saved_as_its_bracketed_amount(client, ghee):
    # A form sends the text alone: "1 stick (113 g)" on a line in g stores 113 g, not 1 g.
    created = post_recipe(client, lines=[text_line(ghee['id'], '1 stick (113 g)', 'g')])
    assert (created['lines'][0]['quantity'], created['lines'][0]['quantity_text']) == (113, '1 stick (113 g)')


def test_sub_recipe_range_is_refused_with_an_explicit_quantity_too(client):
    curd = post_recipe(client, 'Test curd')
    response = client.post(
        '/api/recipes',
        json={
            'title': 'Tart',
            'lines': [{'sub_recipe_id': curd['id'], 'quantity_text': '1-2', 'quantity': 2, 'unit': 'x'}],
        },
    )
    assert response.status_code == 422
    assert response.json()['detail'] == [
        {
            'type': 'value_error',
            'loc': ['body', 'lines', 0, 'quantity_text'],
            'msg': 'a sub-recipe line takes a single amount or multiple, not a range',
        }
    ]


def test_range_on_a_sub_recipe_line_is_422_on_quantity_text(client):
    cream = post_recipe(client, 'Buttercream', yield_quantity=1, yield_unit='kg')
    response = client.post(
        '/api/recipes',
        json={
            'title': 'Layer cake',
            'lines': [{'sub_recipe_id': cream['id'], 'quantity': 300, 'unit': 'g', 'quantity_text': '200-300 g'}],
        },
    )
    assert response.status_code == 422
    (error,) = response.json()['detail']
    assert error['loc'] == ['body', 'lines', 0, 'quantity_text']
    assert 'single amount or multiple' in error['msg']


def test_bare_sub_recipe_number_naming_a_unit_is_422_on_the_unit(client):
    ganache = post_recipe(client, 'Ganache', yield_quantity=300, yield_unit='g')
    response = client.post(
        '/api/recipes',
        json={'title': 'Cake', 'lines': [{'sub_recipe_id': ganache['id'], 'quantity': 3, 'quantity_text': '3 pieces'}]},
    )
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'unit']


@pytest.mark.parametrize('text', ['3 pieces', '400 g', '2 cups'])
def test_multiple_whose_text_names_another_unit_is_422_on_the_unit(client, text):
    # "400 g" typed with the unit "x" must not quietly become 400 whole recipes.
    ganache = post_recipe(client, 'Ganache', yield_quantity=300, yield_unit='g')
    response = client.post(
        '/api/recipes',
        json={'title': 'Cake', 'lines': [{'sub_recipe_id': ganache['id'], 'unit': 'x', 'quantity_text': text}]},
    )
    assert response.status_code == 422
    (error,) = response.json()['detail']
    assert error['loc'] == ['body', 'lines', 0, 'unit']
    assert text.split()[1] in error['msg']


@pytest.mark.parametrize(
    ('text', 'unit', 'factor'),
    [
        ('\u00bd batch', 'x', 0.5),
        ('2\u00d7', 'x', 2),
        ('2 x', 'x', 2),
        ('2', 'x', 2),
        ('3', None, 3),
        ('1 batch', 'x', 1),
    ],
)
def test_multiple_typed_as_a_number_or_a_multiple_word_is_kept(client, text, unit, factor):
    ganache = post_recipe(client, 'Ganache', yield_quantity=300, yield_unit='g')
    cake = post_recipe(client, 'Cake', lines=[{'sub_recipe_id': ganache['id'], 'unit': unit, 'quantity_text': text}])
    (stored,) = cake['lines']
    assert (stored['unit'], stored['quantity_text'], stored['sub_recipe_factor']) == ('x', text, factor)


def test_batch_of_a_recipe_yielding_batches_gives_a_share(client):
    stock = post_recipe(client, 'Stock', yield_quantity=2, yield_unit='batches')
    soup = post_recipe(client, 'Soup', lines=[{'sub_recipe_id': stock['id'], 'quantity': 1, 'unit': 'batch'}])
    assert soup['lines'][0]['sub_recipe_factor'] == 0.5  # 1 of 2 batches


@pytest.mark.parametrize('method', ['post', 'put'])
def test_quantity_text_longer_than_200_characters_is_422(client, ghee, method):
    long_line = line(ghee['id'], 1, 'g', quantity_text='1' + ' ' * 200)
    if method == 'post':
        response = client.post('/api/recipes', json={'title': 'Tart', 'lines': [long_line]})
    else:
        created = post_recipe(client)
        response = client.put(
            f'/api/recipes/{created["id"]}',
            json=replace_body(
                created,
                lines=[
                    long_line
                    | {
                        'id': None,
                        'group_label': None,
                        'item_size': None,
                        'sub_recipe_id': None,
                        'sub_recipe_variant_id': None,
                        'optional': False,
                        'prep_note': None,
                    }
                ],
            ),
        )
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'][-1] == 'quantity_text'
