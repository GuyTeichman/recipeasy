"""The list of every photo the offline copy would keep (#412): GET /api/photos.

Every test drives a real app over a really migrated database in a temp data dir, builds its state through the API
(recipes, their photos, a variant's photo, step photos), and generates its images with Pillow. A listed size is
checked against the bytes the photo's own URL serves, never against the code's own `stat`. Invented recipes only.
"""

import pytest
from accounts import READER, add_user, https_client, sign_in
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy import db
from recipeasy.main import create_app


@pytest.fixture
def client(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as test_client:
        yield test_client


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def jpeg(color='red', size=(64, 48)) -> bytes:
    return encode(Image.new('RGB', size, color), 'JPEG')


def new_recipe(client, title, steps=('Whisk.',)) -> dict:
    return ok(client.post('/api/recipes', json={'title': title, 'steps': [{'text': t} for t in steps]}), 201)


def put_photo(client, recipe, color='red') -> dict:
    files = {'file': ('dish.jpg', jpeg(color), 'image/jpeg')}
    return ok(client.put(f'/api/recipes/{recipe["id"]}/photo', files=files))


def add_step_photo(client, recipe, step_index=0, color='green') -> dict:
    step_id = recipe['steps'][step_index]['id']
    files = {'file': ('step.jpg', jpeg(color), 'image/jpeg')}
    return ok(client.post(f'/api/recipes/{recipe["id"]}/steps/{step_id}/photos', files=files), 201)


def served_size(client, url) -> int:
    """How many bytes the photo's own URL serves: what the listed size must say."""
    response = client.get(url)
    assert response.status_code == 200, response.text
    return len(response.content)


def listed(client) -> dict:
    return ok(client.get('/api/photos'))


def put_variant_photo(client, recipe, variant, color='green') -> None:
    files = {'file': ('variant.jpg', jpeg(color), 'image/jpeg')}
    ok(client.put(f'/api/recipes/{recipe["id"]}/variants/{variant["id"]}/photo', files=files))


def stamp(data_dir, table, row_id, updated_at) -> None:
    """Set a row's change time outright, so an order the test checks never hangs on two writes' milliseconds."""
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        conn.execute(f'UPDATE {table} SET updated_at = ? WHERE id = ?', (updated_at, row_id))
        conn.commit()
    finally:
        conn.close()


def test_an_empty_library_lists_no_photos(client):
    new_recipe(client, 'Test plain scones')  # a recipe without a photo adds nothing

    assert listed(client) == {'photos': [], 'total_bytes': 0}


def test_it_lists_dish_variant_and_step_photos_with_their_sizes(client, data_dir):
    recipe = new_recipe(client, 'Test lemon tart', steps=('Blind bake the case.', 'Fill and bake.'))
    put_photo(client, recipe, 'yellow')
    variant = ok(client.post(f'/api/recipes/{recipe["id"]}/variants', json={'name': 'Lime'}), 201)
    put_variant_photo(client, recipe, variant, 'green')
    add_step_photo(client, recipe, 0, 'white')
    add_step_photo(client, recipe, 1, 'orange')
    add_step_photo(client, recipe, 1, 'brown')
    stamp(data_dir, 'recipe', recipe['id'], '2026-03-01T10:00:00.000Z')
    stamp(data_dir, 'variant', variant['id'], '2026-03-02T10:00:00.000Z')
    # What the recipe page and the variant's page link, after every change.
    shown = ok(client.get(f'/api/recipes/{recipe["id"]}/view'))
    dish_url = shown['photo_url']
    step_urls = [photo['url'] for step in shown['steps'] for photo in step['photos']]
    assert len(step_urls) == 3
    variant_url = ok(client.get(f'/api/recipes/{recipe["id"]}/variants/{variant["id"]}/view'))['photo_url']
    assert variant_url != dish_url  # the variant's own, not its base's

    body = listed(client)

    # The recipe's dish photo, its variant's own photo, then the steps' photos in step and photo order: each at the
    # very URL the views link (so an offline cache keyed by URL matches), with the size that URL serves.
    expected = [
        {'url': dish_url, 'kind': 'dish'},
        {'url': variant_url, 'kind': 'dish'},
        *({'url': url, 'kind': 'step'} for url in step_urls),
    ]
    for entry in expected:
        entry |= {
            'bytes': served_size(client, entry['url']),
            'recipe_id': recipe['id'],
            'recipe_updated_at': '2026-03-02T10:00:00.000Z',  # the variant changed after the recipe
        }
    assert body['photos'] == expected
    assert body['total_bytes'] == sum(entry['bytes'] for entry in expected)
    assert all(entry['bytes'] > 0 for entry in expected)


def test_a_replaced_photo_lists_only_the_new_one(client):
    recipe = new_recipe(client, 'Test quince tart')
    old_url = put_photo(client, recipe, 'red')['photo_url']
    new_url = put_photo(client, recipe, 'blue')['photo_url']
    assert old_url != new_url  # a new stored name, so a new version in the URL

    body = listed(client)

    assert [entry['url'] for entry in body['photos']] == [new_url]
    assert body['total_bytes'] == served_size(client, new_url)


def test_removed_photos_and_a_deleted_recipe_drop_out(client):
    kept = new_recipe(client, 'Test kept brioche')
    kept_url = put_photo(client, kept)['photo_url']
    gone = new_recipe(client, 'Test deleted flan')
    put_photo(client, gone)
    add_step_photo(client, gone)
    step = new_recipe(client, 'Test pear galette')
    step_photo = add_step_photo(client, step)['steps'][0]['photos'][0]
    dish = new_recipe(client, 'Test fig roll')
    put_photo(client, dish)
    assert len(listed(client)['photos']) == 5

    ok(client.delete(f'/api/recipes/{gone["id"]}'), 204)
    ok(client.delete(f'/api/recipes/{step["id"]}/steps/{step["steps"][0]["id"]}/photos/{step_photo["id"]}'), 204)
    ok(client.delete(f'/api/recipes/{dish["id"]}/photo'), 204)

    assert [entry['url'] for entry in listed(client)['photos']] == [kept_url]


def test_a_photo_whose_file_is_gone_is_left_out(client, data_dir):
    recipe = new_recipe(client, 'Test apricot slice')
    put_photo(client, recipe)
    step_url = add_step_photo(client, recipe)['steps'][0]['photos'][0]['url']
    # The dish photo's file disappears behind the app's back (Settings reports such files; this list just skips it).
    (dish_file,) = [p for p in (data_dir / 'photos').iterdir() if p.stem in listed(client)['photos'][0]['url']]
    dish_file.unlink()

    body = listed(client)

    assert body['photos'] == [
        {
            'url': step_url,
            'kind': 'step',
            'bytes': served_size(client, step_url),
            'recipe_id': recipe['id'],
            'recipe_updated_at': ok(client.get(f'/api/recipes/{recipe["id"]}'))['updated_at'],
        }
    ]
    assert body['total_bytes'] == body['photos'][0]['bytes']


def test_the_recipe_changed_last_comes_first(client, data_dir):
    older = new_recipe(client, 'Test almond cake')
    older_url = put_photo(client, older)['photo_url']
    newer = new_recipe(client, 'Test walnut cake')
    newer_url = put_photo(client, newer)['photo_url']
    stamp(data_dir, 'recipe', older['id'], '2026-05-01T08:00:00.000Z')
    stamp(data_dir, 'recipe', newer['id'], '2026-05-01T08:00:00.001Z')  # one millisecond later is later

    assert [entry['url'] for entry in listed(client)['photos']] == [newer_url, older_url]


def test_a_variant_changed_last_brings_its_recipe_first(client, data_dir):
    # A variant's photo stamps only the variant, so the recipe's own time alone would leave it behind.
    tart = new_recipe(client, 'Test plum tart')
    tart_url = put_photo(client, tart)['photo_url']
    variant = ok(client.post(f'/api/recipes/{tart["id"]}/variants', json={'name': 'Damson'}), 201)
    put_variant_photo(client, tart, variant)
    variant_url = ok(client.get(f'/api/recipes/{tart["id"]}/variants/{variant["id"]}/view'))['photo_url']
    loaf = new_recipe(client, 'Test banana loaf')
    loaf_url = put_photo(client, loaf)['photo_url']
    stamp(data_dir, 'recipe', tart['id'], '2026-06-01T09:00:00.000Z')
    stamp(data_dir, 'recipe', loaf['id'], '2026-06-02T09:00:00.000Z')
    stamp(data_dir, 'variant', variant['id'], '2026-06-03T09:00:00.000Z')

    photos = listed(client)['photos']

    # The tart's group, carrying its variant's time, then the loaf.
    assert [(p['url'], p['recipe_updated_at']) for p in photos] == [
        (tart_url, '2026-06-03T09:00:00.000Z'),
        (variant_url, '2026-06-03T09:00:00.000Z'),
        (loaf_url, '2026-06-02T09:00:00.000Z'),
    ]


def test_an_unchanged_list_answers_304_to_its_etag(client):
    recipe = new_recipe(client, 'Test cherry clafoutis')
    put_photo(client, recipe)
    first = client.get('/api/photos')
    etag = first.headers['etag']
    # Asked again each time (no-cache), never kept by a shared cache (private): it is the library's own list.
    assert first.headers['cache-control'] == 'private, no-cache'
    assert etag.startswith('"') and etag.endswith('"')

    same = client.get('/api/photos', headers={'If-None-Match': etag})

    assert same.status_code == 304
    assert same.content == b''
    assert same.headers['etag'] == etag

    add_step_photo(client, recipe)
    changed = client.get('/api/photos', headers={'If-None-Match': etag})

    assert changed.status_code == 200
    assert len(changed.json()['photos']) == 2
    assert changed.headers['etag'] != etag


def test_a_reader_may_list_the_photos_and_nobody_signed_out_may(tmp_path):
    data_dir = tmp_path / 'data'
    with TestClient(create_app(data_dir=data_dir)) as open_client:  # no account yet: open, as before #47
        url = put_photo(open_client, new_recipe(open_client, 'Test plum cake'))['photo_url']
    add_user(data_dir, *READER, role='reader')

    with https_client(create_app(data_dir=data_dir)) as client:
        signed_out = client.get('/api/photos')
        sign_in(client, READER)
        signed_in = client.get('/api/photos')

    assert signed_out.status_code == 401
    assert signed_in.status_code == 200
    assert [entry['url'] for entry in signed_in.json()['photos']] == [url]
