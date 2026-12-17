"""Normalised quantities of ingredient lines: computed on save, and kept current when an ingredient changes.

Its own module so both the recipe repository (saving lines) and the catalogue repository (changing
an ingredient's weights or default size) can use it without importing each other.
"""

import sqlite3

from recipeasy import db
from recipeasy.domain.catalogue import Ingredient, Region
from recipeasy.domain.recipe import IngredientLine, normalised_amount


def normalised_columns(
    line: IngredientLine, ingredient: Ingredient | None, region: Region | None
) -> tuple[float | None, str | None]:
    """The line's normalised quantity and unit columns, weighed in its recipe's `region`; both None when unknown.

    An amount too large for a float (1e308 lb in grams) is unknown too, never stored as infinity.
    Saving a recipe refuses such a line; this keeps an ingredient's new weight from storing one.
    """
    return normalised_amount(line, ingredient, region=region)


def renormalise_lines(conn: sqlite3.Connection, ingredient: Ingredient) -> None:
    """Recompute the normalised quantity of every line using `ingredient`, as it is now stored.

    Each line is weighed in its own recipe's region. A weight that was deleted turns a line's grams into
    unknown (rule 7), never leaves the old value.
    """
    with db.transaction(conn):  # a savepoint when called inside the ingredient's own update
        rows = conn.execute(
            'SELECT l.id, l.quantity, l.unit, l.item_size, r.region FROM ingredient_line l '
            'JOIN recipe r ON r.id = l.recipe_id WHERE l.ingredient_id = ?',
            (ingredient.id,),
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
                (*normalised_columns(line, ingredient, row['region']), row['id']),
            )
