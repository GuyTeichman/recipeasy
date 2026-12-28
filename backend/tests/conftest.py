import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from library_write_guard import library_write_guard  # noqa: F401 (an autouse fixture for every test, #366)
from settings_isolation import isolate_settings
from template_database import copy_a_template, migrate_from_scratch, no_commit_flush

from recipeasy import db


@pytest.fixture(scope='session', autouse=True)
def _isolated_session(tmp_path_factory):
    """The same for the module- and class-scoped fixtures, which pytest sets up before any test's own: an app built in
    one must not back up into the developer's backup folder either."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        isolate_settings(monkeypatch, tmp_path_factory.mktemp('session') / 'data')
        yield


@pytest.fixture(scope='session', autouse=True)
def _no_commit_flush(_isolated_session):
    """Every connection the app opens commits without waiting for the disk (`PRAGMA synchronous = OFF`), see
    template_database.py; nothing a test checks depends on a commit surviving a power cut."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        no_commit_flush(monkeypatch)
        yield


@pytest.fixture(scope='session', autouse=True)
def _template_database(_no_commit_flush, tmp_path_factory):
    """A database a test creates starts as a copy of one migrated once per process (see template_database.py)."""
    with pytest.MonkeyPatch.context() as monkeypatch:
        copy_a_template(monkeypatch, tmp_path_factory.mktemp('template'))
        yield


@pytest.fixture
def every_database_migrated(monkeypatch):
    """For a test of the migrations themselves: `db.open_database` runs all of them on a new database, as in the app."""
    monkeypatch.setattr(db, 'open_database', migrate_from_scratch)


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


@pytest.fixture
def data_dir(tmp_path) -> Path:
    """Where a test's app keeps its data; nothing is there yet."""
    return tmp_path / 'data'


@pytest.fixture
def client(tmp_path):
    """A client of the real app on its own database, straight in `tmp_path`. A file whose app differs has its own."""
    from fastapi.testclient import TestClient  # here, so that the domain tests alone never load the web app

    from recipeasy.main import create_app

    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _no_real_image_fetch(monkeypatch):
    """An app built in a test never fetches a page's photo for real (#220): a test that wants one sets its own
    `app.state.fetch_image` over a mock transport. Any page naming a photo otherwise only gets a note."""
    from recipeasy import fetcher

    def refuse(url, **kwargs):
        raise fetcher.FetchError('tests fetch no photos from the network')

    monkeypatch.setattr(fetcher, 'fetch_image', refuse)
