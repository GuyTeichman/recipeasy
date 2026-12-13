"""Migration 0007 (#75): servings and a measured weight on `recipe`, and a version-6 database with data upgrading.

State is built with plain INSERTs of invented sample data, on a fully migrated database or, for the upgrade,
on one migrated with only the migrations shipped by version 6.
"""

import shutil
import sqlite3
import uuid

import pytest

from recipeasy import db
from recipeasy.repositories import recipes as repo


def new_id() -> str:
    return str(uuid.uuid4())


def migrated_to_version_6(tmp_path) -> sqlite3.Connection:
    """A database migrated with only the migrations that had shipped by version 6."""
    shipped = tmp_path / 'migrations-v6'
    shipped.mkdir()
    for path in sorted(db.MIGRATIONS_DIR.glob('000[123456]_*.sql')):
        shutil.copy(path, shipped / path.name)
    conn = db.connect(tmp_path / 'v6.db')
    assert db.migrate(conn, shipped) == [1, 2, 3, 4, 5, 6]
    return conn


def insert_recipe(conn, title='Fig loaf', **columns) -> str:
    recipe_id = new_id()
    names = ', '.join(['id', 'title', *columns])
    marks = ', '.join('?' * (len(columns) + 2))
    conn.execute(f'INSERT INTO recipe ({names}) VALUES ({marks})', (recipe_id, title, *columns.values()))
    return recipe_id


# ---- upgrade ----


def test_0007_upgrades_a_version_6_database_and_keeps_its_recipes(tmp_path):
    # Plain SQL, as version 6 wrote it: two layers of sponge, and a cake taking 400 g of a 1 kg cream.
    conn = migrated_to_version_6(tmp_path)
    sponge = insert_recipe(conn, 'Sponge', yield_quantity=2.0, yield_unit='layers', tin_size='20 cm round')
    cream = insert_recipe(conn, 'Cream', yield_quantity=1000.0, yield_unit='g')
    cake = insert_recipe(conn, 'Cake', yield_label='One cake')
    conn.execute(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, unit, sub_recipe_id) '
        "VALUES (?, ?, 0, '2', 2, 'x', ?), (?, ?, 1, '400', 400, 'g', ?)",
        (line_a := new_id(), cake, sponge, line_b := new_id(), cake, cream),
    )

    applied = db.migrate(conn)

    assert applied[0] == 7  # later migrations may follow it
    assert db.schema_version(conn) == len(db.load_migrations())
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    loaded_sponge = repo.get_recipe(conn, sponge)
    assert (loaded_sponge.yield_quantity, loaded_sponge.yield_unit, loaded_sponge.tin_size) == (
        2.0,
        'layers',
        '20 cm round',
    )
    # The new fields start empty: nothing is claimed that was never entered.
    assert (loaded_sponge.servings_low, loaded_sponge.servings_high, loaded_sponge.measured_weight_g) == (
        None,
        None,
        None,
    )
    loaded_cake = repo.get_recipe(conn, cake)
    assert loaded_cake.yield_label == 'One cake'
    assert [(line.id, line.quantity, line.unit, line.sub_recipe_id) for line in loaded_cake.lines] == [
        (line_a, 2.0, 'x', sponge),
        (line_b, 400.0, 'g', cream),
    ]
    conn.close()


# ---- the columns ----


def test_servings_and_measured_weight_are_stored(conn):
    recipe_id = insert_recipe(conn, servings_low=8, servings_high=10, measured_weight_g=1200.0)
    row = conn.execute('SELECT servings_low, servings_high, measured_weight_g FROM recipe WHERE id = ?', (recipe_id,))
    assert tuple(row.fetchone()) == (8, 10, 1200.0)


def test_a_single_number_of_servings_has_no_high_end(conn):
    recipe_id = insert_recipe(conn, servings_low=6)
    row = conn.execute('SELECT servings_low, servings_high FROM recipe WHERE id = ?', (recipe_id,)).fetchone()
    assert tuple(row) == (6, None)


def test_equal_ends_are_allowed(conn):
    insert_recipe(conn, servings_low=4, servings_high=4)


@pytest.mark.parametrize(
    'columns',
    [
        {'servings_low': 0},
        {'servings_low': -2},
        {'servings_low': 8, 'servings_high': 6},  # high below low
        {'servings_high': 6},  # a high end needs a low one
        {'measured_weight_g': 0.0},
        {'measured_weight_g': -5.0},
        {'servings_low': 2.5},  # STRICT: servings are whole
    ],
)
def test_bad_servings_or_weights_are_refused(conn, columns):
    with pytest.raises(sqlite3.IntegrityError):
        insert_recipe(conn, **columns)
