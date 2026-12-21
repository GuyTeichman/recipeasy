"""Regions over the API (#67, PR 2): `region` and `region_inferred` on recipes, `regional_item_weights` on ingredients.

Every test drives a real app over a really migrated database (the seeded Egg included) and builds its state through
the API, with invented recipes. Grams are worked out by hand from the plan's table: US egg S/M/L/XL 38/44/50/56 g,
EU egg M/L 51/60 g; Egg's default size is L.
"""

import pytest
from fastapi.testclient import TestClient

from recipeasy.main import create_app

EGG = 'a3a6b963-6907-4629-95a0-320bde2fd067'
US_EGG = 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): '


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def post(client, path, body):
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def eggs(quantity, item_size='l', **fields):
    return {'ingredient_id': EGG, 'quantity': quantity, 'unit': 'eggs', 'item_size': item_size, **fields}


def put_body(recipe, **changes):
    """A full PUT body for a stored recipe with no steps or tags, every field sent back as read."""
    line_fields = (
        'id',
        'group_label',
        'quantity_text',
        'quantity',
        'unit',
        'item_size',
        'ingredient_id',
        'sub_recipe_id',
        'sub_recipe_variant_id',
        'optional',
        'prep_note',
    )
    fields = (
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
    body = {key: recipe[key] for key in fields}
    body |= {'lines': [{k: line[k] for k in line_fields} for line in recipe['lines']], 'steps': [], 'tags': []}
    return body | changes


# ---- recipes ----


def test_a_recipe_is_created_with_its_region_and_weighed_in_it(client):
    created = post(client, '/api/recipes', {'title': 'Madeleines', 'region': 'eu', 'lines': [eggs(3)]})
    assert (created['region'], created['region_inferred']) == ('eu', False)
    assert (created['lines'][0]['normalised_quantity'], created['lines'][0]['normalised_unit']) == (180, 'g')  # 3 x 60
    assert client.get(f'/api/recipes/{created["id"]}').json() == created
    listed = client.get('/api/recipes').json()
    assert [(r['region'], r['region_inferred']) for r in listed] == [('eu', False)]


def test_a_recipe_without_a_region_is_unknown_and_its_counted_eggs_have_no_grams(client):
    created = post(client, '/api/recipes', {'title': 'Omelette', 'lines': [eggs(2), eggs(100, None, unit='g')]})
    assert (created['region'], created['region_inferred']) == (None, False)
    assert [(ln['normalised_quantity'], ln['normalised_unit']) for ln in created['lines']] == [(None, None), (100, 'g')]


def test_region_inferred_is_stored_as_sent(client):
    created = post(client, '/api/recipes', {'title': 'Muffins', 'region': 'us', 'region_inferred': True})
    assert (created['region'], created['region_inferred']) == ('us', True)


@pytest.mark.parametrize('region', ['uk', 'EU', ''])
def test_an_unknown_region_is_422_on_the_field(client, region):
    response = client.post('/api/recipes', json={'title': 'Scones', 'region': region})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'region']


def test_put_requires_region_and_region_inferred(client):
    created = post(client, '/api/recipes', {'title': 'Madeleines', 'region': 'eu', 'region_inferred': True})
    body = put_body(created)
    del body['region'], body['region_inferred']

    response = client.put(f'/api/recipes/{created["id"]}', json=body)

    assert response.status_code == 422
    missing = {tuple(e['loc']) for e in response.json()['detail'] if e['type'] == 'missing'}
    assert missing == {('body', 'region'), ('body', 'region_inferred')}
    assert client.get(f'/api/recipes/{created["id"]}').json() == created


def test_a_get_then_put_keeps_the_region(client):
    created = post(client, '/api/recipes', {'title': 'Madeleines', 'region': 'eu', 'region_inferred': True})
    response = client.put(f'/api/recipes/{created["id"]}', json=put_body(created))
    assert response.status_code == 200, response.text
    assert (response.json()['region'], response.json()['region_inferred']) == ('eu', True)


def test_put_changes_the_region_and_reweighs_the_eggs(client):
    created = post(client, '/api/recipes', {'title': 'Sponge', 'region': 'eu', 'lines': [eggs(3), eggs(2, 'm')]})
    assert [ln['normalised_quantity'] for ln in created['lines']] == [180, 102]  # 3 x 60, 2 x 51

    as_us = client.put(f'/api/recipes/{created["id"]}', json=put_body(created, region='us')).json()
    assert (as_us['region'], as_us['region_inferred']) == ('us', False)
    assert [(ln['normalised_quantity'], ln['normalised_unit']) for ln in as_us['lines']] == [(150, 'g'), (88, 'g')]

    unknown = client.put(f'/api/recipes/{created["id"]}', json=put_body(as_us, region=None)).json()
    assert unknown['region'] is None
    assert [(ln['normalised_quantity'], ln['normalised_unit']) for ln in unknown['lines']] == [(None, None)] * 2


def test_scaling_weighs_each_sub_recipe_in_its_own_region_and_a_variant_in_its_bases(client):
    frosting = post(client, '/api/recipes', {'title': 'US frosting', 'region': 'us', 'lines': [eggs(2)]})
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'EU cake',
            'region': 'eu',
            'lines': [eggs(3), {'sub_recipe_id': frosting['id'], 'quantity': 2, 'unit': 'x'}],
        },
    )

    tree = client.get(f'/api/recipes/{cake["id"]}/scaled', params={'factor': 1.5}).json()

    cake_eggs = tree['recipe']['lines'][0]
    assert (cake_eggs['quantity'], cake_eggs['normalised_quantity']) == (4.5, 270)  # 3 x 1.5 EU large x 60 g
    assert tree['flags'] == [
        {'target': 'line', 'target_id': cake_eggs['id'], 'reason': 'fractional_count', 'index': None}
    ]
    (frosting_node,) = tree['sub_recipes']
    assert frosting_node['recipe']['region'] == 'us'
    frosting_eggs = frosting_node['recipe']['lines'][0]
    assert (frosting_eggs['quantity'], frosting_eggs['normalised_quantity']) == (6, 300)  # 2 x 2 x 1.5 US large x 50 g

    variant = post(client, f'/api/recipes/{cake["id"]}/variants', {'name': 'Richer', 'operations': []})
    resolved = client.get(f'/api/recipes/{cake["id"]}/variants/{variant["id"]}/resolved').json()
    assert resolved['region'] == 'eu'
    assert resolved['lines'][0]['normalised_quantity'] == 180  # 3 x 60 g, the base's EU eggs
    view = client.get(f'/api/recipes/{cake["id"]}/view', params={'units': 'metric_weight'}).json()
    # Eggs are shown count first (#121): the count as typed, then the EU grams.
    assert (view['lines'][0]['text'], view['lines'][0]['weight_text']) == ('3', '180 g')  # the name says 'eggs' (#124)


# ---- ingredients ----


def test_the_seeded_egg_reads_back_with_its_regional_weights(client):
    egg = client.get(f'/api/ingredients/{EGG}').json()
    assert egg['item_weights'] == {}  # no weight holds in every region
    assert {
        region: {size: w['weight_g'] for size, w in sizes.items()}
        for region, sizes in egg['regional_item_weights'].items()
    } == {
        'us': {'s': 38, 'm': 44, 'l': 50, 'xl': 56},
        'eu': {'m': 51, 'l': 60},
    }
    assert egg['regional_item_weights']['us']['l'] == {'weight_g': 50, 'source': US_EGG + '1 large = 50 g'}


def test_a_get_then_put_of_an_ingredient_keeps_its_regional_weights(client):
    egg = client.get(f'/api/ingredients/{EGG}').json()
    body = {key: value for key, value in egg.items() if key != 'id'}

    response = client.put(f'/api/ingredients/{EGG}', json=body)

    assert response.status_code == 200, response.text
    assert response.json() == egg
    assert client.get(f'/api/ingredients/{EGG}').json() == egg


def test_put_replaces_regional_weights_and_reweighs_lines_in_their_region(client):
    eu = post(client, '/api/recipes', {'title': 'EU sponge', 'region': 'eu', 'lines': [eggs(3)]})
    egg = client.get(f'/api/ingredients/{EGG}').json()
    body = {key: value for key, value in egg.items() if key != 'id'}
    body['regional_item_weights'] = {'eu': {'l': {'weight_g': 62, 'source': 'my EU large'}}}

    stored = client.put(f'/api/ingredients/{EGG}', json=body).json()

    assert stored['regional_item_weights'] == {'eu': {'l': {'weight_g': 62, 'source': 'my EU large'}}}
    assert stored['item_weights'] == {}
    assert client.get(f'/api/recipes/{eu["id"]}').json()['lines'][0]['normalised_quantity'] == 186  # 3 x 62 g


def test_put_requires_regional_item_weights(client):
    egg = client.get(f'/api/ingredients/{EGG}').json()
    body = {key: value for key, value in egg.items() if key not in ('id', 'regional_item_weights')}
    response = client.put(f'/api/ingredients/{EGG}', json=body)
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'regional_item_weights']
    assert client.get(f'/api/ingredients/{EGG}').json() == egg


def test_an_ingredient_is_created_with_region_free_and_regional_weights(client):
    created = post(
        client,
        '/api/ingredients',
        {
            'name': 'Duck egg',
            'item_weights': {'l': {'weight_g': 70}},
            'regional_item_weights': {'us': {'m': {'weight_g': 55, 'source': 'invented'}}},
        },
    )
    assert created['item_weights'] == {'l': {'weight_g': 70, 'source': None}}
    assert created['regional_item_weights'] == {'us': {'m': {'weight_g': 55, 'source': 'invented'}}}
    plain = post(client, '/api/ingredients', {'name': 'Goose egg'})
    assert plain['regional_item_weights'] == {}


def test_an_unknown_region_on_a_weight_is_422(client):
    response = client.post(
        '/api/ingredients', json={'name': 'Duck egg', 'regional_item_weights': {'uk': {'l': {'weight_g': 70}}}}
    )
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'][:3] == ['body', 'regional_item_weights', 'uk']
