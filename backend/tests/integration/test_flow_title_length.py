"""A recipe's title and a variant's name hold at most 50 characters: typed, imported, and stored before the cap."""

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient
from flows import get, ok, post, put, replace_body, review_body, serve_page

from recipeasy.main import create_app

FIFTY = 'Invented three-layer caramelised hazelnut meringue'
LONG = FIFTY + 's with cream'  # 62
HEBREW = 'עוגה ' * 9 + 'עוגות'


def test_the_samples_are_as_long_as_they_say():
    assert (len(FIFTY), len(LONG), len(HEBREW)) == (50, 62, 50)


def refused(client, method, path, body, loc):
    detail = method(client, path, body, status=422)['detail']
    assert [error['loc'] for error in detail] == [['body', *loc]]
    assert detail[0]['msg'] == 'at most 50 characters, and this is 62: shorten it'


def test_a_title_and_a_variant_name_are_at_most_50_characters(client):
    recipe = post(client, '/api/recipes', {'title': f'  {FIFTY}  '})  # the spaces around it do not count
    post(client, '/api/recipes', {'title': HEBREW})
    refused(client, post, '/api/recipes', {'title': LONG}, ['title'])
    path = f'/api/recipes/{recipe["id"]}'
    refused(client, put, path, replace_body(recipe, title=LONG), ['title'])

    variant = post(client, f'{path}/variants', {'name': FIFTY})
    refused(client, post, f'{path}/variants', {'name': LONG}, ['name'])
    refused(client, put, f'{path}/variants/{variant["id"]}', {'name': LONG, 'operations': []}, ['name'])
    assert get(client, f'{path}/variants/{variant["id"]}')['name'] == FIFTY


@pytest.mark.parametrize('title', [LONG, 'Invented ' * 14 + 'cake'], ids=['62', '130'])
def test_an_imported_title_over_the_cap_reaches_the_review_whole(client, monkeypatch, title):
    page = f'<h1>{title}</h1><h2>Ingredients</h2><p>200 g flour</p><p>2 eggs</p><h2>Method</h2><p>Mix it all well.</p>'
    monkeypatch.setattr(client.app.state, 'fetch_page', serve_page(page.encode()))
    job = post(client, '/api/imports/url', {'url': 'https://example.com/cake'})
    assert job['draft']['title'] == title
    body = review_body(job['draft'], [])
    detail = post(client, f'/api/imports/{job["id"]}/save', body, status=422)['detail']
    assert detail[0]['loc'] == ['body', 'title']
    assert get(client, '/api/recipes') == []
    assert post(client, f'/api/imports/{job["id"]}/save', body | {'title': FIFTY})['title'] == FIFTY


@pytest.fixture
def older(client, tmp_path):
    """A library with a title and a variant's name stored before the cap, brought in through its export."""
    recipe = post(client, '/api/recipes', {'title': 'Short'})
    variant = post(client, f'/api/recipes/{recipe["id"]}/variants', {'name': 'Short too'})
    exported = client.get('/api/export')
    changed = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(exported.content)) as old, zipfile.ZipFile(changed, 'w') as new:
        for name in old.namelist():
            data = old.read(name)
            if name == 'recipeasy.json':
                document = json.loads(data)
                document['recipes'][0]['title'] = document['variants'][0]['name'] = f' {LONG} '
                data = json.dumps(document).encode()
            new.writestr(name, data)
    with TestClient(create_app(data_dir=tmp_path / 'older')) as other:
        ok(other.post('/api/export/import', files={'file': ('export.zip', changed.getvalue(), 'application/zip')}), 201)
        yield other, f'/api/recipes/{recipe["id"]}', variant['id']


def test_a_longer_title_stored_before_the_cap_stays_until_it_is_changed(older, tmp_path):
    client, path, variant_id = older
    recipe = get(client, path)
    assert recipe['title'].strip() == LONG
    recipe = put(client, path, replace_body(recipe, title=LONG, notes='Invented note.'))
    assert (recipe['title'], recipe['notes']) == (LONG, 'Invented note.')
    refused(client, put, path, replace_body(recipe, title=LONG[1:] + 's'), ['title'])

    variant_path = f'{path}/variants/{variant_id}'
    kept = put(client, variant_path, {'name': LONG, 'operations': [], 'source': 'An invented aunt'})
    assert (kept['name'], kept['source']) == (LONG, 'An invented aunt')
    refused(client, put, variant_path, {'name': LONG[1:] + 's', 'operations': []}, ['name'])

    # Its export still imports.
    exported = client.get('/api/export').content
    with TestClient(create_app(data_dir=tmp_path / 'again')) as again:
        ok(again.post('/api/export/import', files={'file': ('export.zip', exported, 'application/zip')}), 201)
        assert get(again, path)['title'] == LONG
        assert get(again, variant_path)['name'] == LONG

    assert put(client, path, replace_body(recipe, title=FIFTY))['title'] == FIFTY
    assert put(client, variant_path, {'name': FIFTY, 'operations': []})['name'] == FIFTY
