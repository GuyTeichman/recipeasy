"""The tests' own shortcut (template_database.py): a new database is a copy of a migrated one, and only its own."""

import pytest

from recipeasy import db

COUNT = 'SELECT count(*) FROM ingredient'


# Set to the moment a row was written, so no two runs of the migrations agree on them.
WRITTEN_AT = {'applied_at', 'created_at', 'updated_at'}


def contents(conn) -> dict[str, list]:
    """The schema and every row, but for when each was written."""
    found = {'schema': [tuple(row) for row in conn.execute('SELECT type, name, sql FROM sqlite_master ORDER BY name')]}
    for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        rows = [dict(row) for row in conn.execute(f'SELECT * FROM "{name}"')]
        found[name] = sorted(repr({k: v for k, v in row.items() if k not in WRITTEN_AT}) for row in rows)
    return found


def test_a_copy_is_what_the_migrations_make(conn, tmp_path):
    scratch = db.connect(tmp_path / 'scratch.db')
    assert db.migrate(scratch) == list(range(1, 1 + len(db.load_migrations())))
    assert contents(conn) == contents(scratch)
    scratch.close()


@pytest.mark.parametrize('run', [1, 2])
def test_every_test_gets_its_own_copy(conn, run):
    # Each run deletes the whole catalogue, so whichever goes second would find none if they shared a file.
    assert conn.execute(COUNT).fetchone()[0] > 100
    conn.execute('DELETE FROM ingredient')
    assert conn.execute(COUNT).fetchone()[0] == 0


def test_two_databases_of_one_test_are_independent(conn, tmp_path):
    conn.execute('DELETE FROM ingredient')
    other = db.open_database(tmp_path / 'other')
    assert other.execute(COUNT).fetchone()[0] > 100
    other.close()


def test_a_database_that_exists_is_opened_not_replaced(tmp_path):
    first = db.open_database(tmp_path)
    first.execute('DELETE FROM ingredient')
    first.close()
    again = db.open_database(tmp_path)
    assert again.execute(COUNT).fetchone()[0] == 0
    again.close()


def test_an_older_database_is_still_migrated(tmp_path):
    old = db.connect(tmp_path / db.DATABASE_FILENAME)
    old.execute('CREATE TABLE schema_version (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT)')
    old.close()
    # Not a real older version, only a file that is there: migration 1 runs on it, and says the table exists.
    with pytest.raises(db.MigrationError, match='0001_schema_version'):
        db.open_database(tmp_path)
