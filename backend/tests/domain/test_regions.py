"""Region-aware weights per item (#67, PR 1): what "large" weighs depends on where the recipe's text comes from.

A recipe's region says which size table its lines mean. A weight is looked up for the recipe's region,
else the region-free row, else it is unknown, with a reason: never borrowed from another region.

Weights are the plan's table (edible part, shell off), built in memory since nothing is stored yet:
US S/M/L/XL 38/44/50/56 g (USDA FDC 171287), white L 33 g, yolk L 17 g; EU M/L 51/60 g (band
midpoint x 0.88), EU white and yolk M 34/17 g and L 40/20 g (from the US large-egg proportions).
Every expected value is worked out by hand in a comment, not read from the code. Recipes are invented.
"""

from dataclasses import replace

import pytest

from recipeasy.domain.catalogue import REGIONS, Ingredient, ItemSize, ItemWeight, UnknownWeight, is_region
from recipeasy.domain.display import DisplayNote, DisplayPreference, display_line
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.patch import AddLine
from recipeasy.domain.recipe import IngredientLine, Recipe, derive_line, normalise_line, normalised_amount
from recipeasy.domain.resolution import Library, resolve
from recipeasy.domain.scaling import FlagReason, FlagTarget, ScalingFlag, scale_resolved, scale_tree
from recipeasy.domain.variant import Variant

S, M, L, XL, EACH = ItemSize.S, ItemSize.M, ItemSize.L, ItemSize.XL, ItemSize.EACH


def uid(n: int) -> str:
    """A readable, valid lowercase uuid (patch operations only take uuids)."""
    return f'00000000-0000-4000-8000-{n:012d}'


EGG = Ingredient(
    id=uid(1),
    name='Egg',
    default_item_size=L,
    item_weights={
        (S, 'us'): ItemWeight(38),
        (M, 'us'): ItemWeight(44),
        (L, 'us'): ItemWeight(50),
        (XL, 'us'): ItemWeight(56),
        (M, 'eu'): ItemWeight(51),
        (L, 'eu'): ItemWeight(60),
    },
)
EGG_WHITE = Ingredient(
    id=uid(2),
    name='Egg white',
    default_item_size=L,
    item_weights={(L, 'us'): ItemWeight(33), (M, 'eu'): ItemWeight(34), (L, 'eu'): ItemWeight(40)},
)
EGG_YOLK = Ingredient(
    id=uid(3),
    name='Egg yolk',
    default_item_size=L,
    item_weights={(L, 'us'): ItemWeight(17), (M, 'eu'): ItemWeight(17), (L, 'eu'): ItemWeight(20)},
)
# A region-free weight: a garlic clove is the same everywhere.
GARLIC = Ingredient(id=uid(4), name='Garlic', default_item_size=EACH, item_weights={EACH: ItemWeight(5)})


def eggs(quantity, size=None, unit='egg', ingredient=EGG, line_id=None) -> IngredientLine:
    return IngredientLine(
        id=line_id or uid(100),
        position=0,
        quantity=quantity,
        unit=unit,
        item_size=size,
        ingredient_id=ingredient.id,
    )


# ---- the catalogue: keys are (size, region) ----


def test_a_bare_size_key_is_the_region_free_row():
    garlic = Ingredient(id=uid(9), name='Garlic', item_weights={'each': ItemWeight(5)})
    assert dict(garlic.item_weights) == {(EACH, None): ItemWeight(5)}


def test_sizes_given_as_text_in_a_regional_key_become_item_sizes():
    egg = Ingredient(id=uid(9), name='Egg', item_weights={('l', 'eu'): ItemWeight(60)})
    assert dict(egg.item_weights) == {(L, 'eu'): ItemWeight(60)}
    assert all(type(size) is ItemSize for size, _ in egg.item_weights)


@pytest.mark.parametrize('region', ['', '  ', 'EU', 'uk', 7])
def test_a_region_in_a_key_that_is_not_a_known_region_is_rejected(region):
    # ValueError, never AttributeError: a non-string region is a bad value like any other.
    with pytest.raises(ValueError, match='region'):
        Ingredient(id=uid(9), name='Egg', item_weights={(L, region): ItemWeight(60)})


def test_the_known_regions_are_us_and_eu():
    assert REGIONS == {'us', 'eu'}


@pytest.mark.parametrize(
    ('value', 'known'),
    [('us', True), ('eu', True), ('EU', False), ('uk', False), ('', False), (None, False), (7, False)],
)
def test_only_a_known_region_key_is_a_region(value, known):
    # The check every boundary (a stored setting, a stored weight, a recipe) runs before a value is typed `Region`.
    assert is_region(value) is known


def test_a_region_free_weight_named_twice_is_rejected():
    # L and (L, None) are one row: which of the two weights holds would be up to dict order.
    with pytest.raises(ValueError, match='twice'):
        Ingredient(id=uid(9), name='Egg', item_weights={L: ItemWeight(50), (L, None): ItemWeight(52)})
    with pytest.raises(ValueError, match='twice'):
        Ingredient(id=uid(9), name='Egg', item_weights={'l': ItemWeight(50), (L, None): ItemWeight(52)})


def test_an_unknown_size_in_a_regional_key_is_rejected():
    with pytest.raises(ValueError):
        Ingredient(id=uid(9), name='Egg', item_weights={('large', 'eu'): ItemWeight(60)})


# ---- the lookup: the recipe's region, else region-free, else unknown with a reason ----


def test_large_eggs_weigh_what_large_means_in_the_recipes_region():
    assert EGG.weight_per_item(L, 'us') == 50
    assert EGG.weight_per_item(L, 'eu') == 60
    assert EGG.unknown_weight_reason(L, 'eu') is None


def test_an_unsized_egg_takes_the_default_size_in_the_recipes_region():
    # Decision E: one default size (L) for every region, so EU unsized is 60 g.
    assert EGG.weight_per_item(None, 'eu') == 60
    assert EGG.weight_per_item(None, 'us') == 50


def test_a_size_the_region_has_no_weight_for_is_unknown_never_another_regions():
    # EU XL is an open-ended band: no row. The US 56 g is a different egg (decision C).
    assert EGG.weight_per_item(XL, 'eu') is None
    assert EGG.unknown_weight_reason(XL, 'eu') is UnknownWeight.MISSING_WEIGHT_PER_ITEM
    assert EGG.weight_per_item(S, 'eu') is None


def test_with_no_region_a_size_with_only_regional_weights_is_region_unknown():
    assert EGG.weight_per_item(L, None) is None
    assert EGG.unknown_weight_reason(L, None) is UnknownWeight.REGION_UNKNOWN
    # The default size too: "2 eggs" with no region does not know which large egg is meant.
    assert EGG.unknown_weight_reason(None, None) is UnknownWeight.REGION_UNKNOWN
    # XL has a US row only: still a question of region, not a missing weight.
    assert EGG.unknown_weight_reason(XL, None) is UnknownWeight.REGION_UNKNOWN


def test_with_no_region_a_size_with_no_weight_anywhere_is_missing_not_region_unknown():
    assert EGG.weight_per_item(EACH, None) is None
    assert EGG.unknown_weight_reason(EACH, None) is UnknownWeight.MISSING_WEIGHT_PER_ITEM
    lemon = Ingredient(id=uid(9), name='Lemon')
    assert lemon.unknown_weight_reason(None, None) is UnknownWeight.MISSING_WEIGHT_PER_ITEM
    assert lemon.unknown_weight_reason(None, 'eu') is UnknownWeight.MISSING_WEIGHT_PER_ITEM


def test_a_region_free_weight_serves_every_region_and_none():
    for region in ('us', 'eu', None):
        assert GARLIC.weight_per_item(None, region) == 5
        assert GARLIC.unknown_weight_reason(None, region) is None


def test_a_users_region_free_large_wins_for_both_regions():
    # The user edited the seeded large egg to 52 g: that row stays region-free and no regional L
    # row exists beside it, so every recipe weighs a large egg at 52 g.
    edited = Ingredient(
        id=uid(9),
        name='Egg',
        default_item_size=L,
        item_weights={L: ItemWeight(52), (M, 'us'): ItemWeight(44), (M, 'eu'): ItemWeight(51)},
    )
    assert edited.weight_per_item(L, 'us') == 52
    assert edited.weight_per_item(L, 'eu') == 52
    assert edited.weight_per_item(L, None) == 52
    assert edited.weight_per_item(M, 'eu') == 51


def test_the_recipes_regional_row_comes_before_the_region_free_one():
    both = Ingredient(id=uid(9), name='Egg', item_weights={L: ItemWeight(52), (L, 'eu'): ItemWeight(60)})
    assert both.weight_per_item(L, 'eu') == 60
    assert both.weight_per_item(L, 'us') == 52  # no US row: the region-free one, never the EU one


def test_egg_whites_and_yolks_are_regional_too():
    assert EGG_WHITE.weight_per_item(None, 'eu') == 40
    assert EGG_WHITE.weight_per_item(M, 'eu') == 34
    assert EGG_YOLK.weight_per_item(M, 'eu') == 17
    assert EGG_WHITE.weight_per_item(M, 'us') is None  # US whites have only the large figure


# ---- normalisation: a line's grams in its recipe's region ----


@pytest.mark.parametrize(
    ('line', 'ingredient', 'region', 'grams'),
    [
        (eggs(3, 'l'), EGG, 'us', 150.0),  # 3 x 50
        (eggs(3, 'l'), EGG, 'eu', 180.0),  # 3 x 60
        (eggs(2, 'm'), EGG, 'eu', 102.0),  # 2 x 51
        (eggs(2, 'm'), EGG, 'us', 88.0),  # 2 x 44
        (eggs(2), EGG, 'eu', 120.0),  # unsized: default L, 2 x 60
        (eggs(2, unit=None), EGG, 'eu', 120.0),  # a bare count: "2 eggs" with the egg as ingredient
        (eggs(4, unit=None, ingredient=EGG_WHITE), EGG_WHITE, 'eu', 160.0),  # 4 x 40
        (eggs(4, unit=None, ingredient=EGG_WHITE), EGG_WHITE, 'us', 132.0),  # 4 x 33
        (eggs(2, 'm', unit=None, ingredient=EGG_YOLK), EGG_YOLK, 'eu', 34.0),  # 2 x 17
    ],
)
def test_counted_lines_normalise_with_the_recipes_regional_weight(line, ingredient, region, grams):
    assert normalised_amount(line, ingredient, region=region) == (grams, 'g')


def test_an_eu_extra_large_egg_has_no_grams():
    assert normalised_amount(eggs(1, 'xl'), EGG, region='eu') == (None, None)


def test_large_eggs_in_a_recipe_with_no_region_have_no_grams():
    assert normalise_line(eggs(2, 'l'), EGG, region=None) is None
    assert normalised_amount(eggs(2, 'l'), EGG) == (None, None)  # no region given is no region


def test_eggs_typed_with_their_weight_keep_it_whatever_the_region():
    # "2 eggs (110 g)" is a dual unit, stored as its bracketed 110 g; region never touches it.
    line = IngredientLine(
        id=uid(100), position=0, quantity_text='2 eggs (110 g)', quantity=110, unit='g', ingredient_id=EGG.id
    )
    for region in (None, 'us', 'eu'):
        assert normalised_amount(line, EGG, region=region) == (110.0, 'g')


def test_changing_the_recipes_region_changes_the_lines_grams():
    # Saving recomputes a line's grams (derive_line), so a region change is just a save.
    line = eggs(3, 'l')
    as_eu = derive_line(line, ingredient=EGG, sub_recipe_yield=(None, None), region='eu')
    assert (as_eu.normalised_quantity, as_eu.normalised_unit) == (180.0, 'g')  # 3 x 60
    as_us = derive_line(as_eu, ingredient=EGG, sub_recipe_yield=(None, None), region='us')
    assert (as_us.normalised_quantity, as_us.normalised_unit) == (150.0, 'g')  # 3 x 50
    cleared = derive_line(as_us, ingredient=EGG, sub_recipe_yield=(None, None), region=None)
    assert (cleared.normalised_quantity, cleared.normalised_unit) == (None, None)


# ---- the recipe's region ----


def test_a_recipe_has_no_region_unless_given_one():
    assert Recipe(id=uid(10), title='Omelette').region is None
    assert Recipe(id=uid(10), title='Omelette', region='eu').region == 'eu'


@pytest.mark.parametrize('region', ['', '   ', 'EU', 'uk', 'us '])
def test_a_recipe_region_that_is_not_a_known_region_is_rejected(region):
    # 'EU' or 'uk' would silently find no weights and read as a missing weight, so they are refused.
    with pytest.raises(InvalidFieldError) as error:
        Recipe(id=uid(10), title='Omelette', region=region)
    assert error.value.loc == ('region',)


# ---- composition and scaling: each sub-recipe keeps its own region ----

CAKE, FROSTING = uid(20), uid(21)
CAKE_EGGS, CAKE_FROSTING, FROSTING_EGGS, VARIANT_EGGS = uid(30), uid(31), uid(32), uid(33)
INGREDIENTS = {EGG.id: EGG}


def saved(recipe: Recipe, recipes: dict[str, Recipe]) -> Recipe:
    """The recipe as saving leaves it: every line's derived values worked out in its region."""
    lines = []
    for line in recipe.lines:
        sub = recipes.get(line.sub_recipe_id) if line.sub_recipe_id is not None else None
        lines.append(
            derive_line(
                line,
                ingredient=INGREDIENTS.get(line.ingredient_id),
                sub_recipe_yield=(sub.yield_quantity, sub.yield_unit) if sub else (None, None),
                region=recipe.region,
            )
        )
    return replace(recipe, lines=tuple(lines))


def cake_and_frosting() -> dict[str, Recipe]:
    """An invented EU cake (3 large eggs) taking 2x a US frosting (2 large eggs), both saved."""
    recipes: dict[str, Recipe] = {}
    frosting = Recipe(
        id=FROSTING,
        title='Frosting',
        region='us',
        lines=(eggs(2, 'l', line_id=FROSTING_EGGS),),
    )
    recipes[FROSTING] = saved(frosting, recipes)
    cake = Recipe(
        id=CAKE,
        title='Cake',
        region='eu',
        yield_quantity=1,
        yield_unit='cake',
        lines=(
            eggs(3, 'l', line_id=CAKE_EGGS),
            IngredientLine(id=CAKE_FROSTING, position=1, quantity_text='2', quantity=2, sub_recipe_id=FROSTING),
        ),
    )
    recipes[CAKE] = saved(cake, recipes)
    return recipes


def line(recipe: Recipe, line_id: str) -> IngredientLine:
    return next(found for found in recipe.lines if found.id == line_id)


def test_each_recipe_is_saved_with_its_own_regions_grams():
    recipes = cake_and_frosting()
    assert line(recipes[CAKE], CAKE_EGGS).normalised_quantity == 180.0  # 3 x EU 60
    assert line(recipes[FROSTING], FROSTING_EGGS).normalised_quantity == 100.0  # 2 x US 50


def test_scaling_a_cake_keeps_each_sub_recipes_own_region():
    recipes = cake_and_frosting()
    tree = scale_tree(recipes[CAKE], 1.5, recipes.__getitem__, leavening_ingredient_ids=())
    assert tree.recipe.region == 'eu'
    cake_eggs = line(tree.recipe, CAKE_EGGS)
    assert cake_eggs.quantity == 4.5  # 3 x 1.5
    assert cake_eggs.normalised_quantity == 270.0  # 4.5 x EU 60
    assert ScalingFlag(FlagTarget.LINE, CAKE_EGGS, FlagReason.FRACTIONAL_COUNT) in tree.flags
    (frosting,) = tree.sub_recipes
    assert frosting.recipe.region == 'us'
    assert frosting.factor == 3.0  # 2x frosting, x 1.5
    frosting_eggs = line(frosting.recipe, FROSTING_EGGS)
    assert frosting_eggs.quantity == 6.0  # 2 x 2 x 1.5
    assert frosting_eggs.normalised_quantity == 300.0  # 6 x US 50


def test_a_scaled_cake_shows_each_sub_recipes_eggs_in_its_own_region():
    recipes = cake_and_frosting()
    tree = scale_tree(recipes[CAKE], 1.5, recipes.__getitem__, leavening_ingredient_ids=())

    def grams(node_recipe: Recipe, line_id: str) -> str:
        shown = line(node_recipe, line_id)
        weight = EGG.weight_per_item(shown.item_size, node_recipe.region)
        return display_line(shown, DisplayPreference.METRIC_WEIGHT, weight_per_item=weight).text

    assert grams(tree.recipe, CAKE_EGGS) == '270 g'  # 4.5 x 60
    assert grams(tree.sub_recipes[0].recipe, FROSTING_EGGS) == '300 g'  # 6 x 50


def test_a_variant_uses_its_bases_region():
    recipes = cake_and_frosting()
    # The variant adds "2 large eggs": the base is EU, so 2 x 60 = 120 g.
    add = AddLine.model_validate(
        {
            'op': 'add_line',
            'after_line_id': CAKE_EGGS,
            'line': {
                'id': VARIANT_EGGS,
                'quantity_text': '2',
                'quantity': 2,
                'unit': 'egg',
                'item_size': 'l',
                'ingredient_id': EGG.id,
            },
        }
    )
    variant = Variant(id=uid(40), base_recipe_id=CAKE, name='Richer', operations=(add,))
    library = Library(
        recipe=recipes.get,
        variant=lambda _: variant,
        ingredient=INGREDIENTS.get,
        tags={},
        variant_bases={variant.id: CAKE},
    )
    resolved = resolve(recipes[CAKE], variant, library)
    assert resolved.recipe.region == 'eu'
    added = line(resolved.recipe, VARIANT_EGGS)
    assert (added.normalised_quantity, added.normalised_unit) == (120.0, 'g')
    scaled = scale_resolved(resolved, 1.5, leavening_ingredient_ids=())
    assert line(scaled.recipe, VARIANT_EGGS).normalised_quantity == 180.0  # 3 x 60
    assert scaled.sub_recipes[0].recipe.region == 'us'


# ---- display: a weight that depends on an unknown region says so ----


def test_metric_weight_of_eggs_with_no_region_falls_back_with_the_region_unknown_note():
    shown = display_line(
        eggs(2, 'l'),
        DisplayPreference.METRIC_WEIGHT,
        weight_per_item=EGG.weight_per_item(L, None),
        weight_unknown=EGG.unknown_weight_reason(L, None),
    )
    assert shown.text == '2 eggs'
    assert shown.note is DisplayNote.REGION_UNKNOWN


def test_metric_weight_of_an_eu_extra_large_egg_falls_back_with_the_missing_weight_note():
    shown = display_line(
        eggs(1, 'xl'),
        DisplayPreference.METRIC_WEIGHT,
        weight_per_item=EGG.weight_per_item(XL, 'eu'),
        weight_unknown=EGG.unknown_weight_reason(XL, 'eu'),
    )
    assert shown.text == '1 egg'
    assert shown.note is DisplayNote.MISSING_WEIGHT_PER_ITEM


def test_the_region_unknown_note_appears_only_when_a_conversion_needed_the_weight():
    # Shown as entered, nothing needs the weight, so there is nothing to note.
    shown = display_line(eggs(2, 'l'), DisplayPreference.AS_ENTERED, weight_unknown=UnknownWeight.REGION_UNKNOWN)
    assert (shown.text, shown.note) == ('2 eggs', None)
