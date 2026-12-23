"""The seed catalogue (migrations 0003 and 0004): common baking ingredients with sourced densities and item weights.

Expected numbers are worked out here from the USDA FoodData Central portion each row cites
(grams for a US cup / tbsp / tsp), not read back from the migration.
"""

import dataclasses
import shutil
import uuid

import pytest
from before_curated import migrated_before_curated

from recipeasy import db
from recipeasy.domain.catalogue import Ingredient, ItemSize, ItemWeight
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


def test_seed_is_migrations_3_and_4(tmp_path):
    conn = db.connect(tmp_path / 'fresh.db')
    assert db.migrate(conn)[:4] == [1, 2, 3, 4]  # later migrations add no ingredients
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


def us_only(ingredient: Ingredient) -> dict:
    """The ingredient's US weights; 0013 added EU ones beside them (tests/test_region_schema.py)."""
    return {key: weight for key, weight in ingredient.item_weights.items() if key[1] == 'us'}


def test_egg_uses_usda_us_sizes_for_the_edible_portion(conn):
    egg = seeded(conn, 'Egg')
    assert {size: w.weight_g for size, w in us_only(egg).items()} == {
        (ItemSize.S, 'us'): 38.0,
        (ItemSize.M, 'us'): 44.0,
        (ItemSize.L, 'us'): 50.0,
        (ItemSize.XL, 'us'): 56.0,
    }
    assert egg.item_weights[ItemSize.L, 'us'] == ItemWeight(
        50.0, 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): 1 large = 50 g'
    )
    assert egg.default_item_size is ItemSize.L
    assert not any(size is ItemSize.EACH for size, _ in egg.item_weights)


def test_egg_white_and_yolk_are_separate_ingredients_with_a_us_large_weight_only(conn):
    white, yolk = seeded(conn, 'Egg white'), seeded(conn, 'Egg yolk')
    assert us_only(white) == {
        (ItemSize.L, 'us'): ItemWeight(
            33.0, 'USDA FoodData Central, SR Legacy FDC ID 172183 (Egg, white, raw, fresh): 1 large = 33 g'
        )
    }
    assert us_only(yolk) == {
        (ItemSize.L, 'us'): ItemWeight(
            17.0, 'USDA FoodData Central, SR Legacy FDC ID 172184 (Egg, yolk, raw, fresh): 1 large = 17 g'
        )
    }
    assert len({white.id, yolk.id, seeded(conn, 'Egg').id}) == 3
    # Large is their only US weight, so it is also their default: an unsized "4 egg whites" must use it.
    assert white.default_item_size is ItemSize.L
    assert yolk.default_item_size is ItemSize.L


@pytest.mark.parametrize(
    ('name', 'region', 'count', 'grams'),
    [
        ('Egg white', 'us', 4, 4 * 33),  # USDA: 1 large egg white = 33 g
        ('Egg yolk', 'us', 3, 3 * 17),  # USDA: 1 large egg yolk = 17 g
        ('Egg', 'us', 2, 2 * 50),  # USDA: 1 large egg = 50 g
        ('Egg white', 'eu', 4, 4 * 40),  # EU large egg 60 g x 33/50 = 39.6 -> 40 g
        ('Egg yolk', 'eu', 3, 3 * 20),  # 60 g x 17/50 = 20.4 -> 20 g
        ('Egg', 'eu', 2, 2 * 60),  # EU large: band midpoint 68 g x 0.88 = 59.84 -> 60 g
    ],
)
def test_unsized_count_line_converts_to_grams_through_the_default_size(conn, name, region, count, grams):
    ingredient = seeded(conn, name)
    line = IngredientLine(id='line-1', position=1, quantity=count, unit='piece', ingredient_id=ingredient.id)
    assert line.item_size is None  # the recipe names no size
    weight = ingredient.weight_per_item(line.item_size, region)
    normalised = normalise(Quantity(line.quantity, get_unit(line.unit)), weight_per_item=weight)
    assert normalised == Quantity(grams, GRAM)


def test_leavening_is_set_on_leavening_agents_only(conn):
    leavening = {i.name for i in repo.list_ingredients(conn) if i.leavening}
    assert leavening == {'Baking soda', 'Baking powder', 'Active dry yeast'}


def test_only_yes_flags_were_seeded_before_the_curated_catalogue(tmp_path):
    # 0011 seeded a few certain yes values; every other flag read unknown until the curated catalogue (#233)
    # recorded the best case (tests/test_curated_migration.py).
    conn = migrated_before_curated(tmp_path)
    assert conn.execute("SELECT count(*) FROM ingredient_flag WHERE value <> 'yes'").fetchone()[0] == 0
    assert dict(seeded(conn, 'Butter').flags) == {'dairy': True, 'animal_derived': True}
    assert dict(seeded(conn, 'Granulated sugar').flags) == {}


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


def test_ids_are_fixed_across_installs(conn, tmp_path, every_database_migrated):
    # Two installs that each ran the migrations: a copy would have the same ids whatever they do.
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


# --- migration 0004: more common baking ingredients ---------------------------------------------


def migrated_to_version_3(tmp_path):
    """A database migrated with only the migrations that had shipped by version 3."""
    shipped = tmp_path / 'migrations-v3'
    shipped.mkdir()
    for path in sorted(db.MIGRATIONS_DIR.glob('000[123]_*.sql')):
        shutil.copy(path, shipped / path.name)
    conn = db.connect(tmp_path / 'v3.db')
    assert db.migrate(conn, shipped) == [1, 2, 3]
    return conn


def migrate_to_version_4(conn, tmp_path):
    """Apply 0004 alone to the database `migrated_to_version_3` made; return the versions applied."""
    shipped = tmp_path / 'migrations-v3'
    shutil.copy(next(db.MIGRATIONS_DIR.glob('0004_*.sql')), shipped)
    return db.migrate(conn, shipped)


def id_of(conn, key: str) -> str | None:
    """The id of the ingredient with this name key, read in plain SQL: today's repository reads columns v3 lacks."""
    row = conn.execute('SELECT id FROM ingredient WHERE name_key = ?', (key,)).fetchone()
    return row[0] if row else None


def insert_ingredient(conn, name: str, *, aliases=(), density=None, density_source=None) -> str:
    """An ingredient added in plain SQL, as version 3 stored it."""
    ingredient_id = str(uuid.uuid4())
    conn.execute(
        'INSERT INTO ingredient (id, name, name_key, density_g_per_ml, density_source) VALUES (?, ?, ?, ?, ?)',
        (ingredient_id, name, name_key(name), density, density_source),
    )
    conn.executemany(
        'INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES (?, ?, ?)',
        [(name_key(alias), alias, ingredient_id) for alias in aliases],
    )
    return ingredient_id


@pytest.mark.parametrize(
    ('name', 'grams', 'volume_ml', 'fdc_id'),
    [
        # Each: the USDA SR Legacy portion's grams over the US volume it names.
        ('White chocolate', 170, US_CUP_ML, 167571),  # 1 cup chips = 170 g
        ('Evaporated milk', 252, US_CUP_ML, 171276),
        ('Sweetened condensed milk', 306, US_CUP_ML, 171275),
        ('Sweetened shredded coconut', 93, US_CUP_ML, 168586),  # 1 cup, shredded
        ('Coconut milk', 226, US_CUP_ML, 170173),  # canned
        ('Pecans', 109, US_CUP_ML, 170182),  # 1 cup, chopped
        ('Walnuts', 117, US_CUP_ML, 170187),  # 1 cup, chopped
        ('Hazelnuts', 115, US_CUP_ML, 170581),  # 1 cup, chopped
        ('Almonds', 143, US_CUP_ML, 170567),  # 1 cup, whole
        ('Peanut butter', 258, US_CUP_ML, 174266),
        ('Corn syrup', 341, US_CUP_ML, 168837),  # light
        ('Instant coffee', 1, US_TSP_ML, 171893),
        ('Shortening', 205, US_CUP_ML, 173584),
        ('Vegetable oil', 218, US_CUP_ML, 172370),
        ('Ground nutmeg', 7, US_TBSP_ML, 171326),
        ('Ground ginger', 5.2, US_TBSP_ML, 170926),
        ('Lemon juice', 244, US_CUP_ML, 167747),
        ('Orange juice', 248, US_CUP_ML, 169098),
        ('Lemon zest', 6, US_TBSP_ML, 167749),  # USDA: lemon peel, raw
        ('Orange zest', 6, US_TBSP_ML, 169103),  # USDA: orange peel, raw
    ],
)
def test_added_density_is_the_usda_portion_over_its_volume(conn, name, grams, volume_ml, fdc_id):
    ingredient = seeded(conn, name)
    assert ingredient.density_g_per_ml == pytest.approx(grams / volume_ml, abs=0.0005)
    assert f'USDA FoodData Central, SR Legacy FDC ID {fdc_id} (' in ingredient.density_source
    assert f'= {grams:g} g' in ingredient.density_source


def test_a_few_added_densities_by_hand(conn):
    # 170 g / 236.588 ml = 0.71855 -> 0.719;
    # 341 g / 236.588 ml = 1.44132 -> 1.441; 1 g / 4.92892 ml = 0.20288 -> 0.203
    assert seeded(conn, 'White chocolate').density_g_per_ml == 0.719
    assert seeded(conn, 'Corn syrup').density_g_per_ml == 1.441
    assert seeded(conn, 'Instant coffee').density_g_per_ml == 0.203


@pytest.mark.parametrize(
    'name',
    [
        # USDA SR Legacy has no volume portion for these (or no entry at all): unknown, never guessed.
        'Desiccated coconut',  # unsweetened: USDA gives 1 oz only
        'Almond flour',
        'Mascarpone',
        'Instant espresso powder',
        'Almond extract',
        'Mint extract',
        'Pandan leaves',
    ],
)
def test_added_ingredient_without_usda_volume_data_has_unknown_density(conn, name):
    ingredient = seeded(conn, name)
    assert ingredient.density_g_per_ml is None
    assert ingredient.density_source is None
    assert dict(ingredient.item_weights) == {}


@pytest.mark.parametrize(
    ('name', 'fdc_id', 'description'),
    [
        ('Butter', 173430, 'Butter, without salt'),
        ('Salted butter', 173410, 'Butter, salted'),
    ],
)
def test_a_stick_of_butter_is_the_usda_stick_portion(conn, name, fdc_id, description):
    butter = seeded(conn, name)
    assert dict(butter.item_weights) == {
        (ItemSize.EACH, None): ItemWeight(
            113.0, f'USDA FoodData Central, SR Legacy FDC ID {fdc_id} ({description}): 1 stick = 113 g'
        )
    }
    # An unsized count of butter ("2 sticks") uses EACH: 2 x 113 g.
    assert butter.weight_per_item(None) == 113.0
    assert normalise(Quantity(2, get_unit('piece')), weight_per_item=butter.weight_per_item(None)) == Quantity(
        226, GRAM
    )
    # Its density is untouched: 227 g per US cup.
    assert butter.density_g_per_ml == 0.959


def test_an_envelope_of_gelatin_is_the_usda_envelope_portion(conn):
    gelatin = seeded(conn, 'Gelatin powder')
    # USDA's "1 envelope (1 tbsp)" is a nominal label: a real envelope is about 2.25-2.5 tsp, so a
    # density from it would be about 20 % low. The envelope weight stands; the density is unknown.
    assert gelatin.density_g_per_ml is None
    assert gelatin.density_source is None
    assert dict(gelatin.item_weights) == {
        (ItemSize.EACH, None): ItemWeight(
            7.0,
            'USDA FoodData Central, SR Legacy FDC ID 169599 (Gelatins, dry powder, unsweetened): '
            '1 envelope (1 tbsp) = 7 g',
        )
    }


@pytest.mark.parametrize(
    ('alias', 'name'),
    [
        ('unflavored gelatin', 'Gelatin powder'),
        ('Unflavoured gelatin', 'Gelatin powder'),
        ('condensed milk', 'Sweetened condensed milk'),
        ('unsweetened coconut', 'Desiccated coconut'),
        ('pecan', 'Pecans'),
        ('filberts', 'Hazelnuts'),
        ('light corn syrup', 'Corn syrup'),
        ('vegetable shortening', 'Shortening'),
        ('nutmeg', 'Ground nutmeg'),
        ('lemon peel', 'Lemon zest'),
        ('orange peel', 'Orange zest'),
        ('espresso powder', 'Instant espresso powder'),
        ('pandan', 'Pandan leaves'),
    ],
)
def test_added_aliases_find_the_seeded_ingredient(conn, alias, name):
    assert seeded(conn, alias).name == name


def test_added_ingredients_sit_in_their_categories(conn):
    categories = {c.name: c for c in repo.list_categories(conn)}
    assert categories['Fruit'].parent_id is None
    assert categories['Gelling agents'].parent_id is None
    expected = {
        'White chocolate': 'Chocolate and cocoa',
        'Gelatin powder': 'Gelling agents',
        'Evaporated milk': 'Milk',
        'Coconut milk': 'Nuts',
        'Pecans': 'Nuts',
        'Mascarpone': 'Cheese',
        'Corn syrup': 'Sugars and syrups',
        'Vegetable oil': 'Oils',
        'Ground ginger': 'Spices',
        'Lemon juice': 'Fruit',
        'Orange zest': 'Fruit',
        'Instant coffee': 'Flavourings',
        'Pandan leaves': 'Flavourings',
    }
    for name, category in expected.items():
        assert seeded(conn, name).category_id == categories[category].id, name


def test_ingredients_seeded_by_0003_are_not_duplicated(conn):
    # Requested again but already seeded: one entry each, still found by their common names.
    for name in ('Cream cheese', 'Sour cream', 'Buttermilk', 'Powdered sugar', 'Cornstarch', 'Cream of tartar'):
        assert conn.execute('SELECT count(*) FROM ingredient WHERE name_key = ?', (name_key(name),)).fetchone()[0] == 1
    assert seeded(conn, 'cinnamon').name == 'Ground cinnamon'
    assert seeded(conn, 'maple syrup').id == '505a1122-cc2d-4073-9ae8-532eee2a8dbe'
    assert seeded(conn, 'molasses').id == '4e9b180c-570f-4b0c-9567-e67c30bbeac9'


def test_added_ids_are_fixed(conn):
    assert seeded(conn, 'Pecans').id == '0d8ac26c-e7b8-4f9b-8b24-21f4ebdb2e61'
    assert seeded(conn, 'Pandan leaves').id == 'cba45dfb-afab-4a79-9c1b-c8643846b148'


def test_0004_applies_on_top_of_a_version_3_database(tmp_path):
    conn = migrated_to_version_3(tmp_path)
    assert id_of(conn, 'pecans') is None
    butter = id_of(conn, 'butter')
    assert (
        conn.execute('SELECT count(*) FROM ingredient_item_weight WHERE ingredient_id = ?', (butter,)).fetchone()[0]
        == 0
    )

    assert migrate_to_version_4(conn, tmp_path) == [4]
    assert db.schema_version(conn) == 4
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    db.migrate(conn)  # the later migrations, so today's repository can read it
    assert seeded(conn, 'Pecans').density_g_per_ml == 0.461  # 109 g / 236.588 ml = 0.46072
    assert seeded(conn, 'Butter').weight_per_item(None) == 113.0
    conn.close()


def test_0004_keeps_the_users_own_entries_made_under_version_3(tmp_path):
    # Under version 3 the user could already have catalogued some of these themselves, or deleted a
    # seeded one. 0004 must still apply, and must not overwrite, duplicate or re-create anything.
    conn = migrated_to_version_3(tmp_path)
    # Plain SQL, as version 3 made these: today's repository also reads and writes tables and columns
    # (variants, regions) that v3 lacks.
    mine = insert_ingredient(conn, 'Pecans', density=0.5, density_source='mine')
    canola = id_of(conn, 'canola oil')
    conn.execute(
        "INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES ('vegetable oil', 'vegetable oil', ?)",
        (canola,),
    )
    conn.execute(
        "INSERT INTO ingredient_category (id, name, name_key) VALUES (?, 'Fruit', 'fruit')", (str(uuid.uuid4()),)
    )
    conn.execute('DELETE FROM ingredient WHERE id = ?', (id_of(conn, 'salted butter'),))
    butter = id_of(conn, 'butter')
    conn.execute('DELETE FROM ingredient_item_weight WHERE ingredient_id = ?', (butter,))
    conn.execute(
        "INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g, source) VALUES (?, 'each', 110.0, ?)",
        (butter, 'my scale'),
    )

    assert migrate_to_version_4(conn, tmp_path) == [4]
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    db.migrate(conn)  # the later migrations, so today's repository can read it
    pecans = seeded(conn, 'Pecans')
    assert (pecans.id, pecans.density_g_per_ml, pecans.aliases) == (mine, 0.5, ())
    assert seeded(conn, 'vegetable oil').id == canola  # the user's alias wins over the seeded name
    assert conn.execute("SELECT count(*) FROM ingredient WHERE name_key = 'vegetable oil'").fetchone()[0] == 0
    fruit = [c for c in repo.list_categories(conn) if c.name == 'Fruit']
    assert len(fruit) == 1
    assert seeded(conn, 'Lemon juice').category_id == fruit[0].id  # filed in the user's own Fruit
    assert repo.find_ingredient(conn, 'Salted butter') is None
    assert seeded(conn, 'Butter').item_weights == {(ItemSize.EACH, None): ItemWeight(110.0, 'my scale')}
    conn.close()


def test_0004_skips_a_seeded_ingredient_whose_alias_the_user_already_has(tmp_path):
    # A v3 user with their own "Walnut", or a "Gelatin" alias, must not get a near-duplicate
    # seeded "Walnuts" or "Gelatin powder", nor that ingredient's other aliases and weights.
    conn = migrated_to_version_3(tmp_path)
    walnut = insert_ingredient(conn, 'Walnut')
    leaf = insert_ingredient(conn, 'Gelatine leaves', aliases=('Gelatin',))

    assert migrate_to_version_4(conn, tmp_path) == [4]
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    db.migrate(conn)  # the later migrations, so today's repository can read it
    assert repo.find_ingredient(conn, 'Walnuts') is None
    assert seeded(conn, 'walnut').id == walnut
    assert repo.find_ingredient(conn, 'Gelatin powder') is None
    assert repo.find_ingredient(conn, 'unflavored gelatin') is None
    assert seeded(conn, 'gelatin').id == leaf
    for seeded_id in ('fd25fab1-6671-481d-b14c-6d033075afe1', 'e3c330f1-3b13-4155-9d71-6cf8d48ec4f1'):
        assert conn.execute('SELECT count(*) FROM ingredient WHERE id = ?', (seeded_id,)).fetchone()[0] == 0
    assert seeded(conn, 'Pecans').id == '0d8ac26c-e7b8-4f9b-8b24-21f4ebdb2e61'  # the rest still seeds
    conn.close()


def test_0004_gives_no_stick_weight_to_a_seeded_butter_the_user_renamed(tmp_path):
    # The stick weight is for butter: a seeded row renamed to something else ("Ghee") keeps no 113 g.
    conn = migrated_to_version_3(tmp_path)
    # Plain SQL, as version 3 renamed it (today's repository also writes the variant table, which v3 lacks).
    conn.execute("UPDATE ingredient SET name = 'Ghee', name_key = 'ghee' WHERE id = ?", (id_of(conn, 'butter'),))

    assert migrate_to_version_4(conn, tmp_path) == [4]
    db.migrate(conn)  # the later migrations, so today's repository can read it
    assert seeded(conn, 'Ghee').item_weights == {}
    assert seeded(conn, 'Salted butter').weight_per_item(None) == 113.0
    conn.close()
