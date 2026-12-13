"""Normalised quantities of ingredient lines: computed on save, and kept current when an ingredient changes.

Its own module so both the recipe repository (saving lines) and the catalogue repository (changing
an ingredient's weights or default size) can use it without importing each other.
"""

import sqlite3

from recipeasy import db
from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.recipe import IngredientLine, normalise_line


def normalised_columns(line: IngredientLine, ingredient: Ingredient | None) -> tuple[float | None, str | None]:
    """The line's `normalised_quantity` and `normalised_unit` columns; both None when unknown."""
    normalised = normalise_line(line, ingredient)
    return (normalised.amount, normalised.unit.name) if normalised is not None else (None, None)


def renormalise_lines(conn: sqlite3.Connection, ingredient: Ingredient) -> None:
    """Recompute the normalised quantity of every line using `ingredient`, as it is now stored.

    A weight that was deleted turns a line's grams into unknown (rule 7), never leaves the old value.
    """
    with db.transaction(conn):  # a savepoint when called inside the ingredient's own update
        rows = conn.execute(
            'SELECT id, quantity, unit, item_size FROM ingredient_line WHERE ingredient_id = ?', (ingredient.id,)
        ).fetchall()
        for row in rows:
            line = IngredientLine(
                id=row['id'],
                position=0,
                quantity=row['quantity'],
                unit=row['unit'],
                item_size=row['item_size'],
                ingredient_id=ingredient.id,
            )
            conn.execute(
                'UPDATE ingredient_line SET normalised_quantity = ?, normalised_unit = ? WHERE id = ?',
                (*normalised_columns(line, ingredient), row['id']),
            )
