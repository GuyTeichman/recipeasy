"""Migration 0037 (#584): a tag suggestion run and the suggestions it leaves; an upgrade keeps version 36's data.

Version 36's data is made through the repositories, as the cook would have made it then, with invented recipes.
"""

import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient
from helpers import migrated_to

from recipeasy import db
from recipeasy.domain.recipe import Recipe
from recipeasy.main import create_app
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.repositories import tag_suggestions as repo

AT = '2026-12-29T09:00:00.000Z'


def tables(conn) -> dict[str, list[tuple]]:
    names = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
    return {name: sorted(tuple(row) for row in conn.execute(f'SELECT * FROM "{name}"')) for name in names
            if name != 'schema_version'}  # fmt: skip


def a_recipe(conn, title: str) -> str:
    recipe = Recipe(id=str(uuid.uuid4()), title=title)
    return recipes_repo.create_recipe(conn, recipe, minted_ids=()).id


def test_0037_adds_two_empty_tables_and_keeps_every_row_of_a_version_36_database(tmp_path):
    conn = migrated_to(tmp_path, 36)
    a_recipe(conn, 'Invented plum cake')
    a_recipe(conn, 'Invented quince paste')
    before = tables(conn)
    assert len(before['recipe']) == 2

    assert db.migrate(conn)[0] == 37  # later migrations may follow

    after = tables(conn)
    assert {name: rows for name, rows in after.items() if name in before} == before
    assert after['tag_suggestion_run'] == after['tag_suggestion'] == []
    conn.close()

    # The app starts on it, with no run and nothing waiting, and both recipes left to ask about.
    with TestClient(create_app(data_dir=tmp_path)) as client:
        assert client.get('/api/tag-suggestions/run').json() is None
        assert client.get('/api/tag-suggestions').json() == {'suggestions': []}
        [batch] = client.get('/api/tag-suggestions/estimate').json()['batches']
        assert len(batch['recipe_ids']) == 2


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / db.DATABASE_FILENAME)
    db.migrate(connection)
    yield connection
    connection.close()


def insert_run(conn, **columns) -> str:
    row = {'id': str(uuid.uuid4()), 'provider': 'anthropic', 'model': 'invented-model', 'state': 'queued',
           'batches': '[["a"]]', 'started_at': AT} | columns  # fmt: skip
    names = ', '.join(row)
    conn.execute(f'INSERT INTO tag_suggestion_run ({names}) VALUES ({", ".join("?" * len(row))})', tuple(row.values()))
    return row['id']


def test_a_run_in_each_state_may_be_stored(conn):
    insert_run(conn, state='done', finished_at=AT, batches_done=1)
    insert_run(conn, state='stopped', finished_at=AT, stop_requested=1)
    insert_run(conn, state='failed', finished_at=AT, error='The server stopped.', error_code='interrupted')
    insert_run(conn, state='running')
    assert conn.execute('SELECT count(*) FROM tag_suggestion_run').fetchone()[0] == 4


@pytest.mark.parametrize(
    'columns',
    [
        pytest.param({'state': 'paused'}, id='state'),
        pytest.param({'provider': 'other'}, id='provider'),
        pytest.param({'batches': '{}'}, id='batches not a list'),
        pytest.param({'batches_done': 2}, id='more done than planned'),
        pytest.param({'state': 'done'}, id='ended with no end'),
        pytest.param({'finished_at': AT}, id='going on and ended'),
        pytest.param({'state': 'failed', 'finished_at': AT}, id='failed with no code'),
        pytest.param({'state': 'done', 'finished_at': AT, 'error_code': 'x', 'error': 'x'}, id='a code but not failed'),
        pytest.param({'stop_requested': 2}, id='stop'),
        pytest.param({'failures': 'x'}, id='failures not JSON'),
    ],
)
def test_a_run_that_makes_no_sense_is_refused(conn, columns):
    with pytest.raises(sqlite3.IntegrityError):
        insert_run(conn, **columns)


def test_only_one_run_goes_on_at_a_time(conn):
    insert_run(conn, state='running')
    with pytest.raises(sqlite3.IntegrityError):
        insert_run(conn, state='queued')
    assert repo.claim_run(conn, 'ollama', 'invented-local', [['a']]) is None
    insert_run(conn, state='done', finished_at=AT)  # an ended one is no matter


def test_a_suggestion_goes_with_its_recipe(conn):
    recipe_id = a_recipe(conn, 'Invented fig roll')
    run_id = repo.claim_run(conn, 'anthropic', 'invented-model', [[recipe_id]])
    assert run_id is not None
    repo.store_batch(conn, run_id, [repo.Found(recipe_id, 1, ['t'])], skipped=0)
    assert repo.pending_ids(conn) == {recipe_id}
    recipes_repo.delete_recipe(conn, recipe_id)
    assert repo.pending_ids(conn) == set()
