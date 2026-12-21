"""Migration 0025 (#220): an import in review may be offered a photo; an upgrade keeps version 24's jobs as they were.

Version 24's data is written in plain SQL, as version 24 stored it, with invented sample content.
"""

import sqlite3
import uuid

import pytest
from test_import_photo_schema import DRAFT, ORIGINAL, PHOTO, insert, migrated_to

from recipeasy import db

OFFERED = 'photos/fedcba9876543210fedcba9876543210.png'


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / db.DATABASE_FILENAME)
    db.migrate(connection)
    yield connection
    connection.close()


def test_0025_keeps_every_job_of_a_version_24_database_and_offers_none_a_photo(tmp_path):
    conn = migrated_to(tmp_path, 24)
    insert(conn, draft=DRAFT, draft_version=1, photo=PHOTO, created_at='2026-01-02T03:04:05.678Z')
    recipe_id = str(uuid.uuid4())
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Invented lemon loaf')", (recipe_id,))
    insert(conn, status='saved', recipe_id=recipe_id, original_path=ORIGINAL.replace('0123', '4567'))
    before = [tuple(row) for row in conn.execute('SELECT * FROM import_job ORDER BY id')]

    assert db.migrate(conn)[0] == 25  # later migrations may follow

    after = conn.execute('SELECT * FROM import_job ORDER BY id').fetchall()
    assert [tuple(row)[: len(before[0])] for row in after] == before  # every column it had, unchanged
    assert [(row['suggested_photo'], row['suggested_photo_note']) for row in after] == [(None, None)] * 2


def test_a_job_in_review_may_be_offered_a_photo_of_the_stored_shape_and_a_note(conn):
    job = insert(conn, photo=PHOTO, suggested_photo=OFFERED)
    other = insert(
        conn,
        suggested_photo_note='The page photo could not be offered.',
        original_path=ORIGINAL.replace('0123', '89ab'),
    )
    read = 'SELECT suggested_photo, suggested_photo_note FROM import_job WHERE id = ?'
    assert tuple(conn.execute(read, (job,)).fetchone()) == (OFFERED, None)
    assert tuple(conn.execute(read, (other,)).fetchone()) == (None, 'The page photo could not be offered.')


@pytest.mark.parametrize(
    'path',
    [
        '../recipeasy.db',
        'photos/0123456789abcdef0123456789abcdef.gif',
        'photos/0123456789ABCDEF0123456789ABCDEF.jpg',
        'imports/0123456789abcdef0123456789abcdef.jpg',
        'photos/0123456789abcdef0123456789abcde.jpg',
    ],
)
def test_an_offered_path_not_of_the_stored_shape_is_refused(conn, path):
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, suggested_photo=path)


def test_the_offer_is_never_the_jobs_own_photo(conn):
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, photo=PHOTO, suggested_photo=PHOTO)


@pytest.mark.parametrize('column', ['suggested_photo', 'suggested_photo_note'])
def test_a_saved_job_is_offered_nothing(conn, column):
    recipe_id = str(uuid.uuid4())
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Invented lemon loaf')", (recipe_id,))
    value = OFFERED if column == 'suggested_photo' else 'A note.'
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, status='saved', recipe_id=recipe_id, **{column: value})


@pytest.mark.parametrize('note', ['', 'x' * 501])
def test_a_note_is_one_line_long_at_most(conn, note):
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, suggested_photo_note=note)


def test_two_jobs_are_never_offered_the_same_file(conn):
    insert(conn, suggested_photo=OFFERED)
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, suggested_photo=OFFERED, original_path=ORIGINAL.replace('0123', '89ab'))
