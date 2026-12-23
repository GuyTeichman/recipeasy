"""Derived tags over the API (#35): the tag guide, the kitniyot setting, the views' derived tags and the
`animal_derived` rule on saving an ingredient.

Every test drives a real app over a really migrated database and builds its state through the API, with
invented ingredients and recipes. Expected values are worked out by hand from the design doc's tables.
"""

import pytest
from helpers import post

from recipeasy.domain.derived_tags import FLAG_KEYS, TAG_KEYS


def ingredient(client, name, *yes):
    """A new ingredient with every flag recorded: the named ones yes, the rest no."""
    return post(client, '/api/ingredients', {'name': name, 'flags': {key: key in yes for key in FLAG_KEYS}})


def tags_of(body) -> dict[str, str]:
    return {tag['key']: tag['value'] + ('*' if tag['optional_only'] else '') for tag in body['tags']}


@pytest.fixture
def custard(client):
    """Cornstarch (kitniyot), sugar and optional walnuts: every flag recorded."""
    cornstarch = ingredient(client, 'Test cornstarch', 'kitniyot')
    sugar = ingredient(client, 'Test caster sugar')
    walnuts = ingredient(client, 'Test walnuts', 'tree_nut')
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Vegan custard',
            'lines': [
                {'ingredient_id': cornstarch['id'], 'quantity': 30, 'unit': 'g'},
                {'ingredient_id': sugar['id'], 'quantity': 80, 'unit': 'g'},
                {'ingredient_id': walnuts['id'], 'quantity': 20, 'unit': 'g', 'optional': True},
            ],
        },
    )


# Cornstarch fails Kosher for Passover while the setting is on; the optional walnuts fail tree-nut free.
CUSTARD = dict.fromkeys(TAG_KEYS, 'yes') | {'kosher_for_passover': 'no', 'tree_nut_free': 'no*'}


def test_the_recipe_view_shows_the_derived_tags_in_order_with_the_kosher_label(client, custard):
    view = client.get(f'/api/recipes/{custard["id"]}/view').json()
    assert [tag['key'] for tag in view['derived_tags']['tags']] == list(TAG_KEYS)
    assert tags_of(view['derived_tags']) == CUSTARD
    assert view['derived_tags']['kosher_label'] == 'parve'


def test_a_variant_view_shows_its_own_derived_tags(client, custard):
    walnut_line = custard['lines'][2]['id']
    variant = post(
        client,
        f'/api/recipes/{custard["id"]}/variants',
        {'name': 'No nuts', 'operations': [{'op': 'remove_line', 'line_id': walnut_line}]},
    )
    view = client.get(f'/api/recipes/{custard["id"]}/variants/{variant["id"]}/view').json()
    assert tags_of(view['derived_tags']) == CUSTARD | {'tree_nut_free': 'yes'}
    assert view['derived_tags']['kosher_label'] == 'parve'


def test_a_variant_needing_review_shows_no_derived_tags(client, custard):
    sugar_line = custard['lines'][1]['id']
    variant = post(
        client,
        f'/api/recipes/{custard["id"]}/variants',
        {'name': 'Less sweet', 'operations': [{'op': 'rescale_line', 'line_id': sugar_line, 'factor': 0.5}]},
    )
    # The base loses its sugar line (a full PUT body, the custard having no steps or tags): the rescale is stale.
    keys = ('title', 'description', 'yield_quantity', 'yield_unit', 'yield_label', 'work_time_s', 'total_time_s')
    keys += ('complexity', 'tin_size', 'source', 'notes', 'servings_low', 'servings_high', 'measured_weight_g')
    keys += ('region', 'region_inferred')
    derived = ('ingredient_name', 'normalised_quantity', 'normalised_unit', 'scaled_by', 'sub_recipe_factor')
    lines = [
        {k: v for k, v in line.items() if k not in derived} for line in custard['lines'] if line['id'] != sugar_line
    ]
    body = {key: custard[key] for key in keys} | {'lines': lines, 'steps': [], 'tags': []}
    response = client.put(f'/api/recipes/{custard["id"]}', json=body)
    assert response.status_code == 200, response.text

    view = client.get(f'/api/recipes/{custard["id"]}/variants/{variant["id"]}/view').json()
    assert view['derived_tags'] is None  # hidden, never the base's
    assert client.get(f'/api/recipes/{custard["id"]}/view').json()['derived_tags'] is not None


def test_the_kitniyot_setting_reads_and_changes_every_row(client, custard):
    assert client.get('/api/settings/kitniyot').json() == {'on': True}

    response = client.put('/api/settings/kitniyot', json={'on': False})

    assert response.status_code == 200
    assert response.json() == {'on': False}
    assert client.get('/api/settings/kitniyot').json() == {'on': False}
    view = client.get(f'/api/recipes/{custard["id"]}/view').json()
    assert tags_of(view['derived_tags']) == CUSTARD | {'kosher_for_passover': 'yes'}


@pytest.mark.parametrize('body', [{}, {'on': 'maybe'}, {'on': True, 'extra': 1}])
def test_a_malformed_kitniyot_setting_is_refused(client, body):
    assert client.put('/api/settings/kitniyot', json=body).status_code == 422
    assert client.get('/api/settings/kitniyot').json() == {'on': True}


def test_the_tag_guide_lists_each_tag_with_the_flags_it_reads_and_the_disclaimer(client):
    guide = client.get('/api/derived-tags').json()
    tags = {tag['key']: tag for tag in guide['tags']}
    assert list(tags) == list(TAG_KEYS)
    assert tags['vegan'] == {
        'key': 'vegan',
        'label': 'Vegan',
        'reads': ['meat', 'fish', 'shellfish', 'slaughter_byproduct', 'animal_derived', 'dairy', 'egg'],
        'assumes_sourcing': False,
    }
    assert tags['halal']['assumes_sourcing'] is True
    assert tags['kosher_for_passover']['reads'][-1] == 'kitniyot'  # the setting is on
    assert 'traces' in guide['disclaimer']
    assert guide['sourcing_note'] == 'Assumes suitably sourced ingredients.'
    assert [flag['key'] for flag in guide['flags']] == list(FLAG_KEYS)
    assert guide['flags'][3] == {'key': 'slaughter_byproduct', 'label': 'Slaughter by-product'}

    client.put('/api/settings/kitniyot', json={'on': False})
    off = {tag['key']: tag for tag in client.get('/api/derived-tags').json()['tags']}
    assert 'kitniyot' not in off['kosher_for_passover']['reads']


def test_saving_an_ingredient_fills_in_animal_derived_or_refuses_a_contradiction(client):
    created = post(client, '/api/ingredients', {'name': 'Test ghee', 'flags': {'dairy': True}})
    assert created['flags'] == {'dairy': True, 'animal_derived': True}

    response = client.post(
        '/api/ingredients', json={'name': 'Test lard', 'flags': {'meat': True, 'animal_derived': False}}
    )
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'flags', 'animal_derived']
    assert client.get('/api/ingredients/lookup', params={'name': 'Test lard'}).status_code == 404


def test_a_view_names_the_flags_its_ingredients_have_not_recorded(client):
    """Why a tag reads unknown (#338): each ingredient of the tree with a flag not recorded, and which, by name."""
    # Oats record gluten yes and dairy no, and nothing else; the honey records every flag; the seeds record none.
    oats = post(client, '/api/ingredients', {'name': 'Test oats', 'flags': {'gluten': True, 'dairy': False}})
    honey = ingredient(client, 'Test honey', 'animal_derived')
    seeds = post(client, '/api/ingredients', {'name': 'Test aniseed'})
    crumb = post(client, '/api/recipes', {'title': 'Test crumb', 'lines': [{'ingredient_id': oats['id']}]})
    bars = post(
        client,
        '/api/recipes',
        {
            'title': 'Test bars',
            'yield_quantity': 8,
            'yield_unit': 'bars',
            'lines': [
                {'sub_recipe_id': crumb['id'], 'quantity': 1, 'unit': 'x'},
                {'ingredient_id': honey['id']},
                {'ingredient_id': seeds['id'], 'optional': True},
            ],
        },
    )
    variant = post(
        client,
        f'/api/recipes/{bars["id"]}/variants',
        {'name': 'Plain', 'operations': [{'op': 'remove_line', 'line_id': bars['lines'][2]['id']}]},
    )
    not_in_oats = [key for key in FLAG_KEYS if key not in ('gluten', 'dairy')]
    base_view = client.get(f'/api/recipes/{bars["id"]}/view').json()
    assert base_view['unrecorded_flags'] == [
        {'ingredient_id': seeds['id'], 'name': 'Test aniseed', 'flags': list(FLAG_KEYS)},
        {'ingredient_id': oats['id'], 'name': 'Test oats', 'flags': not_in_oats},
    ]
    variant_view = client.get(f'/api/recipes/{bars["id"]}/variants/{variant["id"]}/view').json()
    assert variant_view['unrecorded_flags'] == [
        {'ingredient_id': oats['id'], 'name': 'Test oats', 'flags': not_in_oats}
    ]


def test_the_variant_list_gives_each_variants_own_derived_tags_and_change_count(client, custard):
    """What a variant's row says it changes: its own tags, not the base's, and how many of its changes apply."""
    cornstarch_line, sugar_line, walnut_line = (line['id'] for line in custard['lines'])
    path = f'/api/recipes/{custard["id"]}/variants'
    operations = [
        {'op': 'remove_line', 'line_id': walnut_line},
        {'op': 'rescale_line', 'line_id': sugar_line, 'factor': 0.5},
    ]
    post(client, path, {'name': 'No nuts', 'operations': operations})
    post(client, path, {'name': 'Plain'})
    no_nuts, plain = client.get(path).json()
    assert (no_nuts['change_count'], plain['change_count']) == (2, 0)
    assert tags_of(no_nuts['derived_tags']) == CUSTARD | {'tree_nut_free': 'yes'}
    assert tags_of(plain['derived_tags']) == CUSTARD
