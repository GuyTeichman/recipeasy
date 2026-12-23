from pathlib import Path

import pytest
from pydantic import ValidationError

from recipeasy.config import REPO_ROOT, Settings

# As the app has it, read before any test runs: every test then runs with no .env (settings_isolation.py).
APP_ENV_FILE = Settings.model_config['env_file']


def test_repo_root_is_the_checkout_root():
    assert (REPO_ROOT / 'backend' / 'pyproject.toml').is_file()


def test_default_data_dir_is_repo_root_data(monkeypatch):
    monkeypatch.delenv('RECIPEASY_DATA_DIR', raising=False)
    assert Settings(_env_file=None).data_dir == REPO_ROOT / 'data'


def test_relative_data_dir_resolves_against_repo_root(monkeypatch):
    monkeypatch.setenv('RECIPEASY_DATA_DIR', 'elsewhere/data')
    assert Settings(_env_file=None).data_dir == REPO_ROOT / 'elsewhere' / 'data'


def test_absolute_data_dir_is_kept(monkeypatch, tmp_path):
    monkeypatch.setenv('RECIPEASY_DATA_DIR', str(tmp_path))
    assert Settings(_env_file=None).data_dir == tmp_path


def test_root_env_file_is_read_regardless_of_cwd(monkeypatch, tmp_path):
    monkeypatch.delenv('RECIPEASY_DATA_DIR', raising=False)
    env = tmp_path / '.env'
    env.write_text(f'RECIPEASY_DATA_DIR={tmp_path / "from-env"}\n')
    monkeypatch.chdir(tmp_path / '..')
    assert Settings(_env_file=env).data_dir == tmp_path / 'from-env'
    assert Path(APP_ENV_FILE) == REPO_ROOT / '.env'


def test_backups_are_off_unless_a_backup_dir_is_set(monkeypatch):
    monkeypatch.delenv('RECIPEASY_BACKUP_DIR', raising=False)
    settings = Settings(_env_file=None)
    assert settings.backup_dir is None
    assert settings.backup_allow_same_device is False


def test_an_empty_backup_dir_means_off(monkeypatch):
    monkeypatch.setenv('RECIPEASY_BACKUP_DIR', '')
    assert Settings(_env_file=None).backup_dir is None


def test_a_relative_backup_dir_resolves_against_repo_root(monkeypatch):
    monkeypatch.setenv('RECIPEASY_BACKUP_DIR', 'elsewhere/backups')
    assert Settings(_env_file=None).backup_dir == REPO_ROOT / 'elsewhere' / 'backups'


def test_the_same_device_check_can_be_turned_off(monkeypatch, tmp_path):
    monkeypatch.setenv('RECIPEASY_BACKUP_DIR', str(tmp_path))
    monkeypatch.setenv('RECIPEASY_BACKUP_ALLOW_SAME_DEVICE', '1')
    settings = Settings(_env_file=None)
    assert settings.backup_dir == tmp_path
    assert settings.backup_allow_same_device is True


def test_the_web_build_is_served_from_web_dist_by_default(monkeypatch):
    monkeypatch.delenv('RECIPEASY_WEB_DIR', raising=False)
    assert Settings(_env_file=None).web_dir == REPO_ROOT / 'web' / 'dist'


def test_an_empty_web_dir_turns_web_serving_off(monkeypatch):
    monkeypatch.setenv('RECIPEASY_WEB_DIR', '')
    assert Settings(_env_file=None).web_dir is None


def test_a_relative_web_dir_resolves_against_repo_root(monkeypatch):
    monkeypatch.setenv('RECIPEASY_WEB_DIR', 'release/web')
    assert Settings(_env_file=None).web_dir == REPO_ROOT / 'release' / 'web'


def test_tls_is_off_by_default(monkeypatch):
    monkeypatch.delenv('RECIPEASY_TLS_CERT', raising=False)
    monkeypatch.delenv('RECIPEASY_TLS_KEY', raising=False)
    settings = Settings(_env_file=None)
    assert settings.tls_cert is None
    assert settings.tls_key is None


def test_tls_paths_resolve_against_repo_root(monkeypatch):
    monkeypatch.setenv('RECIPEASY_TLS_CERT', 'certs/host.pem')
    monkeypatch.setenv('RECIPEASY_TLS_KEY', 'certs/host-key.pem')
    settings = Settings(_env_file=None)
    assert settings.tls_cert == REPO_ROOT / 'certs' / 'host.pem'
    assert settings.tls_key == REPO_ROOT / 'certs' / 'host-key.pem'


@pytest.mark.parametrize('only', ['RECIPEASY_TLS_CERT', 'RECIPEASY_TLS_KEY'])
def test_a_certificate_without_its_key_or_the_reverse_is_refused(monkeypatch, tmp_path, only):
    # Half a TLS setup would otherwise start on plain HTTP, and the phone would silently lose offline mode.
    monkeypatch.delenv('RECIPEASY_TLS_CERT', raising=False)
    monkeypatch.delenv('RECIPEASY_TLS_KEY', raising=False)
    monkeypatch.setenv(only, str(tmp_path / 'file.pem'))
    with pytest.raises(ValidationError, match='RECIPEASY_TLS_CERT and RECIPEASY_TLS_KEY'):
        Settings(_env_file=None)
