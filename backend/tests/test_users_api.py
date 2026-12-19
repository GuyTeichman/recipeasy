"""The owner's account routes (#47, PR C): /api/users. Accounts are invented."""

import pytest
from accounts import OWNER, READER, Clock, add_user, https_client, sign_in

from recipeasy.api import auth
from recipeasy.main import create_app


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / 'data'


@pytest.fixture
def app(data_dir):
    add_user(data_dir, *OWNER, role='owner')
    add_user(data_dir, *READER, role='reader')
    application = create_app(data_dir=data_dir)
    application.state.clock = Clock()
    return application


@pytest.fixture
def owner(app):
    with https_client(app) as client:
        client.headers[auth.CSRF_HEADER] = sign_in(client, OWNER)
        yield client


def by_name(client):
    return {u['username']: u for u in client.get('/api/users').json()}


def test_the_list_shows_roles_sessions_and_last_use_never_hashes(owner):
    response = owner.get('/api/users')
    assert response.status_code == 200
    assert '$argon2id$' not in response.text
    accounts = by_name(owner)
    assert set(accounts) == {'Dana', 'Ezra'}
    assert accounts['Dana']['role'] == 'owner' and accounts['Dana']['sessions'] == 1
    assert accounts['Dana']['last_seen_at'] == '2026-12-18T09:00:00Z'
    assert accounts['Dana']['is_you'] is True and accounts['Ezra']['is_you'] is False
    assert (accounts['Ezra']['sessions'], accounts['Ezra']['last_seen_at'], accounts['Ezra']['disabled']) == (
        0,
        None,
        False,
    )


def test_creating_an_account_that_can_then_sign_in(app, owner):
    response = owner.post('/api/users', json={'username': 'Noa', 'password': 'noa reading password', 'role': 'reader'})
    assert response.status_code == 201
    assert (response.json()['username'], response.json()['role']) == ('Noa', 'reader')
    with https_client(app) as client:
        sign_in(client, ('noa', 'noa reading password'))


@pytest.mark.parametrize(
    ('body', 'status', 'where'),
    [
        ({'username': 'ezra', 'password': 'another long one', 'role': 'reader'}, 409, None),
        ({'username': 'Noa', 'password': 'too short', 'role': 'reader'}, 422, 'password'),
        ({'username': '  ', 'password': 'a long enough one', 'role': 'reader'}, 422, 'username'),
        ({'username': 'Noa', 'password': 'a long enough one', 'role': 'editor'}, 422, 'role'),
    ],
)
def test_creating_refuses_a_taken_name_a_weak_password_and_unknown_roles(owner, body, status, where):
    response = owner.post('/api/users', json=body)
    assert response.status_code == status, response.text
    if where:
        assert response.json()['detail'][0]['loc'][-1] == where


def test_a_reset_disable_or_delete_signs_the_account_out(app, owner):
    ezra_id = by_name(owner)['Ezra']['id']
    for change in ({'password': 'a password reset by dana'}, {'disabled': True}):
        with https_client(app) as ezra:
            sign_in(ezra, READER if 'password' in change else ('Ezra', 'a password reset by dana'))
            owner.patch(f'/api/users/{ezra_id}', json={'disabled': False})
            assert owner.patch(f'/api/users/{ezra_id}', json=change).status_code == 200
            assert ezra.get('/api/recipes').status_code == 401
    assert by_name(owner)['Ezra']['disabled'] is True
    with https_client(app) as ezra:
        response = ezra.post('/api/session', json={'username': 'Ezra', 'password': 'a password reset by dana'})
        assert response.status_code == 401
    assert owner.delete(f'/api/users/{ezra_id}').status_code == 204
    assert set(by_name(owner)) == {'Dana'}


def test_a_new_role_applies_from_the_next_request(app, owner):
    ezra_id = by_name(owner)['Ezra']['id']
    with https_client(app) as ezra:
        ezra.headers[auth.CSRF_HEADER] = sign_in(ezra, READER)
        assert ezra.post('/api/recipes', json={'title': 'Quince tart'}).status_code == 403
        assert owner.patch(f'/api/users/{ezra_id}', json={'role': 'owner'}).json()['role'] == 'owner'
        assert ezra.post('/api/recipes', json={'title': 'Quince tart'}).status_code == 201


@pytest.mark.parametrize('change', [{'role': 'reader'}, {'disabled': True}, None])
def test_the_last_owner_stays_409(owner, change):
    dana_id = by_name(owner)['Dana']['id']
    response = (
        owner.delete(f'/api/users/{dana_id}') if change is None else owner.patch(f'/api/users/{dana_id}', json=change)
    )
    assert response.status_code == 409
    assert 'only owner' in response.json()['detail']
    assert by_name(owner)['Dana']['role'] == 'owner'


def test_an_unknown_account_is_404(owner):
    missing = '00000000-0000-4000-8000-000000000000'
    assert owner.patch(f'/api/users/{missing}', json={'role': 'reader'}).status_code == 404
    assert owner.delete(f'/api/users/{missing}').status_code == 404


def test_a_patch_with_nothing_to_change_is_refused(owner):
    ezra_id = by_name(owner)['Ezra']['id']
    assert owner.patch(f'/api/users/{ezra_id}', json={}).status_code == 422


def test_a_reader_may_not_list_or_change_accounts(app):
    with https_client(app) as ezra:
        ezra.headers[auth.CSRF_HEADER] = sign_in(ezra, READER)
        assert ezra.get('/api/users').status_code == 403
        body = {'username': 'Mallory', 'password': 'a long enough one', 'role': 'owner'}
        assert ezra.post('/api/users', json=body).json()['code'] == 'role'


def test_resetting_your_own_password_keeps_this_device_signed_in(app, owner):
    dana_id = by_name(owner)['Dana']['id']
    with https_client(app) as laptop:
        sign_in(laptop, OWNER)
        assert owner.patch(f'/api/users/{dana_id}', json={'password': 'a new kitchen password'}).status_code == 200
        assert laptop.get('/api/recipes').status_code == 401
    assert owner.get('/api/recipes').status_code == 200


def test_with_no_accounts_nobody_can_make_one_over_the_network(tmp_path):
    application = create_app(data_dir=tmp_path / 'empty')
    with https_client(application) as anyone:
        for role in ('owner', 'reader'):
            response = anyone.post(
                '/api/users', json={'username': 'Mallory', 'password': 'a long enough one', 'role': role}
            )
            assert response.status_code == 409, response.text
            assert 'recipeasy-user' in response.json()['detail']
        assert anyone.get('/api/session').json()['auth_required'] is False


def test_an_empty_password_is_refused_not_ignored(owner):
    ezra_id = by_name(owner)['Ezra']['id']
    response = owner.patch(f'/api/users/{ezra_id}', json={'password': ''})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'][-1] == 'password'
