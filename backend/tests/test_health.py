from fastapi.testclient import TestClient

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
