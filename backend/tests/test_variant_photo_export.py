"""A variant's own photo (#176) in the export and back: `variants[].photo`, its `files` entry, and the Markdown.

The export format stays version 1: the field is optional, and an export without it (every one before #176)
imports with no variant photo, so each variant shows its base's. Invented recipes, generated images.
"""

import hashlib
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy import db
from recipeasy.main import create_app


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def jpeg(color) -> bytes:
    return encode(Image.new('RGB', (40, 30), color), 'JPEG')


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def entries(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def with_document(data: bytes, change) -> bytes:
    """The export with its recipeasy.json changed in place by `change(doc)`."""
    files = entries(data)
    doc = json.loads(files['recipeasy.json'])
    change(doc)
    files['recipeasy.json'] = json.dumps(doc).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return buffer.getvalue()


def import_into(data_dir, data: bytes):
    client = TestClient(create_app(data_dir=data_dir))
    return client, client.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})


@pytest.fixture(scope='module')
def source(tmp_path_factory):
    """A lemon tart with its own photo (blue), and two variants: Lime with its own photo (green), Orange without."""
    data_dir = tmp_path_factory.mktemp('source')
    with TestClient(create_app(data_dir=data_dir)) as client:
        tart = ok(client.post('/api/recipes', json={'title': 'Test lemon tart'}), 201)
        tart_path = f'/api/recipes/{tart["id"]}'
        ok(client.put(f'{tart_path}/photo', files={'file': ('t.jpg', jpeg('blue'), 'image/jpeg')}))
        lime = ok(client.post(f'{tart_path}/variants', json={'name': 'Lime'}), 201)
        orange = ok(client.post(f'{tart_path}/variants', json={'name': 'Orange'}), 201)
        lime_photo = {'file': ('l.jpg', jpeg('green'), 'image/jpeg')}
        lime_url = ok(client.put(f'{tart_path}/variants/{lime["id"]}/photo', files=lime_photo))['photo_url']
        yield {
            'tart': tart,
            'lime': lime,
            'orange': orange,
            'lime_bytes': client.get(lime_url).content,
            'tart_bytes': client.get(f'{tart_path}/photo').content,
            'export': client.get('/api/export').content,
            'data_dir': data_dir,
        }


def stored_variant_photo(data_dir, variant_id) -> str | None:
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        return conn.execute('SELECT photo FROM variant WHERE id = ?', (variant_id,)).fetchone()[0]
    finally:
        conn.close()


def test_the_export_holds_the_variant_photo_and_its_file(source):
    files = entries(source['export'])
    doc = json.loads(files['recipeasy.json'])
    by_name = {v['name']: v for v in doc['variants']}
    lime_photo = stored_variant_photo(source['data_dir'], source['lime']['id'])
    (tart,) = doc['recipes']

    assert doc['format_version'] == 1  # an optional field added: the version stays
    assert by_name['Lime']['photo'] == lime_photo
    assert 'photo' not in by_name['Orange']  # none: left out, so 0.1.0 can read an export without variant photos
    # Two photos, each listed once with the sha256 and size of the bytes the app serves.
    assert doc['files'] == {
        tart['photo']: {'sha256': sha256(source['tart_bytes']), 'size': len(source['tart_bytes'])},
        lime_photo: {'sha256': sha256(source['lime_bytes']), 'size': len(source['lime_bytes'])},
    }
    assert files[lime_photo] == source['lime_bytes']


def test_the_markdown_shows_a_variants_own_photo_or_none(source):
    files = entries(source['export'])
    lime_photo = stored_variant_photo(source['data_dir'], source['lime']['id'])
    tart_photo = json.loads(files['recipeasy.json'])['recipes'][0]['photo']

    lime = files[f'markdown/test-lemon-tart-lime-{source["lime"]["id"][:8]}.md'].decode()
    orange = files[f'markdown/test-lemon-tart-orange-{source["orange"]["id"][:8]}.md'].decode()
    tart = files[f'markdown/test-lemon-tart-{source["tart"]["id"][:8]}.md'].decode()

    assert f'![Test lemon tart](../{lime_photo})' in lime and tart_photo not in lime
    assert '![' not in orange  # the base's photo is in the base's file, which the variant's links to
    assert f'![Test lemon tart](../{tart_photo})' in tart


def test_an_import_stores_the_variant_photo_under_a_new_name(source, tmp_path):
    client, response = import_into(tmp_path / 'target', source['export'])
    with client:
        assert ok(response, 201)['photos'] == 2
        tart, lime, orange = source['tart'], source['lime'], source['orange']
        variants = f'/api/recipes/{tart["id"]}/variants'

        lime_view = ok(client.get(f'{variants}/{lime["id"]}/view'))
        orange_view = ok(client.get(f'{variants}/{orange["id"]}/view'))
        tart_url = ok(client.get(f'/api/recipes/{tart["id"]}'))['photo_url']

        stored = stored_variant_photo(tmp_path / 'target', lime['id'])
        exported = json.loads(entries(source['export'])['recipeasy.json'])['files']
        assert stored is not None and stored not in exported  # the server chose the name
        assert lime_view['photo_url'] == f'{variants}/{lime["id"]}/photo?v={stored[7:-4]}'
        assert lime_view['photo_is_base'] is False
        assert sha256(client.get(lime_view['photo_url']).content) == sha256(source['lime_bytes'])
        assert (orange_view['photo_url'], orange_view['photo_is_base']) == (tart_url, True)
        assert stored_variant_photo(tmp_path / 'target', orange['id']) is None
        # Exactly the two files the library refers to, nothing left over.
        on_disk = sorted(f'photos/{p.name}' for p in (tmp_path / 'target' / 'photos').iterdir())
        assert len(on_disk) == 2 and stored in on_disk


def test_an_export_from_before_variant_photos_imports_with_none(source, tmp_path):
    def drop_variant_photos(doc):
        lime = next(v for v in doc['variants'] if v['name'] == 'Lime')
        del doc['files'][lime['photo']]
        for variant in doc['variants']:
            variant.pop('photo', None)  # as every export before #176 wrote it

    client, response = import_into(tmp_path / 'target', with_document(source['export'], drop_variant_photos))
    with client:
        assert ok(response, 201)['photos'] == 1
        tart = ok(client.get(f'/api/recipes/{source["tart"]["id"]}'))
        for variant in (source['lime'], source['orange']):
            view = ok(client.get(f'/api/recipes/{tart["id"]}/variants/{variant["id"]}/view'))
            assert (view['photo_url'], view['photo_is_base']) == (tart['photo_url'], True)
            assert stored_variant_photo(tmp_path / 'target', variant['id']) is None


def refusal(tmp_path, data: bytes) -> str:
    client, response = import_into(tmp_path / 'target', data)
    with client:
        assert response.status_code == 422, response.text
        assert ok(client.get('/api/recipes')) == []
    assert not (tmp_path / 'target' / 'photos').exists() or list((tmp_path / 'target' / 'photos').iterdir()) == []
    detail = response.json()['detail']
    return detail if isinstance(detail, str) else detail[0]['msg']


def lime_index(doc) -> int:
    return [v['name'] for v in doc['variants']].index('Lime')


def test_a_variant_photo_not_listed_in_files_is_refused(source, tmp_path):
    missing = 'photos/' + 'a' * 32 + '.jpg'

    def point_elsewhere(doc):
        doc['variants'][lime_index(doc)]['photo'] = missing

    doc = json.loads(entries(source['export'])['recipeasy.json'])
    message = refusal(tmp_path, with_document(source['export'], point_elsewhere))
    # The lime's own file is now used by nobody, but the missing one is found first, where it is used.
    assert message == f'variants.{lime_index(doc)}.photo: {missing} is not listed in files'


def test_a_photo_shared_by_a_recipe_and_a_variant_is_refused_naming_both(source, tmp_path):
    def share(doc):
        lime = doc['variants'][lime_index(doc)]
        del doc['files'][lime['photo']]
        lime['photo'] = doc['recipes'][0]['photo']

    doc = json.loads(entries(source['export'])['recipeasy.json'])
    message = refusal(tmp_path, with_document(source['export'], share))
    assert message == (
        f'variants.{lime_index(doc)}.photo: {doc["recipes"][0]["photo"]} is also used at recipes.0.photo; '
        'each photo has one owner'
    )


def test_a_variant_photo_that_is_not_a_stored_name_is_refused(source, tmp_path):
    def tamper(doc):
        doc['variants'][lime_index(doc)]['photo'] = '../recipeasy.db'

    doc = json.loads(entries(source['export'])['recipeasy.json'])
    message = refusal(tmp_path, with_document(source['export'], tamper))
    assert message == (
        f'variants.{lime_index(doc)}.photo: is not a photo name Recipeasy writes (photos/<32 hex>.jpg, .png or .webp)'
    )
