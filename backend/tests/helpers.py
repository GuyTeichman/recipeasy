"""Small things many test files need. A helper one file needs, or needs slightly differently, stays in that file."""

import shutil
import sqlite3
import uuid
from pathlib import Path

from recipeasy import db


def new_id() -> str:
    """A fresh id, as the repositories expect one from their caller."""
    return str(uuid.uuid4())


def post(client, path, body):
    """POST `body`, check that it made something (201), and return the reply."""
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def migrated_to(folder: Path, version: int) -> sqlite3.Connection:
    """A database at `folder`/recipeasy.db migrated with only the migrations that had shipped by `version`."""
    shipped = folder / f'migrations-v{version}'
    shipped.mkdir(parents=True)
    for found in sorted(p for p in db.MIGRATIONS_DIR.glob('*.sql') if int(p.name[:4]) <= version):
        shutil.copy(found, shipped / found.name)
    conn = db.connect(folder / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, version + 1))
    return conn
