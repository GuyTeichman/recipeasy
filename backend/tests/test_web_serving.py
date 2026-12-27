"""The built web app (web/dist) served by the backend, beside the API, with a fallback to the app shell (#50)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from recipeasy.config import Settings
from recipeasy.main import create_app

INDEX = '<!doctype html><title>Recipeasy shell</title>'
SCRIPT = 'console.log("app");'


@pytest.fixture
def dist(tmp_path) -> Path:
    """A stand-in for `npm run build` output: the shell, a hashed asset, the worker and the manifest."""
    dist = tmp_path / 'dist'
    (dist / 'assets').mkdir(parents=True)
    (dist / 'index.html').write_text(INDEX, encoding='utf-8')
    (dist / 'assets' / 'index-abc123.js').write_text(SCRIPT, encoding='utf-8')
    (dist / 'sw.js').write_text('self.skipWaiting();', encoding='utf-8')
    (dist / 'manifest.webmanifest').write_text('{"name": "Recipeasy"}', encoding='utf-8')
    (tmp_path / 'secret.txt').write_text('not for the web', encoding='utf-8')
    return dist


@pytest.fixture
def client(dist) -> TestClient:
    return TestClient(create_app(settings=Settings(web_dir=dist)))


def test_root_serves_the_app_shell_uncached(client):
    response = client.get('/')
    assert response.status_code == 200
    assert response.text == INDEX
    assert response.headers['content-type'].startswith('text/html')
    # The shell names the current hashed assets, so a browser must revalidate it or it keeps an old release.
    assert response.headers['cache-control'] == 'no-cache'


@pytest.mark.parametrize('path', ['/recipes/12', '/recipes/new', '/shopping-list', '/apiary', '/settings/'])
def test_a_client_route_gets_the_app_shell(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.text == INDEX


def test_a_hashed_asset_is_served_as_javascript_and_cached_for_good(client):
    response = client.get('/assets/index-abc123.js')
    assert response.status_code == 200
    assert response.text == SCRIPT
    # Never the Windows registry's guess (text/plain on some machines), which browsers refuse to run as a module.
    assert response.headers['content-type'].startswith('text/javascript')
    assert response.headers['cache-control'] == 'public, max-age=31536000, immutable'


def test_the_service_worker_and_manifest_are_served_with_their_types_and_revalidated(client):
    worker = client.get('/sw.js')
    assert worker.status_code == 200
    assert worker.headers['content-type'].startswith('text/javascript')
    assert worker.headers['cache-control'] == 'no-cache'
    manifest = client.get('/manifest.webmanifest')
    assert manifest.status_code == 200
    assert manifest.headers['content-type'].startswith('application/manifest+json')


def test_head_is_answered_like_get(client):
    response = client.head('/recipes/3')
    assert response.status_code == 200
    assert response.text == ''


def test_a_missing_file_is_404_not_the_shell(client):
    # An old page asking for a hashed asset of a previous release must fail, not run HTML as a script.
    response = client.get('/assets/index-old999.js')
    assert response.status_code == 404
    assert INDEX not in response.text


def test_the_api_still_answers(client):
    response = client.get('/api/health')
    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}


@pytest.mark.parametrize('path', ['/api', '/api/', '/api/no-such-thing', '/api/recipes/1/no-such-thing'])
def test_an_unknown_api_path_is_a_json_404_never_the_shell(client, path):
    response = client.get(path)
    assert response.status_code == 404
    assert response.headers['content-type'].startswith('application/json')
    assert INDEX not in response.text


@pytest.mark.parametrize('path', ['/docs', '/openapi.json'])
def test_fastapi_pages_are_not_shadowed(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert INDEX not in response.text


@pytest.mark.parametrize('path', ['/../secret.txt', '/%2e%2e/secret.txt', '/assets/..%2f..%2fsecret.txt'])
def test_nothing_outside_the_dist_folder_is_served(client, path):
    response = client.get(path)
    assert 'not for the web' not in response.text


def test_the_shell_is_not_in_the_openapi_schema(client):
    # A schema change would change the generated web client; the fallback is not part of the API.
    paths = client.get('/openapi.json').json()['paths']
    assert all(path.startswith('/api') for path in paths)


def test_without_a_build_only_the_api_is_served(tmp_path):
    client = TestClient(create_app(settings=Settings(web_dir=tmp_path / 'not-built')))
    assert client.get('/api/health').status_code == 200
    assert client.get('/').status_code == 404


def test_web_serving_is_off_when_the_web_dir_is_empty(dist, monkeypatch):
    # As the .env file says it: an empty value, read from the environment.
    monkeypatch.setenv('RECIPEASY_WEB_DIR', '')
    client = TestClient(create_app(settings=Settings()))
    assert client.get('/').status_code == 404


def test_the_api_answers_as_it_does_without_the_web_app(client):
    # The fallback runs only where no route matched at all, so the router's own answers are kept: a wrong method is
    # 405, and a trailing slash redirects to the route without it.
    wrong_method = client.get('/api/export/import')
    assert wrong_method.status_code == 405
    redirect = client.get('/api/recipes/', follow_redirects=False)
    assert redirect.status_code == 307
    assert redirect.headers['location'] == 'http://testserver/api/recipes'


def test_only_get_and_head_get_the_shell(client):
    assert client.post('/recipes/12').status_code in (404, 405)


# A NUL byte, a path over the cap, and one 300-byte name (too long for Linux, under the cap): each found on CI.
@pytest.mark.parametrize(
    'path', ['/%00', '/assets/a%00.js', '/' + 'x' * 5000, '/' + 'y' * 300 + '.js', '/con', '/aux.js']
)
def test_a_path_the_file_system_cannot_take_is_not_a_server_error(client, path):
    assert client.get(path).status_code in (200, 404)
