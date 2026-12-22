"""The variant source migration (#286): a nullable `variant.source`, free text as `recipe.source` is.

The upgrade is checked from a version 30 database holding invented variants, written as version 30 could write them.
"""

import shutil

import pytest
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.main import create_app

SPONGE = '11111111-1111-4111-8111-111111111111'
LEMON = '22222222-2222-4222-8222-222222222222'
LIME = '33333333-3333-4333-8333-333333333333'
PHOTO = f'photos/{"0123456789abcdef" * 2}.jpg'


@pytest.fixture
def upgraded(tmp_path):
    """A version 30 database (a sponge with a source, two variants, one with a photo), migrated to the latest."""
    shipped = tmp_path / 'migrations-v30'
    shipped.mkdir()
    for found in db.MIGRATIONS_DIR.glob('*.sql'):
        if int(found.name[:4]) <= 30:
            shutil.copy(found, shipped / found.name)
    data_dir = tmp_path / 'data'
    data_dir.mkdir()
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, 31))
    conn.execute("INSERT INTO recipe (id, title, source) VALUES (?, 'Test sponge', 'Invented Baking Book')", (SPONGE,))
    for variant, name, operations, photo in (
        (LEMON, 'Lemon', '[{"op": "set_meta", "complexity": 4}]', PHOTO),
        (LIME, 'Lime', '[]', None),
    ):
        conn.execute(
            'INSERT INTO variant (id, base_recipe_id, name, name_key, format_version, operations, photo, created_at, '
            "updated_at) VALUES (?, ?, ?, ?, 1, ?, ?, '2026-01-02T03:04:05.678Z', '2026-02-03T04:05:06.789Z')",
            (variant, SPONGE, name, name.lower(), operations, photo),
        )
    before = [tuple(row) for row in conn.execute('SELECT * FROM variant ORDER BY name')]
    assert db.migrate(conn)[0] == 31
    yield conn, before, data_dir
    conn.close()


def test_an_upgrade_keeps_every_variant_as_it_was_with_no_source(upgraded):
    conn, before, _ = upgraded
    after = conn.execute('SELECT * FROM variant ORDER BY name').fetchall()
    assert [tuple(row)[: len(before[0])] for row in after] == before
    assert [(row['name'], row['source']) for row in after] == [('Lemon', None), ('Lime', None)]
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []


def test_an_upgraded_variant_reads_as_before_with_its_bases_source(upgraded):
    conn, _, data_dir = upgraded
    conn.commit()
    with TestClient(create_app(data_dir=data_dir)) as client:
        view = client.get(f'/api/recipes/{SPONGE}/variants/{LEMON}/view').json()
    assert (view['source'], view['variant']) == (
        'Invented Baking Book',
        {'id': LEMON, 'name': 'Lemon', 'status': 'ok', 'source': None},
    )
    assert view['complexity'] == 4
