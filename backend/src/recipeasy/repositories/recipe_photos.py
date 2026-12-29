"""A recipe's photo and its steps' photos, as stored paths; the files themselves are `recipeasy.photos`' work.

A step's photos are written only here, and belong to the step: a save keeps them with the step's id, and a step
deleted takes its photos with it.
"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, cast

from recipeasy import db
from recipeasy.domain.errors import InvalidFieldError, LimitReachedError, NotFoundError
from recipeasy.domain.names import name_key
from recipeasy.domain.recipe import MAX_STEP_PHOTOS, StepPhoto
from recipeasy.repositories import recipes


def get_photo(conn: sqlite3.Connection, recipe_id: str) -> str | None:
    """Return the recipe's stored photo path, or None if it has none; NotFoundError if there is no recipe."""
    row = conn.execute('SELECT photo FROM recipe WHERE id = ?', (recipe_id,)).fetchone()
    if row is None:
        raise NotFoundError(f'no recipe with id {recipe_id}')
    return row['photo']


def photo_paths(conn: sqlite3.Connection) -> set[str]:
    """Every stored photo path a recipe, step, variant or import in review (its own, suggested, or for its
    steps) refers to: what the start-up sweep keeps, a backup copies."""
    # Leave a table out and the sweep deletes its live photos at the next start (#176 added variants, #220 imports,
    # #310 their steps).
    # An update backs up with the new code before the new schema is there: a table not made yet holds no photos.
    step_photos = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'import_step_photo'")
    rows = conn.execute(
        'SELECT photo FROM recipe WHERE photo IS NOT NULL UNION SELECT path FROM step_photo '
        'UNION SELECT photo FROM variant WHERE photo IS NOT NULL '
        'UNION SELECT photo FROM import_job WHERE photo IS NOT NULL '
        'UNION SELECT suggested_photo FROM import_job WHERE suggested_photo IS NOT NULL '
        + ('UNION SELECT path FROM import_step_photo' if step_photos.fetchone() else '')
    )
    return {row[0] for row in rows}


@dataclass(frozen=True)
class LibraryPhoto:
    """A photo of the library a cook may want offline: a recipe's, a variant's own, or a step's (#412)."""

    kind: Literal['dish', 'step']
    recipe_id: str  # the variant's base for a variant's photo
    recipe_updated_at: str
    path: str
    variant_id: str | None = None
    step_id: str | None = None
    photo_id: str | None = None


def library_photos(conn: sqlite3.Connection) -> list[LibraryPhoto]:
    """Every recipe, variant and step photo (never an import's), the recipe changed last first (a change to one of its
    variants counts); within a recipe its own photo, its variants' photos, then its steps' photos in step and photo
    order. `recipe_updated_at` is that time: the later of the recipe's and its variants' `updated_at`."""
    # A variant's photo stamps only the variant's row, so the recipe's own time alone would leave it far down the list.
    rows = conn.execute(
        'WITH changed AS (SELECT r.id, max(r.updated_at, coalesce(max(v.updated_at), r.updated_at)) AS at '
        'FROM recipe r LEFT JOIN variant v ON v.base_recipe_id = r.id GROUP BY r.id) '
        "SELECT 'dish' AS kind, r.id AS recipe_id, c.at AS updated_at, r.photo AS path, NULL AS variant_id, "
        "NULL AS step_id, NULL AS photo_id, 0 AS part, '' AS variant_order, 0 AS step_position, 0 AS photo_position "
        'FROM recipe r JOIN changed c ON c.id = r.id WHERE r.photo IS NOT NULL '
        "UNION ALL SELECT 'dish', v.base_recipe_id, c.at, v.photo, v.id, NULL, NULL, 1, v.created_at || v.id, 0, 0 "
        'FROM variant v JOIN changed c ON c.id = v.base_recipe_id WHERE v.photo IS NOT NULL '
        "UNION ALL SELECT 'step', s.recipe_id, c.at, p.path, NULL, s.id, p.id, 2, '', s.position, p.position "
        'FROM step_photo p JOIN step s ON s.id = p.step_id JOIN changed c ON c.id = s.recipe_id '
        'ORDER BY updated_at DESC, recipe_id, part, variant_order, step_position, photo_position'
    )
    return [
        LibraryPhoto(
            kind=row['kind'],
            recipe_id=row['recipe_id'],
            recipe_updated_at=row['updated_at'],
            path=row['path'],
            variant_id=row['variant_id'],
            step_id=row['step_id'],
            photo_id=row['photo_id'],
        )
        for row in rows
    ]


def set_photo(
    conn: sqlite3.Connection, recipe_id: str, photo: str | None, *, expected_revision: int | None = None
) -> str | None:
    """Point the recipe at a stored photo path, or at none; return the path it had before.

    Committed when this returns (unless called inside an enclosing transaction), so the caller can then
    delete the old file knowing the database no longer refers to it. Refused as `check_revision` says.
    """
    with db.transaction(conn):
        previous = get_photo(conn, recipe_id)
        recipes.check_revision(conn, recipe_id, expected_revision)
        if previous != photo:
            conn.execute(f'UPDATE recipe SET photo = ?, {recipes.STAMP} WHERE id = ?', (photo, recipe_id))
        return previous


# ---- step photos ----

_KEEP = object()  # update_step_photo: leave the caption as it is


def check_step_photo_room(conn: sqlite3.Connection, recipe_id: str, step_id: str) -> None:
    """Refuse with NotFoundError if the recipe has no such step, LimitReachedError if it has MAX_STEP_PHOTOS."""
    _check_room(conn, recipe_id, step_id)


def add_step_photo(
    conn: sqlite3.Connection, recipe_id: str, step_id: str, photo: StepPhoto, *, expected_revision: int | None = None
) -> None:
    """Store a photo after the step's others; a blank caption is stored as none.

    Committed when this returns (unless called inside an enclosing transaction). Refused as
    `check_step_photo_room` and `check_revision` refuse, checked again here inside the write lock.
    """
    with db.transaction(conn):
        count = _check_room(conn, recipe_id, step_id)
        recipes.check_revision(conn, recipe_id, expected_revision)
        conn.execute(
            'INSERT INTO step_photo (id, step_id, position, path, caption) VALUES (?, ?, ?, ?, ?)',
            (photo.id, step_id, count, photo.path, stored_caption(photo.caption)),
        )
        _touch(conn, recipe_id)


def give_step_photos(conn: sqlite3.Connection, step_id: str, photos: Sequence[StepPhoto]) -> None:
    """Give a step just created, inside the transaction creating it, its photos in order (#310). The recipe's revision
    stays the first: it is made with them."""
    conn.executemany(
        'INSERT INTO step_photo (id, step_id, position, path, caption) VALUES (?, ?, ?, ?, ?)',
        [(photo.id, step_id, i, photo.path, stored_caption(photo.caption)) for i, photo in enumerate(photos)],
    )


def get_step_photo(conn: sqlite3.Connection, recipe_id: str, step_id: str, photo_id: str) -> StepPhoto:
    """Return the photo of this recipe's step with this id, or raise NotFoundError."""
    row = conn.execute(
        'SELECT p.id, p.path, p.caption FROM step_photo p JOIN step s ON s.id = p.step_id '
        'WHERE p.id = ? AND p.step_id = ? AND s.recipe_id = ?',
        (photo_id, step_id, recipe_id),
    ).fetchone()
    if row is None:
        raise NotFoundError(f'step {step_id} of recipe {recipe_id} has no photo {photo_id}')
    return StepPhoto(row['id'], row['path'], row['caption'])


def update_step_photo(
    conn: sqlite3.Connection,
    recipe_id: str,
    step_id: str,
    photo_id: str,
    *,
    caption: str | None | object = _KEEP,
    position: int | None = None,
    expected_revision: int | None = None,
) -> None:
    """Change a photo's caption (None or blank clears it) and/or move it to `position`, shifting the others."""
    with db.transaction(conn):
        get_step_photo(conn, recipe_id, step_id, photo_id)
        recipes.check_revision(conn, recipe_id, expected_revision)
        if caption is not _KEEP:
            # Anything but the sentinel is the caption itself.
            text = cast(str | None, caption)
            conn.execute('UPDATE step_photo SET caption = ? WHERE id = ?', (stored_caption(text), photo_id))
        if position is not None:
            order = [row[0] for row in conn.execute(_PHOTO_ORDER, (step_id,))]
            if not 0 <= position < len(order):
                raise InvalidFieldError(('position',), f'position must be 0 to {len(order) - 1}, not {position}')
            order.remove(photo_id)
            order.insert(position, photo_id)
            _renumber(conn, step_id, order)
        if caption is not _KEEP or position is not None:  # asked to change nothing, it writes nothing
            _touch(conn, recipe_id)


def delete_step_photo(
    conn: sqlite3.Connection, recipe_id: str, step_id: str, photo_id: str, *, expected_revision: int | None = None
) -> str:
    """Delete a photo, closing the gap it leaves; return its stored path for the caller to delete once committed."""
    with db.transaction(conn):
        photo = get_step_photo(conn, recipe_id, step_id, photo_id)
        recipes.check_revision(conn, recipe_id, expected_revision)
        conn.execute('DELETE FROM step_photo WHERE id = ?', (photo_id,))
        _renumber(conn, step_id, [row[0] for row in conn.execute(_PHOTO_ORDER, (step_id,))])
        _touch(conn, recipe_id)
        return photo.path


_PHOTO_ORDER = 'SELECT id FROM step_photo WHERE step_id = ? ORDER BY position'


def _check_room(conn: sqlite3.Connection, recipe_id: str, step_id: str) -> int:
    """The number of photos the step has; refused as `check_step_photo_room` says."""
    if conn.execute('SELECT 1 FROM step WHERE id = ? AND recipe_id = ?', (step_id, recipe_id)).fetchone() is None:
        raise NotFoundError(f'recipe {recipe_id} has no step {step_id}')
    count = conn.execute('SELECT count(*) FROM step_photo WHERE step_id = ?', (step_id,)).fetchone()[0]
    if count >= MAX_STEP_PHOTOS:
        raise LimitReachedError(f'a step has at most {MAX_STEP_PHOTOS} photos; remove one first')
    return count


def _renumber(conn: sqlite3.Connection, step_id: str, order: list[str]) -> None:
    """Give the step's photos positions 0, 1, 2, … in `order`."""
    # Park every position below zero first, so UNIQUE (step_id, position) cannot trip half-way through.
    conn.execute('UPDATE step_photo SET position = -1 - position WHERE step_id = ?', (step_id,))
    conn.executemany('UPDATE step_photo SET position = ? WHERE id = ?', [(i, pid) for i, pid in enumerate(order)])


def stored_caption(caption: str | None) -> str | None:
    """A caption as stored: None when there is none or it is blank (the name key drops invisible characters too)."""
    return caption if caption is not None and name_key(caption) else None


def _touch(conn: sqlite3.Connection, recipe_id: str) -> None:
    conn.execute(f'UPDATE recipe SET {recipes.STAMP} WHERE id = ?', (recipe_id,))
