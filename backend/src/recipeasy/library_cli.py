"""`recipeasy-export <out.zip>` and `recipeasy-import <in.zip>`: the library's export and import (#49) from a shell.

The same functions as the API's routes. Both take `--data-dir`, defaulting to the configured RECIPEASY_DATA_DIR.
Export never creates a database: a dir with none is refused, so a typo cannot leave an empty one behind. Import
creates one in a new dir (a fresh install is what it restores into), and refuses a library that holds recipes.
"""

import argparse
import sqlite3
import sys
from pathlib import Path

from recipeasy import cli, db, instance_lock
from recipeasy.domain.errors import ConflictError, InvalidFieldError
from recipeasy.services import export, library_import


def export_main(argv: list[str] | None = None) -> int:
    """Run `recipeasy-export`; return the process exit code (argparse exits with 2 on bad arguments)."""
    parser = argparse.ArgumentParser(prog='recipeasy-export', description='Export the whole library as a zip.')
    parser.add_argument(
        'out',
        type=Path,
        help='The zip to write, replaced if it exists. Keep it outside the repo: it holds your whole library.',
    )
    parser.add_argument('--data-dir', type=Path, help='The data dir; defaults to the configured RECIPEASY_DATA_DIR.')
    args = parser.parse_args(argv)
    data_dir = cli.data_dir_of(args.data_dir)
    conn = cli.open_existing('recipeasy-export', data_dir)
    if conn is None:
        return 1
    try:
        try:
            summary = export.write_export(conn, data_dir, args.out)
        finally:
            conn.close()
    except (OSError, sqlite3.Error, db.MigrationError, export.MissingPhotoError, export.ExportTooLargeError) as exc:
        print(f'recipeasy-export: {exc}', file=sys.stderr)
        return 1
    print(
        f'Exported {summary.recipes} recipes, {summary.variants} variants and {summary.photos} photos '
        f'to {args.out.resolve()}'
    )
    return 0


def import_main(argv: list[str] | None = None) -> int:
    """Run `recipeasy-import`; return the process exit code (argparse exits with 2 on bad arguments)."""
    parser = argparse.ArgumentParser(
        prog='recipeasy-import', description='Restore an export zip into a library with no recipes yet.'
    )
    parser.add_argument('file', type=Path, help='The export zip to import.')
    parser.add_argument('--data-dir', type=Path, help='The data dir; defaults to the configured RECIPEASY_DATA_DIR.')
    args = parser.parse_args(argv)
    data_dir = cli.data_dir_of(args.data_dir)
    try:
        # Beside a running server it would fill the library under it (#368); the app's own import runs in the server.
        with (
            args.file.open('rb') as file,
            instance_lock.hold(data_dir, warn=instance_lock.to_stderr('recipeasy-import')),
        ):
            data_dir.mkdir(parents=True, exist_ok=True)
            conn = db.open_database(data_dir)
            try:
                counts = library_import.import_library(conn, data_dir, file)
            finally:
                conn.close()
    except instance_lock.DataDirInUse as exc:
        print(f'recipeasy-import: Recipeasy is running on {exc.data_dir}; stop it first.', file=sys.stderr)
        return 1
    except InvalidFieldError as exc:
        print(f'recipeasy-import: the export is invalid: {exc.message}', file=sys.stderr)
        return 1
    except (
        OSError,
        sqlite3.Error,
        db.MigrationError,
        ConflictError,
        library_import.ImportTooLargeError,
    ) as exc:
        print(f'recipeasy-import: {exc}', file=sys.stderr)
        return 1
    print(
        f'Imported {counts.recipes} recipes, {counts.variants} variants, {counts.ingredients} ingredients, '
        f'{counts.tags} tags and {counts.photos} photos into {data_dir.resolve()}'
    )
    return 0
