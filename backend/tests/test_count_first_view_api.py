"""Count-first display in the recipe view (#67): "3 large eggs (150 g)" under metric weight.

State is built through the API with an invented recipe, using the seeded Egg, Egg white and Egg yolk
(shown as counts by migration 0010) and their US weights from 0003
(the recipes are US ones, #67): large egg 50 g, large white 33 g,
large yolk 17 g, small egg 38 g. Every expected string is worked out by hand in the comments.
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


def seeded(client, name):
    response = client.get('/api/ingredients/lookup', params={'name': name})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def custard(client):
    """Sample vanilla custard: every kind of egg line, plus a counted ingredient not shown as a count."""
    egg, white, yolk = seeded(client, 'Egg'), seeded(client, 'Egg white'), seeded(client, 'Egg yolk')
    pod = post(client, '/api/ingredients', {'name': 'Vanilla pod', 'item_weights': {'each': {'weight_g': 3}}})
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Sample vanilla custard',
            'region': 'us',
            'lines': [
                {'ingredient_id': egg['id'], 'quantity_text': '3', 'quantity': 3, 'item_size': 'l'},
                {'ingredient_id': yolk['id'], 'quantity': 2, 'unit': 'egg'},
                {'ingredient_id': egg['id'], 'quantity': 150, 'unit': 'g'},
                {'ingredient_id': white['id'], 'quantity_text': '2-3', 'quantity': 3},
                {'ingredient_id': yolk['id'], 'quantity': 1, 'item_size': 'xl'},
                {'ingredient_id': pod['id'], 'quantity': 1},
                {'ingredient_id': egg['id'], 'quantity': 0.25, 'unit': 'cup'},
            ],
        },
    )


def view(client, recipe_id, **params):
    response = client.get(f'/api/recipes/{recipe_id}/view', params=params)
    assert response.status_code == 200, response.text
    return response.json()


def shown(body):
    return [(line['text'], line['weight_text'], line['note']) for line in body['lines']]


def test_metric_weight_shows_egg_counts_first_with_their_grams(client, custard):
    body = view(client, custard['id'])  # metric weight is the default

    assert shown(body) == [
        ('3', '150 g', None),  # 3 large x 50 g; the client shows "3 large Egg (150 g)"
        ('2 eggs', '34 g', None),  # 2 yolks, default size large, x 17 g
        ('150 g', None, None),  # typed in grams: shown as entered
        ('2–3', '66–99 g', None),  # 2-3 whites x 33 g, each end on its own
        ('1', None, 'missing_weight_per_item'),  # no XL yolk weight: as today, as entered with a note
        ('3 g', None, None),  # a vanilla pod is a count, but not shown as one: grams, as today
        # ¼ US cup = 59.15 ml x 1.027 g/ml (0003's egg density) = 60.74 g -> 61 g: a volume, as today.
        ('61 g', None, None),
    ]
    assert [line['item_size'] for line in body['lines'][:2]] == ['l', None]


def test_as_entered_and_metric_volume_are_unchanged(client, custard):
    # Counts are already counts in both; nothing gets a weight beside it.
    as_entered = view(client, custard['id'], units='as_entered')
    assert [line['weight_text'] for line in as_entered['lines']] == [None] * 7
    assert [line['text'] for line in as_entered['lines']][:4] == ['3', '2 eggs', '150 g', '2–3']
    volume = view(client, custard['id'], units='metric_volume')
    assert [line['weight_text'] for line in volume['lines']] == [None] * 7
    assert [line['text'] for line in volume['lines']][:2] == ['3', '2 eggs']


def test_a_scaled_egg_count_shows_the_scaled_count_and_grams_and_stays_flagged(client, custard):
    # x1.5: 3 large = 4.5 -> "4½", 4.5 x 50 = 225 g, flagged as a fractional count; 2 yolks = 3 -> "3 eggs",
    # 3 x 17 = 51 g; 150 g egg -> 225 g; 2-3 whites = 3-4.5 -> "3–4½", 99-148.5 g -> "99–149 g" (half up).
    body = view(client, custard['id'], factor=1.5)

    assert shown(body)[:4] == [
        ('4½', '225 g', None),
        ('3 eggs', '51 g', None),
        ('225 g', None, None),
        ('3–4½', '99–149 g', None),
    ]
    assert body['lines'][0]['flags'] == ['fractional_count']


def test_egg_lines_inside_a_sub_recipe_are_shown_count_first_at_its_share(client):
    egg = seeded(client, 'Egg')
    sponge = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample sponge',
            'region': 'us',
            'yield_quantity': 1,
            'yield_unit': 'layer',
            'lines': [{'ingredient_id': egg['id'], 'quantity': 4, 'item_size': 's'}],
        },
    )
    cake = post(
        client,
        '/api/recipes',
        {'title': 'Sample layer cake', 'lines': [{'sub_recipe_id': sponge['id'], 'quantity': 2, 'unit': 'x'}]},
    )

    body = view(client, cake['id'])

    line = body['lines'][0]
    assert (line['text'], line['weight_text']) == ('2×', None)  # a multiple is never a count of eggs
    # 2 sponges x 4 small eggs = 8, x 38 g = 304 g.
    inner = line['sub_recipe']['lines'][0]
    assert (inner['text'], inner['weight_text'], inner['item_size']) == ('8', '304 g', 's')


def test_switching_the_flag_off_shows_grams_again(client, custard):
    egg = seeded(client, 'Egg')
    body = {key: value for key, value in egg.items() if key not in ('id', 'display_as_count')} | {
        'measured_as': 'weigh'
    }
    assert client.put(f'/api/ingredients/{egg["id"]}', json=body).status_code == 200

    lines = view(client, custard['id'])['lines']

    assert (lines[0]['text'], lines[0]['weight_text']) == ('150 g', None)  # 3 x 50 g, as before #67
    assert (lines[1]['text'], lines[1]['weight_text']) == ('2 eggs', '34 g')  # the yolk is still on
