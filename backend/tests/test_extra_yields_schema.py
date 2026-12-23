"""Migration 0027 (#257): a recipe's extra yields, and a version-26 database with data upgrading.

State is built with plain INSERTs of invented sample data, on a fully migrated database or, for the upgrade, on one
migrated with only the migrations shipped by version 26.
"""

import sqlite3

import pytest
from helpers import migrated_to, new_id

from recipeasy import db
from recipeasy.domain.recipe import ExtraYield
from recipeasy.repositories import recipes as repo


def insert_recipe(conn, title, **columns) -> str:
    recipe_id = new_id()
    names = ', '.join(['id', 'title', *columns])
    marks = ', '.join('?' * (len(columns) + 2))
    conn.execute(f'INSERT INTO recipe ({names}) VALUES ({marks})', (recipe_id, title, *columns.values()))
    return recipe_id


def test_0027_upgrades_a_version_26_database_and_its_recipes_have_no_extra_yields(tmp_path):
    conn = migrated_to(tmp_path, 26)
    cream = insert_recipe(conn, 'Buttercream', yield_quantity=1.0, yield_unit='batch', tin_size='bowl')
    conn.commit()

    applied = db.migrate(conn)

    assert applied[0] == 27
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    recipe = repo.get_recipe(conn, cream)
    assert (recipe.yield_quantity, recipe.yield_unit, recipe.tin_size, recipe.extra_yields) == (1, 'batch', 'bowl', ())


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / 'test.db')
    db.migrate(connection)
    yield connection
    connection.close()


def test_extra_yields_go_with_their_recipe(conn):
    cake = insert_recipe(conn, 'Cake', yield_quantity=2.0, yield_unit='layers')
    conn.execute(
        'INSERT INTO recipe_extra_yield (recipe_id, position, quantity, unit, tin) '
        "VALUES (?, 0, 18, 'cupcakes', 'muffin')",
        (cake,),
    )
    assert repo.get_recipe(conn, cake).extra_yields == (ExtraYield(quantity=18, unit='cupcakes', tin='muffin'),)
    conn.execute('DELETE FROM recipe WHERE id = ?', (cake,))
    assert conn.execute('SELECT count(*) FROM recipe_extra_yield').fetchone()[0] == 0


@pytest.mark.parametrize(
    ('quantity', 'unit', 'note', 'tin'),
    [
        (0, 'cups', None, None),
        (-1, 'cups', None, None),
        (2, ' ', None, None),
        (2, 'cups', '', None),
        (2, 'cups', None, ' '),
    ],
)
def test_the_schema_refuses_a_bad_extra_yield(conn, quantity, unit, note, tin):
    cake = insert_recipe(conn, 'Cake', yield_quantity=2.0, yield_unit='layers')
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            'INSERT INTO recipe_extra_yield (recipe_id, position, quantity, unit, note, tin) VALUES (?, 0, ?, ?, ?, ?)',
            (cake, quantity, unit, note, tin),
        )


def test_two_extra_yields_cannot_share_a_place(conn):
    cake = insert_recipe(conn, 'Cake', yield_quantity=2.0, yield_unit='layers')
    conn.execute(
        "INSERT INTO recipe_extra_yield (recipe_id, position, quantity, unit) VALUES (?, 0, 18, 'cupcakes')", (cake,)
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO recipe_extra_yield (recipe_id, position, quantity, unit) VALUES (?, 0, 1, 'l')", (cake,)
        )
