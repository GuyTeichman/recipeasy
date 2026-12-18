"""App-wide settings (the `setting` table, one row per key): the kitniyot setting (#35) and the kitchen region (#67)."""

import sqlite3

from recipeasy import db
from recipeasy.domain.catalogue import REGIONS, Region

# A cycle, as with `catalogue`: `resolved` reads the setting, and changing it rebuilds `resolved`. Both use
# the other's functions only at call time, so either may be imported first.
from recipeasy.repositories import resolved

__all__ = ['kitchen_region', 'kitniyot', 'restore_settings', 'set_kitchen_region', 'set_kitniyot']

_KITNIYOT = 'kitniyot'
_KITCHEN_REGION = 'kitchen_region'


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


def kitchen_region(conn: sqlite3.Connection) -> Region | None:
    """The region of the eggs the cook buys, which the views translate counts into; None when unset.

    A stored value that is no known region reads as unset: it then translates nothing, which can only
    leave a line as entered, never show a count the app cannot stand behind (rule 7).
    """
    row = conn.execute('SELECT value FROM setting WHERE key = ?', (_KITCHEN_REGION,)).fetchone()
    return row[0] if row is not None and row[0] in REGIONS else None


def set_kitchen_region(conn: sqlite3.Connection, region: Region | None) -> None:
    """Store the kitchen region, or clear it with None. Display only: nothing stored is recomputed."""
    if region is not None and region not in REGIONS:
        raise ValueError(f'unknown region {region!r}: use one of {sorted(REGIONS)}, or None')
    with db.transaction(conn):
        if region is None:
            conn.execute('DELETE FROM setting WHERE key = ?', (_KITCHEN_REGION,))
        else:
            conn.execute(
                'INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value',
                (_KITCHEN_REGION, region),
            )


def restore_settings(conn: sqlite3.Connection, *, kitniyot: bool, kitchen_region: Region | None) -> None:
    """Store every setting from an export (#49), in the caller's transaction; resolved rows are not rebuilt."""
    if kitchen_region is not None and kitchen_region not in REGIONS:
        raise ValueError(f'unknown region {kitchen_region!r}: use one of {sorted(REGIONS)}, or None')
    with db.transaction(conn):
        conn.execute('DELETE FROM setting WHERE key IN (?, ?)', (_KITNIYOT, _KITCHEN_REGION))
        conn.execute('INSERT INTO setting (key, value) VALUES (?, ?)', (_KITNIYOT, 'on' if kitniyot else 'off'))
        if kitchen_region is not None:
            conn.execute('INSERT INTO setting (key, value) VALUES (?, ?)', (_KITCHEN_REGION, kitchen_region))
