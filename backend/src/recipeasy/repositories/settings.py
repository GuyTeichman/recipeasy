"""App-wide settings (the `setting` table, one row per key): kitniyot (#35), kitchen region (#67), shelves (#285),
whether a model reading an import translates it into English (#294), and which model that is (#442)."""

import sqlite3
from collections.abc import Mapping

from recipeasy import db
from recipeasy.domain import shelves
from recipeasy.domain.catalogue import REGIONS, Region, is_region
from recipeasy.domain.extractor import Provider
from recipeasy.domain.shelves import ShelfLayout

# A cycle, as with `catalogue`: `resolved` reads the setting, and changing it rebuilds `resolved`. Both use
# the other's functions only at call time, so either may be imported first.
from recipeasy.repositories import library_writes

__all__ = [
    'kitchen_region',
    'kitniyot',
    'local_models',
    'reader',
    'restore_settings',
    'set_kitchen_region',
    'set_kitniyot',
    'set_readers',
    'set_shelf_layout',
    'set_translate_imports',
    'shelf_layout',
    'translate_imports',
]

_KITNIYOT = 'kitniyot'
_KITCHEN_REGION = 'kitchen_region'
_SHELVES = 'shelves'
_TRANSLATE_IMPORTS = 'translate_imports'
# About this server, not the library: an export leaves them out, and an import leaves them alone (#442).
_READER = 'reader'
_LOCAL_IMAGE_MODEL = 'local_image_model'
_LOCAL_TEXT_MODEL = 'local_text_model'


def kitniyot(conn: sqlite3.Connection) -> bool:
    """Whether Kosher for Passover also excludes kitniyot. On unless stored 'off'.

    On is the default (the Ashkenazi custom), and also what a missing or unreadable value reads as:
    it is the stricter reading, so it can only make Kosher for Passover fail, never pass.
    """
    row = conn.execute('SELECT value FROM setting WHERE key = ?', (_KITNIYOT,)).fetchone()
    return row is None or row[0] != 'off'


def set_kitniyot(conn: sqlite3.Connection, on: bool) -> None:
    """Store the kitniyot setting and rebuild every resolved recipe with it, in one library write."""
    with library_writes.library_write(conn) as write:
        write.everything()  # every row's Kosher for Passover reads it
        conn.execute(
            'INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value',
            (_KITNIYOT, 'on' if on else 'off'),
        )


def kitchen_region(conn: sqlite3.Connection) -> Region | None:
    """The region of the eggs the cook buys, which the views translate counts into; None when unset.

    A stored value that is no known region reads as unset: it then translates nothing, which can only
    leave a line as entered, never show a count the app cannot stand behind (rule 7).
    """
    row = conn.execute('SELECT value FROM setting WHERE key = ?', (_KITCHEN_REGION,)).fetchone()
    return row[0] if row is not None and is_region(row[0]) else None


def set_kitchen_region(conn: sqlite3.Connection, region: Region | None) -> None:
    """Store the kitchen region, or clear it with None. Display only: nothing stored is recomputed."""
    if region is not None and not is_region(region):
        raise ValueError(f'unknown region {region!r}: use one of {sorted(REGIONS)}, or None')
    with db.transaction(conn):
        if region is None:
            conn.execute('DELETE FROM setting WHERE key = ?', (_KITCHEN_REGION,))
        else:
            conn.execute(
                'INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value',
                (_KITCHEN_REGION, region),
            )


def translate_imports(conn: sqlite3.Connection) -> bool:
    """Whether a model reading an import translates it into English (#294). On unless stored 'off'.

    On is the default, and also what a missing or unreadable value reads as: either way the cook reviews every
    draft beside its original, and a translated one says what it was translated from.
    """
    row = conn.execute('SELECT value FROM setting WHERE key = ?', (_TRANSLATE_IMPORTS,)).fetchone()
    return row is None or row[0] != 'off'


def set_translate_imports(conn: sqlite3.Connection, on: bool) -> None:
    """Store the translation setting, on (the default) as no row. Only later readings change; no draft does."""
    with db.transaction(conn):
        _store_translate_imports(conn, on)


def _store_translate_imports(conn: sqlite3.Connection, on: bool) -> None:
    if on:
        conn.execute('DELETE FROM setting WHERE key = ?', (_TRANSLATE_IMPORTS,))
    else:
        conn.execute(
            'INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value',
            (_TRANSLATE_IMPORTS, 'off'),
        )


def reader(conn: sqlite3.Connection) -> Provider | None:
    """The reader chosen as the default (#442); None while the server's own holds, or for an unreadable value."""
    row = conn.execute('SELECT value FROM setting WHERE key = ?', (_READER,)).fetchone()
    return row[0] if row is not None and row[0] in ('anthropic', 'ollama') else None


def local_models(conn: sqlite3.Connection) -> tuple[str | None, str | None]:
    """The models on this PC chosen to read pictures and text (#442), each None while the server's own holds."""
    rows = dict(
        conn.execute('SELECT key, value FROM setting WHERE key IN (?, ?)', (_LOCAL_IMAGE_MODEL, _LOCAL_TEXT_MODEL))
    )
    return rows.get(_LOCAL_IMAGE_MODEL) or None, rows.get(_LOCAL_TEXT_MODEL) or None


def set_readers(conn: sqlite3.Connection, changes: Mapping[str, str | None]) -> None:
    """Store those of `reader`, `image_model` and `text_model` that `changes` has; None is the server's own again."""
    keys = {'reader': _READER, 'image_model': _LOCAL_IMAGE_MODEL, 'text_model': _LOCAL_TEXT_MODEL}
    with db.transaction(conn):
        for name, value in changes.items():
            key = keys[name]
            conn.execute('DELETE FROM setting WHERE key = ?', (key,))
            if value is not None:
                conn.execute('INSERT INTO setting (key, value) VALUES (?, ?)', (key, value))


def _tag_ids(conn: sqlite3.Connection) -> set[str]:
    return {tag_id for (tag_id,) in conn.execute('SELECT id FROM tag')}


def shelf_layout(conn: sqlite3.Connection) -> ShelfLayout:
    """The Recipes page's shelf layout, without the shelves of tags since deleted; empty when unset or unreadable."""
    row = conn.execute('SELECT value FROM setting WHERE key = ?', (_SHELVES,)).fetchone()
    stored = shelves.decode(row[0]) if row is not None else None
    return ShelfLayout() if stored is None else stored.known(_tag_ids(conn))


def set_shelf_layout(conn: sqlite3.Connection, layout: ShelfLayout) -> ShelfLayout:
    """Store the shelf layout, leaving out ids that name no tag; an empty one unsets it. Returns what is stored.

    InvalidFieldError at an entry that is no shelf id, or repeats one.
    """
    shelves.check_layout(layout)
    with db.transaction(conn):
        kept = layout.known(_tag_ids(conn))
        _store_shelves(conn, kept)
    return kept


def _store_shelves(conn: sqlite3.Connection, layout: ShelfLayout) -> None:
    if layout.is_empty:
        conn.execute('DELETE FROM setting WHERE key = ?', (_SHELVES,))
    else:
        conn.execute(
            'INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value',
            (_SHELVES, shelves.encode(layout)),
        )


def restore_settings(
    conn: sqlite3.Connection,
    *,
    kitniyot: bool,
    kitchen_region: Region | None,
    shelf_layout: ShelfLayout | None = None,
    translate_imports: bool = True,
) -> None:
    """Store every setting from an export (#49), as one library write: every row is rebuilt at the end of the outermost.

    The shelf layout names the export's tags, which the caller checked, so it is stored as given.
    """
    if kitchen_region is not None and not is_region(kitchen_region):
        raise ValueError(f'unknown region {kitchen_region!r}: use one of {sorted(REGIONS)}, or None')
    if shelf_layout is not None:
        shelves.check_layout(shelf_layout)
    with library_writes.library_write(conn) as write:
        write.everything()  # the kitniyot setting may change
        conn.execute(
            'DELETE FROM setting WHERE key IN (?, ?, ?, ?)', (_KITNIYOT, _KITCHEN_REGION, _SHELVES, _TRANSLATE_IMPORTS)
        )
        conn.execute('INSERT INTO setting (key, value) VALUES (?, ?)', (_KITNIYOT, 'on' if kitniyot else 'off'))
        if kitchen_region is not None:
            conn.execute('INSERT INTO setting (key, value) VALUES (?, ?)', (_KITCHEN_REGION, kitchen_region))
        if shelf_layout is not None:
            _store_shelves(conn, shelf_layout)
        _store_translate_imports(conn, translate_imports)
