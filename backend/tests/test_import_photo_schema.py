"""Migration 0024 (#220): an import in review may hold a photo; an upgrade keeps version 23's jobs as they were.

Version 23's data is written in plain SQL, as version 23 stored it, with invented sample content.
"""

import shutil
import sqlite3
import uuid

import pytest

from recipeasy import db

HASH = 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'
ORIGINAL = 'imports/0123456789abcdef0123456789abcdef.txt'
DRAFT = '{"title": "Invented lemon loaf", "lines": [{"text": "200 g flour"}]}'
PHOTO = 'photos/0123456789abcdef0123456789abcdef.jpg'


def migrated_to(path, version) -> sqlite3.Connection:
    """A database at `path`/recipeasy.db migrated with only the migrations that had shipped by `version`."""
    shipped = path / f'migrations-v{version}'
    shipped.mkdir(parents=True)
    for found in sorted(p for p in db.MIGRATIONS_DIR.glob('*.sql') if int(p.name[:4]) <= version):
        shutil.copy(found, shipped / found.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, version + 1))
    return conn


def insert(conn, **overrides) -> str:
    values = {
        'id': str(uuid.uuid4()),
        'source_kind': 'text',
        'original_path': ORIGINAL,
        'media_type': 'text/plain',
        'size_bytes': 3,
        'sha256': HASH,
    } | overrides
    columns = ', '.join(values)
    conn.execute(f'INSERT INTO import_job ({columns}) VALUES ({", ".join("?" * len(values))})', tuple(values.values()))
    return values['id']


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / db.DATABASE_FILENAME)
    db.migrate(connection)
    yield connection
    connection.close()


def test_0024_keeps_every_job_of_a_version_23_database_and_gives_none_a_photo(tmp_path):
    conn = migrated_to(tmp_path, 23)
    in_review = insert(conn, draft=DRAFT, draft_version=1, created_at='2026-01-02T03:04:05.678Z')
    recipe_id = str(uuid.uuid4())
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Invented lemon loaf')", (recipe_id,))
    insert(conn, status='saved', recipe_id=recipe_id, original_path=ORIGINAL.replace('0123', '4567'))
    before = [tuple(row) for row in conn.execute('SELECT * FROM import_job ORDER BY id')]

    assert db.migrate(conn)[0] == 24  # later migrations may follow

    after = conn.execute('SELECT * FROM import_job ORDER BY id').fetchall()
    assert [tuple(row)[: len(before[0])] for row in after] == before  # every column it had, unchanged
    assert [row['photo'] for row in after] == [None, None]
    assert conn.execute('SELECT draft FROM import_job WHERE id = ?', (in_review,)).fetchone()[0] == DRAFT


def test_a_job_in_review_may_hold_a_photo_of_the_stored_shape(conn):
    job = insert(conn, photo=PHOTO)
    assert conn.execute('SELECT photo FROM import_job WHERE id = ?', (job,)).fetchone()[0] == PHOTO


@pytest.mark.parametrize(
    'photo',
    [
        '../recipeasy.db',
        'photos/0123456789abcdef0123456789abcdef.gif',
        'photos/0123456789ABCDEF0123456789ABCDEF.jpg',
        'imports/0123456789abcdef0123456789abcdef.jpg',
        'photos/0123456789abcdef0123456789abcde.jpg',
    ],
)
def test_a_photo_path_not_of_the_stored_shape_is_refused(conn, photo):
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, photo=photo)


def test_a_saved_job_never_holds_a_photo(conn):
    recipe_id = str(uuid.uuid4())
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Invented lemon loaf')", (recipe_id,))
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, status='saved', recipe_id=recipe_id, photo=PHOTO)


def test_two_jobs_never_own_the_same_file(conn):
    insert(conn, photo=PHOTO)
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, photo=PHOTO, original_path=ORIGINAL.replace('0123', '89ab'))
