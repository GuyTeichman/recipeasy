"""Recipe photo endpoints: /api/recipes/{id}/photo.

Every test drives a real app over a really migrated database in a temp data dir, builds its state
through the API, and generates its images with Pillow (no real photo is committed).
"""

import io
import os

import pytest
from fastapi.testclient import TestClient
from images import XMP, encode, exif_with_gps
from PIL import ExifTags, Image

from recipeasy import db, photos
from recipeasy.main import create_app


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / 'data'


@pytest.fixture
def client(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as test_client:
        yield test_client


def post_recipe(client, title='Quince tart', **body):
    response = client.post('/api/recipes', json={'title': title, **body})
    assert response.status_code == 201, response.text
    return response.json()


def jpeg(color='red', size=(64, 48), **params) -> bytes:
    return encode(Image.new('RGB', size, color), 'JPEG', **params)


def put_photo(client, recipe_id, data, filename='photo.jpg', content_type='image/jpeg'):
    return client.put(f'/api/recipes/{recipe_id}/photo', files={'file': (filename, data, content_type)})


def stored_files(data_dir) -> list[str]:
    folder = data_dir / 'photos'
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def stored_photo_column(data_dir, recipe_id) -> str | None:
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        return conn.execute('SELECT photo FROM recipe WHERE id = ?', (recipe_id,)).fetchone()['photo']
    finally:
        conn.close()


# ---- upload and serve ----


def test_a_new_recipe_has_no_photo(client):
    recipe = post_recipe(client)
    assert recipe['photo_url'] is None
    assert client.get(f'/api/recipes/{recipe["id"]}/photo').status_code == 404


def test_upload_stores_a_clean_copy_and_serves_it(client, data_dir):
    recipe = post_recipe(client)
    original = jpeg(exif=exif_with_gps(), xmp=XMP)

    response = put_photo(client, recipe['id'], original)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body['id'] == recipe['id'] and body['title'] == 'Quince tart'
    (name,) = stored_files(data_dir)
    stem = name.removesuffix('.jpg')
    assert len(stem) == 32 and int(stem, 16) >= 0  # a random name, not the client's 'photo.jpg'
    assert stored_photo_column(data_dir, recipe['id']) == f'photos/{name}'
    assert body['photo_url'] == f'/api/recipes/{recipe["id"]}/photo?v={stem}'
    assert client.get(f'/api/recipes/{recipe["id"]}').json()['photo_url'] == body['photo_url']
    assert client.get('/api/recipes').json()[0]['photo_url'] == body['photo_url']

    served = client.get(body['photo_url'])

    assert served.status_code == 200
    assert served.headers['content-type'] == 'image/jpeg'
    assert served.headers['x-content-type-options'] == 'nosniff'
    assert served.headers['content-disposition'] == 'inline'
    assert served.content == (data_dir / 'photos' / name).read_bytes()
    with Image.open(io.BytesIO(served.content)) as image:
        assert image.format == 'JPEG' and image.size == (64, 48)
        assert ExifTags.IFD.GPSInfo not in image.getexif()
        assert dict(image.getexif()) == {}
    assert b'Invented Phone' not in served.content and b'invented-xmp' not in served.content


def test_a_png_is_served_as_a_png_whatever_the_client_called_it(client):
    recipe = post_recipe(client)
    png = encode(Image.new('RGB', (10, 10), 'green'), 'PNG')

    url = put_photo(client, recipe['id'], png, filename='cake.jpg', content_type='image/jpeg').json()['photo_url']

    assert client.get(url).headers['content-type'] == 'image/png'


def test_the_upload_field_is_required(client):
    recipe = post_recipe(client)
    assert client.put(f'/api/recipes/{recipe["id"]}/photo').status_code == 422


@pytest.mark.parametrize(
    ('data', 'filename', 'content_type'),
    [
        pytest.param(b'Two eggs, 100 g sugar.\n', 'photo.jpg', 'image/jpeg', id='renamed-txt'),
        pytest.param(
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            'photo.png',
            'image/png',
            id='renamed-svg',
        ),
        pytest.param(
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            'photo.svg',
            'image/svg+xml',
            id='svg',
        ),
    ],
)
def test_a_file_that_is_not_a_jpeg_png_or_webp_is_415_and_stores_nothing(
    client, data_dir, data, filename, content_type
):
    recipe = post_recipe(client)

    response = put_photo(client, recipe['id'], data, filename, content_type)

    assert response.status_code == 415, response.text
    assert 'JPEG, PNG or WebP' in response.json()['detail']
    assert stored_files(data_dir) == []
    assert client.get(f'/api/recipes/{recipe["id"]}').json()['photo_url'] is None


def test_an_oversize_upload_is_413_and_stores_nothing(client, data_dir):
    recipe = post_recipe(client)
    # One byte over 10 MiB, starting like a JPEG so only the size can be the reason.
    data = b'\xff\xd8\xff' + b'\x00' * (10 * 1024 * 1024 - 2)

    response = put_photo(client, recipe['id'], data)

    assert response.status_code == 413
    assert stored_files(data_dir) == []
    assert client.get(f'/api/recipes/{recipe["id"]}').json()['photo_url'] is None


def test_a_body_far_over_the_limit_is_refused_from_its_content_length(client, data_dir):
    recipe = post_recipe(client)
    response = client.put(
        f'/api/recipes/{recipe["id"]}/photo',
        content=b'x' * (12 * 1024 * 1024),
        headers={'content-type': 'multipart/form-data; boundary=b'},
    )
    assert response.status_code == 413
    assert stored_files(data_dir) == []


@pytest.mark.filterwarnings('ignore::PIL.Image.DecompressionBombWarning')  # Pillow's own warning, past 89 MP
def test_a_decompression_bomb_is_413_and_stores_nothing(client, data_dir):
    recipe = post_recipe(client)
    # 10 000 × 10 000 = 100 million pixels, over the 50 million limit, in a few kilobytes of PNG.
    bomb = encode(Image.new('1', (10_000, 10_000)), 'PNG')

    response = put_photo(client, recipe['id'], bomb, 'photo.png', 'image/png')

    assert response.status_code == 413, response.text
    assert 'pixels' in response.json()['detail']
    assert stored_files(data_dir) == []


def test_a_sideways_phone_photo_is_stored_upright(client):
    # Stored 40 × 20, left half red; EXIF orientation 6 (rotate 90° clockwise) → shown 20 × 40, red on top.
    stored = Image.new('RGB', (40, 20), 'blue')
    stored.paste('red', (0, 0, 20, 20))
    recipe = post_recipe(client)

    url = put_photo(client, recipe['id'], encode(stored, 'JPEG', exif=exif_with_gps(orientation=6), quality=95))

    with Image.open(io.BytesIO(client.get(url.json()['photo_url']).content)) as image:
        assert image.size == (20, 40)
        assert image.getpixel((10, 5))[0] > 200  # red on top
        assert image.getpixel((10, 35))[2] > 200  # blue below


def test_upload_to_an_unknown_recipe_is_404_and_stores_nothing(client, data_dir):
    response = put_photo(client, '00000000-0000-4000-8000-000000000000', jpeg())
    assert response.status_code == 404
    assert stored_files(data_dir) == []


def test_an_unknown_recipe_is_404_before_the_file_is_even_examined(client, monkeypatch):
    def must_not_run(data):
        raise AssertionError('the image pipeline ran for a recipe that does not exist')

    monkeypatch.setattr(photos, 'prepare', must_not_run)
    response = put_photo(client, '00000000-0000-4000-8000-000000000000', b'not even an image')
    assert response.status_code == 404


# ---- replace and delete ----


def test_replacing_a_photo_deletes_the_old_file(client, data_dir):
    recipe = post_recipe(client)
    first = put_photo(client, recipe['id'], jpeg('red')).json()['photo_url']
    (old_name,) = stored_files(data_dir)

    second = put_photo(client, recipe['id'], jpeg('blue')).json()['photo_url']

    (new_name,) = stored_files(data_dir)  # exactly one file: the old one is gone
    assert new_name != old_name and first != second
    with Image.open(io.BytesIO(client.get(second).content)) as image:
        red, green, blue = image.getpixel((5, 5))
        assert blue > 200 and red < 60


def test_delete_photo_removes_the_file_and_clears_the_recipe(client, data_dir):
    recipe = post_recipe(client)
    put_photo(client, recipe['id'], jpeg())

    response = client.delete(f'/api/recipes/{recipe["id"]}/photo')

    assert response.status_code == 204
    assert stored_files(data_dir) == []
    assert stored_photo_column(data_dir, recipe['id']) is None
    assert client.get(f'/api/recipes/{recipe["id"]}').json()['photo_url'] is None
    assert client.get(f'/api/recipes/{recipe["id"]}/photo').status_code == 404
    # Deleting again is still 204: the recipe has no photo either way.
    assert client.delete(f'/api/recipes/{recipe["id"]}/photo').status_code == 204


def test_delete_photo_of_an_unknown_recipe_is_404(client):
    assert client.delete('/api/recipes/00000000-0000-4000-8000-000000000000/photo').status_code == 404


def test_get_photo_of_an_unknown_recipe_is_404(client):
    assert client.get('/api/recipes/00000000-0000-4000-8000-000000000000/photo').status_code == 404


def test_deleting_a_recipe_deletes_its_photo_file(client, data_dir):
    keep = post_recipe(client, 'Kept tart')
    gone = post_recipe(client, 'Gone tart')
    put_photo(client, keep['id'], jpeg('red'))
    (kept_name,) = stored_files(data_dir)
    put_photo(client, gone['id'], jpeg('blue'))

    assert client.delete(f'/api/recipes/{gone["id"]}').status_code == 204

    assert stored_files(data_dir) == [kept_name]  # only the deleted recipe's photo went


def test_a_refused_recipe_delete_keeps_the_photo(client, data_dir):
    base = post_recipe(client, 'Pound cake')
    post_recipe(client, 'Layer cake', lines=[{'sub_recipe_id': base['id'], 'quantity': 2, 'unit': 'x'}])
    put_photo(client, base['id'], jpeg())
    (name,) = stored_files(data_dir)

    assert client.delete(f'/api/recipes/{base["id"]}').status_code == 409

    assert stored_files(data_dir) == [name]
    assert client.get(f'/api/recipes/{base["id"]}/photo').status_code == 200


def test_editing_a_recipe_keeps_its_photo(client):
    recipe = post_recipe(client)
    url = put_photo(client, recipe['id'], jpeg()).json()['photo_url']
    stored = client.get(f'/api/recipes/{recipe["id"]}').json()
    body = {
        key: stored[key]
        for key in (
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
    } | {'title': 'Renamed tart', 'lines': [], 'steps': [], 'tags': []}

    edited = client.put(f'/api/recipes/{recipe["id"]}', json=body)

    assert edited.status_code == 200, edited.text
    assert edited.json()['photo_url'] == url
    assert client.get(url).status_code == 200


# ---- failure leaves no orphan ----


def refuse_photo_writes(data_dir):
    """Make every write to recipe.photo fail inside SQLite, as a full disk or a lock would."""
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        conn.execute(
            "CREATE TRIGGER refuse_photo BEFORE UPDATE OF photo ON recipe BEGIN SELECT RAISE(ABORT, 'disk full'); END"
        )
    finally:
        conn.close()


def test_a_failed_database_write_leaves_no_orphan_file(data_dir):
    with TestClient(create_app(data_dir=data_dir), raise_server_exceptions=False) as client:
        recipe = post_recipe(client)
        refuse_photo_writes(data_dir)

        response = put_photo(client, recipe['id'], jpeg())

        assert response.status_code == 500
        assert stored_files(data_dir) == []
        assert stored_photo_column(data_dir, recipe['id']) is None


def test_a_failed_replace_keeps_the_old_photo(data_dir):
    with TestClient(create_app(data_dir=data_dir), raise_server_exceptions=False) as client:
        recipe = post_recipe(client)
        url = put_photo(client, recipe['id'], jpeg('red')).json()['photo_url']
        (old_name,) = stored_files(data_dir)
        refuse_photo_writes(data_dir)

        assert put_photo(client, recipe['id'], jpeg('blue')).status_code == 500

        assert stored_files(data_dir) == [old_name]  # the new file is gone, the old one kept
        assert stored_photo_column(data_dir, recipe['id']) == f'photos/{old_name}'
        assert client.get(url).status_code == 200


def test_a_failed_photo_delete_keeps_the_file(data_dir):
    with TestClient(create_app(data_dir=data_dir), raise_server_exceptions=False) as client:
        recipe = post_recipe(client)
        put_photo(client, recipe['id'], jpeg())
        (name,) = stored_files(data_dir)
        refuse_photo_writes(data_dir)

        assert client.delete(f'/api/recipes/{recipe["id"]}/photo').status_code == 500

        assert stored_files(data_dir) == [name]


# ---- never serve another file ----


def test_a_tampered_photo_path_is_never_served(client, data_dir):
    recipe = post_recipe(client)
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        conn.execute('UPDATE recipe SET photo = ? WHERE id = ?', ('recipeasy.db', recipe['id']))
    finally:
        conn.close()

    response = client.get(f'/api/recipes/{recipe["id"]}/photo')

    assert response.status_code == 404
    assert b'SQLite' not in response.content


def test_a_missing_file_is_404(client, data_dir):
    recipe = post_recipe(client)
    put_photo(client, recipe['id'], jpeg())
    (name,) = stored_files(data_dir)
    (data_dir / 'photos' / name).unlink()

    assert client.get(f'/api/recipes/{recipe["id"]}/photo').status_code == 404


def test_the_photo_endpoints_are_documented(client):
    schema = client.get('/openapi.json').json()
    path = schema['paths']['/api/recipes/{recipe_id}/photo']
    assert set(path) == {'get', 'put', 'delete'}
    assert path['put']['operationId'] == 'put_recipe_photo'
    assert {'200', '404', '413', '415', '422'} <= set(path['put']['responses'])
    assert 'multipart/form-data' in path['put']['requestBody']['content']
    assert set(path['get']['responses']['200']['content']) == {'image/jpeg', 'image/png', 'image/webp'}
    assert '404' in path['get']['responses'] and '404' in path['delete']['responses']


# ---- start-up sweep ----


def test_start_up_removes_orphaned_photo_files_and_keeps_the_rest(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as client:
        recipe = post_recipe(client)
        put_photo(client, recipe['id'], jpeg())
    (kept,) = stored_files(data_dir)
    folder = data_dir / 'photos'
    orphan = folder / 'abcdefabcdefabcdefabcdefabcdefab.jpg'  # as a crash before the commit would leave
    temp = folder / '.tmp-k2j4h5_9.part'  # as a crash mid-write would leave
    stranger = folder / 'readme.txt'
    for path in (orphan, temp, stranger):
        path.write_bytes(b'x')
    for path in (folder / kept, orphan, temp, stranger):
        stat = path.stat()
        os.utime(path, (stat.st_atime - 7200, stat.st_mtime - 7200))  # two hours old

    with TestClient(create_app(data_dir=data_dir)) as client:
        assert client.get(f'/api/recipes/{recipe["id"]}/photo').status_code == 200

    assert stored_files(data_dir) == sorted([kept, 'readme.txt'])


def test_recipe_view_gives_the_photo_url_not_the_stored_path(client):
    recipe = post_recipe(client)
    url = put_photo(client, recipe['id'], jpeg()).json()['photo_url']
    view = client.get(f'/api/recipes/{recipe["id"]}/view').json()
    assert view['photo_url'] == url
    assert 'photo' not in view
