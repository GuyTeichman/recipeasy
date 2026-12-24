"""What deleting a recipe takes with it (#340), read before the delete: GET /api/recipes/{id}/deletion.

Each test checks the answer against what the delete then does to the files and the import jobs, over a really migrated
database, with invented recipes made through the API and images drawn with Pillow.
"""

import pytest
from fastapi.testclient import TestClient
from helpers import new_id, post
from images import encode
from PIL import Image

from recipeasy import db
from recipeasy.main import create_app

NOTHING = {'photo': False, 'step_photos': 0, 'imports': [], 'originals': 0, 'originals_kept': 0, 'refusal': None}


@pytest.fixture
def client(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as test_client:
        yield test_client


def deletion(client, recipe_id):
    response = client.get(f'/api/recipes/{recipe_id}/deletion')
    assert response.status_code == 200, response.text
    return response.json()


def files(data_dir):
    """Every stored photo and import original, by its path under the data dir."""
    return sorted(p.relative_to(data_dir).as_posix() for d in ('photos', 'imports') for p in (data_dir / d).glob('*'))


def jobs(data_dir):
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        return conn.execute('SELECT count(*) FROM import_job').fetchone()[0]
    finally:
        conn.close()


def photo_file(color='red'):
    return {'file': ('p.jpg', encode(Image.new('RGB', (64, 48), color), 'JPEG'), 'image/jpeg')}


def test_a_plain_recipe_takes_nothing_with_it(client):
    recipe = post(client, '/api/recipes', {'title': 'Invented oat bake'})
    found = deletion(client, recipe['id'])
    assert found.pop('fingerprint')
    assert found == NOTHING | {'revision': 1}


def test_an_imported_recipe_with_photos_names_them_and_the_delete_takes_just_those(client, data_dir):
    kept = post(client, '/api/recipes', {'title': 'Kept'})
    assert client.put(f'/api/recipes/{kept["id"]}/photo', files=photo_file('blue')).is_success
    others = files(data_dir)
    job = client.post('/api/imports/file', files={'file': ('oat bake.jpg', photo_file()['file'][1], 'image/jpeg')})
    assert job.status_code == 201, job.text
    body = {'title': 'Invented oat bake', 'steps': [{'text': 'Mix.'}, {'text': 'Bake.'}]}
    recipe = post(client, f'/api/imports/{job.json()["id"]}/save', body)
    path = f'/api/recipes/{recipe["id"]}'
    assert client.put(f'{path}/photo', files=photo_file()).is_success
    for step, count in zip(recipe['steps'], (1, 2), strict=True):
        for _ in range(count):
            assert client.post(f'{path}/steps/{step["id"]}/photos', files=photo_file()).status_code == 201
    # Its photo, 1 + 2 step photos and the original: 5 files. Revision: 1, and one more for each of the 4 photos.
    assert len(files(data_dir)) == len(others) + 5
    found = deletion(client, recipe['id'])
    fingerprint = found.pop('fingerprint')
    assert found == {
        'revision': 5,
        'photo': True,
        'step_photos': 3,
        'imports': [{'source_kind': 'file', 'name': 'oat bake.jpg'}],
        'originals': 1,
        'originals_kept': 0,
        'refusal': None,
    }

    assert client.delete(path, params={'expected_fingerprint': fingerprint}).status_code == 204
    assert files(data_dir) == others
    assert jobs(data_dir) == 0
    assert client.get(f'{path}/deletion').status_code == 404


def test_typed_text_has_no_name(client):
    job = post(client, '/api/imports/text', {'text': 'Invented oat bake\n\n200 g oats\n\nBake.'})
    recipe = post(client, f'/api/imports/{job["id"]}/save', {'title': 'Invented oat bake'})
    assert deletion(client, recipe['id'])['imports'] == [{'source_kind': 'text', 'name': None}]


def test_a_recipe_with_a_variant_says_the_refusal_the_delete_gives(client):
    base = post(client, '/api/recipes', {'title': 'Oat bake'})
    path = f'/api/recipes/{base["id"]}'
    variant = post(
        client, f'{path}/variants', {'name': 'Rye bake', 'operations': [{'op': 'set_meta', 'complexity': 2}]}
    )
    refusal = "recipe 'Oat bake' has a variant 'Rye bake'; delete it first"
    assert deletion(client, base['id'])['refusal'] == refusal
    refused = client.delete(path)
    assert (refused.status_code, refused.json()['detail']) == (409, refusal)
    assert client.get(path).json() == base

    assert client.delete(f'{path}/variants/{variant["id"]}').status_code == 204
    assert deletion(client, base['id'])['refusal'] is None


def test_a_recipe_others_use_says_the_refusal_the_delete_gives(client):
    cream = post(client, '/api/recipes', {'title': 'Oat cream'})
    line = {'sub_recipe_id': cream['id'], 'quantity': 1, 'unit': 'x'}
    cake = post(client, '/api/recipes', {'title': 'Oat cake', 'lines': [line]})
    refusal = "recipe 'Oat cream' is a sub-recipe of 'Oat cake'; remove it from that recipe first"
    assert deletion(client, cream['id'])['refusal'] == refusal
    refused = client.delete(f'/api/recipes/{cream["id"]}')
    assert (refused.status_code, refused.json()['detail']) == (409, refusal)
    assert client.delete(f'/api/recipes/{cake["id"]}').status_code == 204

    # A variant that adds it uses it too.
    pie = post(client, '/api/recipes', {'title': 'Oat pie'})
    operation = {'op': 'add_line', 'after_line_id': None, 'line': line | {'id': new_id()}}
    post(client, f'/api/recipes/{pie["id"]}/variants', {'name': 'Creamy', 'operations': [operation]})
    refusal = "recipe 'Oat cream' is used by variant 'Creamy' of 'Oat pie'; remove it from that variant first"
    assert deletion(client, cream['id'])['refusal'] == refusal
    refused = client.delete(f'/api/recipes/{cream["id"]}')
    assert (refused.status_code, refused.json()['detail']) == (409, refusal)


def import_file(client, name='card.jpg', color='green'):
    file = (name, photo_file(color)['file'][1], 'image/jpeg')
    response = client.post('/api/imports/file', files={'file': file})
    assert response.status_code == 201, response.text
    return response.json()


def import_a_variant_and_delete_it(client, recipe_id):
    """What leaves an import with a recipe and no variant: one saved as its variant, the variant then deleted."""
    job = import_file(client)
    body = {'base_recipe_id': recipe_id, 'name': 'Rye bake', 'operations': [{'op': 'set_meta', 'complexity': 2}]}
    response = client.post(f'/api/imports/{job["id"]}/save-as-variant', json=body)
    assert response.is_success, response.text
    [variant] = client.get(f'/api/recipes/{recipe_id}/variants').json()
    assert client.delete(f'/api/recipes/{recipe_id}/variants/{variant["id"]}').status_code == 204


def add_a_photo(client, recipe_id):
    assert client.put(f'/api/recipes/{recipe_id}/photo', files=photo_file()).is_success


@pytest.mark.parametrize('change', [add_a_photo, import_a_variant_and_delete_it])
def test_a_recipe_that_would_take_more_than_was_asked_about_is_not_deleted(client, data_dir, change):
    recipe = post(client, '/api/recipes', {'title': 'Oat bake'})
    path = f'/api/recipes/{recipe["id"]}'
    asked = deletion(client, recipe['id'])
    change(client, recipe['id'])
    kept = files(data_dir)
    assert len(kept) == 1  # the photo, or the variant's import's original

    refused = client.delete(path, params={'expected_fingerprint': asked['fingerprint']})

    assert (refused.status_code, refused.json()['code']) == (409, 'deletion_changed')
    assert client.get(path).status_code == 200
    assert files(data_dir) == kept
    # Asked again, it names what came since, and goes.
    now = deletion(client, recipe['id'])
    assert (now['photo'], len(now['imports'])) in [(True, 0), (False, 1)]
    assert client.delete(path, params={'expected_fingerprint': now['fingerprint']}).status_code == 204
    assert files(data_dir) == []


def test_a_missing_recipe_is_not_found(client):
    assert client.get(f'/api/recipes/{new_id()}/deletion').status_code == 404
