"""Migration 0015 (#132): `resolved_recipe.contents_complete`, an upgrade from version 14, and the rebuild.

Version 14's data is written in plain SQL, as version 14 stored it, with an invented sample recipe.
"""

import shutil
import sqlite3
import uuid

import pytest

from recipeasy import db
from recipeasy.main import create_app
from recipeasy.repositories import resolved

SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'  # seeded by 0003


def new_id() -> str:
    return str(uuid.uuid4())


def migrated_to_version_14(path) -> sqlite3.Connection:
    """A database at `path`/recipeasy.db migrated with only the migrations that had shipped by version 14."""
    shipped = path / 'migrations-v14'
    shipped.mkdir(parents=True)
    for path_ in sorted(p for p in db.MIGRATIONS_DIR.glob('*.sql') if int(p.name[:4]) <= 14):
        shutil.copy(path_, shipped / path_.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, 15))
    return conn


def insert_version_14_data(conn) -> dict[str, str]:
    """A fruit tart (sugar and an empty filling) as version 14 stored it, with the rows its start-up built."""
    ids = {name: new_id() for name in ('tart', 'filling', 'sugar_line', 'filling_line')}
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Fruit tart')", (ids['tart'],))
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Filling')", (ids['filling'],))
    conn.executemany(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, unit, ingredient_id, '
        'sub_recipe_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        [
            (ids['sugar_line'], ids['tart'], 0, '200 g', 200, 'g', SUGAR, None),
            (ids['filling_line'], ids['tart'], 1, '1', 1, 'x', None, ids['filling']),
        ],
    )
    # The rows version 14's start-up built (build 3): the tart's holds its sugar, so the old filter let it pass.
    for recipe_id, title in ((ids['tart'], 'Fruit tart'), (ids['filling'], 'Filling')):
        resolved_id = conn.execute(
            'INSERT INTO resolved_recipe (recipe_id, variant_id, title, derived_tags_hidden, kosher_label, '
            "search_title) VALUES (?, NULL, ?, 0, 'unknown', lower(?))",
            (recipe_id, title, title),
        ).lastrowid
        if recipe_id == ids['tart']:
            conn.execute(
                'INSERT INTO resolved_ingredient (resolved_id, ingredient_id, optional) VALUES (?, ?, 0)',
                (resolved_id, SUGAR),
            )
    conn.execute('UPDATE resolved_meta SET build_version = 3')
    return ids


def _columns(conn, table) -> str:
    return ', '.join(row['name'] for row in conn.execute(f'PRAGMA table_info({table})'))


def test_0015_upgrades_a_version_14_database_and_the_start_up_rebuilds_the_rows(tmp_path):
    conn = migrated_to_version_14(tmp_path)
    ids = insert_version_14_data(conn)
    # By the columns each had: a later migration adds some (0018's recipe.revision).
    columns = {table: _columns(conn, table) for table in ('recipe', 'ingredient_line')}
    before = {
        table: conn.execute(f'SELECT {columns[table]} FROM {table} ORDER BY id').fetchall()
        for table in ('recipe', 'ingredient_line')
    }

    assert db.migrate(conn)[0] == 15  # later migrations may follow
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    # The cook's data is unchanged.
    for table, rows in before.items():
        found = conn.execute(f'SELECT {columns[table]} FROM {table} ORDER BY id')
        assert [tuple(row) for row in found] == [tuple(r) for r in rows]
    # The derived rows are cleared, for the start-up to build again with the new column.
    for table in ('resolved_recipe', 'resolved_ingredient', 'resolved_tag', 'resolved_derived_tag'):
        assert conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] == 0, table
    assert resolved.stored_build_version(conn) == 0
    conn.close()

    create_app(data_dir=tmp_path)

    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    assert resolved.stored_build_version(conn) == resolved.BUILD_VERSION == 5  # 5: aliases in the search text (#268)
    stored = {row['recipe_id']: row['contents_complete'] for row in conn.execute('SELECT * FROM resolved_recipe')}
    assert stored == {ids['tart']: 0, ids['filling']: 0}
    conn.close()


@pytest.mark.parametrize(
    ('values', 'accepted'),
    [
        ('0, NULL', True),
        ('1, NULL', True),
        ("0, 'unresolvable'", True),
        ("1, 'unresolvable'", False),  # a row that was never read cannot have complete contents
        ('2, NULL', False),
    ],
)
def test_contents_complete_is_a_flag_and_never_set_on_a_problem_row(conn, values, accepted):
    recipe_id = new_id()
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Plain scone')", (recipe_id,))
    insert = (
        'INSERT INTO resolved_recipe (recipe_id, title, derived_tags_hidden, contents_complete, problem) '
        f"VALUES (?, 'Plain scone', 1, {values})"
    )
    if accepted:
        conn.execute(insert, (recipe_id,))
    else:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(insert, (recipe_id,))


def test_a_row_written_without_the_flag_reads_incomplete(conn):
    # The safe default: a row that never set it fails every exclusion rather than passing one.
    recipe_id = new_id()
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Plain scone')", (recipe_id,))
    conn.execute(
        "INSERT INTO resolved_recipe (recipe_id, title, derived_tags_hidden) VALUES (?, 'Plain scone', 1)", (recipe_id,)
    )
    assert conn.execute('SELECT contents_complete FROM resolved_recipe').fetchone()[0] == 0
