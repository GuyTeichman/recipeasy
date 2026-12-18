"""Migration 0010 (#67): `ingredient.display_as_count`, seeded on for the seeded eggs, and a version-8 upgrade.

State is built with plain SQL of invented sample data, as version 9 wrote it, on a database migrated with
only the migrations shipped by version 9. Since 0017 (#169) the flag is `measured_as = 'count'`, which is what a
fully migrated database is checked for.
"""

import shutil
import sqlite3
import uuid

import pytest

from recipeasy import db
from recipeasy.repositories import catalogue as repo
from recipeasy.repositories import recipes as recipe_repo

EGG = 'a3a6b963-6907-4629-95a0-320bde2fd067'
EGG_WHITE = 'e8683088-8ea9-43c2-8126-c70777236012'
EGG_YOLK = '2a3ae74a-bfd0-4927-b3a9-64ab6458da4b'


def new_id() -> str:
    return str(uuid.uuid4())


def migrated_to_version_9(tmp_path) -> sqlite3.Connection:
    """A database migrated with only the migrations that had shipped by version 9."""
    shipped = tmp_path / 'migrations-v9'
    shipped.mkdir()
    for path in sorted(db.MIGRATIONS_DIR.glob('000[123456789]_*.sql')):
        shutil.copy(path, shipped / path.name)
    conn = db.connect(tmp_path / 'v9.db')
    assert db.migrate(conn, shipped) == [1, 2, 3, 4, 5, 6, 7, 8, 9]
    return conn


def flagged(conn) -> dict[str, str]:
    """Id -> name of every ingredient shown as a count."""
    return dict(conn.execute("SELECT id, name FROM ingredient WHERE measured_as = 'count'").fetchall())


def test_a_fresh_database_shows_the_three_seeded_eggs_as_counts(conn):
    assert flagged(conn) == {EGG: 'Egg', EGG_WHITE: 'Egg white', EGG_YOLK: 'Egg yolk'}
    assert repo.get_ingredient(conn, EGG).display_as_count is True
    # A stick of butter is a count too, but butter in grams reads fine: off unless switched on.
    assert repo.find_ingredient(conn, 'Butter').display_as_count is False


def test_the_column_takes_only_0_or_1(tmp_path):
    shipped = tmp_path / 'migrations-v10'
    shipped.mkdir()
    for path in sorted(p for p in db.MIGRATIONS_DIR.glob('*.sql') if int(p.name[:4]) <= 10):
        shutil.copy(path, shipped / path.name)
    conn = db.connect(tmp_path / 'v10.db')
    db.migrate(conn, shipped)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute('UPDATE ingredient SET display_as_count = 2 WHERE id = ?', (EGG,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute('UPDATE ingredient SET display_as_count = NULL WHERE id = ?', (EGG,))


def test_0010_upgrades_a_version_9_database_and_yields_to_the_users_edits(tmp_path):
    conn = migrated_to_version_9(tmp_path)
    # Plain SQL, as version 9 wrote it. The user weighed their own eggs (an edited row, still an egg),
    # renamed the seeded egg white to something else, deleted the seeded yolk, and added a quail egg.
    conn.execute('UPDATE ingredient SET density_g_per_ml = 1.03, density_source = ? WHERE id = ?', ('my jug', EGG))
    conn.execute("UPDATE ingredient_item_weight SET weight_g = 52, source = 'my scale' WHERE ingredient_id = ?", (EGG,))
    conn.execute("UPDATE ingredient SET name = 'Aquafaba', name_key = 'aquafaba' WHERE id = ?", (EGG_WHITE,))
    conn.execute('DELETE FROM ingredient_item_weight WHERE ingredient_id = ?', (EGG_YOLK,))
    conn.execute('DELETE FROM ingredient WHERE id = ?', (EGG_YOLK,))
    quail = new_id()
    conn.execute("INSERT INTO ingredient (id, name, name_key) VALUES (?, 'Quail egg', 'quail egg')", (quail,))
    conn.execute(
        "INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g, source) VALUES (?, 'each', 9, 'mine')",
        (quail,),
    )
    # A recipe with a counted egg line (3 large x 52 g = 156 g, normalised by version 9) and a grams line.
    recipe_id, count_line, grams_line = new_id(), new_id(), new_id()
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Sample custard')", (recipe_id,))
    conn.executemany(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, unit, item_size, '
        'ingredient_id, normalised_quantity, normalised_unit) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        [
            (count_line, recipe_id, 0, '3', 3, None, 'l', EGG, 156, 'g'),
            (grams_line, recipe_id, 1, '20', 20, 'g', None, quail, 20, 'g'),
        ],
    )

    assert db.migrate(conn)[:1] == [10]

    assert db.schema_version(conn) == len(db.load_migrations())
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    # Only the egg still under its seeded name is switched on; the renamed white and the user's own
    # quail egg are left off, and the deleted yolk is not re-created.
    assert flagged(conn) == {EGG: 'Egg'}
    assert conn.execute('SELECT count(*) FROM ingredient WHERE id = ?', (EGG_YOLK,)).fetchone()[0] == 0
    egg = repo.get_ingredient(conn, EGG)
    assert (egg.density_g_per_ml, egg.density_source, egg.weight_per_item('l')) == (1.03, 'my jug', 52.0)
    assert repo.get_ingredient(conn, EGG_WHITE).display_as_count is False
    assert repo.get_ingredient(conn, quail).display_as_count is False
    # Lines load unchanged: the flag is display only, and stored grams are not touched.
    lines = recipe_repo.get_recipe(conn, recipe_id).lines
    assert [
        (line.quantity, line.unit, line.item_size, line.normalised_quantity, line.normalised_unit) for line in lines
    ] == [
        (3, None, 'l', 156, 'g'),
        (20, 'g', None, 20, 'g'),
    ]
    conn.close()
