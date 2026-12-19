"""A recipe's revision, a save conditional on it, and a recipe id the client proposes (#106).

A device that edits a recipe while away from the server uploads its edit later. `revision` says which state of the
recipe an edit started from: every write to the recipe's own data adds one, and a write sent with
`expected_revision` is refused with a 409 (and the recipe as it is now) when the recipe moved on meanwhile. A new
recipe can be created under an id the device minted, so a retried upload whose first answer was lost is refused
as taken instead of creating the recipe twice.

Every test drives a real app over a really migrated database and builds its state through the API, with invented
recipes. Expected revisions are counted by hand, write by write, in comments.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy.main import create_app

EDITABLE = (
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
PROPOSED = '3f2b8c1e-7d4a-4e9b-a6c2-5b1d0e8f9a47'  # a lowercase uuid4, as a device mints one


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / 'data'


@pytest.fixture
def client(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as test_client:
        yield test_client


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def post_recipe(client, title='Lemon drizzle', **body):
    return ok(client.post('/api/recipes', json={'title': title, **body}), 201)


def get(client, recipe_id):
    return ok(client.get(f'/api/recipes/{recipe_id}'))


def replace_body(recipe, **changes):
    """A full PUT body that keeps the stored recipe as it is (its steps by id; these recipes have no lines)."""
    steps = [
        {
            'id': step['id'],
            'text': step['text'],
            'duration_s': step['duration_s'],
            'temperature': step['temperature'],
            'temperature_unit': step['temperature_unit'],
            'input_lines': [],
            'input_steps': [],
            'portions': [],
        }
        for step in recipe['steps']
    ]
    body = {key: recipe[key] for key in EDITABLE} | {'lines': [], 'steps': steps, 'tags': []}
    return body | changes


def jpeg(color='yellow') -> bytes:
    return encode(Image.new('RGB', (32, 24), color), 'JPEG')


def photo_file(color='yellow'):
    return {'file': ('photo.jpg', jpeg(color), 'image/jpeg')}


# ---- revision ----


def test_a_new_recipe_is_revision_1(client):
    assert post_recipe(client)['revision'] == 1


def test_every_write_to_the_recipe_adds_one_and_a_read_adds_none(client):
    recipe = post_recipe(client, steps=[{'text': 'Bake.'}])  # 1
    recipe_id, step_id = recipe['id'], recipe['steps'][0]['id']
    step_photos = f'/api/recipes/{recipe_id}/steps/{step_id}/photos'

    assert ok(client.put(f'/api/recipes/{recipe_id}', json=replace_body(recipe, title='Lime drizzle')))['revision'] == 2
    assert ok(client.put(f'/api/recipes/{recipe_id}/region', json={'region': 'eu'}))['revision'] == 3
    assert ok(client.put(f'/api/recipes/{recipe_id}/photo', files=photo_file()))['revision'] == 4
    added = ok(client.post(step_photos, files=photo_file('green')), 201)
    assert added['revision'] == 5
    photo_id = added['steps'][0]['photos'][0]['id']
    assert ok(client.patch(f'{step_photos}/{photo_id}', json={'caption': 'Golden'}))['revision'] == 6
    ok(client.delete(f'{step_photos}/{photo_id}'), 204)
    assert get(client, recipe_id)['revision'] == 7
    ok(client.delete(f'/api/recipes/{recipe_id}/photo'), 204)
    assert get(client, recipe_id)['revision'] == 8

    # Reads change nothing.
    client.get(f'/api/recipes/{recipe_id}/view')
    client.get('/api/recipes')
    assert get(client, recipe_id)['revision'] == 8


def test_removing_a_photo_the_recipe_does_not_have_writes_nothing(client):
    recipe = post_recipe(client)  # 1
    ok(client.delete(f'/api/recipes/{recipe["id"]}/photo'), 204)
    assert get(client, recipe['id'])['revision'] == 1


def test_a_refused_put_leaves_the_revision(client):
    recipe = post_recipe(client)  # 1
    ok(client.put(f'/api/recipes/{recipe["id"]}', json=replace_body(recipe, notes='Zest first.')))  # 2
    refused = client.put(f'/api/recipes/{recipe["id"]}', json=replace_body(recipe, title='  '))
    assert refused.status_code == 422
    assert get(client, recipe['id'])['revision'] == 2


def test_editing_a_sub_recipe_leaves_its_parents_revision(client):
    curd = post_recipe(client, 'Lemon curd', yield_quantity=300, yield_unit='g')
    tart = post_recipe(
        client,
        'Lemon tart',
        lines=[{'sub_recipe_id': curd['id'], 'quantity': 300, 'unit': 'g', 'quantity_text': '300'}],
    )
    ok(client.put(f'/api/recipes/{curd["id"]}', json=replace_body(curd, notes='Strain it.')))
    assert get(client, curd['id'])['revision'] == 2
    assert get(client, tart['id'])['revision'] == 1


# ---- expected_revision on the full PUT ----


def test_a_put_expecting_the_current_revision_saves_and_adds_one(client):
    recipe = post_recipe(client)  # 1
    body = replace_body(recipe, notes='Warm.', expected_revision=1)
    saved = ok(client.put(f'/api/recipes/{recipe["id"]}', json=body))
    assert (saved['revision'], saved['notes']) == (2, 'Warm.')


def test_a_put_expecting_an_old_revision_is_409_with_the_recipe_as_it_is_now(client):
    phone = post_recipe(client)  # 1: the phone takes its copy here
    pc = get(client, phone['id'])
    ok(client.put(f'/api/recipes/{pc["id"]}', json=replace_body(pc, title='Orange drizzle')))  # 2: the PC saves
    pc = get(client, pc['id'])
    ok(client.put(f'/api/recipes/{pc["id"]}', json=replace_body(pc, notes='Glaze warm.')))  # 3

    response = client.put(
        f'/api/recipes/{phone["id"]}', json=replace_body(phone, title='Lemon drizzle loaf', expected_revision=1)
    )

    assert response.status_code == 409
    body = response.json()
    assert body['code'] == 'revision_changed'
    assert isinstance(body['detail'], str)
    assert (body['current']['revision'], body['current']['title'], body['current']['notes']) == (
        3,
        'Orange drizzle',
        'Glaze warm.',
    )
    stored = get(client, phone['id'])
    assert (stored['title'], stored['revision']) == ('Orange drizzle', 3)  # nothing written


def test_a_stale_put_is_409_even_when_its_body_would_be_refused(client):
    recipe = post_recipe(client, steps=[{'text': 'Bake.'}])  # 1
    ok(client.put(f'/api/recipes/{recipe["id"]}', json=replace_body(recipe, notes='x')))  # 2
    # Step 0 naming itself as an input would be a 422; the conflict is what the device must see first.
    body = replace_body(recipe, expected_revision=1)
    body['steps'][0]['input_steps'] = [0]
    response = client.put(f'/api/recipes/{recipe["id"]}', json=body)
    assert response.status_code == 409
    assert response.json()['code'] == 'revision_changed'


def test_a_put_without_expected_revision_saves_whatever_the_revision(client):
    recipe = post_recipe(client)  # 1
    ok(client.put(f'/api/recipes/{recipe["id"]}', json=replace_body(recipe, notes='a')))  # 2
    saved = ok(client.put(f'/api/recipes/{recipe["id"]}', json=replace_body(recipe, notes='b')))  # 3
    assert (saved['revision'], saved['notes']) == (3, 'b')


@pytest.mark.parametrize('bad', [0, -1, 'one', 1.5])
def test_expected_revision_must_be_a_whole_number_from_1(client, bad):
    recipe = post_recipe(client)
    response = client.put(f'/api/recipes/{recipe["id"]}', json=replace_body(recipe, expected_revision=bad))
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'expected_revision']


def test_a_put_expecting_a_revision_of_a_missing_recipe_is_404(client):
    recipe = post_recipe(client)
    response = client.put(f'/api/recipes/{uuid.uuid4()}', json=replace_body(recipe, expected_revision=1))
    assert response.status_code == 404


def test_the_import_save_takes_no_expected_revision_or_id(client):
    # Only the recipe PUT and POST take them; the import save's body (RecipeIn) is unchanged.
    response = client.post('/api/recipes', json={'title': 'Scone', 'expected_revision': 1})
    assert response.status_code == 422


# ---- expected_revision on the region and photo routes ----


def test_the_region_route_checks_an_expected_revision(client):
    recipe = post_recipe(client)  # 1
    url = f'/api/recipes/{recipe["id"]}/region'
    assert ok(client.put(url, params={'expected_revision': 1}, json={'region': 'us'}))['revision'] == 2
    stale = client.put(url, params={'expected_revision': 1}, json={'region': 'eu'})
    assert stale.status_code == 409
    assert (stale.json()['code'], stale.json()['current']['region']) == ('revision_changed', 'us')
    assert get(client, recipe['id'])['region'] == 'us'


def test_a_stale_photo_upload_is_409_and_stores_no_file(client, data_dir):
    recipe = post_recipe(client)  # 1
    ok(client.put(f'/api/recipes/{recipe["id"]}', json=replace_body(recipe, notes='x')))  # 2
    stale = client.put(f'/api/recipes/{recipe["id"]}/photo', params={'expected_revision': 1}, files=photo_file())
    assert stale.status_code == 409
    assert stale.json()['current']['revision'] == 2
    assert get(client, recipe['id'])['photo_url'] is None
    folder = data_dir / 'photos'
    assert not folder.exists() or list(folder.iterdir()) == []
    fresh = client.put(f'/api/recipes/{recipe["id"]}/photo', params={'expected_revision': 2}, files=photo_file())
    assert ok(fresh)['revision'] == 3


def test_a_stale_photo_removal_is_409_and_keeps_the_photo(client):
    recipe = post_recipe(client)  # 1
    ok(client.put(f'/api/recipes/{recipe["id"]}/photo', files=photo_file()))  # 2
    stale = client.delete(f'/api/recipes/{recipe["id"]}/photo', params={'expected_revision': 1})
    assert stale.status_code == 409
    assert get(client, recipe['id'])['photo_url'] is not None
    ok(client.delete(f'/api/recipes/{recipe["id"]}/photo', params={'expected_revision': 2}), 204)
    assert get(client, recipe['id'])['revision'] == 3


def test_the_step_photo_routes_check_an_expected_revision(client, data_dir):
    recipe = post_recipe(client, steps=[{'text': 'Bake.'}])  # 1
    url = f'/api/recipes/{recipe["id"]}/steps/{recipe["steps"][0]["id"]}/photos'

    stale = client.post(url, params={'expected_revision': 2}, files=photo_file())
    assert stale.status_code == 409
    assert not (data_dir / 'photos').exists() or list((data_dir / 'photos').iterdir()) == []
    added = ok(client.post(url, params={'expected_revision': 1}, files=photo_file()), 201)  # 2
    photo_id = added['steps'][0]['photos'][0]['id']

    assert client.patch(f'{url}/{photo_id}', params={'expected_revision': 1}, json={'caption': 'x'}).status_code == 409
    captioned = ok(client.patch(f'{url}/{photo_id}', params={'expected_revision': 2}, json={'caption': 'x'}))
    assert captioned['revision'] == 3
    assert client.delete(f'{url}/{photo_id}', params={'expected_revision': 2}).status_code == 409
    assert len(get(client, recipe['id'])['steps'][0]['photos']) == 1
    ok(client.delete(f'{url}/{photo_id}', params={'expected_revision': 3}), 204)
    assert get(client, recipe['id'])['revision'] == 4


# ---- a recipe id the client proposes ----


def test_a_new_recipe_takes_the_id_the_client_proposes(client):
    created = post_recipe(client, id=PROPOSED)
    assert created['id'] == PROPOSED
    assert get(client, PROPOSED)['title'] == 'Lemon drizzle'


def test_a_proposed_id_already_taken_is_409_and_creates_nothing(client):
    post_recipe(client, id=PROPOSED)
    again = client.post('/api/recipes', json={'title': 'Lemon drizzle', 'id': PROPOSED})
    assert again.status_code == 409
    assert again.json()['code'] == 'id_taken'
    assert isinstance(again.json()['detail'], str)
    assert [r['id'] for r in ok(client.get('/api/recipes'))] == [PROPOSED]


@pytest.mark.parametrize(
    'bad',
    [
        PROPOSED.upper(),
        'not-a-uuid',
        '3f2b8c1e-7d4a-1e9b-a6c2-5b1d0e8f9a47',  # version 1
        '3f2b8c1e-7d4a-4e9b-c6c2-5b1d0e8f9a47',  # not the RFC variant
        '3f2b8c1e7d4a4e9ba6c25b1d0e8f9a47',  # no hyphens
    ],
)
def test_a_proposed_id_must_be_a_lowercase_uuid4(client, bad):
    response = client.post('/api/recipes', json={'title': 'Lemon drizzle', 'id': bad})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'id']
    assert ok(client.get('/api/recipes')) == []


def test_a_put_takes_no_id(client):
    recipe = post_recipe(client)
    response = client.put(f'/api/recipes/{recipe["id"]}', json=replace_body(recipe, id=PROPOSED))
    assert response.status_code == 422


def test_a_step_photo_patch_that_changes_nothing_writes_nothing(client):
    recipe = post_recipe(client, steps=[{'text': 'Bake.'}])  # 1
    url = f'/api/recipes/{recipe["id"]}/steps/{recipe["steps"][0]["id"]}/photos'
    photo_id = ok(client.post(url, files=photo_file()), 201)['steps'][0]['photos'][0]['id']  # 2
    assert ok(client.patch(f'{url}/{photo_id}', json={}))['revision'] == 2
