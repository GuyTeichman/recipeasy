"""Migration 0028 (#268): a recipe's aliases, and a version-27 database with data upgrading.

State is built with plain INSERTs of invented sample data, on a fully migrated database or, for the upgrade, on one
migrated with only the migrations shipped by version 27.
"""

import shutil
import sqlite3
import uuid

import pytest

from recipeasy import db
from recipeasy.repositories import recipes as repo


def new_id() -> str:
    return str(uuid.uuid4())


def migrated_to_version_27(tmp_path) -> sqlite3.Connection:
    shipped = tmp_path / 'migrations-v27'
    shipped.mkdir()
    for path in sorted(db.MIGRATIONS_DIR.glob('*.sql')):
        if int(path.name[:4]) <= 27:
            shutil.copy(path, shipped / path.name)
    conn = db.connect(tmp_path / 'v27.db')
    assert db.migrate(conn, shipped)[-1] == 27
    return conn


def insert_recipe(conn, title) -> str:
    recipe_id = new_id()
    conn.execute('INSERT INTO recipe (id, title) VALUES (?, ?)', (recipe_id, title))
    return recipe_id


def test_0028_upgrades_a_version_27_database_and_its_recipes_have_no_aliases(tmp_path):
    conn = migrated_to_version_27(tmp_path)
    # Two recipes of one title: allowed before aliases, and kept.
    first = insert_recipe(conn, 'Vegan chocolate cake')
    second = insert_recipe(conn, 'Vegan chocolate cake')
    conn.commit()

    applied = db.migrate(conn)

    assert applied[0] == 28
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    for recipe_id in (first, second):
        recipe = repo.get_recipe(conn, recipe_id)
        assert (recipe.title, recipe.aliases, recipe.revision) == ('Vegan chocolate cake', (), 1)


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / 'test.db')
    db.migrate(connection)
    yield connection
    connection.close()


def add_alias(conn, recipe_id, position, alias, key):
    conn.execute(
        'INSERT INTO recipe_alias (recipe_id, position, alias, alias_key) VALUES (?, ?, ?, ?)',
        (recipe_id, position, alias, key),
    )


def test_aliases_are_read_in_order_and_go_with_their_recipe(conn):
    cake = insert_recipe(conn, 'Vegan chocolate cake')
    add_alias(conn, cake, 1, 'Wacky cake', 'wacky cake')
    add_alias(conn, cake, 0, 'Depression cake', 'depression cake')
    assert repo.get_recipe(conn, cake).aliases == ('Depression cake', 'Wacky cake')
    conn.execute('DELETE FROM recipe WHERE id = ?', (cake,))
    assert conn.execute('SELECT count(*) FROM recipe_alias').fetchone()[0] == 0


def test_no_two_aliases_share_a_key_in_the_whole_library(conn):
    cake = insert_recipe(conn, 'Vegan chocolate cake')
    other = insert_recipe(conn, 'Crazy cake')
    add_alias(conn, cake, 0, 'Wacky cake', 'wacky cake')
    with pytest.raises(sqlite3.IntegrityError):
        add_alias(conn, other, 0, 'WACKY CAKE', 'wacky cake')


@pytest.mark.parametrize(('position', 'alias', 'key'), [(-1, 'SMBC', 'smbc'), (0, ' ', 'x'), (0, 'SMBC', '')])
def test_the_schema_refuses_a_bad_alias(conn, position, alias, key):
    cream = insert_recipe(conn, 'Swiss meringue buttercream')
    with pytest.raises(sqlite3.IntegrityError):
        add_alias(conn, cream, position, alias, key)


def test_two_aliases_cannot_share_a_place(conn):
    cream = insert_recipe(conn, 'Swiss meringue buttercream')
    add_alias(conn, cream, 0, 'SMBC', 'smbc')
    with pytest.raises(sqlite3.IntegrityError):
        add_alias(conn, cream, 0, 'Swiss buttercream', 'swiss buttercream')
