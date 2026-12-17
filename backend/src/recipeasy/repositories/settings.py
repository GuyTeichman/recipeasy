"""App-wide settings (the `setting` table, one row per key), starting with the kitniyot setting (#35)."""

import sqlite3

from recipeasy import db

# A cycle, as with `catalogue`: `resolved` reads the setting, and changing it rebuilds `resolved`. Both use
# the other's functions only at call time, so either may be imported first.
from recipeasy.repositories import resolved

__all__ = ['kitniyot', 'set_kitniyot']

_KITNIYOT = 'kitniyot'


def kitniyot(conn: sqlite3.Connection) -> bool:
    """Whether Kosher for Passover also excludes kitniyot. On unless stored 'off'.

    On is the default (the Ashkenazi custom), and also what a missing or unreadable value reads as:
    it is the stricter reading, so it can only make Kosher for Passover fail, never pass.
    """
    row = conn.execute('SELECT value FROM setting WHERE key = ?', (_KITNIYOT,)).fetchone()
    return row is None or row[0] != 'off'


def set_kitniyot(conn: sqlite3.Connection, on: bool) -> None:
    """Store the kitniyot setting and rebuild every resolved recipe with it, in one transaction."""
    with db.transaction(conn):
        conn.execute(
            'INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value',
            (_KITNIYOT, 'on' if on else 'off'),
        )
        resolved.rebuild_all(conn)
