"""Migration 0017 (#169): `ingredient.measured_as` replaces `display_as_count`, and an upgrade keeps version 16's data.

Version 16's data is written in plain SQL, as version 16 stored it, with invented sample recipes and ingredients.
"""

import shutil
import sqlite3
import uuid

import pytest
from before_curated import migrations_before_curated
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.main import create_app
from recipeasy.services.library_import import POURED_BY_0017

EGG = 'a3a6b963-6907-4629-95a0-320bde2fd067'  # 0003, counted by 0010
EGG_WHITE = 'e8683088-8ea9-43c2-8126-c70777236012'
EGG_YOLK = '2a3ae74a-bfd0-4927-b3a9-64ab6458da4b'
WHOLE_MILK = '738b5f52-cffe-457c-8516-976dec433eac'  # 0003
HEAVY_CREAM = 'e8e075d9-b207-4a01-82bf-67bdd0edde4e'
VANILLA = 'e7c582ff-bdd2-4e28-b76b-f4d0416701b6'
OLIVE_OIL = '9eb7e969-5f59-48f6-a2cb-204a37176f39'
HONEY = '95f6315f-46df-43e3-a5cc-3ec667fc2c4e'
SOUR_CREAM = '5e37f7b9-42d1-4e02-8476-78ce1957e289'
LEMON_JUICE = '287dc08e-c0e5-42c6-959b-03d2092b38b9'  # 0004
ALMOND_EXTRACT = '70f99781-f451-4a05-9707-337cdc8a4b13'
CORN_SYRUP = '0249589e-f34f-43be-a88f-b5c52bfeeca7'


def migrated_to_version_16(path) -> sqlite3.Connection:
    """A database at `path`/recipeasy.db migrated with only the migrations that had shipped by version 16."""
    shipped = path / 'migrations-v16'
    shipped.mkdir(parents=True)
    for found in sorted(p for p in db.MIGRATIONS_DIR.glob('*.sql') if int(p.name[:4]) <= 16):
        shutil.copy(found, shipped / found.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, 17))
    return conn


def measured(conn) -> dict[str, str]:
    return dict(conn.execute('SELECT id, measured_as FROM ingredient').fetchall())


def test_a_fresh_database_seeds_pour_weigh_and_count(conn):
    found = measured(conn)
    assert {id_ for id_, how in found.items() if how == 'count'} == {EGG, EGG_WHITE, EGG_YOLK}
    for poured in (WHOLE_MILK, HEAVY_CREAM, VANILLA, OLIVE_OIL, LEMON_JUICE, ALMOND_EXTRACT):
        assert found[poured] == 'pour', poured
    # Sticky liquids and spooned dairy are weighed.
    for weighed in (HONEY, SOUR_CREAM, CORN_SYRUP):
        assert found[weighed] == 'weigh', weighed
    assert sum(how == 'pour' for how in found.values()) == 15
    # The import's seed catch-up pours the same ones, by the same rule.
    assert {id_ for id_, _ in POURED_BY_0017} == {id_ for id_, how in found.items() if how == 'pour'}
    columns = {row['name'] for row in conn.execute('PRAGMA table_info(ingredient)')}
    assert 'display_as_count' not in columns


def test_the_column_takes_only_weigh_pour_or_count(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE ingredient SET measured_as = 'spoon' WHERE id = ?", (EGG,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute('UPDATE ingredient SET measured_as = NULL WHERE id = ?', (EGG,))


def test_0017_upgrades_a_version_16_database_and_yields_to_the_users_edits(tmp_path):
    conn = migrated_to_version_16(tmp_path)
    ids = {name: str(uuid.uuid4()) for name in ('quail', 'cake', 'milk_line', 'vanilla_line', 'egg_line', 'oat')}
    # As version 16 wrote it: the user counts their own quail eggs, renamed the seeded heavy cream into something
    # weighed, deleted the seeded olive oil, and added an oat drink of their own.
    conn.execute(
        "INSERT INTO ingredient (id, name, name_key, display_as_count) VALUES (?, 'Quail egg', 'quail egg', 1)",
        (ids['quail'],),
    )
    conn.execute(
        "UPDATE ingredient SET name = 'Clotted cream', name_key = 'clotted cream' WHERE id = ?", (HEAVY_CREAM,)
    )
    conn.execute('DELETE FROM ingredient WHERE id = ?', (OLIVE_OIL,))
    conn.execute("INSERT INTO ingredient (id, name, name_key) VALUES (?, 'Oat drink', 'oat drink')", (ids['oat'],))
    conn.execute("INSERT INTO recipe (id, title, region) VALUES (?, 'Sample sponge', 'us')", (ids['cake'],))
    # 250 ml milk, 1 tsp vanilla (4.929 ml), 3 large eggs (3 x 50 g), normalised as version 16 did.
    conn.executemany(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, unit, item_size, '
        'ingredient_id, normalised_quantity, normalised_unit) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        [
            (ids['milk_line'], ids['cake'], 0, '250', 250, 'ml', None, WHOLE_MILK, 250, 'ml'),
            (ids['vanilla_line'], ids['cake'], 1, '1', 1, 'tsp', None, VANILLA, 4.92892159375, 'ml'),
            (ids['egg_line'], ids['cake'], 2, '3', 3, None, 'l', EGG, 150, 'g'),
        ],
    )
    lines_before = [tuple(row) for row in conn.execute('SELECT * FROM ingredient_line ORDER BY id')]
    ingredients_before = conn.execute('SELECT count(*) FROM ingredient').fetchone()[0]

    # Up to before the curated catalogue (#233), whose additions tests/test_curated_migration.py checks.
    assert db.migrate(conn, migrations_before_curated(tmp_path))[0] == 17  # later migrations may follow

    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    assert [tuple(row) for row in conn.execute('SELECT * FROM ingredient_line ORDER BY id')] == lines_before
    # 0019, a later migration, adds potato starch and date syrup.
    assert conn.execute('SELECT count(*) FROM ingredient').fetchone()[0] == ingredients_before + 2
    found = measured(conn)
    assert found[ids['quail']] == 'count'  # the user's own counted ingredient keeps counting
    assert found[EGG] == 'count'
    assert found[HEAVY_CREAM] == 'weigh'  # renamed into something else: left as it was shown
    assert OLIVE_OIL not in found  # deleted: not re-created
    assert found[ids['oat']] == 'weigh'  # the user's own: the default
    assert (found[WHOLE_MILK], found[VANILLA], found[HONEY]) == ('pour', 'pour', 'weigh')
    conn.close()

    with TestClient(create_app(data_dir=tmp_path)) as client:
        lines = client.get(f'/api/recipes/{ids["cake"]}/view').json()['lines']
        egg = client.get(f'/api/ingredients/{EGG}').json()
    # Milk poured in ml; vanilla 4.929 ml x 0.879 = 4.33 g -> 4.5 g beside its spoon; eggs count first as before.
    assert [(line['text'], line['weight_text']) for line in lines] == [
        ('250 ml', None),
        ('1 tsp', '4.5 g'),
        ('3', '150 g'),
    ]
    assert (egg['measured_as'], egg['display_as_count']) == ('count', True)
