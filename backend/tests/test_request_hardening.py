"""What any request can meet, whatever its route: unexpected errors, a busy database, the body limit, a write from
another site while no account exists, and the API's own pages behind sign-in."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from recipeasy import db, main
from recipeasy.main import create_app

HERE = 'http://127.0.0.1:8000'


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / 'data'


@pytest.fixture
def app(data_dir):
    return create_app(data_dir=data_dir)


@pytest.fixture
def client(app):
    # As a real server answers: an exception becomes a response instead of reaching the test.
    return TestClient(app, base_url=HERE, raise_server_exceptions=False)


# ---- unexpected errors ----


def test_an_unexpected_error_is_a_json_500_and_only_the_log_says_what(app, client, caplog):
    @app.get('/api/broken')
    def broken():
        raise RuntimeError('invented secret sauce')

    response = client.get('/api/broken?q=garlic')
    assert response.status_code == 500
    assert response.json() == {'detail': 'Something went wrong on the server. Its log has the details.'}
    (record,) = [r for r in caplog.records if r.name == 'recipeasy.api.errors']
    assert record.getMessage() == 'GET /api/broken failed'
    assert record.exc_info[0] is RuntimeError


def test_a_locked_database_is_a_503_that_says_to_try_again(client, data_dir, monkeypatch):
    monkeypatch.setattr(db, 'BUSY_TIMEOUT_MS', 50)
    other = sqlite3.connect(data_dir / db.DATABASE_FILENAME, autocommit=True)
    try:
        other.execute('BEGIN IMMEDIATE')
        response = client.post('/api/recipes', json={'title': 'Invented flapjacks'})
        assert response.status_code == 503
        assert response.json() == {'detail': 'Recipeasy is busy saving something else. Try again in a moment.'}
        assert response.headers['retry-after'] == '1'
        other.execute('ROLLBACK')
    finally:
        other.close()
    assert client.post('/api/recipes', json={'title': 'Invented flapjacks'}).status_code == 201


def test_any_other_database_error_stays_a_500(app, client):
    @app.get('/api/broken')
    def broken(conn: main.catalogue.Connection):
        conn.execute('SELECT * FROM no_such_table')

    response = client.get('/api/broken')
    assert response.status_code == 500
    assert response.json() == {'detail': 'Something went wrong on the server. Its log has the details.'}
