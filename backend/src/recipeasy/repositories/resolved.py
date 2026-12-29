"""Resolved-recipe rows (#33): stored, rebuilt by every write that can change one.

Every write to what a row is built from is a library write (`library_writes`, #366), which rebuilds the rows it can
have changed at its end, inside its own transaction, so the rows can never disagree with what was saved: a refused save
rolls them back with it. A write that names the recipes it changed rebuilds those and every recipe using one of them, at
any depth (`rebuild`): a parent using an edited sub-recipe, a line or patch switching to an edited variant. Any other
write rebuilds everything (`rebuild_all`, decision 1 of the search plan): an ingredient, a tag, a setting.

The library is read once per rebuild (every recipe, variant and ingredient in a few queries), and each
base and each variant is resolved against it. A variant whose patch cannot be read keeps a row with its
names only (`unreadable`); a tree resolution refuses (too deep, too large, a cycle, or a line using an
unreadable variant) keeps one with its title only (`unresolvable`). Either way it stays findable by name
and its derived tags are hidden, never guessed.

Each row whose derived tags show also stores them (#35): every derived tag's value and its kosher label,
computed with the kitniyot setting as stored, and what each yes (and the label) holds for only with a suitable product:
its check list (#234). A row whose derived tags are hidden stores none, so search
can never fall back to the base's.

`BUILD_VERSION` names what the rows hold. Bump it whenever the rules or the stored columns change: at
start-up `ensure_current` rebuilds a database built by another version, which is also how the rows of an
existing database are first filled.
"""

import json
import sqlite3
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

from recipeasy import db
from recipeasy.domain.catalogue import Tag
from recipeasy.domain.derived_tags import FLAG_KEYS, TAG_KEYS, CheckedIngredient, DerivedTags, KosherLabel, TagValue
from recipeasy.domain.errors import UnreadableError
from recipeasy.domain.names import name_key
from recipeasy.domain.patch import patch_refs
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.resolution import Library, resolve
from recipeasy.domain.resolved import Problem, ResolvedRow, problem_row, resolved_row
from recipeasy.domain.scaling import ScalingError
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, recipes, settings, variants

__all__ = [
    'BUILD_VERSION',
    'UnrecordedFlags',
    'ResolvedVariantEntry',
    'derived_tags',
    'ensure_current',
    'rebuild',
    'rebuild_all',
    'stored_build_version',
    'stored_checks',
    'stored_derived_tags',
    'unrecorded_flags',
    'variant_entries',
]

# 2: derived diet and allergen tags (#35); 3: full-text search text (#36); 4: contents_complete for exclusions (#132);
# 5: recipe aliases in the search text (#268); 6: the names of the sub-recipe variants used in it (#447);
# 7: a variant's own description and notes (patch format v2, #287); 8: a variant's own yields, and the lines
# choosing it read against them (#287); 9: the check lists of flags that depend on the product (#234)
BUILD_VERSION = 9
"""The build of the resolved rows this code writes; a stored one that differs is rebuilt at start-up."""

KOSHER_LABEL_CHECK = 'kosher_label'
"""The `tag` of a check row that belongs to the kosher label rather than to a derived tag."""


def rebuild_all(conn: sqlite3.Connection) -> int:
    """Delete every resolved row and build them all again, in one transaction; return how many were written."""
    with db.transaction(conn):
        built = _build(_snapshot(conn))
        conn.execute('DELETE FROM resolved_recipe')  # its ingredients and tags go with it (ON DELETE CASCADE)
        for row in built:
            _insert(conn, row)
        conn.execute('UPDATE resolved_meta SET build_version = ?', (BUILD_VERSION,))
    return len(built)


def rebuild(conn: sqlite3.Connection, recipe_ids: Collection[str]) -> int:
    """Rebuild the rows of these recipes (base and variants) and of every recipe using one, at any depth (#366).

    For a write that could change only these recipes: a recipe or one of its variants saved, created or deleted. A
    recipe no longer stored loses its rows. Rows built by another version, or never, are all rebuilt instead
    (`rebuild_all`). Returns how many rows were written.
    """
    with db.transaction(conn):
        if stored_build_version(conn) != BUILD_VERSION:
            return rebuild_all(conn)
        snapshot = _snapshot(conn)
        affected = _with_users(snapshot, recipe_ids)
        built = _build(snapshot, affected)
        conn.execute(
            'DELETE FROM resolved_recipe WHERE recipe_id IN (SELECT value FROM json_each(?))',
            (json.dumps(sorted(affected)),),
        )
        for row in built:
            _insert(conn, row)
    return len(built)


def stored_build_version(conn: sqlite3.Connection) -> int:
    """The build of the stored rows; 0 when they were never built."""
    return conn.execute('SELECT build_version FROM resolved_meta').fetchone()[0]


def ensure_current(conn: sqlite3.Connection) -> bool:
    """Rebuild every row if they were built by another version (or never); return whether it rebuilt."""
    with db.transaction(conn):  # checked under the write lock, so two starting processes rebuild once
        if stored_build_version(conn) == BUILD_VERSION:
            return False
        rebuild_all(conn)
    return True


def derived_tags(conn: sqlite3.Connection, recipe_id: str, variant_id: str | None) -> DerivedTags | None:
    """The stored derived tags of a base (`variant_id` None) or variant; None when hidden or there is no row."""
    row = conn.execute(
        'SELECT id, kosher_label FROM resolved_recipe WHERE recipe_id = ? AND variant_id IS ?', (recipe_id, variant_id)
    ).fetchone()
    if row is None or row['kosher_label'] is None:  # the label is stored exactly when derived tags show
        return None
    stored = conn.execute(
        'SELECT tag, value, optional_only FROM resolved_derived_tag WHERE resolved_id = ?', (row['id'],)
    ).fetchall()
    return stored_derived_tags(row['kosher_label'], stored, stored_checks(conn, [row['id']]).get(row['id'], {}))


def stored_checks(
    conn: sqlite3.Connection, resolved_ids: Collection[int]
) -> dict[int, dict[str, tuple[CheckedIngredient, ...]]]:
    """The stored check lists (#234) of these resolved rows: by row, then tag key (or 'kosher_label'), in order."""
    rows = conn.execute(
        'SELECT c.resolved_id, c.tag, c.ingredient_id, i.name, c.flags, ri.optional '
        'FROM resolved_derived_tag_check c JOIN ingredient i ON i.id = c.ingredient_id '
        'JOIN resolved_ingredient ri ON ri.resolved_id = c.resolved_id AND ri.ingredient_id = c.ingredient_id '
        'WHERE c.resolved_id IN (SELECT value FROM json_each(?)) ORDER BY c.resolved_id, c.tag, c.position',
        (json.dumps(sorted(resolved_ids)),),
    )
    checks: dict[int, dict[str, list[CheckedIngredient]]] = {}
    for row in rows:
        found = CheckedIngredient(
            row['ingredient_id'], row['name'], tuple(json.loads(row['flags'])), bool(row['optional'])
        )
        checks.setdefault(row['resolved_id'], {}).setdefault(row['tag'], []).append(found)
    return {resolved_id: {tag: tuple(found) for tag, found in by_tag.items()} for resolved_id, by_tag in checks.items()}


@dataclass(frozen=True)
class UnrecordedFlags:
    """An ingredient of a resolved recipe and the flags it has no record of, in ``FLAG_KEYS`` order."""

    ingredient_id: str
    name: str
    flags: tuple[str, ...]


def unrecorded_flags(conn: sqlite3.Connection, recipe_id: str, variant_id: str | None) -> tuple[UnrecordedFlags, ...]:
    """Which ingredients of a base or variant, sub-recipes included, leave a derived tag unknown; by name.

    Empty when its derived tags are hidden: what they would read is then not known either.
    """
    rows = conn.execute(
        'SELECT i.id, i.name, f.key FROM resolved_recipe r '
        'JOIN resolved_ingredient ri ON ri.resolved_id = r.id JOIN ingredient i ON i.id = ri.ingredient_id '
        'CROSS JOIN flag f WHERE r.recipe_id = ? AND r.variant_id IS ? AND r.kosher_label IS NOT NULL '
        'AND NOT EXISTS (SELECT 1 FROM ingredient_flag g WHERE g.ingredient_id = i.id AND g.flag = f.key)',
        (recipe_id, variant_id),
    ).fetchall()
    missing: dict[tuple[str, str], set[str]] = {}
    for row in rows:
        missing.setdefault((row['name'], row['id']), set()).add(row['key'])
    return tuple(
        UnrecordedFlags(ingredient_id, name, tuple(key for key in FLAG_KEYS if key in keys))
        for (name, ingredient_id), keys in sorted(missing.items(), key=lambda item: (name_key(item[0][0]), item[0][1]))
    )


def stored_derived_tags(
    kosher_label: KosherLabel,
    stored: Iterable[sqlite3.Row],
    checks: Mapping[str, tuple[CheckedIngredient, ...]] | None = None,
) -> DerivedTags:
    """Derived tags from a row's kosher label, its `resolved_derived_tag` rows (tag, value, optional_only) and its
    check lists by tag (`stored_checks`)."""
    checks = checks or {}
    values = {
        found['tag']: TagValue(found['value'], bool(found['optional_only']), checks.get(found['tag'], ()))
        for found in stored
    }
    # In the definitions' order; a tag with no stored row (one added since the build) reads unknown.
    return DerivedTags(
        {key: values.get(key, TagValue('unknown')) for key in TAG_KEYS},
        kosher_label,
        checks.get(KOSHER_LABEL_CHECK, ()),
    )


@dataclass(frozen=True)
class ResolvedVariantEntry:
    """A variant as the recipe list shows it: its resolved row's names and times, and the photos it may show."""

    recipe_id: str
    variant_id: str
    name: str
    base_title: str
    work_time_s: int | None
    total_time_s: int | None
    complexity: int | None
    problem: Problem | None
    photo: str | None
    base_photo: str | None
    tags: tuple[Tag, ...]
    created_at: str
    updated_at: str


def variant_entries(conn: sqlite3.Connection) -> list[ResolvedVariantEntry]:
    """Every variant's resolved row, ordered by the name key of the variant's own name (as recipes are by title).

    Its tags are the resolved ones, its base's after its patch's add_tag and remove_tag, by name key (#285).
    """
    # One snapshot: a rebuild committed between the two reads would renumber the resolved rows the tags hang on.
    with db.read_snapshot(conn):
        rows = conn.execute(
            'SELECT r.id, r.recipe_id, r.variant_id, r.variant_name, r.title, r.work_time_s, r.total_time_s, '
            'r.complexity, r.problem, v.photo, b.photo AS base_photo, v.created_at, v.updated_at '
            'FROM resolved_recipe r JOIN variant v ON v.id = r.variant_id JOIN recipe b ON b.id = r.recipe_id '
            'WHERE r.variant_id IS NOT NULL'
        ).fetchall()
        tags: dict[int, list[Tag]] = {}
        for row in conn.execute(
            'SELECT rt.resolved_id, t.id, t.name, t.kind FROM resolved_tag rt '
            'JOIN resolved_recipe r ON r.id = rt.resolved_id '
            'JOIN tag t ON t.id = rt.tag_id WHERE r.variant_id IS NOT NULL'
        ):
            tags.setdefault(row['resolved_id'], []).append(Tag(row['id'], row['name'], row['kind']))
    entries = [
        ResolvedVariantEntry(
            recipe_id=row['recipe_id'],
            variant_id=row['variant_id'],
            name=row['variant_name'],
            base_title=row['title'],
            work_time_s=row['work_time_s'],
            total_time_s=row['total_time_s'],
            complexity=row['complexity'],
            problem=row['problem'],
            photo=row['photo'],
            base_photo=row['base_photo'],
            tags=tuple(sorted(tags.get(row['id'], ()), key=lambda tag: (tag.name_key, tag.id))),
            created_at=row['created_at'],
            updated_at=row['updated_at'],
        )
        for row in rows
    ]
    return sorted(entries, key=lambda entry: (name_key(entry.name), entry.variant_id))


@dataclass(frozen=True)
class _Snapshot:
    """The whole library as one rebuild reads it: every recipe, variant, ingredient and tag, in a few queries."""

    recipes: dict[str, Recipe]
    variant_rows: list[sqlite3.Row]
    readable: dict[str, Variant | UnreadableError]
    library: Library
    kitniyot: bool


def _snapshot(conn: sqlite3.Connection) -> _Snapshot:
    every_recipe = {recipe.id: recipe for recipe in recipes.list_recipes(conn)}
    ingredients = {ingredient.id: ingredient for ingredient in catalogue.list_ingredients(conn)}
    tags = {row['id']: Tag(row['id'], row['name'], row['kind']) for row in conn.execute('SELECT * FROM tag')}
    variant_rows = conn.execute('SELECT * FROM variant').fetchall()
    readable: dict[str, Variant | UnreadableError] = {}
    for row in variant_rows:
        try:
            readable[row['id']] = variants.variant_from_row(row)
        except UnreadableError as error:
            readable[row['id']] = error

    def variant(variant_id: str) -> Variant:
        found = readable[variant_id]
        if isinstance(found, UnreadableError):
            raise found
        return found

    library = Library(
        recipe=every_recipe.get,
        variant=variant,
        ingredient=ingredients.get,
        tags=tags,
        variant_bases={row['id']: row['base_recipe_id'] for row in variant_rows},
    )
    return _Snapshot(every_recipe, variant_rows, readable, library, settings.kitniyot(conn))


def _build(snapshot: _Snapshot, only: Collection[str] | None = None) -> list[ResolvedRow]:
    """The rows of every recipe and variant, or with `only`, of those recipes and their variants."""
    every_recipe, library, kitniyot = snapshot.recipes, snapshot.library, snapshot.kitniyot
    built = [
        _row(every_recipe[recipe_id], None, None, library, kitniyot)
        for recipe_id in every_recipe
        if only is None or recipe_id in only
    ]
    for row in snapshot.variant_rows:
        if only is not None and row['base_recipe_id'] not in only:
            continue
        base = every_recipe[row['base_recipe_id']]
        found = snapshot.readable[row['id']]
        if isinstance(found, UnreadableError):
            built.append(
                problem_row(
                    base.id,
                    row['id'],
                    title=base.title,
                    variant_name=row['name'],
                    problem='unreadable',
                    aliases=base.aliases,
                )
            )
        else:
            built.append(_row(base, found, row['name'], library, kitniyot))
    return built


def _with_users(snapshot: _Snapshot, recipe_ids: Iterable[str]) -> set[str]:
    """These recipes and every recipe whose rows read one of them, at any depth: through a line, or a patch's line or
    switch to a variant.

    A row reads its own recipe, its variant's patch, and the recipes (and variants of them) its tree goes through,
    nothing else of another recipe: a sub-recipe passes no tags up, and an unreadable variant's row holds only names.
    """
    users: dict[str, set[str]] = {}
    for recipe in snapshot.recipes.values():
        for line in recipe.lines:
            if line.sub_recipe_id is not None:
                users.setdefault(line.sub_recipe_id, set()).add(recipe.id)
    for row in snapshot.variant_rows:
        found = snapshot.readable[row['id']]
        if isinstance(found, UnreadableError):
            continue
        for ref in patch_refs(found.operations):
            if ref.kind == 'sub_recipe':
                used: str | None = ref.target_id
            elif ref.kind == 'variant':
                used = snapshot.library.variant_bases.get(ref.target_id)
            else:
                continue
            if used is not None:
                users.setdefault(used, set()).add(row['base_recipe_id'])
    found_ids: set[str] = set()
    todo = list(recipe_ids)
    while todo:
        recipe_id = todo.pop()
        if recipe_id not in found_ids:
            found_ids.add(recipe_id)
            todo.extend(users.get(recipe_id, ()))
    return found_ids


def _row(
    recipe: Recipe, variant: Variant | None, variant_name: str | None, library: Library, kitniyot: bool
) -> ResolvedRow:
    try:
        tree = resolve(recipe, variant, library)
        return resolved_row(tree, variant_name=variant_name, ingredient=library.ingredient, kitniyot=kitniyot)
    except (ScalingError, UnreadableError):
        # Too deep or too large to follow (saving allows it), or a line using a variant this version cannot read.
        variant_id = None if variant is None else variant.id
        return problem_row(
            recipe.id,
            variant_id,
            title=recipe.title,
            variant_name=variant_name,
            problem='unresolvable',
            aliases=recipe.aliases,
        )


def _insert(conn: sqlite3.Connection, row: ResolvedRow) -> None:
    resolved_id = conn.execute(
        'INSERT INTO resolved_recipe (recipe_id, variant_id, title, variant_name, work_time_s, total_time_s, '
        'complexity, derived_tags_hidden, contents_complete, problem, kosher_label, search_title, search_tags, '
        'search_ingredients, search_notes, search_steps) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (
            row.recipe_id,
            row.variant_id,
            row.title,
            row.variant_name,
            row.work_time_s,
            row.total_time_s,
            row.complexity,
            int(row.derived_tags_hidden),
            int(row.contents_complete),
            row.problem,
            None if row.derived is None else row.derived.kosher_label,
            row.search.title,
            row.search.tags,
            row.search.ingredients,
            row.search.notes,
            row.search.steps,
        ),
    ).lastrowid
    conn.executemany(
        'INSERT INTO resolved_ingredient (resolved_id, ingredient_id, optional) VALUES (?, ?, ?)',
        [(resolved_id, found.ingredient_id, int(found.optional)) for found in row.ingredients],
    )
    conn.executemany(
        'INSERT INTO resolved_tag (resolved_id, tag_id) VALUES (?, ?)',
        [(resolved_id, tag_id) for tag_id in sorted(row.tag_ids)],
    )
    if row.derived is not None:
        conn.executemany(
            'INSERT INTO resolved_derived_tag (resolved_id, tag, value, optional_only) VALUES (?, ?, ?, ?)',
            [(resolved_id, key, found.value, int(found.optional_only)) for key, found in row.derived.tags.items()],
        )
        checks = [(key, found.check) for key, found in row.derived.tags.items()]
        checks.append((KOSHER_LABEL_CHECK, row.derived.kosher_label_check))
        check_rows = [
            (resolved_id, key, found.ingredient_id, position, json.dumps(found.flags))
            for key, checked in checks
            for position, found in enumerate(checked)
        ]
        if check_rows:  # most rows have none
            conn.executemany(
                'INSERT INTO resolved_derived_tag_check (resolved_id, tag, ingredient_id, position, flags) '
                'VALUES (?, ?, ?, ?, ?)',
                check_rows,
            )
