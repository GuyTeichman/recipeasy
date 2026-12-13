"""GET /api/recipes/{id}/view: a recipe as it should be shown, scaled and in the chosen units.

The state is built through the API (ingredients, then a recipe), with an invented recipe. Every
expected string is worked out by hand from the design doc's rounding rules, in the comments.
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
def biscuits(client):
    """Lemon-thyme biscuits, 24 biscuits, in two groups, with every kind of line display handles."""
    flour = post(client, '/api/ingredients', {'name': 'Spelt flour', 'density_g_per_ml': 0.53})
    butter = post(client, '/api/ingredients', {'name': 'Cultured butter', 'density_g_per_ml': 0.911})
    egg = post(
        client,
        '/api/ingredients',
        {'name': 'Duck egg', 'default_item_size': 'm', 'item_weights': {'m': {'weight_g': 70}}},
    )
    powder = post(client, '/api/ingredients', {'name': 'Rising powder', 'leavening': True})
    salt = post(client, '/api/ingredients', {'name': 'Flaky salt'})
    juice = post(client, '/api/ingredients', {'name': 'Meyer lemon juice', 'density_g_per_ml': 1.03})
    thyme = post(client, '/api/ingredients', {'name': 'Lemon thyme'})
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Lemon-thyme biscuits',
            'yield_quantity': 24,
            'yield_unit': 'biscuits',
            'work_time_s': 1200,
            'total_time_s': 2700,
            'complexity': 3,
            'tin_size': '2 flat trays',
            'source': 'Invented for tests',
            'notes': 'Keeps a week.',
            'tags': [{'name': 'Biscuit', 'kind': 'type'}],
            'lines': [
                {'group_label': 'Dough', 'ingredient_id': flour['id'], 'quantity': 250, 'unit': 'g'},
                {
                    'group_label': 'Dough',
                    'ingredient_id': butter['id'],
                    'quantity_text': '1/2',
                    'quantity': 0.5,
                    'unit': 'cup',
                    'prep_note': 'soft',
                },
                {'group_label': 'Dough', 'ingredient_id': egg['id'], 'quantity': 2, 'unit': 'egg'},
                {'group_label': 'Dough', 'ingredient_id': powder['id'], 'quantity': 1, 'unit': 'tsp'},
                {'group_label': 'Dough', 'ingredient_id': salt['id'], 'quantity_text': 'a pinch'},
                {
                    'group_label': 'Glaze',
                    'ingredient_id': juice['id'],
                    'quantity_text': '2-3',
                    'quantity': 3,
                    'unit': 'tbsp',
                },
                {
                    'group_label': 'Glaze',
                    'ingredient_id': thyme['id'],
                    'quantity': 2,
                    'unit': 'sprigs',
                    'optional': True,
                },
            ],
            'steps': [
                {'text': 'Rub the butter into the flour.', 'input_lines': [0, 1], 'duration_s': 300},
                {'text': 'Bake until golden.', 'temperature': 180, 'temperature_unit': 'C', 'input_steps': [0]},
            ],
        },
    )


def view(client, recipe_id, **params):
    response = client.get(f'/api/recipes/{recipe_id}/view', params=params)
    assert response.status_code == 200, response.text
    return response.json()


def texts(body):
    return [line['text'] for line in body['lines']]


def test_unscaled_view_shows_lines_as_entered_with_no_flags(client, biscuits):
    body = view(client, biscuits['id'], units='as_entered')

    assert body['factor'] == 1
    assert body['units'] == 'as_entered'
    assert body['title'] == 'Lemon-thyme biscuits'
    assert body['yield_text'] == '24 biscuits'
    # 250 g; ½ cup; 2 eggs; 1 tsp; 'a pinch' is unmeasured (null); 2-3 tbsp both ends; 2 sprigs is
    # a free-text unit, shown as typed.
    assert texts(body) == ['250 g', '½ cup', '2 eggs', '1 tsp', None, '2–3 tbsp', '2 sprigs']
    assert [line['name'] for line in body['lines']] == [
        'Spelt flour',
        'Cultured butter',
        'Duck egg',
        'Rising powder',
        'Flaky salt',
        'Meyer lemon juice',
        'Lemon thyme',
    ]
    assert [line['group_label'] for line in body['lines']] == ['Dough'] * 5 + ['Glaze'] * 2
    assert [line['optional'] for line in body['lines']] == [False] * 6 + [True]
    assert body['lines'][1]['prep_note'] == 'soft'
    assert body['lines'][4]['quantity_text'] == 'a pinch'
    assert all(line['flags'] == [] and line['note'] is None for line in body['lines'])
    assert [step['text'] for step in body['steps']] == ['Rub the butter into the flour.', 'Bake until golden.']
    assert body['steps'][0]['input_line_ids'] == [biscuits['lines'][0]['id'], biscuits['lines'][1]['id']]
    assert body['steps'][0]['duration_s'] == 300
    assert (body['steps'][1]['temperature'], body['steps'][1]['temperature_unit']) == (180, 'C')
    assert all(step['flags'] == [] for step in body['steps'])
    assert body['flags'] == []
    assert body['tin_size'] == '2 flat trays'
    assert (body['work_time_s'], body['total_time_s'], body['complexity']) == (1200, 2700, 3)
    assert (body['source'], body['notes']) == ('Invented for tests', 'Keeps a week.')
    assert [tag['name'] for tag in body['tags']] == ['Biscuit']
    assert body['photo_url'] is None
    assert 'photo' not in body  # the stored file name is never sent


def test_factor_scales_lines_and_flags_what_does_not_scale_cleanly(client, biscuits):
    body = view(client, biscuits['id'], factor=1.5, units='as_entered')

    assert body['factor'] == 1.5
    assert body['yield_text'] == '36 biscuits'  # 24 x 1.5
    # 375 g; 0.75 cup = ¾ cup; 3 eggs (whole: no flag); 1½ tsp; pinch; 3-4.5 tbsp -> "3–4½ tbsp";
    # sprigs are free text: not scaled, flagged.
    assert texts(body) == ['375 g', '¾ cup', '3 eggs', '1½ tsp', None, '3–4½ tbsp', '2 sprigs']
    assert [line['flags'] for line in body['lines']] == [[], [], [], ['leavening'], [], [], ['unknown_unit']]
    assert [step['flags'] for step in body['steps']] == [['step_needs_review'], ['step_needs_review']]
    assert body['flags'] == ['tin_size']
    assert body['tin_size'] == '2 flat trays'  # never rewritten


def test_fractional_egg_count_is_flagged(client, biscuits):
    body = view(client, biscuits['id'], factor=1.25, units='as_entered')

    # 2 x 1.25 = 2.5 eggs; 2-3 tbsp x 1.25 = 2.5-3.75 tbsp, and ¾ is a spoon size.
    assert body['lines'][2]['text'] == '2½ eggs'
    assert body['lines'][2]['flags'] == ['fractional_count']
    assert body['lines'][5]['text'] == '2½–3¾ tbsp'
    assert body['yield_text'] == '30 biscuits'  # 24 x 1.25


def test_target_yield_scales_by_the_matching_factor(client, biscuits):
    body = view(client, biscuits['id'], yield_amount=36)

    assert body['factor'] == 1.5  # 36 / 24
    assert body['yield_text'] == '36 biscuits'
    assert body['lines'][0]['text'] == '375 g'


def test_target_yield_with_its_own_unit(client, biscuits):
    body = view(client, biscuits['id'], yield_amount=12, yield_unit='biscuits')

    assert body['factor'] == 0.5
    assert body['lines'][0]['text'] == '125 g'


def test_metric_weight_converts_through_density_and_item_weight(client, biscuits):
    body = view(client, biscuits['id'], units='metric_weight')

    assert body['units'] == 'metric_weight'
    # ½ US cup = 118.29 ml x 0.911 g/ml = 107.77 g -> 108 g. 2 medium duck eggs x 70 g = 140 g.
    # Rising powder has no density: shown as entered, with a note. Juice 2-3 tbsp = 29.57-44.36 ml
    # x 1.03 = 30.46-45.69 g -> "30–46 g".
    assert texts(body) == ['250 g', '108 g', '140 g', '1 tsp', None, '30–46 g', '2 sprigs']
    assert body['lines'][3]['note'] == 'missing_density'
    assert [line['note'] for i, line in enumerate(body['lines']) if i != 3] == [None] * 6


def test_units_default_to_metric_weight(client, biscuits):
    body = view(client, biscuits['id'])

    assert body['units'] == 'metric_weight'
    # The same hand-worked grams as above: ½ cup butter -> 108 g, 2 duck eggs -> 140 g, juice 2-3 tbsp
    # -> 30–46 g; rising powder has no density, so it stays '1 tsp' with a note.
    assert texts(body) == ['250 g', '108 g', '140 g', '1 tsp', None, '30–46 g', '2 sprigs']
    assert body['lines'][3]['note'] == 'missing_density'


def test_metric_volume_scaled(client, biscuits):
    body = view(client, biscuits['id'], factor=1.5, units='metric_volume')

    # 375 g / 0.53 g/ml = 707.5 ml -> 708 ml. Eggs stay counts under metric volume.
    assert body['lines'][0]['text'] == '708 ml'
    assert body['lines'][2]['text'] == '3 eggs'


def test_sub_recipe_line_is_named_by_the_sub_recipe(client, biscuits):
    cream = post(client, '/api/recipes', {'title': 'Thyme cream', 'yield_quantity': 300, 'yield_unit': 'g'})
    sandwich = post(
        client,
        '/api/recipes',
        {
            'title': 'Biscuit sandwiches',
            'lines': [
                {'sub_recipe_id': biscuits['id'], 'quantity': 1, 'unit': 'x'},
                {'sub_recipe_id': cream['id'], 'quantity': 150, 'unit': 'g'},
            ],
        },
    )

    body = view(client, sandwich['id'])

    assert [line['name'] for line in body['lines']] == ['Lemon-thyme biscuits', 'Thyme cream']
    assert [line['sub_recipe_id'] for line in body['lines']] == [biscuits['id'], cream['id']]
    assert texts(body) == ['1\u00d7', '150 g']  # a multiple displays as "1×" (#26)


def test_yield_in_a_known_unit_is_rounded_like_a_quantity(client):
    recipe = post(client, '/api/recipes', {'title': 'Thyme cream', 'yield_quantity': 800, 'yield_unit': 'g'})

    assert view(client, recipe['id'], factor=1.5)['yield_text'] == '1.2 kg'  # 1200 g -> kg rule


def test_yield_label_is_shown_and_cannot_be_scaled_to(client):
    recipe = post(client, '/api/recipes', {'title': 'Thyme cream', 'yield_label': 'one bowl'})

    assert view(client, recipe['id'])['yield_text'] == 'one bowl'
    response = client.get(f'/api/recipes/{recipe["id"]}/view', params={'yield_amount': 2})
    assert response.status_code == 422


def test_no_yield_gives_no_yield_text(client):
    recipe = post(client, '/api/recipes', {'title': 'Thyme cream'})

    assert view(client, recipe['id'])['yield_text'] is None


@pytest.mark.parametrize(
    'params',
    [
        {'factor': 0},
        {'factor': -1},
        {'factor': 'nan'},
        {'factor': 1001},
        {'factor': 2, 'yield_amount': 48},
        {'yield_unit': 'biscuits'},
        {'yield_amount': 2, 'yield_unit': 'kg'},  # biscuits are not a mass
        {'yield_amount': 24001},  # factor 1000.04: above the limit
        {'yield_amount': 0.01},  # factor 1/2400: below the limit
        {'yield_amount': 5e-324},  # the factor underflows to 0
        {'units': 'imperial'},
    ],
)
def test_invalid_parameters_are_422(client, biscuits, params):
    response = client.get(f'/api/recipes/{biscuits["id"]}/view', params=params)

    assert response.status_code == 422, response.text


def test_unknown_recipe_is_404(client):
    response = client.get(f'/api/recipes/{uuid.uuid4()}/view')

    assert response.status_code == 404
