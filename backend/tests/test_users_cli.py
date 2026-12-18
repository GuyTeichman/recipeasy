"""`recipeasy-user` (#47): accounts made on the server's own terminal, never over the network."""

import io

import pytest
from accounts import OWNER, add_user, https_client, sign_in
from fastapi.testclient import TestClient

from recipeasy import db, users_cli
from recipeasy.auth import passwords
from recipeasy.main import create_app
from recipeasy.repositories import users


@pytest.fixture
def data_dir(tmp_path):
    """A data dir the server has created its database in, as on a real install."""
    path = tmp_path / 'data'
    db.open_database(path).close()
    return path


def run(monkeypatch, argv, stdin=''):
    """Run the CLI with `stdin` piped in (not a terminal, so the password is read from it)."""
    monkeypatch.setattr('sys.stdin', io.StringIO(stdin))
    return users_cli.main(argv)


def stored(data_dir):
    conn = db.open_database(data_dir)
    try:
        return users.list_users(conn)
    finally:
        conn.close()


def test_adding_the_first_owner_switches_sign_in_on(monkeypatch, data_dir, capsys):
    app = create_app(data_dir=data_dir)
    with TestClient(app) as client:
        assert client.get('/api/recipes').status_code == 200

        code = run(monkeypatch, ['add', '--owner', 'Dana', '--data-dir', str(data_dir)], OWNER[1] + '\n')

        assert code == 0
        out = capsys.readouterr().out
        assert 'Created owner Dana' in out
        assert str((data_dir / db.DATABASE_FILENAME).resolve()) in out
        # The very next request, on the running app, needs a session.
        assert client.get('/api/recipes').status_code == 401
    [dana] = stored(data_dir)
    assert (dana.username, dana.role) == ('Dana', 'owner')
    assert passwords.verify_password(dana.password_hash, OWNER[1])
    with https_client(app) as client:
        sign_in(client, OWNER)


def test_the_first_account_must_be_an_owner(monkeypatch, data_dir, capsys):
    code = run(monkeypatch, ['add', 'Ezra', '--role', 'reader', '--data-dir', str(data_dir)], 'ezra reading password\n')
    assert code == 1
    assert 'the first account must be an owner' in capsys.readouterr().err
    assert stored(data_dir) == []


def test_adding_a_reader(monkeypatch, data_dir):
    add_user(data_dir, *OWNER)
    assert run(monkeypatch, ['add', 'Ezra', '--role', 'reader', '--data-dir', str(data_dir)], 'ezra reading pw!\n') == 0
    assert [(u.username, u.role) for u in stored(data_dir)] == [('Dana', 'owner'), ('Ezra', 'reader')]


@pytest.mark.parametrize(
    ('argv', 'stdin', 'message'),
    [
        (['add', '--owner', 'Dana'], 'short\n', 'at least 12 characters'),
        (['add', '--owner', 'Dana'], 'dana\n', 'at least 12 characters'),
        (['add', '--owner', 'a-long-username'], 'a-long-username\n', 'must not be the username'),
        (['add', '--owner', '   '], 'a long kitchen password\n', 'A username is required'),
        (['add', '--owner', 'Dana'], '', 'no password given'),
    ],
)
def test_add_refuses_what_the_rules_refuse(monkeypatch, data_dir, capsys, argv, stdin, message):
    assert run(monkeypatch, [*argv, '--data-dir', str(data_dir)], stdin) == 1
    assert message in capsys.readouterr().err
    assert stored(data_dir) == []


def test_a_taken_name_is_refused(monkeypatch, data_dir, capsys):
    add_user(data_dir, *OWNER)
    assert run(monkeypatch, ['add', '--owner', ' dana ', '--data-dir', str(data_dir)], 'another long password\n') == 1
    assert 'already an account named' in capsys.readouterr().err


def test_on_a_terminal_the_password_is_asked_twice_and_must_match(monkeypatch, data_dir, capsys):
    answers = iter(['a long kitchen password', 'a long kitchen passwore'])
    monkeypatch.setattr(users_cli, '_interactive', lambda: True)
    monkeypatch.setattr(users_cli.getpass, 'getpass', lambda prompt: next(answers))
    assert users_cli.main(['add', '--owner', 'Dana', '--data-dir', str(data_dir)]) == 1
    assert 'did not match' in capsys.readouterr().err
    assert stored(data_dir) == []


def test_passwd_resets_a_password_and_ends_every_session(monkeypatch, data_dir):
    add_user(data_dir, *OWNER)
    app = create_app(data_dir=data_dir)
    with https_client(app) as client:
        sign_in(client, OWNER)
        assert run(monkeypatch, ['passwd', 'dana', '--data-dir', str(data_dir)], 'a reset password here\n') == 0
        assert client.get('/api/recipes').status_code == 401
        sign_in(client, ('Dana', 'a reset password here'))


def test_passwd_for_an_unknown_name_fails(monkeypatch, data_dir, capsys):
    add_user(data_dir, *OWNER)
    assert run(monkeypatch, ['passwd', 'Nobody', '--data-dir', str(data_dir)], 'a reset password here\n') == 1
    assert 'no account named' in capsys.readouterr().err


def test_list_shows_names_and_roles_never_hashes(monkeypatch, data_dir, capsys):
    add_user(data_dir, *OWNER)
    add_user(data_dir, 'Ezra', 'ezra reading password', role='reader')
    assert run(monkeypatch, ['list', '--data-dir', str(data_dir)]) == 0
    out = capsys.readouterr().out
    assert 'Dana' in out and 'owner' in out and 'Ezra' in out and 'reader' in out
    assert '$argon2id$' not in out


@pytest.mark.parametrize('command', [['add', '--owner', 'Dana'], ['passwd', 'Dana'], ['list']])
def test_no_command_creates_a_database(monkeypatch, tmp_path, capsys, command):
    stray = tmp_path / 'typo'
    assert run(monkeypatch, [*command, '--data-dir', str(stray)], 'a long kitchen password\n') == 1
    assert 'no Recipeasy database' in capsys.readouterr().err
    assert not stray.exists()
