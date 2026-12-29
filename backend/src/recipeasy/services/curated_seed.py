"""Filling ingredients from the curated catalogue (#233): 0026's seed, and the cook's own ingredients by name.

The seed and the plan only ever fill a flag that is unknown (no row): a value the cook recorded, yes or no, is never
changed, and nothing is renamed or merged. The plan writes a curated depends value as 'depends' (#234); 0026's seed
wrote no, as it shipped, and `mark_depends` (0036's step) changes it after. Both keep the `animal_derived` save rule
true: an animal flag is never filled yes beside a recorded `animal_derived` = no, nor `animal_derived` filled no beside
an animal flag recorded yes.

- `seed_curated` is migration 0026's seed, by the migration's rules, for the import's seed catch-up
  (`library_import.SEED_CATCH_UP`) to re-apply to an export from before it.
- `mark_depends` is migration 0036's step (#234): the curated no values that hold only with a suitable product
  become 'depends', on entries still under their seeded id and name key; the import's seed catch-up re-applies it.
- `plan_fills` and `apply_fills` back `recipeasy-ingredients fill-flags`: they match each ingredient to the curated
  list by its name or an alias, folded as name keys are, and fill what it leaves unknown.
"""

import sqlite3
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from recipeasy import db
from recipeasy.curated_catalogue import CATEGORIES, INGREDIENTS, SEEDED_EARLIER, CuratedIngredient
from recipeasy.domain.names import name_key
from recipeasy.repositories import library_writes

__all__ = [
    'DEPENDS_MIGRATION',
    'MIGRATION',
    'Ambiguous',
    'Fill',
    'Plan',
    'apply_fills',
    'fillable',
    'mark_depends',
    'plan_fills',
    'seed_curated',
]

MIGRATION = 26
"""The migration that seeded the curated catalogue: an export from before it gets `seed_curated` on import."""

DEPENDS_MIGRATION = 36
"""The migration that marked the curated catalogue's depends values (#234): an export from before it gets
`mark_depends` on import."""

_IMPLY_ANIMAL_DERIVED = ('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'dairy', 'egg')


def fillable(recorded: Mapping[str, bool], curated: Mapping[str, bool]) -> dict[str, bool]:
    """The curated values for the flags `recorded` leaves unknown, less any that would break the animal_derived rule."""
    fills = {key: value for key, value in curated.items() if key not in recorded}
    if recorded.get('animal_derived') is False:
        # A recorded no (stale, from before the save rule) is left alone: no animal flag is filled yes beside it.
        fills = {key: value for key, value in fills.items() if not (value and key in _IMPLY_ANIMAL_DERIVED)}
    unexplained = not any(recorded.get(key) for key in _IMPLY_ANIMAL_DERIVED)
    if recorded.get('animal_derived') is True and curated.get('animal_derived') is False and unexplained:
        # The cook knows of an animal source the catalogue's best case lacks, and has not said which (bone-char
        # sugar): no animal flag is filled no, or a recipe would read vegetarian on the catalogue's word against
        # the cook's. A source they named (dairy yes on their chocolate) explains it, and the rest are filled.
        fills = {key: value for key, value in fills.items() if value or key not in _IMPLY_ANIMAL_DERIVED}
    merged = {**recorded, **fills}
    if fills.get('animal_derived') is False and any(merged.get(key) for key in _IMPLY_ANIMAL_DERIVED):
        del fills['animal_derived']
    return fills


def _recorded(conn: sqlite3.Connection, ingredient_id: str) -> dict[str, bool]:
    rows = conn.execute('SELECT flag, value FROM ingredient_flag WHERE ingredient_id = ?', (ingredient_id,))
    return {flag: value == 'yes' for flag, value in rows}


def _write_flags(
    conn: sqlite3.Connection, ingredient_id: str, flags: Mapping[str, bool], depends: Collection[str] = ()
) -> int:
    """Record `flags` where still unknown, a no among `depends` as 'depends' (#234); return the rows written."""
    # OR IGNORE: a value recorded since the plan was made is kept, never overwritten.
    cursor = conn.executemany(
        'INSERT OR IGNORE INTO ingredient_flag (ingredient_id, flag, value) VALUES (?, ?, ?)',
        [
            (ingredient_id, key, 'yes' if value else 'depends' if key in depends else 'no')
            for key, value in flags.items()
        ],
    )
    return cursor.rowcount


def _taken_keys(conn: sqlite3.Connection) -> set[str]:
    """Every name key in use as an ingredient name, an alias or a stored plural."""
    taken = {key for (key,) in conn.execute('SELECT name_key FROM ingredient')}
    taken |= {key for (key,) in conn.execute('SELECT alias_key FROM ingredient_alias')}
    taken |= {
        name_key(plural)
        for (plural,) in conn.execute('SELECT plural_name FROM ingredient WHERE plural_name IS NOT NULL')
    }
    return taken


def _names(entry: CuratedIngredient) -> tuple[str, ...]:
    return (entry.name, *entry.aliases)


def seed_curated(conn: sqlite3.Connection) -> None:
    """Migration 0026's seed, by its rules: the curated categories and ingredients, free aliases, unknown flags.

    - A category is the one with its id, else the cook's of the same name key; a new one (0026's) is added only if
      neither exists. An earlier one the cook deleted is not added back: its ingredients go uncategorised.
    - A curated ingredient still under its id and its name key gets its unknown flags filled and its free aliases
      (not taken as any name, alias or plural). Renamed by the cook, it gets nothing.
    - A missing one is added only if 0026 adds it (not an earlier seed the cook deleted) and none of its names is
      taken; otherwise it is skipped whole, never merged into the cook's entry.
    """
    # One library write (a savepoint inside the import's): all of it, or none. It fills flags of stored ingredients.
    with library_writes.library_write(conn) as write:
        write.everything()
        _seed(conn)


def _seed(conn: sqlite3.Connection) -> None:
    category_ids: dict[str, str] = {}
    for key, category in CATEGORIES.items():
        found = conn.execute(
            'SELECT id FROM ingredient_category WHERE id = ?'
            ' UNION ALL SELECT id FROM ingredient_category WHERE name_key = ?',
            (category.id, name_key(category.name)),
        ).fetchone()
        if found is not None:
            category_ids[key] = found[0]
        elif category.new:
            conn.execute(
                'INSERT INTO ingredient_category (id, name, name_key, parent_id) VALUES (?, ?, ?, ?)',
                (category.id, category.name, name_key(category.name), category_ids.get(category.parent or '')),
            )
            category_ids[key] = category.id
    for entry in INGREDIENTS:
        stored = conn.execute('SELECT name_key FROM ingredient WHERE id = ?', (entry.id,)).fetchone()
        if stored is not None:
            if stored[0] != name_key(entry.name):
                continue
            _write_flags(conn, entry.id, fillable(_recorded(conn, entry.id), entry.flags))
            taken = _taken_keys(conn)
            for alias in entry.aliases:
                if name_key(alias) not in taken:
                    conn.execute(
                        'INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES (?, ?, ?)',
                        (name_key(alias), alias, entry.id),
                    )
            continue
        if entry.id in SEEDED_EARLIER or any(name_key(name) in _taken_keys(conn) for name in _names(entry)):
            continue
        conn.execute(
            'INSERT INTO ingredient (id, name, name_key, category_id) VALUES (?, ?, ?, ?)',
            (entry.id, entry.name, name_key(entry.name), category_ids.get(entry.category)),
        )
        conn.executemany(
            'INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES (?, ?, ?)',
            [(name_key(alias), alias, entry.id) for alias in entry.aliases],
        )
        _write_flags(conn, entry.id, entry.flags)


def mark_depends(conn: sqlite3.Connection) -> None:
    """Migration 0036's step, by its rules: each curated depends flag recorded no becomes 'depends'.

    Only on an entry still under its seeded id and name key; a yes or an unknown is never touched.
    """
    with library_writes.library_write(conn) as write:
        write.everything()
        for entry in INGREDIENTS:
            if not entry.depends:
                continue
            conn.executemany(
                "UPDATE ingredient_flag SET value = 'depends' WHERE ingredient_id = ? AND flag = ? AND value = 'no' "
                'AND EXISTS (SELECT 1 FROM ingredient WHERE id = ? AND name_key = ?)',
                [(entry.id, flag, entry.id, name_key(entry.name)) for flag in sorted(entry.depends)],
            )


@dataclass(frozen=True)
class Fill:
    """What filling one ingredient would record: the flags it leaves unknown, from the curated entry it matches."""

    ingredient_id: str
    name: str
    curated: str
    flags: Mapping[str, bool]
    depends: frozenset[str] = frozenset()  # those of `flags` no only with a suitable product (#234)

    def __post_init__(self) -> None:
        object.__setattr__(self, 'flags', MappingProxyType(dict(self.flags)))
        object.__setattr__(self, 'depends', frozenset(self.depends) & {k for k, v in self.flags.items() if not v})


@dataclass(frozen=True)
class Ambiguous:
    """An ingredient whose names match more than one curated entry: left alone, for the cook to classify."""

    ingredient_id: str
    name: str
    matches: tuple[str, ...]


@dataclass(frozen=True)
class Plan:
    """The fills to make, and the ingredients left alone because they match two curated entries."""

    fills: tuple[Fill, ...]
    ambiguous: tuple[Ambiguous, ...]


def plan_fills(conn: sqlite3.Connection) -> Plan:
    """Match every ingredient to the curated list by its name or an alias; what each would fill, by name."""
    curated: dict[str, CuratedIngredient] = {name_key(name): entry for entry in INGREDIENTS for name in _names(entry)}
    fills: list[Fill] = []
    ambiguous: list[Ambiguous] = []
    with db.read_snapshot(conn):
        aliases: dict[str, list[str]] = {}
        for ingredient_id, alias_key in conn.execute('SELECT ingredient_id, alias_key FROM ingredient_alias'):
            aliases.setdefault(ingredient_id, []).append(alias_key)
        rows = conn.execute('SELECT id, name, name_key FROM ingredient ORDER BY name_key, id').fetchall()
        for row in rows:
            keys = (row['name_key'], *aliases.get(row['id'], ()))
            matches = {curated[key].id: curated[key] for key in keys if key in curated}
            if len(matches) > 1:
                names = tuple(sorted(entry.name for entry in matches.values()))
                ambiguous.append(Ambiguous(row['id'], row['name'], names))
                continue
            for entry in matches.values():
                found = fillable(_recorded(conn, row['id']), entry.flags)
                if found:
                    fills.append(Fill(row['id'], row['name'], entry.name, found, entry.depends))
    return Plan(tuple(fills), tuple(ambiguous))


def apply_fills(conn: sqlite3.Connection, fills: Sequence[Fill] | Iterable[Fill]) -> int:
    """Record the planned flags where still unknown, in one library write, rebuilding the derived tags; rows written."""
    written = 0
    with library_writes.library_write(conn) as write:
        write.everything()
        for fill in fills:
            # Checked again against what is recorded now: the cook may have saved the ingredient since the plan.
            still = fillable(_recorded(conn, fill.ingredient_id), fill.flags)
            count = _write_flags(conn, fill.ingredient_id, still, fill.depends)
            if count:
                conn.execute(
                    f'UPDATE ingredient SET updated_at = {db.NOW} WHERE id = ?',
                    (fill.ingredient_id,),
                )
            written += count
    return written
