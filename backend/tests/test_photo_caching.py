"""Cache headers on served photos.

A photo's URL carries `?v=<its stored file name>`, and a stored file name is random and never reused (a
replaced photo gets a new one), so the bytes at a URL with the current version never change: the browser may
keep them for a year without asking again. `private`, because with accounts (#47) a photo is served only to a
signed-in reader, so no shared cache may keep it. Any other URL (no version, or an old one after a replace)
is fetched again each time, so it can never pin the wrong photo.
"""

import pytest
from accounts import READER, add_user, https_client, sign_in
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy.main import create_app

IMMUTABLE = 'private, max-age=31536000, immutable'
REVALIDATE = 'private, no-cache'


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'data')) as test_client:
        yield test_client


def jpeg(color='red') -> bytes:
    return encode(Image.new('RGB', (32, 24), color), 'JPEG')


def recipe_with_photo(client, color='red') -> dict:
    recipe = client.post('/api/recipes', json={'title': 'Test quince tart', 'steps': [{'text': 'Bake.'}]}).json()
    return put_photo(client, recipe['id'], color)


def put_photo(client, recipe_id, color) -> dict:
    response = client.put(f'/api/recipes/{recipe_id}/photo', files={'file': ('p.jpg', jpeg(color), 'image/jpeg')})
    assert response.status_code == 200, response.text
    return response.json()


def test_a_recipe_photo_at_its_versioned_url_is_cached_for_a_year_privately(client):
    recipe = recipe_with_photo(client)

    served = client.get(recipe['photo_url'])

    assert served.status_code == 200
    assert served.headers['cache-control'] == IMMUTABLE
    assert served.headers['x-content-type-options'] == 'nosniff'


def test_a_recipe_photo_without_its_version_is_revalidated(client):
    recipe = recipe_with_photo(client)

    served = client.get(f'/api/recipes/{recipe["id"]}/photo')

    assert served.status_code == 200
    assert served.headers['cache-control'] == REVALIDATE


def test_after_a_replace_the_old_url_is_revalidated_and_the_new_one_cached(client):
    first = recipe_with_photo(client, 'red')['photo_url']
    second = put_photo(client, first.split('/')[3], 'blue')['photo_url']
    assert first != second

    old = client.get(first)  # a page still showing the old URL: it gets today's photo, never kept for good
    new = client.get(second)

    assert old.status_code == 200 and old.headers['cache-control'] == REVALIDATE
    assert new.headers['cache-control'] == IMMUTABLE
    assert old.content == new.content


def test_a_step_photo_at_its_versioned_url_is_cached_for_a_year_privately(client):
    recipe = client.post('/api/recipes', json={'title': 'Test meringue', 'steps': [{'text': 'Whisk.'}]}).json()
    step_id = recipe['steps'][0]['id']
    response = client.post(
        f'/api/recipes/{recipe["id"]}/steps/{step_id}/photos', files={'file': ('p.jpg', jpeg(), 'image/jpeg')}
    )
    assert response.status_code == 201, response.text
    url = response.json()['steps'][0]['photos'][0]['url']

    versioned = client.get(url)
    bare = client.get(url.split('?', 1)[0])
    other = client.get(url.split('?', 1)[0] + '?v=' + '0' * 32)

    assert versioned.headers['cache-control'] == IMMUTABLE
    assert bare.headers['cache-control'] == REVALIDATE
    assert other.headers['cache-control'] == REVALIDATE


def test_a_missing_photo_is_not_cached_for_good(client):
    recipe = client.post('/api/recipes', json={'title': 'Test plain tart'}).json()

    served = client.get(f'/api/recipes/{recipe["id"]}/photo?v=' + '0' * 32)

    assert served.status_code == 404
    assert 'immutable' not in served.headers.get('cache-control', '')


def test_an_import_original_is_never_cached_for_good(client):
    job = client.post('/api/imports/text', json={'text': 'Test bars\n\nIngredients\n100 g flour\n'}).json()

    served = client.get(job['original_url'])

    assert served.status_code == 200
    assert 'immutable' not in served.headers.get('cache-control', '')
    assert 'max-age' not in served.headers.get('cache-control', '')


def test_a_photo_still_needs_a_sign_in_once_there_are_accounts(tmp_path):
    data_dir = tmp_path / 'data'
    with TestClient(create_app(data_dir=data_dir)) as open_client:  # no account yet: open, as before #47
        url = recipe_with_photo(open_client)['photo_url']
    add_user(data_dir, *READER, role='reader')
    app = create_app(data_dir=data_dir)

    with https_client(app) as client:
        signed_out = client.get(url)
        sign_in(client, READER)
        signed_in = client.get(url)

    assert signed_out.status_code == 401
    assert 'immutable' not in signed_out.headers.get('cache-control', '')
    assert signed_in.status_code == 200 and signed_in.headers['cache-control'] == IMMUTABLE
