"""`recipeasy-seed --data-dir <dir>`: fill a throwaway data dir with the invented sample recipes.

For development and PR screenshots, so neither ever needs the author's real data. `--data-dir` is
required and there is deliberately no fallback to RECIPEASY_DATA_DIR or ./data: a seed must never
land in the real database by accident. A database that already holds any recipe is refused.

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
from recipeasy.api.recipes import RecipeIn
from recipeasy.repositories import catalogue as catalogue_repo
from recipeasy.repositories import recipes as recipes_repo
from recipeasy.seed_data import INGREDIENTS, RECIPES, RecipeSpec

__all__ = ['INGREDIENTS', 'RECIPES', 'NotEmptyError', 'main', 'seed']


class NotEmptyError(Exception):
    """The database already holds recipes, so seeding it would mix sample data into real data."""


def main(argv: list[str] | None = None) -> int:
    """Run the command; return the process exit code (argparse exits with 2 on bad arguments)."""
    parser = argparse.ArgumentParser(
        prog='recipeasy-seed', description='Fill a throwaway data dir with invented sample recipes.'
    )
    parser.add_argument(
        '--data-dir',
        required=True,
        type=Path,
        help='The data dir to seed (created if missing). Never defaults to RECIPEASY_DATA_DIR.',
    )
    args = parser.parse_args(argv)
    data_dir = args.data_dir.resolve()
    try:
        titles = seed(data_dir)
    except NotEmptyError as exc:
        print(f'recipeasy-seed: {exc}', file=sys.stderr)
        return 1
    print(f'Seeded {len(titles)} recipes into {data_dir}:')
    for title in titles:
        print(f'  - {title}')
    return 0


def seed(data_dir: Path) -> list[str]:
    """Create or open the database in `data_dir`, add the sample ingredients and recipes; return the titles."""
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = db.open_database(data_dir)
    saved: list[str] = []
    try:
        with db.transaction(conn):
            # Checked inside the write transaction, so nothing can add a recipe between check and write.
            count = conn.execute('SELECT count(*) FROM recipe').fetchone()[0]
            if count:
                raise NotEmptyError(f'{data_dir} already has recipes ({count}); seed only an empty, throwaway data dir')
            for spec in INGREDIENTS:
                if catalogue_repo.find_ingredient(conn, spec['name']) is None:
                    catalogue_repo.create_ingredient(conn, IngredientIn(**spec).to_domain(str(uuid.uuid4())))
            titles = []
            for spec in RECIPES:
                recipe_id = _create_recipe(conn, spec)
                if (make_photo := spec.get('photo')) is not None:
                    stored = photos.save(data_dir, photos.prepare(make_photo()))
                    saved.append(stored)
                    recipes_repo.set_photo(conn, recipe_id, stored)
                titles.append(spec['title'])
    except BaseException:
        for stored in saved:
            photos.remove(data_dir, stored)  # rolled back: nothing refers to them
        raise
    finally:
        conn.close()
    return titles


def _create_recipe(conn: sqlite3.Connection, spec: RecipeSpec) -> str:
    """Store one recipe spec through the API's request model and the repository; return its id."""
    body = {key: value for key, value in spec.items() if key != 'photo'}
    body['lines'] = [_resolve_line(conn, line) for line in spec.get('lines', [])]
    recipe, minted = RecipeIn(**body).to_domain(str(uuid.uuid4()))
    return recipes_repo.create_recipe(conn, recipe, minted_ids=minted).id


def _resolve_line(conn: sqlite3.Connection, line: dict) -> dict:
    """Swap a line's ingredient name for the catalogue id it names."""
    if 'ingredient' not in line:
        return line
    resolved = {key: value for key, value in line.items() if key != 'ingredient'}
    ingredient = catalogue_repo.find_ingredient(conn, line['ingredient'])
    if ingredient is None:
        raise LookupError(f'the seed names an ingredient the catalogue lacks: {line["ingredient"]!r}')
    resolved['ingredient_id'] = ingredient.id
    return resolved
