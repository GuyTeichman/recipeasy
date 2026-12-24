"""A photo added while reviewing an import (#220): /api/imports/{id}/photo, and who owns the file until it is saved.

Every test drives a real app over a really migrated database in a temp data dir, builds its state through the API
(an import of typed text, its photo, its draft), and generates its images with Pillow. Invented recipes only.
"""

import io
import os
import threading

import pytest
from fastapi.testclient import TestClient
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, card, ok, recipes
from PIL import Image

from recipeasy import db, photos
from recipeasy.main import create_app
from recipeasy.repositories import recipe_photos as photos_repo

UNKNOWN = '00000000-0000-4000-8000-000000000000'
TEXT = 'Invented lemon loaf\n\n200 g flour\n2 eggs\n\nMix and bake.'


@pytest.fixture
def client(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as test_client:
        yield test_client


def answer(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def jpeg(color='red') -> bytes:
    return encode(Image.new('RGB', (64, 48), color), 'JPEG')


@pytest.fixture
def job(client):
    return answer(client.post('/api/imports/text', json={'text': TEXT}), 201)


def put_photo(client, job_id, data, content_type='image/jpeg'):
    return client.put(f'/api/imports/{job_id}/photo', files={'file': ('photo.jpg', data, content_type)})


def stored_photos(data_dir) -> list[str]:
    folder = data_dir / 'photos'
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def column(data_dir, job_id):
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        return conn.execute('SELECT photo FROM import_job WHERE id = ?', (job_id,)).fetchone()[0]
    finally:
        conn.close()


def colour_of(content: bytes) -> tuple[int, int, int]:
    with Image.open(io.BytesIO(content)) as image:
        return image.convert('RGB').getpixel((5, 5))


def recipe_body(title='Invented lemon loaf'):
    return {'title': title, 'steps': [{'text': 'Mix and bake.'}]}


# ---- upload and serve ----


def test_a_new_import_has_no_photo(client, job):
    assert job['photo_url'] is None
    assert client.get(f'/api/imports/{job["id"]}/photo').status_code == 404


def test_an_upload_is_stored_under_a_new_name_and_served(client, data_dir, job):
    body = answer(put_photo(client, job['id'], jpeg('red')))

    (name,) = stored_photos(data_dir)
    stem = name.removesuffix('.jpg')
    assert len(stem) == 32 and int(stem, 16) >= 0  # the server's name, not 'photo.jpg'
    url = f'/api/imports/{job["id"]}/photo?v={stem}'
    assert body['photo_url'] == url
    assert body['status'] == 'review'
    assert column(data_dir, job['id']) == f'photos/{name}'
    assert answer(client.get(f'/api/imports/{job["id"]}'))['photo_url'] == url
    served = client.get(url)
    assert served.status_code == 200
    assert served.headers['cache-control'] == 'private, max-age=31536000, immutable'
    assert served.headers['x-content-type-options'] == 'nosniff'
    red, green, blue = colour_of(served.content)
    assert red > 200 and blue < 60


def test_the_photo_is_stripped_like_a_recipe_photo(client, data_dir, job):
    from images import exif_with_gps

    phone = encode(Image.new('RGB', (64, 48), 'red'), 'JPEG', exif=exif_with_gps())
    answer(put_photo(client, job['id'], phone))

    (name,) = stored_photos(data_dir)
    with Image.open(data_dir / 'photos' / name) as stored:
        assert dict(stored.getexif()) == {}  # no camera, no GPS


def test_a_replaced_photo_gets_a_new_name_and_the_old_file_goes(client, data_dir, job):
    first = answer(put_photo(client, job['id'], jpeg('red')))['photo_url']
    (old,) = stored_photos(data_dir)

    second = answer(put_photo(client, job['id'], jpeg('blue')))['photo_url']

    (new,) = stored_photos(data_dir)
    assert new != old and second != first
    assert column(data_dir, job['id']) == f'photos/{new}'


def test_deleting_the_photo_removes_the_file(client, data_dir, job):
    answer(put_photo(client, job['id'], jpeg()))

    assert client.delete(f'/api/imports/{job["id"]}/photo').status_code == 204

    assert stored_photos(data_dir) == []
    assert column(data_dir, job['id']) is None
    assert answer(client.get(f'/api/imports/{job["id"]}'))['photo_url'] is None
    assert client.delete(f'/api/imports/{job["id"]}/photo').status_code == 204  # none left: still 204


def test_a_gif_is_415_and_an_oversize_upload_413_and_neither_stores_anything(client, data_dir, job):
    gif = encode(Image.new('RGB', (8, 8), 'red'), 'GIF')
    assert put_photo(client, job['id'], gif, 'image/gif').status_code == 415
    big = b'\xff\xd8\xff' + b'\0' * (12 * 1024 * 1024)
    assert put_photo(client, job['id'], big).status_code == 413
    assert stored_photos(data_dir) == []
    assert column(data_dir, job['id']) is None


def test_an_unknown_or_saved_import_is_refused_before_the_file_is_examined(client, data_dir, job, monkeypatch):
    answer(client.post(f'/api/imports/{job["id"]}/save', json=recipe_body()), 201)

    def must_not_run(data, **kwargs):
        raise AssertionError('the image pipeline ran for an import that cannot take a photo')

    monkeypatch.setattr(photos, 'prepare', must_not_run)
    assert put_photo(client, UNKNOWN, b'not an image').status_code == 404
    assert put_photo(client, job['id'], b'not an image').status_code == 409
    assert client.delete(f'/api/imports/{UNKNOWN}/photo').status_code == 404
    assert client.delete(f'/api/imports/{job["id"]}/photo').status_code == 409
    assert client.get(f'/api/imports/{UNKNOWN}/photo').status_code == 404
    assert stored_photos(data_dir) == []


def refuse_job_photo_writes(data_dir):
    """Make every write to import_job.photo fail inside SQLite, as a full disk or a lock would."""
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        conn.execute(
            'CREATE TRIGGER refuse_photo BEFORE UPDATE OF photo ON import_job '
            "BEGIN SELECT RAISE(ABORT, 'disk full'); END"
        )
    finally:
        conn.close()


def test_a_failed_write_leaves_no_new_file_and_keeps_the_old_photo(data_dir):
    with TestClient(create_app(data_dir=data_dir), raise_server_exceptions=False) as client:
        job = answer(client.post('/api/imports/text', json={'text': TEXT}), 201)
        url = answer(put_photo(client, job['id'], jpeg('red')))['photo_url']
        (old,) = stored_photos(data_dir)
        refuse_job_photo_writes(data_dir)

        assert put_photo(client, job['id'], jpeg('blue')).status_code == 500
        assert client.delete(f'/api/imports/{job["id"]}/photo').status_code == 500

        assert stored_photos(data_dir) == [old]  # the new file gone, the old one kept
        assert column(data_dir, job['id']) == f'photos/{old}'
        assert client.get(url).status_code == 200


# ---- through the review: save progress, save, discard ----


def test_saving_progress_keeps_the_photo(client, data_dir, job):
    url = answer(put_photo(client, job['id'], jpeg()))['photo_url']
    (name,) = stored_photos(data_dir)

    saved = answer(client.put(f'/api/imports/{job["id"]}/draft', json={'title': 'Invented lemon loaf, edited'}))

    assert saved['photo_url'] == url
    assert saved['draft']['title'] == 'Invented lemon loaf, edited'
    assert stored_photos(data_dir) == [name]
    assert client.get(url).status_code == 200


def test_saving_the_import_gives_the_recipe_its_photo(client, data_dir, job):
    answer(put_photo(client, job['id'], jpeg('red')))
    (name,) = stored_photos(data_dir)

    recipe = answer(client.post(f'/api/imports/{job["id"]}/save', json=recipe_body()), 201)

    stem = name.removesuffix('.jpg')
    assert recipe['photo_url'] == f'/api/recipes/{recipe["id"]}/photo?v={stem}'
    assert recipe['revision'] == 1  # created with its photo, not edited after
    assert stored_photos(data_dir) == [name]  # the same file, now the recipe's
    assert column(data_dir, job['id']) is None
    after = answer(client.get(f'/api/imports/{job["id"]}'))
    assert (after['status'], after['photo_url']) == ('saved', None)
    red, green, blue = colour_of(client.get(recipe['photo_url']).content)
    assert red > 200 and blue < 60
    # The recipe owns it now: deleting the recipe deletes it.
    assert client.delete(f'/api/recipes/{recipe["id"]}').status_code == 204
    assert stored_photos(data_dir) == []


def test_a_save_refused_by_a_recipe_rule_keeps_the_photo_on_the_import(client, data_dir, job):
    url = answer(put_photo(client, job['id'], jpeg()))['photo_url']

    assert client.post(f'/api/imports/{job["id"]}/save', json={'title': ''}).status_code == 422

    assert answer(client.get(f'/api/imports/{job["id"]}'))['photo_url'] == url
    assert len(stored_photos(data_dir)) == 1


def test_saving_without_a_photo_saves_a_recipe_without_one(client, job):
    recipe = answer(client.post(f'/api/imports/{job["id"]}/save', json=recipe_body()), 201)
    assert recipe['photo_url'] is None


def test_discarding_the_import_deletes_its_photo(client, data_dir, job):
    answer(put_photo(client, job['id'], jpeg()))

    assert client.delete(f'/api/imports/{job["id"]}').status_code == 204

    assert stored_photos(data_dir) == []
    assert client.get(f'/api/imports/{job["id"]}').status_code == 404


def test_reading_again_deletes_the_photos_of_the_siblings_it_discards(data_dir):
    extractor = FakeExtractor()
    first = recipes(CARD | {'title': 'Invented sponge'}, CARD | {'title': 'Invented buttercream'})
    extractor.replies = [ok(first), ok(card(title='Read again'))]
    app = create_app(data_dir=data_dir)
    app.state.readers = OnlyReader(extractor)
    with TestClient(app) as client:
        png = encode(Image.new('RGB', (64, 48), 'white'), 'PNG')
        job = answer(client.post('/api/imports/file', files={'file': ('card.png', png, 'image/png')}), 201)
        answer(client.post(f'/api/imports/{job["id"]}/extract?reader=anthropic'))
        sibling = next(item['id'] for item in answer(client.get('/api/imports')) if item['id'] != job['id'])
        answer(put_photo(client, job['id'], jpeg('red')))
        answer(put_photo(client, sibling, jpeg('blue')))
        kept = column(data_dir, job['id'])
        assert len(stored_photos(data_dir)) == 2

        answer(client.post(f'/api/imports/{job["id"]}/extract', params={'reader': 'anthropic', 'replace': 'true'}))

        assert client.get(f'/api/imports/{sibling}').status_code == 404
        # The sibling's photo goes with it; the import read again keeps its own.
        assert stored_photos(data_dir) == [kept.removeprefix('photos/')]
        assert column(data_dir, job['id']) == kept


def test_a_photo_changed_while_the_model_reads_keeps_the_reading(data_dir):
    # The photo is not the draft: changing it meanwhile must not throw away a reading already paid for.
    extractor = FakeExtractor()
    extractor.replies = [ok(card(title='Invented honey cake'))]
    extractor.gate = threading.Event()
    app = create_app(data_dir=data_dir)
    app.state.readers = OnlyReader(extractor)
    with TestClient(app) as client:
        png = encode(Image.new('RGB', (64, 48), 'white'), 'PNG')
        job = answer(client.post('/api/imports/file', files={'file': ('card.png', png, 'image/png')}), 201)
        answers = []
        worker = threading.Thread(
            target=lambda: answers.append(client.post(f'/api/imports/{job["id"]}/extract?reader=anthropic'))
        )
        worker.start()
        assert extractor.started.wait(10)
        url = answer(put_photo(client, job['id'], jpeg()))['photo_url']
        extractor.gate.set()
        worker.join(10)

        [read] = answers
        assert read.status_code == 200, read.text
        after = answer(client.get(f'/api/imports/{job["id"]}'))
        assert (after['draft']['title'], after['photo_url']) == ('Invented honey cake', url)


# ---- the sweep and backups keep it ----


def test_photo_paths_holds_a_photo_added_in_review(client, data_dir, job):
    answer(put_photo(client, job['id'], jpeg()))

    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        paths = photos_repo.photo_paths(conn)
    finally:
        conn.close()

    assert paths == {column(data_dir, job['id'])}


def test_start_up_keeps_a_photo_in_review_older_than_the_grace_period(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as client:
        job = answer(client.post('/api/imports/text', json={'text': TEXT}), 201)
        url = answer(put_photo(client, job['id'], jpeg()))['photo_url']
    (kept,) = stored_photos(data_dir)
    orphan = data_dir / 'photos' / 'abcdefabcdefabcdefabcdefabcdefab.jpg'
    orphan.write_bytes(b'x')
    for file in (data_dir / 'photos' / kept, orphan):
        stat = file.stat()
        os.utime(file, (stat.st_atime - 7200, stat.st_mtime - 7200))  # two hours old: past the sweep's hour

    with TestClient(create_app(data_dir=data_dir)) as client:
        assert client.get(url).status_code == 200

    assert stored_photos(data_dir) == [kept]  # the orphan swept, the import's photo kept


# ---- documented ----


def test_the_import_photo_endpoints_are_documented(client):
    schema = client.get('/openapi.json').json()
    item = schema['paths']['/api/imports/{job_id}/photo']
    assert {method: item[method]['operationId'] for method in item} == {
        'get': 'get_import_photo',
        'put': 'put_import_photo',
        'delete': 'delete_import_photo',
    }
    assert {'200', '404', '409', '413', '415', '422'} <= set(item['put']['responses'])
    assert 'multipart/form-data' in item['put']['requestBody']['content']
    assert set(item['get']['responses']['200']['content']) == {'image/jpeg', 'image/png', 'image/webp'}
