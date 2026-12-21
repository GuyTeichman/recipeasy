"""GET /api/recipes/{id}/scaled: a recipe scaled with its sub-recipes, over a really migrated database.

State is built through the API (ingredients, then sub-recipes, then the recipe using them), with
invented recipes. Expected values are worked out by hand in comments.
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


def ingredient_line(ingredient, quantity, unit):
    return {'ingredient_id': ingredient['id'], 'quantity': quantity, 'unit': unit}


@pytest.fixture
def layer_cake(client):
    """Invented: 2x a 1 kg pound cake (with eggs, baking powder and a tin) + 400 g of an 800 g buttercream."""
    butter = post(client, '/api/ingredients', {'name': 'Cultured butter'})
    egg = post(client, '/api/ingredients', {'name': 'Duck egg'})
    powder = post(client, '/api/ingredients', {'name': 'Double-acting powder', 'leavening': True})
    pound = post(
        client,
        '/api/recipes',
        {
            'title': 'Pound cake',
            'yield_quantity': 1,
            'yield_unit': 'kg',
            'tin_size': '20 cm round',
            'lines': [
                ingredient_line(butter, 250, 'g'),
                ingredient_line(egg, 4, 'egg'),
                ingredient_line(powder, 1, 'tsp'),
            ],
            'steps': [{'text': 'Bake for 50 minutes.'}],
        },
    )
    cream = post(
        client,
        '/api/recipes',
        {
            'title': 'Buttercream',
            'yield_quantity': 800,
            'yield_unit': 'g',
            'lines': [ingredient_line(egg, 3, 'egg'), ingredient_line(butter, 400, 'g')],
        },
    )
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Layer cake',
            'lines': [
                {'sub_recipe_id': pound['id'], 'quantity': 2, 'unit': 'x'},
                {'sub_recipe_id': cream['id'], 'quantity': 400, 'unit': 'g'},
            ],
        },
    )
    return cake, pound, cream


def test_scaled_layer_cake_passes_the_factor_down(client, layer_cake):
    cake, pound, cream = layer_cake
    response = client.get(f'/api/recipes/{cake["id"]}/scaled', params={'factor': 1.5})
    assert response.status_code == 200, response.text
    tree = response.json()

    assert tree['line_id'] is None
    assert tree['factor'] == 1.5
    assert tree['recipe']['id'] == cake['id']
    sponge_line, cream_line = tree['recipe']['lines']
    assert sponge_line['quantity'] == pytest.approx(3)  # 2x x 1.5
    assert sponge_line['scaled_by'] == pytest.approx(1.5)
    assert sponge_line['quantity_text'] is None
    assert sponge_line['sub_recipe_factor'] == pytest.approx(3)  # 3x of the pound cake
    assert cream_line['quantity'] == pytest.approx(600)  # 400 g x 1.5
    assert cream_line['normalised_quantity'] == pytest.approx(600)  # stored 400 g, scaled with the line
    assert cream_line['sub_recipe_factor'] == pytest.approx(0.75)  # 600 g of 800 g
    assert tree['flags'] == []  # no steps, no tin, and "2 x" is not an unknown unit

    sponge, icing = tree['sub_recipes']
    assert sponge['line_id'] == sponge_line['id']
    assert sponge['recipe']['id'] == pound['id']
    assert sponge['factor'] == pytest.approx(3)  # 1.5 x 2
    assert [ln['quantity'] for ln in sponge['recipe']['lines']] == [
        pytest.approx(750),  # 250 g butter x 3
        pytest.approx(12),  # 4 eggs x 3: whole
        pytest.approx(3),  # 1 tsp powder x 3
    ]
    assert sponge['recipe']['yield_quantity'] == pytest.approx(3)  # 1 kg x 3
    powder_line = sponge['recipe']['lines'][2]['id']
    assert sponge['flags'] == [
        {'target': 'line', 'target_id': powder_line, 'reason': 'leavening', 'index': None},
        {'target': 'recipe', 'target_id': pound['id'], 'reason': 'tin_size', 'index': None},
        {'target': 'step', 'target_id': pound['steps'][0]['id'], 'reason': 'step_needs_review', 'index': None},
    ]
    assert sponge['sub_recipes'] == []

    assert icing['line_id'] == cream_line['id']
    assert icing['factor'] == pytest.approx(0.75)  # 1.5 x 400/800
    assert [ln['quantity'] for ln in icing['recipe']['lines']] == [
        pytest.approx(2.25),  # 3 eggs x 0.75: fractional, flagged
        pytest.approx(300),  # 400 g x 0.75
    ]
    eggs_line = icing['recipe']['lines'][0]['id']
    assert icing['flags'] == [{'target': 'line', 'target_id': eggs_line, 'reason': 'fractional_count', 'index': None}]


def test_scaling_leaves_the_stored_recipe_alone(client, layer_cake):
    cake, pound, _ = layer_cake
    client.get(f'/api/recipes/{cake["id"]}/scaled', params={'factor': 2})
    assert client.get(f'/api/recipes/{pound["id"]}').json() == pound


def test_stored_lines_are_unscaled(client, layer_cake):
    cake, _, _ = layer_cake
    assert [ln['scaled_by'] for ln in cake['lines']] == [1, 1]


def test_factor_is_required(client, layer_cake):
    cake, _, _ = layer_cake
    assert client.get(f'/api/recipes/{cake["id"]}/scaled').status_code == 422


@pytest.mark.parametrize('factor', ['0', '-1', 'inf', 'nan', 'abc', '1001', '0.0009', '5e-324'])
def test_factor_must_be_positive_finite_and_bounded(client, layer_cake, factor):
    cake, _, _ = layer_cake
    response = client.get(f'/api/recipes/{cake["id"]}/scaled', params={'factor': factor})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['query', 'factor']


def test_scaling_a_missing_recipe_is_404(client):
    assert client.get('/api/recipes/nope/scaled', params={'factor': 2}).status_code == 404


def test_sub_recipes_nested_too_deep_is_409(client):
    recipe = post(client, '/api/recipes', {'title': 'Level 0'})
    for level in range(1, 18):  # 17 levels below the top: one more than scaling follows
        recipe = post(
            client,
            '/api/recipes',
            {'title': f'Level {level}', 'lines': [{'sub_recipe_id': recipe['id'], 'quantity': 1, 'unit': 'x'}]},
        )
    response = client.get(f'/api/recipes/{recipe["id"]}/scaled', params={'factor': 2})
    assert response.status_code == 409
    assert 'deep' in response.json()['detail']


@pytest.mark.parametrize('factor', [0.001, 1000])
def test_factor_bounds_are_allowed(client, layer_cake, factor):
    cake, _, _ = layer_cake
    assert client.get(f'/api/recipes/{cake["id"]}/scaled', params={'factor': factor}).status_code == 200


def test_amounts_out_of_range_are_409_not_500(client, layer_cake):
    _, pound, _ = layer_cake
    huge = post(
        client,
        '/api/recipes',
        {'title': 'Huge', 'lines': [{'sub_recipe_id': pound['id'], 'quantity': 1e306, 'unit': 'x'}]},
    )
    # 1e306 x 1000 = 1e309: more than a float holds.
    response = client.get(f'/api/recipes/{huge["id"]}/scaled', params={'factor': 1000})
    assert response.status_code == 409
    assert 'out of range' in response.json()['detail']


def test_factors_are_rounded_to_ten_significant_digits(client):
    sponge = post(client, '/api/recipes', {'title': 'Sponge', 'yield_quantity': 1, 'yield_unit': 'kg'})
    trifle = post(
        client,
        '/api/recipes',
        {'title': 'Trifle', 'lines': [{'sub_recipe_id': sponge['id'], 'quantity': 3, 'unit': 'x'}]},
    )
    tree = client.get(f'/api/recipes/{trifle["id"]}/scaled', params={'factor': 0.1}).json()
    # 0.1 x 3 = 0.3, which floats compute as 0.30000000000000004.
    (line,) = tree['recipe']['lines']
    assert (line['quantity'], line['sub_recipe_factor'], line['scaled_by']) == (pytest.approx(0.3), 0.3, 0.1)
    (node,) = tree['sub_recipes']
    assert node['factor'] == 0.3


def test_free_text_yield_scaled_to_a_fraction_is_flagged(client):
    sponge = post(client, '/api/recipes', {'title': 'Sponge', 'yield_quantity': 2, 'yield_unit': 'layers'})
    tree = client.get(f'/api/recipes/{sponge["id"]}/scaled', params={'factor': 1.25}).json()
    assert tree['recipe']['yield_quantity'] == pytest.approx(2.5)  # 2 layers x 1.25
    assert tree['flags'] == [
        {'target': 'recipe', 'target_id': sponge['id'], 'reason': 'fractional_count', 'index': None}
    ]


def test_as_needed_sub_recipe_is_shown_unscaled_and_flagged_when_scaled(client):
    ganache = post(client, '/api/recipes', {'title': 'Ganache', 'yield_quantity': 300, 'yield_unit': 'g'})
    cake = post(
        client,
        '/api/recipes',
        {'title': 'Cake', 'lines': [{'sub_recipe_id': ganache['id'], 'quantity_text': 'as needed', 'optional': True}]},
    )
    line_id = cake['lines'][0]['id']
    tree = client.get(f'/api/recipes/{cake["id"]}/scaled', params={'factor': 2}).json()
    assert tree['flags'] == [
        {'target': 'line', 'target_id': line_id, 'reason': 'unknown_sub_recipe_factor', 'index': None}
    ]
    (node,) = tree['sub_recipes']
    assert (node['factor'], node['recipe']['yield_quantity']) == (None, 300)
    unscaled = client.get(f'/api/recipes/{cake["id"]}/scaled', params={'factor': 1}).json()
    assert unscaled['flags'] == []


def test_scaled_and_normalised_quantities_are_rounded_to_ten_significant_digits(client):
    sugar = post(client, '/api/ingredients', {'name': 'Muscovado'})
    tart = post(client, '/api/recipes', {'title': 'Tart', 'lines': [ingredient_line(sugar, 3, 'g')]})
    tree = client.get(f'/api/recipes/{tart["id"]}/scaled', params={'factor': 0.1}).json()
    # 3 g x 0.1 = 0.3 g, which floats compute as 0.30000000000000004.
    (line,) = tree['recipe']['lines']
    assert (line['quantity'], line['normalised_quantity']) == (0.3, 0.3)
