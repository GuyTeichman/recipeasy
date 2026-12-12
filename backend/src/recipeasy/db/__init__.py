"""SQLite persistence: connections with the app's settings, and numbered SQL migrations.

Plain `sqlite3`, no ORM (see ADR-0002). Connections run in autocommit mode: a single statement is its
own transaction, and anything that must be all-or-nothing goes inside `with transaction(conn):`.

Adding a migration: drop `NNNN_short_name.sql` into `migrations/`, numbered one past the current
highest. It runs once, in order, at start-up, inside a transaction together with its row in
`schema_version`. Do not put BEGIN/COMMIT/ROLLBACK/SAVEPOINT in it, and never edit or renumber a
migration that has shipped — write a new one.
"""

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

DATABASE_FILENAME = 'recipeasy.db'
MIGRATIONS_DIR = Path(__file__).parent / 'migrations'
BUSY_TIMEOUT_MS = 5000

_MIGRATION_FILENAME = re.compile(r'^(\d{4})_[a-z0-9_]+\.sql$')
# Statements that would end or nest the runner's transaction and so break its all-or-nothing guarantee.
_TRANSACTION_CONTROL = re.compile(r'^(BEGIN|COMMIT|END|ROLLBACK|SAVEPOINT|RELEASE)\b', re.IGNORECASE)
_LEADING_COMMENTS = re.compile(r'^(\s+|--[^\n]*(\n|$)|/\*.*?\*/)+', re.DOTALL)


class MigrationError(Exception):
    """A migration file is malformed or failed to apply; the database is left at its previous version."""


class SchemaTooNewError(MigrationError):
    """The database was migrated by a newer Recipeasy than this one; it is refused rather than touched."""


@dataclass(frozen=True)
class Migration:
    """One numbered SQL migration file."""

    version: int
    name: str
    sql: str


def connect(path: Path) -> sqlite3.Connection:
    """Open the SQLite file at `path` with foreign keys on, WAL journal, busy timeout and name-addressable rows."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # autocommit=True: no hidden transactions from the driver. Pragmas below need that, because
    # `PRAGMA foreign_keys` is silently ignored inside a transaction.
    conn = sqlite3.connect(path, autocommit=True)
    conn.row_factory = sqlite3.Row
    conn.execute(f'PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}')
    conn.execute('PRAGMA foreign_keys = ON')
    mode = conn.execute('PRAGMA journal_mode = WAL').fetchone()[0]
    if mode != 'wal':
        conn.close()
        raise sqlite3.OperationalError(f'could not switch {path} to WAL journal mode (got {mode!r})')
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run the block in one write transaction: commit if it finishes, roll back if it raises."""
    # IMMEDIATE takes the write lock up front, so a concurrent writer waits on busy_timeout here
    # instead of failing half-way through the block.
    conn.execute('BEGIN IMMEDIATE')
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.execute('ROLLBACK')
        raise
    else:
        conn.execute('COMMIT')


def load_migrations(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    """Read the `NNNN_name.sql` files in `directory`, checked to be numbered 1, 2, 3, … without gaps."""
    migrations = []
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
    applied = []
    for migration in migrations[current:]:
        with transaction(conn):
            # Re-read inside the write lock: another process may have migrated since we looked.
            if schema_version(conn) >= migration.version:
                continue
            for statement in _statements(migration):
                try:
                    conn.execute(statement)
                except sqlite3.Error as exc:
                    raise MigrationError(f'migration {migration.name} failed: {exc}') from exc
            conn.execute(
                'INSERT INTO schema_version (version, name, applied_at) VALUES (?, ?, ?)',
                (migration.version, migration.name, datetime.now(UTC).isoformat(timespec='seconds')),
            )
        applied.append(migration.version)
    return applied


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
    statements, buffer = [], ''
    # sqlite3.complete_statement understands string literals and CREATE TRIGGER … BEGIN … END, so a
    # ';' inside either does not end the statement early.
    for piece in migration.sql.split(';'):
        buffer += piece + ';'
        if sqlite3.complete_statement(buffer):
            statements.append(buffer)
            buffer = ''
    if _LEADING_COMMENTS.sub('', buffer).rstrip(';').strip():
        raise MigrationError(f'migration {migration.name} ends with an incomplete statement')
    result = []
    for statement in statements:
        body = _LEADING_COMMENTS.sub('', statement)
        if not body.rstrip(';').strip():
            continue  # only comments / whitespace
        if _TRANSACTION_CONTROL.match(body):
            raise MigrationError(
                f'migration {migration.name} must not contain transaction control ({body.split()[0]}); '
                'the runner wraps each migration in its own transaction'
            )
        result.append(statement)
    return result
