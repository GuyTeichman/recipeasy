from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.main import create_app


def test_health_reports_ok(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path))
    response = client.get('/api/health')
    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}


def test_data_dir_is_created(tmp_path):
    data_dir = tmp_path / 'nested' / 'data'
    create_app(data_dir=data_dir)
    assert data_dir.is_dir()


def test_start_up_migrates_the_database(tmp_path):
    app = create_app(data_dir=tmp_path)
    assert app.state.db_path == tmp_path / db.DATABASE_FILENAME
    conn = db.connect(app.state.db_path)
    assert db.schema_version(conn) == len(db.load_migrations())
    conn.close()


def test_default_data_dir_in_tests_is_a_temp_dir(tmp_path):
    # conftest points RECIPEASY_DATA_DIR at tmp_path, so the real ./data is never written to.
    app = create_app()
    assert app.state.data_dir == tmp_path / 'data'
    assert (tmp_path / 'data' / db.DATABASE_FILENAME).is_file()
