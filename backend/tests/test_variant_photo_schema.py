"""The variant photo migration (#176): a nullable `variant.photo`, named as `photos.save` names a file, one owner each.

The rules are checked with plain SQL against a really migrated database; the upgrade from a version 20 database
holding an invented variant, written as version 20 could write it.
"""

import shutil
import sqlite3
import uuid

import pytest

from recipeasy import db

HEX = '0123456789abcdef' * 2


def add_variant(conn, photo=None) -> str:
    recipe, variant = str(uuid.uuid4()), str(uuid.uuid4())
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Test sponge')", (recipe,))
    conn.execute(
        'INSERT INTO variant (id, base_recipe_id, name, name_key, format_version, operations, photo) '
        "VALUES (?, ?, 'Lemon', 'lemon', 1, '[]', ?)",
        (variant, recipe, photo),
    )
    return variant


@pytest.mark.parametrize('photo', [f'photos/{HEX}.jpg', f'photos/{HEX}.png', f'photos/{HEX}.webp', None])
def test_a_stored_photo_name_or_none_is_accepted(conn, photo):
    variant = add_variant(conn, photo)
    assert conn.execute('SELECT photo FROM variant WHERE id = ?', (variant,)).fetchone()[0] == photo


@pytest.mark.parametrize(
    'photo',
    [
        '../x.jpg',
        'photos/abc.jpg',
        f'imports/{HEX}.jpg',
        f'photos/{HEX.upper()}.jpg',
        f'photos/{HEX}.gif',
        f'photos/{HEX}.jpgx',
        f'photos/{HEX[:-1]}g.jpg',
        f'photos/{HEX}/.jpg',
        '',
    ],
)
def test_any_other_value_is_refused(conn, photo):
    with pytest.raises(sqlite3.IntegrityError, match='CHECK'):
        add_variant(conn, photo)


def test_two_variants_cannot_share_a_photo(conn):
    add_variant(conn, f'photos/{HEX}.jpg')
    with pytest.raises(sqlite3.IntegrityError, match='UNIQUE'):
        add_variant(conn, f'photos/{HEX}.jpg')


def test_an_upgrade_keeps_every_variant_with_no_photo_of_its_own(tmp_path):
    shipped = tmp_path / 'migrations-v20'
    shipped.mkdir()
    for found in db.MIGRATIONS_DIR.glob('*.sql'):
        if int(found.name[:4]) <= 20:
            shutil.copy(found, shipped / found.name)
    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, 21))
    recipe, variant = str(uuid.uuid4()), str(uuid.uuid4())
    conn.execute("INSERT INTO recipe (id, title, photo) VALUES (?, 'Test sponge', ?)", (recipe, f'photos/{HEX}.jpg'))
    conn.execute(
        'INSERT INTO variant (id, base_recipe_id, name, name_key, format_version, operations, created_at, updated_at) '
        "VALUES (?, ?, 'Lemon', 'lemon', 1, '[]', '2026-01-02T03:04:05.678Z', '2026-02-03T04:05:06.789Z')",
        (variant, recipe),
    )
    before = [tuple(row) for row in conn.execute('SELECT * FROM variant')]

    db.migrate(conn)

    after = conn.execute('SELECT * FROM variant').fetchone()
    assert tuple(after)[: len(before[0])] == before[0]  # every existing column as it was
    assert after['photo'] is None  # it shows its base's photo, as before
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    conn.close()
