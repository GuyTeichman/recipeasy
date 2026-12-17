"""Migration 0009 (#33): the resolved-recipe tables, an upgrade from version 8 with data in it, and the
start-up build that fills them.

Version 8's data is written in plain SQL, as version 8 wrote it, with invented sample recipes.
"""

import json
import shutil
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from recipeasy import db, rebuild
from recipeasy.main import create_app
from recipeasy.repositories import resolved


def new_id() -> str:
    return str(uuid.uuid4())


def migrated_to_version_8(path) -> sqlite3.Connection:
    """A database at `path`/recipeasy.db migrated with only the migrations that had shipped by version 8."""
    shipped = path / 'migrations-v8'
    shipped.mkdir(parents=True)
    for path_ in sorted(db.MIGRATIONS_DIR.glob('000[1-8]_*.sql')):
        shutil.copy(path_, shipped / path_.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == [1, 2, 3, 4, 5, 6, 7, 8]
    return conn


def insert_version_8_data(conn) -> dict[str, str]:
    """A shortbread (butter, flour) with a variant that adds a tag, a trifle using it, as version 8 stored them."""
    ids = {name: new_id() for name in ('shortbread', 'trifle', 'variant', 'tag', 'l1', 'l2', 'l3')}
    butter = conn.execute("SELECT id FROM ingredient WHERE name_key = 'butter'").fetchone()[0]
    flour = conn.execute("SELECT id FROM ingredient WHERE name_key = 'all-purpose flour'").fetchone()[0]
    ids |= {'butter': butter, 'flour': flour}
    conn.execute(
        'INSERT INTO recipe (id, title, work_time_s, total_time_s, complexity) VALUES (?, ?, 600, 3600, 2)',
        (ids['shortbread'], 'Shortbread'),
    )
    conn.execute('INSERT INTO recipe (id, title) VALUES (?, ?)', (ids['trifle'], 'Trifle'))
    conn.executemany(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, unit, ingredient_id, '
        'sub_recipe_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        [
            (ids['l1'], ids['shortbread'], 0, '100 g', 100, 'g', butter, None),
            (ids['l2'], ids['shortbread'], 1, '150 g', 150, 'g', flour, None),
            (ids['l3'], ids['trifle'], 0, '1', 1, 'x', None, ids['shortbread']),
        ],
    )
    conn.execute(
        "INSERT INTO tag (id, name, name_key, kind) VALUES (?, 'Christmas', 'christmas', 'occasion')", (ids['tag'],)
    )
    conn.execute(
        'INSERT INTO variant (id, base_recipe_id, name, name_key, format_version, operations) '
        "VALUES (?, ?, 'Festive', 'festive', 1, ?)",
        (ids['variant'], ids['shortbread'], json.dumps([{'op': 'add_tag', 'tag_id': ids['tag']}])),
    )
    return ids


def test_0009_upgrades_a_version_8_database_and_keeps_its_data(tmp_path):
    conn = migrated_to_version_8(tmp_path)
    ids = insert_version_8_data(conn)

    assert db.migrate(conn)[0] == 9  # later migrations may follow
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    # Nothing existing changed; the new tables are empty until the app builds them.
    assert conn.execute('SELECT count(*) FROM recipe').fetchone()[0] == 2
    assert conn.execute('SELECT count(*) FROM variant').fetchone()[0] == 1
    assert conn.execute('SELECT count(*) FROM resolved_recipe').fetchone()[0] == 0
    assert resolved.stored_build_version(conn) == 0
    conn.close()

    # The first start-up builds the rows: the shortbread, its variant and the trifle.
    create_app(data_dir=tmp_path)
    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    assert resolved.stored_build_version(conn) == resolved.BUILD_VERSION
    found = {
        (row['recipe_id'], row['variant_id']): row for row in conn.execute('SELECT * FROM resolved_recipe').fetchall()
    }
    assert set(found) == {(ids['shortbread'], None), (ids['shortbread'], ids['variant']), (ids['trifle'], None)}
    festive = found[(ids['shortbread'], ids['variant'])]
    assert (festive['title'], festive['variant_name'], festive['total_time_s'], festive['problem']) == (
        'Shortbread',
        'Festive',
        3600,
        None,
    )
    tags = conn.execute('SELECT tag_id FROM resolved_tag WHERE resolved_id = ?', (festive['id'],)).fetchall()
    assert [row[0] for row in tags] == [ids['tag']]
    trifle = found[(ids['trifle'], None)]
    ingredients = conn.execute(
        'SELECT ingredient_id FROM resolved_ingredient WHERE resolved_id = ?', (trifle['id'],)
    ).fetchall()
    assert {row[0] for row in ingredients} == {ids['butter'], ids['flour']}  # through the shortbread
    conn.close()


def test_only_one_row_per_base_and_per_variant(conn):
    recipe_id = new_id()
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Scone')", (recipe_id,))
    insert = 'INSERT INTO resolved_recipe (recipe_id, title, derived_tags_hidden) VALUES (?, ?, 0)'
    conn.execute(insert, (recipe_id, 'Scone'))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, (recipe_id, 'Scone'))


def test_a_problem_row_must_hide_derived_tags(conn):
    recipe_id = new_id()
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Scone')", (recipe_id,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO resolved_recipe (recipe_id, title, derived_tags_hidden, problem) VALUES (?, 'Scone', 0, "
            "'unresolvable')",
            (recipe_id,),
        )


# ---- start-up and the maintenance command ----


def test_start_up_rebuilds_rows_built_by_another_version(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        client.post('/api/recipes', json={'title': 'Flapjack'})
    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    conn.execute('DELETE FROM resolved_recipe')
    conn.execute('UPDATE resolved_meta SET build_version = ?', (resolved.BUILD_VERSION - 1,))
    conn.close()

    create_app(data_dir=tmp_path)

    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    assert [row[0] for row in conn.execute('SELECT title FROM resolved_recipe')] == ['Flapjack']
    assert resolved.stored_build_version(conn) == resolved.BUILD_VERSION
    conn.close()


def test_start_up_leaves_current_rows_alone(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        client.post('/api/recipes', json={'title': 'Flapjack'})
    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    conn.execute('DELETE FROM resolved_recipe')  # a current build is trusted, not re-checked row by row
    conn.close()

    create_app(data_dir=tmp_path)

    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    assert conn.execute('SELECT count(*) FROM resolved_recipe').fetchone()[0] == 0
    assert resolved.ensure_current(conn) is False
    conn.close()


def test_the_rebuild_command_rebuilds_every_row(tmp_path, capsys):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        client.post('/api/recipes', json={'title': 'Flapjack'})
        client.post('/api/recipes', json={'title': 'Rock cake'})
    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    conn.execute('DELETE FROM resolved_recipe')
    conn.close()

    assert rebuild.main(['--data-dir', str(tmp_path)]) == 0

    assert capsys.readouterr().out.strip() == f'Rebuilt 2 resolved recipes in {tmp_path.resolve()}'
    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    assert sorted(row[0] for row in conn.execute('SELECT title FROM resolved_recipe')) == ['Flapjack', 'Rock cake']
    conn.close()


def test_the_rebuild_command_refuses_a_dir_with_no_database(tmp_path, capsys):
    assert rebuild.main(['--data-dir', str(tmp_path / 'nowhere')]) == 1
    assert 'no Recipeasy database' in capsys.readouterr().err
    assert not (tmp_path / 'nowhere').exists()
