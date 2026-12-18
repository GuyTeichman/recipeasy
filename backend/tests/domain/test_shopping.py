"""The shopping list: every ingredient of a scaled recipe tree, summed across its sub-recipes (#66).

The recipes are invented: a layer cake of 2x sponge + 1x buttercream with a vegan variant, plus a few
recipes holding lines that cannot be summed. Recipes are written as the repository reads them back
(normalised quantities, ingredient names and sub-recipe yields filled in). Every expected total is
worked out by hand in a comment, never read back from the code.
"""

import pytest

from recipeasy.domain.catalogue import Ingredient, ItemSize, ItemWeight
from recipeasy.domain.patch import ReplaceLine, SwitchSubVariant
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.resolution import Library, resolve
from recipeasy.domain.scaling import scale_resolved
from recipeasy.domain.shopping import (
    Entered,
    Excluded,
    FlaggedSubRecipe,
    ShoppingList,
    SubRecipeProblem,
    shopping_list,
)
from recipeasy.domain.variant import Variant


def uid(n: int) -> str:
    """A readable, valid lowercase uuid for test ids (patch operations only take uuids)."""
    return f'00000000-0000-4000-8000-{n:012d}'


def approx(value):
    return pytest.approx(value, rel=1e-12)


# Ingredients
FLOUR, BUTTER, EGG, SUGAR, ICING, MILK = uid(1), uid(2), uid(3), uid(4), uid(5), uid(6)
OIL, AQUAFABA, LEMON, VANILLA, TOMATOES, HAZELNUTS, CREAM_ID = (
    uid(7),
    uid(8),
    uid(9),
    uid(10),
    uid(11),
    uid(12),
    uid(13),
)
# Recipes
SPONGE, BUTTERCREAM, CAKE = uid(21), uid(22), uid(23)
# Lines
S_FLOUR, S_BUTTER, S_SUGAR, S_EGGS = uid(31), uid(32), uid(33), uid(34)
B_BUTTER, B_ICING, B_MILK = uid(41), uid(42), uid(43)
K_SPONGE, K_CREAM, K_BUTTER = uid(51), uid(52), uid(53)
# Variants
V_SPONGE, V_CAKE = uid(61), uid(62)

INGREDIENTS = {
    i.id: i
    for i in (
        Ingredient(FLOUR, 'Flour'),
        Ingredient(BUTTER, 'Butter', density_g_per_ml=0.911),
        # Eggs are bought by the piece; their weights are regional, as seeded (a US large egg is 50 g).
        Ingredient(
            EGG,
            'Egg',
            default_item_size=ItemSize.L,
            item_weights={(ItemSize.L, 'us'): ItemWeight(50), (ItemSize.M, 'us'): ItemWeight(44)},
            display_as_count=True,
        ),
        Ingredient(SUGAR, 'Caster sugar'),
        Ingredient(ICING, 'Icing sugar'),
        Ingredient(MILK, 'Milk'),  # no density: millilitres and grams of it cannot be added up
        Ingredient(OIL, 'Sunflower oil', density_g_per_ml=0.92),
        Ingredient(AQUAFABA, 'Aquafaba', density_g_per_ml=1.0),
        Ingredient(LEMON, 'Lemon'),  # no weight per item
        Ingredient(VANILLA, 'vanilla extract'),  # lower case: sorting ignores case
        Ingredient(TOMATOES, 'Tinned tomatoes'),
        Ingredient(HAZELNUTS, 'Hazelnuts'),
        Ingredient(CREAM_ID, 'Double cream'),
    )
}


def line(line_id, position, quantity, unit, ingredient_id, normalised, normalised_unit='g', text=None, **fields):
    """An ingredient line as the repository reads it back."""
    if text is None and quantity is not None:
        text = f'{quantity:g}' if unit is None else f'{quantity:g} {unit}'
    return IngredientLine(
        id=line_id,
        position=position,
        quantity_text=text,
        quantity=quantity,
        unit=unit,
        ingredient_id=ingredient_id,
        ingredient_name=INGREDIENTS[ingredient_id].name,
        normalised_quantity=normalised,
        normalised_unit=None if normalised is None else normalised_unit,
        **fields,
    )


def sub(line_id, position, quantity, unit, sub_recipe: Recipe, variant_id=None, **fields) -> IngredientLine:
    """A sub-recipe line as the repository reads it back."""
    text = None if quantity is None else (f'{quantity:g}' if unit == 'x' else f'{quantity:g} {unit}')
    return IngredientLine(
        id=line_id,
        position=position,
        quantity_text=text,
        quantity=quantity,
        unit=unit,
        sub_recipe_id=sub_recipe.id,
        sub_recipe_variant_id=variant_id,
        sub_recipe_yield_quantity=sub_recipe.yield_quantity,
        sub_recipe_yield_unit=sub_recipe.yield_unit,
        **fields,
    )


def sponge() -> Recipe:
    return Recipe(
        id=SPONGE,
        title='Sponge',
        yield_quantity=1,
        yield_unit='cake',
        region='us',
        lines=(
            line(S_FLOUR, 0, 120, 'g', FLOUR, 120),
            line(S_BUTTER, 1, 100, 'g', BUTTER, 100),
            line(S_SUGAR, 2, 100, 'g', SUGAR, 100),
            line(S_EGGS, 3, 2, None, EGG, 100),  # 2 US large eggs of 50 g
        ),
    )


def buttercream() -> Recipe:
    return Recipe(
        id=BUTTERCREAM,
        title='Buttercream',
        yield_quantity=500,
        yield_unit='g',
        lines=(
            line(B_BUTTER, 0, 150, 'g', BUTTER, 150),
            line(B_ICING, 1, 300, 'g', ICING, 300),
            # 2 US tbsp = 2 x 14.78676478125 ml
            line(B_MILK, 2, 2, 'tbsp', MILK, 29.5735295625, 'ml'),
        ),
    )


def cake() -> Recipe:
    return Recipe(
        id=CAKE,
        title='Layer cake',
        yield_quantity=1,
        yield_unit='cake',
        lines=(
            sub(K_SPONGE, 0, 2, 'x', sponge()),
            sub(K_CREAM, 1, 1, 'x', buttercream()),
            line(K_BUTTER, 2, 25, 'g', BUTTER, 25),  # for the tins
        ),
    )


def body(quantity, unit, ingredient_id):
    return {'quantity_text': f'{quantity:g} {unit}', 'quantity': quantity, 'unit': unit, 'ingredient_id': ingredient_id}


def vegan_sponge() -> Variant:
    return Variant(
        id=V_SPONGE,
        base_recipe_id=SPONGE,
        name='Vegan',
        operations=(
            ReplaceLine.model_validate({'op': 'replace_line', 'line_id': S_BUTTER, 'line': body(1, 'cup', OIL)}),
            ReplaceLine.model_validate({'op': 'replace_line', 'line_id': S_EGGS, 'line': body(90, 'ml', AQUAFABA)}),
        ),
    )


def vegan_cake() -> Variant:
    return Variant(
        id=V_CAKE,
        base_recipe_id=CAKE,
        name='Vegan',
        operations=(SwitchSubVariant(op='switch_sub_variant', line_id=K_SPONGE, variant_id=V_SPONGE),),
    )


def library(*recipes: Recipe) -> Library:
    found = {r.id: r for r in (sponge(), buttercream(), cake(), *recipes)}
    variants = {v.id: v for v in (vegan_sponge(), vegan_cake())}
    return Library(
        recipe=found.get,
        variant=variants.__getitem__,
        ingredient=INGREDIENTS.get,
        tags={},
        variant_bases={v.id: v.base_recipe_id for v in variants.values()},
    )


def shop(recipe: Recipe, factor: float = 1.0, variant: Variant | None = None, *more: Recipe) -> ShoppingList:
    """Resolve, scale and list a recipe, as the endpoint does."""
    tree = resolve(recipe, variant, library(recipe, *more))
    return shopping_list(scale_resolved(tree, factor, leavening_ingredient_ids=()), INGREDIENTS.get)


def item(found: ShoppingList, name: str):
    (match,) = [i for i in found.items if i.name == name]
    return match


def grams(found: ShoppingList, name: str) -> float:
    """The one required total of an ingredient, which must be in grams."""
    (total,) = item(found, name).required.totals
    assert total.unit == 'g'
    return total.amount


# --- summing through the tree -------------------------------------------------------------------------


def test_butter_from_every_level_is_summed():
    # The issue's own example, three levels deep: 45 g + 120 g + 25 g butter = 190 g butter.
    inner = Recipe(
        id=uid(70), title='Crumble', yield_quantity=1, yield_unit='bowl', lines=(line(uid(71), 0, 45, 'g', BUTTER, 45),)
    )
    middle = Recipe(
        id=uid(72),
        title='Base',
        yield_quantity=1,
        yield_unit='tray',
        lines=(line(uid(73), 0, 120, 'g', BUTTER, 120), sub(uid(74), 1, 1, 'x', inner)),
    )
    top = Recipe(
        id=uid(75), title='Bars', lines=(sub(uid(76), 0, 1, 'x', middle), line(uid(77), 1, 25, 'g', BUTTER, 25))
    )
    found = shop(top, 1.0, None, middle, inner)
    assert [i.name for i in found.items] == ['Butter']
    assert grams(found, 'Butter') == approx(190)
    assert len(item(found, 'Butter').required.parts) == 3


def test_cake_of_two_sponges_and_buttercream_scaled_by_one_and_a_half():
    found = shop(cake(), 1.5)
    # Made 1.5 times: the sponge 2 x 1.5 = 3 times, the buttercream 1 x 1.5 = 1.5 times.
    # Alphabetical, case ignored.
    assert [i.name for i in found.items] == ['Butter', 'Caster sugar', 'Egg', 'Flour', 'Icing sugar', 'Milk']
    # Butter: 3 x 100 g (sponge) + 1.5 x 150 g (buttercream) + 1.5 x 25 g (tins) = 300 + 225 + 37.5 = 562.5 g.
    assert grams(found, 'Butter') == approx(562.5)
    assert grams(found, 'Flour') == approx(360)  # 3 x 120 g
    assert grams(found, 'Caster sugar') == approx(300)  # 3 x 100 g
    assert grams(found, 'Icing sugar') == approx(450)  # 1.5 x 300 g
    # Eggs: 3 x 2 = 6 large US eggs, 6 x 50 g = 300 g, still a count of one size from one region.
    (eggs,) = item(found, 'Egg').required.totals
    assert eggs.amount == approx(300)
    assert eggs.unit == 'g'
    assert eggs.entered == Entered(unit=None, item_size=ItemSize.L, region='us', amount=approx(6))
    # Milk: 1.5 x 2 tbsp = 3 tbsp = 3 x 14.78676478125 ml = 44.36029434375 ml.
    (milk,) = item(found, 'Milk').required.totals
    assert (milk.unit, milk.amount) == ('ml', approx(44.36029434375))
    assert milk.entered == Entered(unit='us_tbsp', item_size=None, region=None, amount=approx(3))
    # Butter came in grams at every level, so it is a total in grams entered in grams.
    (butter,) = item(found, 'Butter').required.totals
    assert butter.entered == Entered(unit='g', item_size=None, region=None, amount=approx(562.5))
    # Nothing optional, nothing left out, nothing to flag.
    assert all(i.optional.totals == () and i.optional.parts == () for i in found.items)
    assert all(p.excluded is None for i in found.items for p in i.required.parts)
    assert found.flagged == ()


def test_each_part_names_the_recipe_it_comes_from():
    found = shop(cake(), 1.5)
    parts = item(found, 'Butter').required.parts
    # Depth first, in line order: the sponge, the buttercream, then the cake's own line.
    assert [p.recipe_title for p in parts] == ['Sponge', 'Buttercream', 'Layer cake']
    # The parts are the scaled lines: 3 x 100 g, 1.5 x 150 g, 1.5 x 25 g.
    assert [p.line.quantity for p in parts] == [approx(300), approx(225), approx(37.5)]


def test_a_variant_switching_a_sub_recipe_variant_shops_for_that_variant():
    found = shop(cake(), 2.0, vegan_cake())
    # The vegan cake's sponge is the vegan sponge: oil and aquafaba instead of butter and eggs. Made 2 x 2 = 4 times.
    names = [i.name for i in found.items]
    assert names == ['Aquafaba', 'Butter', 'Caster sugar', 'Flour', 'Icing sugar', 'Milk', 'Sunflower oil']
    assert 'Egg' not in names
    # Butter now only from the buttercream (2 x 150 g) and the tins (2 x 25 g): 300 + 50 = 350 g.
    assert grams(found, 'Butter') == approx(350)
    # Oil: 4 x 1 US cup = 4 x 236.5882365 ml = 946.352946 ml, kept in millilitres (every part is a volume).
    (oil,) = item(found, 'Sunflower oil').required.totals
    assert (oil.unit, oil.amount) == ('ml', approx(946.352946))
    assert oil.entered == Entered(unit='us_cup', item_size=None, region=None, amount=approx(4))
    # Aquafaba: 4 x 90 ml = 360 ml.
    (aquafaba,) = item(found, 'Aquafaba').required.totals
    assert (aquafaba.unit, aquafaba.amount) == ('ml', approx(360))
    assert grams(found, 'Flour') == approx(480)  # 4 x 120 g


# --- parts that cannot be summed ---------------------------------------------------------------------

# Ids for the pantry recipes below.
P_TOP, P_GLAZE, P_AS_NEEDED, P_EMPTY, P_EU = uid(80), uid(81), uid(82), uid(83), uid(84)


def glaze() -> Recipe:
    return Recipe(
        id=P_GLAZE,
        title='Glaze',
        yield_quantity=1,
        yield_unit='bowl',
        lines=(
            line(uid(90), 0, 1, None, LEMON, None),  # a lemon with no weight per item
            line(uid(91), 1, 50, 'g', MILK, 50),  # milk in grams beside the top's millilitres
            # 2 US tbsp of butter = 29.5735295625 ml; butter has a density, so it joins the grams
            line(uid(92), 2, 2, 'tbsp', BUTTER, 29.5735295625, 'ml'),
            line(uid(93), 3, None, None, VANILLA, None, text='to taste'),
        ),
    )


def as_needed() -> Recipe:
    """A garnish whose line asks for no amount: how much of it is made is unknown."""
    return Recipe(
        id=P_AS_NEEDED,
        title='Candied hazelnuts',
        yield_quantity=200,
        yield_unit='g',
        lines=(line(uid(94), 0, 150, 'g', HAZELNUTS, 150), line(uid(95), 1, 50, 'g', SUGAR, 50)),
    )


def empty() -> Recipe:
    return Recipe(id=P_EMPTY, title='Mystery sauce', yield_quantity=1, yield_unit='bowl')


def eu_cream() -> Recipe:
    """A recipe with no region: its large egg has only regional weights, so no grams."""
    return Recipe(
        id=P_EU,
        title='Custard',
        yield_quantity=1,
        yield_unit='bowl',
        lines=(line(uid(96), 0, 1, None, EGG, None), line(uid(97), 1, 100, 'ml', CREAM_ID, 100, 'ml')),
    )


def pantry() -> Recipe:
    return Recipe(
        id=P_TOP,
        title='Tart',
        yield_quantity=1,
        yield_unit='tart',
        region='us',
        lines=(
            sub(uid(100), 0, 1, 'x', glaze()),
            line(uid(101), 1, 1, None, LEMON, None),
            line(uid(102), 2, 100, 'ml', MILK, 100, 'ml'),
            line(uid(103), 3, 100, 'g', BUTTER, 100),
            line(uid(104), 4, 2, 'cans', TOMATOES, None),  # a free-text unit: scaled, but no grams
            line(uid(105), 5, 20, 'g', HAZELNUTS, 20),
            line(uid(106), 6, 50, 'g', HAZELNUTS, 50, optional=True),
            sub(uid(107), 7, None, None, as_needed(), optional=True),
            sub(uid(108), 8, 1, 'x', empty()),
            sub(uid(109), 9, 1, 'x', eu_cream()),
            line(uid(110), 10, 3, None, EGG, 150, text='2-3'),  # a range: its high end is the most needed
        ),
    )


def shop_pantry(factor: float = 2.0) -> ShoppingList:
    return shop(pantry(), factor, None, glaze(), as_needed(), empty(), eu_cream())


def excluded(found: ShoppingList, name: str, *, optional: bool = False) -> list[tuple[Excluded, float | None]]:
    amounts = item(found, name).optional if optional else item(found, name).required
    return [(p.excluded, p.line.quantity) for p in amounts.parts if p.excluded is not None]


def test_a_count_with_no_weight_is_listed_beside_nothing_never_guessed():
    found = shop_pantry()
    lemon = item(found, 'Lemon')
    assert lemon.required.totals == ()
    # 2 x 1 lemon from the glaze and 2 x 1 from the tart, each listed as it is.
    assert excluded(found, 'Lemon') == [(Excluded.NO_WEIGHT, approx(2)), (Excluded.NO_WEIGHT, approx(2))]


def test_a_count_of_unknown_region_is_listed_beside_the_sum():
    found = shop_pantry()
    # The tart's range "2-3" eggs is counted at its high end: 2 x 3 = 6 US large eggs, 6 x 50 g = 300 g.
    (eggs,) = item(found, 'Egg').required.totals
    assert eggs.amount == approx(300)
    assert eggs.has_range
    # The custard has no region, so its egg has no grams: listed beside the sum, not added to it.
    assert excluded(found, 'Egg') == [(Excluded.NO_WEIGHT, approx(2))]


def test_unmeasured_and_free_text_lines_are_listed_not_dropped():
    found = shop_pantry()
    assert item(found, 'vanilla extract').required.totals == ()
    assert excluded(found, 'vanilla extract') == [(Excluded.UNMEASURED, None)]
    # "2 cans" x 2 = 4 cans: scaled, but a free-text unit has no grams to add up, so it is listed beside them.
    assert item(found, 'Tinned tomatoes').required.totals == ()
    assert excluded(found, 'Tinned tomatoes') == [(Excluded.UNKNOWN_UNIT, approx(4))]


def test_weights_and_volumes_without_a_density_are_two_totals():
    found = shop_pantry()
    totals = item(found, 'Milk').required.totals
    # 2 x 50 g from the glaze; 2 x 100 ml from the tart. Milk has no density, so they stay apart.
    assert [(t.unit, t.amount) for t in totals] == [('g', approx(100)), ('ml', approx(200))]


def test_a_volume_joins_the_grams_through_the_density():
    found = shop_pantry()
    # 2 x 100 g + 2 x 2 tbsp (59.147059125 ml x 0.911 g/ml = 53.882970862875 g) = 253.882970862875 g.
    (butter,) = item(found, 'Butter').required.totals
    assert (butter.unit, butter.amount) == ('g', approx(253.882970862875))
    assert butter.entered is None  # entered in grams and in tablespoons


def test_optional_lines_are_listed_apart_and_kept_out_of_the_total():
    found = shop_pantry()
    hazelnuts = item(found, 'Hazelnuts')
    # Required: 2 x 20 g = 40 g. The optional 2 x 50 g = 100 g is its own total.
    assert [(t.unit, t.amount) for t in hazelnuts.required.totals] == [('g', approx(40))]
    assert [(t.unit, t.amount) for t in hazelnuts.optional.totals] == [('g', approx(100))]
    # The optional garnish asks for no amount: its hazelnuts (as stored, 150 g) are optional and unsummed.
    assert excluded(found, 'Hazelnuts', optional=True) == [(Excluded.SUB_RECIPE_AMOUNT_UNKNOWN, approx(150))]
    # Its sugar is optional only, with no total at all.
    sugar = item(found, 'Caster sugar')
    assert sugar.required.totals == () and sugar.required.parts == ()
    assert sugar.optional.totals == ()
    assert excluded(found, 'Caster sugar', optional=True) == [(Excluded.SUB_RECIPE_AMOUNT_UNKNOWN, approx(50))]


def test_sub_recipes_with_no_lines_or_no_amount_are_flagged():
    found = shop_pantry()
    assert found.flagged == (
        FlaggedSubRecipe(line_id=uid(107), title='Candied hazelnuts', problem=SubRecipeProblem.AMOUNT_UNKNOWN),
        FlaggedSubRecipe(line_id=uid(108), title='Mystery sauce', problem=SubRecipeProblem.NO_LINES),
    )


def test_unscaled_as_needed_sub_recipe_is_still_flagged():
    # Unscaled, scaling does not flag an "as needed" line; a shopping list still cannot say how much to buy.
    found = shop_pantry(1.0)
    assert FlaggedSubRecipe(uid(107), 'Candied hazelnuts', SubRecipeProblem.AMOUNT_UNKNOWN) in found.flagged


def test_every_item_is_listed_alphabetically():
    found = shop_pantry()
    names = [i.name for i in found.items]
    assert names == [
        'Butter',
        'Caster sugar',
        'Double cream',
        'Egg',
        'Hazelnuts',
        'Lemon',
        'Milk',
        'Tinned tomatoes',
        'vanilla extract',
    ]
    # The custard's cream: 2 x 100 ml.
    (cream,) = item(found, 'Double cream').required.totals
    assert (cream.unit, cream.amount) == ('ml', approx(200))


def test_counts_of_different_sizes_are_summed_in_grams_only():
    top = Recipe(
        id=uid(120),
        title='Omelette',
        region='us',
        lines=(
            line(uid(121), 0, 2, None, EGG, 100),  # 2 large: 100 g
            line(uid(122), 1, 1, None, EGG, 44, item_size='m'),  # 1 medium: 44 g
        ),
    )
    found = shop(top)
    (eggs,) = item(found, 'Egg').required.totals
    assert eggs.amount == approx(144)
    assert eggs.entered is None  # 2 large and 1 medium are no one count
    assert not eggs.has_range


def test_a_recipe_with_no_lines_has_an_empty_list():
    found = shop(Recipe(id=uid(130), title='Nothing yet'))
    assert found == ShoppingList(items=(), flagged=())


def test_counts_weighed_the_same_everywhere_stay_one_count_across_regions():
    garlic = Ingredient(uid(140), 'Garlic', item_weights={ItemSize.EACH: ItemWeight(5)})  # 5 g a clove, everywhere
    ingredients = {**INGREDIENTS, garlic.id: garlic}
    dressing = Recipe(
        id=uid(141),
        title='Dressing',
        yield_quantity=1,
        yield_unit='bowl',
        lines=(  # no region: the clove's weight holds everywhere
            IngredientLine(
                id=uid(142),
                position=0,
                quantity=1,
                unit='clove',
                ingredient_id=garlic.id,
                ingredient_name='Garlic',
                normalised_quantity=5,
                normalised_unit='g',
            ),
        ),
    )
    top = Recipe(
        id=uid(143),
        title='Salad',
        region='us',
        lines=(
            sub(uid(144), 0, 1, 'x', dressing),
            IngredientLine(
                id=uid(145),
                position=1,
                quantity=2,
                unit='cloves',
                ingredient_id=garlic.id,
                ingredient_name='Garlic',
                normalised_quantity=10,
                normalised_unit='g',
            ),
        ),
    )
    tree = resolve(top, None, library(top, dressing))
    found = shopping_list(scale_resolved(tree, 1.0, leavening_ingredient_ids=()), ingredients.get)
    # 1 clove + 2 cloves = 3 cloves, 3 x 5 g = 15 g.
    (total,) = item(found, 'Garlic').required.totals
    assert total.amount == approx(15)
    assert total.entered == Entered(unit='clove', item_size=ItemSize.EACH, region=None, amount=approx(3))
