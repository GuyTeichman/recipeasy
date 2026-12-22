"""A variant's own photo (#176): /api/recipes/{id}/variants/{variant_id}/photo, its view, and who owns the file.

Every test drives a real app over a really migrated database in a temp data dir, builds its state through the API
(base, its photo, a variant, the variant's photo), and generates its images with Pillow. Invented recipes only.
"""

import io
import json
import os
import sqlite3

import pytest
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy import db, photos
from recipeasy.main import create_app
from recipeasy.repositories import recipe_photos as photos_repo

IMMUTABLE = 'private, max-age=31536000, immutable'
REVALIDATE = 'private, no-cache'
UNKNOWN = '00000000-0000-4000-8000-000000000000'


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


def jpeg(color='red') -> bytes:
    return encode(Image.new('RGB', (64, 48), color), 'JPEG')


@pytest.fixture
def base(client):
    return ok(client.post('/api/recipes', json={'title': 'Test lemon tart', 'steps': [{'text': 'Bake.'}]}), 201)


@pytest.fixture
def variant(client, base):
    return ok(client.post(f'/api/recipes/{base["id"]}/variants', json={'name': 'Lime'}), 201)


def path(base, variant) -> str:
    return f'/api/recipes/{base["id"]}/variants/{variant["id"]}'


def put_photo(client, base, variant, data, content_type='image/jpeg'):
    return client.put(f'{path(base, variant)}/photo', files={'file': ('photo.jpg', data, content_type)})


def put_base_photo(client, base, color='blue') -> str:
    return ok(client.put(f'/api/recipes/{base["id"]}/photo', files={'file': ('b.jpg', jpeg(color), 'image/jpeg')}))[
        'photo_url'
    ]


def stored_files(data_dir) -> list[str]:
    folder = data_dir / 'photos'
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def column(data_dir, variant_id, name='photo'):
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        return conn.execute(f'SELECT {name} FROM variant WHERE id = ?', (variant_id,)).fetchone()[0]
    finally:
        conn.close()


def colour_of(content: bytes) -> tuple[int, int, int]:
    with Image.open(io.BytesIO(content)) as image:
        return image.convert('RGB').getpixel((5, 5))


# ---- upload and serve ----


def test_a_new_variant_has_no_photo_and_shows_its_bases(client, base, variant):
    base_url = put_base_photo(client, base)

    assert variant['photo_url'] is None
    assert client.get(f'{path(base, variant)}/photo').status_code == 404  # never falls back to the base's
    view = ok(client.get(f'{path(base, variant)}/view'))
    assert (view['photo_url'], view['photo_is_base']) == (base_url, True)
    (listed,) = ok(client.get(f'/api/recipes/{base["id"]}/variants'))
    assert listed['photo_url'] is None


def test_with_no_photo_anywhere_the_view_has_none(client, base, variant):
    view = ok(client.get(f'{path(base, variant)}/view'))
    assert (view['photo_url'], view['photo_is_base']) == (None, False)


def test_an_upload_is_stored_under_a_new_name_and_shown_in_place_of_the_bases(client, data_dir, base, variant):
    put_base_photo(client, base, 'blue')
    (base_name,) = stored_files(data_dir)

    body = ok(put_photo(client, base, variant, jpeg('red')))

    (name,) = [n for n in stored_files(data_dir) if n != base_name]
    stem = name.removesuffix('.jpg')
    assert len(stem) == 32 and int(stem, 16) >= 0  # the server's name, not 'photo.jpg'
    url = f'{path(base, variant)}/photo?v={stem}'
    assert body == {'id': variant['id'], 'photo_url': url}
    assert column(data_dir, variant['id']) == f'photos/{name}'
    red, green, blue = colour_of(ok_bytes(client, url))
    assert red > 200 and blue < 60
    view = ok(client.get(f'{path(base, variant)}/view'))
    assert (view['photo_url'], view['photo_is_base']) == (url, False)
    assert ok(client.get(path(base, variant)))['photo_url'] == url
    assert ok(client.get(f'/api/recipes/{base["id"]}/variants'))[0]['photo_url'] == url
    # The base keeps its own.
    assert ok(client.get(f'/api/recipes/{base["id"]}/view'))['photo_url'].endswith(f'?v={base_name[:-4]}')


def ok_bytes(client, url) -> bytes:
    response = client.get(url)
    assert response.status_code == 200, response.text
    return response.content


def test_a_variant_photo_does_not_change_the_bases_revision(client, base, variant):
    before = ok(client.get(f'/api/recipes/{base["id"]}'))['revision']
    ok(put_photo(client, base, variant, jpeg()))
    assert ok(client.get(f'/api/recipes/{base["id"]}'))['revision'] == before


def test_a_replaced_photo_gets_a_new_name_and_the_old_file_goes(client, data_dir, base, variant):
    first = ok(put_photo(client, base, variant, jpeg('red')))['photo_url']
    (old_name,) = stored_files(data_dir)

    second = ok(put_photo(client, base, variant, jpeg('blue')))['photo_url']

    (new_name,) = stored_files(data_dir)
    assert new_name != old_name and first != second
    assert second.endswith(f'?v={new_name.removesuffix(".jpg")}')
    red, green, blue = colour_of(ok_bytes(client, second))
    assert blue > 200 and red < 60


def test_cache_headers_match_a_recipe_photos(client, base, variant):
    first = ok(put_photo(client, base, variant, jpeg('red')))['photo_url']
    second = ok(put_photo(client, base, variant, jpeg('blue')))['photo_url']

    current, old, bare = client.get(second), client.get(first), client.get(second.split('?', 1)[0])

    assert current.headers['cache-control'] == IMMUTABLE
    assert old.headers['cache-control'] == REVALIDATE and old.content == current.content
    assert bare.headers['cache-control'] == REVALIDATE
    assert current.headers['x-content-type-options'] == 'nosniff'
    assert current.headers['content-disposition'] == 'inline'
    assert current.headers['content-type'] == 'image/jpeg'


def test_a_missing_variant_photo_is_not_cached_for_good(client, base, variant):
    served = client.get(f'{path(base, variant)}/photo?v=' + '0' * 32)
    assert served.status_code == 404
    assert 'immutable' not in served.headers.get('cache-control', '')


def test_editing_the_variant_keeps_its_photo(client, base, variant):
    url = ok(put_photo(client, base, variant, jpeg()))['photo_url']

    edited = ok(client.put(path(base, variant), json={'name': 'Key lime', 'operations': []}))

    assert edited['photo_url'] == url
    assert client.get(url).status_code == 200


# ---- refused uploads ----


def test_a_gif_is_415_and_stores_nothing(client, data_dir, base, variant):
    gif = encode(Image.new('RGB', (8, 8), 'red'), 'GIF')
    assert put_photo(client, base, variant, gif, 'image/gif').status_code == 415
    assert stored_files(data_dir) == []


def test_an_oversize_upload_is_413_and_stores_nothing(client, data_dir, base, variant):
    big = b'\xff\xd8\xff' + b'\0' * (12 * 1024 * 1024)
    assert put_photo(client, base, variant, big).status_code == 413
    assert stored_files(data_dir) == []
    assert column(data_dir, variant['id']) is None


def test_an_unknown_variant_or_another_recipes_is_404_before_the_file_is_examined(
    client, data_dir, base, variant, monkeypatch
):
    other = ok(client.post('/api/recipes', json={'title': 'Test other tart'}), 201)

    def must_not_run(data, **kwargs):
        raise AssertionError('the image pipeline ran for a variant that does not exist')

    monkeypatch.setattr(photos, 'prepare', must_not_run)
    assert put_photo(client, base, {'id': UNKNOWN}, b'not an image').status_code == 404
    assert put_photo(client, other, variant, b'not an image').status_code == 404
    assert client.get(f'/api/recipes/{other["id"]}/variants/{variant["id"]}/photo').status_code == 404
    assert client.delete(f'/api/recipes/{other["id"]}/variants/{variant["id"]}/photo').status_code == 404
    assert client.delete(f'/api/recipes/{base["id"]}/variants/{UNKNOWN}/photo').status_code == 404
    assert stored_files(data_dir) == []


def refuse_variant_photo_writes(data_dir):
    """Make every write to variant.photo fail inside SQLite, as a full disk or a lock would."""
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        conn.execute(
            "CREATE TRIGGER refuse_photo BEFORE UPDATE OF photo ON variant BEGIN SELECT RAISE(ABORT, 'disk full'); END"
        )
    finally:
        conn.close()


def test_a_failed_write_leaves_no_new_file_and_keeps_the_old_photo(data_dir):
    with TestClient(create_app(data_dir=data_dir), raise_server_exceptions=False) as client:
        base = ok(client.post('/api/recipes', json={'title': 'Test lemon tart'}), 201)
        variant = ok(client.post(f'/api/recipes/{base["id"]}/variants', json={'name': 'Lime'}), 201)
        url = ok(put_photo(client, base, variant, jpeg('red')))['photo_url']
        (old_name,) = stored_files(data_dir)
        refuse_variant_photo_writes(data_dir)

        assert put_photo(client, base, variant, jpeg('blue')).status_code == 500
        assert client.delete(f'{path(base, variant)}/photo').status_code == 500

        assert stored_files(data_dir) == [old_name]  # the new file gone, the old one kept
        assert column(data_dir, variant['id']) == f'photos/{old_name}'
        assert client.get(url).status_code == 200


# ---- delete ----


def test_deleting_the_photo_removes_the_file_and_shows_the_bases_again(client, data_dir, base, variant):
    base_url = put_base_photo(client, base)
    (base_name,) = stored_files(data_dir)
    ok(put_photo(client, base, variant, jpeg()))

    assert client.delete(f'{path(base, variant)}/photo').status_code == 204

    assert stored_files(data_dir) == [base_name]
    assert column(data_dir, variant['id']) is None
    view = ok(client.get(f'{path(base, variant)}/view'))
    assert (view['photo_url'], view['photo_is_base']) == (base_url, True)
    assert client.delete(f'{path(base, variant)}/photo').status_code == 204  # none left: still 204


def test_deleting_the_variant_deletes_its_photo_file(client, data_dir, base, variant):
    put_base_photo(client, base)
    (base_name,) = stored_files(data_dir)
    kept = ok(client.post(f'/api/recipes/{base["id"]}/variants', json={'name': 'Orange'}), 201)
    ok(put_photo(client, base, kept, jpeg('green')))
    kept_name = column(data_dir, kept['id']).removeprefix('photos/')
    ok(put_photo(client, base, variant, jpeg('red')))

    assert client.delete(path(base, variant)).status_code == 204

    assert stored_files(data_dir) == sorted([base_name, kept_name])


def test_a_refused_variant_delete_keeps_its_photo(client, data_dir, base, variant):
    ok(
        client.post(
            '/api/recipes',
            json={
                'title': 'Test tart tray',
                'lines': [
                    {'sub_recipe_id': base['id'], 'sub_recipe_variant_id': variant['id'], 'quantity': 2, 'unit': 'x'}
                ],
            },
        ),
        201,
    )
    url = ok(put_photo(client, base, variant, jpeg()))['photo_url']
    (name,) = stored_files(data_dir)

    assert client.delete(path(base, variant)).status_code == 409

    assert stored_files(data_dir) == [name]
    assert client.get(url).status_code == 200


# ---- a variant this Recipeasy cannot read ----


def store_future_patch(data_dir, variant_id):
    """What a newer Recipeasy might have written: format version 99, with an op this one does not know."""
    conn = sqlite3.connect(data_dir / db.DATABASE_FILENAME)
    try:
        with conn:
            conn.execute(
                'UPDATE variant SET format_version = 99, operations = ? WHERE id = ?',
                (json.dumps([{'op': 'from_the_future', 'n': 1}]), variant_id),
            )
    finally:
        conn.close()


def test_an_unreadable_variant_can_set_and_remove_its_photo_without_touching_its_patch(client, data_dir, base, variant):
    store_future_patch(data_dir, variant['id'])
    operations = column(data_dir, variant['id'], 'operations')

    body = ok(put_photo(client, base, variant, jpeg()))
    (name,) = stored_files(data_dir)

    assert body == {'id': variant['id'], 'photo_url': f'{path(base, variant)}/photo?v={name[:-4]}'}
    assert client.get(body['photo_url']).status_code == 200
    (listed,) = ok(client.get(f'/api/recipes/{base["id"]}/variants'))
    assert (listed['status'], listed['photo_url']) == ('unreadable', body['photo_url'])
    assert column(data_dir, variant['id'], 'operations') == operations
    assert column(data_dir, variant['id'], 'format_version') == 99

    assert client.delete(f'{path(base, variant)}/photo').status_code == 204
    assert stored_files(data_dir) == []
    assert column(data_dir, variant['id'], 'operations') == operations
    assert column(data_dir, variant['id'], 'format_version') == 99


def test_deleting_an_unreadable_variant_deletes_its_photo(client, data_dir, base, variant):
    ok(put_photo(client, base, variant, jpeg()))
    store_future_patch(data_dir, variant['id'])

    assert client.delete(path(base, variant)).status_code == 204

    assert stored_files(data_dir) == []


# ---- the files the app keeps ----


def test_photo_paths_holds_recipe_step_and_variant_photos(client, data_dir, base, variant):
    put_base_photo(client, base)
    step_id = base['steps'][0]['id']
    ok(
        client.post(
            f'/api/recipes/{base["id"]}/steps/{step_id}/photos', files={'file': ('s.jpg', jpeg('green'), 'image/jpeg')}
        ),
        201,
    )
    ok(put_photo(client, base, variant, jpeg('red')))

    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        paths = photos_repo.photo_paths(conn)
    finally:
        conn.close()

    # One recipe photo, one step photo, one variant photo: every file in the folder.
    assert len(paths) == 3
    assert paths == {f'photos/{name}' for name in stored_files(data_dir)}
    assert column(data_dir, variant['id']) in paths


def test_start_up_keeps_a_variant_photo_older_than_the_grace_period(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as client:
        base = ok(client.post('/api/recipes', json={'title': 'Test lemon tart'}), 201)
        variant = ok(client.post(f'/api/recipes/{base["id"]}/variants', json={'name': 'Lime'}), 201)
        url = ok(put_photo(client, base, variant, jpeg()))['photo_url']
    (kept,) = stored_files(data_dir)
    orphan = data_dir / 'photos' / 'abcdefabcdefabcdefabcdefabcdefab.jpg'
    orphan.write_bytes(b'x')
    for file in (data_dir / 'photos' / kept, orphan):
        stat = file.stat()
        os.utime(file, (stat.st_atime - 7200, stat.st_mtime - 7200))  # two hours old: past the sweep's hour

    with TestClient(create_app(data_dir=data_dir)) as client:
        assert client.get(url).status_code == 200

    assert stored_files(data_dir) == [kept]  # the orphan swept, the variant's photo kept


# ---- documented ----


def test_the_variant_photo_endpoints_are_documented(client):
    schema = client.get('/openapi.json').json()
    item = schema['paths']['/api/recipes/{recipe_id}/variants/{variant_id}/photo']
    assert {method: item[method]['operationId'] for method in item} == {
        'get': 'get_variant_photo',
        'put': 'put_variant_photo',
        'delete': 'delete_variant_photo',
    }
    assert {'200', '404', '413', '415', '422'} <= set(item['put']['responses'])
    assert 'multipart/form-data' in item['put']['requestBody']['content']
    assert set(item['get']['responses']['200']['content']) == {'image/jpeg', 'image/png', 'image/webp'}
