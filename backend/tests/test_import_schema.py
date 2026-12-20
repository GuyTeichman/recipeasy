"""Migration 0014 (#39): the import_job table, its CHECK constraints, and an upgrade that keeps version 13's data.

Version 13's data is written in plain SQL, as version 13 stored it, with an invented sample recipe.
"""

import shutil
import sqlite3
import uuid

import pytest

from recipeasy import db

SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'  # seeded by 0003
HASH = 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'
PATH = 'imports/0123456789abcdef0123456789abcdef.txt'


def migrated_to_version_13(path) -> sqlite3.Connection:
    """A database at `path`/recipeasy.db migrated with only the migrations that had shipped by version 13."""
    shipped = path / 'migrations-v13'
    shipped.mkdir(parents=True)
    for path_ in sorted(db.MIGRATIONS_DIR.glob('*.sql')):
        if int(path_.name[:4]) <= 13:
            shutil.copy(path_, shipped / path_.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, 14))
    return conn


def test_0014_upgrades_a_version_13_database_and_keeps_its_data(tmp_path):
    conn = migrated_to_version_13(tmp_path)
    recipe_id, line_id = str(uuid.uuid4()), str(uuid.uuid4())
    conn.execute(
        'INSERT INTO recipe (id, title, source, region, region_inferred) '
        "VALUES (?, 'Lemon drizzle', 'Invented', 'eu', 1)",
        (recipe_id,),
    )
    conn.execute(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, unit, ingredient_id) '
        "VALUES (?, ?, 0, '175 g', 175, 'g', ?)",
        (line_id, recipe_id, SUGAR),
    )
    # By the columns it had: a later migration adds some (0018's revision).
    columns = ', '.join(row['name'] for row in conn.execute('PRAGMA table_info(recipe)'))
    before = [tuple(row) for row in conn.execute(f'SELECT {columns} FROM recipe')]

    assert db.migrate(conn)[0] == 14  # later migrations may follow

    assert [tuple(row) for row in conn.execute(f'SELECT {columns} FROM recipe')] == before
    line = conn.execute('SELECT quantity_text, quantity, ingredient_id FROM ingredient_line').fetchone()
    assert tuple(line) == ('175 g', 175, SUGAR)
    assert conn.execute('SELECT count(*) FROM import_job').fetchone()[0] == 0
    assert db.schema_version(conn) == len(db.load_migrations())
    conn.close()


def insert(conn, **overrides):
    """Insert a job in review from typed text, with any column overridden."""
    values = {
        'id': str(uuid.uuid4()),
        'source_kind': 'text',
        'original_path': PATH,
        'media_type': 'text/plain',
        'size_bytes': 3,
        'sha256': HASH,
    } | overrides
    columns = ', '.join(values)
    conn.execute(f'INSERT INTO import_job ({columns}) VALUES ({", ".join("?" * len(values))})', tuple(values.values()))


def test_a_valid_job_is_stored_in_review_with_timestamps(conn):
    insert(conn, id='5e9c3d38-5f70-4cf5-9a55-3a4f3c2d1b10')
    row = conn.execute('SELECT * FROM import_job').fetchone()
    assert row['status'] == 'review'
    assert row['recipe_id'] is None
    assert row['created_at'].endswith('Z')


def test_a_url_job_needs_its_url_and_a_page_type(conn):
    insert(
        conn,
        source_kind='url',
        source_url='http://example.com/r',
        final_url='https://example.com/recipe',
        media_type='text/html',
        charset='utf-8',
        original_path='imports/0123456789abcdef0123456789abcdef.html',
    )
    assert conn.execute('SELECT count(*) FROM import_job').fetchone()[0] == 1


@pytest.mark.parametrize(
    'overrides',
    [
        pytest.param({'status': 'saved'}, id='saved without a recipe'),
        pytest.param({'source_kind': 'url', 'media_type': 'text/html'}, id='url without source_url'),
        pytest.param({'sha256': HASH[:63]}, id='63-character sha256'),
        pytest.param({'sha256': HASH.upper()}, id='uppercase sha256'),
        pytest.param({'media_type': 'text/html'}, id='html from typed text'),
        pytest.param({'original_path': 'imports/../recipeasy.db'}, id='path traversal'),
        pytest.param({'original_path': 'imports/0123456789ABCDEF0123456789abcdef.txt'}, id='uppercase hex in path'),
        pytest.param({'original_path': 'photos/0123456789abcdef0123456789abcdef.txt'}, id='outside imports'),
        pytest.param({'original_path': PATH + '.exe'}, id='extra extension'),
        pytest.param({'draft': '{', 'draft_version': 1}, id='draft not json'),
        pytest.param({'draft': '{}'}, id='draft without draft_version'),
        pytest.param({'draft_version': 1}, id='draft_version without draft'),
        pytest.param({'draft': '{}', 'draft_version': 1, 'draft_raw': 'x'}, id='draft and draft_raw'),
        pytest.param({'size_bytes': 0}, id='empty original'),
        pytest.param({'size_bytes': 64 * 1024 * 1024 + 1}, id='oversize original'),  # 20 MiB until 0021
        pytest.param({'id': 'NOT-A-UUID-NOT-A-UUID-NOT-A-UUID-1234'}, id='uppercase id'),
        pytest.param({'original_name': 'card.pdf'}, id='file name on typed text'),
        pytest.param({'charset': 'utf-8'}, id='charset on typed text'),
        pytest.param({'final_url': 'https://example.com/'}, id='final_url on typed text'),
        pytest.param({'source_kind': 'file'}, id='plain text as a file'),
    ],
)
def test_the_checks_refuse_an_inconsistent_job(conn, overrides):
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, **overrides)
    assert conn.execute('SELECT count(*) FROM import_job').fetchone()[0] == 0


def test_a_saved_job_holds_no_draft(conn):
    recipe_id = str(uuid.uuid4())
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Lemon drizzle')", (recipe_id,))
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, status='saved', recipe_id=recipe_id, draft='{}', draft_version=1)
    insert(conn, status='saved', recipe_id=recipe_id)
    conn.execute('DELETE FROM recipe WHERE id = ?', (recipe_id,))
    assert conn.execute('SELECT count(*) FROM import_job').fetchone()[0] == 0  # the job goes with its recipe


def test_original_paths_may_be_shared_since_0021(conn):
    # Jobs drafted from one original share its file (#45); a capture still always writes a new one.
    insert(conn)
    insert(conn)
