"""Migration 0006 (#95): the `step_photo` table, and a version-4 database with data upgrading to it.

State is built with plain INSERTs of invented sample data, on a fully migrated database or, for the upgrade,
on one migrated with only the migrations shipped by version 4.
"""

import shutil
import sqlite3
import uuid

import pytest

from recipeasy import db
from recipeasy.repositories import recipes as repo

PHOTO_A = 'photos/' + 'a' * 32 + '.jpg'
PHOTO_B = 'photos/' + 'b' * 32 + '.png'


def new_id() -> str:
    return str(uuid.uuid4())


def migrated_to_version_4(tmp_path) -> sqlite3.Connection:
    """A database migrated with only the migrations that had shipped by version 4."""
    shipped = tmp_path / 'migrations-v4'
    shipped.mkdir()
    for path in sorted(db.MIGRATIONS_DIR.glob('000[1234]_*.sql')):
        shutil.copy(path, shipped / path.name)
    conn = db.connect(tmp_path / 'v4.db')
    assert db.migrate(conn, shipped) == [1, 2, 3, 4]
    return conn


def insert_recipe_with_step(conn) -> tuple[str, str]:
    recipe_id, step_id = new_id(), new_id()
    conn.execute('INSERT INTO recipe (id, title) VALUES (?, ?)', (recipe_id, 'Quince tart'))
    conn.execute(
        'INSERT INTO step (id, recipe_id, position, text) VALUES (?, ?, 0, ?)',
        (step_id, recipe_id, 'Whisk to soft peaks.'),
    )
    return recipe_id, step_id


def insert_photo(conn, step_id, position, path, caption=None) -> str:
    photo_id = new_id()
    conn.execute(
        'INSERT INTO step_photo (id, step_id, position, path, caption) VALUES (?, ?, ?, ?, ?)',
        (photo_id, step_id, position, path, caption),
    )
    return photo_id


# ---- upgrade ----


def test_0006_upgrades_a_version_4_database_and_keeps_its_recipes(tmp_path):
    # Plain SQL, as version 4 wrote it: today's repository already reads the version-6 table.
    conn = migrated_to_version_4(tmp_path)
    tart, whisk, fold = new_id(), new_id(), new_id()
    conn.execute('INSERT INTO recipe (id, title, photo) VALUES (?, ?, ?)', (tart, 'Quince tart', PHOTO_A))
    conn.executemany(
        'INSERT INTO step (id, recipe_id, position, text) VALUES (?, ?, ?, ?)',
        [(whisk, tart, 0, 'Whisk the whites.'), (fold, tart, 1, 'Fold.')],
    )
    conn.execute('INSERT INTO step_input (recipe_id, step_id, from_step_id) VALUES (?, ?, ?)', (tart, fold, whisk))

    assert db.migrate(conn)[:2] == [5, 6]  # 0005 variants, 0006 step photos; later ones may follow

    assert db.schema_version(conn) == len(db.load_migrations())
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    loaded = repo.get_recipe(conn, tart)
    assert [step.text for step in loaded.steps] == ['Whisk the whites.', 'Fold.']
    assert [step.id for step in loaded.steps] == [whisk, fold]
    assert loaded.steps[1].input_step_ids == (whisk,)
    assert [step.photos for step in loaded.steps] == [(), ()]
    assert loaded.photo == PHOTO_A
    assert conn.execute('SELECT count(*) FROM step_photo').fetchone()[0] == 0
    conn.close()


# ---- the table ----


def test_step_photo_is_strict(conn):
    assert conn.execute("SELECT strict FROM pragma_table_list WHERE name = 'step_photo'").fetchone()[0] == 1


def test_a_photo_gets_a_creation_time_and_no_caption_by_default(conn):
    _, step_id = insert_recipe_with_step(conn)
    photo_id = insert_photo(conn, step_id, 0, PHOTO_A)
    row = conn.execute('SELECT caption, created_at FROM step_photo WHERE id = ?', (photo_id,)).fetchone()
    assert row['caption'] is None
    assert row['created_at'].endswith('Z')


def test_a_photo_must_belong_to_a_stored_step(conn):
    with pytest.raises(sqlite3.IntegrityError, match='FOREIGN KEY'):
        insert_photo(conn, new_id(), 0, PHOTO_A)


def test_two_photos_of_a_step_cannot_share_a_position(conn):
    _, step_id = insert_recipe_with_step(conn)
    insert_photo(conn, step_id, 0, PHOTO_A)
    with pytest.raises(sqlite3.IntegrityError, match='UNIQUE'):
        insert_photo(conn, step_id, 0, PHOTO_B)


def test_two_photos_cannot_share_a_file(conn):
    _, step_id = insert_recipe_with_step(conn)
    insert_photo(conn, step_id, 0, PHOTO_A)
    with pytest.raises(sqlite3.IntegrityError, match='UNIQUE'):
        insert_photo(conn, step_id, 1, PHOTO_A)


@pytest.mark.parametrize('caption', ['', '   '])
def test_a_blank_caption_is_refused(conn, caption):
    _, step_id = insert_recipe_with_step(conn)
    with pytest.raises(sqlite3.IntegrityError, match='CHECK'):
        insert_photo(conn, step_id, 0, PHOTO_A, caption)


def test_photo_id_must_be_a_lowercase_36_character_id(conn):
    _, step_id = insert_recipe_with_step(conn)
    with pytest.raises(sqlite3.IntegrityError, match='CHECK'):
        conn.execute(
            'INSERT INTO step_photo (id, step_id, position, path) VALUES (?, ?, 0, ?)',
            (new_id().upper(), step_id, PHOTO_A),
        )


def test_deleting_a_step_deletes_its_photos(conn):
    _, step_id = insert_recipe_with_step(conn)
    insert_photo(conn, step_id, 0, PHOTO_A)
    conn.execute('DELETE FROM step WHERE id = ?', (step_id,))
    assert conn.execute('SELECT count(*) FROM step_photo').fetchone()[0] == 0


def test_deleting_a_recipe_deletes_its_step_photos(conn):
    recipe_id, step_id = insert_recipe_with_step(conn)
    insert_photo(conn, step_id, 0, PHOTO_A)
    conn.execute('DELETE FROM recipe WHERE id = ?', (recipe_id,))
    assert conn.execute('SELECT count(*) FROM step_photo').fetchone()[0] == 0
