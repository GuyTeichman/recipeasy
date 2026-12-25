"""Migration 0032 (#462): an import may name the models that read its draft; an upgrade keeps version 31's jobs.

Version 31's data is written in plain SQL, as version 31 stored it, with invented sample content.
"""

import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient
from helpers import migrated_to
from test_import_photo_schema import DRAFT, ORIGINAL, insert

from recipeasy import db
from recipeasy.main import create_app

READ_AT = '2026-12-20T18:00:00.000Z'
MODELS = '{"model": "invented:7b", "translated_by": []}'


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / db.DATABASE_FILENAME)
    db.migrate(connection)
    yield connection
    connection.close()


def test_0032_keeps_every_job_of_a_version_31_database_and_guesses_no_reader(tmp_path):
    conn = migrated_to(tmp_path, 31)
    read = insert(conn, draft=DRAFT, draft_version=1, model_outcome='ok', model_extracted_at=READ_AT)
    recipe_id = str(uuid.uuid4())
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Invented lemon loaf')", (recipe_id,))
    insert(conn, status='saved', recipe_id=recipe_id, original_path=ORIGINAL.replace('0123', '4567'))
    before = [tuple(row) for row in conn.execute('SELECT * FROM import_job ORDER BY id')]

    assert db.migrate(conn)[0] == 32  # later migrations may follow

    after = conn.execute('SELECT * FROM import_job ORDER BY id').fetchall()
    assert [tuple(row)[: len(before[0])] for row in after] == before  # every column it had, unchanged
    assert [(row['read_provider'], row['read_models']) for row in after] == [(None, None)] * 2
    conn.close()

    # The app shows it as read by a model, and names none.
    with TestClient(create_app(data_dir=tmp_path)) as client:
        job = client.get(f'/api/imports/{read}').json()
    assert (job['draft']['title'], job['model_outcome'], job['read_by']) == ('Invented lemon loaf', 'ok', None)


def test_a_job_may_name_its_reader_and_models(conn):
    job = insert(conn, read_provider='ollama', read_models=MODELS)
    row = conn.execute('SELECT read_provider, read_models FROM import_job WHERE id = ?', (job,)).fetchone()
    assert tuple(row) == ('ollama', MODELS)


@pytest.mark.parametrize(
    'columns',
    [
        pytest.param({'read_provider': 'ollama'}, id='no models'),
        pytest.param({'read_models': MODELS}, id='no provider'),
        pytest.param({'read_provider': 'another', 'read_models': MODELS}, id='unknown provider'),
        pytest.param({'read_provider': 'ollama', 'read_models': 'invented:7b'}, id='not JSON'),
    ],
)
def test_half_a_reader_or_one_of_another_shape_is_refused(conn, columns):
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, **columns)


@pytest.mark.parametrize(
    ('stored', 'read_by'),
    [
        ('{"model": "invented:7b"}', {'provider': 'ollama', 'model': 'invented:7b', 'translated_by': []}),
        ('{"translated_by": ["invented:12b"]}', None),
        ('{}', None),
    ],
)
def test_a_row_that_lacks_a_part_is_still_read(tmp_path, stored, read_by):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        conn = db.connect(tmp_path / db.DATABASE_FILENAME)
        job = insert(conn, draft=DRAFT, draft_version=1, read_provider='ollama', read_models=stored)
        conn.close()
        response = client.get(f'/api/imports/{job}')
        assert response.status_code == 200 and response.json()['read_by'] == read_by
