import contextlib
import sqlite3
import threading
from pathlib import Path

import pytest

from recipeasy import db
from recipeasy.db import MigrationError, SchemaTooNewError, connect, load_migrations, migrate, schema_version


def write_migrations(directory: Path, scripts: dict[str, str]) -> Path:
    """Write invented migration files into `directory` and return it."""
    directory.mkdir(parents=True, exist_ok=True)
    for name, sql in scripts.items():
        (directory / name).write_text(sql, encoding='utf-8')
    return directory


def table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row[0] for row in rows}


# The bundled first migration only does schema-version bookkeeping; tests that exercise the runner
# with extra steps start from a copy of it so the bookkeeping table exists exactly as in production.
BOOKKEEPING = (Path(db.__file__).parent / 'migrations' / '0001_schema_version.sql').read_text(encoding='utf-8')


# ---- connection settings ----


def test_connect_turns_on_foreign_keys(tmp_path):
    conn = connect(tmp_path / 'test.db')
    assert conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1


def test_connect_uses_wal_journal(tmp_path):
    conn = connect(tmp_path / 'test.db')
    assert conn.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'


def test_connect_sets_busy_timeout(tmp_path):
    conn = connect(tmp_path / 'test.db')
    assert conn.execute('PRAGMA busy_timeout').fetchone()[0] == 5000


def test_foreign_keys_are_enforced(tmp_path):
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE parent (id INTEGER PRIMARY KEY)')
    conn.execute('CREATE TABLE child (parent_id INTEGER REFERENCES parent (id))')
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute('INSERT INTO child (parent_id) VALUES (42)')


def test_rows_are_addressable_by_column_name(tmp_path):
    conn = connect(tmp_path / 'test.db')
    row = conn.execute("SELECT 'pound cake' AS title").fetchone()
    assert row['title'] == 'pound cake'


def test_connect_creates_missing_parent_directory(tmp_path):
    path = tmp_path / 'nested' / 'dir' / 'test.db'
    connect(path).close()
    assert path.is_file()


def test_connection_is_bound_to_its_thread_by_default(tmp_path):
    conn = connect(tmp_path / 'test.db')
    errors = []
    worker = threading.Thread(target=lambda: _try(errors, lambda: conn.execute('SELECT 1')))
    worker.start()
    worker.join()
    assert len(errors) == 1 and isinstance(errors[0], sqlite3.ProgrammingError)
    conn.close()


def test_connection_may_opt_out_of_the_same_thread_check(tmp_path):
    conn = connect(tmp_path / 'test.db', check_same_thread=False)
    errors, results = [], []

    def read() -> None:
        results.append(conn.execute('SELECT 1').fetchone()[0])

    worker = threading.Thread(target=lambda: _try(errors, read))
    worker.start()
    worker.join()
    assert (errors, results) == ([], [1])
    # The other settings still apply.
    assert conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1
    conn.close()


def _try(errors, action):
    try:
        action()
    except Exception as exc:
        errors.append(exc)


# ---- transactions ----


def test_transaction_commits_on_success(tmp_path):
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE t (x INTEGER)')
    with db.transaction(conn):
        conn.execute('INSERT INTO t VALUES (1)')
        conn.execute('INSERT INTO t VALUES (2)')
    assert not conn.in_transaction
    assert [r[0] for r in connect(tmp_path / 'test.db').execute('SELECT x FROM t ORDER BY x')] == [1, 2]


def test_read_snapshot_sees_one_state_of_the_database(tmp_path):
    reader, writer = connect(tmp_path / 'test.db'), connect(tmp_path / 'test.db')
    reader.execute('CREATE TABLE t (x INTEGER)')
    with db.read_snapshot(reader):
        assert reader.execute('SELECT count(*) FROM t').fetchone()[0] == 0
        writer.execute('INSERT INTO t VALUES (1)')  # WAL: a writer does not wait for the reader
        assert reader.execute('SELECT count(*) FROM t').fetchone()[0] == 0  # still the first state
    assert not reader.in_transaction
    assert reader.execute('SELECT count(*) FROM t').fetchone()[0] == 1


def test_read_snapshot_inside_a_transaction_joins_it(tmp_path):
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE t (x INTEGER)')
    with db.transaction(conn):
        conn.execute('INSERT INTO t VALUES (1)')
        with db.read_snapshot(conn):
            assert conn.execute('SELECT count(*) FROM t').fetchone()[0] == 1  # sees the open write
        assert conn.in_transaction  # not ended by the snapshot
    assert connect(tmp_path / 'test.db').execute('SELECT count(*) FROM t').fetchone()[0] == 1


def test_read_snapshot_ends_its_transaction_when_the_block_raises(tmp_path):
    conn = connect(tmp_path / 'test.db')
    with pytest.raises(RuntimeError), db.read_snapshot(conn):
        conn.execute('SELECT 1')
        raise RuntimeError('boom')
    assert not conn.in_transaction


def test_transaction_rolls_back_on_error(tmp_path):
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE t (x INTEGER)')
    with pytest.raises(RuntimeError), db.transaction(conn):
        conn.execute('INSERT INTO t VALUES (1)')
        raise RuntimeError('boom')
    assert not conn.in_transaction
    assert conn.execute('SELECT count(*) FROM t').fetchone()[0] == 0


def test_nested_transaction_commits_with_the_outer_one(tmp_path):
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE t (x INTEGER)')
    with db.transaction(conn):
        conn.execute('INSERT INTO t VALUES (1)')
        with db.transaction(conn):
            conn.execute('INSERT INTO t VALUES (2)')
        assert conn.in_transaction  # the inner block did not commit the outer transaction
    assert not conn.in_transaction
    assert [r[0] for r in connect(tmp_path / 'test.db').execute('SELECT x FROM t ORDER BY x')] == [1, 2]


def test_failed_nested_transaction_undoes_only_its_own_writes(tmp_path):
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE t (x INTEGER)')
    with db.transaction(conn):
        conn.execute('INSERT INTO t VALUES (1)')
        with pytest.raises(RuntimeError), db.transaction(conn):
            conn.execute('INSERT INTO t VALUES (2)')
            raise RuntimeError('boom')
        assert conn.in_transaction
        conn.execute('INSERT INTO t VALUES (3)')
    assert [r[0] for r in conn.execute('SELECT x FROM t ORDER BY x')] == [1, 3]


def test_failing_outer_transaction_undoes_a_finished_nested_one(tmp_path):
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE t (x INTEGER)')
    with pytest.raises(RuntimeError), db.transaction(conn):
        with db.transaction(conn):
            conn.execute('INSERT INTO t VALUES (1)')
        raise RuntimeError('boom')
    assert not conn.in_transaction
    assert conn.execute('SELECT count(*) FROM t').fetchone()[0] == 0


def test_nested_block_that_loses_the_whole_transaction_raises_past_a_careless_caller(tmp_path):
    # INSERT OR ROLLBACK rolls back the whole transaction, savepoint included. A caller catching
    # the IntegrityError must not carry on writing in autocommit as if inside the transaction.
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE t (x INTEGER UNIQUE)')
    with pytest.raises(db.TransactionAbortedError) as error, db.transaction(conn):
        conn.execute('INSERT INTO t VALUES (1)')
        try:
            with db.transaction(conn):
                conn.execute('INSERT OR ROLLBACK INTO t VALUES (1)')
        except sqlite3.IntegrityError:
            pass
        conn.execute('INSERT INTO t VALUES (2)')
    assert isinstance(error.value.__cause__, sqlite3.IntegrityError)
    assert not conn.in_transaction
    assert conn.execute('SELECT count(*) FROM t').fetchone()[0] == 0


def test_transaction_lost_inside_the_block_is_not_reported_as_committed(tmp_path):
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE t (x INTEGER UNIQUE)')
    with pytest.raises(db.TransactionAbortedError), db.transaction(conn):
        conn.execute('INSERT INTO t VALUES (1)')
        with contextlib.suppress(sqlite3.IntegrityError):
            conn.execute('INSERT OR ROLLBACK INTO t VALUES (1)')
    assert conn.execute('SELECT count(*) FROM t').fetchone()[0] == 0


class _FailingRollbackConnection:
    """Stands in for a connection whose ROLLBACK TO fails (sqlite3.Connection can't be patched)."""

    in_transaction = True

    def execute(self, sql):
        if sql.startswith('ROLLBACK TO'):
            raise sqlite3.OperationalError('disk I/O error')


def test_failed_rollback_to_savepoint_keeps_the_original_error_as_its_cause():
    with pytest.raises(sqlite3.OperationalError, match='disk I/O') as error:
        with db.transaction(_FailingRollbackConnection()):
            raise RuntimeError('the original failure')
    assert isinstance(error.value.__cause__, RuntimeError)


def test_nested_block_that_swallows_a_full_rollback_still_raises(tmp_path):
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE t (x INTEGER UNIQUE)')
    with pytest.raises(db.TransactionAbortedError), db.transaction(conn):
        conn.execute('INSERT INTO t VALUES (1)')
        with db.transaction(conn), contextlib.suppress(sqlite3.IntegrityError):
            conn.execute('INSERT OR ROLLBACK INTO t VALUES (1)')
        conn.execute('INSERT INTO t VALUES (2)')  # never reached
    assert conn.execute('SELECT count(*) FROM t').fetchone()[0] == 0


def test_aborted_transaction_says_later_writes_may_have_been_autocommitted(tmp_path):
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE t (x INTEGER UNIQUE)')
    with pytest.raises(db.TransactionAbortedError, match='may have been autocommitted'), db.transaction(conn):
        conn.execute('INSERT INTO t VALUES (1)')
        with contextlib.suppress(sqlite3.IntegrityError):
            conn.execute('INSERT OR ROLLBACK INTO t VALUES (1)')
        conn.execute('INSERT INTO t VALUES (2)')  # autocommitted: the transaction is gone
    assert [r[0] for r in conn.execute('SELECT x FROM t')] == [2]


def test_keyboard_interrupt_in_a_nested_block_is_not_converted(tmp_path):
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE t (x INTEGER UNIQUE)')
    with pytest.raises(KeyboardInterrupt), db.transaction(conn):
        conn.execute('INSERT INTO t VALUES (1)')
        with db.transaction(conn):
            with contextlib.suppress(sqlite3.IntegrityError):
                conn.execute('INSERT OR ROLLBACK INTO t VALUES (1)')  # the transaction is gone
            raise KeyboardInterrupt
    assert not conn.in_transaction


# ---- loading migration files ----


def test_bundled_migrations_are_numbered_from_one_without_gaps():
    versions = [m.version for m in load_migrations()]
    assert versions == list(range(1, len(versions) + 1))
    assert versions[0] == 1


def test_migrations_load_in_numeric_order_not_file_order(tmp_path):
    folder = write_migrations(
        tmp_path / 'm',
        {'0002_b.sql': 'SELECT 1;', '0001_a.sql': 'SELECT 1;', '0010_j.sql': 'SELECT 1;'}
        | {f'{n:04d}_x.sql': 'SELECT 1;' for n in range(3, 10)},
    )
    loaded = load_migrations(folder)
    assert [m.version for m in loaded] == list(range(1, 11))
    assert loaded[0].name == '0001_a'


def test_non_sql_files_are_ignored(tmp_path):
    folder = write_migrations(tmp_path / 'm', {'0001_a.sql': 'SELECT 1;', 'README.txt': 'notes', '__init__.py': ''})
    assert [m.name for m in load_migrations(folder)] == ['0001_a']


def test_duplicate_migration_number_is_rejected(tmp_path):
    folder = write_migrations(tmp_path / 'm', {'0001_a.sql': 'SELECT 1;', '0001_b.sql': 'SELECT 1;'})
    with pytest.raises(MigrationError, match='0001'):
        load_migrations(folder)


def test_gap_in_migration_numbers_is_rejected(tmp_path):
    folder = write_migrations(tmp_path / 'm', {'0001_a.sql': 'SELECT 1;', '0003_c.sql': 'SELECT 1;'})
    with pytest.raises(MigrationError, match='2'):
        load_migrations(folder)


def test_badly_named_sql_file_is_rejected(tmp_path):
    folder = write_migrations(tmp_path / 'm', {'0001_a.sql': 'SELECT 1;', 'add_things.sql': 'SELECT 1;'})
    with pytest.raises(MigrationError, match='add_things.sql'):
        load_migrations(folder)


# ---- applying migrations ----


def test_empty_database_is_at_version_zero(tmp_path):
    assert schema_version(connect(tmp_path / 'test.db')) == 0


def test_all_bundled_migrations_apply_to_an_empty_database(tmp_path):
    conn = connect(tmp_path / 'test.db')
    applied = migrate(conn)
    latest = len(load_migrations())
    assert applied == list(range(1, latest + 1))
    assert schema_version(conn) == latest
    rows = conn.execute('SELECT version, name, applied_at FROM schema_version ORDER BY version').fetchall()
    assert [r['version'] for r in rows] == list(range(1, latest + 1))
    assert rows[0]['name'] == '0001_schema_version'
    assert all(r['applied_at'] for r in rows)
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'


def test_migrate_is_idempotent(tmp_path):
    conn = connect(tmp_path / 'test.db')
    migrate(conn)
    assert migrate(conn) == []
    assert conn.execute('SELECT count(*) FROM schema_version').fetchone()[0] == len(load_migrations())


def test_only_pending_migrations_run(tmp_path):
    folder = write_migrations(
        tmp_path / 'm',
        {'0001_schema_version.sql': BOOKKEEPING, '0002_pantry.sql': 'CREATE TABLE pantry (id INTEGER PRIMARY KEY);'},
    )
    conn = connect(tmp_path / 'test.db')
    assert migrate(conn, folder) == [1, 2]

    # A later release drops in 0003; only it runs, and data written under version 2 survives.
    conn.execute('INSERT INTO pantry (id) VALUES (7)')
    write_migrations(folder, {'0003_shelf.sql': 'ALTER TABLE pantry ADD COLUMN shelf TEXT;'})
    assert migrate(conn, folder) == [3]
    assert schema_version(conn) == 3
    assert tuple(conn.execute('SELECT id, shelf FROM pantry').fetchone()) == (7, None)


def test_failing_migration_leaves_database_at_previous_version(tmp_path):
    folder = write_migrations(
        tmp_path / 'm',
        {
            '0001_schema_version.sql': BOOKKEEPING,
            '0002_pantry.sql': 'CREATE TABLE pantry (id INTEGER PRIMARY KEY);',
            # Creates a table, then fails: the table must not survive the rollback.
            '0003_broken.sql': 'CREATE TABLE half_done (id INTEGER);\nINSERT INTO no_such_table VALUES (1);',
            '0004_never.sql': 'CREATE TABLE never (id INTEGER);',
        },
    )
    conn = connect(tmp_path / 'test.db')
    with pytest.raises(MigrationError, match='0003_broken'):
        migrate(conn, folder)
    assert not conn.in_transaction
    assert schema_version(conn) == 2
    tables = table_names(conn)
    assert 'pantry' in tables
    assert 'half_done' not in tables
    assert 'never' not in tables


def test_failing_first_migration_leaves_database_empty(tmp_path):
    folder = write_migrations(tmp_path / 'm', {'0001_broken.sql': BOOKKEEPING + '\nSELECT * FROM missing;'})
    conn = connect(tmp_path / 'test.db')
    with pytest.raises(MigrationError):
        migrate(conn, folder)
    assert schema_version(conn) == 0
    assert table_names(conn) == set()


def test_database_newer_than_code_is_refused_and_untouched(tmp_path):
    newer = write_migrations(
        tmp_path / 'newer',
        {'0001_schema_version.sql': BOOKKEEPING, '0002_future.sql': 'CREATE TABLE future (id INTEGER);'},
    )
    older = write_migrations(tmp_path / 'older', {'0001_schema_version.sql': BOOKKEEPING})
    path = tmp_path / 'test.db'
    first = connect(path)
    migrate(first, newer)
    first.close()
    before = path.read_bytes()

    conn = connect(path)
    with pytest.raises(SchemaTooNewError, match='2'):
        migrate(conn, older)
    assert schema_version(conn) == 2
    assert path.read_bytes() == before


def test_migration_must_not_manage_its_own_transaction(tmp_path):
    # A COMMIT inside a script would end the runner's transaction early and break the
    # all-or-nothing guarantee, so such a script is refused -- and every pending file is checked
    # before any runs, so not even the valid 0001 is applied.
    folder = write_migrations(
        tmp_path / 'm',
        {'0001_schema_version.sql': BOOKKEEPING, '0002_bad.sql': 'BEGIN;\nCREATE TABLE x (id INTEGER);\nCOMMIT;'},
    )
    conn = connect(tmp_path / 'test.db')
    with pytest.raises(MigrationError, match='0002_bad'):
        migrate(conn, folder)
    assert schema_version(conn) == 0
    assert table_names(conn) == set()


def test_migration_may_define_triggers_and_semicolons_in_strings(tmp_path):
    # A trigger body has its own BEGIN ... END and inner ';' -- neither is transaction control.
    folder = write_migrations(
        tmp_path / 'm',
        {
            '0001_schema_version.sql': BOOKKEEPING,
            '0002_log.sql': (
                'CREATE TABLE note (body TEXT);\n'
                'CREATE TABLE log (msg TEXT);\n'
                '-- keep a log line per note\n'
                'CREATE TRIGGER note_logged AFTER INSERT ON note BEGIN\n'
                "    INSERT INTO log (msg) VALUES ('added; ' || new.body);\n"
                'END;\n'
                "INSERT INTO note (body) VALUES ('whisk; then fold');\n"
            ),
        },
    )
    conn = connect(tmp_path / 'test.db')
    assert migrate(conn, folder) == [1, 2]
    assert conn.execute('SELECT msg FROM log').fetchone()[0] == 'added; whisk; then fold'


# ---- opening the app database ----


def test_open_database_creates_and_migrates_file_in_data_dir(tmp_path, every_database_migrated):
    conn = db.open_database(tmp_path)
    assert (tmp_path / db.DATABASE_FILENAME).is_file()
    assert schema_version(conn) == len(load_migrations())


def test_conn_fixture_is_migrated_with_settings(conn):
    assert db.schema_version(conn) == len(load_migrations())
    assert conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1


# ---- foreign keys during migrations (review findings on #57) ----

RECIPE_WITH_COMPONENT = (
    'CREATE TABLE recipe (id INTEGER PRIMARY KEY, title TEXT NOT NULL);\n'
    'CREATE TABLE component (\n'
    '    id INTEGER PRIMARY KEY,\n'
    '    recipe_id INTEGER NOT NULL REFERENCES recipe (id) ON DELETE CASCADE,\n'
    '    label TEXT NOT NULL\n'
    ');\n'
)
# SQLite's documented 12-step rebuild, in its minimal form: add a column by copying the table.
REBUILD_RECIPE = (
    'CREATE TABLE recipe_new (id INTEGER PRIMARY KEY, title TEXT NOT NULL, notes TEXT);\n'
    'INSERT INTO recipe_new (id, title) SELECT id, title FROM recipe;\n'
    'DROP TABLE recipe;\n'
    'ALTER TABLE recipe_new RENAME TO recipe;\n'
)


def test_table_rebuild_migration_keeps_child_rows(tmp_path):
    folder = write_migrations(
        tmp_path / 'm', {'0001_schema_version.sql': BOOKKEEPING, '0002_recipe.sql': RECIPE_WITH_COMPONENT}
    )
    conn = connect(tmp_path / 'test.db')
    assert migrate(conn, folder) == [1, 2]
    conn.execute("INSERT INTO recipe (id, title) VALUES (1, 'layer cake')")
    conn.execute("INSERT INTO component (id, recipe_id, label) VALUES (10, 1, 'buttercream')")

    write_migrations(folder, {'0003_rebuild_recipe.sql': REBUILD_RECIPE})
    assert migrate(conn, folder) == [3]

    # DROP TABLE recipe must not have cascaded into component.
    assert [tuple(r) for r in conn.execute('SELECT id, recipe_id, label FROM component')] == [(10, 1, 'buttercream')]
    assert [tuple(r) for r in conn.execute('SELECT id, title, notes FROM recipe')] == [(1, 'layer cake', None)]
    assert conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1
    # The child's foreign key still points at (and is enforced against) the rebuilt table.
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO component (recipe_id, label) VALUES (99, 'ghost')")


def test_migration_leaving_dangling_foreign_key_is_rolled_back(tmp_path):
    folder = write_migrations(
        tmp_path / 'm', {'0001_schema_version.sql': BOOKKEEPING, '0002_recipe.sql': RECIPE_WITH_COMPONENT}
    )
    conn = connect(tmp_path / 'test.db')
    migrate(conn, folder)
    conn.execute("INSERT INTO recipe (id, title) VALUES (1, 'layer cake')")
    conn.execute("INSERT INTO component (id, recipe_id, label) VALUES (10, 1, 'buttercream')")

    # Rebuilds recipe but forgets to copy the rows: component 10 would point at nothing.
    write_migrations(
        folder,
        {
            '0003_lossy_rebuild.sql': (
                'CREATE TABLE recipe_new (id INTEGER PRIMARY KEY, title TEXT NOT NULL);\n'
                'DROP TABLE recipe;\n'
                'ALTER TABLE recipe_new RENAME TO recipe;\n'
            )
        },
    )
    with pytest.raises(MigrationError, match='0003_lossy_rebuild'):
        migrate(conn, folder)
    assert not conn.in_transaction
    assert schema_version(conn) == 2
    assert [tuple(r) for r in conn.execute('SELECT id, title FROM recipe')] == [(1, 'layer cake')]
    assert [tuple(r) for r in conn.execute('SELECT id, recipe_id, label FROM component')] == [(10, 1, 'buttercream')]
    assert conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1


def test_foreign_keys_are_on_after_successful_migrate(tmp_path):
    conn = connect(tmp_path / 'test.db')
    migrate(conn)
    assert conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1


def test_foreign_keys_are_on_after_failed_migrate(tmp_path):
    folder = write_migrations(
        tmp_path / 'm', {'0001_schema_version.sql': BOOKKEEPING, '0002_broken.sql': 'SELECT * FROM missing;'}
    )
    conn = connect(tmp_path / 'test.db')
    with pytest.raises(MigrationError):
        migrate(conn, folder)
    assert conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1


@pytest.mark.parametrize('pragma', ['PRAGMA foreign_keys = OFF;', 'pragma main.foreign_keys=ON;'])
def test_migration_must_not_set_foreign_keys(tmp_path, pragma):
    folder = write_migrations(
        tmp_path / 'm',
        {'0001_schema_version.sql': BOOKKEEPING, '0002_fk.sql': pragma + '\nCREATE TABLE x (id INTEGER);'},
    )
    conn = connect(tmp_path / 'test.db')
    with pytest.raises(MigrationError, match='foreign_keys'):
        migrate(conn, folder)
    assert schema_version(conn) == 0


class _FailingCommit:
    """Wraps a connection so COMMIT fails like SQLITE_BUSY/FULL would, to test the error path."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def execute(self, sql, *args):
        if sql.strip().upper() == 'COMMIT':
            raise sqlite3.OperationalError('database is locked')
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_commit_failure_in_migrate_is_migration_error_and_rolls_back(tmp_path):
    conn = connect(tmp_path / 'test.db')
    with pytest.raises(MigrationError, match='0001_schema_version'):
        migrate(_FailingCommit(conn))
    assert not conn.in_transaction
    assert schema_version(conn) == 0
    assert conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1


# ---- transaction() when COMMIT itself fails ----


def test_failed_commit_is_rolled_back_and_connection_reusable(tmp_path):
    conn = connect(tmp_path / 'test.db')
    conn.execute('CREATE TABLE p (id INTEGER PRIMARY KEY)')
    conn.execute('CREATE TABLE c (p_id INTEGER REFERENCES p (id) DEFERRABLE INITIALLY DEFERRED)')
    with pytest.raises(sqlite3.IntegrityError), db.transaction(conn):
        conn.execute('INSERT INTO c (p_id) VALUES (42)')  # only checked at COMMIT
    assert not conn.in_transaction
    assert conn.execute('SELECT count(*) FROM c').fetchone()[0] == 0

    with db.transaction(conn):
        conn.execute('INSERT INTO p (id) VALUES (1)')
        conn.execute('INSERT INTO c (p_id) VALUES (1)')
    assert [tuple(r) for r in conn.execute('SELECT p_id FROM c')] == [(1,)]
