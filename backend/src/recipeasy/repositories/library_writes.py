"""Library writes (#366): the one way to change what a resolved recipe is built from, so search can never go stale.

Search reads the stored resolved rows (`resolved`), built from the recipes, their variants, the catalogue, the tags and
the kitniyot setting. Every write to any of those runs inside `library_write`, which is a transaction (a savepoint
inside one already open, as `db.transaction`) that rebuilds the rows once, at its end, in that same transaction: a
refused write rolls the rows back with it. Writes nest: only the outermost rebuilds, once, for everything written
inside it, so an import of a whole library or a save of a base with its variants rebuilds once, not once a write.

The write says what it can have changed, so the rebuild can be as small as is safe:

- `recipes(...)`: only these recipes or their variants (a recipe or variant saved, created or deleted). The rows of
  those recipes and of every recipe using one of them, at any depth, are rebuilt (`resolved.rebuild`).
- `everything()`: something many rows read (an ingredient's flags, a tag's name, a setting): every row is rebuilt.
- `no_rows()`: nothing a row reads (a new ingredient or tag no recipe uses yet).

A write that says nothing but changed rows rebuilds everything, so a writer that forgets is slower, never stale. One
that changed no row (a save refused before writing, a tag that was already there) rebuilds nothing. The tests hold
every repository to it: one that writes the tables a resolved row reads outside a library write fails them.
"""

# `library_write` drives the `LibraryWrite` it hands out: the underscore keeps its bookkeeping away from the writers
# using it, not from the function beside it.
# pyright: reportPrivateUsage=false

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager

from recipeasy import db
from recipeasy.repositories import resolved

__all__ = ['LibraryWrite', 'is_open', 'library_write']


class LibraryWrite:
    """What one library write says it may have changed, for the rebuild at the end of the outermost one."""

    def __init__(self, changes_at_start: int) -> None:
        self._changes_at_start = changes_at_start
        self._nested_changes = 0  # rows changed by the writes nested in this one, which say for themselves
        self._recipes: set[str] = set()
        self._everything = False
        self._said = False

    def recipes(self, *recipe_ids: str) -> None:
        """What it writes can change only the rows of these recipes (base and variants) and of recipes using them."""
        self._recipes.update(recipe_ids)
        self._said = True

    def everything(self) -> None:
        """What it writes can change any row: all of them are rebuilt."""
        self._everything = True
        self._said = True

    def no_rows(self) -> None:
        """What it writes is read by no resolved row yet: a new ingredient or tag, say.

        Only for that. It turns off the fallback for a write that says nothing: a statement in the same block that does
        feed a row is then rebuilt by nothing, and search goes stale. Say `recipes(...)` or `everything()` beside it for
        such a statement. (The tests compare the rows with a full rebuild after every write that called this.)
        """
        self._said = True

    def _settle(self, changes_now: int) -> None:
        """Take rows it changed itself, saying nothing, as everything: forgetting must never leave rows stale."""
        own = changes_now - self._changes_at_start - self._nested_changes
        if own and not self._said:
            self._everything = True

    def _absorb(self, nested: 'LibraryWrite') -> None:
        """Take on what a write nested in this one, now done, may have changed."""
        self._everything = self._everything or nested._everything
        self._recipes |= nested._recipes

    def _rebuild(self, conn: sqlite3.Connection) -> None:
        if self._everything:
            resolved.rebuild_all(conn)
        elif self._recipes:
            resolved.rebuild(conn, self._recipes)


# The library write open on each connection, by the connection's id: a connection serves one request at a time.
_open: dict[int, LibraryWrite] = {}


def is_open(conn: sqlite3.Connection) -> bool:
    """Whether a library write is open on this connection."""
    return id(conn) in _open


@contextmanager
def library_write(conn: sqlite3.Connection) -> Generator[LibraryWrite]:
    """Run the block as one library write: a transaction whose end rebuilds the resolved rows it can have changed.

    Inside another library write it joins that one, which rebuilds once for both.
    """
    with db.transaction(conn):
        outer = _open.get(id(conn))
        write = LibraryWrite(conn.total_changes)
        _open[id(conn)] = write
        try:
            yield write
        finally:
            if outer is None:
                del _open[id(conn)]
            else:
                _open[id(conn)] = outer
                # Rolled back or not, what it changed is not the outer write's own.
                outer._nested_changes += conn.total_changes - write._changes_at_start
        write._settle(conn.total_changes)
        if outer is None:
            write._rebuild(conn)
        else:
            outer._absorb(write)
