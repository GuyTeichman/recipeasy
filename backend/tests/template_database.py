"""A fresh database without running every migration again: one is migrated per test process, and each new one is a
copy of that file."""

import shutil
import sqlite3
import threading
from pathlib import Path

import pytest

from recipeasy import db

# The app's own function, kept from before the tests replace it.
migrate_from_scratch = db.open_database


def copy_a_template(monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
    """Make `db.open_database` start a database that does not exist yet as a copy of a migrated one kept in `folder`.

    The real function still opens it, so everything else it does is unchanged. A database that exists (an older
    schema, a restored backup) is migrated as ever, and `db.migrate` itself is never replaced.
    """
    template = folder / db.DATABASE_FILENAME
    one_at_a_time = threading.Lock()  # a test may open its database from several threads

    def open_database(data_dir: Path) -> sqlite3.Connection:
        path = Path(data_dir) / db.DATABASE_FILENAME
        with one_at_a_time:
            if not path.exists():
                if not template.exists():
                    # Closing the only connection also folds the write-ahead log into the file: the file is all of it.
                    migrate_from_scratch(folder).close()
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(template, path)
        return migrate_from_scratch(data_dir)

    monkeypatch.setattr(db, 'open_database', open_database)
