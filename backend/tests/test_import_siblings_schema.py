"""Migration 0021 (#45): jobs drafted from one original share its file, and an upgrade keeps version 20's jobs.

Version 20's data is written in plain SQL, as version 20 stored it, with invented sample content.
"""

import shutil
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.main import create_app

HASH = 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'
PATH = 'imports/0123456789abcdef0123456789abcdef.txt'
DRAFT = '{"title": "Invented lemon loaf", "lines": [{"text": "200 g flour"}]}'


def migrated_to_version_20(path) -> sqlite3.Connection:
    """A database at `path`/recipeasy.db migrated with only the migrations that had shipped by version 20."""
    shipped = path / 'migrations-v20'
    shipped.mkdir(parents=True)
    for found in sorted(p for p in db.MIGRATIONS_DIR.glob('*.sql') if int(p.name[:4]) <= 20):
        shutil.copy(found, shipped / found.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, 21))
    return conn


def insert(conn, **overrides):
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
    return values['id']


def test_0021_keeps_every_job_of_a_version_20_database_unchanged(tmp_path):
    conn = migrated_to_version_20(tmp_path)
    (tmp_path / 'imports').mkdir()
    (tmp_path / PATH).write_text('abc', encoding='utf-8')
    in_review = insert(conn, draft=DRAFT, draft_version=1, created_at='2026-01-02T03:04:05.678Z')
    recipe_id = str(uuid.uuid4())
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Invented lemon loaf')", (recipe_id,))
    saved = insert(conn, status='saved', recipe_id=recipe_id, original_path=PATH.replace('0123', '4567'))
    before = [tuple(row) for row in conn.execute('SELECT * FROM import_job ORDER BY id')]

    assert db.migrate(conn)[0] == 21  # later migrations may follow

    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    after = conn.execute('SELECT * FROM import_job ORDER BY id').fetchall()
    assert [tuple(row)[: len(before[0])] for row in after] == before  # every column it had, unchanged
    assert [(row['extracted_from'], row['model_outcome'], row['model_extracted_at']) for row in after] == [
        (None, None, None)
    ] * 2
    # The job still goes with its recipe.
    conn.execute('DELETE FROM recipe WHERE id = ?', (recipe_id,))
    assert [row[0] for row in conn.execute('SELECT id FROM import_job')] == [in_review]
    conn.close()

    with TestClient(create_app(data_dir=tmp_path)) as client:
        job = client.get(f'/api/imports/{in_review}').json()
        assert job['draft']['title'] == 'Invented lemon loaf'
        assert job['created_at'] == '2026-01-02T03:04:05.678Z'
        assert client.get(f'/api/imports/{saved}').status_code == 404


def test_jobs_may_share_an_original_and_a_sibling_outlives_its_source(conn):
    first = insert(conn)
    second = insert(conn, extracted_from=first)
    assert conn.execute('SELECT count(*) FROM import_job WHERE original_path = ?', (PATH,)).fetchone()[0] == 2
    conn.execute('DELETE FROM import_job WHERE id = ?', (first,))
    assert conn.execute('SELECT extracted_from FROM import_job WHERE id = ?', (second,)).fetchone()[0] is None


def test_a_sibling_must_name_a_job_and_never_itself(conn):
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, extracted_from=str(uuid.uuid4()))
    job_id = str(uuid.uuid4())
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, id=job_id, extracted_from=job_id)


def test_a_model_outcome_comes_with_its_time(conn):
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, model_outcome='ok')
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, model_outcome='maybe', model_extracted_at='2026-12-20T10:00:00.000Z')
    insert(conn, model_outcome='no_recipe', model_extracted_at='2026-12-20T10:00:00.000Z')


def test_a_stored_original_may_reach_64_mib(conn):
    insert(conn, size_bytes=64 * 1024 * 1024)
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, size_bytes=64 * 1024 * 1024 + 1)
