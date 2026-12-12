from pathlib import Path

from recipeasy.config import REPO_ROOT, Settings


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
    assert Path(Settings.model_config['env_file']) == REPO_ROOT / '.env'
