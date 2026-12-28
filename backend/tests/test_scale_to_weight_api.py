"""Scaling to a target weight (#175): a recipe counted in layers, weighed whole, scaled to "1.5 kg".

A target weight of a recipe whose yield is not a weight goes through its measured weight (design doc, *Scaling*).
Each test builds an invented 2-layer sponge weighed at 1200 g, through the API. Factors are worked out by hand:
1.5 kg = 1500 g, 1500 / 1200 = 1.25; 3 lb = 3 x 453.59237 g = 1360.77711 g, / 1200 = 1.133980925.
"""

import pytest
from helpers import post


@pytest.fixture
def sponge(client):
    """A 2-layer sponge weighed at 1200 g, with a 'Lemon' variant that changes nothing about its weight."""
    flour = post(client, '/api/ingredients', {'name': 'Sample cake flour'})
    recipe = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample sponge',
            'yield_quantity': 2,
            'yield_unit': 'layers',
            'measured_weight_g': 1200,
            'lines': [{'ingredient_id': flour['id'], 'quantity': 300, 'unit': 'g'}],
        },
    )
    lemon = post(client, f'/api/recipes/{recipe["id"]}/variants', {'name': 'Lemon', 'operations': []})
    return {'recipe': recipe['id'], 'variant': lemon['id']}


def view(client, path, **params):
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ('amount', 'unit', 'factor', 'weight'),
    [(1.5, 'kg', 1.25, 1500), (1500, 'g', 1.25, 1500), (3, 'lb', 1.133980925, 1360.77711)],
)
def test_the_recipe_view_scales_to_a_target_weight_through_the_measured_weight(
    client, sponge, amount, unit, factor, weight
):
    body = view(client, f'/api/recipes/{sponge["recipe"]}/view', yield_amount=amount, yield_unit=unit)
    assert body['factor'] == pytest.approx(factor)
    assert body['measured_weight_g'] == pytest.approx(weight)
    assert body['yield_quantity'] == pytest.approx(2 * factor)  # 2.5 layers at x1.25


def test_a_variant_view_scales_to_a_target_weight(client, sponge):
    path = f'/api/recipes/{sponge["recipe"]}/variants/{sponge["variant"]}/view'
    body = view(client, path, yield_amount=1.5, yield_unit='kg')
    assert body['factor'] == pytest.approx(1.25)
    assert body['measured_weight_g'] == pytest.approx(1500)


def test_a_recipe_never_weighed_cannot_be_scaled_to_a_weight(client):
    recipe = post(client, '/api/recipes', {'title': 'Sample buns', 'yield_quantity': 12, 'yield_unit': 'buns'})
    response = client.get(f'/api/recipes/{recipe["id"]}/view', params={'yield_amount': 1.5, 'yield_unit': 'kg'})
    assert response.status_code == 422
    assert [e['loc'] for e in response.json()['detail']] == [['query', 'yield_amount']]


def test_a_shopping_list_says_the_scaled_measured_weight_so_its_scale_control_can_target_one(client, sponge):
    for path in (f'/api/recipes/{sponge["recipe"]}', f'/api/recipes/{sponge["recipe"]}/variants/{sponge["variant"]}'):
        body = view(client, f'{path}/shopping-list', yield_amount=1.5, yield_unit='kg')
        assert body['factor'] == pytest.approx(1.25)
        assert body['measured_weight_g'] == pytest.approx(1500)
        assert view(client, f'{path}/shopping-list')['measured_weight_g'] == pytest.approx(1200)


def test_a_list_across_recipes_scales_one_to_a_weight_and_says_its_measured_weight(client, sponge):
    chosen = [
        {'recipe_id': sponge['recipe'], 'yield_amount': 1.5, 'yield_unit': 'kg'},
        {'recipe_id': sponge['recipe'], 'variant_id': sponge['variant'], 'factor': 2},
    ]
    response = client.post('/api/shopping-list', json={'recipes': chosen})
    assert response.status_code == 200, response.text
    sources = response.json()['sources']
    assert [s['factor'] for s in sources] == pytest.approx([1.25, 2])
    assert [s['measured_weight_g'] for s in sources] == pytest.approx([1500, 2400])


def test_a_recipe_never_weighed_has_no_measured_weight_on_its_shopping_list(client):
    recipe = post(client, '/api/recipes', {'title': 'Sample buns', 'yield_quantity': 12, 'yield_unit': 'buns'})
    assert view(client, f'/api/recipes/{recipe["id"]}/shopping-list')['measured_weight_g'] is None


@pytest.mark.parametrize(
    ('yield_unit', 'measured', 'expected'),
    [
        ('layers', 1200, True),
        ('layers', None, False),  # never weighed
        ('g', 1200, False),  # a weight yield is scaled by the yield
        ('grams', 1200, False),  # an alias, as typed or imported
        ('Kilo', 1200, False),
        ('ק"ג', 1200, False),  # Hebrew, as #181 imports it
        ('pounds', 1200, False),
    ],
)
def test_the_views_say_whether_a_target_weight_goes_through_the_measured_weight(client, yield_unit, measured, expected):
    # The client must not guess which units are weights: the backend's unit table, aliases and all, decides.
    body = {'title': 'Sample cake', 'yield_quantity': 500, 'yield_unit': yield_unit, 'measured_weight_g': measured}
    recipe = post(client, '/api/recipes', body)
    path = f'/api/recipes/{recipe["id"]}'
    assert view(client, f'{path}/view')['targets_measured_weight'] is expected
    assert view(client, f'{path}/shopping-list')['targets_measured_weight'] is expected
    response = client.post('/api/shopping-list', json={'recipes': [{'recipe_id': recipe['id']}]})
    assert response.json()['sources'][0]['targets_measured_weight'] is expected


def test_a_weight_yield_written_as_an_alias_scales_by_the_yield_not_the_measured_weight(client):
    # 500 grams weighed at 1200 g (say, with its tin): 1 kg is twice the yield, never 1000 / 1200.
    body = {'title': 'Sample cake', 'yield_quantity': 500, 'yield_unit': 'grams', 'measured_weight_g': 1200}
    recipe = post(client, '/api/recipes', body)
    scaled = view(client, f'/api/recipes/{recipe["id"]}/view', yield_amount=1, yield_unit='kg')
    assert scaled['factor'] == pytest.approx(2)


def test_a_variant_with_its_own_measured_weight_scales_to_a_target_weight_by_it(client):
    # A v1 variant of a sponge weighed at 1000 g weighs its own batch at 500 g. 1000 g of the variant is twice it:
    # 2 x 300 g flour = 600 g. Of the base it is once (#287: a target is taken against the variant's own weight).
    flour = post(client, '/api/ingredients', {'name': 'Sample light flour'})
    recipe = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample weighed sponge',
            'yield_quantity': 2,
            'yield_unit': 'layers',
            'measured_weight_g': 1000,
            'lines': [{'ingredient_id': flour['id'], 'quantity': 300, 'unit': 'g'}],
        },
    )
    light = post(
        client,
        f'/api/recipes/{recipe["id"]}/variants',
        {'name': 'Light', 'operations': [{'op': 'set_meta', 'measured_weight_g': 500}]},
    )
    path = f'/api/recipes/{recipe["id"]}/variants/{light["id"]}'
    body = view(client, f'{path}/view', yield_amount=1000, yield_unit='g')
    assert (body['factor'], body['measured_weight_g'], body['yield_quantity']) == (2, 1000, 4)
    listed = view(client, f'{path}/shopping-list', yield_amount=1000, yield_unit='g')
    assert listed['factor'] == 2
    [flour_item] = listed['items']
    assert [total['text'] for total in flour_item['required']['totals']] == ['600 g']
    assert view(client, f'/api/recipes/{recipe["id"]}/view', yield_amount=1000, yield_unit='g')['factor'] == 1
