"""The catalogue repository: ingredients and categories, read and written through `recipeasy.repositories.catalogue`.

State is built through the repository's own operations on a really migrated database (the `conn`
fixture, which includes the seed catalogue), using invented names the seed does not contain.
"""

import sqlite3

import pytest
from helpers import new_id

from recipeasy import db
from recipeasy.domain.catalogue import Ingredient, IngredientCategory, ItemSize, ItemWeight
from recipeasy.domain.errors import (
    ConflictError,
    CycleError,
    InUseError,
    InvalidFieldError,
    NameTakenError,
    NotFoundError,
)
from recipeasy.repositories import catalogue as repo


def add_flag(conn: sqlite3.Connection, key: str) -> None:
    # Flags arrive by data migration (0011 defines the design doc's); the repository has no operation to define one.
    # A test's own invented flag is added here; one 0011 already defines is left as it is.
    conn.execute('INSERT OR IGNORE INTO flag (key, label) VALUES (?, ?)', (key, key.replace('_', ' ')))


def add_category(conn, name, parent_id=None) -> IngredientCategory:
    return repo.create_category(conn, IngredientCategory(id=new_id(), name=name, parent_id=parent_id))


def add_ingredient(conn, name, **fields) -> Ingredient:
    return repo.create_ingredient(conn, Ingredient(id=new_id(), name=name, **fields))


def use_in_a_recipe(conn, ingredient_id: str) -> None:
    # Recipes have no repository yet (#17); one line pointing at the ingredient is all that matters.
    recipe_id = new_id()
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Quince tart')", (recipe_id,))
    conn.execute(
        'INSERT INTO ingredient_line (id, recipe_id, position, ingredient_id) VALUES (?, ?, 1, ?)',
        (new_id(), recipe_id, ingredient_id),
    )


# ---- ingredients: create and read back ----


def test_created_ingredient_reads_back_with_every_field(conn):
    add_flag(conn, 'contains_sesame')
    add_flag(conn, 'animal_derived')
    pantry = add_category(conn, 'Middle Eastern pantry')
    created = add_ingredient(
        conn,
        'Muhammara',
        aliases=('Muhammra', 'pepper paste'),
        category_id=pantry.id,
        density_g_per_ml=0.95,
        density_source='invented for the test',
        default_item_size=ItemSize.EACH,
        item_weights={ItemSize.EACH: ItemWeight(15.0, 'one invented spoonful')},
        flags={'contains_sesame': True, 'animal_derived': False},
        leavening=False,
    )

    stored = repo.get_ingredient(conn, created.id)
    assert stored == created
    assert stored.name == 'Muhammara'
    assert stored.aliases == ('Muhammra', 'pepper paste')
    assert stored.category_id == pantry.id
    assert stored.density_g_per_ml == 0.95
    assert stored.density_source == 'invented for the test'
    assert stored.default_item_size is ItemSize.EACH
    assert dict(stored.item_weights) == {(ItemSize.EACH, None): ItemWeight(15.0, 'one invented spoonful')}
    assert dict(stored.flags) == {'contains_sesame': True, 'animal_derived': False}
    assert stored.leavening is False


def test_minimal_ingredient_leaves_everything_unknown(conn):
    created = add_ingredient(conn, 'Sumac')
    stored = repo.get_ingredient(conn, created.id)
    assert stored.aliases == ()
    assert stored.category_id is None
    assert stored.density_g_per_ml is None
    assert stored.density_source is None
    assert stored.default_item_size is None
    assert dict(stored.item_weights) == {}
    assert dict(stored.flags) == {}
    assert stored.leavening is False


def test_leavening_is_stored(conn):
    created = add_ingredient(conn, 'Hartshorn', leavening=True)
    assert repo.get_ingredient(conn, created.id).leavening is True


def test_unknown_flag_writes_no_row_never_no(conn):
    # Rule 7: an unrecorded flag must stay unknown in the database, not turn into 'no'.
    add_flag(conn, 'contains_nuts')
    add_flag(conn, 'contains_gluten')
    created = add_ingredient(conn, 'Pinyon', flags={'contains_nuts': True})
    rows = conn.execute('SELECT flag, value FROM ingredient_flag WHERE ingredient_id = ?', (created.id,)).fetchall()
    assert [tuple(r) for r in rows] == [('contains_nuts', 'yes')]
    assert repo.get_ingredient(conn, created.id).flag('contains_gluten') is None


def test_item_weight_per_size_is_stored_with_its_source(conn):
    created = add_ingredient(
        conn,
        'Duck egg',
        default_item_size=ItemSize.L,
        item_weights={ItemSize.M: ItemWeight(60.0, 'invented a'), ItemSize.L: ItemWeight(70.0)},
    )
    rows = conn.execute(
        'SELECT size, weight_g, source FROM ingredient_item_weight WHERE ingredient_id = ? ORDER BY size',
        (created.id,),
    ).fetchall()
    assert [tuple(r) for r in rows] == [('l', 70.0, None), ('m', 60.0, 'invented a')]
    # No row for s/xl/each: those weights stay unknown.
    assert set(repo.get_ingredient(conn, created.id).item_weights) == {(ItemSize.M, None), (ItemSize.L, None)}


def test_name_is_stored_as_typed_with_its_name_key(conn):
    created = add_ingredient(conn, '  Rose  Syrup ')
    row = conn.execute('SELECT name, name_key FROM ingredient WHERE id = ?', (created.id,)).fetchone()
    assert tuple(row) == ('  Rose  Syrup ', 'rose syrup')


def test_get_missing_ingredient_raises_not_found(conn):
    with pytest.raises(NotFoundError):
        repo.get_ingredient(conn, new_id())


# ---- ingredients: name and alias uniqueness (plan Q8) ----


def test_duplicate_name_is_refused_case_insensitively(conn):
    add_ingredient(conn, 'Quince paste')
    with pytest.raises(NameTakenError, match='Quince paste'):
        add_ingredient(conn, 'QUINCE  paste')


def test_name_equal_to_another_ingredients_alias_is_refused(conn):
    add_ingredient(conn, 'Muhammara', aliases=('Pepper paste',))
    with pytest.raises(NameTakenError, match=r"alias of 'Muhammara'"):
        add_ingredient(conn, 'pepper PASTE')


def test_alias_equal_to_another_ingredients_name_is_refused(conn):
    add_ingredient(conn, 'Muhammara')
    with pytest.raises(NameTakenError, match=r"'Muhammara'"):
        add_ingredient(conn, 'Pepper paste', aliases=('muhammara',))


def test_alias_equal_to_another_ingredients_alias_is_refused(conn):
    add_ingredient(conn, 'Muhammara', aliases=('Muhammra',))
    with pytest.raises(NameTakenError, match=r"alias of 'Muhammara'"):
        add_ingredient(conn, 'Pepper paste', aliases=('MUHAMMRA',))


def test_alias_repeating_the_ingredients_own_name_is_invalid(conn):
    with pytest.raises(InvalidFieldError) as info:
        add_ingredient(conn, 'Muhammara', aliases=('Muhammra', 'muhammara'))
    assert info.value.loc == ('aliases', 1)


def test_alias_listed_twice_is_invalid(conn):
    with pytest.raises(InvalidFieldError) as info:
        add_ingredient(conn, 'Muhammara', aliases=('Muhammra', 'MUHAMMRA'))
    assert info.value.loc == ('aliases', 1)


@pytest.mark.parametrize('name', ['', '   ', '​', '\t\n'])
def test_blank_name_is_invalid(conn, name):
    with pytest.raises(InvalidFieldError) as info:
        add_ingredient(conn, name)
    assert info.value.loc == ('name',)


def test_blank_alias_is_invalid(conn):
    with pytest.raises(InvalidFieldError) as info:
        add_ingredient(conn, 'Muhammara', aliases=(' ',))
    assert info.value.loc == ('aliases', 0)


def test_refused_create_writes_nothing(conn):
    add_ingredient(conn, 'Muhammara')
    before = conn.execute('SELECT count(*) FROM ingredient').fetchone()[0]
    with pytest.raises(NameTakenError):
        add_ingredient(conn, 'Pepper paste', aliases=('Pepper butter', 'muhammara'))
    assert conn.execute('SELECT count(*) FROM ingredient').fetchone()[0] == before
    assert conn.execute("SELECT count(*) FROM ingredient_alias WHERE alias_key = 'pepper butter'").fetchone()[0] == 0


# ---- ingredients: references must exist ----


def test_unknown_category_is_invalid(conn):
    with pytest.raises(InvalidFieldError) as info:
        add_ingredient(conn, 'Muhammara', category_id=new_id())
    assert info.value.loc == ('category_id',)


def test_undefined_flag_is_invalid(conn):
    with pytest.raises(InvalidFieldError) as info:
        add_ingredient(conn, 'Muhammara', flags={'contains_unicorn': True})
    assert info.value.loc == ('flags', 'contains_unicorn')


# ---- ingredients: lookup ----


def test_find_by_name_or_alias_through_the_name_key(conn):
    muhammara = add_ingredient(conn, 'Muhammara', aliases=('Pepper paste',))
    assert repo.find_ingredient(conn, ' MUHAMMARA ').id == muhammara.id
    assert repo.find_ingredient(conn, 'pepper Paste').id == muhammara.id


def test_find_unknown_name_returns_none(conn):
    assert repo.find_ingredient(conn, 'Unobtainium') is None
    assert repo.find_ingredient(conn, '   ') is None


def test_list_includes_created_ingredients_ordered_by_name_key(conn):
    add_ingredient(conn, 'zaatar blend')
    add_ingredient(conn, 'Aleppo pepper', aliases=('pul biber',))
    names = [i.name for i in repo.list_ingredients(conn)]
    assert names.index('Aleppo pepper') < names.index('zaatar blend')
    assert names == sorted(names, key=str.casefold)
    aleppo = next(i for i in repo.list_ingredients(conn) if i.name == 'Aleppo pepper')
    assert aleppo.aliases == ('pul biber',)


# ---- ingredients: update ----


def test_update_replaces_every_field(conn):
    add_flag(conn, 'contains_nuts')
    add_flag(conn, 'contains_sesame')
    nuts = add_category(conn, 'Tree nuts')
    created = add_ingredient(
        conn,
        'Pinyon',
        aliases=('Pinyons', 'Pista'),
        density_g_per_ml=0.5,
        density_source='old',
        default_item_size=ItemSize.EACH,
        item_weights={ItemSize.EACH: ItemWeight(0.7, 'old')},
        flags={'contains_nuts': True, 'contains_sesame': False},
    )
    updated = repo.update_ingredient(
        conn,
        Ingredient(
            id=created.id,
            name='Pinyon kernel',
            aliases=('Pista', 'Green almond'),
            category_id=nuts.id,
            density_g_per_ml=0.55,
            density_source='new',
            default_item_size=None,
            item_weights={ItemSize.L: ItemWeight(1.0, 'new')},
            flags={'contains_nuts': True},
            leavening=False,
        ),
    )

    stored = repo.get_ingredient(conn, created.id)
    assert stored == updated
    assert stored.name == 'Pinyon kernel'
    assert stored.aliases == ('Pista', 'Green almond')
    assert stored.category_id == nuts.id
    assert stored.density_g_per_ml == 0.55
    assert stored.density_source == 'new'
    assert stored.default_item_size is None
    assert dict(stored.item_weights) == {(ItemSize.L, None): ItemWeight(1.0, 'new')}
    # contains_sesame was dropped from the update: it is unknown again, not 'no'.
    assert dict(stored.flags) == {'contains_nuts': True}
    assert repo.find_ingredient(conn, 'Pinyons') is None
    assert repo.find_ingredient(conn, 'green almond').id == created.id


def test_update_bumps_updated_at_only(conn):
    created = add_ingredient(conn, 'Sumac')
    conn.execute(
        "UPDATE ingredient SET created_at = '2000-01-01T00:00:00.000Z', updated_at = '2000-01-01T00:00:00.000Z' "
        'WHERE id = ?',
        (created.id,),
    )
    repo.update_ingredient(conn, Ingredient(id=created.id, name='Ground sumac'))
    created_at, updated_at = conn.execute(
        'SELECT created_at, updated_at FROM ingredient WHERE id = ?', (created.id,)
    ).fetchone()
    assert created_at == '2000-01-01T00:00:00.000Z'
    assert updated_at > '2000-01-01T00:00:00.000Z'


def test_update_may_keep_its_own_name_and_aliases(conn):
    created = add_ingredient(conn, 'Muhammara', aliases=('Muhammra',))
    updated = repo.update_ingredient(conn, Ingredient(id=created.id, name='MUHAMMARA', aliases=('muhammra',)))
    assert (updated.name, updated.aliases) == ('MUHAMMARA', ('muhammra',))


def test_update_may_swap_a_name_and_an_alias(conn):
    created = add_ingredient(conn, 'Muhammara', aliases=('Muhammra',))
    updated = repo.update_ingredient(conn, Ingredient(id=created.id, name='Muhammra', aliases=('Muhammara',)))
    assert (updated.name, updated.aliases) == ('Muhammra', ('Muhammara',))


def test_update_to_another_ingredients_name_is_refused_and_changes_nothing(conn):
    add_ingredient(conn, 'Muhammara')
    sumac = add_ingredient(conn, 'Sumac', aliases=('Sumak',))
    with pytest.raises(NameTakenError):
        repo.update_ingredient(conn, Ingredient(id=sumac.id, name='muhammara'))
    assert repo.get_ingredient(conn, sumac.id) == sumac


def test_update_missing_ingredient_raises_not_found(conn):
    with pytest.raises(NotFoundError):
        repo.update_ingredient(conn, Ingredient(id=new_id(), name='Ghost'))


# ---- ingredients: delete ----


def test_delete_removes_the_ingredient_and_what_it_owns(conn):
    add_flag(conn, 'contains_sesame')
    created = add_ingredient(
        conn,
        'Muhammara',
        aliases=('Muhammra',),
        item_weights={ItemSize.EACH: ItemWeight(15.0)},
        flags={'contains_sesame': True},
    )
    repo.delete_ingredient(conn, created.id)
    with pytest.raises(NotFoundError):
        repo.get_ingredient(conn, created.id)
    assert repo.find_ingredient(conn, 'muhammra') is None
    for table in ('ingredient_alias', 'ingredient_item_weight', 'ingredient_flag'):
        assert conn.execute(f'SELECT count(*) FROM {table} WHERE ingredient_id = ?', (created.id,)).fetchone()[0] == 0


def test_delete_ingredient_used_by_a_recipe_is_refused(conn):
    created = add_ingredient(conn, 'Quince paste')
    use_in_a_recipe(conn, created.id)
    with pytest.raises(InUseError, match=r"'Quince paste' is used by 1 recipe line"):
        repo.delete_ingredient(conn, created.id)
    assert repo.get_ingredient(conn, created.id) == created


def test_delete_missing_ingredient_raises_not_found(conn):
    with pytest.raises(NotFoundError):
        repo.delete_ingredient(conn, new_id())


# ---- categories ----


def test_category_reads_back(conn):
    nuts = add_category(conn, 'Tree nuts')
    pinyons = add_category(conn, 'Pinyons', parent_id=nuts.id)
    assert repo.get_category(conn, pinyons.id) == IngredientCategory(pinyons.id, 'Pinyons', nuts.id)
    assert repo.get_category(conn, nuts.id) == IngredientCategory(nuts.id, 'Tree nuts', None)


def test_list_categories_includes_created_ones_ordered_by_name_key(conn):
    add_category(conn, 'zz Preserves')
    add_category(conn, 'aa Preserves')
    names = [c.name for c in repo.list_categories(conn)]
    assert names.index('aa Preserves') < names.index('zz Preserves')
    assert names == sorted(names, key=str.casefold)


def test_duplicate_category_name_is_refused(conn):
    add_category(conn, 'Tree nuts')
    with pytest.raises(NameTakenError, match='Tree nuts'):
        add_category(conn, 'TREE NUTS')


def test_blank_category_name_is_invalid(conn):
    with pytest.raises(InvalidFieldError) as info:
        add_category(conn, '​ ')
    assert info.value.loc == ('name',)


def test_unknown_parent_is_invalid(conn):
    with pytest.raises(InvalidFieldError) as info:
        add_category(conn, 'Tree nuts', parent_id=new_id())
    assert info.value.loc == ('parent_id',)


def test_update_category_renames_and_moves_it(conn):
    preserves = add_category(conn, 'Preserves')
    pantry = add_category(conn, 'Pantry')
    updated = repo.update_category(conn, IngredientCategory(preserves.id, 'Jams', pantry.id))
    assert repo.get_category(conn, preserves.id) == updated == IngredientCategory(preserves.id, 'Jams', pantry.id)


def test_category_cannot_become_its_own_parent(conn):
    nuts = add_category(conn, 'Tree nuts')
    with pytest.raises(CycleError):
        repo.update_category(conn, IngredientCategory(nuts.id, 'Tree nuts', nuts.id))


def test_category_cannot_move_under_its_own_descendant(conn):
    # a > b > c; making c the parent of a would close the loop a > b > c > a.
    a = add_category(conn, 'Level a')
    b = add_category(conn, 'Level b', parent_id=a.id)
    c = add_category(conn, 'Level c', parent_id=b.id)
    with pytest.raises(CycleError, match='Level c'):
        repo.update_category(conn, IngredientCategory(a.id, 'Level a', c.id))
    assert repo.get_category(conn, a.id).parent_id is None


def test_category_may_move_under_a_sibling_branch(conn):
    root = add_category(conn, 'Root pantry')
    left = add_category(conn, 'Left shelf', parent_id=root.id)
    right = add_category(conn, 'Right shelf', parent_id=root.id)
    moved = repo.update_category(conn, IngredientCategory(left.id, 'Left shelf', right.id))
    assert moved.parent_id == right.id


def test_delete_category_with_ingredients_is_refused(conn):
    nuts = add_category(conn, 'Tree nuts')
    add_ingredient(conn, 'Pinyon', category_id=nuts.id)
    with pytest.raises(InUseError, match=r"'Tree nuts' still has 1 ingredient\(s\) and 0 subcategory"):
        repo.delete_category(conn, nuts.id)
    assert repo.get_category(conn, nuts.id) == nuts


def test_delete_category_with_subcategories_is_refused(conn):
    nuts = add_category(conn, 'Tree nuts')
    add_category(conn, 'Pinyons', parent_id=nuts.id)
    with pytest.raises(InUseError, match=r'0 ingredient\(s\) and 1 subcategory'):
        repo.delete_category(conn, nuts.id)


def test_delete_unused_category(conn):
    nuts = add_category(conn, 'Tree nuts')
    repo.delete_category(conn, nuts.id)
    with pytest.raises(NotFoundError):
        repo.get_category(conn, nuts.id)


def test_missing_category_raises_not_found(conn):
    with pytest.raises(NotFoundError):
        repo.get_category(conn, new_id())
    with pytest.raises(NotFoundError):
        repo.update_category(conn, IngredientCategory(new_id(), 'Ghost'))
    with pytest.raises(NotFoundError):
        repo.delete_category(conn, new_id())


def test_conflicts_share_one_base_class():
    for error in (NameTakenError, InUseError, CycleError):
        assert issubclass(error, ConflictError)


# ---- inside a caller's transaction ----


def test_write_inside_a_callers_transaction_is_undone_with_it(conn):
    with pytest.raises(RuntimeError), db.transaction(conn):
        add_category(conn, 'Dried fruit')
        add_ingredient(conn, 'Candied angelica')
        raise RuntimeError('the larger save failed')
    assert repo.find_ingredient(conn, 'Candied angelica') is None
    assert all(c.name != 'Dried fruit' for c in repo.list_categories(conn))


def test_refused_write_inside_a_callers_transaction_leaves_the_rest_of_it(conn):
    with db.transaction(conn):
        kept = add_ingredient(conn, 'Candied angelica')
        with pytest.raises(NameTakenError):
            add_ingredient(conn, 'candied ANGELICA', aliases=('angelica stems',))
        assert conn.in_transaction
    assert repo.get_ingredient(conn, kept.id) == kept
    assert repo.find_ingredient(conn, 'angelica stems') is None


# ---- "Depends" (#234) ----


def test_a_depends_flag_is_stored_as_depends_and_read_back(conn):
    flags = {'dairy': False, 'soy': False, 'gluten': False}
    stored = add_ingredient(conn, 'Test dark chocolate', flags=flags, depends=frozenset({'dairy', 'soy'}))
    rows = conn.execute('SELECT flag, value FROM ingredient_flag WHERE ingredient_id = ?', (stored.id,)).fetchall()
    assert sorted(tuple(row) for row in rows) == [('dairy', 'depends'), ('gluten', 'no'), ('soy', 'depends')]
    assert dict(stored.flags) == flags
    assert stored.depends == {'dairy', 'soy'}
    # An update that leaves it out records a plain no.
    plain = repo.update_ingredient(conn, Ingredient(stored.id, stored.name, flags=flags))
    assert (dict(plain.flags), plain.depends) == (flags, frozenset())


def test_depends_beside_an_animal_flag_saves_with_animal_derived_no(conn):
    # Depends reads no, so no save rule is broken: animal_derived may stay no beside it.
    flags = {'dairy': False, 'animal_derived': False}
    stored = add_ingredient(conn, 'Test margarine', flags=flags, depends=frozenset({'dairy'}))
    assert (dict(stored.flags), stored.depends) == (flags, {'dairy'})
