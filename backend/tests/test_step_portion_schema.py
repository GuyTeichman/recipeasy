"""Migration 0008 (#76): the portion of a line or earlier step a step input uses, and a version-6 upgrade.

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


def insert_recipe(conn) -> tuple[str, str, str, str]:
    """A recipe with one line (200 g of a new ingredient) and two steps; returns recipe, line, step 1, step 2."""
    recipe_id, line_id, first, second, ingredient_id = new_id(), new_id(), new_id(), new_id(), new_id()
    conn.execute(
        'INSERT INTO ingredient (id, name, name_key) VALUES (?, ?, ?)', (ingredient_id, 'Damson jam', 'damson jam')
    )
    conn.execute('INSERT INTO recipe (id, title) VALUES (?, ?)', (recipe_id, 'Damson slice'))
    conn.execute(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, unit, ingredient_id) '
        "VALUES (?, ?, 0, '200 g', 200, 'g', ?)",
        (line_id, recipe_id, ingredient_id),
    )
    conn.executemany(
        'INSERT INTO step (id, recipe_id, position, text) VALUES (?, ?, ?, ?)',
        [(first, recipe_id, 0, 'Spread half the jam.'), (second, recipe_id, 1, 'Top with the rest.')],
    )
    return recipe_id, line_id, first, second


def insert_input(conn, recipe_id, step_id, *, line_id=None, from_step_id=None, kind=None, value=None) -> None:
    conn.execute(
        'INSERT INTO step_input (recipe_id, step_id, line_id, from_step_id, portion_kind, portion_value) '
        'VALUES (?, ?, ?, ?, ?, ?)',
        (recipe_id, step_id, line_id, from_step_id, kind, value),
    )


# ---- upgrade ----


def test_0008_upgrades_a_version_6_database_and_keeps_its_step_inputs(tmp_path):
    # Plain SQL, as version 6 wrote it: no portion columns yet.
    conn = migrated_to_version_6(tmp_path)
    recipe_id, line_id, first, second = insert_recipe(conn)
    conn.executemany(
        'INSERT INTO step_input (recipe_id, step_id, line_id, from_step_id) VALUES (?, ?, ?, ?)',
        [(recipe_id, first, line_id, None), (recipe_id, second, line_id, None), (recipe_id, second, None, first)],
    )

    assert db.migrate(conn)[:2] == [7, 8]  # 0007 servings, 0008 step input portions; later ones may follow

    assert db.schema_version(conn) == len(db.load_migrations())
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    rows = conn.execute('SELECT portion_kind, portion_value FROM step_input ORDER BY rowid').fetchall()
    assert [tuple(row) for row in rows] == [(None, None)] * 3  # no portion: the whole, as before
    loaded = repo.get_recipe(conn, recipe_id)
    assert loaded.steps[0].input_line_ids == (line_id,)
    assert loaded.steps[1].input_line_ids == (line_id,)
    assert loaded.steps[1].input_step_ids == (first,)
    assert [step.portions for step in loaded.steps] == [(), ()]
    conn.close()


# ---- the columns ----


def test_an_input_takes_a_fraction_or_an_amount(conn):
    recipe_id, line_id, first, second = insert_recipe(conn)
    insert_input(conn, recipe_id, first, line_id=line_id, kind='fraction', value=0.5)
    insert_input(conn, recipe_id, second, line_id=line_id, kind='amount', value=100.0)
    insert_input(conn, recipe_id, second, from_step_id=first, kind='fraction', value=1.0)
    rows = conn.execute('SELECT portion_kind, portion_value FROM step_input ORDER BY rowid').fetchall()
    assert [tuple(row) for row in rows] == [('fraction', 0.5), ('amount', 100.0), ('fraction', 1.0)]


def test_an_unknown_kind_is_refused(conn):
    recipe_id, line_id, first, _ = insert_recipe(conn)
    with pytest.raises(sqlite3.IntegrityError, match='CHECK'):
        insert_input(conn, recipe_id, first, line_id=line_id, kind='percent', value=50.0)


@pytest.mark.parametrize(('kind', 'value'), [('fraction', None), (None, 0.5)])
def test_a_kind_and_a_value_go_together(conn, kind, value):
    recipe_id, line_id, first, _ = insert_recipe(conn)
    with pytest.raises(sqlite3.IntegrityError, match='CHECK'):
        insert_input(conn, recipe_id, first, line_id=line_id, kind=kind, value=value)


@pytest.mark.parametrize(('kind', 'value'), [('fraction', 0.0), ('amount', 0.0), ('amount', -5.0)])
def test_a_portion_must_be_above_zero(conn, kind, value):
    recipe_id, line_id, first, _ = insert_recipe(conn)
    with pytest.raises(sqlite3.IntegrityError, match='CHECK'):
        insert_input(conn, recipe_id, first, line_id=line_id, kind=kind, value=value)


def test_a_fraction_is_at_most_the_whole(conn):
    recipe_id, line_id, first, _ = insert_recipe(conn)
    with pytest.raises(sqlite3.IntegrityError, match='CHECK'):
        insert_input(conn, recipe_id, first, line_id=line_id, kind='fraction', value=1.5)


def test_an_amount_may_be_more_than_one(conn):
    recipe_id, line_id, first, _ = insert_recipe(conn)
    insert_input(conn, recipe_id, first, line_id=line_id, kind='amount', value=150.0)


def test_an_input_from_a_step_takes_a_fraction_only(conn):
    recipe_id, _, first, second = insert_recipe(conn)
    with pytest.raises(sqlite3.IntegrityError, match='CHECK'):
        insert_input(conn, recipe_id, second, from_step_id=first, kind='amount', value=100.0)
