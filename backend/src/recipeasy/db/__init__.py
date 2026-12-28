"""SQLite persistence: connections with the app's settings, and numbered SQL migrations.

Plain `sqlite3`, no ORM (see ADR-0002). Connections run in autocommit mode: a single statement is its
own transaction, and anything that must be all-or-nothing goes inside `with transaction(conn):`.

Adding a migration: drop `NNNN_short_name.sql` into `migrations/`, numbered one past the current
highest. It runs once, in order, at start-up, inside a transaction together with its row in
`schema_version`, with foreign-key enforcement off (so a table rebuild cannot cascade-delete child
rows) and a `PRAGMA foreign_key_check` before commit. Do not put BEGIN/COMMIT/ROLLBACK/SAVEPOINT or
`PRAGMA foreign_keys` in it, and never edit or renumber a migration that has shipped — write a new one.
Each applied migration's checksum is kept in `schema_version` (#371); at every open, a file that no longer matches is
named in a warning in the log. The start goes on: what ran is in the database already, and the edit cannot change it.
"""

import hashlib
import logging
import re
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

DATABASE_FILENAME = 'recipeasy.db'
MIGRATIONS_DIR = Path(__file__).parent / 'migrations'
BUSY_TIMEOUT_MS = 5000
# The time now as SQL, in the form the schema's defaults write: for an UPDATE that stamps `updated_at` and the like.
NOW = "strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"

_MIGRATION_FILENAME = re.compile(r'^(\d{4})_[a-z0-9_]+\.sql$')
# Statements that would end or nest the runner's transaction and so break its all-or-nothing guarantee.
_TRANSACTION_CONTROL = re.compile(r'^(BEGIN|COMMIT|END|ROLLBACK|SAVEPOINT|RELEASE)\b', re.IGNORECASE)
# The runner owns this setting; inside a transaction it is silently ignored anyway.
_FOREIGN_KEYS_PRAGMA = re.compile(r'^PRAGMA\s+(\w+\s*\.\s*)?foreign_keys\b', re.IGNORECASE)
_LEADING_COMMENTS = re.compile(r'^(\s+|--[^\n]*(\n|$)|/\*.*?\*/)+', re.DOTALL)

log = logging.getLogger(__name__)


class MigrationError(Exception):
    """A migration file is malformed or failed to apply; the database is left at its previous version."""


class TransactionAbortedError(sqlite3.OperationalError):
    """SQLite rolled back the whole transaction mid-block (INSERT OR ROLLBACK, SQLITE_FULL, …).

    What the block wrote before the rollback is gone, and anything run after it autocommits
    statement by statement, so the block is stopped rather than allowed to carry on.
    """


class SchemaTooNewError(MigrationError):
    """The database was migrated by a newer Recipeasy than this one; it is refused rather than touched."""


@dataclass(frozen=True)
class Migration:
    """One numbered SQL migration file."""

    version: int
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        """The file's checksum, as `schema_version.checksum` records it."""
        return migration_checksum(self.sql)


def migration_checksum(sql: str) -> str:
    """SHA-256 (lowercase hex) of a migration's text with LF line endings and no BOM: the same on every checkout."""
    text = sql.removeprefix('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def connect(path: Path, *, check_same_thread: bool = True) -> sqlite3.Connection:
    """Open the SQLite file at `path` with foreign keys on, WAL journal, busy timeout and name-addressable rows.

    Pass `check_same_thread=False` only when the connection moves between threads but is never used
    by two at once (a web request served across threadpool threads).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # autocommit=True: no hidden transactions from the driver. Pragmas below need that, because
    # `PRAGMA foreign_keys` is silently ignored inside a transaction.
    conn = sqlite3.connect(path, autocommit=True, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute(f'PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}')
    conn.execute('PRAGMA foreign_keys = ON')
    mode = conn.execute('PRAGMA journal_mode = WAL').fetchone()[0]
    if mode != 'wal':
        conn.close()
        raise sqlite3.OperationalError(f'could not switch {path} to WAL journal mode (got {mode!r})')
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Generator[sqlite3.Connection]:
    """Run the block in one write transaction: commit if it finishes, roll back if it raises.

    Inside a transaction that is already open, the block becomes a savepoint instead: it rolls back
    only its own writes if it raises, and otherwise commits (or not) with the enclosing transaction.
    So a repository function that uses this can also be called as one step of a larger save.
    """
    if conn.in_transaction:
        yield from _savepoint(conn)
        return
    # IMMEDIATE takes the write lock up front, so a concurrent writer waits on busy_timeout here
    # instead of failing half-way through the block.
    conn.execute('BEGIN IMMEDIATE')
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.execute('ROLLBACK')
        raise
    if not conn.in_transaction:
        # Something in the block caught an error that had rolled the whole transaction back: its
        # writes are gone, and any after it were autocommitted. Never report that as a commit.
        raise TransactionAbortedError(
            'the transaction was rolled back inside the block: its earlier writes are gone, and writes made after '
            'the rollback may have been autocommitted'
        )
    try:
        conn.execute('COMMIT')
    except BaseException:
        # COMMIT can fail (deferred foreign key, SQLITE_BUSY/FULL) and leave the transaction open,
        # holding the write lock; roll back so the connection is usable again.
        if conn.in_transaction:
            conn.execute('ROLLBACK')
        raise


@contextmanager
def read_snapshot(conn: sqlite3.Connection) -> Generator[sqlite3.Connection]:
    """Run the block's reads against one state of the database, unchanged by other connections' commits.

    A deferred transaction: under WAL its first read fixes the snapshot, and writers elsewhere carry on.
    Inside a transaction that is already open, the block simply joins it, which is one snapshot already.
    """
    if conn.in_transaction:
        yield conn
        return
    conn.execute('BEGIN')
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.execute('ROLLBACK')  # a read-only block has nothing to undo, but never commit a failed one
        raise
    if conn.in_transaction:
        conn.execute('COMMIT')  # ends the read and releases the snapshot


def _savepoint(conn: sqlite3.Connection) -> Generator[sqlite3.Connection]:
    """The nested form of `transaction`: a savepoint inside the transaction already open."""
    # Savepoint names may repeat; ROLLBACK TO and RELEASE act on the innermost one of that name,
    # so a fixed name nests correctly to any depth.
    conn.execute('SAVEPOINT nested')
    try:
        yield conn
    except BaseException as exc:
        if not conn.in_transaction:
            if not isinstance(exc, Exception):
                raise  # KeyboardInterrupt, SystemExit: never converted into something else
            # An error SQLite answers with a full rollback (INSERT OR ROLLBACK, SQLITE_FULL, …) has
            # ended the enclosing transaction too. Re-raising `exc` would let a caller that handles
            # it carry on in autocommit, so raise something that says the transaction is gone.
            raise TransactionAbortedError(
                'the enclosing transaction was rolled back: its earlier writes are gone, and writes made after the '
                'rollback may have been autocommitted'
            ) from exc
        try:
            conn.execute('ROLLBACK TO nested')
            conn.execute('RELEASE nested')
        except BaseException as rollback_error:
            raise rollback_error from exc  # keep the failure that started it in view
        raise
    if not conn.in_transaction:
        raise TransactionAbortedError(
            'the enclosing transaction was rolled back inside the nested block: its earlier writes are gone, and '
            'writes made after the rollback may have been autocommitted'
        )
    conn.execute('RELEASE nested')


def load_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    """Read the `NNNN_name.sql` files in `directory`, checked to be numbered 1, 2, 3, … without gaps."""
    migrations: list[Migration] = []
    for path in Path(directory).iterdir():
        if path.suffix != '.sql':
            continue
        match = _MIGRATION_FILENAME.match(path.name)
        if not match:
            raise MigrationError(f'migration file {path.name} is not named NNNN_lowercase_name.sql')
        migrations.append(Migration(int(match.group(1)), path.stem, path.read_text(encoding='utf-8')))
    migrations.sort(key=lambda m: m.version)
    for expected, migration in enumerate(migrations, start=1):
        if migration.version != expected:
            # Two branches each adding the "next" number, or a deleted file, lands here.
            same = [m.name for m in migrations if m.version == migration.version]
            detail = f'duplicate number: {", ".join(same)}' if len(same) > 1 else f'expected {expected:04d}'
            raise MigrationError(f'migrations must be numbered 1, 2, 3, … without gaps ({detail})')
    return migrations


def schema_version(conn: sqlite3.Connection) -> int:
    """Return the highest migration applied to the database, or 0 for an empty database."""
    has_table = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'").fetchone()
    if not has_table:
        return 0
    return conn.execute('SELECT coalesce(max(version), 0) FROM schema_version').fetchone()[0]


def migrate(conn: sqlite3.Connection, directory: Path = MIGRATIONS_DIR) -> list[int]:
    """Apply pending migrations in order, each in its own transaction; return the versions applied."""
    migrations = load_migrations(directory)
    latest = migrations[-1].version if migrations else 0
    current = schema_version(conn)
    if current > latest:
        raise SchemaTooNewError(
            f'database is at schema version {current}, but this Recipeasy only knows up to {latest}; '
            'upgrade Recipeasy instead of opening this database with an older version'
        )
    for migration in migrations[current:]:
        _statements(migration)  # validate every pending file before running any of them
    applied: list[int] = []
    if migrations[current:]:
        applied = _apply_pending(conn, migrations[current:])
    _check_checksums(conn, migrations)
    return applied


def _apply_pending(conn: sqlite3.Connection, pending: list[Migration]) -> list[int]:
    """Apply `pending` in order with foreign-key enforcement off; return the versions applied."""
    applied: list[int] = []
    # SQLite's documented procedure for schema changes: enforcement off *outside* the transaction
    # (the pragma is a no-op inside one), so DROP TABLE in a rebuild does not cascade into child
    # rows; then foreign_key_check before commit, so a migration cannot leave dangling references.
    _set_foreign_keys(conn, on=False)
    try:
        for migration in pending:
            if _apply(conn, migration):
                applied.append(migration.version)
    finally:
        _set_foreign_keys(conn, on=True)
    return applied


def _apply(conn: sqlite3.Connection, migration: Migration) -> bool:
    """Run one migration and record it, all in one transaction; False if it was already applied."""
    try:
        with transaction(conn):
            # Re-read inside the write lock: another process may have migrated since we looked.
            if schema_version(conn) >= migration.version:
                return False
            for statement in _statements(migration):
                conn.execute(statement)
            dangling = conn.execute('PRAGMA foreign_key_check').fetchall()
            if dangling:
                tables = sorted({row[0] for row in dangling})
                raise MigrationError(
                    f'migration {migration.name} leaves {len(dangling)} row(s) with dangling foreign keys '
                    f'in {", ".join(tables)}'
                )
            applied_at = datetime.now(UTC).isoformat(timespec='seconds')
            if _has_checksums(conn):  # from the migration that adds the column on, itself included
                conn.execute(
                    'INSERT INTO schema_version (version, name, applied_at, checksum) VALUES (?, ?, ?, ?)',
                    (migration.version, migration.name, applied_at, migration.checksum),
                )
            else:
                conn.execute(
                    'INSERT INTO schema_version (version, name, applied_at) VALUES (?, ?, ?)',
                    (migration.version, migration.name, applied_at),
                )
    except MigrationError:
        raise
    except sqlite3.Error as exc:  # a failing statement, or COMMIT itself
        raise MigrationError(f'migration {migration.name} failed: {exc}') from exc
    return True


def _has_checksums(conn: sqlite3.Connection) -> bool:
    """Whether `schema_version` has its checksum column yet (migration 0035, #371)."""
    return any(row[1] == 'checksum' for row in conn.execute('PRAGMA table_info(schema_version)'))


def _check_checksums(conn: sqlite3.Connection, migrations: list[Migration]) -> None:
    """Record the checksums missing from `schema_version`, and warn about each applied migration whose file changed.

    The rows applied before the column existed get the checksum of their file as it is now. A mismatch is a warning,
    not a refusal: the migration ran long ago, so the edit cannot change this database, and refusing would lock the
    cook out of their recipes over what may be only a comment. The warning is for the maintainer to undo the edit.
    """
    if not _has_checksums(conn):
        return
    files = {migration.version: migration for migration in migrations}
    try:
        if conn.execute('SELECT 1 FROM schema_version WHERE checksum IS NULL').fetchone():  # once, the first start
            with transaction(conn):
                conn.executemany(
                    'UPDATE schema_version SET checksum = ? WHERE version = ? AND checksum IS NULL',
                    [(m.checksum, m.version) for m in migrations],
                )
        rows = conn.execute('SELECT version, checksum FROM schema_version ORDER BY version').fetchall()
    except sqlite3.Error as exc:
        # Only bookkeeping: a database locked by another writer still opens, and the next open tries again.
        log.warning('Could not record or check the checksums of the applied migrations, continuing: %s', exc)
        return
    for version, checksum in rows:
        migration = files.get(version)
        if migration is not None and checksum is not None and checksum != migration.checksum:
            log.warning(
                'Migration %s.sql has changed since it was applied to this database: the file no longer matches '
                'the checksum recorded then. The database is unchanged; continuing. If you edited it, put the file '
                'back as it was (git checkout) and make the change in a new migration; if you did not, reinstall '
                'this version of Recipeasy, as its files may be damaged.',
                migration.name,
            )


def _set_foreign_keys(conn: sqlite3.Connection, *, on: bool) -> None:
    """Switch foreign-key enforcement and verify it took (it silently doesn't inside a transaction)."""
    conn.execute(f'PRAGMA foreign_keys = {"ON" if on else "OFF"}')
    if conn.execute('PRAGMA foreign_keys').fetchone()[0] != int(on):
        raise MigrationError(f'could not turn foreign keys {"on" if on else "off"}; is a transaction open?')


def open_database(data_dir: Path) -> sqlite3.Connection:
    """Open the app database in `data_dir`, creating it if needed, and bring it to the latest schema."""
    conn = connect(Path(data_dir) / DATABASE_FILENAME)
    try:
        migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def _statements(migration: Migration) -> list[str]:
    """Split a migration into single statements, refusing any that would control the transaction."""
    statements: list[str] = []
    buffer = ''
    # sqlite3.complete_statement understands string literals and CREATE TRIGGER … BEGIN … END, so a
    # ';' inside either does not end the statement early.
    for piece in migration.sql.split(';'):
        buffer += piece + ';'
        if sqlite3.complete_statement(buffer):
            statements.append(buffer)
            buffer = ''
    if _LEADING_COMMENTS.sub('', buffer).rstrip(';').strip():
        raise MigrationError(f'migration {migration.name} ends with an incomplete statement')
    result: list[str] = []
    for statement in statements:
        body = _LEADING_COMMENTS.sub('', statement)
        if not body.rstrip(';').strip():
            continue  # only comments / whitespace
        if _TRANSACTION_CONTROL.match(body):
            raise MigrationError(
                f'migration {migration.name} must not contain transaction control ({body.split()[0]}); '
                'the runner wraps each migration in its own transaction'
            )
        if _FOREIGN_KEYS_PRAGMA.match(body):
            raise MigrationError(
                f'migration {migration.name} must not set PRAGMA foreign_keys; '
                'the runner turns enforcement off while migrating and checks foreign keys before commit'
            )
        result.append(statement)
    return result
