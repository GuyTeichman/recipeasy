"""The start-up the command-line tools share: the data dir they work on, and opening the database already in it.

A tool that works on a library (`recipeasy-user`, `-rebuild`, `-export`, `-ingredients`, `-batch-import`) never
creates one: a mistyped data dir, or a shell without the service's .env, would leave an empty library behind, and
an account made in it would leave the running app open while the terminal said it was locked. The server creates
the database on its first start; `recipeasy-import` and `recipeasy-restore` fill a new one.
"""

import sqlite3
import sys
from pathlib import Path

from recipeasy import db
from recipeasy.config import Settings

# What opening a library can fail with: the files, SQLite, or a migration (a database from a newer version).
OPEN_ERRORS = (OSError, sqlite3.Error, db.MigrationError)


def data_dir_of(given: Path | None, settings: Settings | None = None) -> Path:
    """The `--data-dir` given, else the configured RECIPEASY_DATA_DIR (from `settings`, read when not passed)."""
    if given is not None:
        return given
    return (settings if settings is not None else Settings()).data_dir


def open_existing(prog: str, data_dir: Path, *, hint: str = '') -> sqlite3.Connection | None:
    """The library's database in `data_dir`, opened at the latest schema; None, once `prog` has said why on stderr,
    when there is none there (`hint` follows the reason) or it cannot be opened."""
    if not (data_dir / db.DATABASE_FILENAME).is_file():
        print(f'{prog}: no Recipeasy database in {data_dir.resolve()}{hint}', file=sys.stderr)
        return None
    try:
        return db.open_database(data_dir)
    except OPEN_ERRORS as exc:
        print(f'{prog}: {exc}', file=sys.stderr)
        return None
