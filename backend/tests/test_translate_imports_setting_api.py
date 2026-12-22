"""The "translate imported recipes into English" setting (#294): on by default, kept in the `setting` table.

State is built through the API. In the export the setting is a `translate_imports` key of `settings`, left out while
it is the default (on), so an export from before it (no key) imports as on. Expected values are written out by hand.
"""

import io
import json
import sqlite3
import zipfile

import pytest
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.main import create_app

PATH = '/api/settings/translate-imports'


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def test_it_is_on_by_default(client):
    assert ok(client.get(PATH)) == {'on': True}


def test_it_is_turned_off_and_on_again(client):
    assert ok(client.put(PATH, json={'on': False})) == {'on': False}
    assert ok(client.get(PATH)) == {'on': False}
    assert ok(client.put(PATH, json={'on': True})) == {'on': True}
    assert ok(client.get(PATH)) == {'on': True}


@pytest.mark.parametrize('body', [{}, {'on': 'off'}, {'on': None}, {'on': True, 'language': 'French'}])
def test_a_bad_body_is_refused_and_nothing_stored(client, body):
    ok(client.put(PATH, json={'on': False}))
    assert client.put(PATH, json=body).status_code == 422
    assert ok(client.get(PATH)) == {'on': False}


def test_an_unreadable_stored_value_reads_as_on(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        ok(client.put(PATH, json={'on': False}))
        conn = sqlite3.connect(tmp_path / db.DATABASE_FILENAME)
        with conn:
            conn.execute("UPDATE setting SET value = 'maybe' WHERE key = 'translate_imports'")
        conn.close()
        # Only 'off' turns it off: the default is what anything else reads as.
        assert ok(client.get(PATH)) == {'on': True}


# ---- the export ----


def read_export(data: bytes) -> dict:
    return json.loads(zipfile.ZipFile(io.BytesIO(data)).read('recipeasy.json'))


def rewritten(data: bytes, change) -> bytes:
    archive = zipfile.ZipFile(io.BytesIO(data))
    doc = json.loads(archive.read('recipeasy.json'))
    change(doc)
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as zipped:
        for name in archive.namelist():
            zipped.writestr(name, json.dumps(doc).encode() if name == 'recipeasy.json' else archive.read(name))
    return out.getvalue()


def imported(tmp_path, data: bytes, path: str = PATH):
    """What `path` reads in a fresh app the export `data` was imported into, and the import's status."""
    with TestClient(create_app(data_dir=tmp_path)) as client:
        response = client.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})
        return response, ok(client.get(path)) if response.status_code == 201 else None


def test_off_goes_out_in_the_export_and_comes_back(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        ok(client.put(PATH, json={'on': False}))
        data = client.get('/api/export').content
    doc = read_export(data)
    assert doc['settings'] == {'kitniyot': 'on', 'kitchen_region': None, 'translate_imports': 'off'}
    assert doc['format_version'] == 1

    response, setting = imported(tmp_path / 'target', data)
    assert response.status_code == 201, response.text
    assert setting == {'on': False}


def test_on_the_default_is_left_out_of_the_export(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        assert read_export(client.get('/api/export').content)['settings'] == {'kitniyot': 'on', 'kitchen_region': None}
        # Turned off and on again: the default once more, so left out too.
        ok(client.put(PATH, json={'on': False}))
        ok(client.put(PATH, json={'on': True}))
        assert 'translate_imports' not in read_export(client.get('/api/export').content)['settings']


def test_an_export_without_the_key_imports_as_on_over_a_target_set_off(tmp_path):
    # An export from before the setting has no key: it reads as the default, whatever the target had.
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        data = client.get('/api/export').content
    assert 'translate_imports' not in read_export(data)['settings']
    with TestClient(create_app(data_dir=tmp_path / 'target')) as client:
        ok(client.put(PATH, json={'on': False}))
        response = client.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})
        assert response.status_code == 201, response.text
        assert ok(client.get(PATH)) == {'on': True}


def test_an_explicit_on_in_an_export_imports(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        data = client.get('/api/export').content
    data = rewritten(data, lambda doc: doc['settings'].update(translate_imports='on'))
    response, setting = imported(tmp_path / 'target', data)
    assert response.status_code == 201, response.text
    assert setting == {'on': True}


@pytest.mark.parametrize('value', ['yes', True, None, 1])
def test_a_bad_value_in_an_export_is_refused_naming_it(tmp_path, value):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        data = client.get('/api/export').content
    data = rewritten(data, lambda doc: doc['settings'].update(translate_imports=value))
    response, _ = imported(tmp_path / 'target', data)
    assert response.status_code == 422, response.text
    assert 'settings.translate_imports' in response.text
