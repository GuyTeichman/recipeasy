"""`recipeasy-seed --data-dir <dir>`: fill a throwaway data dir with the invented sample recipes.

For development and PR screenshots, so neither ever needs the author's real data. A seed must never
land in real data by accident, so the target is checked before anything is written to it:

- `--data-dir` is required, with no fallback to RECIPEASY_DATA_DIR or ./data;
- it must be an absolute path (a relative one is ambiguous: the app anchors relative paths to the
  repo root, a shell to the working directory);
- it must not be the configured data dir (RECIPEASY_DATA_DIR, or <repo>/data), even when empty;
- it must not exist yet or be an empty directory, so a real dir holding a catalogue but no recipe,
  or only photos, is refused untouched (not even migrated).

Everything goes through the same validation as the API (its request models, then the repositories)
and photos through the upload pipeline, so seeded data is data the app itself could have written.
It is all-or-nothing: one transaction for the rows, and photo files removed if it fails.
"""

import argparse
import sqlite3
import sys
import uuid
from pathlib import Path

from recipeasy import db, photos
from recipeasy.api.catalogue import IngredientIn
from recipeasy.api.recipe_requests import RecipeIn
from recipeasy.config import Settings
from recipeasy.repositories import catalogue as catalogue_repo
from recipeasy.repositories import library_writes
from recipeasy.repositories import recipe_photos as photos_repo
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.seed_data import INGREDIENTS, RECIPES, RecipeSpec

__all__ = ['INGREDIENTS', 'RECIPES', 'RefusedError', 'check_target', 'main', 'seed']


class RefusedError(Exception):
    """The target is not a throwaway data dir, so seeding it could mix sample data into real data."""


def main(argv: list[str] | None = None) -> int:
    """Run the command; return the process exit code (argparse exits with 2 on bad arguments)."""
    parser = argparse.ArgumentParser(
        prog='recipeasy-seed', description='Fill a throwaway data dir with invented sample recipes.'
    )
    parser.add_argument(
        '--data-dir',
        required=True,
        type=Path,
        help='An absolute path to a new or empty directory. Never the configured RECIPEASY_DATA_DIR.',
    )
    args = parser.parse_args(argv)
    try:
        titles = seed(args.data_dir)
    except (RefusedError, OSError, sqlite3.Error, db.MigrationError, photos.PhotoError) as exc:
        # A refusal, an unusable path or database: a message, not a traceback.
        print(f'recipeasy-seed: {exc}', file=sys.stderr)
        return 1
    print(f'Seeded {len(titles)} recipes into {args.data_dir.resolve()}:')
    for title in titles:
        print(f'  - {title}')
    return 0


def check_target(data_dir: Path) -> Path:
    """Return the resolved target, or raise RefusedError if it may hold real data; reads, never writes."""
    if not data_dir.is_absolute():
        raise RefusedError(f'--data-dir must be an absolute path, got {str(data_dir)!r}')
    resolved = data_dir.resolve()
    if resolved == Settings().data_dir.resolve():
        raise RefusedError(f'{resolved} is the configured data dir (RECIPEASY_DATA_DIR or <repo>/data); refusing')
    if resolved.exists():
        if not resolved.is_dir():
            raise RefusedError(f'{resolved} exists and is not a directory')
        if any(resolved.iterdir()):
            raise RefusedError(f'{resolved} is not empty; seed only a new or empty, throwaway directory')
    return resolved


def seed(data_dir: Path) -> list[str]:
    """Create the database in a new or empty `data_dir`, add the sample ingredients and recipes; return the titles."""
    data_dir = check_target(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = db.open_database(data_dir)
    saved: list[str] = []
    try:
        # One library write: the resolved rows are built once, at the end, for every recipe it stores.
        with library_writes.library_write(conn) as write:
            write.no_rows()  # its own writes are photos; the saves inside say what they change
            # Checked inside the write transaction, so nothing can add a recipe between check and write.
            count = conn.execute('SELECT count(*) FROM recipe').fetchone()[0]
            if count:
                # The dir was empty a moment ago; only a concurrent writer gets here.
                raise RefusedError(f'{data_dir} already has recipes ({count}); refusing')
            for spec in INGREDIENTS:
                if catalogue_repo.find_ingredient(conn, spec['name']) is None:
                    catalogue_repo.create_ingredient(conn, IngredientIn(**spec).to_domain(str(uuid.uuid4())))
            titles = []
            created: dict[str, str] = {}
            for spec in RECIPES:
                recipe_id = _create_recipe(conn, spec, created)
                created[spec['title']] = recipe_id
                if (make_photo := spec.get('photo')) is not None:
                    stored = photos.save(data_dir, photos.prepare(make_photo()))
                    saved.append(stored)
                    photos_repo.set_photo(conn, recipe_id, stored)
                titles.append(spec['title'])
    except BaseException:
        for stored in saved:
            photos.remove(data_dir, stored)  # rolled back: nothing refers to them
        raise
    finally:
        conn.close()
    return titles


def _create_recipe(conn: sqlite3.Connection, spec: RecipeSpec, created: dict[str, str]) -> str:
    """Store one recipe spec through the API's request model and the repository; return its id.

    `created` maps the titles of the recipes stored so far to their ids, for sub-recipe lines.
    """
    body = {key: value for key, value in spec.items() if key != 'photo'}
    body['lines'] = [_resolve_line(conn, line, created) for line in spec.get('lines', [])]
    recipe, minted = RecipeIn(**body).to_domain(str(uuid.uuid4()))
    return recipes_repo.create_recipe(conn, recipe, minted_ids=minted).id


def _resolve_line(conn: sqlite3.Connection, line: dict, created: dict[str, str]) -> dict:
    """Swap a line's ingredient name for the catalogue id it names, or a sub-recipe's title for its id."""
    if 'recipe' in line:
        resolved = {key: value for key, value in line.items() if key != 'recipe'}
        if line['recipe'] not in created:
            raise LookupError(f'the seed names a sub-recipe not created before it: {line["recipe"]!r}')
        resolved['sub_recipe_id'] = created[line['recipe']]
        return resolved
    if 'ingredient' not in line:
        return line
    resolved = {key: value for key, value in line.items() if key != 'ingredient'}
    ingredient = catalogue_repo.find_ingredient(conn, line['ingredient'])
    if ingredient is None:
        raise LookupError(f'the seed names an ingredient the catalogue lacks: {line["ingredient"]!r}')
    resolved['ingredient_id'] = ingredient.id
    return resolved
