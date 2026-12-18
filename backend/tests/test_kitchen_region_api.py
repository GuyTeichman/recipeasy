"""The kitchen region setting and translated eggs in the recipe and variant views (#67, PR 5).

State is built through the API with invented recipes, using the seeded Egg, Egg white and Egg yolk
(0010 shows them as counts; 0013 weighs them by region): US egg S/M/L/XL 38/44/50/56 g, white L 33 g;
EU egg M/L 51/60 g, white M/L 34/40 g. Tolerance 5 %. Every expected string is worked out by hand.
"""

import sqlite3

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


def seeded(client, name):
    response = client.get('/api/ingredients/lookup', params={'name': name})
    assert response.status_code == 200, response.text
    return response.json()


def set_kitchen(client, region):
    response = client.put('/api/settings/kitchen-region', json={'region': region})
    assert response.status_code == 200, response.text
    assert response.json() == {'region': region}


def view(client, path, **params):
    response = client.get(f'{path}/view', params=params)
    assert response.status_code == 200, response.text
    return response.json()


def shown(line):
    """A line as the views send it: the original amount, its grams, its region tag, and any translation."""
    return (line['text'], line['weight_text'], line['region_tag'], line['translation'])


def translated(count, size, grams, name='eggs'):
    """A translation as the view sends it; `name` is the seeded name inflected for the count (#124)."""
    return {'count': count, 'count_text': str(count), 'item_size': size, 'display_name': name, 'weight_text': grams}


@pytest.fixture
def us_custard(client):
    """A US sample custard: every kind of egg line."""
    egg, white = seeded(client, 'Egg'), seeded(client, 'Egg white')
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Sample US custard',
            'region': 'us',
            'lines': [
                {'ingredient_id': egg['id'], 'quantity': 3, 'item_size': 'l'},
                {'ingredient_id': egg['id'], 'quantity': 2, 'item_size': 'xl'},
                {'ingredient_id': egg['id'], 'quantity': 150, 'unit': 'g'},
                {'ingredient_id': white['id'], 'quantity': 4},
                {'ingredient_id': egg['id'], 'quantity_text': '2-3', 'quantity': 3},
                {'ingredient_id': white['id'], 'quantity': 90, 'unit': 'g'},
            ],
        },
    )


# --- the setting -----------------------------------------------------------------------------------


def test_the_kitchen_region_is_unset_until_chosen_and_can_be_cleared(client):
    assert client.get('/api/settings/kitchen-region').json() == {'region': None}
    set_kitchen(client, 'eu')
    assert client.get('/api/settings/kitchen-region').json() == {'region': 'eu'}
    set_kitchen(client, 'us')
    assert client.get('/api/settings/kitchen-region').json() == {'region': 'us'}
    set_kitchen(client, None)
    assert client.get('/api/settings/kitchen-region').json() == {'region': None}


@pytest.mark.parametrize('body', [{'region': 'uk'}, {'region': 1}, {}, {'region': 'eu', 'extra': True}])
def test_a_malformed_kitchen_region_is_refused(client, body):
    assert client.put('/api/settings/kitchen-region', json=body).status_code == 422
    assert client.get('/api/settings/kitchen-region').json() == {'region': None}


def test_an_unreadable_stored_kitchen_region_reads_as_unset(client, tmp_path):
    # A value no region has (an older or edited database) must never translate anything.
    conn = sqlite3.connect(tmp_path / db.DATABASE_FILENAME)
    with conn:
        conn.execute("INSERT INTO setting (key, value) VALUES ('kitchen_region', 'mars')")
    conn.close()
    assert client.get('/api/settings/kitchen-region').json() == {'region': None}


# --- translation in the views -----------------------------------------------------------------------


def test_without_a_kitchen_region_nothing_is_translated_or_tagged(client, us_custard):
    lines = view(client, f'/api/recipes/{us_custard["id"]}')['lines']
    assert [shown(line) for line in lines] == [
        ('3', '150 g', None, None),
        ('2', '112 g', None, None),
        ('150 g', None, None, None),
        ('4', '132 g', None, None),
        ('2–3', '100–150 g', None, None),
        ('90 g', None, None, None),
    ]


def test_an_eu_kitchen_sees_us_eggs_as_its_own(client, us_custard):
    set_kitchen(client, 'eu')

    lines = view(client, f'/api/recipes/{us_custard["id"]}')['lines']

    assert [shown(line) for line in lines] == [
        # 3 large (US) = 150 g -> 3 medium (153 g, +2 %); the original stays, tagged (US).
        ('3', '150 g', 'us', translated(3, 'm', '150 g')),
        # 2 XL (US) = 112 g: 2 M 102 g (-9 %), 2 L 120 g (+7 %). No fit: as entered, tagged, with its grams.
        ('2', '112 g', 'us', None),
        # 150 g typed in grams -> 3 medium (153 g); grams have no region, so no tag.
        ('150 g', None, None, translated(3, 'm', '150 g')),
        # 4 whites (US, default L, 33 g) = 132 g -> 4 medium whites (136 g, +3 %).
        ('4', '132 g', 'us', translated(4, 'm', '132 g', 'egg whites')),
        # A range is never translated: one count cannot stand for both ends.
        ('2–3', '100–150 g', 'us', None),
        # 90 g of white: 2 L 80 g (-11 %), 3 M 102 g (+13 %). Stays as typed.
        ('90 g', None, None, None),
    ]


def test_a_us_kitchen_sees_eu_eggs_as_its_own_and_its_own_eggs_unchanged(client, us_custard):
    egg = seeded(client, 'Egg')
    eu = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample EU sponge',
            'region': 'eu',
            'lines': [
                {'ingredient_id': egg['id'], 'quantity': 2, 'item_size': 'l'},
                {'ingredient_id': egg['id'], 'quantity': 3, 'item_size': 'm'},
            ],
        },
    )
    set_kitchen(client, 'us')

    eu_lines = view(client, f'/api/recipes/{eu["id"]}')['lines']
    # 2 large (EU) = 120 g -> 3 small (114 g, exactly -5 %); 3 medium (EU) = 153 g -> 3 large (150 g, L first).
    assert [shown(line) for line in eu_lines] == [
        ('2', '120 g', 'eu', translated(3, 's', '120 g')),
        ('3', '153 g', 'eu', translated(3, 'l', '153 g')),
    ]
    # The US custard's counts are already in a US kitchen's eggs; only its gram line translates.
    us_lines = view(client, f'/api/recipes/{us_custard["id"]}')['lines']
    assert [line['translation'] for line in us_lines] == [None, None, translated(3, 'l', '150 g'), None, None, None]
    assert [line['region_tag'] for line in us_lines] == [None] * 6


def test_a_count_of_unknown_region_is_not_translated(client):
    egg = seeded(client, 'Egg')
    recipe = post(
        client,
        '/api/recipes',
        {'title': 'Sample egg cups', 'lines': [{'ingredient_id': egg['id'], 'quantity': 3, 'item_size': 'l'}]},
    )
    set_kitchen(client, 'eu')
    line = view(client, f'/api/recipes/{recipe["id"]}')['lines'][0]
    assert shown(line) == ('3', None, None, None)
    assert line['note'] == 'region_unknown'


def test_scaled_lines_translate_from_their_scaled_grams(client, us_custard):
    set_kitchen(client, 'eu')
    # x2: 6 large (US) = 300 g -> 5 large (300 g); 300 g typed -> 5 large too.
    # 4 XL = 224 g: 4 M 204 g (-9 %), 4 L 240 g (+7 %): none.
    lines = view(client, f'/api/recipes/{us_custard["id"]}', factor=2)['lines']
    assert shown(lines[0]) == ('6', '300 g', 'us', translated(5, 'l', '300 g'))
    assert shown(lines[1]) == ('4', '224 g', 'us', None)
    assert shown(lines[2]) == ('300 g', None, None, translated(5, 'l', '300 g'))


def test_only_metric_weight_translates_but_every_view_tags(client, us_custard):
    set_kitchen(client, 'eu')
    for units in ('as_entered', 'metric_volume'):
        lines = view(client, f'/api/recipes/{us_custard["id"]}', units=units)['lines']
        assert [line['translation'] for line in lines] == [None] * 6
        assert lines[0]['region_tag'] == 'us'


def test_sub_recipe_lines_use_their_own_recipes_region(client):
    egg = seeded(client, 'Egg')
    us_frosting = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample US frosting',
            'region': 'us',
            'yield_quantity': 1,
            'yield_unit': 'batch',
            'lines': [{'ingredient_id': egg['id'], 'quantity': 1, 'item_size': 'l'}],
        },
    )
    eu_cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample EU cake',
            'region': 'eu',
            'lines': [
                {'ingredient_id': egg['id'], 'quantity': 3, 'item_size': 'l'},
                {'sub_recipe_id': us_frosting['id'], 'quantity': 3, 'unit': 'x'},
            ],
        },
    )
    set_kitchen(client, 'eu')

    lines = view(client, f'/api/recipes/{eu_cake["id"]}')['lines']

    # The cake's own EU eggs are the kitchen's: unchanged.
    assert shown(lines[0]) == ('3', '180 g', None, None)
    # 3 frostings x 1 large (US) = 3 x 50 = 150 g -> 3 medium (153 g), from the frosting's US region.
    inner = lines[1]['sub_recipe']['lines'][0]
    assert shown(inner) == ('3', '150 g', 'us', translated(3, 'm', '150 g'))


def test_a_variant_view_translates_with_its_bases_region(client, us_custard):
    variant = post(client, f'/api/recipes/{us_custard["id"]}/variants', {'name': 'Same', 'operations': []})
    set_kitchen(client, 'eu')
    lines = view(client, f'/api/recipes/{us_custard["id"]}/variants/{variant["id"]}')['lines']
    assert shown(lines[0]) == ('3', '150 g', 'us', translated(3, 'm', '150 g'))
