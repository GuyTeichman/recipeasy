"""Which names the server answers to (#356): a page of another site must not reach it under a name of its own (DNS
rebinding), and no documented way in (docs/deploy.md) may be locked out, with nothing new to set."""

import pytest
from accounts import OWNER, add_user
from fastapi.testclient import TestClient
from pydantic import ValidationError

from recipeasy.config import Settings
from recipeasy.main import create_app

# As uvicorn reports the socket a request came in on: Recipeasy itself listens on 8321.
HERE = 'http://127.0.0.1:8321'

ANSWERED = {
    'the host itself': '127.0.0.1:8321',
    'the host itself, by name': 'localhost:8321',
    'the host itself, in full': 'LOCALHOST.:8321',
    'the host itself, over IPv6': '[::1]:8321',
    'the development server (Vite)': '127.0.0.1:5173',
    'its built preview': '127.0.0.1:4173',
    'tailscale serve': 'pantry.tail0abc.ts.net',
    'tailscale serve on another port': 'pantry.tail0abc.ts.net:8443',
    'tailscale serve on the same port number': 'pantry.tail0abc.ts.net:8321',
    'a machine name alone': 'pantry:8321',
    'an address on the home network': '192.168.1.50:8321',
    'a name the router gives': 'recipeasy.home.arpa:8321',
    'a name the machine announces': 'pantry.local:8321',
    'another proxy, under a domain of your own': 'recipes.example.com',
    'another proxy on a port of its own': 'recipes.example.com:8443',
}
REFUSED = {
    'rebound to this machine': 'elsewhere.example:8321',
    'in capitals, fully qualified': 'ELSEWHERE.EXAMPLE.:8321',
    'an address at the front': '127.0.0.1.elsewhere.example:8321',
    'a safe name at the front': 'localhost.elsewhere.example:8321',
    'the end of a safe name without its dot': 'notts.net:8321',
    'the bare domain of the tailnets': 'ts.net:8321',
    'a user name in front': 'elsewhere.example@127.0.0.1:8321',
    'not a port': '127.0.0.1:x',
    'nothing': '',
}


@pytest.fixture(params=['no accounts', 'accounts'])
def client(request, data_dir):
    """The app without accounts, and with one: the name is checked before anyone is asked to sign in."""
    app = create_app(data_dir=data_dir)
    if request.param == 'accounts':
        add_user(data_dir, *OWNER)
    return TestClient(app, base_url=HERE)


@pytest.mark.parametrize('host', ANSWERED.values(), ids=ANSWERED.keys())
def test_every_documented_way_in_is_answered(client, host):
    assert client.get('/api/health', headers={'Host': host}).json() == {'status': 'ok'}


@pytest.mark.parametrize('host', REFUSED.values(), ids=REFUSED.keys())
def test_any_other_name_is_refused_whatever_it_asks_for(client, host):
    for path in ('/api/health', '/api/recipes', '/api/session', '/docs', '/openapi.json', '/', '/recipes/12'):
        response = client.get(path, headers={'Host': host})
        assert response.status_code == 400, path
        assert 'RECIPEASY_ALLOWED_HOSTS' in response.json()['detail']


def test_a_rebound_page_changes_nothing(data_dir):
    # Its Origin is the name it was opened under, so the check of where a write comes from finds nothing wrong.
    client = TestClient(create_app(data_dir=data_dir), base_url=HERE)
    rebound = {'Host': 'elsewhere.example:8321', 'Origin': 'http://elsewhere.example:8321'}
    rebound['Sec-Fetch-Site'] = 'same-origin'
    # What a page may send of its own accord does not make it a proxy.
    rebound |= {'X-Forwarded-Host': 'pantry.tail0abc.ts.net', 'X-Forwarded-Proto': 'https'}
    assert client.post('/api/recipes', json={'title': 'Invented flapjacks'}, headers=rebound).status_code == 400
    assert client.get('/api/recipes').json() == []


def test_the_refusal_says_which_name_and_which_setting(data_dir, caplog):
    client = TestClient(create_app(data_dir=data_dir), base_url=HERE)
    response = client.get('/', headers={'Host': 'recipes.example.com:8321'})
    assert response.json() == {
        'detail': 'Recipeasy does not answer to the name "recipes.example.com". If it is an address of your own for '
        'Recipeasy, add it to RECIPEASY_ALLOWED_HOSTS in the .env file on the server, and restart Recipeasy.'
    }
    assert "Refused a request for the host 'recipes.example.com:8321'" in caplog.text


def test_on_port_80_a_name_without_a_port_came_straight_here(data_dir):
    client = TestClient(create_app(data_dir=data_dir), base_url='http://127.0.0.1')
    assert client.get('/api/health', headers={'Host': 'elsewhere.example'}).status_code == 400
    assert client.get('/api/health', headers={'Host': 'pantry.tail0abc.ts.net'}).status_code == 200


def test_names_in_the_setting_are_answered_too(data_dir, monkeypatch):
    # Read from the environment as the server reads it, so the names are cleaned as typed in the .env file.
    monkeypatch.setenv('RECIPEASY_ALLOWED_HOSTS', ' Recipes.example.com, pantry.lan. ,')
    client = TestClient(create_app(data_dir=data_dir, settings=Settings()), base_url=HERE)
    statuses = {
        host: client.get('/api/health', headers={'Host': f'{host}:8321'}).status_code
        for host in ('recipes.example.com', 'pantry.lan', '127.0.0.1', 'www.recipes.example.com', 'elsewhere.example')
    }
    assert statuses == {
        'recipes.example.com': 200,
        'pantry.lan': 200,
        '127.0.0.1': 200,
        'www.recipes.example.com': 400,
        'elsewhere.example': 400,
    }


def test_the_name_it_listens_on_is_answered(data_dir):
    client = TestClient(create_app(data_dir=data_dir, settings=Settings(host='pantry.example.com')), base_url=HERE)
    assert client.get('/api/health', headers={'Host': 'pantry.example.com:8321'}).status_code == 200


@pytest.mark.parametrize(
    'value', ['*', 'https://recipes.example.com', 'recipes.example.com:8321', 'a.example b.example']
)
def test_the_setting_takes_plain_names_only(monkeypatch, value):
    monkeypatch.setenv('RECIPEASY_ALLOWED_HOSTS', value)
    with pytest.raises(ValidationError, match='RECIPEASY_ALLOWED_HOSTS'):
        Settings(_env_file=None)


@pytest.mark.parametrize('value', [None, '', '  '])
def test_the_setting_may_be_unset_or_empty(monkeypatch, value):
    if value is not None:
        monkeypatch.setenv('RECIPEASY_ALLOWED_HOSTS', value)
    assert Settings(_env_file=None).allowed_hosts == ()


def test_a_request_without_a_host_is_answered(data_dir):
    """A script speaking HTTP/1.0 sends none; every browser sends one. The test client always does, so take it off."""
    app = create_app(data_dir=data_dir)

    async def without_host(scope, receive, send):
        if scope['type'] == 'http':
            scope = {**scope, 'headers': [(k, v) for k, v in scope['headers'] if k != b'host']}
        await app(scope, receive, send)

    assert TestClient(without_host, base_url=HERE).get('/api/health').status_code == 200


def test_the_name_is_checked_before_the_body_is_measured(data_dir):
    client = TestClient(create_app(data_dir=data_dir), base_url=HERE)
    too_big = b'x' * 20_000_000
    assert client.post('/api/recipes', content=too_big).status_code == 413
    refused = client.post('/api/recipes', content=too_big, headers={'Host': 'elsewhere.example:8321'})
    assert refused.status_code == 400
