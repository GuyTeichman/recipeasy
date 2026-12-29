"""The ingredient catalogue: ingredients (with aliases, item weights and flags) and their categories."""

import json
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import replace

from recipeasy import db
from recipeasy.domain.catalogue import Ingredient, IngredientCategory, ItemSize, ItemWeight, with_animal_derived
from recipeasy.domain.errors import CycleError, InUseError, InvalidFieldError, NameTakenError, NotFoundError
from recipeasy.domain.ingredient_matching import CatalogueEntry
from recipeasy.domain.limits import MAX_PLURAL
from recipeasy.domain.names import name_key
from recipeasy.repositories import library_writes, patch_uses, variant_review
from recipeasy.repositories.lines import renormalise_lines

_INGREDIENT_COLUMNS = (
    'id, name, category_id, density_g_per_ml, density_source, default_item_size, leavening, measured_as, plural_name'
)

# ---- ingredients ----


def get_ingredient(conn: sqlite3.Connection, ingredient_id: str) -> Ingredient:
    """Return the ingredient with this id, or raise NotFoundError."""
    found = _load_ingredients(conn, 'WHERE id = ?', (ingredient_id,))
    if not found:
        raise NotFoundError(f'no ingredient with id {ingredient_id}')
    return found[0]


def list_ingredients(conn: sqlite3.Connection) -> list[Ingredient]:
    """Return every ingredient, ordered by name key."""
    return _load_ingredients(conn, '', ())


def leavening_ingredient_ids(conn: sqlite3.Connection) -> frozenset[str]:
    """The ids of every ingredient marked as a leavening, for scaling to flag."""
    return frozenset(row[0] for row in conn.execute('SELECT id FROM ingredient WHERE leavening'))


def find_ingredient(conn: sqlite3.Connection, name: str) -> Ingredient | None:
    """Return the ingredient whose name or alias has the same name key as `name`, or None."""
    key = name_key(name)
    row = conn.execute(
        'SELECT id FROM ingredient WHERE name_key = ? UNION ALL SELECT ingredient_id FROM ingredient_alias '
        'WHERE alias_key = ?',
        (key, key),
    ).fetchone()
    return get_ingredient(conn, row[0]) if row else None


def catalogue_entries(conn: sqlite3.Connection) -> list[CatalogueEntry]:
    """Every ingredient's id, name, aliases and stored plural: what matching an import's names reads (#43, #124)."""
    aliases: dict[str, list[str]] = {}
    for row in conn.execute('SELECT ingredient_id, alias FROM ingredient_alias ORDER BY rowid'):
        aliases.setdefault(row[0], []).append(row[1])
    return [
        CatalogueEntry(row[0], row[1], tuple(aliases.get(row[0], ())), row[2])
        for row in conn.execute('SELECT id, name, plural_name FROM ingredient ORDER BY name_key')
    ]


def create_ingredient(conn: sqlite3.Connection, ingredient: Ingredient) -> Ingredient:
    """Store a new ingredient with its aliases, item weights and flags; return it as stored.

    An animal flag recorded yes fills in an unknown `animal_derived` as yes, and refuses it recorded no.
    """
    ingredient = replace(ingredient, flags=with_animal_derived(ingredient.flags))
    with library_writes.library_write(conn) as write:
        write.no_rows()  # a new ingredient's id is freshly minted, so no line or patch can use it yet
        _check_ingredient(conn, ingredient)
        conn.execute(
            f'INSERT INTO ingredient ({_INGREDIENT_COLUMNS}, name_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (*_ingredient_values(ingredient), name_key(ingredient.name)),
        )
        _insert_owned_rows(conn, ingredient)
    return get_ingredient(conn, ingredient.id)


def update_ingredient(conn: sqlite3.Connection, ingredient: Ingredient) -> Ingredient:
    """Replace every field of a stored ingredient; aliases, weights or flags left out are removed.

    Flags follow the same `animal_derived` rule as `create_ingredient`.
    """
    ingredient = replace(ingredient, flags=with_animal_derived(ingredient.flags))
    with library_writes.library_write(conn) as write:
        _require(conn, 'ingredient', ingredient.id)
        # Its name, aliases, flags and weights reach the rows of the recipes using it, and theirs through them.
        write.recipes(*_recipes_using(conn, ingredient.id))
        _check_ingredient(conn, ingredient)
        # Owned rows are replaced wholesale: a flag dropped from the update goes back to unknown
        # (no row), never to 'no'. Aliases go first so a name and an alias can swap places.
        for table in ('ingredient_alias', 'ingredient_item_weight', 'ingredient_flag'):
            conn.execute(f'DELETE FROM {table} WHERE ingredient_id = ?', (ingredient.id,))
        conn.execute(
            'UPDATE ingredient SET name = ?, category_id = ?, density_g_per_ml = ?, density_source = ?, '
            'default_item_size = ?, leavening = ?, measured_as = ?, plural_name = ?, name_key = ?, '
            f'updated_at = {db.NOW} WHERE id = ?',
            (*_ingredient_values(ingredient)[1:], name_key(ingredient.name), ingredient.id),
        )
        _insert_owned_rows(conn, ingredient)
        stored = get_ingredient(conn, ingredient.id)
        # Weights and the default size feed every line's grams: recompute them in this same transaction.
        renormalise_lines(conn, stored)
        # Larger grams can make a variant's rescale overflow: re-mark the variants that read them.
        variant_review.recheck_ingredient_users(conn, stored.id)
    return stored


def ingredients_needing_details(conn: sqlite3.Connection, recipe_id: str) -> list[Ingredient]:
    """The ingredients a recipe's lines, then its variants' patches, use that have no category and no recorded
    flag, each once, in the order they are first used (#532); NotFoundError for no such recipe."""
    _require(conn, 'recipe', recipe_id)
    lines = conn.execute(
        'SELECT ingredient_id FROM ingredient_line WHERE recipe_id = ? AND ingredient_id IS NOT NULL ORDER BY position',
        (recipe_id,),
    )
    used = [row[0] for row in lines]
    for patch in patch_uses.stored_patches(conn, base_recipe_id=recipe_id):
        used += [ref.target_id for ref in patch.refs if ref.kind == 'ingredient']
    order = list(dict.fromkeys(used))
    bare = _load_ingredients(
        conn,
        'WHERE id IN (SELECT value FROM json_each(?)) AND category_id IS NULL '
        'AND NOT EXISTS (SELECT 1 FROM ingredient_flag f WHERE f.ingredient_id = ingredient.id)',
        (json.dumps(order),),
    )
    return sorted(bare, key=lambda ingredient: order.index(ingredient.id))


def _recipes_using(conn: sqlite3.Connection, ingredient_id: str) -> set[str]:
    """The recipes with a line of this ingredient, or a variant whose patch may use it."""
    in_patches = patch_uses.variant_ids_using(conn, 'ingredient', ingredient_id)
    rows = conn.execute(
        'SELECT recipe_id FROM ingredient_line WHERE ingredient_id = ? '
        'UNION SELECT base_recipe_id FROM variant WHERE id IN (SELECT value FROM json_each(?))',
        (ingredient_id, json.dumps(in_patches)),
    )
    return {row[0] for row in rows}


def delete_ingredient(conn: sqlite3.Connection, ingredient_id: str) -> None:
    """Delete an ingredient and what it owns; refused with InUseError while a recipe line or a patch uses it."""
    with library_writes.library_write(conn) as write:
        write.no_rows()  # refused while a line or patch uses it, so no row reads it
        name = get_ingredient(conn, ingredient_id).name
        if users := patch_uses.variants_using(conn, 'ingredient', ingredient_id):
            raise InUseError(patch_uses.in_use_message(f'ingredient {name!r}', users))
        try:
            with db.transaction(conn):  # a savepoint: the refused delete is undone, the transaction kept
                conn.execute('DELETE FROM ingredient WHERE id = ?', (ingredient_id,))
        except sqlite3.IntegrityError as exc:
            # The schema refuses the delete (NO ACTION foreign key); count the users for a useful message.
            lines = conn.execute('SELECT count(*) FROM ingredient_line WHERE ingredient_id = ?', (ingredient_id,))
            raise InUseError(
                f'ingredient {name!r} is used by {lines.fetchone()[0]} recipe line(s); remove it from them first'
            ) from exc


def replace_catalogue(
    conn: sqlite3.Connection,
    categories: Sequence[IngredientCategory],
    ingredients: Sequence[tuple[Ingredient, str, str]],
) -> None:
    """Replace the whole catalogue with an export's (#49): its categories, and its ingredients with their timestamps.

    Only for a library with no recipes, variants or import jobs, which is all that can refer to an ingredient; the
    caller checks that, and the names, references and category cycles across the export. Ids are kept. Flags follow
    the `animal_derived` rule a save applies. Every row is rebuilt at the end of the outermost library write.
    """
    with library_writes.library_write(conn) as write:
        write.everything()
        # Aliases, weights and flags go with their ingredient (ON DELETE CASCADE). One statement for the categories,
        # so a parent and its children go together (NO ACTION is checked at the end of the statement).
        conn.execute('DELETE FROM ingredient')
        conn.execute('DELETE FROM ingredient_category')
        placed: set[str] = set()
        pending = list(categories)
        while pending:  # parents first: a foreign key is checked as each row goes in
            ready = [c for c in pending if c.parent_id is None or c.parent_id in placed]
            if not ready:
                raise CycleError('the categories place one another under themselves')
            conn.executemany(
                'INSERT INTO ingredient_category (id, name, name_key, parent_id) VALUES (?, ?, ?, ?)',
                [(c.id, c.name, name_key(c.name), c.parent_id) for c in ready],
            )
            placed |= {c.id for c in ready}
            pending = [c for c in pending if c.id not in placed]
        for ingredient, created_at, updated_at in ingredients:
            ingredient = replace(ingredient, flags=with_animal_derived(ingredient.flags))
            conn.execute(
                f'INSERT INTO ingredient ({_INGREDIENT_COLUMNS}, name_key, created_at, updated_at) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (*_ingredient_values(ingredient), name_key(ingredient.name), created_at, updated_at),
            )
            _insert_owned_rows(conn, ingredient)


def _ingredient_values(ingredient: Ingredient) -> tuple[object, ...]:
    """The ingredient's own columns, in `_INGREDIENT_COLUMNS` order."""
    size = ingredient.default_item_size
    return (
        ingredient.id,
        ingredient.name,
        ingredient.category_id,
        ingredient.density_g_per_ml,
        ingredient.density_source,
        size.value if size is not None else None,
        int(ingredient.leavening),
        ingredient.measured_as.value,
        ingredient.plural_name,
    )


def _insert_owned_rows(conn: sqlite3.Connection, ingredient: Ingredient) -> None:
    """Insert the aliases, item weights (each with its region or none) and flags of an ingredient already stored."""
    conn.executemany(
        'INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES (?, ?, ?)',
        [(name_key(alias), alias, ingredient.id) for alias in ingredient.aliases],
    )
    conn.executemany(
        'INSERT INTO ingredient_item_weight (ingredient_id, size, region, weight_g, source) VALUES (?, ?, ?, ?, ?)',
        [
            (ingredient.id, size.value, region, w.weight_g, w.source)
            for (size, region), w in ingredient.item_weights.items()
        ],
    )
    # Only recorded values become rows; an unknown flag has no row (rule 7). A depends flag reads no (#234).
    conn.executemany(
        'INSERT INTO ingredient_flag (ingredient_id, flag, value) VALUES (?, ?, ?)',
        [(ingredient.id, key, ingredient.flag_value(key)) for key in ingredient.flags],
    )


def _check_ingredient(conn: sqlite3.Connection, ingredient: Ingredient) -> None:
    """Refuse a blank or taken name or alias, an unknown category or an undefined flag, before writing."""
    key = name_key(ingredient.name)
    if not key:
        raise InvalidFieldError(('name',), 'name must not be blank')
    _check_name_free(conn, ingredient.id, key, ingredient.name)
    plurals = _other_plurals(conn, ingredient.id)
    _check_not_a_plural(plurals, ('name',), key, ingredient.name)
    seen = {key}
    for index, alias in enumerate(ingredient.aliases):
        alias_key = name_key(alias)
        loc = ('aliases', index)
        if not alias_key:
            raise InvalidFieldError(loc, 'alias must not be blank')
        if alias_key == key:
            raise InvalidFieldError(loc, f'alias {alias!r} is the same as the name {ingredient.name!r}')
        if alias_key in seen:
            raise InvalidFieldError(loc, f'alias {alias!r} is listed twice')
        seen.add(alias_key)
        _check_name_free(conn, ingredient.id, alias_key, alias)
        _check_not_a_plural(plurals, loc, alias_key, alias)
    if ingredient.plural_name is not None:
        _check_plural(conn, ingredient, key)
    if ingredient.category_id is not None and not _exists(conn, 'ingredient_category', ingredient.category_id):
        raise InvalidFieldError(('category_id',), f'no ingredient category with id {ingredient.category_id}')
    for flag in ingredient.flags:
        if not conn.execute('SELECT 1 FROM flag WHERE key = ?', (flag,)).fetchone():
            raise InvalidFieldError(('flags', flag), f'no flag {flag!r} is defined')


def _check_plural(conn: sqlite3.Connection, ingredient: Ingredient, key: str) -> None:
    """Refuse a blank plural, or one that is another ingredient's name or alias: a word must find one ingredient."""
    plural_key = name_key(ingredient.plural_name or '')
    loc = ('plural_name',)
    if not plural_key:
        raise InvalidFieldError(loc, 'plural must not be blank')
    if len(ingredient.plural_name or '') > MAX_PLURAL:
        raise InvalidFieldError(loc, f'plural must be at most {MAX_PLURAL} characters')
    try:
        _check_name_free(conn, ingredient.id, plural_key, ingredient.plural_name or '')
    except NameTakenError as error:
        raise InvalidFieldError(loc, str(error)) from error


def _other_plurals(conn: sqlite3.Connection, own_id: str) -> dict[str, str]:
    """Every other ingredient's stored plural, by its name key, to the name of the ingredient it belongs to."""
    # Plurals have no key column: they are few (most names use the English rule), so they are keyed here.
    rows = conn.execute('SELECT name, plural_name FROM ingredient WHERE plural_name IS NOT NULL AND id <> ?', (own_id,))
    return {name_key(plural): name for name, plural in rows}


def _check_not_a_plural(plurals: dict[str, str], loc: tuple[str | int, ...], key: str, typed: str) -> None:
    """Refuse a name or alias that is another ingredient's stored plural, the other way round from `_check_plural`."""
    if key in plurals:
        raise InvalidFieldError(loc, f'{typed!r} is already the plural of ingredient {plurals[key]!r}')


def _check_name_free(conn: sqlite3.Connection, own_id: str, key: str, typed: str) -> None:
    """Raise NameTakenError if another ingredient already has this key as its name or one of its aliases."""
    # Names and aliases share one namespace (plan Q8): otherwise a lookup could match two ingredients.
    row = conn.execute('SELECT name FROM ingredient WHERE name_key = ? AND id <> ?', (key, own_id)).fetchone()
    if row:
        raise NameTakenError(f'{typed!r} is already the name of ingredient {row[0]!r}')
    row = conn.execute(
        'SELECT i.name FROM ingredient_alias a JOIN ingredient i ON i.id = a.ingredient_id '
        'WHERE a.alias_key = ? AND a.ingredient_id <> ?',
        (key, own_id),
    ).fetchone()
    if row:
        raise NameTakenError(f'{typed!r} is already an alias of {row[0]!r}')


def _load_ingredients(conn: sqlite3.Connection, where: str, params: tuple[object, ...]) -> list[Ingredient]:
    """Read ingredients matching `where` together with their owned rows, in four queries in all."""
    rows = conn.execute(f'SELECT {_INGREDIENT_COLUMNS} FROM ingredient {where} ORDER BY name_key', params).fetchall()
    if not rows:
        return []
    ids = [row['id'] for row in rows]
    aliases = _group(conn, 'SELECT ingredient_id, alias FROM ingredient_alias', ids, 'ORDER BY rowid')
    weights = _group(
        conn, 'SELECT ingredient_id, size, region, weight_g, source FROM ingredient_item_weight', ids, 'ORDER BY rowid'
    )
    flags = _group(conn, 'SELECT ingredient_id, flag, value FROM ingredient_flag', ids)
    return [
        Ingredient(
            id=row['id'],
            name=row['name'],
            category_id=row['category_id'],
            density_g_per_ml=row['density_g_per_ml'],
            density_source=row['density_source'],
            default_item_size=row['default_item_size'],
            item_weights={
                (ItemSize(w['size']), w['region']): ItemWeight(w['weight_g'], w['source'])
                for w in weights.get(row['id'], [])
            },
            aliases=tuple(a['alias'] for a in aliases.get(row['id'], [])),
            flags={f['flag']: f['value'] == 'yes' for f in flags.get(row['id'], [])},
            depends=frozenset(f['flag'] for f in flags.get(row['id'], []) if f['value'] == 'depends'),
            leavening=bool(row['leavening']),
            measured_as=row['measured_as'],
            plural_name=row['plural_name'],
        )
        for row in rows
    ]


def _group(conn: sqlite3.Connection, select: str, ids: Iterable[str], order: str = '') -> dict[str, list[sqlite3.Row]]:
    """Run `select` for the given ingredient ids and group the rows by ingredient_id."""
    ids = list(ids)
    # json_each takes the whole id list as one parameter, so a long list can't hit SQLite's
    # limit on the number of `?` placeholders.
    rows = conn.execute(
        f'{select} WHERE ingredient_id IN (SELECT value FROM json_each(?)) {order}', (json.dumps(ids),)
    ).fetchall()
    grouped: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        grouped.setdefault(row['ingredient_id'], []).append(row)
    return grouped


# ---- categories ----


def get_category(conn: sqlite3.Connection, category_id: str) -> IngredientCategory:
    """Return the category with this id, or raise NotFoundError."""
    row = conn.execute('SELECT id, name, parent_id FROM ingredient_category WHERE id = ?', (category_id,)).fetchone()
    if row is None:
        raise NotFoundError(f'no ingredient category with id {category_id}')
    return IngredientCategory(row['id'], row['name'], row['parent_id'])


def list_categories(conn: sqlite3.Connection) -> list[IngredientCategory]:
    """Return every category, ordered by name key."""
    rows = conn.execute('SELECT id, name, parent_id FROM ingredient_category ORDER BY name_key').fetchall()
    return [IngredientCategory(row['id'], row['name'], row['parent_id']) for row in rows]


def create_category(conn: sqlite3.Connection, category: IngredientCategory) -> IngredientCategory:
    """Store a new category; return it as stored."""
    with db.transaction(conn):
        _check_category(conn, category)
        conn.execute(
            'INSERT INTO ingredient_category (id, name, name_key, parent_id) VALUES (?, ?, ?, ?)',
            (category.id, category.name, name_key(category.name), category.parent_id),
        )
    return get_category(conn, category.id)


def update_category(conn: sqlite3.Connection, category: IngredientCategory) -> IngredientCategory:
    """Rename or move a category; refused with CycleError if it would end up under itself."""
    with db.transaction(conn):
        _require(conn, 'ingredient_category', category.id)
        _check_category(conn, category)
        conn.execute(
            'UPDATE ingredient_category SET name = ?, name_key = ?, parent_id = ? WHERE id = ?',
            (category.name, name_key(category.name), category.parent_id, category.id),
        )
    return get_category(conn, category.id)


def delete_category(
    conn: sqlite3.Connection, category_id: str, *, move_contents: bool = False, move_to: str | None = None
) -> None:
    """Delete a category; refused with InUseError while ingredients or subcategories point at it.

    With `move_contents`, its ingredients and subcategories move first, in the same transaction, to the category
    `move_to` (None: ingredients uncategorised, subcategories top level), so nothing is left pointing at it.
    InvalidFieldError on `move_to` if there is no such category; CycleError if it is this category or inside it.
    """
    with db.transaction(conn):
        name = get_category(conn, category_id).name
        if move_contents:
            _move_contents(conn, category_id, name, move_to)
        try:
            with db.transaction(conn):  # a savepoint: the refused delete is undone, the transaction kept
                conn.execute('DELETE FROM ingredient_category WHERE id = ?', (category_id,))
        except sqlite3.IntegrityError as exc:
            raise _in_use_error(conn, category_id, name) from exc


def _move_contents(conn: sqlite3.Connection, category_id: str, name: str, move_to: str | None) -> None:
    """Move a category's ingredients and direct subcategories to `move_to` (None: out of any category)."""
    if move_to is not None:
        if not _exists(conn, 'ingredient_category', move_to):
            raise InvalidFieldError(('move_to',), f'no ingredient category with id {move_to}')
        # Into itself or a subcategory would leave the moved children under the category being deleted, or under
        # themselves: the same walk up as a move's cycle check.
        if category_id in _ancestors_or_self(conn, move_to):
            target = get_category(conn, move_to).name
            raise CycleError(f'cannot move the contents of {name!r} into {target!r}, which is inside it')
    conn.execute(
        f'UPDATE ingredient SET category_id = ?, updated_at = {db.NOW} WHERE category_id = ?',
        (move_to, category_id),
    )
    conn.execute('UPDATE ingredient_category SET parent_id = ? WHERE parent_id = ?', (move_to, category_id))


def _in_use_error(conn: sqlite3.Connection, category_id: str, name: str) -> InUseError:
    """The refusal for deleting a category that ingredients or subcategories still point at, with their counts."""
    ingredients, children = conn.execute(
        'SELECT (SELECT count(*) FROM ingredient WHERE category_id = ?), '
        '(SELECT count(*) FROM ingredient_category WHERE parent_id = ?)',
        (category_id, category_id),
    ).fetchone()
    return InUseError(
        f'category {name!r} still has {ingredients} ingredient(s) and {children} subcategory(ies); move them first'
    )


def _check_category(conn: sqlite3.Connection, category: IngredientCategory) -> None:
    """Refuse a blank or taken name, an unknown parent, or a parent that would close a cycle."""
    key = name_key(category.name)
    if not key:
        raise InvalidFieldError(('name',), 'name must not be blank')
    row = conn.execute(
        'SELECT name FROM ingredient_category WHERE name_key = ? AND id <> ?', (key, category.id)
    ).fetchone()
    if row:
        raise NameTakenError(f'{category.name!r} is already the name of category {row[0]!r}')
    if category.parent_id is None:
        return
    if not _exists(conn, 'ingredient_category', category.parent_id):
        raise InvalidFieldError(('parent_id',), f'no ingredient category with id {category.parent_id}')
    # Walk up from the proposed parent: meeting this category means the parent is the category
    # itself or one of its descendants, and the hierarchy would loop.
    if category.id in _ancestors_or_self(conn, category.parent_id):
        parent = get_category(conn, category.parent_id).name
        raise CycleError(f'category {category.name!r} cannot be placed under {parent!r}, which is inside it')


def _ancestors_or_self(conn: sqlite3.Connection, category_id: str) -> set[str]:
    """The ids of this category and every category above it."""
    rows = conn.execute(
        'WITH RECURSIVE up(id, parent_id) AS ('
        '  SELECT id, parent_id FROM ingredient_category WHERE id = ?'
        '  UNION SELECT c.id, c.parent_id FROM ingredient_category c JOIN up ON c.id = up.parent_id'
        ') SELECT id FROM up',
        (category_id,),
    ).fetchall()
    return {row['id'] for row in rows}


# ---- shared ----


def _exists(conn: sqlite3.Connection, table: str, row_id: str) -> bool:
    return conn.execute(f'SELECT 1 FROM {table} WHERE id = ?', (row_id,)).fetchone() is not None


def _require(conn: sqlite3.Connection, table: str, row_id: str) -> None:
    if not _exists(conn, table, row_id):
        kind = 'ingredient category' if table == 'ingredient_category' else table
        raise NotFoundError(f'no {kind} with id {row_id}')
