"""Whether the stored resolved rows are what a full rebuild would make of the library now (#366).

`stored_rows` reads every resolved row with what hangs on it, keyed by (recipe id, variant id) and without the row's
own id, which a rebuild renumbers. `assert_fresh` compares them with a full rebuild, and checks the full-text index
against the rows it indexes.
"""

import sqlite3
from typing import Any

from recipeasy import db
from recipeasy.repositories import resolved

RowKey = tuple[str, str | None]


def stored_rows(conn: sqlite3.Connection) -> dict[RowKey, dict[str, Any]]:
    """Every resolved row's columns, ingredients, tags, derived tags and checks, by (recipe id, variant id)."""
    found: dict[RowKey, dict[str, Any]] = {}
    with db.read_snapshot(conn):
        for row in conn.execute('SELECT * FROM resolved_recipe'):
            columns = {key: row[key] for key in row.keys() if key != 'id'}
            columns['ingredients'] = sorted(
                tuple(r)
                for r in conn.execute(
                    'SELECT ingredient_id, optional FROM resolved_ingredient WHERE resolved_id = ?', (row['id'],)
                )
            )
            columns['tags'] = sorted(
                r[0] for r in conn.execute('SELECT tag_id FROM resolved_tag WHERE resolved_id = ?', (row['id'],))
            )
            columns['derived'] = sorted(
                tuple(r)
                for r in conn.execute(
                    'SELECT tag, value, optional_only FROM resolved_derived_tag WHERE resolved_id = ?', (row['id'],)
                )
            )
            columns['checks'] = sorted(  # the check lists of depends flags (#234)
                tuple(r)
                for r in conn.execute(
                    'SELECT tag, ingredient_id, position, flags FROM resolved_derived_tag_check WHERE resolved_id = ?',
                    (row['id'],),
                )
            )
            key = (row['recipe_id'], row['variant_id'])
            assert key not in found, f'two resolved rows for {key}'
            found[key] = columns
    return found


def assert_fresh(conn: sqlite3.Connection) -> None:
    """Fail unless the stored rows equal a full rebuild's and the full-text index matches them; leaves them rebuilt."""
    before = stored_rows(conn)
    with db.transaction(conn):
        # 'integrity-check' raises if the index does not hold exactly the words of the rows it indexes.
        conn.execute("INSERT INTO resolved_fts (resolved_fts, rank) VALUES ('integrity-check', 1)")
        resolved.rebuild_all(conn)
    after = stored_rows(conn)
    stale = {
        key: (before.get(key), after.get(key))
        for key in before.keys() | after.keys()
        if before.get(key) != after.get(key)
    }
    assert not stale, f'stored resolved rows differ from a full rebuild: {stale}'
