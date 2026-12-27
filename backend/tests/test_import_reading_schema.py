"""Migration 0034 (#360): an import keeps the state of a model's reading; an upgrade keeps version 33's jobs.

Version 33's data is written in plain SQL, as version 33 stored it, with invented sample content.
"""

import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient
from helpers import migrated_to
from test_import_photo_schema import DRAFT, ORIGINAL, insert

from recipeasy import db
from recipeasy.main import create_app

AT = '2026-12-27T18:00:00.000Z'


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / db.DATABASE_FILENAME)
    db.migrate(connection)
    yield connection
    connection.close()


def test_0034_keeps_every_job_of_a_version_33_database_with_no_reading_in_progress(tmp_path):
    conn = migrated_to(tmp_path, 33)
    read = insert(conn, draft=DRAFT, draft_version=1, model_outcome='ok', model_extracted_at=AT)
    recipe_id = str(uuid.uuid4())
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Invented lemon loaf')", (recipe_id,))
    insert(conn, status='saved', recipe_id=recipe_id, original_path=ORIGINAL.replace('0123', '4567'))
    before = [tuple(row) for row in conn.execute('SELECT * FROM import_job ORDER BY id')]

    assert db.migrate(conn)[0] == 34  # later migrations may follow

    after = conn.execute('SELECT * FROM import_job ORDER BY id').fetchall()
    assert [tuple(row)[: len(before[0])] for row in after] == before  # every column it had, unchanged
    columns = ('reading_state', 'reading_provider', 'reading_replace', 'reading_started_at', 'reading_finished_at',
               'reading_error', 'reading_error_code', 'reading_replies')  # fmt: skip
    assert [tuple(row[c] for c in columns) for row in after] == [(None, None, 0, None, None, None, None, None)] * 2
    conn.close()

    # The app shows it as read, with no reading going on, and it can be edited.
    with TestClient(create_app(data_dir=tmp_path)) as client:
        job = client.get(f'/api/imports/{read}').json()
        assert job['reading'] == {'state': None, 'provider': None, 'error': None, 'error_code': None,
                                  'started_at': None, 'finished_at': None, 'retry_sends': None}  # fmt: skip
        assert job['extraction']['state'] != 'running'
        edited = client.put(f'/api/imports/{read}/draft', json=job['draft'] | {'title': 'Invented lime loaf'})
        assert edited.status_code == 200, edited.text


def test_a_reading_in_each_state_may_be_stored(conn):
    insert(conn, reading_state='queued', reading_provider='anthropic', reading_started_at=AT)
    insert(conn, reading_state='running', reading_provider='ollama', reading_started_at=AT, reading_replace=1,
           reading_replies='{}')  # fmt: skip
    insert(conn, reading_state='done', reading_provider='ollama', reading_started_at=AT, reading_finished_at=AT)
    insert(conn, reading_state='failed', reading_provider='anthropic', reading_started_at=AT, reading_finished_at=AT,
           reading_error='The model could not be reached.', reading_error_code='model_unreachable')  # fmt: skip
    assert conn.execute('SELECT count(*) FROM import_job').fetchone()[0] == 4


@pytest.mark.parametrize(
    'columns',
    [
        pytest.param({'reading_state': 'paused', 'reading_provider': 'ollama', 'reading_started_at': AT}, id='state'),
        pytest.param({'reading_state': 'queued', 'reading_started_at': AT}, id='no provider'),
        pytest.param({'reading_provider': 'ollama'}, id='a provider, no state'),
        pytest.param({'reading_state': 'queued', 'reading_provider': 'other', 'reading_started_at': AT}, id='provider'),
        pytest.param({'reading_state': 'queued', 'reading_provider': 'ollama'}, id='not started'),
        pytest.param(
            {
                'reading_state': 'running',
                'reading_provider': 'ollama',
                'reading_started_at': AT,
                'reading_finished_at': AT,
            },
            id='running and finished',
        ),  # fmt: skip
        pytest.param(
            {'reading_state': 'done', 'reading_provider': 'ollama', 'reading_started_at': AT}, id='done, not finished'
        ),
        pytest.param(
            {
                'reading_state': 'done',
                'reading_provider': 'ollama',
                'reading_started_at': AT,
                'reading_finished_at': AT,
                'reading_error': 'Invented',
            },
            id='an error, not failed',
        ),  # fmt: skip
        pytest.param({'reading_replace': 2}, id='replace'),
        pytest.param(
            {
                'reading_state': 'running',
                'reading_provider': 'ollama',
                'reading_started_at': AT,
                'reading_replies': 'not JSON',
            },
            id='replies not JSON',
        ),  # fmt: skip
    ],
)
def test_a_reading_of_another_shape_is_refused(conn, columns):
    with pytest.raises(sqlite3.IntegrityError):
        insert(conn, **columns)
