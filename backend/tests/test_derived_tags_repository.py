"""Derived diet and allergen tags (#35) on the resolved rows, kept current by every save.

State is built through the repositories' own operations (create ingredients with their flags, create
recipes, add a variant, edit a base, change the kitniyot setting) on a really migrated database, with
invented recipes. Every ingredient is created here, never taken from the seed, so each flag is the
test's own. Expected values are worked out by hand from the design doc's tables, in comments.
"""

import uuid
from dataclasses import replace

import pytest

from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.derived_tags import FLAG_KEYS, TAG_KEYS
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.patch import LineBody, ReplaceLine, RescaleLine, SwitchSubVariant
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, resolved, settings
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import variants as variant_repo


def new_id() -> str:
    return str(uuid.uuid4())


def ingredient(conn, name, *yes: str, **recorded: bool) -> Ingredient:
    """A new ingredient: with `yes` flags, every flag recorded (those yes, the rest no); else only `recorded`."""
    flags = {key: key in yes for key in FLAG_KEYS} if yes or not recorded else recorded
    return catalogue.create_ingredient(conn, Ingredient(new_id(), name, flags=flags))


def grams(quantity, of: Ingredient, **fields) -> IngredientLine:
    return IngredientLine(
        id=new_id(),
        position=0,
        quantity_text=f'{quantity} g',
        quantity=quantity,
        unit='g',
        ingredient_id=of.id,
        **fields,
    )


def batches(count, sub: Recipe, **fields) -> IngredientLine:
    return IngredientLine(
        id=new_id(), position=0, quantity_text=f'{count}', quantity=count, unit='x', sub_recipe_id=sub.id, **fields
    )


def create(conn, title, lines=()) -> Recipe:
    recipe = Recipe(id=new_id(), title=title, lines=tuple(lines))
    return recipe_repo.create_recipe(conn, recipe, minted_ids={item.id for item in recipe.lines})


def update(conn, recipe: Recipe, **changes) -> Recipe:
    edited = replace(recipe, **changes)
    stored_ids = {line.id for line in recipe.lines} | {step.id for step in recipe.steps}
    minted = {line.id for line in edited.lines} - stored_ids
    return recipe_repo.update_recipe(conn, edited, minted_ids=minted).recipe


def create_variant(conn, base: Recipe, name, operations=()) -> Variant:
    return variant_repo.create_variant(
        conn, Variant(id=new_id(), base_recipe_id=base.id, name=name, operations=tuple(operations))
    )


def derived(conn, recipe: Recipe, variant: Variant | None = None) -> tuple[dict[str, str] | None, str | None]:
    """The stored derived tags of a row (value, with '*' when optional only), and its kosher label."""
    row = conn.execute(
        'SELECT id, kosher_label FROM resolved_recipe WHERE recipe_id = ? AND variant_id IS ?',
        (recipe.id, None if variant is None else variant.id),
    ).fetchone()
    tags = conn.execute(
        'SELECT tag, value, optional_only FROM resolved_derived_tag WHERE resolved_id = ?', (row['id'],)
    )
    found = {tag['tag']: tag['value'] + ('*' if tag['optional_only'] else '') for tag in tags}
    return (found or None), row['kosher_label']


def every(value: str, **others: str) -> dict[str, str]:
    return dict.fromkeys(TAG_KEYS, value) | others


class Pantry:
    """Invented ingredients, every flag recorded unless the name says otherwise."""

    def __init__(self, conn):
        self.oil = ingredient(conn, 'Test sunflower oil', **dict.fromkeys(FLAG_KEYS, False))
        self.sugar = ingredient(conn, 'Test caster sugar', **dict.fromkeys(FLAG_KEYS, False))
        self.flour = ingredient(conn, 'Test wheat flour', 'gluten', 'chametz')
        self.butter = ingredient(conn, 'Test cultured butter', 'dairy', 'animal_derived')
        self.walnuts = ingredient(conn, 'Test walnuts', 'tree_nut')
        self.cornstarch = ingredient(conn, 'Test cornstarch', 'kitniyot')
        self.beef = ingredient(conn, 'Test beef mince', 'meat', 'animal_derived')
        self.anchovy = ingredient(conn, 'Test anchovy', 'fish', 'animal_derived')
        self.mystery = ingredient(conn, 'Mystery spice', gluten=False)  # only gluten recorded


@pytest.fixture
def pantry(conn) -> Pantry:
    return Pantry(conn)


# Oil, sugar, flour: only flour's gluten and chametz are yes.
SPONGE = every('yes', gluten_free='no', kosher_for_passover='no')


def test_a_vegan_sponge_and_its_butter_variant_each_get_their_own_tags(conn, pantry):
    oil_line = grams(100, pantry.oil)
    sponge = create(conn, 'Oil sponge', [oil_line, grams(150, pantry.sugar), grams(200, pantry.flour)])
    butter = create_variant(
        conn,
        sponge,
        'Butter',
        [
            ReplaceLine(
                op='replace_line',
                line_id=oil_line.id,
                line=LineBody(quantity=100, unit='g', ingredient_id=pantry.butter.id),
            )
        ],
    )
    assert derived(conn, sponge) == (SPONGE, 'parve')
    # Butter is dairy and animal-derived: vegan and dairy free fail; meat recorded no everywhere, so "dairy".
    assert derived(conn, sponge, butter) == (SPONGE | {'vegan': 'no', 'dairy_free': 'no'}, 'dairy')


def test_a_butter_base_and_its_oil_variant_the_other_way_round(conn, pantry):
    butter_line = grams(100, pantry.butter)
    cake = create(conn, 'Butter sponge', [butter_line, grams(150, pantry.sugar), grams(200, pantry.flour)])
    oil = create_variant(
        conn,
        cake,
        'Oil',
        [
            ReplaceLine(
                op='replace_line',
                line_id=butter_line.id,
                line=LineBody(quantity=90, unit='g', ingredient_id=pantry.oil.id),
            )
        ],
    )
    assert derived(conn, cake) == (SPONGE | {'vegan': 'no', 'dairy_free': 'no'}, 'dairy')
    assert derived(conn, cake, oil) == (SPONGE, 'parve')


def test_one_unclassified_ingredient_makes_a_tag_unknown_never_yes(conn, pantry):
    sponge = create(conn, 'Oil sponge', [grams(100, pantry.oil), grams(200, pantry.flour)])
    sponge = update(conn, sponge, lines=(*sponge.lines, grams(2, pantry.mystery)))
    # The spice records only gluten (no): every tag reading another flag is unknown. Gluten free and
    # Kosher for Passover still fail on the flour's recorded yes.
    assert derived(conn, sponge) == (every('unknown', gluten_free='no', kosher_for_passover='no'), 'unknown')

    # Classifying the spice (every flag no) is an ingredient save: it rebuilds the sponge's row.
    catalogue.update_ingredient(conn, replace(pantry.mystery, flags=dict.fromkeys(FLAG_KEYS, False)))
    assert derived(conn, sponge) == (SPONGE, 'parve')


def test_optional_walnuts_make_tree_nut_free_no_but_optional_only(conn, pantry):
    sponge = create(
        conn, 'Oil sponge', [grams(100, pantry.oil), grams(200, pantry.flour), grams(50, pantry.walnuts, optional=True)]
    )
    assert derived(conn, sponge) == (SPONGE | {'tree_nut_free': 'no*'}, 'parve')


def test_walnuts_under_an_optional_sub_recipe_line_are_optional_too(conn, pantry):
    topping = create(conn, 'Nut topping', [grams(50, pantry.walnuts), grams(20, pantry.sugar)])
    sponge = create(
        conn, 'Oil sponge', [grams(100, pantry.oil), grams(200, pantry.flour), batches(1, topping, optional=True)]
    )
    assert derived(conn, sponge) == (SPONGE | {'tree_nut_free': 'no*'}, 'parve')
    # The topping itself needs its walnuts.
    assert derived(conn, topping) == (every('yes', tree_nut_free='no'), 'parve')


def test_an_empty_recipe_and_a_recipe_using_an_empty_sub_recipe_are_unknown(conn, pantry):
    filling = create(conn, 'Filling, to be written')
    assert derived(conn, filling) == (every('unknown'), 'unknown')
    tart = create(conn, 'Tart', [grams(100, pantry.oil), batches(1, filling)])
    # The oil alone would be yes for everything; the filling's contents are unknown, not empty.
    assert derived(conn, tart) == (every('unknown'), 'unknown')


def test_meat_with_fish_fails_kosher(conn, pantry):
    meatballs = create(conn, 'Meatballs', [grams(500, pantry.beef), grams(20, pantry.anchovy)])
    # Meat with fish fails Kosher (and so Passover); meat and fish fail vegetarian, pescatarian, vegan and
    # fish free. Dairy is recorded no everywhere: labelled meat. Halal reads only alcohol and not_halal: yes.
    assert derived(conn, meatballs) == (
        every(
            'yes',
            vegetarian='no',
            pescatarian='no',
            vegan='no',
            fish_free='no',
            kosher='no',
            kosher_for_passover='no',
        ),
        'meat',
    )


def test_the_kitniyot_setting_decides_cornstarch_and_rebuilds_every_row(conn, pantry):
    custard = create(conn, 'Vegan custard', [grams(30, pantry.cornstarch), grams(80, pantry.sugar)])
    blancmange = create(conn, 'Blancmange', [grams(30, pantry.cornstarch), grams(500, pantry.oil)])
    assert settings.kitniyot(conn) is True  # on by default (the Ashkenazi custom)
    assert derived(conn, custard) == (every('yes', kosher_for_passover='no'), 'parve')
    assert derived(conn, blancmange) == (every('yes', kosher_for_passover='no'), 'parve')

    settings.set_kitniyot(conn, False)

    assert settings.kitniyot(conn) is False
    assert conn.execute("SELECT value FROM setting WHERE key = 'kitniyot'").fetchone()[0] == 'off'
    assert derived(conn, custard) == (every('yes'), 'parve')
    assert derived(conn, blancmange) == (every('yes'), 'parve')

    settings.set_kitniyot(conn, True)
    assert derived(conn, custard) == (every('yes', kosher_for_passover='no'), 'parve')


def test_a_variant_needing_review_has_no_derived_tags(conn, pantry):
    sugar_line = grams(150, pantry.sugar)
    sponge = create(conn, 'Oil sponge', [grams(100, pantry.oil), sugar_line, grams(200, pantry.flour)])
    less_sweet = create_variant(
        conn, sponge, 'Less sweet', [RescaleLine(op='rescale_line', line_id=sugar_line.id, factor=0.5)]
    )
    assert derived(conn, sponge, less_sweet) == (SPONGE, 'parve')

    update(conn, sponge, lines=(sponge.lines[0], sponge.lines[2]))  # the sugar line is gone: the rescale is stale

    assert derived(conn, sponge, less_sweet) == (None, None)  # hidden: none, never the base's
    assert derived(conn, sponge) == (SPONGE, 'parve')


def test_a_variant_switching_to_a_sub_recipe_variant_that_needs_review_has_no_derived_tags(conn, pantry):
    walnut_line = grams(50, pantry.walnuts)
    topping = create(conn, 'Nut topping', [walnut_line, grams(20, pantry.sugar)])
    fewer = create_variant(
        conn, topping, 'Fewer nuts', [RescaleLine(op='rescale_line', line_id=walnut_line.id, factor=0.5)]
    )
    topping_line = batches(1, topping)
    sponge = create(conn, 'Oil sponge', [grams(100, pantry.oil), topping_line])
    switched = create_variant(
        conn,
        sponge,
        'Lighter topping',
        [SwitchSubVariant(op='switch_sub_variant', line_id=topping_line.id, variant_id=fewer.id)],
    )
    assert derived(conn, sponge, switched) == (every('yes', tree_nut_free='no'), 'parve')

    update(conn, topping, lines=(topping.lines[1],))  # the walnut line is gone: "Fewer nuts" needs review

    assert derived(conn, sponge, switched) == (None, None)
    # The sponge itself uses the topping, not its variant: its tags stay.
    assert derived(conn, sponge) == (every('yes'), 'parve')


def test_a_row_with_hidden_tags_stores_no_derived_rows_and_no_label(conn, pantry):
    sugar_line = grams(150, pantry.sugar)
    sponge = create(conn, 'Oil sponge', [sugar_line])
    variant = create_variant(
        conn, sponge, 'Less sweet', [RescaleLine(op='rescale_line', line_id=sugar_line.id, factor=0.5)]
    )
    update(conn, sponge, lines=(grams(100, pantry.oil),))
    row = conn.execute('SELECT * FROM resolved_recipe WHERE variant_id = ?', (variant.id,)).fetchone()
    assert (row['derived_tags_hidden'], row['kosher_label']) == (1, None)
    assert (
        conn.execute('SELECT count(*) FROM resolved_derived_tag WHERE resolved_id = ?', (row['id'],)).fetchone()[0] == 0
    )


def test_the_rows_read_back_as_derived_tags(conn, pantry):
    sponge = create(conn, 'Oil sponge', [grams(100, pantry.oil), grams(50, pantry.walnuts, optional=True)])
    found = resolved.derived_tags(conn, sponge.id, None)
    assert found.kosher_label == 'parve'
    assert list(found.tags) == list(TAG_KEYS)
    assert (found.tags['tree_nut_free'].value, found.tags['tree_nut_free'].optional_only) == ('no', True)
    assert (found.tags['vegan'].value, found.tags['vegan'].optional_only) == ('yes', False)
    assert resolved.derived_tags(conn, new_id(), None) is None  # no row: nothing to show


# ---- the animal_derived rule on saving an ingredient ----


def test_creating_an_ingredient_with_an_animal_flag_fills_in_animal_derived(conn):
    created = catalogue.create_ingredient(conn, Ingredient(new_id(), 'Test ghee', flags={'dairy': True}))
    assert dict(created.flags) == {'dairy': True, 'animal_derived': True}
    assert dict(catalogue.get_ingredient(conn, created.id).flags) == {'dairy': True, 'animal_derived': True}


def test_updating_an_ingredient_to_an_animal_flag_fills_in_animal_derived(conn):
    created = catalogue.create_ingredient(conn, Ingredient(new_id(), 'Test custard powder', flags={'gluten': False}))
    updated = catalogue.update_ingredient(conn, replace(created, flags={'gluten': False, 'egg': True}))
    assert dict(updated.flags) == {'gluten': False, 'egg': True, 'animal_derived': True}


def test_an_animal_flag_with_animal_derived_no_is_refused_and_nothing_is_saved(conn):
    with pytest.raises(InvalidFieldError) as info:
        catalogue.create_ingredient(
            conn, Ingredient(new_id(), 'Test gelatin', flags={'slaughter_byproduct': True, 'animal_derived': False})
        )
    assert info.value.loc == ('flags', 'animal_derived')
    assert catalogue.find_ingredient(conn, 'Test gelatin') is None

    honey = catalogue.create_ingredient(conn, Ingredient(new_id(), 'Test honey', flags={'animal_derived': True}))
    with pytest.raises(InvalidFieldError) as info:
        catalogue.update_ingredient(conn, replace(honey, flags={'egg': True, 'animal_derived': False}))
    assert info.value.loc == ('flags', 'animal_derived')
    assert dict(catalogue.get_ingredient(conn, honey.id).flags) == {'animal_derived': True}


def test_a_failed_rebuild_leaves_the_kitniyot_setting_as_it_was(conn, monkeypatch):
    def broken(conn):
        raise RuntimeError('rebuild failed')

    monkeypatch.setattr(resolved, 'rebuild_all', broken)
    with pytest.raises(RuntimeError):
        settings.set_kitniyot(conn, False)
    assert conn.execute("SELECT value FROM setting WHERE key = 'kitniyot'").fetchone()[0] == 'on'
    assert settings.kitniyot(conn) is True
