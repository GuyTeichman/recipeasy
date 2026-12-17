"""Full-text search over the resolved recipes (#36).

Reads only the resolved rows (`repositories.resolved`) and their FTS5 index `resolved_fts`, which
triggers keep in step with every row written, so a search always sees the last save. What the cook
types becomes a query of quoted prefix words (`domain.search.match_expression`); raw input never
reaches FTS5's syntax, so no input can raise a syntax error.

Hits are ranked by bm25 with the columns weighted (`domain.search.COLUMN_WEIGHTS`), towards the
title, then tags, ingredients, notes and steps: a weighting, not a strict order. Ties, and every row when
nothing searchable was typed, go by title (normalised), each base before its variants, variants by name.
"""

import json
import sqlite3
from dataclasses import dataclass

from recipeasy import db
from recipeasy.domain.catalogue import Tag
from recipeasy.domain.derived_tags import DerivedTags
from recipeasy.domain.resolved import Problem
from recipeasy.domain.search import COLUMN_WEIGHTS, match_expression, normalise
from recipeasy.repositories.resolved import stored_derived_tags

__all__ = ['SearchHit', 'rebuild_index', 'search']


@dataclass(frozen=True, kw_only=True)
class SearchHit:
    """One resolved recipe a search found: a base (`variant_id` None) or a named variant."""

    recipe_id: str
    variant_id: str | None
    title: str
    variant_name: str | None
    work_time_s: int | None
    total_time_s: int | None
    complexity: int | None
    problem: Problem | None
    tags: tuple[Tag, ...]  # its final manual tags, by name key
    derived: DerivedTags | None  # None when hidden: never the base's


def search(conn: sqlite3.Connection, query: str) -> list[SearchHit]:
    """The resolved recipes matching every word of `query` as a prefix, best first; every one when it has no word."""
    expression = match_expression(query)
    with db.read_snapshot(conn):
        if expression is None:
            rows = conn.execute('SELECT *, 0.0 AS score FROM resolved_recipe').fetchall()
        else:
            rows = conn.execute(
                f'SELECT r.*, bm25(resolved_fts, {", ".join("?" * len(COLUMN_WEIGHTS))}) AS score '
                'FROM resolved_fts JOIN resolved_recipe r ON r.id = resolved_fts.rowid WHERE resolved_fts MATCH ?',
                (*COLUMN_WEIGHTS, expression),
            ).fetchall()
        ids = json.dumps([row['id'] for row in rows])
        tags: dict[int, list[Tag]] = {}
        for found in conn.execute(
            'SELECT rt.resolved_id, t.id, t.name, t.kind FROM resolved_tag rt JOIN tag t ON t.id = rt.tag_id '
            'WHERE rt.resolved_id IN (SELECT value FROM json_each(?)) ORDER BY t.name_key, t.id',
            (ids,),
        ):
            tags.setdefault(found['resolved_id'], []).append(Tag(found['id'], found['name'], found['kind']))
        derived_rows: dict[int, list[sqlite3.Row]] = {}
        for found in conn.execute(
            'SELECT resolved_id, tag, value, optional_only FROM resolved_derived_tag '
            'WHERE resolved_id IN (SELECT value FROM json_each(?))',
            (ids,),
        ):
            derived_rows.setdefault(found['resolved_id'], []).append(found)
    # bm25 is lower for a better match; ties (and an unranked listing) fall back to the title order.
    rows.sort(
        key=lambda row: (
            row['score'],
            normalise(row['title']),
            row['variant_id'] is not None,
            normalise(row['variant_name'] or ''),
            row['recipe_id'],
            row['variant_id'] or '',
        )
    )
    return [
        SearchHit(
            recipe_id=row['recipe_id'],
            variant_id=row['variant_id'],
            title=row['title'],
            variant_name=row['variant_name'],
            work_time_s=row['work_time_s'],
            total_time_s=row['total_time_s'],
            complexity=row['complexity'],
            problem=row['problem'],
            tags=tuple(tags.get(row['id'], ())),
            # The kosher label is stored exactly when derived tags show; none means hidden.
            derived=None
            if row['kosher_label'] is None
            else stored_derived_tags(row['kosher_label'], derived_rows.get(row['id'], ())),
        )
        for row in rows
    ]


def rebuild_index(conn: sqlite3.Connection) -> None:
    """Rebuild the full-text index from the resolved rows (maintenance: the triggers keep it current)."""
    with db.transaction(conn):
        conn.execute("INSERT INTO resolved_fts (resolved_fts) VALUES ('rebuild')")
