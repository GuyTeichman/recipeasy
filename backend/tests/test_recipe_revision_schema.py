"""Migration 0018 (#106): `recipe.revision`, and an upgrade keeps version 17's data.

Version 17's data is written in plain SQL, as version 17 stored it, with invented sample recipes.
"""

import shutil
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.main import create_app


def migrated_to_version_17(path) -> sqlite3.Connection:
    """A database at `path`/recipeasy.db migrated with only the migrations that had shipped by version 17."""
    shipped = path / 'migrations-v17'
    shipped.mkdir(parents=True)
    for found in sorted(p for p in db.MIGRATIONS_DIR.glob('*.sql') if int(p.name[:4]) <= 17):
        shutil.copy(found, shipped / found.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, 18))
    return conn


def test_0018_upgrades_a_version_17_database_with_every_recipe_at_revision_1(tmp_path):
    conn = migrated_to_version_17(tmp_path)
    drizzle, step = str(uuid.uuid4()), str(uuid.uuid4())
    conn.execute(
        'INSERT INTO recipe (id, title, notes, region, created_at, updated_at) VALUES '
        "(?, 'Lemon drizzle', 'Zest first.', 'eu', '2026-01-02T03:04:05.678Z', '2026-02-03T04:05:06.789Z')",
        (drizzle,),
    )
    conn.execute("INSERT INTO step (id, recipe_id, position, text) VALUES (?, ?, 0, 'Bake.')", (step, drizzle))
    recipes_before = [tuple(row) for row in conn.execute('SELECT * FROM recipe')]
    steps_before = [tuple(row) for row in conn.execute('SELECT * FROM step')]

    assert db.migrate(conn)[0] == 18  # later migrations may follow

    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    # Every column it had is unchanged, and the new one, last, is 1.
    assert [tuple(row)[:-1] for row in conn.execute('SELECT * FROM recipe')] == recipes_before
    assert conn.execute('SELECT revision FROM recipe').fetchall()[0][0] == 1
    assert [tuple(row) for row in conn.execute('SELECT * FROM step')] == steps_before
    conn.close()

    with TestClient(create_app(data_dir=tmp_path)) as client:
        recipe = client.get(f'/api/recipes/{drizzle}').json()
        assert (recipe['title'], recipe['revision'], recipe['updated_at']) == (
            'Lemon drizzle',
            1,
            '2026-02-03T04:05:06.789Z',
        )
        body = {
            key: recipe[key]
            for key in (
                'description',
                'yield_quantity',
                'yield_unit',
                'yield_label',
                'work_time_s',
                'total_time_s',
                'complexity',
                'tin_size',
                'servings_low',
                'servings_high',
                'measured_weight_g',
                'source',
                'notes',
                'region',
                'region_inferred',
            )
        }
        saved = client.put(
            f'/api/recipes/{drizzle}',
            json=body | {'title': 'Lemon drizzle loaf', 'lines': [], 'steps': [], 'tags': [], 'expected_revision': 1},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()['revision'] == 2


def test_a_revision_is_never_below_1(conn):
    recipe_id = str(uuid.uuid4())
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Scone')", (recipe_id,))
    assert conn.execute('SELECT revision FROM recipe').fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute('UPDATE recipe SET revision = 0 WHERE id = ?', (recipe_id,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute('UPDATE recipe SET revision = NULL WHERE id = ?', (recipe_id,))
