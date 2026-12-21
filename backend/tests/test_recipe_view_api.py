"""GET /api/recipes/{id}/view: a recipe as it should be shown, scaled and in the chosen units.

The state is built through the API (ingredients, then a recipe), with an invented recipe. Every
expected string is worked out by hand from the design doc's rounding rules, in the comments.
"""

import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from recipeasy import db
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
    flour = post(client, '/api/ingredients', {'name': 'Einkorn flour', 'density_g_per_ml': 0.53})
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
    # 250 g; ½ cup; 2 eggs, typed with the unit `egg`, which the name says instead ("2 duck eggs", not "2 eggs Duck
    # egg", #124); 1 tsp; 'a pinch' is unmeasured (null); 2-3 tbsp both ends; 2 sprigs is a free-text unit, shown
    # as typed.
    assert texts(body) == ['250 g', '½ cup', '2', '1 tsp', None, '2–3 tbsp', '2 sprigs']
    assert body['lines'][2]['display_name'] == 'duck eggs'
    assert [line['name'] for line in body['lines']] == [
        'Einkorn flour',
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
    # sprigs are free text, scaled as a count: 2 x 1.5 = 3 sprigs, whole, so no flag.
    assert texts(body) == ['375 g', '¾ cup', '3', '1½ tsp', None, '3–4½ tbsp', '3 sprigs']
    assert [line['flags'] for line in body['lines']] == [[], [], [], ['leavening'], [], [], []]
    assert [step['flags'] for step in body['steps']] == [['step_needs_review'], ['step_needs_review']]
    assert body['flags'] == ['tin_size']
    assert body['tin_size'] == '2 flat trays'  # never rewritten


def test_fractional_egg_count_is_flagged(client, biscuits):
    body = view(client, biscuits['id'], factor=1.25, units='as_entered')

    # 2 x 1.25 = 2.5 eggs; 2-3 tbsp x 1.25 = 2.5-3.75 tbsp, and ¾ is a spoon size.
    assert (body['lines'][2]['text'], body['lines'][2]['display_name']) == ('2½', 'duck eggs')
    assert body['lines'][2]['flags'] == ['fractional_count']
    assert body['lines'][5]['text'] == '2½–3¾ tbsp'
    # 2 sprigs x 1.25 = 2.5 sprigs: a free-text unit is a count, so half a sprig is flagged too.
    assert body['lines'][6]['text'] == '2½ sprigs'
    assert body['lines'][6]['flags'] == ['fractional_count']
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
    assert (body['lines'][2]['text'], body['lines'][2]['display_name']) == ('3', 'duck eggs')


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
        {'units': 'us_customary'},  # imperial is a preference since #169; this is not
    ],
)
def test_invalid_parameters_are_422(client, biscuits, params):
    response = client.get(f'/api/recipes/{biscuits["id"]}/view', params=params)

    assert response.status_code == 422, response.text


def test_unknown_recipe_is_404(client):
    response = client.get(f'/api/recipes/{uuid.uuid4()}/view')

    assert response.status_code == 404


@pytest.fixture
def layer_cake(client):
    """Hazelnut layer cake: 2x sponge (which takes 50 g of a 100 g brown butter), 400 g of an 800 g
    buttercream, and a crumble as needed. Built through the API, sub-recipes first."""
    flour = post(client, '/api/ingredients', {'name': 'Hazelnut flour'})
    egg = post(client, '/api/ingredients', {'name': 'Hen egg', 'item_weights': {'each': {'weight_g': 50}}})
    powder = post(client, '/api/ingredients', {'name': 'Rising powder', 'leavening': True})
    milk = post(client, '/api/ingredients', {'name': 'Oat drink', 'density_g_per_ml': 1.0})
    butter = post(client, '/api/ingredients', {'name': 'Cultured butter'})
    nibs = post(client, '/api/ingredients', {'name': 'Cocoa nibs'})
    brown_butter = post(
        client,
        '/api/recipes',
        {
            'title': 'Brown butter',
            'yield_quantity': 100,
            'yield_unit': 'g',
            'lines': [{'ingredient_id': butter['id'], 'quantity': 120, 'unit': 'g'}],
        },
    )
    sponge = post(
        client,
        '/api/recipes',
        {
            'title': 'Hazelnut sponge',
            'yield_quantity': 900,
            'yield_unit': 'g',
            'tin_size': '20 cm round',
            'lines': [
                {'ingredient_id': flour['id'], 'quantity': 200, 'unit': 'g'},
                {'ingredient_id': egg['id'], 'quantity': 3, 'unit': 'egg'},
                {'ingredient_id': powder['id'], 'quantity': 1, 'unit': 'tsp'},
                {'ingredient_id': milk['id'], 'quantity_text': '1/2', 'quantity': 0.5, 'unit': 'cup'},
                {'sub_recipe_id': brown_butter['id'], 'quantity': 50, 'unit': 'g'},
            ],
            'steps': [{'text': 'Whisk and bake.', 'temperature': 170, 'temperature_unit': 'C'}],
        },
    )
    buttercream = post(
        client,
        '/api/recipes',
        {
            'title': 'Coffee buttercream',
            'yield_quantity': 800,
            'yield_unit': 'g',
            'lines': [{'ingredient_id': butter['id'], 'quantity': 240, 'unit': 'g'}],
            'steps': [{'text': 'Beat until pale.'}],
        },
    )
    crumble = post(
        client,
        '/api/recipes',
        {
            'title': 'Nib crumble',
            'yield_quantity': 150,
            'yield_unit': 'g',
            'lines': [{'ingredient_id': nibs['id'], 'quantity': 100, 'unit': 'g'}],
        },
    )
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Hazelnut layer cake',
            'lines': [
                {'sub_recipe_id': sponge['id'], 'quantity': 2, 'unit': 'x'},
                {'sub_recipe_id': buttercream['id'], 'quantity': 400, 'unit': 'g'},
                {'sub_recipe_id': crumble['id'], 'quantity_text': 'as needed', 'optional': True},
                {'ingredient_id': nibs['id'], 'quantity': 10, 'unit': 'g'},
            ],
        },
    )
    return cake, sponge, buttercream, crumble, brown_butter


def test_sub_recipe_lines_carry_the_sub_recipe_at_its_share(client, layer_cake):
    cake, sponge, buttercream, crumble, brown_butter = layer_cake

    body = view(client, cake['id'], units='as_entered')

    sponge_line, cream_line, crumble_line, nibs_line = body['lines']
    assert nibs_line['sub_recipe'] is None  # an ingredient line has none
    assert texts(body) == ['2\u00d7', '400 g', None, '10 g']
    assert all(line['flags'] == [] for line in body['lines'])  # unscaled: "as needed" is as the recipe says

    made = sponge_line['sub_recipe']
    assert (made['id'], made['title'], made['factor']) == (sponge['id'], 'Hazelnut sponge', 2)
    assert made['factor_text'] == '2\u00d7'
    assert made['has_flags'] is True  # its tin, leavening and step
    assert made['yield_text'] == '1.8 kg'  # 900 g x 2 = 1800 g -> kg rule
    assert made['tin_size'] == '20 cm round'
    assert made['flags'] == ['tin_size']
    # 200 g x 2; 3 eggs x 2; 1 tsp x 2 (leavening, flagged); ½ cup x 2 = 1 cup; 50 g of brown butter x 2.
    assert [line['text'] for line in made['lines']] == ['400 g', '6', '2 tsp', '1 cup', '100 g']
    assert [line['flags'] for line in made['lines']] == [[], [], ['leavening'], [], []]
    assert [line['name'] for line in made['lines']][:2] == ['Hazelnut flour', 'Hen egg']
    assert [step['text'] for step in made['steps']] == ['Whisk and bake.']
    assert made['steps'][0]['flags'] == ['step_needs_review']
    assert (made['steps'][0]['temperature'], made['steps'][0]['temperature_unit']) == (170, 'C')

    # Two levels down: 50 g of a 100 g yield is half, of a sponge made twice: once.
    browned = made['lines'][4]['sub_recipe']
    assert (browned['id'], browned['title'], browned['factor']) == (brown_butter['id'], 'Brown butter', 1)
    assert browned['yield_text'] == '100 g'
    assert [line['text'] for line in browned['lines']] == ['120 g']
    assert browned['flags'] == [] and browned['lines'][0]['flags'] == []
    assert (browned['factor_text'], browned['has_flags']) == ('1\u00d7', False)

    # 400 g of an 800 g yield: half.
    cream = cream_line['sub_recipe']
    assert (cream['id'], cream['factor'], cream['yield_text']) == (buttercream['id'], 0.5, '400 g')
    assert [line['text'] for line in cream['lines']] == ['120 g']  # 240 g x 0.5
    assert cream['factor_text'] == '0.5\u00d7'
    assert cream['has_flags'] is True  # made at half: its step is flagged
    assert cream['steps'][0]['flags'] == ['step_needs_review']

    # As needed: no factor, the crumble exactly as stored.
    shown = crumble_line['sub_recipe']
    assert (shown['id'], shown['factor'], shown['yield_text']) == (crumble['id'], None, '150 g')
    assert [line['text'] for line in shown['lines']] == ['100 g']
    assert shown['flags'] == [] and shown['lines'][0]['flags'] == []
    assert (shown['factor_text'], shown['has_flags']) == (None, False)


def test_scaling_passes_down_and_flags_an_as_needed_sub_recipe(client, layer_cake):
    cake, *_ = layer_cake

    body = view(client, cake['id'], factor=1.5, units='as_entered')

    sponge_line, cream_line, crumble_line, nibs_line = body['lines']
    assert texts(body) == ['3\u00d7', '600 g', None, '15 g']
    assert crumble_line['flags'] == ['unknown_sub_recipe_factor']
    made = sponge_line['sub_recipe']
    assert made['factor'] == 3  # 2 x 1.5
    assert made['yield_text'] == '2.7 kg'  # 900 g x 3
    assert [line['text'] for line in made['lines']] == ['600 g', '9', '3 tsp', '1½ cups', '150 g']
    assert made['lines'][4]['sub_recipe']['factor'] == 1.5  # 3 x (50 / 100)
    assert made['lines'][4]['sub_recipe']['lines'][0]['text'] == '180 g'  # 120 g x 1.5
    cream = cream_line['sub_recipe']
    assert (cream['factor'], cream['lines'][0]['text']) == (0.75, '180 g')  # 600 / 800; 240 g x 0.75
    shown = crumble_line['sub_recipe']
    assert (shown['factor'], shown['lines'][0]['text'], shown['lines'][0]['flags']) == (None, '100 g', [])


def test_sub_recipe_lines_are_shown_in_the_chosen_units(client, layer_cake):
    cake, *_ = layer_cake

    body = view(client, cake['id'], units='metric_weight')

    made = body['lines'][0]['sub_recipe']
    # 3 eggs x 2 x 50 g = 300 g. ½ US cup x 2 = 236.59 ml x 1.0 g/ml -> 237 g. No density for the
    # powder: as entered, with a note.
    assert [line['text'] for line in made['lines']] == ['400 g', '300 g', '2 tsp', '237 g', '100 g']
    assert made['lines'][2]['note'] == 'missing_density'


def test_sub_recipes_nested_too_deep_is_409(client):
    recipe = post(client, '/api/recipes', {'title': 'Level 0'})
    for level in range(1, 18):  # 17 levels below the top: one more than scaling follows
        recipe = post(
            client,
            '/api/recipes',
            {'title': f'Level {level}', 'lines': [{'sub_recipe_id': recipe['id'], 'quantity': 1, 'unit': 'x'}]},
        )

    response = client.get(f'/api/recipes/{recipe["id"]}/view')

    assert response.status_code == 409
    assert 'deep' in response.json()['detail']


def test_a_tiny_factor_reads_as_less_than_a_hundredth(client, layer_cake):
    cake, *_ = layer_cake

    body = view(client, cake['id'], factor=0.001)

    made = body['lines'][0]['sub_recipe']
    assert made['factor'] == pytest.approx(0.002)  # 2 x 0.001
    assert made['factor_text'] == '<0.01\u00d7'


def test_has_flags_reports_a_flag_anywhere_below(client):
    cream = post(
        client,
        '/api/recipes',
        {
            'title': 'Whipped cream',
            'yield_quantity': 200,
            'yield_unit': 'g',
            'steps': [{'text': 'Whip to soft peaks.'}],
        },
    )
    # The filling has no steps or tin, and is made once: nothing of its own to flag.
    filling = post(
        client,
        '/api/recipes',
        {'title': 'Filling', 'lines': [{'sub_recipe_id': cream['id'], 'quantity': 100, 'unit': 'g'}]},
    )
    tart = post(
        client,
        '/api/recipes',
        {'title': 'Tart', 'lines': [{'sub_recipe_id': filling['id'], 'quantity': 1, 'unit': 'x'}]},
    )

    body = view(client, tart['id'])

    shown = body['lines'][0]['sub_recipe']
    assert shown['factor'] == 1 and shown['flags'] == [] and shown['lines'][0]['flags'] == []
    # 100 g of a 200 g cream: made at half, so its step is flagged, two levels down.
    inner = shown['lines'][0]['sub_recipe']
    assert (inner['factor'], inner['steps'][0]['flags'], inner['has_flags']) == (0.5, ['step_needs_review'], True)
    assert shown['has_flags'] is True


def test_target_yield_passes_its_factor_down(client, layer_cake):
    _, sponge, *_ = layer_cake
    trifle = post(
        client,
        '/api/recipes',
        {
            'title': 'Trifle',
            'yield_quantity': 4,
            'yield_unit': 'bowls',
            'lines': [{'sub_recipe_id': sponge['id'], 'quantity': 1, 'unit': 'x'}],
        },
    )

    body = view(client, trifle['id'], yield_amount=6, units='as_entered')

    assert body['factor'] == 1.5  # 6 / 4 bowls
    assert body['yield_text'] == '6 bowls'
    made = body['lines'][0]['sub_recipe']
    assert (made['factor'], made['factor_text'], made['yield_text']) == (1.5, '1.5\u00d7', '1.35 kg')  # 900 g x 1.5
    # 200 g x 1.5; 3 eggs x 1.5 = 4.5 (flagged); 1 tsp x 1.5 (leavening); ½ cup x 1.5 = ¾ cup; 50 g x 1.5.
    assert [line['text'] for line in made['lines']] == ['300 g', '4\u00bd', '1\u00bd tsp', '\u00be cup', '75 g']
    assert [line['flags'] for line in made['lines']] == [[], ['fractional_count'], ['leavening'], [], []]
    browned = made['lines'][4]['sub_recipe']
    assert (browned['factor'], browned['lines'][0]['text']) == (0.75, '90 g')  # 1.5 x 50/100; 120 g x 0.75


def test_a_sub_recipe_whose_factor_cannot_be_worked_out_is_shown_as_stored(client, tmp_path, layer_cake):
    cake, _, buttercream, *_ = layer_cake
    # A line stranded before saving checked it: 400 g of a buttercream that no longer has a yield.
    # Saving and yield changes refuse this now, so only the database can set it up.
    conn = sqlite3.connect(tmp_path / db.DATABASE_FILENAME)
    with conn:
        conn.execute('UPDATE recipe SET yield_quantity = NULL, yield_unit = NULL WHERE id = ?', (buttercream['id'],))
    conn.close()

    body = view(client, cake['id'])

    cream_line = body['lines'][1]
    assert (cream_line['text'], cream_line['flags']) == ('400 g', ['unknown_sub_recipe_factor'])
    cream = cream_line['sub_recipe']
    assert (cream['factor'], cream['factor_text'], cream['yield_text']) == (None, None, None)
    assert [line['text'] for line in cream['lines']] == ['240 g']  # as stored
    assert cream['steps'][0]['flags'] == [] and cream['has_flags'] is False


@pytest.fixture
def herbs(client):
    """Invented herb salad whose amounts were typed with their free-text units, as the API allows (#148)."""
    thyme = post(client, '/api/ingredients', {'name': 'Sample thyme'})
    parsley = post(client, '/api/ingredients', {'name': 'Sample parsley'})
    sage = post(client, '/api/ingredients', {'name': 'Sample sage'})
    mint = post(client, '/api/ingredients', {'name': 'Sample mint'})
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Sample herb salad',
            'yield_quantity': 2,
            'yield_unit': 'bowls',
            'lines': [
                {'ingredient_id': thyme['id'], 'quantity_text': '2 sprigs', 'quantity': 2, 'unit': 'sprigs'},
                {'ingredient_id': parsley['id'], 'quantity_text': '3 handfuls', 'quantity': 3, 'unit': 'handfuls'},
                {'ingredient_id': sage['id'], 'quantity_text': '1 sprig', 'quantity': 1, 'unit': 'sprigs'},
                {'ingredient_id': mint['id'], 'quantity_text': '2-3 sprigs', 'quantity': 3, 'unit': 'sprigs'},
            ],
            'steps': [
                {
                    'text': 'Toss everything together.',
                    'input_lines': [0, 1, 2, 3],
                    'portions': [{'line': 0, 'text': '1'}, {'line': 3, 'text': '1'}],
                },
            ],
        },
    )


def test_an_amount_typed_with_its_free_text_unit_names_the_unit_once(client, herbs):
    body = view(client, herbs['id'], units='as_entered')

    # As typed, never "2 sprigs sprigs" (#148): the typed text already ends in the unit's word, its case and
    # number folded ("1 sprig" of a "sprigs" line).
    assert texts(body) == ['2 sprigs', '3 handfuls', '1 sprig', '2-3 sprigs']
    assert [line['display_name'] for line in body['lines']] == [
        'sample thyme',
        'sample parsley',
        'sample sage',
        'sample mint',
    ]
    # All of a line, the step's share of it, reads the same.
    portions = body['steps'][0]['portions']
    assert portions[herbs['lines'][0]['id']]['amount_text'] == '2 sprigs'
    assert portions[herbs['lines'][3]['id']]['amount_text'] == '2-3 sprigs'


def test_a_scaled_amount_typed_with_its_free_text_unit_names_the_unit_once(client, herbs):
    body = view(client, herbs['id'], factor=1.5, units='as_entered')

    # Rebuilt from the scaled number: 2 x 1.5 = 3 sprigs; 3 x 1.5 = 4.5 handfuls; 1 x 1.5 = 1.5 sprigs; the range
    # 2-3 x 1.5 = 3 to 4.5 sprigs.
    assert texts(body) == ['3 sprigs', '4½ handfuls', '1½ sprigs', '3–4½ sprigs']
    portions = body['steps'][0]['portions']
    assert portions[herbs['lines'][0]['id']]['amount_text'] == '3 sprigs'
