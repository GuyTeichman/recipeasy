"""The curated catalogue (#233): internally consistent, agreeing with the earlier seed, and best-case as reviewed.

Expected values are worked out by hand from the design doc's flag definitions and the author's best-case rule
(AGENTS.md rule 7), not read back from the module.
"""

import re
import shutil
from collections import Counter
from dataclasses import replace

import pytest

from recipeasy import db
from recipeasy.curated_catalogue import CATEGORIES, CATEGORY_FLAGS, INGREDIENTS, SEEDED_EARLIER, implied_flags
from recipeasy.domain.derived_tags import FLAG_KEYS, FlaggedIngredient, derive
from recipeasy.domain.names import name_key
from recipeasy.services import curated_seed

ANIMAL = ('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'dairy', 'egg')
UUID4 = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$')
BY_NAME = {entry.name: entry for entry in INGREDIENTS}


def flags(name: str) -> dict[str, bool]:
    return dict(BY_NAME[name].flags)


def test_the_list_is_about_200_ingredients():
    assert 190 <= len(INGREDIENTS) <= 240


@pytest.mark.parametrize('entry', INGREDIENTS, ids=lambda e: e.name)
def test_every_flag_is_yes_no_or_deliberately_unknown(entry):
    assert entry.yes <= set(FLAG_KEYS)
    assert entry.unknown <= set(FLAG_KEYS)
    assert not entry.yes & entry.unknown
    # Every flag is recorded except the ones named unknown.
    assert set(entry.flags) | entry.unknown == set(FLAG_KEYS)
    assert {key for key, value in entry.flags.items() if value} == entry.yes


@pytest.mark.parametrize('entry', INGREDIENTS, ids=lambda e: e.name)
def test_animal_flags_imply_animal_derived(entry):
    found = entry.flags
    if any(found.get(flag) for flag in ANIMAL):
        assert found['animal_derived'] is True
    if found.get('animal_derived') is False:
        assert not any(found.get(flag) for flag in ANIMAL)
    # The design doc: shellfish are never kosher, whatever the sourcing.
    if found.get('shellfish'):
        assert found['not_kosher'] is True


def test_ids_are_unique_uuid4s():
    ids = [entry.id for entry in INGREDIENTS] + [category.id for category in CATEGORIES.values()]
    assert len(ids) == len(set(ids))
    assert all(UUID4.match(found) for found in ids)


def test_no_name_or_alias_repeats_anywhere_in_the_list():
    keys = Counter(name_key(name) for entry in INGREDIENTS for name in (entry.name, *entry.aliases))
    assert [key for key, count in keys.items() if count > 1] == []
    assert all(name.strip() == name and name for entry in INGREDIENTS for name in (entry.name, *entry.aliases))


def test_categories_exist_and_parents_come_first():
    seen: set[str] = set()
    for key, category in CATEGORIES.items():
        assert category.key == key
        assert category.parent is None or category.parent in seen
        seen.add(key)
    assert {entry.category for entry in INGREDIENTS} - {''} <= set(CATEGORIES)
    assert len({name_key(category.name) for category in CATEGORIES.values()}) == len(CATEGORIES)


# ---- agreement with the catalogue as it was before 0026 ----


@pytest.fixture
def before_curated(tmp_path):
    """A fresh database migrated up to 0024: the seed catalogue the curated list must agree with."""
    shipped = tmp_path / 'migrations-before-curated'
    shipped.mkdir()
    for found in db.MIGRATIONS_DIR.glob('*.sql'):
        if int(found.name[:4]) < curated_seed.MIGRATION:
            shutil.copy(found, shipped / found.name)
    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    db.migrate(conn, shipped)
    yield conn
    conn.close()


def test_every_earlier_seeded_ingredient_is_in_the_list_under_its_id_name_and_category(before_curated):
    by_id = {entry.id: entry for entry in INGREDIENTS}
    category_ids = {category.id: key for key, category in CATEGORIES.items()}
    rows = before_curated.execute('SELECT id, name, category_id FROM ingredient').fetchall()
    assert {row['id'] for row in rows} == SEEDED_EARLIER
    for row in rows:
        entry = by_id[row['id']]
        assert entry.name == row['name']
        assert entry.category == category_ids.get(row['category_id'], '')
        seeded_aliases = {
            alias
            for (alias,) in before_curated.execute(
                'SELECT alias FROM ingredient_alias WHERE ingredient_id = ?', (row['id'],)
            )
        }
        assert seeded_aliases <= set(entry.aliases), entry.name


def test_the_list_agrees_with_every_certain_yes_the_catalogue_seeded(before_curated):
    by_id = {entry.id: entry for entry in INGREDIENTS}
    for ingredient_id, flag, value in before_curated.execute('SELECT ingredient_id, flag, value FROM ingredient_flag'):
        assert by_id[ingredient_id].flags.get(flag) == (value == 'yes'), (by_id[ingredient_id].name, flag)


def test_the_earlier_categories_keep_their_ids_names_and_parents(before_curated):
    stored = {
        row['id']: (row['name'], row['parent_id'])
        for row in before_curated.execute('SELECT * FROM ingredient_category')
    }
    for category in CATEGORIES.values():
        if category.id in stored:
            parent = CATEGORIES[category.parent].id if category.parent else None
            assert stored[category.id] == (category.name, parent)


# ---- the best case, as reviewed ----


def test_a_fact_that_holds_whatever_the_product_stays_yes():
    assert flags('Butter')['dairy'] is True
    assert flags('All-purpose flour')['gluten'] is True and flags('All-purpose flour')['chametz'] is True
    assert flags('Vanilla extract')['alcohol'] is True
    assert flags('Red wine')['alcohol'] is True
    assert flags('Gelatin powder')['slaughter_byproduct'] is True
    assert flags('Honey')['animal_derived'] is True
    assert flags('Pork')['not_kosher'] is True and flags('Pork')['not_halal'] is True
    assert flags('Red wine')['not_halal'] is True
    assert flags('Shrimp')['not_kosher'] is True


def test_the_best_case_records_no_where_a_suitable_product_exists():
    # Dark chocolate can be dairy free; kosher-species meat, fish, milk and eggs can be kosher.
    assert flags('Dark chocolate')['dairy'] is False
    for name in ('Beef', 'Salmon', 'Whole milk', 'Egg', 'Olive oil', 'Granulated sugar'):
        assert flags(name)['not_kosher'] is False, name
    assert flags('Beef')['not_halal'] is False
    # Matzah is wheat, but not chametz (the design doc).
    assert flags('Matzah meal') == {**dict.fromkeys(FLAG_KEYS, False), 'gluten': True}


def test_ambiguous_cases_are_left_unknown():
    assert {'meat', 'fish'} <= BY_NAME['Gelatin powder'].unknown
    assert 'kitniyot' in BY_NAME['Quinoa'].unknown
    assert {'chametz', 'kitniyot'} <= BY_NAME['Active dry yeast'].unknown
    assert 'not_halal' in BY_NAME['Shrimp'].unknown
    assert 'slaughter_byproduct' in BY_NAME['Parmesan'].unknown


def test_kitniyot_follows_the_ashkenazi_definition():
    for name in ('White rice', 'Cornstarch', 'Chickpeas', 'Peanuts', 'Tofu', 'Sesame seeds', 'Corn kernels'):
        assert flags(name)['kitniyot'] is True, name
    for name in ('Potato starch', 'All-purpose flour', 'Almonds', 'Apple'):
        assert flags(name)['kitniyot'] is False, name


# ---- derived tags of a recipe made only of curated ingredients ----


def tags_of(*names: str, kitniyot: bool = True) -> dict[str, str]:
    derived = derive([FlaggedIngredient(BY_NAME[name].flags) for name in names], kitniyot=kitniyot)
    return {**{key: found.value for key, found in derived.tags.items()}, 'label': derived.kosher_label}


def test_a_chocolate_cake_of_curated_ingredients_reads_as_worked_out_by_hand():
    found = tags_of(
        'All-purpose flour',
        'Granulated sugar',
        'Cocoa powder',
        'Egg',
        'Vegetable oil',
        'Baking soda',
        'Vanilla extract',
        'Water',
    )
    assert found == {
        'vegetarian': 'yes',  # no meat, fish, shellfish or slaughter by-product, all recorded
        'pescatarian': 'yes',
        'vegan': 'no',  # egg
        'gluten_free': 'no',  # wheat flour
        'dairy_free': 'yes',
        'egg_free': 'no',
        'peanut_free': 'yes',
        'tree_nut_free': 'yes',
        'soy_free': 'unknown',  # the vegetable oil's soy is unknown
        'sesame_free': 'yes',
        'fish_free': 'yes',
        'shellfish_free': 'yes',
        'alcohol_free': 'no',  # vanilla extract
        'kosher': 'yes',  # no meat with dairy or fish, nothing not kosher
        'kosher_for_passover': 'no',  # flour is chametz
        'halal': 'no',  # alcohol
        'label': 'parve',  # meat and dairy recorded no everywhere
    }


def test_swapping_in_olive_oil_makes_it_soy_free():
    found = tags_of('All-purpose flour', 'Granulated sugar', 'Cocoa powder', 'Egg', 'Olive oil', 'Water')
    assert found['soy_free'] == 'yes'
    assert found['alcohol_free'] == 'yes'
    assert found['halal'] == 'yes'


def test_a_flourless_passover_cake_reads_kosher_for_passover():
    # Dark chocolate, butter, sugar, eggs, ground almonds and potato starch: no chametz, no kitniyot.
    found = tags_of('Dark chocolate', 'Butter', 'Granulated sugar', 'Egg', 'Ground almonds', 'Potato starch')
    assert found['kosher_for_passover'] == 'yes'
    assert found['gluten_free'] == 'yes'
    assert found['tree_nut_free'] == 'no'
    assert found['label'] == 'dairy'
    # With cornstarch instead, it is kitniyot: no while the setting is on, yes with it off.
    swapped = ('Dark chocolate', 'Butter', 'Granulated sugar', 'Egg', 'Ground almonds', 'Cornstarch')
    assert tags_of(*swapped)['kosher_for_passover'] == 'no'
    assert tags_of(*swapped, kitniyot=False)['kosher_for_passover'] == 'yes'


def test_meat_with_dairy_fails_kosher():
    found = tags_of('Chicken breast', 'Butter', 'Salt')
    assert found['kosher'] == 'no'
    assert found['label'] == 'meat_and_dairy'


# ---- what a category implies (the ingredient form's prefill) ----


def test_every_category_has_a_mapping_that_keeps_the_animal_rule():
    assert set(CATEGORY_FLAGS) == set(CATEGORIES)
    for key, implied in CATEGORY_FLAGS.items():
        assert set(implied) <= set(FLAG_KEYS), key
        if any(implied.get(flag) for flag in ANIMAL):
            assert implied.get('animal_derived') is True, key
        if implied.get('animal_derived') is False:
            assert not any(implied.get(flag) for flag in ANIMAL), key


@pytest.mark.parametrize('entry', [e for e in INGREDIENTS if e.category], ids=lambda e: e.name)
def test_every_curated_ingredient_agrees_with_what_its_category_implies(entry):
    implied = CATEGORY_FLAGS[entry.category]
    assert {key: entry.flags.get(key) for key in implied} == dict(implied)


def test_the_mapping_says_what_the_author_asked_for():
    assert CATEGORY_FLAGS['dairy']['dairy'] is True and CATEGORY_FLAGS['dairy']['animal_derived'] is True
    assert {CATEGORY_FLAGS['dairy'][k] for k in ('meat', 'fish', 'shellfish')} == {False}
    assert CATEGORY_FLAGS['meat']['meat'] is True and CATEGORY_FLAGS['meat']['dairy'] is False
    # Vegetables: kitniyot stays unknown (corn, peas), as does anything a member could break.
    assert 'kitniyot' not in CATEGORY_FLAGS['vegetables']
    assert CATEGORY_FLAGS['vegetables']['gluten'] is False


def test_a_stored_category_finds_its_mapping_by_id_unless_renamed_then_by_name():
    vegetables = CATEGORIES['vegetables']
    assert implied_flags(vegetables.id, 'Vegetables') == CATEGORY_FLAGS['vegetables']
    assert implied_flags('3c1b8a8e-0000-4000-8000-000000000000', 'VEGETABLES') == CATEGORY_FLAGS['vegetables']
    assert implied_flags(vegetables.id, 'Odds and ends') == {}


# ---- "Depends" (#234): the no values that hold only with a suitable product ----

FINING = {'slaughter_byproduct', 'egg', 'dairy', 'animal_derived'}  # isinglass, gelatin, egg white, casein
STOCK = {'gluten', 'chametz', 'soy', 'kitniyot'}  # wheat, soy and maltodextrin in stock cubes
CHOCOLATE = {'dairy', 'animal_derived', 'soy', 'kitniyot'}  # milk solids, soy lecithin
APPROVED = {
    # The plan's first tier, as the author approved it on #234.
    'Dark chocolate': CHOCOLATE,
    'Chocolate chips': CHOCOLATE,
    'Powdered sugar': {'kitniyot'},  # cornstarch
    'Baking powder': {'kitniyot'},  # cornstarch
    'Margarine': {'dairy', 'animal_derived'},  # whey or buttermilk
    'Tamari': {'gluten', 'chametz'},  # often without wheat
    'Cheddar': {'slaughter_byproduct'},  # animal rennet
    'Mozzarella': {'slaughter_byproduct'},
    'Feta': {'slaughter_byproduct'},
    'Red wine': FINING,
    'White wine': FINING,
    'Beer': {'slaughter_byproduct', 'animal_derived'},  # isinglass
    # And from the second, white vinegar and stocks; not sugar's bone char.
    'White vinegar': {'chametz'},  # grain-distilled
    'Chicken stock': STOCK,
    'Vegetable stock': STOCK | {'dairy', 'animal_derived'},
}


def test_exactly_the_approved_entries_depend_on_the_product():
    assert {entry.name: set(entry.depends) for entry in INGREDIENTS if entry.depends} == APPROVED
    # 4 + 4 + 1 + 1 + 2 + 2 + 3 × 1 + 2 × 4 + 2, then 1 + 4 + 6.
    assert sum(len(entry.depends) for entry in INGREDIENTS) == 38


@pytest.mark.parametrize('entry', [e for e in INGREDIENTS if e.depends], ids=lambda e: e.name)
def test_a_depends_flag_is_a_no_and_an_animal_one_comes_with_animal_derived(entry):
    assert all(entry.flags[key] is False for key in entry.depends)
    assert {key: entry.values[key] for key in entry.depends} == dict.fromkeys(entry.depends, 'depends')
    if entry.depends & set(ANIMAL):
        assert 'animal_derived' in entry.depends or entry.flags['animal_derived'] is True


def test_values_reads_yes_no_or_depends_per_recorded_flag():
    chocolate = BY_NAME['Dark chocolate'].values
    assert (chocolate['dairy'], chocolate['gluten'], chocolate['soy']) == ('depends', 'no', 'depends')
    assert BY_NAME['Butter'].values['dairy'] == 'yes'
    assert 'soy' not in BY_NAME['Margarine'].values  # unknown: no value


def test_depends_on_a_flag_that_is_not_no_is_refused():
    with pytest.raises(ValueError, match='dairy'):
        replace(BY_NAME['Butter'], depends=frozenset({'dairy'}))
    with pytest.raises(ValueError, match='soy'):
        replace(BY_NAME['Margarine'], depends=frozenset({'soy'}))
