"""Migration 0020 (#47): the account and session tables, and an upgrade keeps version 19's data and needs no sign-in.

Version 19's data is written in plain SQL, as version 19 stored it, with an invented sample recipe.
"""

import shutil
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.main import create_app

HASH = '$argon2id$v=19$m=65536,t=3,p=4$c2FsdHNhbHQ$aGFzaGhhc2hoYXNoaGFzaA'


def migrated_to_version_19(path) -> sqlite3.Connection:
    """A database at `path`/recipeasy.db migrated with only the migrations that had shipped by version 19."""
    shipped = path / 'migrations-v19'
    shipped.mkdir(parents=True)
    for found in sorted(p for p in db.MIGRATIONS_DIR.glob('*.sql') if int(p.name[:4]) <= 19):
        shutil.copy(found, shipped / found.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, 20))
    return conn


def test_0020_upgrades_a_version_19_database_with_no_accounts_and_no_sign_in(tmp_path):
    conn = migrated_to_version_19(tmp_path)
    recipe = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO recipe (id, title, notes, created_at, updated_at) VALUES (?, 'Seed loaf', 'Proof overnight.', "
        "'2026-01-02T03:04:05.678Z', '2026-02-03T04:05:06.789Z')",
        (recipe,),
    )
    before = [tuple(row) for row in conn.execute('SELECT * FROM recipe')]

    assert db.migrate(conn)[0] == 20  # later migrations may follow

    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    assert [tuple(row) for row in conn.execute('SELECT * FROM recipe')] == before
    assert conn.execute('SELECT count(*) FROM app_user').fetchone()[0] == 0
    assert conn.execute('SELECT count(*) FROM user_session').fetchone()[0] == 0
    conn.close()

    # No accounts: every route answers without a cookie, as before 0020.
    with TestClient(create_app(data_dir=tmp_path)) as client:
        assert client.get(f'/api/recipes/{recipe}').json()['title'] == 'Seed loaf'
        assert client.get('/api/session').json() == {'auth_required': False, 'user': None, 'csrf_token': None}


def test_both_tables_are_strict(conn):
    rows = conn.execute(
        "SELECT name, strict FROM pragma_table_list WHERE name IN ('app_user', 'user_session')"
    ).fetchall()
    assert {name: strict for name, strict in rows} == {'app_user': 1, 'user_session': 1}


def _user(conn, *, username='dana', key=None, password_hash=HASH, role='owner', user_id=None):
    user_id = user_id or str(uuid.uuid4())
    conn.execute(
        'INSERT INTO app_user (id, username, username_key, password_hash, role) VALUES (?, ?, ?, ?, ?)',
        (user_id, username, key if key is not None else username.lower(), password_hash, role),
    )
    return user_id


@pytest.mark.parametrize(
    'override',
    [
        {'role': 'editor'},
        {'password_hash': '$2b$12$bcryptbcryptbcrypt'},  # only argon2id hashes
        {'password_hash': 'plain text password'},
        {'username': '   ', 'key': 'x'},
        {'username': 'x' * 65},
        {'key': ''},
        {'user_id': 'NOT-A-UUID-NOT-A-UUID-NOT-A-UUID-XXXX'},
    ],
)
def test_app_user_refuses_rows_the_app_never_writes(conn, override):
    with pytest.raises(sqlite3.IntegrityError):
        _user(conn, **override)


def test_username_keys_are_unique(conn):
    _user(conn, username='Dana', key='dana')
    with pytest.raises(sqlite3.IntegrityError):
        _user(conn, username='dana', key='dana')


def _session(conn, user_id, *, token_hash='a' * 64, csrf='b' * 43):
    conn.execute(
        'INSERT INTO user_session (token_hash, user_id, csrf_token, created_at, last_seen_at, expires_at) '
        "VALUES (?, ?, ?, '2026-12-01T00:00:00.000Z', '2026-12-01T00:00:00.000Z', '2026-12-31T00:00:00.000Z')",
        (token_hash, user_id, csrf),
    )


@pytest.mark.parametrize('token_hash', ['A' * 64, 'a' * 63, 'g' * 64])
def test_a_session_key_is_a_lowercase_hex_sha256(conn, token_hash):
    user_id = _user(conn)
    with pytest.raises(sqlite3.IntegrityError):
        _session(conn, user_id, token_hash=token_hash)


def test_deleting_a_user_deletes_their_sessions(conn):
    user_id = _user(conn)
    _session(conn, user_id)
    conn.execute('DELETE FROM app_user WHERE id = ?', (user_id,))
    assert conn.execute('SELECT count(*) FROM user_session').fetchone()[0] == 0
