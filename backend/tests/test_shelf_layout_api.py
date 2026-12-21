"""The Recipes page's shelf layout (#285): the order of its shelves and the ones hidden, kept in the `setting` table.

State is built through the API with invented tags. A shelf is named by its tag's id, or by 'untagged' for the
shelf of recipes with no type tag. Expected values are written out by hand.
"""

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from recipeasy.main import create_app
from recipeasy.starter_tags import STARTER_TAGS

STARTER = {tag.name: tag.id for tag in STARTER_TAGS}
CAKES, COOKIES, SAUCES = STARTER['Cakes'], STARTER['Cookies'], STARTER['Sauces']


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def put(client, body):
    return client.put('/api/settings/shelves', json=body)


def test_unset_the_layout_is_empty(client):
    # Nothing stored: the page falls back on its default order, every shelf shown.
    assert ok(client.get('/api/settings/shelves')) == {'order': [], 'hidden': []}


def test_a_layout_is_stored_and_read_back(client):
    body = {'order': [SAUCES, 'untagged', CAKES], 'hidden': [COOKIES, 'untagged']}
    assert ok(put(client, body)) == body
    assert ok(client.get('/api/settings/shelves')) == body
    # Replaced whole by the next one, not merged.
    assert ok(put(client, {'order': [CAKES], 'hidden': []})) == {'order': [CAKES], 'hidden': []}
    assert ok(client.get('/api/settings/shelves')) == {'order': [CAKES], 'hidden': []}


def test_a_deleted_tag_drops_out_of_the_layout(client):
    own = ok(client.post('/api/tags', json={'name': 'Invented tarte shelf', 'kind': 'type'}))
    ok(put(client, {'order': [own['id'], CAKES], 'hidden': [own['id']]}))
    assert client.delete(f'/api/tags/{own["id"]}').status_code == 204
    assert ok(client.get('/api/settings/shelves')) == {'order': [CAKES], 'hidden': []}


@pytest.mark.parametrize(
    ('body', 'loc'),
    [
        ({'order': ['Cakes'], 'hidden': []}, ['body', 'order', 0]),  # a name, not an id
        ({'order': [CAKES.upper()], 'hidden': []}, ['body', 'order', 0]),  # ids are lowercase
        ({'order': [], 'hidden': ['UNTAGGED']}, ['body', 'hidden', 0]),
        ({'order': [CAKES, SAUCES, CAKES], 'hidden': []}, ['body', 'order', 2]),
        ({'order': [], 'hidden': ['untagged', 'untagged']}, ['body', 'hidden', 1]),
    ],
)
def test_a_bad_layout_is_refused_naming_the_entry(client, body, loc):
    response = put(client, body)
    assert response.status_code == 422, response.text
    assert response.json()['detail'][0]['loc'] == loc
    # Nothing was stored.
    assert ok(client.get('/api/settings/shelves')) == {'order': [], 'hidden': []}


def test_an_id_naming_no_tag_is_kept_out(client):
    # A tag deleted on another device while this one arranged its shelves: the rest is stored.
    gone = '00000000-0000-4000-8000-000000000000'
    assert ok(put(client, {'order': [gone, CAKES], 'hidden': [gone]})) == {'order': [CAKES], 'hidden': []}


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


def import_into(tmp_path, data: bytes):
    client = TestClient(create_app(data_dir=tmp_path))
    client.__enter__()
    return client, client.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})


def test_the_layout_goes_out_in_the_export_and_comes_back(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        own = ok(client.post('/api/tags', json={'name': 'Invented savoury shelf', 'kind': 'type'}))
        ok(put(client, {'order': [own['id'], 'untagged', COOKIES], 'hidden': [SAUCES]}))
        data = client.get('/api/export').content
    doc = read_export(data)
    assert doc['settings']['shelves'] == {'order': [own['id'], 'untagged', COOKIES], 'hidden': [SAUCES]}
    assert doc['format_version'] == 1

    client, response = import_into(tmp_path / 'target', data)
    try:
        assert response.status_code == 201, response.text
        assert ok(client.get('/api/settings/shelves')) == {
            'order': [own['id'], 'untagged', COOKIES],
            'hidden': [SAUCES],
        }
    finally:
        client.__exit__(None, None, None)


def test_an_unset_layout_is_left_out_of_the_export(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        doc = read_export(client.get('/api/export').content)
        assert doc['settings'] == {'kitniyot': 'on', 'kitchen_region': None}
        # Emptied again: unset, and left out too.
        ok(put(client, {'order': [CAKES], 'hidden': []}))
        ok(put(client, {'order': [], 'hidden': []}))
        doc = read_export(client.get('/api/export').content)
        assert 'shelves' not in doc['settings']


def test_an_export_without_a_layout_imports_with_none(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        data = client.get('/api/export').content
    client, response = import_into(tmp_path / 'target', data)
    try:
        assert response.status_code == 201, response.text
        assert ok(client.get('/api/settings/shelves')) == {'order': [], 'hidden': []}
    finally:
        client.__exit__(None, None, None)


@pytest.mark.parametrize(
    ('shelves', 'refused'),
    [
        ({'order': ['00000000-0000-4000-8000-000000000000'], 'hidden': []}, 'settings.shelves.order.0'),
        ({'order': [], 'hidden': [CAKES, CAKES]}, 'settings.shelves.hidden.1'),
        ({'order': ['Cakes'], 'hidden': []}, 'settings.shelves.order.0'),
        ({'order': []}, 'settings.shelves.hidden'),
    ],
)
def test_a_bad_layout_in_an_export_is_refused_naming_it(tmp_path, shelves, refused):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        data = client.get('/api/export').content
    data = rewritten(data, lambda doc: doc['settings'].update(shelves=shelves))
    client, response = import_into(tmp_path / 'target', data)
    try:
        assert response.status_code == 422, response.text
        assert refused in response.text
        assert ok(client.get('/api/settings/shelves')) == {'order': [], 'hidden': []}
    finally:
        client.__exit__(None, None, None)
