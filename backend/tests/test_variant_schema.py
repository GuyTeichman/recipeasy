"""Migration 0005: the variant table and a sub-recipe line's variant, as the approved plan on #27 says.

The rules are checked with plain SQL against a really migrated database; the upgrade is checked
from a version 4 database holding invented recipes, written as version 4 could write them.
"""

import json
import shutil
import sqlite3
import uuid

import pytest

from recipeasy import db
from recipeasy.repositories import recipes as recipe_repo


def new_id() -> str:
    return str(uuid.uuid4())


def add_recipe(conn, title='Sponge') -> str:
    rid = new_id()
    conn.execute('INSERT INTO recipe (id, title) VALUES (?, ?)', (rid, title))
    return rid


def add_variant(conn, base_recipe_id, name='Chocolate', **cols) -> str:
    vid = cols.pop('id', new_id())
    cols = {
        'id': vid,
        'base_recipe_id': base_recipe_id,
        'name': name,
        'name_key': name.casefold(),
        'format_version': 1,
        'operations': '[]',
    } | cols
    conn.execute(f'INSERT INTO variant ({", ".join(cols)}) VALUES ({", ".join("?" * len(cols))})', tuple(cols.values()))
    return vid


def add_sub_line(conn, recipe_id, sub_recipe_id, variant_id=None, position=0) -> str:
    lid = new_id()
    conn.execute(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity, unit, sub_recipe_id, sub_recipe_variant_id) '
        "VALUES (?, ?, ?, 2, 'x', ?, ?)",
        (lid, recipe_id, position, sub_recipe_id, variant_id),
    )
    return lid


def rejects(conn, sql, params=(), match=None):
    with pytest.raises(sqlite3.IntegrityError, match=match):
        conn.execute(sql, params)


# ---- upgrading a version 4 database ----


def migrated_to_version_4(tmp_path) -> sqlite3.Connection:
    """A database migrated with only the migrations that had shipped by version 4."""
    shipped = tmp_path / 'migrations-v4'
    shipped.mkdir()
    for path in sorted(db.MIGRATIONS_DIR.glob('000[1234]_*.sql')):
        shutil.copy(path, shipped / path.name)
    conn = db.connect(tmp_path / 'v4.db')
    assert db.migrate(conn, shipped) == [1, 2, 3, 4]
    return conn


def test_0005_applies_to_a_version_4_database_and_keeps_its_recipes(tmp_path):
    conn = migrated_to_version_4(tmp_path)
    # Written with plain SQL, as version 4 could: a sponge, and a layer cake taking 2x sponge,
    # with a step using that line.
    butter = conn.execute("SELECT id FROM ingredient WHERE name_key = 'butter'").fetchone()[0]
    sponge = add_recipe(conn, 'Sponge')
    cake = add_recipe(conn, 'Layer cake')
    conn.execute(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, unit, ingredient_id) '
        "VALUES (?, ?, 0, '200', 200, 'g', ?)",
        (butter_line := new_id(), sponge, butter),
    )
    conn.execute(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, unit, sub_recipe_id) '
        "VALUES (?, ?, 0, '2', 2, 'x', ?)",
        (sponge_line := new_id(), cake, sponge),
    )
    conn.execute(
        "INSERT INTO step (id, recipe_id, position, text) VALUES (?, ?, 0, 'Stack the sponges.')",
        (step := new_id(), cake),
    )
    conn.execute('INSERT INTO step_input (recipe_id, step_id, line_id) VALUES (?, ?, ?)', (cake, step, sponge_line))

    assert db.migrate(conn)[:2] == [5, 6]  # 0005 variants, 0006 step photos; later ones may follow
    assert db.schema_version(conn) == len(db.load_migrations())
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    assert conn.execute('SELECT count(*) FROM variant').fetchone()[0] == 0

    loaded = recipe_repo.get_recipe(conn, cake)
    assert [
        (line.id, line.quantity, line.unit, line.sub_recipe_id, line.sub_recipe_variant_id) for line in loaded.lines
    ] == [
        (sponge_line, 2.0, 'x', sponge, None)  # no variant: the sponge itself, as before
    ]
    assert loaded.steps[0].input_line_ids == (sponge_line,)
    sponge_loaded = recipe_repo.get_recipe(conn, sponge)
    assert [(line.id, line.quantity, line.ingredient_id) for line in sponge_loaded.lines] == [
        (butter_line, 200.0, butter)
    ]
    # And a version 4 recipe can now be given a variant, and a line can use it.
    chocolate = add_variant(conn, sponge)
    conn.execute('UPDATE ingredient_line SET sub_recipe_variant_id = ? WHERE id = ?', (chocolate, sponge_line))
    assert recipe_repo.get_recipe(conn, cake).lines[0].sub_recipe_variant_id == chocolate
    conn.close()


# ---- the variant table ----


def test_variant_table_is_strict(conn):
    assert conn.execute("SELECT strict FROM pragma_table_list WHERE name = 'variant'").fetchone()[0] == 1


def test_a_variant_reads_back_with_status_ok_and_timestamps(conn):
    sponge = add_recipe(conn)
    vid = add_variant(conn, sponge, operations=json.dumps([{'op': 'remove_line', 'line_id': new_id()}]))
    row = conn.execute('SELECT * FROM variant WHERE id = ?', (vid,)).fetchone()
    assert (row['base_recipe_id'], row['name'], row['format_version'], row['status']) == (sponge, 'Chocolate', 1, 'ok')
    assert row['created_at'].endswith('Z')
    assert row['updated_at'].endswith('Z')


@pytest.mark.parametrize(
    'cols',
    [
        {'id': 'NOT-A-UUID'},
        {'name': '   '},
        {'name_key': ''},
        {'format_version': 0},
        {'operations': 'not json'},
        {'operations': '{"op": "remove_line"}'},  # an object, not an array
        {'status': 'broken'},
    ],
)
def test_invalid_variant_rows_are_rejected(conn, cols):
    sponge = add_recipe(conn)
    with pytest.raises(sqlite3.IntegrityError):
        add_variant(conn, sponge, **cols)


def test_status_may_be_needs_review(conn):
    add_variant(conn, add_recipe(conn), status='needs_review')


def test_a_variant_needs_an_existing_base(conn):
    with pytest.raises(sqlite3.IntegrityError):
        add_variant(conn, new_id())


def test_variant_names_are_unique_per_base_by_name_key(conn):
    sponge, curd = add_recipe(conn, 'Sponge'), add_recipe(conn, 'Lemon curd')
    add_variant(conn, sponge, 'Chocolate')
    add_variant(conn, curd, 'Chocolate')  # another base may use the same name
    with pytest.raises(sqlite3.IntegrityError):
        add_variant(conn, sponge, 'CHOCOLATE')


def test_a_base_with_variants_cannot_be_deleted(conn):
    sponge = add_recipe(conn)
    add_variant(conn, sponge)
    rejects(conn, 'DELETE FROM recipe WHERE id = ?', (sponge,))


def test_a_variants_base_cannot_be_changed(conn):
    # Its operations target the base's line and step ids; on another recipe they would mean nothing.
    sponge, curd = add_recipe(conn, 'Sponge'), add_recipe(conn, 'Lemon curd')
    vid = add_variant(conn, sponge)
    rejects(conn, 'UPDATE variant SET base_recipe_id = ? WHERE id = ?', (curd, vid), match='base')
    conn.execute("UPDATE variant SET name = 'Cocoa', name_key = 'cocoa' WHERE id = ?", (vid,))  # other edits are fine


# ---- a sub-recipe line's variant ----


def test_a_sub_recipe_line_may_name_a_variant_of_its_sub_recipe(conn):
    sponge, cake = add_recipe(conn, 'Sponge'), add_recipe(conn, 'Layer cake')
    chocolate = add_variant(conn, sponge)
    line = add_sub_line(conn, cake, sponge, chocolate)
    assert conn.execute('SELECT sub_recipe_variant_id FROM ingredient_line WHERE id = ?', (line,)).fetchone()[0] == (
        chocolate
    )


def test_a_line_cannot_name_a_variant_of_another_recipe(conn):
    sponge, curd, cake = add_recipe(conn, 'Sponge'), add_recipe(conn, 'Lemon curd'), add_recipe(conn, 'Layer cake')
    lime = add_variant(conn, curd, 'Lime')
    with pytest.raises(sqlite3.IntegrityError, match='variant'):
        add_sub_line(conn, cake, sponge, lime)


def test_a_line_cannot_name_a_variant_that_does_not_exist(conn):
    sponge, cake = add_recipe(conn, 'Sponge'), add_recipe(conn, 'Layer cake')
    with pytest.raises(sqlite3.IntegrityError):
        add_sub_line(conn, cake, sponge, new_id())


def test_an_ingredient_line_cannot_name_a_variant(conn):
    sponge, cake = add_recipe(conn, 'Sponge'), add_recipe(conn, 'Layer cake')
    chocolate = add_variant(conn, sponge)
    butter = conn.execute("SELECT id FROM ingredient WHERE name_key = 'butter'").fetchone()[0]
    rejects(
        conn,
        'INSERT INTO ingredient_line (id, recipe_id, position, ingredient_id, sub_recipe_variant_id) '
        'VALUES (?, ?, 0, ?, ?)',
        (new_id(), cake, butter, chocolate),
    )


def test_updating_a_line_to_another_sub_recipe_or_variant_is_checked_too(conn):
    sponge, curd, cake = add_recipe(conn, 'Sponge'), add_recipe(conn, 'Lemon curd'), add_recipe(conn, 'Layer cake')
    chocolate, lime = add_variant(conn, sponge), add_variant(conn, curd, 'Lime')
    line = add_sub_line(conn, cake, sponge, chocolate)
    rejects(conn, 'UPDATE ingredient_line SET sub_recipe_id = ? WHERE id = ?', (curd, line), match='variant')
    rejects(conn, 'UPDATE ingredient_line SET sub_recipe_variant_id = ? WHERE id = ?', (lime, line), match='variant')
    conn.execute(
        'UPDATE ingredient_line SET sub_recipe_id = ?, sub_recipe_variant_id = ? WHERE id = ?', (curd, lime, line)
    )


def test_a_variant_in_use_cannot_be_deleted_and_an_unused_one_can(conn):
    sponge, cake = add_recipe(conn, 'Sponge'), add_recipe(conn, 'Layer cake')
    chocolate, vanilla = add_variant(conn, sponge), add_variant(conn, sponge, 'Vanilla')
    add_sub_line(conn, cake, sponge, chocolate)
    rejects(conn, 'DELETE FROM variant WHERE id = ?', (chocolate,))
    conn.execute('DELETE FROM variant WHERE id = ?', (vanilla,))


def test_deleting_the_recipe_that_uses_a_variant_removes_the_line_and_keeps_the_variant(conn):
    sponge, cake = add_recipe(conn, 'Sponge'), add_recipe(conn, 'Layer cake')
    chocolate = add_variant(conn, sponge)
    add_sub_line(conn, cake, sponge, chocolate)
    conn.execute('DELETE FROM recipe WHERE id = ?', (cake,))
    assert conn.execute('SELECT count(*) FROM variant WHERE id = ?', (chocolate,)).fetchone()[0] == 1
