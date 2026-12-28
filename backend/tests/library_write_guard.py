"""A guard over every test (#366): app code that writes what a resolved row is built from must do it in a library write.

Search stays fresh because every such write runs inside `library_writes.library_write`, which rebuilds the rows. A
repository that writes those tables outside one would leave search stale with no test noticing, so every connection
the app opens during a test gets an SQLite authorizer that notes each statement the app's code (`src/recipeasy`) runs
against them with no library write open. The test fails at its end, naming each one. A test's own SQL (setting up a
state the app cannot reach) and the migrations are not app writes and are let through.

A write that says `no_rows()`, or names no recipe, turns off the library write's own fallback (a write that says
nothing but changed rows rebuilds them all). So after each outermost library write in which that was said, the guard
compares the stored rows with a full rebuild, rolled back afterwards, and fails the test if they differ.

The authorizer is asked when a statement is prepared. SQLite prepares a statement again after `set_authorizer`, so the
guard sets it again each time a library write opens or closes: a statement prepared inside one and run again outside
is checked again.
"""

import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from resolved_freshness import stored_rows

import recipeasy
from recipeasy import db
from recipeasy.repositories import library_writes, resolved

PACKAGE = Path(recipeasy.__file__).resolve().parent
# The migrations: they run before any row is built, and a stored build version a migration resets rebuilds them all.
EXEMPT = {PACKAGE / 'db' / '__init__.py'}
# What a resolved row (`resolved._snapshot`) reads. The kitniyot setting is read too, but `setting` holds much else:
# its one writer is held to it by the tests of `set_kitniyot`.
TABLES = frozenset(
    {
        'recipe',
        'ingredient_line',
        'step',
        'step_input',
        'recipe_tag',
        'recipe_alias',
        'recipe_extra_yield',
        'variant',
        'ingredient',
        'ingredient_alias',
        'ingredient_item_weight',
        'ingredient_flag',
        'tag',
    }
)
# Columns of those no row reads: an UPDATE that sets only these (a photo, a time stamp, a status) needs no rebuild.
UNREAD = {
    'recipe': frozenset({'photo', 'updated_at', 'revision'}),
    'variant': frozenset({'photo', 'updated_at', 'status'}),
    'ingredient': frozenset({'category_id', 'updated_at'}),
}
_WRITES = (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE)


_REBUILD_ALL = resolved.rebuild_all


def _open_write(conn_id: int) -> library_writes.LibraryWrite | None:
    """The library write open on the connection with this id (the innermost, which `no_rows` is said on)."""
    return library_writes._open.get(conn_id)


class Guard:
    """The writes the app made outside a library write during one test, as 'file:line: action table', and the stale
    rows a library write left, as 'stale after a library write saying no_rows: ...'."""

    def __init__(self) -> None:
        self.violations: list[str] = []
        self._authorizers: dict[int, object] = {}
        self._depth: dict[int, int] = {}  # library writes open, by connection id
        self._no_rows: set[int] = set()  # connections whose outermost open write has had `no_rows` said in it

    def check_fresh(self, conn: sqlite3.Connection, what: str) -> None:
        """Note it if the stored rows differ from a full rebuild; the rebuild is rolled back, whatever it finds."""
        started = not conn.in_transaction
        if started:
            conn.execute('BEGIN IMMEDIATE')
        try:
            before = stored_rows(conn)
            conn.execute('SAVEPOINT guard_fresh')
            try:
                _REBUILD_ALL(conn)  # the real one, whatever a test has put in its place to count calls
                after = stored_rows(conn)
            finally:
                conn.execute('ROLLBACK TO guard_fresh')
                conn.execute('RELEASE guard_fresh')
        finally:
            if started:
                conn.execute('COMMIT')
        stale = sorted(str(key) for key in before.keys() | after.keys() if before.get(key) != after.get(key))
        if stale:
            self.violations.append(f'stale after a library write {what}: rows {", ".join(stale)}')

    def watch(self, conn: sqlite3.Connection) -> None:
        """Note every app write to the tables a row reads that `conn` prepares with no library write open."""

        def authorize(action: int, table: str | None, column: str | None, database: str | None, trigger: str | None):
            if action in _WRITES and table in TABLES and trigger is None and not library_writes.is_open(conn):
                if not (action == sqlite3.SQLITE_UPDATE and column in UNREAD.get(table, ())):
                    caller = sys._getframe(1)  # the frame that called execute: the code that wrote
                    path = Path(caller.f_code.co_filename).resolve()
                    if path.is_relative_to(PACKAGE) and path not in EXEMPT:
                        what = {sqlite3.SQLITE_INSERT: 'INSERT', sqlite3.SQLITE_UPDATE: 'UPDATE'}.get(action, 'DELETE')
                        found = f'{path.relative_to(PACKAGE).as_posix()}:{caller.f_lineno}: {what} {table}'
                        if found not in self.violations[-1:]:  # an UPDATE is asked about once per column it sets
                            self.violations.append(found)
            return sqlite3.SQLITE_OK

        self._authorizers[id(conn)] = authorize
        conn.set_authorizer(authorize)

    def expire(self, conn: sqlite3.Connection) -> None:
        """Make SQLite prepare (so authorize) every statement of `conn` again, as a library write opens or closes."""
        authorize = self._authorizers.get(id(conn))
        if authorize is not None:
            conn.set_authorizer(authorize)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def library_write_guard(monkeypatch) -> Iterator[Guard]:
    """Fail the test if the app wrote a table a resolved row reads outside a library write (#366)."""
    guard = Guard()
    real_connect = db.connect
    real_write = library_writes.library_write

    def connect(*args, **kwargs) -> sqlite3.Connection:
        conn = real_connect(*args, **kwargs)
        guard.watch(conn)
        return conn

    real_no_rows = library_writes.LibraryWrite.no_rows

    def no_rows(write: library_writes.LibraryWrite) -> None:
        guard._no_rows.update(key for key in guard._depth if _open_write(key) is write)
        real_no_rows(write)

    @contextmanager
    def library_write(conn: sqlite3.Connection) -> Iterator[library_writes.LibraryWrite]:
        key = id(conn)
        guard._depth[key] = guard._depth.get(key, 0) + 1
        start = conn.total_changes
        try:
            with real_write(conn) as write:
                guard.expire(conn)
                yield write
        finally:
            guard._depth[key] -= 1
            guard.expire(conn)
            outermost = guard._depth[key] == 0
            said_no_rows = key in guard._no_rows
            if outermost:
                guard._no_rows.discard(key)
        # Reached only when it committed (or joined a transaction still open). Its scope is settled by now.
        nothing_named = not write._everything and not write._recipes
        if outermost and conn.total_changes != start and (said_no_rows or nothing_named):
            guard.check_fresh(conn, 'saying no_rows' if said_no_rows else 'naming no recipe')

    monkeypatch.setattr(db, 'connect', connect)
    monkeypatch.setattr(library_writes, 'library_write', library_write)
    monkeypatch.setattr(library_writes.LibraryWrite, 'no_rows', no_rows)
    yield guard
    assert not guard.violations, 'written outside a library write (#366):\n' + '\n'.join(guard.violations)
