"""Full-text search over the resolved recipes (#36), with filters (#37).

Reads only the resolved rows (`repositories.resolved`) and their FTS5 index `resolved_fts`, which
triggers keep in step with every row written, so a search always sees the last save. What the cook
types becomes a query of quoted prefix words (`domain.search.match_expression`); raw input never
reaches FTS5's syntax, so no input can raise a syntax error.

Hits are ranked by bm25 with the columns weighted (`domain.search.COLUMN_WEIGHTS`), towards the
title, then tags, ingredients, notes and steps: a weighting, not a strict order. Ties, and every row when
nothing searchable was typed, go by title (normalised), each base before its variants, variants by name.

Filters (``Filters``) narrow the hits, with or without words. Every value is a bound parameter (lists
travel as JSON through ``json_each``), so nothing a client sends becomes SQL text:

- Manual tags: every included tag, none of the excluded ones, by the row's final tag set. A type tag takes in every
  tag below it in the type tag hierarchy (#272), walked when searching (`tag_parent`), so a link change needs no
  rebuild: Frostings finds a recipe tagged Swiss meringue buttercream, and excluding Frostings drops it.
- Derived tags: each must read *yes*. Unknown and no (optional only included) never match, and a row
  whose derived tags are hidden stores none, so it never matches (AGENTS.md rule 7).
- Ingredients and categories: through every sub-recipe, optional lines included, so a recipe that only
  offers hazelnuts as optional is found by "hazelnuts" and dropped by "without hazelnuts". A category
  takes in every category under it, walked when searching, so moving a category needs no rebuild. An
  exclusion claims something is absent, so it never matches a row whose contents are uncertain: one
  whose derived tags are hidden (a patch in its tree needs review), or one whose contents are incomplete
  (a recipe in its tree has no lines, even under an optional line: its contents are unknown, not none).
- Limits: work time, total time and complexity at most the value given; a row without the value never
  matches.
- A row that could not be resolved holds only its names, so it matches no filter at all.
"""

import json
import sqlite3
from dataclasses import dataclass

from recipeasy import db
from recipeasy.domain.catalogue import Tag
from recipeasy.domain.derived_tags import TAG_KEYS, DerivedTags
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.resolved import Problem
from recipeasy.domain.search import COLUMN_WEIGHTS, match_expression, matched_alias, normalise, terms
from recipeasy.domain.spelling import suggestions
from recipeasy.repositories.recipes import aliases_of
from recipeasy.repositories.resolved import stored_checks, stored_derived_tags

__all__ = ['Filters', 'SearchHit', 'rebuild_index', 'search', 'suggestion']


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
    matched_alias: str | None = None  # the base's alias it was found by, when its names do not hold a word (#268)


@dataclass(frozen=True, kw_only=True)
class Filters:
    """What a hit must satisfy besides the words; ids are stable ids, derived tags `TAG_KEYS`. Empty: no filter."""

    tags: tuple[str, ...] = ()
    exclude_tags: tuple[str, ...] = ()
    derived: tuple[str, ...] = ()
    ingredients: tuple[str, ...] = ()
    exclude_ingredients: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    exclude_categories: tuple[str, ...] = ()
    max_work_time_s: int | None = None
    max_total_time_s: int | None = None
    max_complexity: int | None = None


# Each filter's condition on the resolved row `r`. Every `?` in one takes the same value: a JSON array of ids or
# keys, or a limit. Fixed text only; the values are bound.
_ALL_OF = (
    'NOT EXISTS (SELECT 1 FROM json_each(?) j '
    'WHERE j.value NOT IN (SELECT {column} FROM {table} WHERE resolved_id = r.id))'
)
_NONE_OF = (
    'NOT EXISTS (SELECT 1 FROM {table} WHERE resolved_id = r.id AND {column} IN (SELECT value FROM json_each(?)))'
)
# Every ingredient of the row in a category under (or at) the root, for each root.
_IN_CATEGORY = (
    'SELECT ri.resolved_id, c.root FROM resolved_ingredient ri JOIN ingredient i ON i.id = ri.ingredient_id '
    'JOIN ({tree}) c ON c.id = i.category_id'
)
# A category and every category below it, as (root, id). UNION, not UNION ALL: it stops even on a cycle.
_CATEGORY_TREE = (
    'WITH RECURSIVE sub(root, id) AS (SELECT value, value FROM json_each(?) '
    'UNION SELECT sub.root, ic.id FROM ingredient_category ic JOIN sub ON ic.parent_id = sub.id) SELECT * FROM sub'
)
# An exclusion claims something is absent, so it needs the row's contents known: derived tags showing (no patch in
# its tree needs review) and its contents complete (every recipe in its tree has a line, #132). A complete row
# always holds an ingredient: the leaves of a finite tree whose recipes all have lines are ingredient lines.
_CONTENTS_KNOWN = 'r.derived_tags_hidden = 0 AND r.contents_complete = 1 AND '
# A tag and every tag below it in the type tag hierarchy, as (root, id). UNION, not UNION ALL: it stops even on a
# cycle the save rules should never let in.
_TAG_TREE = (
    'WITH RECURSIVE sub(root, id) AS (SELECT value, value FROM json_each(?) '
    'UNION SELECT sub.root, tp.tag_id FROM tag_parent tp JOIN sub ON tp.parent_id = sub.id) SELECT * FROM sub'
)
_CONDITIONS = {
    'tags': 'NOT EXISTS (SELECT 1 FROM json_each(?) j WHERE j.value NOT IN (SELECT t.root FROM ('
    + _TAG_TREE
    + ') t JOIN resolved_tag rt ON rt.tag_id = t.id WHERE rt.resolved_id = r.id))',
    'exclude_tags': 'NOT EXISTS (SELECT 1 FROM resolved_tag rt JOIN ('
    + _TAG_TREE
    + ') t ON t.id = rt.tag_id WHERE rt.resolved_id = r.id)',
    'derived': 'r.derived_tags_hidden = 0 AND NOT EXISTS (SELECT 1 FROM json_each(?) j WHERE j.value NOT IN '
    "(SELECT tag FROM resolved_derived_tag WHERE resolved_id = r.id AND value = 'yes'))",
    'ingredients': _ALL_OF.format(column='ingredient_id', table='resolved_ingredient'),
    'exclude_ingredients': _CONTENTS_KNOWN + _NONE_OF.format(column='ingredient_id', table='resolved_ingredient'),
    'categories': 'NOT EXISTS (SELECT 1 FROM json_each(?) j WHERE j.value NOT IN (SELECT root FROM ('
    + _IN_CATEGORY.format(tree=_CATEGORY_TREE)
    + ') WHERE resolved_id = r.id))',
    'exclude_categories': _CONTENTS_KNOWN
    + 'NOT EXISTS (SELECT 1 FROM ('
    + _IN_CATEGORY.format(tree=_CATEGORY_TREE)
    + ') WHERE resolved_id = r.id)',
    'max_work_time_s': 'r.work_time_s <= ?',
    'max_total_time_s': 'r.total_time_s <= ?',
    'max_complexity': 'r.complexity <= ?',
}
# The table each id filter's ids must name, checked first so a mistyped or deleted id is refused, not silently empty.
_ID_TABLES = {
    'tags': 'tag',
    'exclude_tags': 'tag',
    'ingredients': 'ingredient',
    'exclude_ingredients': 'ingredient',
    'categories': 'ingredient_category',
    'exclude_categories': 'ingredient_category',
}


def search(conn: sqlite3.Connection, query: str, filters: Filters = Filters()) -> list[SearchHit]:
    """The resolved recipes matching every word of `query` as a prefix and `filters`, best first.

    With no word, every row that passes the filters. Raises InvalidFieldError (at the filter's name and the
    value's index) for an id naming no tag, ingredient or category, or an unknown derived tag.
    """
    expression = match_expression(query)
    with db.read_snapshot(conn):
        _check(conn, filters)
        where, params = _where(filters)
        if expression is None:
            rows = conn.execute(f'SELECT r.*, 0.0 AS score FROM resolved_recipe r WHERE {where}', params).fetchall()
        else:
            rows = conn.execute(
                f'SELECT r.*, bm25(resolved_fts, {", ".join("?" * len(COLUMN_WEIGHTS))}) AS score '
                'FROM resolved_fts JOIN resolved_recipe r ON r.id = resolved_fts.rowid '
                f'WHERE resolved_fts MATCH ? AND {where}',
                (*COLUMN_WEIGHTS, expression, *params),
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
        checks = stored_checks(conn, [row['id'] for row in rows])
        aliases = aliases_of(conn, {row['recipe_id'] for row in rows}) if expression is not None else {}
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
            else stored_derived_tags(row['kosher_label'], derived_rows.get(row['id'], ()), checks.get(row['id'])),
            matched_alias=matched_alias(query, (row['title'], row['variant_name']), aliases.get(row['recipe_id'], ())),
        )
        for row in rows
    ]


# The index's own word list (FTS5's fts5vocab, one row per word and column), made per connection in its temp schema
# so the database file is not changed. 'col' rows say how many rows hold the word in each column.
_VOCABULARY = 'CREATE VIRTUAL TABLE IF NOT EXISTS temp.resolved_vocab USING fts5vocab(main, resolved_fts, col)'
# The columns whose words are names (titles, aliases, variant names, tags, ingredients): what a typo is put right to.
_NAME_COLUMNS = ('search_title', 'search_tags', 'search_ingredients')


def suggestion(conn: sqlite3.Connection, query: str, filters: Filters = Filters()) -> str | None:
    """`query` with its typos put right from the library's names (#392), if that finds something; else None.

    A word no indexed word starts with is replaced by the closest name (`domain.spelling`); words that find
    something stay. None when every word already finds something, when a word cannot be put right, or when the
    query put right would still find nothing with `filters` (the next closest names are tried, a few). Raises
    InvalidFieldError as `search` does.
    """
    words = terms(query)
    conn.execute(_VOCABULARY)
    with db.read_snapshot(conn):
        _check(conn, filters)
        if not words:
            return None
        known: set[str] = set()
        names: dict[str, int] = {}
        for row in conn.execute('SELECT term, col, doc FROM temp.resolved_vocab'):
            known.add(row['term'])
            if row['col'] in _NAME_COLUMNS:
                names[row['term']] = names.get(row['term'], 0) + row['doc']
        # The nearest first; should it find nothing with the filters, the next nearest (a bounded few, #392).
        for corrected in suggestions(words, sorted(known), names):
            suggested = ' '.join(corrected)
            if search(conn, suggested, filters):
                return suggested
        return None


def _check(conn: sqlite3.Connection, filters: Filters) -> None:
    """Refuse an id that names nothing, or a derived tag that does not exist."""
    for name, table in _ID_TABLES.items():
        ids: tuple[str, ...] = getattr(filters, name)
        if not ids:
            continue
        known = {
            row[0]
            for row in conn.execute(
                f'SELECT id FROM {table} WHERE id IN (SELECT value FROM json_each(?))',  # table: a fixed name
                (json.dumps(ids),),
            )
        }
        for index, missing in enumerate(ids):
            if missing not in known:
                raise InvalidFieldError((name, index), f'no {table.replace("_", " ")} with id {missing}')
    for index, key in enumerate(filters.derived):
        if key not in TAG_KEYS:
            raise InvalidFieldError(('derived', index), f'no derived tag {key!r}')


def _where(filters: Filters) -> tuple[str, list[object]]:
    """The WHERE clause and its parameters for `filters`; 'TRUE' when there are none."""
    conditions: list[str] = []
    params: list[object] = []
    for name, condition in _CONDITIONS.items():
        value = getattr(filters, name)
        if value is None or value == ():
            continue
        conditions.append(condition)
        params.extend([json.dumps(value) if isinstance(value, tuple) else value] * condition.count('?'))
    if conditions:
        # A row that could not be resolved holds only its names: nothing is known for any filter to match.
        conditions.insert(0, 'r.problem IS NULL')
    return ' AND '.join(conditions) or 'TRUE', params


def rebuild_index(conn: sqlite3.Connection) -> None:
    """Rebuild the full-text index from the resolved rows (maintenance: the triggers keep it current)."""
    with db.transaction(conn):
        conn.execute("INSERT INTO resolved_fts (resolved_fts) VALUES ('rebuild')")
