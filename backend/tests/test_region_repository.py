"""Regions in the repositories (#67, PR 2): regional item weights stored, and lines weighed in their recipe's region.

State is built through the repositories' own operations on a really migrated database (seeded Egg included),
with invented recipes. Expected grams are worked out by hand from the plan's table: US egg S/M/L/XL 38/44/50/56 g,
EU egg M/L 51/60 g, no EU S or XL; Egg's default size is L.
"""

import uuid
from dataclasses import replace

import pytest

from recipeasy.domain.catalogue import Ingredient, ItemSize, ItemWeight
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.patch import parse_operations
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, variants
from recipeasy.repositories import recipes as repo

EGG = 'a3a6b963-6907-4629-95a0-320bde2fd067'
L, M = ItemSize.L, ItemSize.M


def new_id() -> str:
    return str(uuid.uuid4())


def egg_line(quantity, item_size=None, unit=None) -> IngredientLine:
    return IngredientLine(id=new_id(), position=0, quantity=quantity, unit=unit, item_size=item_size, ingredient_id=EGG)


def create(conn, title='Sponge fingers', **fields) -> Recipe:
    recipe = Recipe(id=new_id(), title=title, **fields)
    return repo.create_recipe(conn, recipe, minted_ids={item.id for item in (*recipe.lines, *recipe.steps)})


def update(conn, recipe: Recipe) -> Recipe:
    return repo.update_recipe(conn, recipe, minted_ids=set()).recipe


def grams(recipe: Recipe) -> list[tuple[float | None, str | None]]:
    return [(line.normalised_quantity, line.normalised_unit) for line in recipe.lines]


# ---- regional item weights ----


def test_regional_item_weights_are_stored_and_read_back_beside_region_free_ones(conn):
    weights = {
        (L, None): ItemWeight(70.0, 'invented, any region'),
        (M, 'us'): ItemWeight(55.0, 'invented US'),
        (M, 'eu'): ItemWeight(58.0),
    }
    created = catalogue.create_ingredient(conn, Ingredient(id=new_id(), name='Duck egg', item_weights=weights))
    assert dict(created.item_weights) == weights
    rows = conn.execute(
        'SELECT size, region, weight_g, source FROM ingredient_item_weight WHERE ingredient_id = ? ORDER BY rowid',
        (created.id,),
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        ('l', None, 70.0, 'invented, any region'),
        ('m', 'us', 55.0, 'invented US'),
        ('m', 'eu', 58.0, None),
    ]


def test_update_replaces_regional_weights_too(conn):
    created = catalogue.create_ingredient(
        conn, Ingredient(id=new_id(), name='Duck egg', item_weights={(M, 'us'): ItemWeight(55.0)})
    )
    stored = catalogue.update_ingredient(conn, replace(created, item_weights={(M, 'eu'): ItemWeight(58.0)}))
    assert dict(stored.item_weights) == {(M, 'eu'): ItemWeight(58.0)}
    assert dict(catalogue.get_ingredient(conn, created.id).item_weights) == {(M, 'eu'): ItemWeight(58.0)}


# ---- a recipe's region ----


def test_region_and_region_inferred_are_stored_on_create_and_update(conn):
    created = create(conn, region='eu', region_inferred=True)
    assert (created.region, created.region_inferred) == ('eu', True)
    assert repo.get_recipe(conn, created.id) == created
    edited = update(conn, replace(created, region='us', region_inferred=False))
    assert (edited.region, edited.region_inferred) == ('us', False)
    cleared = update(conn, replace(edited, region=None))
    assert (cleared.region, cleared.region_inferred) == (None, False)
    assert repo.get_recipe(conn, created.id) == cleared


def test_a_new_recipe_has_no_region_and_is_not_inferred(conn):
    created = create(conn)
    assert (created.region, created.region_inferred) == (None, False)


@pytest.mark.parametrize(
    ('region', 'line', 'expected'),
    [
        ('us', egg_line(3, 'l'), (150.0, 'g')),  # 3 x 50 g
        ('eu', egg_line(3, 'l'), (180.0, 'g')),  # 3 x 60 g
        ('eu', egg_line(2, 'm', 'eggs'), (102.0, 'g')),  # 2 x 51 g
        ('us', egg_line(2, 'm', 'eggs'), (88.0, 'g')),  # 2 x 44 g
        ('eu', egg_line(2), (120.0, 'g')),  # unsized: Egg's default L, 2 x 60 g
        ('eu', egg_line(1, 'xl'), (None, None)),  # no EU XL: unknown, never the US 56 g
        (None, egg_line(2, 'l'), (None, None)),  # region unknown: which large egg is unknown
        (None, egg_line(100, None, 'g'), (100.0, 'g')),  # a typed weight needs no region
    ],
)
def test_saving_weighs_counted_eggs_in_the_recipes_region(conn, region, line, expected):
    created = create(conn, region=region, lines=(line,))
    assert grams(created) == [expected]
    assert grams(repo.get_recipe(conn, created.id)) == [expected]


def test_changing_the_region_reweighs_the_lines(conn):
    cake = create(conn, 'Victoria sponge', region='eu', lines=(egg_line(3, 'l'), egg_line(100, unit='g')))
    assert grams(cake) == [(180.0, 'g'), (100.0, 'g')]  # 3 x 60 g; typed grams
    as_us = update(conn, replace(cake, region='us'))
    assert grams(as_us) == [(150.0, 'g'), (100.0, 'g')]  # 3 x 50 g
    unknown = update(conn, replace(as_us, region=None))
    assert grams(unknown) == [(None, None), (100.0, 'g')]
    assert grams(repo.get_recipe(conn, cake.id)) == [(None, None), (100.0, 'g')]


def test_a_catalogue_edit_reweighs_each_line_in_its_own_recipes_region(conn):
    eu = create(conn, 'EU sponge', region='eu', lines=(egg_line(3, 'l'),))
    us = create(conn, 'US sponge', region='us', lines=(egg_line(3, 'l'),))
    unknown = create(conn, 'Old sponge', lines=(egg_line(3, 'l'),))
    egg = catalogue.get_ingredient(conn, EGG)
    weights = dict(egg.item_weights)
    weights[L, 'eu'] = ItemWeight(62.0, 'my EU large')

    catalogue.update_ingredient(conn, replace(egg, item_weights=weights))

    assert grams(repo.get_recipe(conn, eu.id)) == [(186.0, 'g')]  # 3 x 62 g
    assert grams(repo.get_recipe(conn, us.id)) == [(150.0, 'g')]  # 3 x 50 g, unchanged
    assert grams(repo.get_recipe(conn, unknown.id)) == [(None, None)]


def test_a_count_too_large_to_weigh_is_refused_in_a_region_and_kept_unweighed_without_one(conn):
    # 1e307 x 60 g = 6e308 g, beyond the largest float (about 1.8e308). With the region unknown there are no grams.
    with pytest.raises(InvalidFieldError, match='too large') as error:
        create(conn, region='eu', lines=(egg_line(1e307, 'l'),))
    assert error.value.loc == ('lines', 0, 'quantity')
    created = create(conn, lines=(egg_line(1e307, 'l'),))
    assert grams(created) == [(None, None)]


def test_a_variant_line_is_weighed_in_its_bases_region(conn):
    base = create(conn, 'EU sponge', region='eu')
    huge = {
        'op': 'add_line',
        'after_line_id': None,
        'line': {'id': new_id(), 'quantity': 1e307, 'item_size': 'l', 'ingredient_id': EGG},
    }
    with pytest.raises(InvalidFieldError, match='too large') as error:
        variants.create_variant(
            conn, Variant(id=new_id(), base_recipe_id=base.id, name='Rich', operations=parse_operations([huge], 1))
        )
    assert error.value.loc == ('operations', 0, 'line', 'quantity')
    unknown = create(conn, 'Old sponge')
    created = variants.create_variant(
        conn, Variant(id=new_id(), base_recipe_id=unknown.id, name='Rich', operations=parse_operations([huge], 1))
    )
    assert created.base_recipe_id == unknown.id
