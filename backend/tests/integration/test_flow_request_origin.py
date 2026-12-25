"""The library from every documented way in, and from a page of another site (#356): without accounts, then with one.

The app runs behind uvicorn's own handling of a proxy's headers, with the options the server uses, listening on 8321.
"""

import pytest
from accounts import OWNER, add_user
from fastapi.testclient import TestClient
from flows import ok
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from recipeasy import main
from recipeasy.api import auth

SERVER = 'http://127.0.0.1:8321'
TAILNET = 'pantry.tail0abc.ts.net'


def browser(origin: str) -> dict[str, str]:
    """What a browser sends with a write from a page of `origin` to that same origin."""
    return {'Host': origin.partition('://')[2], 'Origin': origin, 'Sec-Fetch-Site': 'same-origin'}


def proxied(origin: str) -> dict[str, str]:
    """The same through a proxy on the host, as `tailscale serve` passes it on (addProxyForwardedHeaders in its
    ipn/ipnlocal/serve.go): the browser's own Host, and these three headers."""
    host = origin.partition('://')[2]
    forwarded = {'X-Forwarded-Host': host, 'X-Forwarded-Proto': 'https', 'X-Forwarded-For': '100.64.0.7'}
    return browser(origin) | forwarded


WAYS_IN = {
    'On the host': browser('http://127.0.0.1:8321'),
    'On the host, as localhost': browser('http://localhost:8321'),
    'A browser that sends no Sec-Fetch-Site': {'Origin': 'http://127.0.0.1:8321'},
    'Phone, through tailscale serve': proxied(f'https://{TAILNET}'),
    'Phone, through another proxy': proxied('https://recipes.example.com'),
    'Vite': browser('http://127.0.0.1:5173'),
    'A script': {},
}
ELSEWHERE = {
    'another site': ({'Origin': 'https://elsewhere.example', 'Sec-Fetch-Site': 'cross-site'}, 403),
    'another site, with no Origin': ({'Sec-Fetch-Site': 'cross-site'}, 403),
    'another program on the host': ({'Origin': 'http://127.0.0.1:9999', 'Sec-Fetch-Site': 'same-site'}, 403),
    'a name rebound to the host': (browser('http://elsewhere.example:8321'), 400),
    'the same, posing as a proxy': (proxied('http://elsewhere.example:8321'), 400),
}


@pytest.fixture
def server(app):
    behind_uvicorn = ProxyHeadersMiddleware(app, trusted_hosts=main.TRUSTED_PROXIES)
    with TestClient(behind_uvicorn, base_url=SERVER, client=('127.0.0.1', 50_000)) as client:
        yield client


def titles(server, headers) -> set[str]:
    return {recipe['title'] for recipe in ok(server.get('/api/recipes', headers=headers))}


def add_from_everywhere(server, signed_in) -> None:
    """Add a recipe by each way in and read it back there; then try from elsewhere, which adds nothing."""
    for name, way in WAYS_IN.items():
        headers = way | signed_in(way)
        recipe = ok(server.post('/api/recipes', json={'title': name}, headers=headers), 201)
        assert ok(server.get(f'/api/recipes/{recipe["id"]}', headers=headers))['title'] == name
    for name, (way, status) in ELSEWHERE.items():
        # Even with a session's cookie and token, which no such page has.
        headers = way | signed_in({})
        assert server.post('/api/recipes', json={'title': name}, headers=headers).status_code == status, name
        if status == 400:
            # A rebound page could read the answers too, so it gets none.
            assert server.get('/api/recipes', headers=headers).status_code == 400
    assert titles(server, signed_in({})) == set(WAYS_IN)


def test_without_accounts(server):
    add_from_everywhere(server, lambda way: {})


def test_with_an_account(server, data_dir):
    add_user(data_dir, *OWNER)
    credentials = dict(zip(('username', 'password'), OWNER, strict=True))

    def signed_in(way: dict[str, str]) -> dict[str, str]:
        response = server.post('/api/session', json=credentials, headers=way)
        token = ok(response)['csrf_token']
        cookie = response.headers['set-cookie'].partition(';')[0]  # by hand: Python's jar keeps it to HTTPS
        server.cookies.clear()
        return {'Cookie': cookie, auth.CSRF_HEADER: token}

    for name, (way, status) in ELSEWHERE.items():
        assert server.post('/api/session', json=credentials, headers=way).status_code == status, name
    add_from_everywhere(server, signed_in)
