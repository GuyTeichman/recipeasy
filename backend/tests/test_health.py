from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.config import Settings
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


def test_the_app_takes_the_settings_it_is_given_over_the_environment(tmp_path, monkeypatch):
    # The environment says one thing; the settings passed in say another, and win (#368).
    monkeypatch.setenv('RECIPEASY_REQUIRE_LOGIN', '0')
    given = Settings(data_dir=tmp_path / 'given', require_login=True)
    app = create_app(settings=given)
    assert app.state.data_dir == tmp_path / 'given'
    assert (tmp_path / 'given' / db.DATABASE_FILENAME).is_file()
    assert app.state.require_login is True


def test_a_data_dir_passed_in_wins_over_the_settings_one(tmp_path):
    app = create_app(data_dir=tmp_path / 'here', settings=Settings(data_dir=tmp_path / 'there'))
    assert app.state.data_dir == tmp_path / 'here'
    assert not (tmp_path / 'there').exists()


def test_without_settings_the_app_reads_them_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv('RECIPEASY_REQUIRE_LOGIN', '1')
    assert create_app(data_dir=tmp_path).state.require_login is True
