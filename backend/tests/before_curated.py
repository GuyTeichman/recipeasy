"""A database as it was before the curated catalogue (#233): every migration up to the one that seeded it.

Tests of what an earlier migration did read the catalogue as that migration left it; what the curated catalogue
adds on top is checked in tests/test_curated_migration.py.
"""

import shutil
import sqlite3
from pathlib import Path

from recipeasy import db
from recipeasy.services import curated_seed


def migrations_before_curated(path: Path) -> Path:
    """A directory under `path` holding every migration before the curated catalogue's."""
    shipped = path / 'migrations-before-curated'
    shipped.mkdir(parents=True, exist_ok=True)
    for found in db.MIGRATIONS_DIR.glob('*.sql'):
        if int(found.name[:4]) < curated_seed.MIGRATION:
            shutil.copy(found, shipped / found.name)
    return shipped


def migrated_before_curated(path: Path) -> sqlite3.Connection:
    """A database at `path`/recipeasy.db migrated with every migration before the curated catalogue's."""
    conn = db.connect(path / db.DATABASE_FILENAME)
    db.migrate(conn, migrations_before_curated(path))
    return conn
