"""Which recipe or import a stored file belongs to, for saying what is wrong when the file is gone."""

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

# How many files a message names; the log names every one.
_NAMED = 3

# Each place a stored path is kept: what the file is, whose, and that one's title. In this order for a path in several.
_USES = (
    ('the photo of recipe', 'SELECT id, title FROM recipe WHERE photo = ?'),
    (
        'a step photo of recipe',
        'SELECT recipe.id, recipe.title FROM step_photo JOIN step ON step.id = step_photo.step_id '
        'JOIN recipe ON recipe.id = step.recipe_id WHERE step_photo.path = ?',
    ),
    (
        'the photo of variant',
        "SELECT variant.id, recipe.title || ': ' || variant.name FROM variant "
        'JOIN recipe ON recipe.id = variant.base_recipe_id WHERE variant.photo = ?',
    ),
    (
        'the original of import',  # the title of the recipe it was saved as, if it was
        'SELECT import_job.id, recipe.title FROM import_job LEFT JOIN recipe ON recipe.id = import_job.recipe_id '
        'WHERE original_path = ? ORDER BY recipe.title IS NULL',
    ),
    ('a photo of import', 'SELECT id, NULL FROM import_job WHERE ? IN (photo, suggested_photo)'),
    ('a step photo of import', 'SELECT import_job_id, NULL FROM import_step_photo WHERE path = ?'),
)


@dataclass(frozen=True)
class MissingFile:
    """A stored file that is gone, and what uses it. `title` is the cook's text: for a message, not for the log."""

    path: str
    what: str
    id: str
    title: str | None

    def __str__(self) -> str:
        return f'{self.path}, {self.what} ' + (f'"{self.title}" ({self.id})' if self.title is not None else self.id)


def used_by(conn: sqlite3.Connection, path: str) -> MissingFile:
    """What the stored file `path` is, and which recipe, variant or import has it."""
    for what, query in _USES:
        try:
            row = conn.execute(query, (path,)).fetchone()
        except sqlite3.OperationalError:
            # An update backs up a database still without the newest tables.
            continue
        if row is not None:
            return MissingFile(path, what, row[0], row[1])
    return MissingFile(path, 'used by', 'a recipe or import', None)


def name_files(files: Iterable[MissingFile], *, limit: int | None = _NAMED) -> str:
    """The files with what uses them, for a message to the cook: the first `limit` by name, or every one if None."""
    files = list(files)
    if limit is None or len(files) <= limit:
        return '; '.join(str(file) for file in files)
    return '; '.join(str(file) for file in files[:limit]) + f'; and {len(files) - limit} more'
