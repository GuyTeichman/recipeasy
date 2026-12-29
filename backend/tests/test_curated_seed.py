"""Filling flags from the curated catalogue (#233): the seed 0026 applies, and the cook's own ingredients.

Starting states are a database migrated to version 24 (before the curated catalogue), changed the way the cook
would have changed it then: through the repository, as the app saves. Expected values are worked out by hand.
"""

import shutil
import uuid

import pytest

from recipeasy import db
from recipeasy.curated_catalogue import INGREDIENTS
from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.derived_tags import FLAG_KEYS
from recipeasy.repositories import catalogue as repo
from recipeasy.services import curated_seed

BY_NAME = {entry.name: entry for entry in INGREDIENTS}
BUTTER = '0a74503f-86fa-47f7-8a36-a621bb45d106'
DARK_CHOCOLATE = '8cc60d06-7b86-49c3-a76c-fb9ab1f95107'
MINT_EXTRACT = '75faf705-8690-4b0a-80db-f9e63ece518f'
SALT = 'be21422c-776d-4669-9c6b-7eebef36f62b'


@pytest.fixture
def v24(tmp_path):
    """A database at version 24: the seed catalogue with only its certain yes values."""
    shipped = tmp_path / 'migrations-before-curated'
    shipped.mkdir()
    for found in db.MIGRATIONS_DIR.glob('*.sql'):
        if int(found.name[:4]) < curated_seed.MIGRATION:
            shutil.copy(found, shipped / found.name)
    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    db.migrate(conn, shipped)
    yield conn
    conn.close()


def stored_flags(conn, ingredient_id) -> dict[str, bool]:
    return dict(repo.get_ingredient(conn, ingredient_id).flags)


def own(conn, name, *, aliases=(), flags=None, plural=None) -> Ingredient:
    """Create one of the cook's own ingredients, as the app saves it."""
    return repo.create_ingredient(
        conn, Ingredient(str(uuid.uuid4()), name, aliases=tuple(aliases), flags=flags or {}, plural_name=plural)
    )


def edit(conn, ingredient_id, **changes) -> Ingredient:
    from dataclasses import replace

    return repo.update_ingredient(conn, replace(repo.get_ingredient(conn, ingredient_id), **changes))


# ---- the seed (0026's rules, as the import's catch-up applies them) ----


def test_the_seed_adds_the_curated_ingredients_with_every_flag(v24):
    curated_seed.seed_curated(v24)
    tahini = repo.find_ingredient(v24, 'Tahini')
    assert tahini is not None and tahini.id == BY_NAME['Tahini'].id
    assert dict(tahini.flags) == {**dict.fromkeys(FLAG_KEYS, False), 'sesame': True, 'kitniyot': True}
    assert set(tahini.aliases) == {'tahina', 'sesame paste', 'טחינה', 'טחינה גולמית'}
    assert repo.get_category(v24, tahini.category_id).name == 'Seeds'
    # Every curated ingredient is there, under its own id.
    ids = {row[0] for row in v24.execute('SELECT id FROM ingredient')}
    assert {entry.id for entry in INGREDIENTS} <= ids


def test_the_seed_fills_only_unknown_flags_and_keeps_the_cooks_values(v24):
    # The cook recorded dark chocolate as dairy (their brand), and salt's gluten as yes, before 0026.
    edit(v24, DARK_CHOCOLATE, flags={'dairy': True})
    edit(v24, SALT, flags={'gluten': True})
    curated_seed.seed_curated(v24)
    chocolate = stored_flags(v24, DARK_CHOCOLATE)
    assert chocolate['dairy'] is True  # the cook's, kept
    assert chocolate['animal_derived'] is True  # filled in by the save rule when the cook saved, never set to no
    assert chocolate['soy'] is False and chocolate['tree_nut'] is False  # unknown before: filled
    assert len(chocolate) == len(FLAG_KEYS)
    assert stored_flags(v24, SALT) == {**dict.fromkeys(FLAG_KEYS, False), 'gluten': True}
    # Butter's seeded yes values stand, and its unknowns are filled.
    assert stored_flags(v24, BUTTER) == {**dict.fromkeys(FLAG_KEYS, False), 'dairy': True, 'animal_derived': True}


def test_the_seed_never_fills_an_animal_flag_against_a_recorded_animal_derived_no(v24):
    # Honey recorded animal_derived no by hand in an older export is stale data; the seed does not contradict it
    # with a further animal flag, nor turn the cook's no into yes.
    v24.execute(
        "UPDATE ingredient_flag SET value = 'no' WHERE ingredient_id = ? AND flag = 'animal_derived'", (BUTTER,)
    )
    v24.execute("DELETE FROM ingredient_flag WHERE ingredient_id = ? AND flag = 'dairy'", (BUTTER,))
    curated_seed.seed_curated(v24)
    found = stored_flags(v24, BUTTER)
    assert found['animal_derived'] is False
    assert 'dairy' not in found  # left unknown rather than contradict the recorded no
    assert found['egg'] is False and found['gluten'] is False


def test_the_seed_fills_no_animal_flag_no_against_the_cooks_animal_derived_yes(v24):
    # The cook knows their sugar is refined with bone char: the catalogue's best case (animal_derived no) must not
    # fill meat, slaughter by-product and the rest as no, or a recipe with it would read vegetarian.
    sugar = BY_NAME['Granulated sugar'].id
    edit(v24, sugar, flags={'animal_derived': True})
    curated_seed.seed_curated(v24)
    found = stored_flags(v24, sugar)
    for key in ('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'dairy', 'egg'):
        assert key not in found, key
    assert found['animal_derived'] is True
    assert found['gluten'] is False and found['alcohol'] is False  # the rest is filled
    assert len(found) == len(FLAG_KEYS) - 6


def test_the_plan_fills_no_animal_flag_no_against_the_cooks_animal_derived_yes(v24):
    mine = own(v24, 'Caster sugar', flags={'animal_derived': True})  # theirs, before 0026: its seed skipped ours
    curated_seed.seed_curated(v24)
    [fill] = [f for f in curated_seed.plan_fills(v24).fills if f.ingredient_id == mine.id]
    assert not {'meat', 'fish', 'shellfish', 'slaughter_byproduct', 'dairy', 'egg'} & set(fill.flags)
    assert fill.flags['gluten'] is False


def test_the_seed_skips_a_renamed_catalogue_ingredient(v24):
    edit(v24, SALT, name='Smoked salt')
    curated_seed.seed_curated(v24)
    assert stored_flags(v24, SALT) == {}
    assert repo.get_ingredient(v24, SALT).name == 'Smoked salt'


def test_the_seed_never_adds_back_an_earlier_seed_the_cook_deleted(v24):
    repo.delete_ingredient(v24, MINT_EXTRACT)
    curated_seed.seed_curated(v24)
    assert v24.execute('SELECT 1 FROM ingredient WHERE id = ?', (MINT_EXTRACT,)).fetchone() is None


def test_the_seed_skips_a_new_ingredient_whose_name_or_alias_the_cook_has(v24):
    mine = own(v24, 'Tahini', flags={'sesame': True})  # their own, with only sesame recorded
    paste = own(v24, 'Sesame spread', aliases=('tahina',))
    lemon = own(v24, 'Lemons (mine)', plural='lemons')
    curated_seed.seed_curated(v24)
    # Never merged: their entries are untouched, and the curated ones are not added.
    assert stored_flags(v24, mine.id) == {'sesame': True}
    assert repo.get_ingredient(v24, paste.id).aliases == ('tahina',)
    assert v24.execute('SELECT 1 FROM ingredient WHERE id = ?', (BY_NAME['Tahini'].id,)).fetchone() is None
    assert v24.execute('SELECT 1 FROM ingredient WHERE id = ?', (BY_NAME['Lemon'].id,)).fetchone() is None
    assert repo.get_ingredient(v24, lemon.id).plural_name == 'lemons'
    # Others go in as usual.
    assert repo.find_ingredient(v24, 'Halva') is not None


def test_the_seed_adds_an_alias_to_a_catalogue_ingredient_only_when_it_is_free(v24):
    mine = own(v24, 'My sour cream', aliases=('שמנת חמוצה',))
    curated_seed.seed_curated(v24)
    assert repo.find_ingredient(v24, 'שמנת חמוצה').id == mine.id
    assert repo.find_ingredient(v24, 'גבינת שמנת').name == 'Cream cheese'


def test_the_seed_files_new_ingredients_under_the_cooks_category_of_the_same_name(v24):
    from recipeasy.domain.catalogue import IngredientCategory

    theirs = repo.create_category(v24, IngredientCategory(str(uuid.uuid4()), 'vegetables', None))
    curated_seed.seed_curated(v24)
    assert repo.find_ingredient(v24, 'Carrot').category_id == theirs.id
    assert v24.execute("SELECT count(*) FROM ingredient_category WHERE name_key = 'vegetables'").fetchone()[0] == 1


def test_the_seed_twice_changes_nothing_more(v24):
    curated_seed.seed_curated(v24)
    before = (
        v24.execute('SELECT count(*) FROM ingredient_flag').fetchone()[0],
        v24.execute('SELECT count(*) FROM ingredient').fetchone()[0],
    )
    curated_seed.seed_curated(v24)
    after = (
        v24.execute('SELECT count(*) FROM ingredient_flag').fetchone()[0],
        v24.execute('SELECT count(*) FROM ingredient').fetchone()[0],
    )
    assert before == after


# ---- filling the cook's own ingredients (the CLI's plan and apply) ----
# The cook's own entries were made before 0026, whose seed then skipped the curated ones they collide with.


def test_the_plan_matches_the_cooks_ingredients_by_name_or_alias_and_fills_only_unknowns(v24):
    tahini = own(v24, 'Raw tahini', aliases=('TAHINA',), flags={'sesame': True})
    noodles = own(v24, 'Wide egg noodles')  # no match: not a curated name or alias
    curated_seed.seed_curated(v24)
    plan = curated_seed.plan_fills(v24)
    by_id = {fill.ingredient_id: fill for fill in plan.fills}
    assert noodles.id not in by_id
    fill = by_id[tahini.id]
    assert fill.name == 'Raw tahini'
    assert fill.curated == 'Tahini'
    # sesame is the cook's already; everything else is filled: kitniyot yes, the rest no.
    assert dict(fill.flags) == {**{k: False for k in FLAG_KEYS if k != 'sesame'}, 'kitniyot': True}
    # Only the cook's entry has anything to fill: the seed filled the catalogue's.
    assert [fill.ingredient_id for fill in plan.fills] == [tahini.id]


def test_the_plan_skips_an_ingredient_matching_two_curated_entries(v24):
    both = own(v24, 'Sesame mix', aliases=('tahini', 'halva'))
    curated_seed.seed_curated(v24)
    plan = curated_seed.plan_fills(v24)
    assert both.id not in {fill.ingredient_id for fill in plan.fills}
    assert [(a.name, a.matches) for a in plan.ambiguous] == [('Sesame mix', ('Halva', 'Tahini'))]


def test_the_plan_leaves_out_an_ingredient_with_nothing_to_fill(v24):
    own(v24, 'Tahini', flags={'sesame': True, **{k: False for k in FLAG_KEYS if k != 'sesame'}})
    curated_seed.seed_curated(v24)
    assert curated_seed.plan_fills(v24).fills == ()


def test_the_plan_respects_the_animal_derived_rule(v24):
    # Stale data (an export from before the save rule): the cook's ghee records animal_derived = no.
    ghee = own(v24, 'Ghee')
    v24.execute(
        "INSERT INTO ingredient_flag (ingredient_id, flag, value) VALUES (?, 'animal_derived', 'no')", (ghee.id,)
    )
    curated_seed.seed_curated(v24)
    fill = {f.ingredient_id: f for f in curated_seed.plan_fills(v24).fills}[ghee.id]
    assert 'dairy' not in fill.flags  # left unknown rather than contradict the recorded no
    assert 'animal_derived' not in fill.flags
    assert fill.flags['egg'] is False


def test_applying_the_plan_writes_the_flags_and_rebuilds_the_derived_tags(v24):
    tahini = own(v24, 'Raw tahini', aliases=('tahina',), flags={'sesame': True})
    curated_seed.seed_curated(v24)
    v24.execute('UPDATE resolved_meta SET build_version = 0')
    written = curated_seed.apply_fills(v24, curated_seed.plan_fills(v24).fills)
    assert written == len(FLAG_KEYS) - 1
    assert stored_flags(v24, tahini.id) == {**dict.fromkeys(FLAG_KEYS, False), 'sesame': True, 'kitniyot': True}
    assert curated_seed.plan_fills(v24).fills == ()
    from recipeasy.repositories import resolved

    assert resolved.stored_build_version(v24) == resolved.BUILD_VERSION


def test_applying_never_overwrites_a_value_recorded_since_the_plan(v24):
    tahini = own(v24, 'Raw tahini', aliases=('tahina',))
    curated_seed.seed_curated(v24)
    plan = curated_seed.plan_fills(v24)
    edit(v24, tahini.id, flags={'kitniyot': False})  # the cook records a value after the preview
    curated_seed.apply_fills(v24, plan.fills)
    assert stored_flags(v24, tahini.id)['kitniyot'] is False
    assert stored_flags(v24, tahini.id)['sesame'] is True


# ---- "Depends" (#234) ----


def test_the_plan_fills_the_curated_depends_and_applying_writes_them(v24):
    # The cook's own chips, saved before the curated catalogue under its alias: 0026 skips the curated Chocolate chips
    # whole, and 0036 never touches the cook's entry. Fill-flags matches it by the alias.
    chips = own(v24, 'Test bittersweet chips', aliases=('chocolate chunks',), flags={'dairy': True})
    db.migrate(v24)
    fill = {f.ingredient_id: f for f in curated_seed.plan_fills(v24).fills}[chips.id]
    assert fill.curated == 'Chocolate chips'
    # Its dairy is the cook's yes, and saving it filled animal_derived yes: of the curated depends, soy and kitniyot
    # are unknown, so filled, as depends.
    assert fill.depends == {'soy', 'kitniyot'}
    assert (fill.flags['soy'], fill.flags['gluten']) == (False, False) and 'dairy' not in fill.flags
    curated_seed.apply_fills(v24, [fill])
    stored = repo.get_ingredient(v24, chips.id)
    assert stored.depends == {'soy', 'kitniyot'}
    assert (stored.flags['dairy'], stored.flags['animal_derived'], stored.flags['gluten']) == (True, True, False)


def test_mark_depends_changes_only_a_curated_no(v24):
    db.migrate(v24)
    edit(v24, DARK_CHOCOLATE, name='Test bittersweet')
    v24.execute("UPDATE ingredient_flag SET value = 'no' WHERE value = 'depends'")
    curated_seed.mark_depends(v24)
    assert repo.get_ingredient(v24, DARK_CHOCOLATE).depends == frozenset()  # renamed: nothing
    assert repo.get_ingredient(v24, BY_NAME['Chocolate chips'].id).depends == {
        'animal_derived',
        'dairy',
        'soy',
        'kitniyot',
    }
