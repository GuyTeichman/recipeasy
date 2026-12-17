"""Step photo endpoints (#95): /api/recipes/{id}/steps/{step_id}/photos.

Every test drives a real app over a really migrated database in a temp data dir, builds its state
through the API, and generates its images with Pillow (no real photo is committed). The image checks
themselves (sniffing, size limits, metadata) are the recipe photo's pipeline, tested in
test_photos.py and test_recipe_photo_api.py; here each is checked once, to show the same pipeline runs.
"""

import io
import os

import pytest
from fastapi.testclient import TestClient
from images import XMP, encode, exif_with_gps
from PIL import Image

from recipeasy import db, photos
from recipeasy.main import create_app

UNKNOWN = '00000000-0000-4000-8000-000000000000'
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


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / 'data'


@pytest.fixture
def client(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as test_client:
        yield test_client


def post_recipe(client, title='Meringue', steps=('Whisk the whites.', 'Add the sugar.')):
    response = client.post('/api/recipes', json={'title': title, 'steps': [{'text': text} for text in steps]})
    assert response.status_code == 201, response.text
    return response.json()


def jpeg(color='red', size=(64, 48), **params) -> bytes:
    return encode(Image.new('RGB', size, color), 'JPEG', **params)


def photos_url(recipe, step_index=0):
    return f'/api/recipes/{recipe["id"]}/steps/{recipe["steps"][step_index]["id"]}/photos'


def upload(client, recipe, data=None, step_index=0, caption=None, filename='photo.jpg', content_type='image/jpeg'):
    form = {'caption': caption} if caption is not None else None
    return client.post(
        photos_url(recipe, step_index),
        files={'file': (filename, data if data is not None else jpeg(), content_type)},
        data=form,
    )


def uploaded(client, recipe, step_index=0, **params) -> dict:
    """Upload a photo and return the step as the response shows it."""
    response = upload(client, recipe, step_index=step_index, **params)
    assert response.status_code == 201, response.text
    return response.json()['steps'][step_index]


def stored_files(data_dir) -> list[str]:
    folder = data_dir / 'photos'
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def step_photo_rows(data_dir) -> list[tuple]:
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        return [tuple(row) for row in conn.execute('SELECT path, caption, position FROM step_photo ORDER BY position')]
    finally:
        conn.close()


def replace_body(recipe, steps):
    """A PUT body that keeps the recipe as it is, with these steps."""
    return {key: recipe[key] for key in EDITABLE} | {'lines': [], 'steps': steps, 'tags': []}


def kept_step(step):
    return {
        'id': step['id'],
        'text': step['text'],
        'duration_s': step['duration_s'],
        'temperature': step['temperature'],
        'temperature_unit': step['temperature_unit'],
        'input_lines': [],
        'input_steps': [],
        'portions': [],
    }


# ---- upload and serve ----


def test_a_new_step_has_no_photos(client):
    recipe = post_recipe(client)
    assert [step['photos'] for step in recipe['steps']] == [[], []]


def test_upload_stores_a_clean_copy_and_serves_it(client, data_dir):
    recipe = post_recipe(client)

    response = upload(client, recipe, jpeg(exif=exif_with_gps(), xmp=XMP), caption='Soft peaks')

    assert response.status_code == 201, response.text
    body = response.json()
    assert body['id'] == recipe['id']
    (name,) = stored_files(data_dir)
    stem = name.removesuffix('.jpg')
    assert len(stem) == 32 and int(stem, 16) >= 0  # named by the server, not 'photo.jpg'
    (photo,) = body['steps'][0]['photos']
    step_id = recipe['steps'][0]['id']
    assert photo == {
        'id': photo['id'],
        'url': f'/api/recipes/{recipe["id"]}/steps/{step_id}/photos/{photo["id"]}?v={stem}',
        'caption': 'Soft peaks',
    }
    assert len(photo['id']) == 36 and photo['id'] == photo['id'].lower()
    assert body['steps'][1]['photos'] == []
    assert step_photo_rows(data_dir) == [(f'photos/{name}', 'Soft peaks', 0)]
    assert client.get(f'/api/recipes/{recipe["id"]}').json()['steps'][0]['photos'] == [photo]

    served = client.get(photo['url'])

    assert served.status_code == 200
    assert served.headers['content-type'] == 'image/jpeg'
    assert served.headers['x-content-type-options'] == 'nosniff'
    assert served.headers['content-disposition'] == 'inline'
    assert served.content == (data_dir / 'photos' / name).read_bytes()
    with Image.open(io.BytesIO(served.content)) as image:
        assert image.size == (64, 48) and dict(image.getexif()) == {}
    assert b'Invented Phone' not in served.content and b'invented-xmp' not in served.content


def test_the_caption_is_optional_and_a_blank_one_is_none(client):
    recipe = post_recipe(client)
    assert uploaded(client, recipe)['photos'][0]['caption'] is None
    assert uploaded(client, recipe, caption='   ')['photos'][1]['caption'] is None


def test_photos_are_listed_in_upload_order(client):
    recipe = post_recipe(client)
    uploaded(client, recipe, caption='first')
    step = uploaded(client, recipe, caption='second')
    assert [p['caption'] for p in step['photos']] == ['first', 'second']


def test_a_seventh_photo_is_409_before_the_file_is_examined(client, data_dir, monkeypatch):
    recipe = post_recipe(client)
    for n in range(6):
        uploaded(client, recipe, caption=str(n))
    assert len(stored_files(data_dir)) == 6

    def must_not_run(data):
        raise AssertionError('the image pipeline ran for a step that is full')

    monkeypatch.setattr(photos, 'prepare', must_not_run)
    response = upload(client, recipe)

    assert response.status_code == 409
    assert 'at most 6' in response.json()['detail']
    assert len(stored_files(data_dir)) == 6


def test_the_limit_is_per_step(client, data_dir):
    recipe = post_recipe(client)
    for _ in range(6):
        uploaded(client, recipe)
    assert len(uploaded(client, recipe, step_index=1)['photos']) == 1


def test_a_file_that_is_not_an_image_is_415_and_stores_nothing(client, data_dir):
    recipe = post_recipe(client)
    response = upload(client, recipe, b'Two eggs, 100 g sugar.\n')
    assert response.status_code == 415
    assert stored_files(data_dir) == [] and step_photo_rows(data_dir) == []


def test_an_oversize_upload_is_413_and_stores_nothing(client, data_dir):
    recipe = post_recipe(client)
    response = upload(client, recipe, b'\xff\xd8\xff' + b'\x00' * (10 * 1024 * 1024 - 2))
    assert response.status_code == 413
    assert stored_files(data_dir) == []


def test_a_png_is_served_as_a_png_whatever_the_client_called_it(client):
    recipe = post_recipe(client)
    png = encode(Image.new('RGB', (10, 10), 'green'), 'PNG')
    url = uploaded(client, recipe, data=png, filename='peaks.jpg')['photos'][0]['url']
    assert client.get(url).headers['content-type'] == 'image/png'


def test_a_caption_over_the_limit_is_422(client, data_dir):
    recipe = post_recipe(client)
    assert upload(client, recipe, caption='x' * 301).status_code == 422
    assert stored_files(data_dir) == []


@pytest.mark.parametrize('where', ['recipe', 'step', 'other-recipe-step'])
def test_upload_to_an_unknown_step_is_404_before_the_file_is_examined(client, data_dir, monkeypatch, where):
    recipe, other = post_recipe(client), post_recipe(client, 'Tart', steps=('Bake.',))
    recipe_id = UNKNOWN if where == 'recipe' else recipe['id']
    step_id = {'recipe': recipe['steps'][0]['id'], 'step': UNKNOWN, 'other-recipe-step': other['steps'][0]['id']}[where]

    def must_not_run(data):
        raise AssertionError('the image pipeline ran for a step that does not exist')

    monkeypatch.setattr(photos, 'prepare', must_not_run)
    response = client.post(
        f'/api/recipes/{recipe_id}/steps/{step_id}/photos', files={'file': ('photo.jpg', b'x', 'image/jpeg')}
    )

    assert response.status_code == 404
    assert stored_files(data_dir) == []


def test_a_photo_is_served_only_under_its_own_recipe_and_step(client):
    recipe, other = post_recipe(client), post_recipe(client, 'Tart', steps=('Bake.',))
    photo_id = uploaded(client, recipe)['photos'][0]['id']
    for recipe_id, step_id in [
        (recipe['id'], recipe['steps'][1]['id']),
        (other['id'], recipe['steps'][0]['id']),
        (other['id'], other['steps'][0]['id']),
    ]:
        assert client.get(f'/api/recipes/{recipe_id}/steps/{step_id}/photos/{photo_id}').status_code == 404
    assert client.get(f'{photos_url(recipe)}/{UNKNOWN}').status_code == 404


def test_a_tampered_path_is_never_served(client, data_dir):
    recipe = post_recipe(client)
    photo_id = uploaded(client, recipe)['photos'][0]['id']
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        conn.execute('UPDATE step_photo SET path = ? WHERE id = ?', ('recipeasy.db', photo_id))
    finally:
        conn.close()

    response = client.get(f'{photos_url(recipe)}/{photo_id}')

    assert response.status_code == 404
    assert b'SQLite' not in response.content


# ---- caption and position ----


def test_patch_sets_the_caption_and_moves_the_photo(client, data_dir):
    recipe = post_recipe(client)
    for caption in ('a', 'b', 'c'):
        uploaded(client, recipe, caption=caption)
    first = client.get(f'/api/recipes/{recipe["id"]}').json()['steps'][0]['photos'][0]

    response = client.patch(f'{photos_url(recipe)}/{first["id"]}', json={'caption': 'Soft peaks', 'position': 2})

    assert response.status_code == 200, response.text
    step = response.json()['steps'][0]
    assert [p['caption'] for p in step['photos']] == ['b', 'c', 'Soft peaks']
    assert step['photos'][2]['id'] == first['id'] and step['photos'][2]['url'] == first['url']
    assert [row[2] for row in step_photo_rows(data_dir)] == [0, 1, 2]


def test_patch_with_only_a_position_keeps_the_caption(client):
    recipe = post_recipe(client)
    uploaded(client, recipe, caption='a')
    second = uploaded(client, recipe, caption='b')['photos'][1]
    step = client.patch(f'{photos_url(recipe)}/{second["id"]}', json={'position': 0}).json()['steps'][0]
    assert [p['caption'] for p in step['photos']] == ['b', 'a']


@pytest.mark.parametrize('caption', [None, ''])
def test_patch_clears_the_caption_with_null_or_blank(client, caption):
    recipe = post_recipe(client)
    photo = uploaded(client, recipe, caption='a')['photos'][0]
    step = client.patch(f'{photos_url(recipe)}/{photo["id"]}', json={'caption': caption}).json()['steps'][0]
    assert step['photos'][0]['caption'] is None


@pytest.mark.parametrize(
    ('body', 'loc'),
    [
        ({'position': 1}, ['body', 'position']),  # only one photo: position 0 is the only place
        ({'position': -1}, ['body', 'position']),
        ({'caption': 'x' * 301}, ['body', 'caption']),
        ({'url': '/elsewhere'}, ['body', 'url']),
    ],
)
def test_a_bad_patch_is_422_and_changes_nothing(client, body, loc):
    recipe = post_recipe(client)
    photo = uploaded(client, recipe, caption='a')['photos'][0]

    response = client.patch(f'{photos_url(recipe)}/{photo["id"]}', json=body)

    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == loc
    assert client.get(f'/api/recipes/{recipe["id"]}').json()['steps'][0]['photos'] == [photo]


def test_patch_of_an_unknown_photo_is_404(client):
    recipe = post_recipe(client)
    assert client.patch(f'{photos_url(recipe)}/{UNKNOWN}', json={'caption': 'x'}).status_code == 404


# ---- delete ----


def test_delete_removes_the_file_and_closes_the_gap(client, data_dir):
    recipe = post_recipe(client)
    for caption, color in (('a', 'red'), ('b', 'green'), ('c', 'blue')):
        uploaded(client, recipe, caption=caption, data=jpeg(color))
    step = client.get(f'/api/recipes/{recipe["id"]}').json()['steps'][0]
    middle = step['photos'][1]
    middle_file = client.get(middle['url']).content

    response = client.delete(f'{photos_url(recipe)}/{middle["id"]}')

    assert response.status_code == 204
    assert len(stored_files(data_dir)) == 2
    assert all((data_dir / 'photos' / name).read_bytes() != middle_file for name in stored_files(data_dir))
    assert [(row[1], row[2]) for row in step_photo_rows(data_dir)] == [('a', 0), ('c', 1)]
    assert client.get(middle['url']).status_code == 404
    assert client.delete(f'{photos_url(recipe)}/{middle["id"]}').status_code == 404


# ---- recipe edits and deletes ----


def test_editing_and_reordering_steps_keeps_their_photos(client, data_dir):
    recipe = post_recipe(client)
    whisk_photo = uploaded(client, recipe, 0, caption='Soft peaks')['photos'][0]
    sugar_photo = uploaded(client, recipe, 1)['photos'][0]
    whisk, sugar = recipe['steps']

    response = client.put(
        f'/api/recipes/{recipe["id"]}',
        json=replace_body(recipe, [kept_step(sugar) | {'text': 'Add the sugar slowly.'}, kept_step(whisk)]),
    )

    assert response.status_code == 200, response.text
    steps = response.json()['steps']
    assert [(s['id'], s['text'], s['photos']) for s in steps] == [
        (sugar['id'], 'Add the sugar slowly.', [sugar_photo]),
        (whisk['id'], 'Whisk the whites.', [whisk_photo]),
    ]
    assert len(stored_files(data_dir)) == 2
    assert client.get(whisk_photo['url']).status_code == 200


def test_removing_a_step_deletes_its_photo_files_and_keeps_the_others(client, data_dir):
    recipe = post_recipe(client)
    uploaded(client, recipe, 0, data=jpeg('red'))
    uploaded(client, recipe, 0, data=jpeg('green'))
    kept = uploaded(client, recipe, 1, data=jpeg('blue'))['photos'][0]
    kept_file = client.get(kept['url']).content

    response = client.put(f'/api/recipes/{recipe["id"]}', json=replace_body(recipe, [kept_step(recipe['steps'][1])]))

    assert response.status_code == 200, response.text
    assert response.json()['steps'][0]['photos'] == [kept]
    (name,) = stored_files(data_dir)
    assert (data_dir / 'photos' / name).read_bytes() == kept_file


def test_a_refused_edit_keeps_the_photo_files(client, data_dir):
    recipe = post_recipe(client)
    uploaded(client, recipe, 0)
    body = replace_body(recipe, []) | {'total_time_s': 60, 'work_time_s': 120}  # total under work: refused

    assert client.put(f'/api/recipes/{recipe["id"]}', json=body).status_code == 422

    assert len(stored_files(data_dir)) == 1
    assert len(step_photo_rows(data_dir)) == 1


def test_deleting_a_recipe_deletes_its_photo_and_step_photo_files_only(client, data_dir):
    keep = post_recipe(client, 'Kept')
    uploaded(client, keep)
    kept = stored_files(data_dir)
    gone = post_recipe(client, 'Gone')
    uploaded(client, gone, 0)
    uploaded(client, gone, 1)
    assert client.put(f'/api/recipes/{gone["id"]}/photo', files={'file': ('p.jpg', jpeg(), 'image/jpeg')}).is_success
    assert len(stored_files(data_dir)) == 4

    assert client.delete(f'/api/recipes/{gone["id"]}').status_code == 204

    assert stored_files(data_dir) == kept


def test_a_refused_recipe_delete_keeps_the_step_photos(client, data_dir):
    base = post_recipe(client, 'Pound cake')
    client.post(
        '/api/recipes',
        json={'title': 'Layer cake', 'lines': [{'sub_recipe_id': base['id'], 'quantity': 2, 'unit': 'x'}]},
    )
    url = uploaded(client, base)['photos'][0]['url']

    assert client.delete(f'/api/recipes/{base["id"]}').status_code == 409

    assert len(stored_files(data_dir)) == 1
    assert client.get(url).status_code == 200


# ---- failure leaves no orphan ----


def refuse_step_photo_writes(data_dir):
    """Make every write to step_photo fail inside SQLite, as a full disk or a lock would."""
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        for event in ('INSERT', 'DELETE'):
            conn.execute(
                f'CREATE TRIGGER refuse_step_photo_{event.lower()} BEFORE {event} ON step_photo '
                "BEGIN SELECT RAISE(ABORT, 'disk full'); END"
            )
    finally:
        conn.close()


def test_a_failed_database_write_leaves_no_orphan_file(data_dir):
    with TestClient(create_app(data_dir=data_dir), raise_server_exceptions=False) as client:
        recipe = post_recipe(client)
        refuse_step_photo_writes(data_dir)

        assert upload(client, recipe).status_code == 500

        assert stored_files(data_dir) == []


def test_a_failed_delete_keeps_the_file(data_dir):
    with TestClient(create_app(data_dir=data_dir), raise_server_exceptions=False) as client:
        recipe = post_recipe(client)
        photo = uploaded(client, recipe)['photos'][0]
        refuse_step_photo_writes(data_dir)

        assert client.delete(f'{photos_url(recipe)}/{photo["id"]}').status_code == 500

        assert len(stored_files(data_dir)) == 1


# ---- view, schema and start-up sweep ----


def test_recipe_view_gives_step_photos(client):
    recipe = post_recipe(client)
    photo = uploaded(client, recipe, caption='Soft peaks')['photos'][0]
    view = client.get(f'/api/recipes/{recipe["id"]}/view', params={'factor': 2}).json()
    assert [step['photos'] for step in view['steps']] == [[photo], []]


def test_a_sub_recipe_in_the_view_gives_its_step_photos(client):
    sponge = post_recipe(client, 'Sponge', steps=('Whisk the eggs.',))
    photo = uploaded(client, sponge)['photos'][0]
    cake = client.post(
        '/api/recipes',
        json={'title': 'Layer cake', 'lines': [{'sub_recipe_id': sponge['id'], 'quantity': 2, 'unit': 'x'}]},
    ).json()
    view = client.get(f'/api/recipes/{cake["id"]}/view').json()
    assert view['lines'][0]['sub_recipe']['steps'][0]['photos'] == [photo]


def test_the_step_photo_endpoints_are_documented(client):
    schema = client.get('/openapi.json').json()
    collection = schema['paths']['/api/recipes/{recipe_id}/steps/{step_id}/photos']
    item = schema['paths']['/api/recipes/{recipe_id}/steps/{step_id}/photos/{photo_id}']
    assert set(collection) == {'post'} and set(item) == {'get', 'patch', 'delete'}
    assert collection['post']['operationId'] == 'add_step_photo'
    assert {'201', '404', '409', '413', '415', '422'} <= set(collection['post']['responses'])
    assert 'multipart/form-data' in collection['post']['requestBody']['content']
    assert set(item['get']['responses']['200']['content']) == {'image/jpeg', 'image/png', 'image/webp'}
    assert [item[method]['operationId'] for method in ('get', 'patch', 'delete')] == [
        'get_step_photo',
        'update_step_photo',
        'delete_step_photo',
    ]
    assert set(schema['components']['schemas']['StepPhotoOut']['required']) == {'id', 'url', 'caption'}


def test_start_up_keeps_step_photos_and_sweeps_orphans(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as client:
        recipe = post_recipe(client)
        url = uploaded(client, recipe)['photos'][0]['url']
    (kept,) = stored_files(data_dir)
    folder = data_dir / 'photos'
    orphan = folder / 'abcdefabcdefabcdefabcdefabcdefab.jpg'
    orphan.write_bytes(b'x')
    for path in (folder / kept, orphan):
        stat = path.stat()
        os.utime(path, (stat.st_atime - 7200, stat.st_mtime - 7200))  # two hours old

    with TestClient(create_app(data_dir=data_dir)) as client:
        assert client.get(url).status_code == 200

    assert stored_files(data_dir) == [kept]
