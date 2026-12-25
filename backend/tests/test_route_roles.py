"""Every route declares who may call it, and the declaration holds (#47). Generated from the app's own route table.

A route added later without `Owner`, `Reader` or `Public` fails the first test; one declared too loosely fails the
others, which call every route in the OpenAPI schema as nobody, as a reader and as the owner.
"""

import re
import uuid

import pytest
from accounts import OWNER, READER, add_user, https_client, sign_in
from fastapi.routing import APIRoute

from recipeasy.api import auth
from recipeasy.main import create_app

# Routes anyone may call: signing in, the session's state, the health check.
PUBLIC = {('POST', '/api/session'), ('GET', '/api/session'), ('GET', '/api/health')}
# Writes a reader may make: their own session, and a shopping list, which is a read sent as a POST.
READER_WRITES = {('DELETE', '/api/session'), ('PUT', '/api/session/password'), ('POST', '/api/shopping-list')}
# Reads only an owner may make: the export, the backups, imports (their drafts and untrusted originals), accounts,
# the models that read, what suggesting tags would cost, and what deleting a recipe would take.
OWNER_READS = re.compile(
    r'^/api/((export|backup/status|imports|users|model-usage|readers|tag-suggestions)(/|$)|recipes/[^/]+/deletion$)'
)
MARKERS = {auth.require_owner: 'owner', auth.require_reader: 'reader', auth.public: 'public'}


def api_routes(app) -> list[APIRoute]:
    """Every APIRoute the app serves, routers included."""
    found, stack = [], list(app.routes)
    while stack:
        route = stack.pop()
        if isinstance(route, APIRoute):
            found.append(route)
        elif hasattr(route, 'original_router'):  # FastAPI's included router
            stack.extend(route.original_router.routes)
    return found


@pytest.fixture(scope='module')
def app(tmp_path_factory):
    data_dir = tmp_path_factory.mktemp('roles') / 'data'
    add_user(data_dir, *OWNER, role='owner')
    add_user(data_dir, *READER, role='reader')
    return create_app(data_dir=data_dir)


def operations(app) -> list[tuple[str, str]]:
    schema = app.openapi()
    return sorted(
        (method.upper(), path) for path, item in schema['paths'].items() for method in item if path.startswith('/api')
    )


def code(response) -> str | None:
    body = response.json() if response.content else None
    return body.get('code') if isinstance(body, dict) else None


def concrete(path: str) -> str:
    return re.sub(r'\{[^}]+\}', lambda _: str(uuid.uuid4()), path)


def test_every_api_route_declares_exactly_one_role(app):
    routes = [route for route in api_routes(app) if route.path.startswith('/api')]
    assert len(routes) > 60  # the walk found the routers' routes, not only the app's own
    undeclared = {}
    for route in routes:
        declared = {MARKERS[d.call] for d in route.dependant.dependencies if d.call in MARKERS}
        if len(declared) != 1:
            undeclared[f'{sorted(route.methods)} {route.path}'] = declared
    assert undeclared == {}
    # The schema lists every one of them, so the calls below cover every route.
    assert len(operations(app)) == sum(len(route.methods) for route in routes)


def test_nobody_signed_in_gets_401_from_every_route_but_the_public_ones(app):
    with https_client(app) as client:
        for method, path in operations(app):
            response = client.request(method, concrete(path))
            if (method, path) in PUBLIC:
                assert response.status_code != 401, (method, path)
            else:
                assert (response.status_code, code(response)) == (401, 'signed_out'), (method, path)


def test_a_reader_is_refused_every_write_and_the_owners_reads(app):
    with https_client(app) as client:
        client.headers[auth.CSRF_HEADER] = sign_in(client, READER)
        for method, path in operations(app):
            if (method, path) in PUBLIC or (method, path) == ('DELETE', '/api/session'):
                continue
            response = client.request(method, concrete(path))
            owner_only = (method != 'GET' and (method, path) not in READER_WRITES) or (
                method == 'GET' and OWNER_READS.match(path)
            )
            if owner_only:
                assert (response.status_code, code(response)) == (403, 'role'), (method, path)
            else:
                assert response.status_code not in (401, 403), (method, path, response.text)


def test_the_owner_is_refused_nothing(app):
    with https_client(app) as client:
        client.headers[auth.CSRF_HEADER] = sign_in(client, OWNER)
        for method, path in operations(app):
            if path.startswith('/api/session'):
                continue  # signing out or changing the password here would end the session the loop uses
            response = client.request(method, concrete(path))
            assert response.status_code not in (401, 403), (method, path, response.text)


def test_every_write_checks_the_csrf_token_for_every_role(app):
    for account in (OWNER, READER):
        with https_client(app) as client:
            sign_in(client, account)  # no CSRF header set
            for method, path in operations(app):
                if method == 'GET' or (method, path) in PUBLIC:
                    continue
                response = client.request(method, concrete(path))
                assert (response.status_code, code(response)) == (403, 'csrf'), (account, method, path)


def test_the_variant_photo_routes_are_in_the_table_with_their_roles(app):
    # #176: covered by the calls above only if the walk finds them; a reader may look, only the owner may change.
    photo = '/api/recipes/{recipe_id}/variants/{variant_id}/photo'
    roles = {
        (method, route.path): {MARKERS[d.call] for d in route.dependant.dependencies if d.call in MARKERS}
        for route in api_routes(app)
        for method in route.methods
        if route.path == photo
    }
    assert roles == {('GET', photo): {'reader'}, ('PUT', photo): {'owner'}, ('DELETE', photo): {'owner'}}
    assert {('GET', photo), ('PUT', photo), ('DELETE', photo)} <= set(operations(app))
