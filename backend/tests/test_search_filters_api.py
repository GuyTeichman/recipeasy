"""Search filters (#37): `GET /api/search` with tag, derived-tag, ingredient, category and limit filters.

Each test drives a real app over a migrated database, building state through the endpoints, with
invented recipes. Expected hits are worked out by hand from the library below.

The library (every flag recorded on each ingredient unless said otherwise; "yes" lists the flags
recorded yes, the rest are recorded no):

- Categories: Nuts, with Tree nuts under it; Dairy products.
- Test hazelnuts (Tree nuts; yes: tree_nut), test peanuts (Nuts; yes: peanut, kitniyot),
  test butter (Dairy products; yes: dairy, animal_derived), test flour (yes: gluten, chametz),
  test sugar (nothing yes), mystery spice (no flag recorded at all).

| Row | Ingredients (through sub-recipes) | Tags | Work, total (s) | Complexity |
|---|---|---|---|---|
| Brown butter sponge | butter, flour, sugar | Cake | 1200, 3600 | 3 |
| Brown butter sponge / Dairy free | flour, sugar (butter line removed) | Cake | 1200, 3600 | 3 |
| Hazelnut praline | hazelnuts, sugar | Party | 600, 1800 | 2 |
| Praline layer cake | 1x sponge + 1x praline: butter, flour, sugar, hazelnuts | Cake, Party | 2400, 7200 | 5 |
| Peanut brittle | peanuts, sugar | - | 300, none | 1 |
| Spiced syrup | sugar, mystery spice | - | none, none | none |
| Sugar crunch | sugar, hazelnuts (optional) | - | 900, 900 | none |

Derived tags, by hand: vegan is yes for the dairy-free sponge, the praline, the brittle and the crunch
(no animal flag yes anywhere, all recorded); no for the sponge and layer cake (butter); unknown for the
syrup (the spice records nothing). Tree-nut free is no for the praline and layer cake, no (optional only)
for the crunch, yes for the sponges and brittle, unknown for the syrup. Gluten free is yes for the
praline, brittle and crunch; no for both sponges and the layer cake; unknown for the syrup.
"""

import pytest
from fastapi.testclient import TestClient

from recipeasy.domain.derived_tags import FLAG_KEYS
from recipeasy.main import create_app

SPONGE = ('Brown butter sponge', None)
SPONGE_DF = ('Brown butter sponge', 'Dairy free')
PRALINE = ('Hazelnut praline', None)
LAYER = ('Praline layer cake', None)
BRITTLE = ('Peanut brittle', None)
SYRUP = ('Spiced syrup', None)
CRUNCH = ('Sugar crunch', None)
EVERY_ROW = [SPONGE, SPONGE_DF, PRALINE, BRITTLE, LAYER, SYRUP, CRUNCH]  # by title, each base before its variants


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def post(client, path, body):
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def found(client, **params) -> list[tuple[str, str | None]]:
    """The hits for these query parameters, in order, as (title, variant name)."""
    response = client.get('/api/search', params=params)
    assert response.status_code == 200, response.text
    return [(hit['title'], hit['variant_name']) for hit in response.json()]


def grams(item, quantity=100, **fields):
    return {'ingredient_id': item['id'], 'quantity': quantity, 'unit': 'g', **fields}


@pytest.fixture
def lib(client):
    """The library in the module docstring; returns its ids by name."""
    nuts = post(client, '/api/ingredient-categories', {'name': 'Test nuts'})
    tree_nuts = post(client, '/api/ingredient-categories', {'name': 'Test tree nuts', 'parent_id': nuts['id']})
    dairy = post(client, '/api/ingredient-categories', {'name': 'Test dairy products'})

    def ingredient(name, *yes, category=None, flags=True):
        body = {'name': name, 'category_id': category}
        if flags:
            body['flags'] = {key: key in yes for key in FLAG_KEYS}
        return post(client, '/api/ingredients', body)

    hazelnuts = ingredient('Test hazelnuts', 'tree_nut', category=tree_nuts['id'])
    peanuts = ingredient('Test peanuts', 'peanut', 'kitniyot', category=nuts['id'])
    butter = ingredient('Test butter', 'dairy', 'animal_derived', category=dairy['id'])
    flour = ingredient('Test flour', 'gluten', 'chametz')
    sugar = ingredient('Test sugar')
    spice = ingredient('Mystery spice', flags=False)

    sponge = post(
        client,
        '/api/recipes',
        {
            'title': 'Brown butter sponge',
            'lines': [grams(butter), grams(flour), grams(sugar)],
            'tags': [{'name': 'Cake', 'kind': 'type'}],
            'work_time_s': 1200,
            'total_time_s': 3600,
            'complexity': 3,
        },
    )
    cake = sponge['tags'][0]
    dairy_free = post(
        client,
        f'/api/recipes/{sponge["id"]}/variants',
        {'name': 'Dairy free', 'operations': [{'op': 'remove_line', 'line_id': sponge['lines'][0]['id']}]},
    )
    praline = post(
        client,
        '/api/recipes',
        {
            'title': 'Hazelnut praline',
            'lines': [grams(hazelnuts), grams(sugar)],
            'tags': [{'name': 'Party', 'kind': 'occasion'}],
            'work_time_s': 600,
            'total_time_s': 1800,
            'complexity': 2,
        },
    )
    party = praline['tags'][0]
    post(
        client,
        '/api/recipes',
        {
            'title': 'Praline layer cake',
            'lines': [
                {'sub_recipe_id': sponge['id'], 'quantity': 1, 'unit': 'x'},
                {'sub_recipe_id': praline['id'], 'quantity': 1, 'unit': 'x'},
            ],
            'tags': [{'name': 'Cake', 'kind': 'type'}, {'name': 'Party', 'kind': 'occasion'}],
            'work_time_s': 2400,
            'total_time_s': 7200,
            'complexity': 5,
        },
    )
    post(
        client,
        '/api/recipes',
        {'title': 'Peanut brittle', 'lines': [grams(peanuts), grams(sugar)], 'work_time_s': 300, 'complexity': 1},
    )
    post(client, '/api/recipes', {'title': 'Spiced syrup', 'lines': [grams(sugar), grams(spice, 5)]})
    post(
        client,
        '/api/recipes',
        {
            'title': 'Sugar crunch',
            'lines': [grams(sugar), grams(hazelnuts, 20, optional=True)],
            'work_time_s': 900,
            'total_time_s': 900,
        },
    )
    return {
        'cake': cake['id'],
        'party': party['id'],
        'nuts': nuts['id'],
        'tree_nuts': tree_nuts['id'],
        'dairy': dairy['id'],
        'hazelnuts': hazelnuts['id'],
        'peanuts': peanuts['id'],
        'butter': butter['id'],
        'sponge': sponge['id'],
        'dairy_free': dairy_free['id'],
    }


def test_no_filter_lists_every_row(client, lib):
    assert found(client) == EVERY_ROW


# ---- manual tags ----


def test_included_tags_must_all_match(client, lib):
    assert found(client, tag=[lib['cake']]) == [SPONGE, SPONGE_DF, LAYER]
    assert found(client, tag=[lib['cake'], lib['party']]) == [LAYER]


def test_excluded_tags_may_none_match(client, lib):
    assert found(client, exclude_tag=[lib['party']]) == [SPONGE, SPONGE_DF, BRITTLE, SYRUP, CRUNCH]
    assert found(client, exclude_tag=[lib['cake'], lib['party']]) == [BRITTLE, SYRUP, CRUNCH]
    assert found(client, tag=[lib['cake']], exclude_tag=[lib['party']]) == [SPONGE, SPONGE_DF]


def test_a_variant_matches_on_its_own_tags(client, lib):
    response = client.put(
        f'/api/recipes/{lib["sponge"]}/variants/{lib["dairy_free"]}',
        json={'name': 'Dairy free', 'operations': [{'op': 'remove_tag', 'tag_id': lib['cake']}]},
    )
    assert response.status_code == 200, response.text
    assert found(client, tag=[lib['cake']]) == [SPONGE, LAYER]


# ---- derived tags ----


def test_a_derived_tag_matches_only_yes(client, lib):
    # Not the sponge or layer cake (no: butter), not the syrup (unknown: the spice records nothing).
    assert found(client, derived=['vegan']) == [SPONGE_DF, PRALINE, BRITTLE, CRUNCH]
    assert found(client, derived=['gluten_free']) == [PRALINE, BRITTLE, CRUNCH]


def test_derived_tags_must_all_match_and_optional_only_no_is_no(client, lib):
    # The crunch's tree-nut free is no, optional only (its hazelnuts are optional): still not a match.
    assert found(client, derived=['vegan', 'tree_nut_free']) == [SPONGE_DF, BRITTLE]


# ---- ingredients and categories ----


def test_an_included_ingredient_is_found_through_sub_recipes_and_on_optional_lines(client, lib):
    assert found(client, ingredient=[lib['hazelnuts']]) == [PRALINE, LAYER, CRUNCH]
    assert found(client, ingredient=[lib['hazelnuts'], lib['butter']]) == [LAYER]


def test_an_excluded_ingredient_excludes_through_sub_recipes_and_on_optional_lines(client, lib):
    # The crunch only offers hazelnuts as optional, but it still uses them: excluded (decision in the design doc).
    assert found(client, exclude_ingredient=[lib['hazelnuts']]) == [SPONGE, SPONGE_DF, BRITTLE, SYRUP]
    assert found(client, exclude_ingredient=[lib['hazelnuts'], lib['butter']]) == [SPONGE_DF, BRITTLE, SYRUP]


def test_a_category_matches_every_ingredient_under_it(client, lib):
    # Nuts holds the peanuts directly and the hazelnuts through Tree nuts.
    assert found(client, category=[lib['nuts']]) == [PRALINE, BRITTLE, LAYER, CRUNCH]
    assert found(client, category=[lib['tree_nuts']]) == [PRALINE, LAYER, CRUNCH]
    assert found(client, category=[lib['tree_nuts'], lib['dairy']]) == [LAYER]


def test_an_excluded_category_excludes_every_ingredient_under_it(client, lib):
    assert found(client, exclude_category=[lib['nuts']]) == [SPONGE, SPONGE_DF, SYRUP]
    assert found(client, exclude_category=[lib['dairy']]) == [SPONGE_DF, PRALINE, BRITTLE, SYRUP, CRUNCH]


def test_moving_a_category_changes_what_it_matches_without_a_save_of_any_recipe(client, lib):
    # Categories are walked when searching: moving Tree nuts out of Nuts takes the hazelnuts with it.
    response = client.put(
        f'/api/ingredient-categories/{lib["tree_nuts"]}', json={'name': 'Test tree nuts', 'parent_id': None}
    )
    assert response.status_code == 200, response.text
    assert found(client, category=[lib['nuts']]) == [BRITTLE]


# ---- limits ----


def test_limits_on_work_time_total_time_and_complexity_are_inclusive_and_skip_unknown_values(client, lib):
    # The syrup has no times or complexity, the brittle no total time, the crunch no complexity: none matches.
    assert found(client, max_work_time_s=1200) == [SPONGE, SPONGE_DF, PRALINE, BRITTLE, CRUNCH]
    assert found(client, max_total_time_s=1800) == [PRALINE, CRUNCH]
    assert found(client, max_complexity=2) == [PRALINE, BRITTLE]
    assert found(client, max_work_time_s=0) == []


def test_a_variant_is_limited_by_its_own_times(client, lib):
    response = client.put(
        f'/api/recipes/{lib["sponge"]}/variants/{lib["dairy_free"]}',
        json={
            'name': 'Dairy free',
            'operations': [
                {'op': 'remove_line', 'line_id': client.get(f'/api/recipes/{lib["sponge"]}').json()['lines'][0]['id']},
                {'op': 'set_meta', 'total_time_s': 1800},
            ],
        },
    )
    assert response.status_code == 200, response.text
    assert found(client, max_total_time_s=1800) == [SPONGE_DF, PRALINE, CRUNCH]


# ---- combinations ----


def test_filters_combine_with_the_text_query(client, lib):
    # "praline" finds the praline (title) and the layer cake (title, and its sub-recipe), in bm25's order.
    assert set(found(client, q='praline')) == {PRALINE, LAYER}
    assert found(client, q='praline', max_complexity=3) == [PRALINE]
    assert found(client, q='praline', tag=[lib['cake']]) == [LAYER]
    assert found(client, q='sugar', exclude_category=[lib['nuts']], derived=['vegan']) == [SPONGE_DF]


def test_filters_of_every_kind_combine(client, lib):
    params = {
        'tag': [lib['cake']],
        'derived': ['dairy_free'],
        'exclude_ingredient': [lib['hazelnuts']],
        'max_work_time_s': 1200,
    }
    assert found(client, **params) == [SPONGE_DF]
    assert found(client, **params, exclude_category=[lib['nuts']], max_complexity=2) == []


# ---- validation ----


@pytest.mark.parametrize(
    'params',
    [
        {'derived': ['vegetarianish']},
        {'derived': ['']},
        {'max_work_time_s': -1},
        {'max_total_time_s': 'soon'},
        {'max_work_time_s': 10**30},  # beyond any INTEGER column: a 422, never an overflow
        {'max_total_time_s': 366 * 24 * 60 * 60 + 1},
        {'max_complexity': 0},
        {'max_complexity': 11},
        {'tag': ['not-a-uuid']},
        {'ingredient': ['A3A6B963-6907-4629-95A0-320BDE2FD067']},  # ids are lowercase
        {'tag': ['00000000-0000-4000-8000-000000000000']},  # well formed, but no such tag
        {'exclude_tag': ['00000000-0000-4000-8000-000000000000']},
        {'ingredient': ['00000000-0000-4000-8000-000000000000']},
        {'exclude_ingredient': ['00000000-0000-4000-8000-000000000000']},
        {'category': ['00000000-0000-4000-8000-000000000000']},
        {'exclude_category': ['00000000-0000-4000-8000-000000000000']},
        {'tag': ['00000000-0000-4000-8000-000000000000'] * 51},  # more than any filter needs
    ],
)
def test_a_bad_filter_is_a_422(client, lib, params):
    response = client.get('/api/search', params=params)
    assert response.status_code == 422, response.text
    assert response.json()['detail'][0]['loc'][0] == 'query'


def test_an_unknown_id_names_the_parameter_and_position(client, lib):
    missing = '00000000-0000-4000-8000-000000000000'
    response = client.get('/api/search', params={'exclude_ingredient': [lib['butter'], missing]})
    assert response.status_code == 422
    [error] = response.json()['detail']
    assert error['loc'] == ['query', 'exclude_ingredient', 1]
    assert missing in error['msg']


def test_the_limits_are_plain_integers_in_the_schema(client):
    # A client must omit a limit, never send null: the schema offers no null for one to send.
    [operation] = [
        path['get'] for name, path in client.get('/openapi.json').json()['paths'].items() if name == '/api/search'
    ]
    limits = {p['name']: p['schema'] for p in operation['parameters'] if p['name'].startswith('max_')}
    assert {name: schema['type'] for name, schema in limits.items()} == {
        'max_work_time_s': 'integer',
        'max_total_time_s': 'integer',
        'max_complexity': 'integer',
    }
