import sqlite3
from collections.abc import Iterator

import pytest

from recipeasy import db


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path, monkeypatch):
    """Point RECIPEASY_DATA_DIR at a temp dir for every test, so nothing can land in the real ./data.

    Backups are turned off the same way: a RECIPEASY_BACKUP_DIR in the developer's .env must never receive a
    test's data, nor start a scheduler, and an off-site repository in it must never be contacted. A test that
    wants backups sets its own temp dir, and the off-site tests use a fake restic.
    """
    monkeypatch.setenv('RECIPEASY_DATA_DIR', str(tmp_path / 'data'))
    monkeypatch.setenv('RECIPEASY_BACKUP_DIR', '')
    monkeypatch.setenv('RECIPEASY_BACKUP_ALLOW_SAME_DEVICE', 'false')
    monkeypatch.setenv('RECIPEASY_OFFSITE_REPO', '')
    monkeypatch.setenv('RECIPEASY_OFFSITE_PASSWORD_FILE', '')
    # A built web/dist on the developer's machine must not change what the API tests see; TLS stays off.
    monkeypatch.setenv('RECIPEASY_WEB_DIR', '')
    monkeypatch.setenv('RECIPEASY_TLS_CERT', '')
    monkeypatch.setenv('RECIPEASY_TLS_KEY', '')
    # No model, and the default caps, whatever the developer's .env says: a test that wants a model installs a fake.
    monkeypatch.setenv('RECIPEASY_EXTRACT_PROVIDER', 'none')
    monkeypatch.setenv('RECIPEASY_MODEL_MONTHLY_CAP_USD', '20')
    monkeypatch.setenv('RECIPEASY_MODEL_IMPORT_CAP_USD', '3')
    monkeypatch.setenv('RECIPEASY_MODEL_MAX_INPUT_TOKENS', '200000')


@pytest.fixture
def conn(tmp_path) -> Iterator[sqlite3.Connection]:
    """A connection to a fresh, fully migrated database in a temp data dir."""
    connection = db.open_database(tmp_path / 'db')
    yield connection
    connection.close()


@pytest.fixture(autouse=True)
def _no_real_image_fetch(monkeypatch):
    """An app built in a test never fetches a page's photo for real (#220): a test that wants one sets its own
    `app.state.fetch_image` over a mock transport. Any page naming a photo otherwise only gets a note."""
    from recipeasy import fetcher

    def refuse(url, **kwargs):
        raise fetcher.FetchError('tests fetch no photos from the network')

    monkeypatch.setattr(fetcher, 'fetch_image', refuse)
