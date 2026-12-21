"""Migration 0016 (#124): `ingredient.plural_name`, and an upgrade that keeps version 15's data.

Version 15's data is written in plain SQL, as version 15 stored it, with an invented sample recipe.
"""

import shutil
import sqlite3
import uuid

import pytest
from before_curated import migrations_before_curated
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.main import create_app
from recipeasy.services.library_import import HEBREW_INGREDIENTS_0019

EGG = 'a3a6b963-6907-4629-95a0-320bde2fd067'  # seeded by 0003, shown as a count by 0010


def migrated_to_version_15(path) -> sqlite3.Connection:
    """A database at `path`/recipeasy.db migrated with only the migrations that had shipped by version 15."""
    shipped = path / 'migrations-v15'
    shipped.mkdir(parents=True)
    for path_ in sorted(p for p in db.MIGRATIONS_DIR.glob('*.sql') if int(p.name[:4]) <= 15):
        shutil.copy(path_, shipped / path_.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, 16))
    return conn


def test_0016_upgrades_a_version_15_database_and_its_lines_read_by_rule(tmp_path):
    conn = migrated_to_version_15(tmp_path)
    ids = {name: str(uuid.uuid4()) for name in ('quiche', 'line', 'chive')}
    conn.execute("INSERT INTO ingredient (id, name, name_key) VALUES (?, 'Chive', 'chive')", (ids['chive'],))
    conn.execute("INSERT INTO recipe (id, title, region) VALUES (?, 'Sample quiche', 'us')", (ids['quiche'],))
    conn.execute(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, ingredient_id, item_size) '
        "VALUES (?, ?, 0, '3', 3, ?, 'l')",
        (ids['line'], ids['quiche'], EGG),
    )
    # By the columns each had: a later migration adds some (0018's recipe.revision).
    columns = {
        table: ', '.join(row['name'] for row in conn.execute(f'PRAGMA table_info({table})'))
        for table in ('recipe', 'ingredient_line', 'ingredient')
    }
    before = {
        table: [tuple(row) for row in conn.execute(f'SELECT {columns[table]} FROM {table} ORDER BY id')]
        for table in ('recipe', 'ingredient_line', 'ingredient')
    }
    before_columns = conn.execute('PRAGMA table_info(ingredient)').fetchall()

    # Up to before the curated catalogue (#233), whose additions tests/test_curated_migration.py checks.
    assert db.migrate(conn, migrations_before_curated(tmp_path))[0] == 16  # later migrations may follow

    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    for table in ('recipe', 'ingredient_line'):
        found = conn.execute(f'SELECT {columns[table]} FROM {table} ORDER BY id')
        assert [tuple(row) for row in found] == before[table], table
    # Every ingredient keeps its columns and reads its plural by rule. Compared by name: 0017 (#169) later replaces
    # display_as_count with measured_as.
    # The two ingredients 0019 (#181) adds later are no rows version 15 had.
    added = {ingredient[0] for ingredient in HEBREW_INGREDIENTS_0019}
    after = [row for row in conn.execute('SELECT * FROM ingredient ORDER BY id') if row['id'] not in added]
    old_columns = [column[1] for column in before_columns if column[1] != 'display_as_count']
    assert [tuple(row[name] for name in old_columns) for row in after] == [
        tuple(value for column, value in zip(before_columns, row, strict=True) if column[1] != 'display_as_count')
        for row in before['ingredient']
    ]
    assert {row['plural_name'] for row in after} == {None}
    conn.close()

    with TestClient(create_app(data_dir=tmp_path)) as client:
        line = client.get(f'/api/recipes/{ids["quiche"]}/view').json()['lines'][0]
    # Unchanged apart from the plural and the case: "3 large eggs (150 g)", the stored name still "Egg".
    assert (line['text'], line['display_name'], line['name'], line['weight_text']) == ('3', 'eggs', 'Egg', '150 g')


@pytest.mark.parametrize(
    ('value', 'accepted'),
    [("'loaves'", True), ('NULL', True), ("''", False), ("'   '", False), (f"'{'x' * 201}'", False)],
)
def test_the_column_refuses_a_blank_or_overlong_plural(conn, value, accepted):
    update = f'UPDATE ingredient SET plural_name = {value} WHERE id = ?'
    if accepted:
        conn.execute(update, (EGG,))
    else:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(update, (EGG,))
