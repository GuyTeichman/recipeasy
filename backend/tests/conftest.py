import sqlite3
from collections.abc import Iterator

import pytest

from recipeasy import db


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path, monkeypatch):
    """Point RECIPEASY_DATA_DIR at a temp dir for every test, so nothing can land in the real ./data."""
    monkeypatch.setenv('RECIPEASY_DATA_DIR', str(tmp_path / 'data'))


@pytest.fixture
def conn(tmp_path) -> Iterator[sqlite3.Connection]:
    """A connection to a fresh, fully migrated database in a temp data dir."""
    connection = db.open_database(tmp_path / 'db')
    yield connection
    connection.close()
