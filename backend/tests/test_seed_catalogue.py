"""The seed catalogue (migration 0003): common baking ingredients with sourced densities and item weights.

Expected numbers are worked out here from the USDA FoodData Central portion each row cites
(grams for a US cup / tbsp / tsp), not read back from the migration.
"""

import dataclasses

import pytest

from recipeasy import db
from recipeasy.domain.catalogue import ItemSize, ItemWeight
from recipeasy.domain.names import name_key
from recipeasy.domain.recipe import IngredientLine
from recipeasy.domain.units import GRAM, Quantity, get_unit, normalise
from recipeasy.repositories import catalogue as repo

US_CUP_ML = 236.5882365
US_TBSP_ML = US_CUP_ML / 16
US_TSP_ML = US_CUP_ML / 48


def seeded(conn, name):
    found = repo.find_ingredient(conn, name)
    assert found is not None, f'{name} is not seeded'
    return found


def test_seed_is_migration_3(tmp_path):
    conn = db.connect(tmp_path / 'fresh.db')
    assert db.migrate(conn) == [1, 2, 3]
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    conn.close()


@pytest.mark.parametrize(
    ('name', 'grams', 'volume_ml'),
    [
        ('All-purpose flour', 125, US_CUP_ML),
        ('Bread flour', 137, US_CUP_ML),
        ('Granulated sugar', 200, US_CUP_ML),
        ('Brown sugar', 220, US_CUP_ML),  # packed
        ('Butter', 227, US_CUP_ML),
        ('Whole milk', 244, US_CUP_ML),
        ('Honey', 339, US_CUP_ML),
        ('Cocoa powder', 86, US_CUP_ML),
        ('Baking soda', 4.6, US_TSP_ML),
        ('Baking powder', 4.6, US_TSP_ML),
        ('Active dry yeast', 12, US_TBSP_ML),
        ('Ground cinnamon', 7.8, US_TBSP_ML),
        ('Water', 1000, 1000),
    ],
)
def test_density_is_the_usda_portion_over_its_volume(conn, name, grams, volume_ml):
    ingredient = seeded(conn, name)
    assert ingredient.density_g_per_ml == pytest.approx(grams / volume_ml, abs=0.0005)
    assert 'USDA FoodData Central' in ingredient.density_source
    assert f'= {grams:g} g' in ingredient.density_source


def test_a_few_densities_by_hand(conn):
    # 125 g / 236.588 ml = 0.5283...; 1000 g / 1000 ml = 1; 4.6 g / 4.929 ml = 0.9333...
    assert seeded(conn, 'All-purpose flour').density_g_per_ml == 0.528
    assert seeded(conn, 'Water').density_g_per_ml == 1.0
    assert seeded(conn, 'Baking soda').density_g_per_ml == 0.933


def test_every_density_and_item_weight_has_a_source(conn):
    for ingredient in repo.list_ingredients(conn):
        if ingredient.density_g_per_ml is not None:
            assert ingredient.density_source, ingredient.name
        for size, weight in ingredient.item_weights.items():
            assert weight.source and 'USDA FoodData Central' in weight.source, (ingredient.name, size)


def test_egg_uses_usda_us_sizes_for_the_edible_portion(conn):
    egg = seeded(conn, 'Egg')
    assert {size: w.weight_g for size, w in egg.item_weights.items()} == {
        ItemSize.S: 38.0,
        ItemSize.M: 44.0,
        ItemSize.L: 50.0,
        ItemSize.XL: 56.0,
    }
    assert egg.item_weights[ItemSize.L] == ItemWeight(
        50.0, 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): 1 large = 50 g'
    )
    assert egg.default_item_size is ItemSize.L
    assert ItemSize.EACH not in egg.item_weights


def test_egg_white_and_yolk_are_separate_ingredients_with_a_large_weight_only(conn):
    white, yolk = seeded(conn, 'Egg white'), seeded(conn, 'Egg yolk')
    assert dict(white.item_weights) == {
        ItemSize.L: ItemWeight(
            33.0, 'USDA FoodData Central, SR Legacy FDC ID 172183 (Egg, white, raw, fresh): 1 large = 33 g'
        )
    }
    assert dict(yolk.item_weights) == {
        ItemSize.L: ItemWeight(
            17.0, 'USDA FoodData Central, SR Legacy FDC ID 172184 (Egg, yolk, raw, fresh): 1 large = 17 g'
        )
    }
    assert len({white.id, yolk.id, seeded(conn, 'Egg').id}) == 3
    # Large is their only weight, so it is also their default: an unsized "4 egg whites" must use it.
    assert white.default_item_size is ItemSize.L
    assert yolk.default_item_size is ItemSize.L


@pytest.mark.parametrize(
    ('name', 'count', 'grams'),
    [
        ('Egg white', 4, 4 * 33),  # USDA: 1 large egg white = 33 g
        ('Egg yolk', 3, 3 * 17),  # USDA: 1 large egg yolk = 17 g
        ('Egg', 2, 2 * 50),  # USDA: 1 large egg = 50 g
    ],
)
def test_unsized_count_line_converts_to_grams_through_the_default_size(conn, name, count, grams):
    ingredient = seeded(conn, name)
    line = IngredientLine(id='line-1', position=1, quantity=count, unit='piece', ingredient_id=ingredient.id)
    assert line.item_size is None  # the recipe names no size
    weight = ingredient.weight_per_item(line.item_size)
    normalised = normalise(Quantity(line.quantity, get_unit(line.unit)), weight_per_item=weight)
    assert normalised == Quantity(grams, GRAM)


def test_leavening_is_set_on_leavening_agents_only(conn):
    leavening = {i.name for i in repo.list_ingredients(conn) if i.leavening}
    assert leavening == {'Baking soda', 'Baking powder', 'Active dry yeast'}


def test_no_flags_are_seeded_so_every_flag_reads_unknown(conn):
    # The flag list awaits #11; seeding a 'no' would be a claim the data can't support (rule 7).
    assert conn.execute('SELECT count(*) FROM ingredient_flag').fetchone()[0] == 0
    assert conn.execute('SELECT count(*) FROM flag').fetchone()[0] == 0


def test_value_usda_does_not_give_is_left_unknown(conn):
    assert seeded(conn, 'Dark chocolate').density_g_per_ml is None
    assert seeded(conn, 'Dark chocolate').density_source is None


@pytest.mark.parametrize(
    ('alias', 'name'),
    [
        ('plain flour', 'All-purpose flour'),
        ('Icing sugar', 'Powdered sugar'),
        ('bicarbonate of soda', 'Baking soda'),
        ('Cornflour', 'Cornstarch'),
        ('self-raising flour', 'Self-rising flour'),
        ('unsalted butter', 'Butter'),
    ],
)
def test_common_aliases_find_the_seeded_ingredient(conn, alias, name):
    assert seeded(conn, alias).name == name


def test_stored_keys_are_the_domain_name_keys(conn):
    named = 'SELECT name, name_key FROM ingredient UNION ALL SELECT name, name_key FROM ingredient_category'
    for row in conn.execute(named):
        assert row['name_key'] == name_key(row['name'])
    for row in conn.execute('SELECT alias, alias_key FROM ingredient_alias'):
        assert row['alias_key'] == name_key(row['alias'])


def test_no_alias_collides_with_an_ingredient_name(conn):
    # The repository enforces this on every write (plan Q8); the seed bypasses it, so check here.
    clash = conn.execute('SELECT alias FROM ingredient_alias WHERE alias_key IN (SELECT name_key FROM ingredient)')
    assert clash.fetchall() == []


def test_seeded_rows_pass_the_repositorys_own_checks(conn):
    # Re-saving every seeded ingredient and category unchanged must not trip a name, alias or cycle check.
    for category in repo.list_categories(conn):
        assert repo.update_category(conn, category) == category
    for ingredient in repo.list_ingredients(conn):
        assert repo.update_ingredient(conn, ingredient) == ingredient


def test_categories_form_a_hierarchy(conn):
    categories = {c.name: c for c in repo.list_categories(conn)}
    assert categories['Butter'].parent_id == categories['Dairy'].id
    assert categories['Dairy'].parent_id is None
    assert seeded(conn, 'Butter').category_id == categories['Butter'].id
    assert seeded(conn, 'Ground almonds').category_id == categories['Nuts'].id


def test_ids_are_fixed_across_installs(conn, tmp_path):
    other = db.open_database(tmp_path / 'other-install')
    ids = {i.name: i.id for i in repo.list_ingredients(conn)}
    assert {i.name: i.id for i in repo.list_ingredients(other)} == ids
    assert ids['Egg'] == 'a3a6b963-6907-4629-95a0-320bde2fd067'
    assert ids['All-purpose flour'] == '6739b077-67da-449a-8c97-5a0254029b13'
    other.close()


def test_user_edits_and_deletions_survive_a_restart(tmp_path):
    conn = db.open_database(tmp_path)
    flour = seeded(conn, 'All-purpose flour')
    repo.delete_ingredient(conn, seeded(conn, 'Molasses').id)
    repo.update_ingredient(conn, dataclasses.replace(flour, density_g_per_ml=0.55, density_source='mine'))
    conn.close()

    reopened = db.open_database(tmp_path)
    assert repo.find_ingredient(reopened, 'Molasses') is None
    assert seeded(reopened, 'All-purpose flour').density_g_per_ml == 0.55
    reopened.close()
