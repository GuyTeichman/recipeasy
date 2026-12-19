"""Signing in and out, sessions, CSRF and roles over HTTP (#47). Accounts are invented; times come from a test clock.

Every test builds its accounts as the terminal does (recipeasy-user writes them straight to the database) and its
library through the API, signed in as the owner.
"""

import hashlib
import hmac
import io
import sqlite3
import zipfile
from datetime import UTC, datetime

import pytest
from accounts import ORIGIN, OWNER, READER, Clock, add_user, https_client, sign_in
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy import db
from recipeasy.api import auth
from recipeasy.auth import passwords
from recipeasy.config import Settings
from recipeasy.main import create_app, login_mode

UNKNOWN_BODY = {'detail': 'Wrong username or password.', 'code': 'signed_out'}


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / 'data'


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def app(data_dir, clock):
    add_user(data_dir, *OWNER, role='owner')
    add_user(data_dir, *READER, role='reader')
    application = create_app(data_dir=data_dir)
    application.state.clock = clock
    return application


@pytest.fixture
def owner(app):
    """A client signed in as the owner, sending its CSRF token on every request."""
    with https_client(app) as client:
        client.headers[auth.CSRF_HEADER] = sign_in(client, OWNER)
        yield client


@pytest.fixture
def reader(app):
    with https_client(app) as client:
        client.headers[auth.CSRF_HEADER] = sign_in(client, READER)
        yield client


def post_recipe(client, title='Quince tart'):
    response = client.post('/api/recipes', json={'title': title})
    assert response.status_code == 201, response.text
    return response.json()


def session_cookie(client: TestClient) -> str:
    return client.cookies[auth.COOKIE]


def with_cookie(app, token: str) -> TestClient:
    client = https_client(app)
    client.cookies.set(auth.COOKIE, token)
    return client


# ---- signing in ----


def test_signing_in_returns_the_account_and_a_csrf_token(app):
    with https_client(app) as client:
        response = client.post('/api/session', json={'username': ' dana ', 'password': OWNER[1]})
        assert response.status_code == 200
        body = response.json()
        assert body['auth_required'] is True
        assert (body['user']['username'], body['user']['role']) == ('Dana', 'owner')
        assert len(body['csrf_token']) == 43
        assert response.headers['cache-control'] == 'no-store'
        assert client.get('/api/session').json() == body


def test_the_session_cookie_is_host_prefixed_secure_httponly_lax_and_lasts_180_days_at_most(app):
    with https_client(app) as client:
        response = client.post('/api/session', json={'username': 'Dana', 'password': OWNER[1]})
    [cookie] = response.headers.get_list('set-cookie')
    name, *attributes = [part.strip() for part in cookie.split(';')]
    assert name.startswith('__Host-recipeasy_session=')
    attributes = {a.split('=')[0].lower(): (a.split('=', 1)[1] if '=' in a else True) for a in attributes}
    assert attributes == {
        'httponly': True,
        'max-age': str(180 * 24 * 3600),
        'path': '/',
        'samesite': 'lax',
        'secure': True,
    }


def test_only_the_cookies_sha256_is_stored(app, data_dir):
    with https_client(app) as client:
        sign_in(client, OWNER)
        token = session_cookie(client)
    conn = sqlite3.connect(data_dir / db.DATABASE_FILENAME)
    try:
        assert conn.execute('SELECT token_hash FROM user_session').fetchall() == [
            (hashlib.sha256(token.encode()).hexdigest(),)
        ]
        dump = '\n'.join(conn.iterdump())
    finally:
        conn.close()
    assert token not in dump


def test_a_wrong_password_and_an_unknown_name_get_the_same_401(app):
    with https_client(app) as client:
        wrong = client.post('/api/session', json={'username': 'Dana', 'password': 'not the password'})
        unknown = client.post('/api/session', json={'username': 'Nobody', 'password': 'not the password'})
    assert (wrong.status_code, unknown.status_code) == (401, 401)
    assert wrong.json() == unknown.json() == UNKNOWN_BODY
    assert auth.COOKIE not in wrong.headers.get('set-cookie', '')


def test_an_unknown_name_still_costs_a_password_check(app, monkeypatch):
    calls = []
    real = passwords.verify_dummy
    monkeypatch.setattr(passwords, 'verify_dummy', lambda password: calls.append(password) or real(password))
    with https_client(app) as client:
        client.post('/api/session', json={'username': 'Nobody', 'password': 'a guess at it'})
    assert calls == ['a guess at it']


def test_a_disabled_account_cannot_sign_in(app, data_dir):
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    conn.execute("UPDATE app_user SET disabled = 1 WHERE username = 'Ezra'")
    conn.close()
    with https_client(app) as client:
        response = client.post('/api/session', json={'username': 'Ezra', 'password': READER[1]})
    assert (response.status_code, response.json()) == (401, UNKNOWN_BODY)


def test_the_sixth_failure_in_15_minutes_waits_with_retry_after(app, clock):
    with https_client(app) as client:
        for _ in range(5):
            assert (
                client.post('/api/session', json={'username': 'Dana', 'password': 'a wrong guess'}).status_code == 401
            )
        locked = client.post('/api/session', json={'username': 'Dana', 'password': OWNER[1]})
        assert locked.status_code == 429
        assert locked.headers['retry-after'] == '30'
        clock.advance(seconds=30)
        assert client.post('/api/session', json={'username': 'Dana', 'password': OWNER[1]}).status_code == 200


def test_a_success_clears_the_names_count(app):
    # Four failures, a success, four more: the name's count restarted, so none of them is locked.
    with https_client(app) as client:
        for _ in range(4):
            client.post('/api/session', json={'username': 'Dana', 'password': 'a wrong guess'})
        sign_in(client, OWNER)
    with https_client(app, client=('10.0.0.9', 5000)) as other:  # another address: its own count
        for _ in range(4):
            assert other.post('/api/session', json={'username': 'Dana', 'password': 'a wrong guess'}).status_code == 401
        assert other.post('/api/session', json={'username': 'Dana', 'password': OWNER[1]}).status_code == 200


def test_signing_in_replaces_an_old_hash_with_one_at_todays_parameters(data_dir):
    weak = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(OWNER[1])
    conn = db.open_database(data_dir)
    conn.execute(
        'INSERT INTO app_user (id, username, username_key, password_hash, role) VALUES '
        "('0b5d3a3e-6f5c-4f0e-9d7a-1c2b3d4e5f60', 'Dana', 'dana', ?, 'owner')",
        (weak,),
    )
    conn.close()
    with https_client(create_app(data_dir=data_dir)) as client:
        sign_in(client, OWNER)
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    stored = conn.execute('SELECT password_hash FROM app_user').fetchone()[0]
    conn.close()
    assert stored.startswith('$argon2id$v=19$m=65536,t=3,p=4$')
    assert passwords.verify_password(stored, OWNER[1])


def test_signing_in_never_adopts_the_session_a_request_carried(app):
    # Session fixation: a cookie planted on the device before sign-in (here, the reader's own live session) is ended,
    # and the sign-in gets a token of its own.
    with https_client(app) as client:
        sign_in(client, READER)
        planted = session_cookie(client)
        sign_in(client, OWNER)
        fresh = session_cookie(client)
    assert fresh != planted
    with with_cookie(app, planted) as stale:
        assert stale.get('/api/recipes').status_code == 401
    with with_cookie(app, fresh) as client:
        assert client.get('/api/session').json()['user']['username'] == 'Dana'


def test_a_made_up_cookie_is_not_a_session(app):
    with with_cookie(app, 'made-up-token-of-the-right-length-0123456789a') as client:
        response = client.get('/api/recipes')
    assert (response.status_code, response.json()['code']) == (401, 'signed_out')


def test_sign_in_over_plain_http_from_another_machine_is_refused(app):
    with TestClient(app, base_url='http://192.168.1.50:8321', client=('192.168.1.23', 5000)) as client:
        response = client.post('/api/session', json={'username': 'Dana', 'password': OWNER[1]})
    assert (response.status_code, response.json()['code']) == (403, 'insecure')


def test_sign_in_over_plain_http_on_the_host_itself_works(app):
    # The host's own http://127.0.0.1 always works (ADR-0005); browsers keep the Secure cookie there (deploy.md).
    with TestClient(app, base_url='http://127.0.0.1:8321', client=('127.0.0.1', 5000)) as client:
        response = client.post('/api/session', json={'username': 'Dana', 'password': OWNER[1]})
    assert response.status_code == 200
    assert 'Secure' in response.headers['set-cookie']


def test_a_cross_origin_sign_in_is_refused(app):
    with https_client(app) as client:
        response = client.post(
            '/api/session', json={'username': 'Dana', 'password': OWNER[1]}, headers={'Origin': 'https://evil.test'}
        )
    assert (response.status_code, response.json()['code']) == (403, 'cross_origin')


# ---- sessions ----


def test_signed_out_the_session_state_says_sign_in_is_needed(app):
    with https_client(app) as client:
        assert client.get('/api/session').json() == {'auth_required': True, 'user': None, 'csrf_token': None}
        assert client.get('/api/recipes').status_code == 401


def test_a_session_ends_after_30_idle_days(owner, clock):
    clock.advance(days=29, hours=23)
    assert owner.get('/api/recipes').status_code == 200
    clock.advance(days=30)
    response = owner.get('/api/recipes')
    assert (response.status_code, response.json()['code']) == (401, 'signed_out')


def test_use_keeps_a_session_alive_but_not_past_180_days(owner, clock):
    for _ in range(6):  # days 29, 58, … 174
        clock.advance(days=29)
        assert owner.get('/api/recipes').status_code == 200
    clock.advance(days=6)  # day 180
    assert owner.get('/api/recipes').status_code == 401


def test_signing_out_ends_the_session_on_the_server(app, owner):
    token = session_cookie(owner)
    response = owner.delete('/api/session')
    assert response.status_code == 204
    assert 'Max-Age=0' in response.headers['set-cookie'] or 'expires=' in response.headers['set-cookie'].lower()
    with with_cookie(app, token) as replay:
        assert replay.get('/api/recipes').status_code == 401


def test_changing_your_password_ends_your_other_sessions_and_keeps_this_one(app, owner):
    with https_client(app) as phone:
        sign_in(phone, OWNER)
        response = owner.put('/api/session/password', json={'current': OWNER[1], 'new': 'a brand new password'})
        assert response.status_code == 204
        assert owner.get('/api/recipes').status_code == 200
        assert phone.get('/api/recipes').status_code == 401
    with https_client(app) as client:
        old = client.post('/api/session', json={'username': 'Dana', 'password': OWNER[1]})
        assert old.status_code == 401
        sign_in(client, ('Dana', 'a brand new password'))


def test_a_password_change_needs_the_current_password_and_a_valid_new_one(owner):
    wrong = owner.put('/api/session/password', json={'current': 'not my password', 'new': 'a brand new password'})
    assert wrong.status_code == 422
    assert wrong.json()['detail'][0]['loc'] == ['body', 'current']
    short = owner.put('/api/session/password', json={'current': OWNER[1], 'new': 'too short'})
    assert short.status_code == 422
    assert short.json()['detail'][0]['loc'] == ['body', 'new']


def test_a_reader_may_change_their_own_password(reader):
    response = reader.put('/api/session/password', json={'current': READER[1], 'new': 'ezra has a new one'})
    assert response.status_code == 204


def test_a_session_revoked_from_the_terminal_stops_working(app, owner, data_dir):
    from recipeasy.repositories import users

    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    dana = users.user_by_username(conn, 'Dana')
    users.set_password(
        conn, dana.id, passwords.hash_password('reset by the owner'), keep_token=None, now=datetime.now(UTC)
    )
    conn.close()
    assert owner.get('/api/recipes').status_code == 401


# ---- CSRF ----


def test_a_write_without_the_csrf_token_is_refused(owner):
    del owner.headers[auth.CSRF_HEADER]
    response = owner.post('/api/recipes', json={'title': 'Quince tart'})
    assert (response.status_code, response.json()['code']) == (403, 'csrf')


def test_a_write_with_another_sessions_token_is_refused(app, owner):
    with https_client(app) as other:
        other_token = sign_in(other, OWNER)
    owner.headers[auth.CSRF_HEADER] = other_token
    response = owner.post('/api/recipes', json={'title': 'Quince tart'})
    assert (response.status_code, response.json()['code']) == (403, 'csrf')


@pytest.mark.parametrize(
    'headers',
    [
        {'Origin': 'http://evil.lan'},
        {'Origin': 'http://recipeasy.test'},  # the same host over plain HTTP is another origin
        {'Origin': 'null'},
        {'Sec-Fetch-Site': 'cross-site'},
        {'Sec-Fetch-Site': 'same-site'},
    ],
)
def test_a_cross_origin_write_is_refused_even_with_the_token(owner, headers):
    response = owner.post('/api/recipes', json={'title': 'Quince tart'}, headers=headers)
    assert (response.status_code, response.json()['code']) == (403, 'cross_origin')


def test_a_same_origin_write_with_the_token_is_stored(owner):
    response = owner.post(
        '/api/recipes', json={'title': 'Quince tart'}, headers={'Origin': ORIGIN, 'Sec-Fetch-Site': 'same-origin'}
    )
    assert response.status_code == 201


def test_a_multipart_photo_upload_follows_the_same_rules(owner):
    recipe = post_recipe(owner)
    jpeg = encode(Image.new('RGB', (32, 24), 'red'), 'JPEG')
    files = {'file': ('photo.jpg', jpeg, 'image/jpeg')}
    token = owner.headers.pop(auth.CSRF_HEADER)
    refused = owner.put(f'/api/recipes/{recipe["id"]}/photo', files=files)
    assert (refused.status_code, refused.json()['code']) == (403, 'csrf')
    cross = owner.put(
        f'/api/recipes/{recipe["id"]}/photo',
        files=files,
        headers={auth.CSRF_HEADER: token, 'Origin': 'http://evil.lan'},
    )
    assert cross.status_code == 403
    stored = owner.put(f'/api/recipes/{recipe["id"]}/photo', files=files, headers={auth.CSRF_HEADER: token})
    assert stored.status_code == 200


def test_the_csrf_token_is_compared_in_constant_time(owner, monkeypatch):
    compared = []
    real = hmac.compare_digest
    monkeypatch.setattr(auth.hmac, 'compare_digest', lambda a, b: compared.append((a, b)) or real(a, b))
    token = owner.headers[auth.CSRF_HEADER]
    post_recipe(owner)
    assert compared == [(token.encode(), token.encode())]


def test_reads_need_no_csrf_token(owner):
    del owner.headers[auth.CSRF_HEADER]
    assert owner.get('/api/recipes').status_code == 200


# ---- roles ----


def test_a_reader_reads_everything_a_cook_looks_at(owner, reader):
    recipe = post_recipe(owner, 'Seed loaf')
    jpeg = encode(Image.new('RGB', (32, 24), 'red'), 'JPEG')
    assert owner.put(f'/api/recipes/{recipe["id"]}/photo', files={'file': ('p.jpg', jpeg, 'image/jpeg')}).is_success
    for path in (
        '/api/recipes',
        f'/api/recipes/{recipe["id"]}',
        f'/api/recipes/{recipe["id"]}/view',
        f'/api/recipes/{recipe["id"]}/photo',
        '/api/search?q=seed',
        '/api/ingredients',
        '/api/settings/kitchen-region',
    ):
        assert reader.get(path).status_code == 200, path
    shopping = reader.post('/api/shopping-list', json={'recipes': [{'recipe_id': recipe['id']}]})
    assert shopping.status_code == 200, shopping.text


@pytest.mark.parametrize(
    ('method', 'path', 'body'),
    [
        ('post', '/api/recipes', {'title': 'Quince tart'}),
        ('put', '/api/settings/kitniyot', {'on': False}),
        ('get', '/api/export', None),
        ('get', '/api/backup/status', None),
        ('post', '/api/imports/url', {'url': 'https://example.com/recipe'}),
        ('get', '/api/imports', None),
    ],
)
def test_a_reader_is_refused_writes_exports_backups_and_imports(reader, method, path, body):
    response = getattr(reader, method)(path, **({'json': body} if body is not None else {}))
    assert (response.status_code, response.json()['code']) == (403, 'role')


# ---- no accounts, and RECIPEASY_REQUIRE_LOGIN ----


def test_with_no_accounts_nothing_needs_a_session(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as client:
        assert client.get('/api/session').json() == {'auth_required': False, 'user': None, 'csrf_token': None}
        assert client.post('/api/recipes', json={'title': 'Quince tart'}).status_code == 201
        assert client.get('/api/export').status_code == 200
        assert client.delete('/api/session').status_code == 204
    with https_client(create_app(data_dir=data_dir)) as client:
        response = client.post('/api/session', json={'username': 'Dana', 'password': OWNER[1]})
        assert (response.status_code, response.json()) == (401, UNKNOWN_BODY)


def test_require_login_with_no_accounts_refuses_everything(data_dir, monkeypatch):
    monkeypatch.setenv('RECIPEASY_REQUIRE_LOGIN', '1')
    with https_client(create_app(data_dir=data_dir)) as client:
        assert client.get('/api/session').json() == {'auth_required': True, 'user': None, 'csrf_token': None}
        assert client.get('/api/recipes').status_code == 401
        assert client.post('/api/recipes', json={'title': 'Quince tart'}).status_code == 401
        assert client.post('/api/session', json={'username': 'Dana', 'password': OWNER[1]}).status_code == 401
        assert client.get('/api/health').status_code == 200


def test_require_login_with_no_accounts_will_not_start(data_dir, monkeypatch):
    monkeypatch.setenv('RECIPEASY_REQUIRE_LOGIN', 'true')
    monkeypatch.setenv('RECIPEASY_DATA_DIR', str(data_dir))
    assert login_mode(Settings()) is None
    add_user(data_dir, *OWNER)
    assert login_mode(Settings()) == 'Sign-in required: 1 account(s).'


def test_start_up_says_when_no_sign_in_is_needed(data_dir, monkeypatch):
    monkeypatch.setenv('RECIPEASY_DATA_DIR', str(data_dir))
    assert login_mode(Settings()).startswith('No accounts: anyone who can reach this server can use it')


def test_expired_sessions_are_deleted_at_start_up(app, data_dir, clock):
    with https_client(app) as client:
        sign_in(client, OWNER)
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    conn.execute("UPDATE user_session SET expires_at = '2000-01-01T00:00:00.000Z'")
    conn.close()
    create_app(data_dir=data_dir)
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    assert conn.execute('SELECT count(*) FROM user_session').fetchone()[0] == 0
    conn.close()


# ---- export and import (#49) ----


def test_an_export_holds_no_accounts_and_importing_one_keeps_this_installs(app, owner, data_dir, tmp_path):
    # Accounts belong to one install: an export is shared or restored elsewhere, so it never carries them, and an
    # import into a fresh install leaves the accounts made there on its terminal as they were.
    post_recipe(owner, 'Seed loaf')
    exported = owner.get('/api/export')
    assert exported.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        everything = b''.join(archive.read(name) for name in archive.namelist())
    for secret in (b'Dana', b'Ezra', b'$argon2id$', b'app_user', b'user_session'):
        assert secret not in everything

    target = tmp_path / 'target'
    add_user(target, 'Noa', 'noa owner password', role='owner')
    with https_client(create_app(data_dir=target)) as client:
        client.headers[auth.CSRF_HEADER] = sign_in(client, ('Noa', 'noa owner password'))
        response = client.post(
            '/api/export/import', files={'file': ('export.zip', exported.content, 'application/zip')}
        )
        assert response.status_code == 201, response.text
        assert [r['title'] for r in client.get('/api/recipes').json()] == ['Seed loaf']
        assert client.get('/api/session').json()['user']['username'] == 'Noa'


def test_password_checks_past_the_limit_wait_then_get_429_and_count_as_no_guess(app, monkeypatch):
    # Each argon2 check holds 64 MiB; a burst must not run them all at once, nor slip guesses past the rate limit.
    monkeypatch.setattr(auth, 'PASSWORD_CHECK_WAIT_S', 0.01)
    for _ in range(auth.MAX_PASSWORD_CHECKS):
        assert app.state.password_checks.acquire(blocking=False)  # every slot taken by checks in flight
    with https_client(app) as client:
        for _ in range(6):
            busy = client.post('/api/session', json={'username': 'Dana', 'password': 'a wrong guess'})
            assert (busy.status_code, busy.json()['code'], busy.headers['retry-after']) == (429, 'busy', '1')
        for _ in range(auth.MAX_PASSWORD_CHECKS):
            app.state.password_checks.release()
        # None of the six was checked, so none counted against the name.
        sign_in(client, OWNER)
