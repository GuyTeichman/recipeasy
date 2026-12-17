"""`recipeasy-rebuild [--data-dir <dir>]`: rebuild every resolved recipe (#33) on demand.

Every save already rebuilds them, and start-up rebuilds rows built by another version, so this is for
maintenance: after editing the database by hand, or to check the rows are what the code makes. It also
rebuilds the full-text index (#36), which triggers otherwise keep in step with the rows. It
never creates a database: a dir with none is refused, so a typo cannot leave an empty one behind.
"""

import argparse
import sqlite3
import sys
from pathlib import Path

from recipeasy import db
from recipeasy.config import Settings
from recipeasy.repositories import resolved, search


def main(argv: list[str] | None = None) -> int:
    """Run the command; return the process exit code (argparse exits with 2 on bad arguments)."""
    parser = argparse.ArgumentParser(prog='recipeasy-rebuild', description='Rebuild every resolved recipe.')
    parser.add_argument('--data-dir', type=Path, help='The data dir; defaults to the configured RECIPEASY_DATA_DIR.')
    args = parser.parse_args(argv)
    data_dir = args.data_dir if args.data_dir is not None else Settings().data_dir
    if not (data_dir / db.DATABASE_FILENAME).is_file():
        print(f'recipeasy-rebuild: no Recipeasy database in {data_dir.resolve()}', file=sys.stderr)
        return 1
    try:
        conn = db.open_database(data_dir)
        try:
            # The full-text index first, from the rows as stored: deleting a row removes its words from the index,
            # which must hold them for that to work, so an index out of step is put right before the rows go.
            search.rebuild_index(conn)
            count = resolved.rebuild_all(conn)
        finally:
            conn.close()
    except (OSError, sqlite3.Error, db.MigrationError) as exc:
        print(f'recipeasy-rebuild: {exc}', file=sys.stderr)
        return 1
    print(f'Rebuilt {count} resolved recipes in {data_dir.resolve()}')
    return 0
