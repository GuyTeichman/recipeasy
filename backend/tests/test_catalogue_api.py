"""REST endpoints for the ingredient catalogue: /api/ingredients and /api/ingredient-categories.

Every test drives a real app over a really migrated database (seed catalogue included) and builds
its state through the API itself, using invented names the seed does not contain.
"""

import uuid

import pytest

from recipeasy import db


def add_flag(client, key):
    # Flags arrive by data migration (0011 defines the design doc's); the API has no endpoint to define one.
    conn = db.connect(client.app.state.db_path)
    conn.execute('INSERT OR IGNORE INTO flag (key, label) VALUES (?, ?)', (key, key))
    conn.close()


def post_category(client, name, parent_id=None):
    response = client.post('/api/ingredient-categories', json={'name': name, 'parent_id': parent_id})
    assert response.status_code == 201, response.text
    return response.json()


def post_ingredient(client, **body):
    response = client.post('/api/ingredients', json=body)
    assert response.status_code == 201, response.text
    return response.json()


# ---- ingredients ----


def test_create_ingredient_returns_it_with_a_new_id(client):
    add_flag(client, 'contains_sesame')
    pantry = post_category(client, 'Middle Eastern pantry')
    body = {
        'name': 'Muhammara',
        'aliases': ['Muhammra', 'pepper paste'],
        'category_id': pantry['id'],
        'density_g_per_ml': 0.95,
        'density_source': 'invented for the test',
        'default_item_size': 'each',
        'item_weights': {'each': {'weight_g': 15.0, 'source': 'one invented spoonful'}},
        'regional_item_weights': {'eu': {'l': {'weight_g': 16.0, 'source': 'one invented EU spoonful'}}},
        'flags': {'contains_sesame': True},
        'leavening': False,
        'measured_as': 'count',
        'plural_name': 'spoons of muhammara',
    }
    response = client.post('/api/ingredients', json=body)

    assert response.status_code == 201
    created = response.json()
    assert str(uuid.UUID(created['id'])) == created['id']  # a lowercase uuid
    # display_as_count, which 'count' replaced (#169), is still given for an older client.
    assert created == {'id': created['id'], **body, 'depends': [], 'display_as_count': True}
    assert client.get(f'/api/ingredients/{created["id"]}').json() == created


def test_minimal_ingredient_defaults_to_unknown(client):
    created = post_ingredient(client, name='Sumac')
    assert created == {
        'id': created['id'],
        'name': 'Sumac',
        'aliases': [],
        'category_id': None,
        'density_g_per_ml': None,
        'density_source': None,
        'default_item_size': None,
        'item_weights': {},
        'regional_item_weights': {},
        'flags': {},
        'depends': [],
        'leavening': False,
        'measured_as': 'weigh',  # weighed unless said otherwise
        'display_as_count': False,
        'plural_name': None,  # read by rule
    }


def test_list_ingredients_includes_created_ones(client):
    created = post_ingredient(client, name='Sumac')
    listed = client.get('/api/ingredients').json()
    assert created in listed


def test_lookup_by_name_or_alias(client):
    created = post_ingredient(client, name='Muhammara', aliases=['Pepper paste'])
    assert client.get('/api/ingredients/lookup', params={'name': ' MUHAMMARA'}).json() == created
    assert client.get('/api/ingredients/lookup', params={'name': 'pepper paste'}).json() == created


def test_lookup_unknown_name_is_404(client):
    response = client.get('/api/ingredients/lookup', params={'name': 'Unobtainium'})
    assert response.status_code == 404
    assert response.json() == {'detail': "no ingredient named 'Unobtainium'"}


FULL_PUT = {
    'name': 'Ghost',
    'aliases': [],
    'category_id': None,
    'density_g_per_ml': None,
    'density_source': None,
    'default_item_size': None,
    'item_weights': {},
    'regional_item_weights': {},
    'flags': {},
    'depends': [],
    'leavening': False,
    'measured_as': 'weigh',
    'display_as_count': False,
    'plural_name': None,
}


def test_update_replaces_the_ingredient_with_the_full_body(client):
    nuts = post_category(client, 'Tree nuts')
    created = post_ingredient(
        client, name='Pinyon', aliases=['Pista'], density_g_per_ml=0.5, item_weights={'each': {'weight_g': 0.7}}
    )
    body = {
        'name': 'Pinyon kernel',
        'aliases': ['Green almond'],
        'category_id': nuts['id'],
        'density_g_per_ml': 0.55,
        'density_source': 'invented',
        'default_item_size': 'l',
        'item_weights': {'l': {'weight_g': 1.0, 'source': 'invented'}},
        'regional_item_weights': {'us': {'m': {'weight_g': 0.9, 'source': 'invented US'}}},
        'flags': {},
        'depends': [],
        'leavening': True,
        'measured_as': 'count',
        'display_as_count': True,
        'plural_name': 'Pinyon kernels',
    }
    response = client.put(f'/api/ingredients/{created["id"]}', json=body)
    assert response.status_code == 200
    assert response.json() == {'id': created['id'], **body}
    assert client.get(f'/api/ingredients/{created["id"]}').json() == {'id': created['id'], **body}


def test_measured_as_can_be_changed_to_each_way_of_measuring(client):
    created = post_ingredient(client, name='Duck egg', measured_as='count')
    assert (created['measured_as'], created['display_as_count']) == ('count', True)
    body = {key: value for key, value in FULL_PUT.items() if key != 'display_as_count'} | {'name': 'Duck egg'}
    for how in ('pour', 'weigh', 'count'):
        response = client.put(f'/api/ingredients/{created["id"]}', json=body | {'measured_as': how})
        assert response.status_code == 200, response.text
        assert (response.json()['measured_as'], response.json()['display_as_count']) == (how, how == 'count')
        assert client.get(f'/api/ingredients/{created["id"]}').json() == response.json()


def test_a_client_from_before_measured_as_still_saves_display_as_count(client):
    # An older client sends display_as_count alone: true is 'count', false 'weigh'.
    created = post_ingredient(client, name='Duck egg', display_as_count=True)
    assert (created['measured_as'], created['display_as_count']) == ('count', True)
    old_put = {key: value for key, value in FULL_PUT.items() if key != 'measured_as'} | {'name': 'Duck egg'}
    off = client.put(f'/api/ingredients/{created["id"]}', json=old_put)
    assert off.status_code == 200, off.text
    assert (off.json()['measured_as'], off.json()['display_as_count']) == ('weigh', False)


def test_a_client_from_before_measured_as_keeps_a_poured_ingredient_poured(client):
    # display_as_count false says only "not counted": a poured ingredient stays poured, a counted one is weighed.
    created = post_ingredient(client, name='Oat drink', measured_as='pour')
    old_put = {key: value for key, value in FULL_PUT.items() if key != 'measured_as'} | {'name': 'Oat drink'}
    kept = client.put(f'/api/ingredients/{created["id"]}', json=old_put)
    assert kept.status_code == 200, kept.text
    assert (kept.json()['measured_as'], kept.json()['display_as_count']) == ('pour', False)
    on = client.put(f'/api/ingredients/{created["id"]}', json=old_put | {'display_as_count': True})
    assert on.json()['measured_as'] == 'count'


def test_display_as_count_disagreeing_with_measured_as_is_422(client):
    response = client.post(
        '/api/ingredients', json={'name': 'Oat drink', 'measured_as': 'pour', 'display_as_count': True}
    )
    assert response.status_code == 422
    assert 'disagrees' in response.text
    assert client.get('/api/ingredients/lookup', params={'name': 'Oat drink'}).status_code == 404


def test_a_put_with_neither_measured_as_nor_display_as_count_is_422(client):
    created = post_ingredient(client, name='Oat drink', measured_as='pour')
    body = {key: value for key, value in FULL_PUT.items() if key not in ('measured_as', 'display_as_count')}
    response = client.put(f'/api/ingredients/{created["id"]}', json=body | {'name': 'Oat drink'})
    assert response.status_code == 422
    assert 'measured_as is required' in response.text
    assert client.get(f'/api/ingredients/{created["id"]}').json()['measured_as'] == 'pour'


def test_update_clears_only_with_explicit_empty_values(client):
    created = post_ingredient(client, name='Pinyon', aliases=['Pista'], density_g_per_ml=0.5)
    body = FULL_PUT | {'name': 'Pinyon'}
    response = client.put(f'/api/ingredients/{created["id"]}', json=body)
    assert response.status_code == 200
    assert response.json() == {'id': created['id'], **body}


def test_name_only_put_is_422_and_changes_nothing(client):
    nuts = post_category(client, 'Tree nuts')
    created = post_ingredient(
        client,
        name='Pinyon',
        aliases=['Pista'],
        category_id=nuts['id'],
        density_g_per_ml=0.5,
        density_source='invented',
        item_weights={'each': {'weight_g': 0.7, 'source': 'invented'}},
        leavening=True,
        measured_as='count',
    )
    response = client.put(f'/api/ingredients/{created["id"]}', json={'name': 'Pinyon kernel'})
    assert response.status_code == 422
    missing = {tuple(e['loc']) for e in response.json()['detail'] if e['type'] == 'missing'}
    assert missing == {
        ('body', field)
        for field in (
            'aliases',
            'category_id',
            'density_g_per_ml',
            'density_source',
            'default_item_size',
            'item_weights',
            'regional_item_weights',
            'flags',
            'leavening',
            'plural_name',
        )
    }
    assert client.get(f'/api/ingredients/{created["id"]}').json() == created


def test_delete_ingredient(client):
    created = post_ingredient(client, name='Sumac')
    assert client.delete(f'/api/ingredients/{created["id"]}').status_code == 204
    assert client.get(f'/api/ingredients/{created["id"]}').status_code == 404


def test_delete_ingredient_in_use_is_409(client):
    created = post_ingredient(client, name='Quince paste')
    conn = db.connect(client.app.state.db_path)
    recipe_id = str(uuid.uuid4())
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Quince tart')", (recipe_id,))
    conn.execute(
        'INSERT INTO ingredient_line (id, recipe_id, position, ingredient_id) VALUES (?, ?, 1, ?)',
        (str(uuid.uuid4()), recipe_id, created['id']),
    )
    conn.close()
    response = client.delete(f'/api/ingredients/{created["id"]}')
    assert response.status_code == 409
    assert response.json() == {
        'detail': "ingredient 'Quince paste' is used by 1 recipe line(s); remove it from them first"
    }


@pytest.mark.parametrize('method', ['get', 'put', 'delete'])
def test_missing_ingredient_is_404(client, method):
    response = client.request(method, f'/api/ingredients/{uuid.uuid4()}', json=FULL_PUT)
    assert response.status_code == 404
    assert response.json()['detail'].startswith('no ingredient with id ')


def test_duplicate_name_is_409(client):
    post_ingredient(client, name='Muhammara')
    response = client.post('/api/ingredients', json={'name': 'muhammara'})
    assert response.status_code == 409
    assert response.json() == {'detail': "'muhammara' is already the name of ingredient 'Muhammara'"}


def test_name_taken_as_an_alias_is_409(client):
    post_ingredient(client, name='Muhammara', aliases=['Pepper paste'])
    response = client.post('/api/ingredients', json={'name': 'Pepper Paste'})
    assert response.status_code == 409
    assert response.json() == {'detail': "'Pepper Paste' is already an alias of 'Muhammara'"}


@pytest.mark.parametrize(
    ('body', 'loc'),
    [
        ({}, ['body', 'name']),
        ({'name': '   '}, ['body', 'name']),
        ({'name': 'Muhammara', 'density_g_per_ml': 0}, ['body', 'density_g_per_ml']),
        ({'name': 'Muhammara', 'density_g_per_ml': -1.2}, ['body', 'density_g_per_ml']),
        ({'name': 'Muhammara', 'default_item_size': 'medium'}, ['body', 'default_item_size']),
        ({'name': 'Muhammara', 'item_weights': {'huge': {'weight_g': 1}}}, ['body', 'item_weights', 'huge', '[key]']),
        ({'name': 'Muhammara', 'item_weights': {'m': {'weight_g': 0}}}, ['body', 'item_weights', 'm', 'weight_g']),
        ({'name': 'Muhammara', 'aliases': ['ok', '']}, ['body', 'aliases', 1]),
        ({'name': 'Muhammara', 'flags': {'contains_nuts': 'maybe'}}, ['body', 'flags', 'contains_nuts']),
        ({'name': 'Muhammara', 'densty_g_per_ml': 1.0}, ['body', 'densty_g_per_ml']),
    ],
)
def test_invalid_body_is_422_with_the_field_path(client, body, loc):
    response = client.post('/api/ingredients', json=body)
    assert response.status_code == 422
    assert loc in [error['loc'] for error in response.json()['detail']]


@pytest.mark.parametrize(
    ('body', 'loc'),
    [
        ({'name': 'Muhammara', 'aliases': ['Muhammra', 'MUHAMMARA']}, ['body', 'aliases', 1]),
        ({'name': 'Muhammara', 'aliases': ['Muhammra', 'muhammra']}, ['body', 'aliases', 1]),
        ({'name': 'Muhammara', 'category_id': '00000000-0000-4000-8000-000000000000'}, ['body', 'category_id']),
        ({'name': 'Muhammara', 'flags': {'contains_unicorn': True}}, ['body', 'flags', 'contains_unicorn']),
    ],
)
def test_domain_validation_errors_are_422_with_the_field_path(client, body, loc):
    response = client.post('/api/ingredients', json=body)
    assert response.status_code == 422
    errors = response.json()['detail']
    assert [error['loc'] for error in errors] == [loc]
    assert errors[0]['msg']


# ---- categories ----


def test_create_and_read_categories(client):
    nuts = post_category(client, 'Tree nuts')
    pinyons = post_category(client, 'Pinyons', parent_id=nuts['id'])
    assert pinyons == {'id': pinyons['id'], 'name': 'Pinyons', 'parent_id': nuts['id'], 'implied_flags': {}}
    assert client.get(f'/api/ingredient-categories/{pinyons["id"]}').json() == pinyons
    listed = client.get('/api/ingredient-categories').json()
    assert nuts in listed and pinyons in listed


def test_update_category(client):
    pantry = post_category(client, 'Pantry')
    preserves = post_category(client, 'Preserves')
    response = client.put(
        f'/api/ingredient-categories/{preserves["id"]}', json={'name': 'Jams', 'parent_id': pantry['id']}
    )
    assert response.status_code == 200
    assert response.json() == {'id': preserves['id'], 'name': 'Jams', 'parent_id': pantry['id'], 'implied_flags': {}}


def test_name_only_category_put_is_422_and_keeps_the_parent(client):
    nuts = post_category(client, 'Tree nuts')
    pinyons = post_category(client, 'Pinyons', parent_id=nuts['id'])
    response = client.put(f'/api/ingredient-categories/{pinyons["id"]}', json={'name': 'Pinyon nuts'})
    assert response.status_code == 422
    assert [(e['type'], e['loc']) for e in response.json()['detail']] == [('missing', ['body', 'parent_id'])]
    assert client.get(f'/api/ingredient-categories/{pinyons["id"]}').json() == pinyons


def test_category_cycle_is_409(client):
    a = post_category(client, 'Level a')
    b = post_category(client, 'Level b', parent_id=a['id'])
    response = client.put(f'/api/ingredient-categories/{a["id"]}', json={'name': 'Level a', 'parent_id': b['id']})
    assert response.status_code == 409
    assert response.json() == {'detail': "category 'Level a' cannot be placed under 'Level b', which is inside it"}


def test_duplicate_category_is_409(client):
    post_category(client, 'Tree nuts')
    response = client.post('/api/ingredient-categories', json={'name': 'tree NUTS'})
    assert response.status_code == 409


def test_delete_category_in_use_is_409_and_unused_is_204(client):
    nuts = post_category(client, 'Tree nuts')
    post_ingredient(client, name='Pinyon', category_id=nuts['id'])
    response = client.delete(f'/api/ingredient-categories/{nuts["id"]}')
    assert response.status_code == 409
    assert response.json() == {
        'detail': "category 'Tree nuts' still has 1 ingredient(s) and 0 subcategory(ies); move them first"
    }
    empty = post_category(client, 'Preserves')
    assert client.delete(f'/api/ingredient-categories/{empty["id"]}').status_code == 204
    assert client.get(f'/api/ingredient-categories/{empty["id"]}').status_code == 404


def test_a_move_under_a_grandchild_is_refused_and_changes_nothing(client):
    a = post_category(client, 'Level a')
    b = post_category(client, 'Level b', parent_id=a['id'])
    c = post_category(client, 'Level c', parent_id=b['id'])
    response = client.put(f'/api/ingredient-categories/{a["id"]}', json={'name': 'Level a', 'parent_id': c['id']})
    assert response.status_code == 409
    assert client.get(f'/api/ingredient-categories/{a["id"]}').json()['parent_id'] is None


@pytest.fixture
def nested(client):
    """Pantry > Tree nuts > Pinyons, with Walnut and Pecan in Tree nuts, and Baking apart; returns them by name."""
    pantry = post_category(client, 'Test pantry')
    nuts = post_category(client, 'Test tree nuts', parent_id=pantry['id'])
    pinyons = post_category(client, 'Test pinyons', parent_id=nuts['id'])
    baking = post_category(client, 'Test baking')
    walnut = post_ingredient(client, name='Test walnut', category_id=nuts['id'])
    pecan = post_ingredient(client, name='Test pecan', category_id=nuts['id'])
    return {
        'pantry': pantry,
        'nuts': nuts,
        'pinyons': pinyons,
        'baking': baking,
        'walnut': walnut,
        'pecan': pecan,
    }


def category_of(client, ingredient):
    return client.get(f'/api/ingredients/{ingredient["id"]}').json()['category_id']


def parent_of(client, category):
    return client.get(f'/api/ingredient-categories/{category["id"]}').json()['parent_id']


def test_delete_moving_the_contents_to_another_category_moves_ingredients_and_children_there(client, nested):
    n = nested
    response = client.delete(
        f'/api/ingredient-categories/{n["nuts"]["id"]}', params={'move_contents': True, 'move_to': n['baking']['id']}
    )
    assert response.status_code == 204, response.text
    assert client.get(f'/api/ingredient-categories/{n["nuts"]["id"]}').status_code == 404
    assert category_of(client, n['walnut']) == n['baking']['id']
    assert category_of(client, n['pecan']) == n['baking']['id']
    assert parent_of(client, n['pinyons']) == n['baking']['id']
    assert parent_of(client, n['baking']) is None  # the target itself does not move


def test_delete_moving_the_contents_to_none_leaves_ingredients_uncategorised_and_children_top_level(client, nested):
    n = nested
    response = client.delete(f'/api/ingredient-categories/{n["nuts"]["id"]}', params={'move_contents': True})
    assert response.status_code == 204, response.text
    assert category_of(client, n['walnut']) is None
    assert category_of(client, n['pecan']) is None
    assert parent_of(client, n['pinyons']) is None
    # Their names and everything else are untouched.
    assert client.get(f'/api/ingredients/{n["walnut"]["id"]}').json()['name'] == 'Test walnut'


def test_delete_moving_the_contents_into_the_category_itself_or_below_it_is_refused(client, nested):
    n = nested
    for target in (n['nuts'], n['pinyons']):
        response = client.delete(
            f'/api/ingredient-categories/{n["nuts"]["id"]}', params={'move_contents': True, 'move_to': target['id']}
        )
        assert response.status_code == 409, response.text
        assert response.json() == {
            'detail': f"cannot move the contents of 'Test tree nuts' into {target['name']!r}, which is inside it"
        }
    assert category_of(client, n['walnut']) == n['nuts']['id']
    assert parent_of(client, n['pinyons']) == n['nuts']['id']


def test_delete_moving_the_contents_to_an_unknown_category_is_a_422_at_move_to(client, nested):
    response = client.delete(
        f'/api/ingredient-categories/{nested["nuts"]["id"]}',
        params={'move_contents': True, 'move_to': str(uuid.uuid4())},
    )
    assert response.status_code == 422
    assert [e['loc'] for e in response.json()['detail']] == [['query', 'move_to']]
    assert category_of(client, nested['walnut']) == nested['nuts']['id']


def test_move_to_without_move_contents_is_a_422(client, nested):
    response = client.delete(
        f'/api/ingredient-categories/{nested["nuts"]["id"]}', params={'move_to': nested['baking']['id']}
    )
    assert response.status_code == 422
    assert [e['loc'] for e in response.json()['detail']] == [['query', 'move_to']]
    assert client.get(f'/api/ingredient-categories/{nested["nuts"]["id"]}').status_code == 200


def test_unknown_parent_is_422(client):
    response = client.post('/api/ingredient-categories', json={'name': 'Orphans', 'parent_id': str(uuid.uuid4())})
    assert response.status_code == 422
    assert [e['loc'] for e in response.json()['detail']] == [['body', 'parent_id']]


@pytest.mark.parametrize('method', ['get', 'put', 'delete'])
def test_missing_category_is_404(client, method):
    response = client.request(
        method, f'/api/ingredient-categories/{uuid.uuid4()}', json={'name': 'Ghost', 'parent_id': None}
    )
    assert response.status_code == 404


# ---- OpenAPI ----


def test_endpoints_are_documented_in_openapi(client):
    paths = client.get('/openapi.json').json()['paths']
    assert set(paths['/api/ingredients']) == {'get', 'post'}
    assert set(paths['/api/ingredients/lookup']) == {'get'}
    assert set(paths['/api/ingredients/{ingredient_id}']) == {'get', 'put', 'delete'}
    assert set(paths['/api/ingredient-categories']) == {'get', 'post'}
    assert set(paths['/api/ingredient-categories/{category_id}']) == {'get', 'put', 'delete'}
    assert {'404', '409', '422'} <= set(paths['/api/ingredients/{ingredient_id}']['put']['responses'])
    assert {'409', '422'} <= set(paths['/api/ingredients']['post']['responses'])
    assert '409' in paths['/api/ingredient-categories/{category_id}']['delete']['responses']


def _body_schema(spec, path, method):
    ref = spec['paths'][path][method]['requestBody']['content']['application/json']['schema']['$ref']
    return spec['components']['schemas'][ref.rsplit('/', 1)[1]]


def test_put_bodies_require_every_field_and_post_bodies_only_the_name(client):
    spec = client.get('/openapi.json').json()
    ingredient_fields = set(FULL_PUT)
    put = _body_schema(spec, '/api/ingredients/{ingredient_id}', 'put')
    assert set(put['properties']) == ingredient_fields
    # One of measured_as and the older display_as_count is required, which a schema cannot say: checked on save.
    # Depends (#234) is not required, so a client from before it still saves: what it leaves out is a plain no.
    assert set(put['required']) == ingredient_fields - {'measured_as', 'display_as_count', 'depends'}
    assert _body_schema(spec, '/api/ingredients', 'post')['required'] == ['name']
    category_put = _body_schema(spec, '/api/ingredient-categories/{category_id}', 'put')
    assert set(category_put['required']) == {'name', 'parent_id'}
    assert _body_schema(spec, '/api/ingredient-categories', 'post')['required'] == ['name']


# ---- "Depends" (#234) ----


def test_an_ingredient_records_depends_beside_its_flags(client):
    created = post_ingredient(
        client, name='Test dark chocolate', flags={'dairy': False, 'soy': False}, depends=['dairy']
    )
    assert (created['flags'], created['depends']) == ({'dairy': False, 'soy': False}, ['dairy'])
    assert client.get(f'/api/ingredients/{created["id"]}').json()['depends'] == ['dairy']
    # A PUT from a client that does not send it records a plain no: the reminder goes, no tag changes.
    body = {key: value for key, value in created.items() if key not in ('id', 'depends')}
    response = client.put(f'/api/ingredients/{created["id"]}', json=body)
    assert response.status_code == 200, response.text
    assert (response.json()['flags'], response.json()['depends']) == ({'dairy': False, 'soy': False}, [])


def test_an_ingredient_with_none_lists_no_depends(client):
    assert post_ingredient(client, name='Test plain flour', flags={'gluten': True})['depends'] == []


@pytest.mark.parametrize('flags', [{'dairy': True, 'soy': False}, {'soy': False}], ids=['yes', 'unknown'])
def test_depends_on_a_flag_not_recorded_no_is_refused(client, flags):
    response = client.post('/api/ingredients', json={'name': 'Test chips', 'flags': flags, 'depends': ['soy', 'dairy']})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'depends', 1]


def test_depends_listed_twice_is_refused(client):
    body = {'name': 'Test chips', 'flags': {'dairy': False}, 'depends': ['dairy', 'dairy']}
    response = client.post('/api/ingredients', json=body)
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'depends', 1]
