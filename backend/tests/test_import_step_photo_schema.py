"""Migration 0030 (#310): an import's step photos; an upgrade keeps version 29's jobs as they were.

Version 29's data is written in plain SQL, as version 29 stored it, with invented sample content.
"""

import sqlite3
import uuid

import pytest
from test_import_photo_schema import DRAFT, PHOTO, insert, migrated_to

from recipeasy import db

OTHER = 'photos/fedcba9876543210fedcba9876543210.png'


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / db.DATABASE_FILENAME)
    db.migrate(connection)
    yield connection
    connection.close()


def add(conn, job_id, **overrides) -> str:
    values = {'id': str(uuid.uuid4()), 'import_job_id': job_id, 'path': PHOTO, 'best_guess': 0} | overrides
    conn.execute(
        f'INSERT INTO import_step_photo ({", ".join(values)}) VALUES ({", ".join("?" * len(values))})',
        tuple(values.values()),
    )
    return values['id']


def test_0030_keeps_every_job_of_a_version_29_database_and_gives_none_a_step_photo(tmp_path):
    conn = migrated_to(tmp_path, 29)
    insert(conn, draft=DRAFT, draft_version=1, photo=PHOTO, suggested_photo=OTHER)
    before = [tuple(row) for row in conn.execute('SELECT * FROM import_job')]

    assert db.migrate(conn)[0] == 30  # later migrations may follow

    after = [tuple(row)[: len(before[0])] for row in conn.execute('SELECT * FROM import_job')]
    assert after == before  # every column it had, unchanged
    assert conn.execute('SELECT count(*) FROM import_step_photo').fetchone()[0] == 0


def test_a_photo_is_offered_until_accepted_and_goes_with_its_import(conn):
    job = insert(conn)
    add(conn, job)
    row = conn.execute('SELECT * FROM import_step_photo').fetchone()
    assert (row['import_job_id'], row['path'], row['state'], row['best_guess']) == (job, PHOTO, 'offered', 0)
    assert row['created_at'].endswith('Z')
    conn.execute('DELETE FROM import_job WHERE id = ?', (job,))
    assert conn.execute('SELECT count(*) FROM import_step_photo').fetchone()[0] == 0


@pytest.mark.parametrize(
    'wrong',
    [
        {'path': '../recipeasy.db'},
        {'path': 'imports/0123456789abcdef0123456789abcdef.jpg'},
        {'path': 'photos/0123456789abcdef0123456789abcdef.gif'},
        {'path': 'photos/0123456789ABCDEF0123456789ABCDEF.jpg'},
        {'state': 'saved'},
        {'best_guess': 2},
        {'import_job_id': str(uuid.uuid4())},
        {'id': 'short'},
    ],
)
def test_a_row_off_the_rules_is_refused(conn, wrong):
    job = insert(conn)
    with pytest.raises(sqlite3.IntegrityError):
        add(conn, wrong.pop('import_job_id', job), **wrong)


def test_a_file_has_one_owner(conn):
    job = insert(conn)
    add(conn, job)
    with pytest.raises(sqlite3.IntegrityError):
        add(conn, job)
