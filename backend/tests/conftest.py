import sqlite3
from collections.abc import Iterator

import pytest
from settings_isolation import isolate_settings

from recipeasy import db


@pytest.fixture(autouse=True)
def _isolated_settings(tmp_path, monkeypatch):
    """Every test runs on the default settings and a temp data dir, whatever the developer's .env or shell says."""
    isolate_settings(monkeypatch, tmp_path / 'data')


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
