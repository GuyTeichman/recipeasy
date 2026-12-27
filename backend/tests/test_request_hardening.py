"""What any request can meet, whatever its route: unexpected errors, a busy database, the body limit, a write from
another site while no account exists, and the API's own pages behind sign-in."""

import asyncio
import json
import sqlite3

import pytest
from accounts import OWNER, READER, add_user, https_client, sign_in
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy import db, main
from recipeasy.api import body_limit
from recipeasy.main import create_app
from recipeasy.photos import MAX_PHOTO_BYTES

HERE = 'http://127.0.0.1:8000'


@pytest.fixture
def app(data_dir):
    return create_app(data_dir=data_dir)


@pytest.fixture
def client(app):
    # As a real server answers: an exception becomes a response instead of reaching the test.
    return TestClient(app, base_url=HERE, raise_server_exceptions=False)


# ---- unexpected errors ----


def test_an_unexpected_error_is_a_json_500_and_only_the_log_says_what(app, client, caplog):
    @app.get('/api/broken')
    def broken():
        raise RuntimeError('invented secret sauce')

    response = client.get('/api/broken?q=garlic')
    assert response.status_code == 500
    assert response.json() == {'detail': 'Something went wrong on the server. Its log has the details.'}
    (record,) = [r for r in caplog.records if r.name == 'recipeasy.api.errors']
    assert record.getMessage() == 'GET /api/broken failed'
    assert record.exc_info[0] is RuntimeError


def test_a_locked_database_is_a_503_that_says_to_try_again(client, data_dir, monkeypatch):
    monkeypatch.setattr(db, 'BUSY_TIMEOUT_MS', 50)
    other = sqlite3.connect(data_dir / db.DATABASE_FILENAME, autocommit=True)
    try:
        other.execute('BEGIN IMMEDIATE')
        response = client.post('/api/recipes', json={'title': 'Invented flapjacks'})
        assert response.status_code == 503
        assert response.json() == {'detail': 'Recipeasy is busy saving something else. Try again in a moment.'}
        assert response.headers['retry-after'] == '1'
        other.execute('ROLLBACK')
    finally:
        other.close()
    assert client.post('/api/recipes', json={'title': 'Invented flapjacks'}).status_code == 201


def test_any_other_database_error_stays_a_500(app, client):
    @app.get('/api/broken')
    def broken(conn: main.catalogue.Connection):
        conn.execute('SELECT * FROM no_such_table')

    response = client.get('/api/broken')
    assert response.status_code == 500
    assert response.json() == {'detail': 'Something went wrong on the server. Its log has the details.'}


# ---- the body limit ----


@pytest.fixture
def small_limit(monkeypatch, data_dir):
    monkeypatch.setattr(body_limit, 'MAX_BODY_BYTES', 1000)
    return TestClient(create_app(data_dir=data_dir), base_url=HERE, raise_server_exceptions=False)


def recipe_of(size: int) -> bytes:
    """A recipe's JSON body, padded with spaces to exactly `size` bytes."""
    body = b'{"title": "Invented flapjacks"}'
    return body[:-1] + b' ' * (size - len(body)) + b'}'


JSON = {'content-type': 'application/json'}


def test_a_body_at_the_limit_is_read_and_one_byte_more_is_a_json_413(small_limit):
    assert small_limit.post('/api/recipes', content=recipe_of(1000), headers=JSON).status_code == 201
    response = small_limit.post('/api/recipes', content=recipe_of(1001), headers=JSON)
    assert response.status_code == 413
    assert response.json() == {'detail': 'Content Too Large'}
    assert len(small_limit.get('/api/recipes').json()) == 1


def test_a_chunked_body_is_read_no_further_than_the_limit(small_limit):
    # Called as an ASGI server calls it: the test client would read the whole body before sending it.
    read, sent = [], []

    async def receive():
        read.append(100)
        return {'type': 'http.request', 'body': b' ' * 100, 'more_body': True}

    async def send(message):
        sent.append(message)

    scope = {
        'type': 'http', 'http_version': '1.1', 'method': 'POST', 'scheme': 'http', 'path': '/api/session',
        'raw_path': b'/api/session', 'query_string': b'', 'root_path': '', 'client': ('127.0.0.1', 1),
        'server': ('127.0.0.1', 8000),
        'headers': [(b'host', b'127.0.0.1:8000'), (b'content-type', b'application/json')],
    }  # fmt: skip
    asyncio.run(small_limit.app(scope, receive, send))
    assert sent[0]['status'] == 413
    assert json.loads(sent[1]['body']) == {'detail': 'Content Too Large'}
    assert sum(read) == 1100  # the first 100 bytes past the limit end it


def test_an_upload_route_keeps_its_own_larger_limit(small_limit):
    recipe = small_limit.post('/api/recipes', json={'title': 'Invented flapjacks'}).json()
    url = f'/api/recipes/{recipe["id"]}/photo'
    photo = encode(Image.effect_noise((64, 48), 80).convert('RGB'), 'JPEG')
    assert len(photo) > 1000
    assert small_limit.put(url, files={'file': ('a.jpg', photo, 'image/jpeg')}).status_code == 200
    # Past its own limit it is refused as before: in plain text, for which the web app has words of its own.
    big = small_limit.put(url, files={'file': ('a.jpg', b'x' * (MAX_PHOTO_BYTES + 100_000), 'image/jpeg')})
    assert (big.status_code, big.text) == (413, 'Content Too Large')


def test_the_limit_leaves_room_for_the_largest_recipe(client):
    # 200 steps of 5,000 Hebrew letters, the most a recipe may hold (#365): 2 MB as UTF-8.
    body = {'title': 'Invented epic', 'steps': [{'text': 'א' * 5_000} for _ in range(200)]}
    assert client.post('/api/recipes', json=body).status_code == 201


def test_the_limit_leaves_room_for_the_largest_recipe_stored_before_the_caps(client, data_dir):
    # An older export's recipe may hold 200 steps of 10,000 Hebrew letters, and the form sends them back unchanged
    # with every edit: about 4 MB as UTF-8, the largest body this limit has to let through.
    body = {'title': 'Invented epic', 'steps': [{'text': 'Stir.'} for _ in range(200)]}
    recipe = client.post('/api/recipes', json=body).json()
    with sqlite3.connect(data_dir / db.DATABASE_FILENAME, autocommit=True) as other:
        other.execute('UPDATE step SET text = ? WHERE recipe_id = ?', ('א' * 10_000, recipe['id']))
    stored = client.get(f'/api/recipes/{recipe["id"]}').json()
    keys = ('description', 'yield_quantity', 'yield_unit', 'yield_label', 'work_time_s', 'total_time_s', 'complexity')
    keys += ('tin_size', 'source', 'notes', 'region', 'region_inferred', 'servings_low', 'servings_high')
    step_keys = ('id', 'text', 'duration_s', 'temperature', 'temperature_unit')
    steps = [
        {key: step[key] for key in step_keys} | {'input_lines': [], 'input_steps': [], 'portions': []}
        for step in stored['steps']
    ]
    sent = {key: stored[key] for key in (*keys, 'measured_weight_g')}
    sent |= {'title': 'Invented epic, renamed', 'lines': [], 'steps': steps, 'tags': []}
    assert len(json.dumps(sent, ensure_ascii=False).encode()) > 4_000_000
    response = client.put(f'/api/recipes/{recipe["id"]}', json=sent)
    assert response.status_code == 200, response.text[:300]
    assert response.json()['steps'][0]['text'] == 'א' * 10_000


# ---- a write from another site, while no account exists ----


def create(client, **headers):
    return client.post('/api/recipes', json={'title': 'Invented flapjacks'}, headers=headers)


@pytest.mark.parametrize(
    'headers',
    [
        {'Origin': 'https://elsewhere.example'},
        {'Origin': 'http://127.0.0.1:9999'},  # another program on this machine
        {'Origin': 'http://127.0.0.1'},
        {'Origin': 'null'},  # a sandboxed frame, or a file
        {'Origin': 'http://127.0.0.1:8000.elsewhere.example'},
        {'Origin': 'https://elsewhere.example', 'Sec-Fetch-Site': 'same-origin'},
        {'Origin': HERE, 'Sec-Fetch-Site': 'cross-site'},
        {'Origin': HERE, 'Sec-Fetch-Site': 'same-site'},  # the same name over plain HTTP, on the other default port
        {'Sec-Fetch-Site': 'cross-site'},
        {'Sec-Fetch-Site': 'same-site'},
    ],
)
def test_a_write_from_another_site_is_refused(client, headers):
    response = create(client, **headers)
    assert response.status_code == 403
    assert response.json() == {
        'detail': 'Refused: this request did not come from Recipeasy itself.',
        'code': 'cross_origin',
    }
    assert client.get('/api/recipes').json() == []


@pytest.mark.parametrize(
    'headers',
    [
        {'Origin': HERE, 'Sec-Fetch-Site': 'same-origin'},
        {'Origin': 'HTTP://127.0.0.1:8000'},
        # HTTPS ended at a proxy that does not say so: the host is still this one.
        {'Origin': 'https://127.0.0.1:8000'},
        # The Vite dev server passes the browser's own Host on (vite.config.ts).
        {'Origin': 'http://127.0.0.1:5173', 'Host': '127.0.0.1:5173', 'Sec-Fetch-Site': 'same-origin'},
        {'Sec-Fetch-Site': 'none'},
        {},  # curl, a script, the update scripts
    ],
)
def test_the_apps_own_writes_and_scripts_still_work(client, headers):
    assert create(client, **headers).status_code == 201


@pytest.mark.parametrize('method', ['PUT', 'PATCH', 'DELETE'])
def test_every_kind_of_write_is_checked(client, method):
    recipe = create(client).json()
    url = f'/api/recipes/{recipe["id"]}' + ('/steps/s/photos/p' if method == 'PATCH' else '')
    response = client.request(method, url, json={}, headers={'Origin': 'https://elsewhere.example'})
    assert (response.status_code, response.json()['code']) == (403, 'cross_origin')
    assert client.get(f'/api/recipes/{recipe["id"]}').json() == recipe


def test_a_read_from_another_site_is_answered_as_before(client):
    # The browser keeps the answer from the other site: the app sends no CORS headers.
    response = client.get('/api/recipes', headers={'Origin': 'https://elsewhere.example'})
    assert response.status_code == 200
    assert 'access-control-allow-origin' not in response.headers


# ---- the API's own pages ----


@pytest.mark.parametrize('path', ['/openapi.json', '/docs', '/redoc'])
def test_the_api_pages_need_sign_in_once_an_account_exists(data_dir, client, path):
    assert client.get(path).status_code == 200  # nobody signs in yet
    add_user(data_dir, *OWNER, role='owner')
    add_user(data_dir, *READER, role='reader')
    with https_client(create_app(data_dir=data_dir)) as signed_in:
        response = signed_in.get(path)
        assert response.status_code == 401
        assert response.json()['code'] == 'signed_out'
        sign_in(signed_in, READER)
        response = signed_in.get(path)
        assert response.status_code == 200
        if path != '/openapi.json':
            assert '/openapi.json' in response.text
