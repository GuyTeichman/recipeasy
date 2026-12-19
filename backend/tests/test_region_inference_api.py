"""Inferring and setting a recipe's region over the API (#67, PR 3).

- A save sent with `region` null and `region_inferred` true asks the app to infer the region from the recipe:
  it is stored with `region_inferred` true, and stays null when the clues disagree or there are none
  ("inference ran and found nothing"). A region sent with `region_inferred` false is the cook's, stored as sent.
- `PUT /api/recipes/{id}/region` sets the region by hand in one step, as the view's one-tap buttons do.
- The view gives the region, whether it was inferred, and what the recipe's text suggests, with its clues.

A real app over a really migrated database (the seeded Egg and All-purpose flour included); invented recipes.
Grams are worked out by hand from the plan's table: US egg M/L 44/50 g, EU egg M/L 51/60 g; Egg's default size is L.
"""

import pytest
from fastapi.testclient import TestClient

from recipeasy.main import create_app

EGG = 'a3a6b963-6907-4629-95a0-320bde2fd067'
FLOUR = '6739b077-67da-449a-8c97-5a0254029b13'  # All-purpose flour


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def post(client, body):
    response = client.post('/api/recipes', json=body)
    assert response.status_code == 201, response.text
    return response.json()


def large_eggs(quantity):
    return {'ingredient_id': EGG, 'quantity_text': f'{quantity:g} large', 'quantity': quantity, 'item_size': 'l'}


def flour(quantity_text, quantity, unit):
    return {'ingredient_id': FLOUR, 'quantity_text': quantity_text, 'quantity': quantity, 'unit': unit}


def oven(temperature, unit):
    return {'text': 'Bake until golden.', 'temperature': temperature, 'temperature_unit': unit}


def grams(recipe):
    return [(line['normalised_quantity'], line['normalised_unit']) for line in recipe['lines']]


def put_body(recipe, **changes):
    """A full PUT body for a stored recipe with no tags, every field sent back as read."""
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
    step_fields = ('id', 'text', 'duration_s', 'temperature', 'temperature_unit')
    skipped = {'id', 'lines', 'steps', 'tags', 'photo_url', 'created_at', 'updated_at', 'warnings', 'revision'}
    body = {key: value for key, value in recipe.items() if key not in skipped}
    body |= {
        'lines': [{k: line[k] for k in line_fields} for line in recipe['lines']],
        'steps': [
            {k: step[k] for k in step_fields} | {'input_lines': [], 'input_steps': [], 'portions': []}
            for step in recipe['steps']
        ],
        'tags': [],
    }
    return body | changes


# ---- inferring on save ----


def test_a_save_asking_for_inference_stores_the_inferred_region_and_weighs_in_it(client):
    created = post(
        client,
        {
            'title': 'Pound cake',
            'region': None,
            'region_inferred': True,
            'lines': [flour('2 cups', 2, 'cup'), large_eggs(3)],
            'steps': [oven(350, 'F')],
        },
    )
    assert (created['region'], created['region_inferred']) == ('us', True)
    # A volume is stored in ml: 2 US cups = 2 x 236.5882365 = 473.176473 ml. 3 US large eggs: 3 x 50 = 150 g.
    assert grams(created) == [(pytest.approx(473.176473), 'ml'), (150, 'g')]


def test_mixed_clues_infer_nothing_and_the_eggs_stay_without_grams(client):
    # "1 cup (125 g) flour … 180 °C": a cup (US) and °C (EU) disagree.
    created = post(
        client,
        {
            'title': 'Muddled sponge',
            'region': None,
            'region_inferred': True,
            'lines': [flour('1 cup (125 g)', 125, 'g'), large_eggs(2)],
            'steps': [oven(180, 'C')],
        },
    )
    assert (created['region'], created['region_inferred']) == (None, True)
    assert grams(created) == [(125, 'g'), (None, None)]


def test_a_region_set_by_hand_is_kept_whatever_the_clues(client):
    created = post(
        client,
        {'title': 'EU pancakes', 'region': 'eu', 'lines': [flour('2 cups', 2, 'cup'), large_eggs(2)], 'steps': []},
    )
    assert (created['region'], created['region_inferred']) == ('eu', False)
    assert grams(created)[1] == (120, 'g')  # 2 EU large eggs: 2 x 60


def test_saving_again_infers_again_from_the_recipe_as_edited(client):
    created = post(
        client,
        {
            'title': 'Drop scones',
            'region': None,
            'region_inferred': True,
            'lines': [flour('2 cups', 2, 'cup'), large_eggs(3)],
            'steps': [],
        },
    )
    assert (created['region'], grams(created)[1]) == ('us', (150, 'g'))  # 3 x 50

    body = put_body(created, region=None, region_inferred=True)
    body['lines'][0] |= {'quantity_text': '250 g', 'quantity': 250, 'unit': 'g'}
    edited = client.put(f'/api/recipes/{created["id"]}', json=body).json()

    assert (edited['region'], edited['region_inferred']) == ('eu', True)
    assert grams(edited) == [(250, 'g'), (180, 'g')]  # 3 EU large eggs: 3 x 60


def test_eggs_typed_with_their_grams_in_brackets_are_stored_as_grams_and_give_no_clue(client):
    # A dual unit: "2 large eggs (100 g)" with the unit g is stored as 100 g, so it needs no region.
    egg_line = {'ingredient_id': EGG, 'quantity_text': '2 large eggs (100 g)', 'unit': 'g'}
    created = post(client, {'title': 'Omelette', 'region': None, 'region_inferred': True, 'lines': [egg_line]})

    assert (created['lines'][0]['quantity'], created['lines'][0]['unit']) == (100, 'g')
    assert grams(created) == [(100, 'g')]
    # The cook wrote eggs: the bracketed grams are no EU clue, so nothing is inferred.
    assert (created['region'], created['region_inferred']) == (None, True)
    view = client.get(f'/api/recipes/{created["id"]}/view').json()
    assert view['region_suggestion'] == {'region': None, 'clues': []}


# ---- setting the region by hand ----


def test_setting_the_region_by_hand_reweighs_the_lines(client):
    created = post(client, {'title': 'Custard', 'lines': [large_eggs(3), large_eggs(2) | {'item_size': 'm'}]})
    assert grams(created) == [(None, None), (None, None)]

    response = client.put(f'/api/recipes/{created["id"]}/region', json={'region': 'eu'})

    assert response.status_code == 200, response.text
    as_eu = response.json()
    assert (as_eu['region'], as_eu['region_inferred']) == ('eu', False)
    assert grams(as_eu) == [(180, 'g'), (102, 'g')]  # 3 x 60, 2 x 51
    assert client.get(f'/api/recipes/{created["id"]}').json() == as_eu

    as_us = client.put(f'/api/recipes/{created["id"]}/region', json={'region': 'us'}).json()
    assert (as_us['region'], as_us['region_inferred']) == ('us', False)
    assert grams(as_us) == [(150, 'g'), (88, 'g')]  # 3 x 50, 2 x 44
    # Everything else is as it was.
    unchanged = ('title', 'lines', 'steps', 'tags', 'created_at')
    assert {k: as_us[k] for k in unchanged if k != 'lines'} == {k: as_eu[k] for k in unchanged if k != 'lines'}
    assert [line['id'] for line in as_us['lines']] == [line['id'] for line in created['lines']]


def test_confirming_an_inferred_region_makes_it_the_cooks(client):
    created = post(
        client,
        {'title': 'Brownies', 'region': None, 'region_inferred': True, 'lines': [flour('1 cup', 1, 'cup')]},
    )
    assert (created['region'], created['region_inferred']) == ('us', True)

    confirmed = client.put(f'/api/recipes/{created["id"]}/region', json={'region': 'us'}).json()

    assert (confirmed['region'], confirmed['region_inferred']) == ('us', False)


def test_setting_the_region_of_a_missing_recipe_is_404(client):
    response = client.put('/api/recipes/00000000-0000-4000-8000-000000000000/region', json={'region': 'us'})
    assert response.status_code == 404


@pytest.mark.parametrize('body', [{'region': 'uk'}, {'region': None}, {}])
def test_setting_an_unknown_or_no_region_is_422(client, body):
    created = post(client, {'title': 'Flapjacks'})
    response = client.put(f'/api/recipes/{created["id"]}/region', json=body)
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'region']


# ---- the view ----


def test_the_view_gives_the_region_and_what_the_text_suggests(client):
    created = post(
        client,
        {'title': 'Cornbread', 'lines': [flour('2 cups', 2, 'cup'), large_eggs(2)], 'steps': [oven(400, 'F')]},
    )

    view = client.get(f'/api/recipes/{created["id"]}/view').json()

    assert (view['region'], view['region_inferred']) == (None, False)
    assert view['region_suggestion'] == {
        'region': 'us',
        'clues': [{'region': 'us', 'text': 'cups', 'weak': False}, {'region': 'us', 'text': '°F', 'weak': False}],
    }
    assert view['lines'][1]['note'] == 'region_unknown'


def test_the_view_lists_disagreeing_clues_without_a_suggestion(client):
    created = post(client, {'title': 'Odd loaf', 'lines': [flour('1 cup', 1, 'cup'), flour('100 g', 100, 'g')]})
    view = client.get(f'/api/recipes/{created["id"]}/view').json()
    assert view['region_suggestion'] == {
        'region': None,
        'clues': [{'region': 'us', 'text': 'cups', 'weak': False}, {'region': 'eu', 'text': 'grams', 'weak': False}],
    }


def test_a_variant_view_gives_its_bases_region_and_suggestion(client):
    base = post(
        client,
        {'title': 'Crepes', 'region': None, 'region_inferred': True, 'lines': [flour('250 g', 250, 'g')]},
    )
    variant = client.post(f'/api/recipes/{base["id"]}/variants', json={'name': 'Buckwheat', 'operations': []}).json()

    view = client.get(f'/api/recipes/{base["id"]}/variants/{variant["id"]}/view').json()

    assert (view['region'], view['region_inferred']) == ('eu', True)
    assert view['region_suggestion'] == {'region': 'eu', 'clues': [{'region': 'eu', 'text': 'grams', 'weak': False}]}
