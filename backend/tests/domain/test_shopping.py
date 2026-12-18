"""The shopping list: every ingredient of a scaled recipe tree, summed across its sub-recipes (#66).

The recipes are invented: a layer cake of 2x sponge + 1x buttercream with a vegan variant, plus a few
recipes holding lines that cannot be summed. Recipes are written as the repository reads them back
(normalised quantities, ingredient names and sub-recipe yields filled in). Every expected total is
worked out by hand in a comment, never read back from the code.
"""

import pytest

from recipeasy.domain.catalogue import Ingredient, ItemSize, ItemWeight, MeasuredAs, UnknownWeight
from recipeasy.domain.patch import ReplaceLine, SwitchSubVariant
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.resolution import Library, resolve
from recipeasy.domain.scaling import scale_resolved
from recipeasy.domain.shopping import (
    Assumed,
    CountTotal,
    Entered,
    Excluded,
    FlaggedSubRecipe,
    FreeTextTotal,
    ShoppingList,
    SubRecipeProblem,
    Total,
    WordTotal,
    combined_shopping_list,
    shopping_list,
)
from recipeasy.domain.translation import Translation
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
        # Eggs are bought by the piece; their weights are regional, as seeded: US large 50 g, medium 44 g; EU large
        # 60 g, medium 51 g. Extra large is US only (56 g): the EU has no midpoint for it.
        Ingredient(
            EGG,
            'Egg',
            default_item_size=ItemSize.L,
            item_weights={
                (ItemSize.L, 'us'): ItemWeight(50),
                (ItemSize.M, 'us'): ItemWeight(44),
                (ItemSize.XL, 'us'): ItemWeight(56),
                (ItemSize.L, 'eu'): ItemWeight(60),
                (ItemSize.M, 'eu'): ItemWeight(51),
            },
            measured_as=MeasuredAs.COUNT,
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


def shop(
    recipe: Recipe, factor: float = 1.0, variant: Variant | None = None, *more: Recipe, kitchen: str | None = None
) -> ShoppingList:
    """Resolve, scale and list a recipe, as the endpoint does, for a kitchen of region `kitchen`."""
    tree = resolve(recipe, variant, library(recipe, *more))
    return shopping_list(scale_resolved(tree, factor, leavening_ingredient_ids=()), INGREDIENTS.get, kitchen)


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


def shop_pantry(factor: float = 2.0, kitchen: str | None = None) -> ShoppingList:
    return shop(pantry(), factor, None, glaze(), as_needed(), empty(), eu_cream(), kitchen=kitchen)


def excluded(found: ShoppingList, name: str, *, optional: bool = False) -> list[tuple[Excluded, float | None]]:
    amounts = item(found, name).optional if optional else item(found, name).required
    return [(p.excluded, p.line.quantity) for p in amounts.parts if p.excluded is not None]


def test_counts_with_no_weight_are_summed_as_a_count_never_weighed():
    found = shop_pantry()
    lemon = item(found, 'Lemon')
    # 2 x 1 lemon from the glaze + 2 x 1 from the tart = 4 lemons: one unit, no conversion, no grams.
    assert lemon.required.totals == (
        CountTotal(
            amount=approx(4),
            unit=None,
            item_size=ItemSize.EACH,
            region=None,  # the tart is US, the glaze has no region: no one region
            weight_unknown=UnknownWeight.MISSING_WEIGHT_PER_ITEM,
            has_range=False,
        ),
    )
    assert excluded(found, 'Lemon') == []


def test_eggs_of_unknown_region_are_a_count_of_their_own_with_no_kitchen_region():
    found = shop_pantry()
    # The tart's range "2-3" eggs is counted at its high end: 2 x 3 = 6 US large eggs, 6 x 50 = 300 g. The custard
    # has no region, so its 2 x 1 large egg has no grams, and with no kitchen region nothing to be taken as: a count
    # of its own, never folded into the US eggs (a US and an EU large egg are different eggs).
    assert item(found, 'Egg').required.totals == (
        Total(
            amount=approx(300),
            unit='g',
            entered=Entered(unit=None, item_size=ItemSize.L, region='us', amount=approx(6)),
            has_range=True,
        ),
        CountTotal(
            amount=approx(2),
            unit=None,
            item_size=ItemSize.L,
            region=None,
            weight_unknown=UnknownWeight.REGION_UNKNOWN,
            has_range=False,
        ),
    )
    assert excluded(found, 'Egg') == []


def test_eggs_of_unknown_region_are_taken_as_the_kitchens_and_merged_saying_so():
    found = shop_pantry(kitchen='eu')
    # The custard's 2 x 1 large egg of no region are taken as 2 EU large, 2 x 60 = 120 g, and summed with the tart's
    # 300 g of US large: 420 g. A range is part of it, so it is not given as a count of the kitchen's eggs.
    (eggs,) = item(found, 'Egg').required.totals
    assert eggs == Total(
        amount=approx(420),
        unit='g',
        entered=None,  # 6 US large and 2 EU large
        has_range=True,
        assumed=Assumed(count=approx(2), region='eu'),
        kitchen=None,
    )
    # The parts are as written: the custard's eggs still of no region, with no grams of their own.
    custard = [p for p in item(found, 'Egg').required.parts if p.recipe_title == 'Custard']
    assert [(p.region, p.line.normalised_quantity) for p in custard] == [(None, None)]


def test_unmeasured_and_free_text_lines_are_listed_not_dropped():
    found = shop_pantry()
    assert item(found, 'vanilla extract').required.totals == ()
    assert excluded(found, 'vanilla extract') == [(Excluded.UNMEASURED, None)]
    # "2 cans" x 2 = 4 cans: a free-text unit, summed by unit as a count, never in grams.
    assert item(found, 'Tinned tomatoes').required.totals == (FreeTextTotal(approx(4), 'cans', has_range=False),)
    assert excluded(found, 'Tinned tomatoes') == []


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


# --- across several recipes ---------------------------------------------------------------------------

# Ids for the recipes the cake is shopped with.
COOKIES, DIP, V_COOKIES = uid(150), uid(151), uid(152)
C_FLOUR, C_BUTTER, C_EGG, D_TOMATOES = uid(153), uid(154), uid(155), uid(156)


def cookies() -> Recipe:
    return Recipe(
        id=COOKIES,
        title='Cookies',
        yield_quantity=12,
        yield_unit='cookies',
        region='us',
        lines=(
            line(C_FLOUR, 0, 100, 'g', FLOUR, 100),
            line(C_BUTTER, 1, 50, 'g', BUTTER, 50),
            line(C_EGG, 2, 1, None, EGG, 50),  # 1 US large egg of 50 g
        ),
    )


def dip() -> Recipe:
    return Recipe(
        id=DIP,
        title='Dip',
        yield_quantity=1,
        yield_unit='bowl',
        lines=(line(D_TOMATOES, 0, 400, 'g', TOMATOES, 400),),
    )


def vegan_cookies() -> Variant:
    return Variant(
        id=V_COOKIES,
        base_recipe_id=COOKIES,
        name='Vegan',
        operations=(
            ReplaceLine.model_validate({'op': 'replace_line', 'line_id': C_BUTTER, 'line': body(40, 'ml', OIL)}),
        ),
    )


def shop_many(*chosen: tuple[Recipe, float, Variant | None]) -> ShoppingList:
    """Resolve, scale and list each chosen recipe, then merge them, as the endpoint does."""
    recipes = (cookies(), dip(), glaze(), as_needed(), empty(), eu_cream(), pantry())
    found = {r.id: r for r in (sponge(), buttercream(), cake(), *recipes)}
    variants = {v.id: v for v in (vegan_sponge(), vegan_cake(), vegan_cookies())}
    lib = Library(
        recipe=found.get,
        variant=variants.__getitem__,
        ingredient=INGREDIENTS.get,
        tags={},
        variant_bases={v.id: v.base_recipe_id for v in variants.values()},
    )
    trees = [
        scale_resolved(resolve(recipe, variant, lib), factor, leavening_ingredient_ids=())
        for recipe, factor, variant in chosen
    ]
    return combined_shopping_list(trees, INGREDIENTS.get)


def shares(found: ShoppingList, name: str) -> list[tuple[int, list[tuple[str, float]]]]:
    """Each chosen recipe's required totals of an ingredient, by its place in the selection."""
    return [
        (share.source, [(t.unit, t.amount) for t in share.required.totals]) for share in item(found, name).by_source
    ]


def test_two_recipes_sharing_butter_at_different_scales():
    found = shop_many((cake(), 1.5, None), (cookies(), 2.0, None))
    # Butter: the cake x1.5 needs 562.5 g (worked out above); the cookies x2 need 2 x 50 g = 100 g. 662.5 g.
    assert grams(found, 'Butter') == approx(662.5)
    assert shares(found, 'Butter') == [(0, [('g', approx(562.5))]), (1, [('g', approx(100))])]
    # Flour: 3 x 120 g = 360 g, and 2 x 100 g = 200 g: 560 g.
    assert grams(found, 'Flour') == approx(560)
    # Eggs: 6 US large from the cake and 2 x 1 = 2 from the cookies, all one size and region: 8 large, 400 g.
    (eggs,) = item(found, 'Egg').required.totals
    assert eggs.amount == approx(400)
    assert eggs.entered == Entered(unit=None, item_size=ItemSize.L, region='us', amount=approx(8))
    # Icing sugar is the cake's alone: 1.5 x 300 g, one share.
    assert shares(found, 'Icing sugar') == [(0, [('g', approx(450))])]
    # Every part says which chosen recipe it came from, and still which (sub-)recipe it is in.
    parts = item(found, 'Butter').required.parts
    assert [(p.source, p.recipe_title) for p in parts] == [
        (0, 'Sponge'),
        (0, 'Buttercream'),
        (0, 'Layer cake'),
        (1, 'Cookies'),
    ]
    assert found.flagged == ()


def test_the_same_recipe_added_twice_is_summed_and_kept_apart_in_the_shares():
    found = shop_many((cookies(), 1.0, None), (cookies(), 0.5, None))
    # Butter: 50 g + 0.5 x 50 g = 25 g: 75 g. Flour: 100 g + 50 g = 150 g.
    assert grams(found, 'Butter') == approx(75)
    assert shares(found, 'Butter') == [(0, [('g', approx(50))]), (1, [('g', approx(25))])]
    assert grams(found, 'Flour') == approx(150)
    # Eggs: 1 + 0.5 = 1.5 large US eggs, 75 g.
    (eggs,) = item(found, 'Egg').required.totals
    assert eggs.amount == approx(75)
    assert eggs.entered == Entered(unit=None, item_size=ItemSize.L, region='us', amount=approx(1.5))


def test_a_variant_and_its_base_together():
    found = shop_many((cookies(), 1.0, None), (cookies(), 2.0, vegan_cookies()))
    # The vegan cookies swap the butter for 40 ml oil: butter is the base's alone, 50 g.
    assert grams(found, 'Butter') == approx(50)
    assert shares(found, 'Butter') == [(0, [('g', approx(50))])]
    # Oil: 2 x 40 ml = 80 ml, the variant's alone, kept in millilitres.
    assert shares(found, 'Sunflower oil') == [(1, [('ml', approx(80))])]
    # Flour from both: 100 g + 2 x 100 g = 300 g. Eggs: 1 + 2 = 3 large US, 150 g.
    assert grams(found, 'Flour') == approx(300)
    assert shares(found, 'Flour') == [(0, [('g', approx(100))]), (1, [('g', approx(200))])]
    (eggs,) = item(found, 'Egg').required.totals
    assert eggs.entered == Entered(unit=None, item_size=ItemSize.L, region='us', amount=approx(3))


def test_parts_that_cannot_be_converted_stay_beside_the_total_across_recipes():
    found = shop_many((pantry(), 1.0, None), (cake(), 1.0, None), (dip(), 1.0, None))
    # Butter: the tart's 100 g + its glaze's 2 tbsp (29.5735295625 ml x 0.911 = 26.9414854314375 g), joined by
    # the density: 126.9414854314375 g; the cake's 2 x 100 + 150 + 25 = 375 g. 501.9414854314375 g.
    (butter,) = item(found, 'Butter').required.totals
    assert (butter.unit, butter.amount) == ('g', approx(501.9414854314375))
    assert shares(found, 'Butter') == [(0, [('g', approx(126.9414854314375))]), (1, [('g', approx(375))])]
    # Milk has no density: the glaze's 50 g stay grams; the tart's 100 ml and the buttercream's 2 tbsp
    # (29.5735295625 ml) are 129.5735295625 ml, a second total, never one guessed.
    totals = item(found, 'Milk').required.totals
    assert [(t.unit, t.amount) for t in totals] == [('g', approx(50)), ('ml', approx(129.5735295625))]
    assert shares(found, 'Milk') == [
        (0, [('g', approx(50)), ('ml', approx(100))]),
        (1, [('ml', approx(29.5735295625))]),
    ]
    # Eggs, all large, no kitchen region: the tart's range "2-3" at its high end (3 US, 150 g) and the cake's 2 x 2
    # = 4 US (200 g) are 7 US large, 350 g. The custard's 1 has no region: with no kitchen region nothing to take it
    # as, so it is a count of its own, never folded into the US eggs.
    assert item(found, 'Egg').required.totals == (
        Total(approx(350), 'g', Entered(None, ItemSize.L, 'us', approx(7)), has_range=True),
        CountTotal(approx(1), None, ItemSize.L, None, UnknownWeight.REGION_UNKNOWN, has_range=False),
    )
    # Each share by the same rules: the tart up to 3 US large (150 g) and the custard's 1 apart; the cake 4 (200 g).
    egg_shares = [(s.source, s.required.totals) for s in item(found, 'Egg').by_source]
    assert [(source, [(type(t).__name__, t.amount, t.has_range) for t in of]) for source, of in egg_shares] == [
        (0, [('Total', approx(150), True), ('CountTotal', approx(1), False)]),
        (1, [('Total', approx(200), False)]),
    ]
    assert [(p.source, p.excluded) for p in item(found, 'Egg').required.parts if p.excluded] == []
    # Tomatoes: the dip's 400 g is summed; the tart's "2 cans" (free text) is summed by its unit beside it.
    assert shares(found, 'Tinned tomatoes') == [(0, [('cans', approx(2))]), (2, [('g', approx(400))])]
    assert item(found, 'Tinned tomatoes').required.totals == (
        Total(approx(400), 'g', Entered('g', None, None, approx(400)), has_range=False),
        FreeTextTotal(approx(2), 'cans', has_range=False),
    )
    assert excluded(found, 'Tinned tomatoes') == []
    # Optional hazelnuts stay their own total: the tart's 50 g, out of the required 20 g.
    hazelnuts = item(found, 'Hazelnuts')
    assert [(t.unit, t.amount) for t in hazelnuts.required.totals] == [('g', approx(20))]
    assert [(t.unit, t.amount) for t in hazelnuts.optional.totals] == [('g', approx(50))]
    # The tart's flagged sub-recipes say they are the tart's (the first chosen).
    assert found.flagged == (
        FlaggedSubRecipe(uid(107), 'Candied hazelnuts', SubRecipeProblem.AMOUNT_UNKNOWN, source=0),
        FlaggedSubRecipe(uid(108), 'Mystery sauce', SubRecipeProblem.NO_LINES, source=0),
    )


def test_a_flag_names_the_chosen_recipe_it_is_under():
    found = shop_many((dip(), 1.0, None), (pantry(), 1.0, None))
    assert [(f.title, f.source) for f in found.flagged] == [('Candied hazelnuts', 1), ('Mystery sauce', 1)]


def test_one_recipe_has_one_share():
    found = shop(cake(), 1.5)
    assert shares(found, 'Butter') == [(0, [('g', approx(562.5))])]


# --- counts and amount words summed as they are -------------------------------------------------------

# A pantry of invented ingredients with no weight per item.
ONION = Ingredient(uid(300), 'Onion')
GARLIC = Ingredient(uid(301), 'Garlic')
SALT = Ingredient(uid(302), 'Salt')
PEPPER = Ingredient(uid(303), 'Pepper')
# Weighed in the US only (as seeded eggs are): a recipe with no region has no grams for it.
LIME = Ingredient(uid(304), 'Lime', item_weights={(ItemSize.EACH, 'us'): ItemWeight(70)})
MORE = {i.id: i for i in (ONION, GARLIC, SALT, PEPPER, LIME)}


def counted(line_id, position, quantity, unit, food: Ingredient, normalised=None, text=None, **fields):
    """A line of one of the ingredients above, as the repository reads it back."""
    if text is None and quantity is not None:
        text = f'{quantity:g}' if unit is None else f'{quantity:g} {unit}'
    return IngredientLine(
        id=line_id,
        position=position,
        quantity_text=text,
        quantity=quantity,
        unit=unit,
        ingredient_id=food.id,
        ingredient_name=food.name,
        normalised_quantity=normalised,
        normalised_unit=None if normalised is None else 'g',
        **fields,
    )


def shop_more(top: Recipe, *subs: Recipe, factor: float = 1.0) -> ShoppingList:
    tree = resolve(top, None, library(top, *subs))
    return shopping_list(scale_resolved(tree, factor, leavening_ingredient_ids=()), {**INGREDIENTS, **MORE}.get)


def curd(*lines: IngredientLine, region=None) -> Recipe:
    return Recipe(id=uid(310), title='Curd', yield_quantity=1, yield_unit='jar', region=region, lines=lines)


def test_three_and_four_and_a_half_lemons_are_seven_and_a_half():
    # The cake asks for 3 lemons; its curd 3 lemons, made 1.5 times: 4.5 lemons. 3 + 4.5 = 7.5 lemons.
    top = Recipe(
        id=uid(311),
        title='Lemon cake',
        lines=(
            line(uid(312), 0, 3, None, LEMON, None),
            sub(uid(313), 1, 1.5, 'x', curd(line(uid(314), 0, 3, None, LEMON, None))),
        ),
    )
    found = shop_more(top, curd(line(uid(314), 0, 3, None, LEMON, None)))
    (lemons,) = item(found, 'Lemon').required.totals
    assert isinstance(lemons, CountTotal)
    assert (lemons.amount, lemons.unit, lemons.item_size, lemons.has_range) == (approx(7.5), None, ItemSize.EACH, False)
    # Every part is in the total, none set aside.
    assert [p.excluded for p in item(found, 'Lemon').required.parts] == [None, None]


def test_counts_of_different_sizes_or_units_stay_separate_counts():
    inner = curd(
        counted(uid(321), 0, 1, None, ONION, item_size='l'),
        counted(uid(322), 1, 1, 'clove', GARLIC),
    )
    top = Recipe(
        id=uid(323),
        title='Stew',
        lines=(
            counted(uid(324), 0, 3, None, ONION, item_size='l'),
            counted(uid(325), 1, 2, None, ONION, item_size='s'),
            sub(uid(326), 2, 2, 'x', inner),
            counted(uid(327), 3, 2, 'cloves', GARLIC),  # "cloves" is the clove: one unit
            counted(uid(328), 4, 1, None, GARLIC),  # a bare count is a piece (a head, say), not a clove
            counted(uid(329), 5, 1, 'piece', GARLIC),  # the same unit as a bare count
        ),
    )
    found = shop_more(top, inner)
    # Onions: 3 large + 2 x 1 large = 5 large; 2 small apart, never one number of onions.
    onions = item(found, 'Onion').required.totals
    assert [(t.amount, t.unit, t.item_size) for t in onions] == [
        (approx(5), None, ItemSize.L),
        (approx(2), None, ItemSize.S),
    ]
    # Garlic: 2 x 1 clove + 2 cloves = 4 cloves; 1 bare + 1 piece = 2 pieces, a separate count.
    garlic = item(found, 'Garlic').required.totals
    assert [(t.amount, t.unit, t.item_size) for t in garlic] == [
        (approx(4), 'clove', ItemSize.EACH),
        (approx(2), None, ItemSize.EACH),
    ]


def test_a_count_weighed_in_one_region_only_keeps_its_grams_beside_a_count_of_unknown_region():
    # Limes are weighed by region (US only), as eggs are. The cake (US) has 2 limes of 70 g = 140 g, and 50 g of lime
    # in grams (zest, say): 190 g. The curd (no region) has 1 lime, made twice: 2 limes with no grams, a count of
    # their own beside the grams, never folded into them. There is no kitchen region to take them as.
    inner = curd(counted(uid(331), 0, 1, None, LIME))
    top = Recipe(
        id=uid(332),
        title='Lime cake',
        region='us',
        lines=(
            counted(uid(333), 0, 2, None, LIME, 140),
            sub(uid(334), 1, 2, 'x', inner),
            counted(uid(335), 2, 50, 'g', LIME, 50),
        ),
    )
    found = shop_more(top, inner)
    grams_total, count = item(found, 'Lime').required.totals
    assert isinstance(grams_total, Total)
    assert (grams_total.amount, grams_total.unit, grams_total.entered) == (approx(190), 'g', None)
    assert count == CountTotal(
        amount=approx(2),
        unit=None,
        item_size=ItemSize.EACH,
        region=None,
        weight_unknown=UnknownWeight.REGION_UNKNOWN,
        has_range=False,
    )


def test_counts_all_weighed_are_still_summed_in_grams():
    # Every lime has a weight: 2 x 70 g + 1 x 70 g = 210 g, entered as 3 limes (shown count first by display).
    top = Recipe(
        id=uid(336),
        title='Lime tart',
        region='us',
        lines=(counted(uid(337), 0, 2, None, LIME, 140), counted(uid(338), 1, 1, None, LIME, 70)),
    )
    (total,) = item(shop_more(top), 'Lime').required.totals
    assert isinstance(total, Total)
    assert (total.amount, total.unit) == (approx(210), 'g')
    assert total.entered == Entered(unit=None, item_size=ItemSize.EACH, region='us', amount=approx(3))


def test_two_pinches_are_two_pinches_at_any_scale():
    # "a pinch" in the soup and "pinch of" in its stock: 2 pinches. Made twice, still 2: a pinch is never scaled.
    inner = curd(counted(uid(341), 0, None, None, SALT, text='pinch of'))
    top = Recipe(
        id=uid(342),
        title='Soup',
        lines=(counted(uid(343), 0, None, None, SALT, text='a pinch'), sub(uid(344), 1, 1, 'x', inner)),
    )
    found = shop_more(top, inner, factor=2.0)
    assert item(found, 'Salt').required.totals == (WordTotal(word='pinch', count=2),)
    assert [p.excluded for p in item(found, 'Salt').required.parts] == [None, None]


def test_a_pinch_and_a_dash_stay_apart():
    top = Recipe(
        id=uid(345),
        title='Eggs',
        lines=(
            counted(uid(346), 0, None, None, PEPPER, text='a pinch'),
            counted(uid(347), 1, None, None, PEPPER, text='a dash'),
            counted(uid(348), 2, None, None, PEPPER, text='A pinch'),
            counted(uid(349), 3, None, None, PEPPER, text='to taste'),
            counted(uid(350), 4, None, None, PEPPER, text=None),
        ),
    )
    found = shop_more(top)
    # 2 pinches and 1 dash, in the order first met; "to taste" and the empty amount listed, never summed.
    assert item(found, 'Pepper').required.totals == (WordTotal('pinch', 2), WordTotal('dash', 1))
    assert excluded(found, 'Pepper') == [(Excluded.UNMEASURED, None), (Excluded.UNMEASURED, None)]


def test_an_optional_pinch_is_summed_apart():
    top = Recipe(
        id=uid(351),
        title='Salad',
        lines=(
            counted(uid(352), 0, None, None, SALT, text='a pinch'),
            counted(uid(353), 1, None, None, SALT, text='a pinch', optional=True),
        ),
    )
    salt = item(shop_more(top), 'Salt')
    assert salt.required.totals == (WordTotal('pinch', 1),)
    assert salt.optional.totals == (WordTotal('pinch', 1),)


def test_counts_and_pinches_in_a_sub_recipe_of_unknown_amount_are_not_summed():
    # How much of the dressing is made is unknown, so its lemon and its pinch are listed as written.
    inner = curd(line(uid(361), 0, 2, None, LEMON, None), counted(uid(362), 1, None, None, SALT, text='a pinch'))
    top = Recipe(id=uid(363), title='Bowl', lines=(sub(uid(364), 0, None, None, inner),))
    found = shop_more(top, inner)
    assert item(found, 'Lemon').required.totals == ()
    assert excluded(found, 'Lemon') == [(Excluded.SUB_RECIPE_AMOUNT_UNKNOWN, approx(2))]
    assert item(found, 'Salt').required.totals == ()
    assert excluded(found, 'Salt') == [(Excluded.SUB_RECIPE_AMOUNT_UNKNOWN, None)]


def test_limes_across_two_recipes_with_each_share():
    # Limes are weighed by region (US only). The cake (US) weighs its 3 limes, 70 g each: 210 g. The tart (no region)
    # has 3 limes made 1.5 times: 4.5 with no grams, and no kitchen region to take them as: a count of their own,
    # never folded into the cake's. Each share is summed by the same rules.
    cake_ = Recipe(id=uid(370), title='Cake', region='us', lines=(counted(uid(371), 0, 3, None, LIME, 210),))
    tart = Recipe(id=uid(372), title='Tart', lines=(counted(uid(373), 0, 3, None, LIME),))
    lib = library(cake_, tart)
    trees = [
        scale_resolved(resolve(cake_, None, lib), 1.0, leavening_ingredient_ids=()),
        scale_resolved(resolve(tart, None, lib), 1.5, leavening_ingredient_ids=()),
    ]
    found = combined_shopping_list(trees, {**INGREDIENTS, **MORE}.get)
    lime = item(found, 'Lime')
    weighed = Total(approx(210), 'g', Entered(None, ItemSize.EACH, 'us', approx(3)), has_range=False)
    unweighed = CountTotal(approx(4.5), None, ItemSize.EACH, None, UnknownWeight.REGION_UNKNOWN, False)
    assert lime.required.totals == (weighed, unweighed)
    assert [(s.source, s.required.totals) for s in lime.by_source] == [(0, (weighed,)), (1, (unweighed,))]


def test_a_share_of_only_weighed_counts_keeps_its_grams_when_the_whole_has_them():
    # Both recipes are US and weigh their limes: 2 x 70 g + 1 x 70 g = 210 g, and each share stays in grams.
    one = Recipe(id=uid(374), title='One', region='us', lines=(counted(uid(375), 0, 2, None, LIME, 140),))
    two = Recipe(id=uid(376), title='Two', region='us', lines=(counted(uid(377), 0, 1, None, LIME, 70),))
    lib = library(one, two)
    trees = [scale_resolved(resolve(r, None, lib), 1.0, leavening_ingredient_ids=()) for r in (one, two)]
    lime = item(combined_shopping_list(trees, {**INGREDIENTS, **MORE}.get), 'Lime')
    assert [(t.unit, t.amount) for t in lime.required.totals] == [('g', approx(210))]
    assert [[(t.unit, t.amount) for t in s.required.totals] for s in lime.by_source] == [
        [('g', approx(140))],
        [('g', approx(70))],
    ]


def test_a_weight_too_large_to_sum_is_listed_never_lost():
    # 1e308 lb has no grams (too large for a float), and it is no count: it is listed, not dropped.
    top = Recipe(id=uid(220), title='Silo', lines=(line(uid(221), 0, 1e308, 'lb', FLOUR, None),))
    found = shop_more(top)
    assert item(found, 'Flour').required.totals == ()
    assert excluded(found, 'Flour') == [(Excluded.UNMEASURED, approx(1e308))]


L, M = ItemSize.L, ItemSize.M


# --- eggs of several regions, merged into the kitchen's own ---------------------------------------------------
# Hand-worked against the egg above: US L 50 g, M 44 g, XL 56 g; EU L 60 g, M 51 g. The kitchen's eggs are a whole
# count if one is within 5 % (L first), else to the nearest half, else to one decimal.


def egg_line(line_id, position, quantity, grams, unit=None, **fields):
    return line(line_id, position, quantity, unit, EGG, grams, **fields)


def bake(*lines: IngredientLine, region='us') -> Recipe:
    return Recipe(id=uid(300), title='Bake', region=region, lines=lines)


def dough(*lines: IngredientLine, region) -> Recipe:
    return Recipe(id=uid(301), title='Dough', yield_quantity=1, yield_unit='batch', region=region, lines=lines)


def shop_bake(top: Recipe, *subs: Recipe, kitchen: str | None) -> ShoppingList:
    return shop(top, 1.0, None, *subs, kitchen=kitchen)


def test_us_and_eu_large_eggs_merge_into_one_count_of_the_kitchens_eggs():
    # 2 US large = 100 g, and the EU dough's 1 large = 60 g: 160 g. Whole, EU kitchen: L 160/60 = 2.67 -> 3 = 180 g
    # (+12.5 %), out; M 160/51 = 3.14 -> 3 = 153 g (-4.4 %), in: 3 medium.
    inner = dough(egg_line(uid(311), 0, 1, 60), region='eu')
    top = bake(egg_line(uid(312), 0, 2, 100), sub(uid(313), 1, 1, 'x', inner))
    (eggs,) = item(shop_bake(top, inner, kitchen='eu'), 'Egg').required.totals
    assert eggs == Total(approx(160), 'g', entered=None, has_range=False, assumed=None, kitchen=Translation(3, M, 153))


def test_a_total_between_whole_eggs_is_a_half():
    # 1 US large = 50 g, and 25 g of egg typed in grams: 75 g. Whole: L 1.25 -> 1 = 60 g (-20 %), M 1.47 -> 1 = 51 g
    # (-32 %). Halves: L 1.25 -> 1½ = 90 g (+20 %); M 1.47 -> 1½ = 76.5 g (+2 %): 1½ medium.
    top = bake(egg_line(uid(321), 0, 1, 50), egg_line(uid(322), 1, 25, 25, 'g'))
    (eggs,) = item(shop_bake(top, kitchen='eu'), 'Egg').required.totals
    assert eggs.amount == approx(75)
    assert eggs.kitchen == Translation(1.5, M, 76.5, per_item=2)


def test_a_total_a_half_cannot_reach_within_five_percent_is_one_decimal():
    # 1 US large = 50 g, and the EU dough's 1 large = 60 g: 110 g. Whole: L 1.83 -> 2 = 120 g (+9.1 %), M 2.16 -> 2
    # = 102 g (-7.3 %). Halves give the same 2 L and 2 M. One decimal: L 1.83 -> 1.8 = 108 g: 1.8 large.
    inner = dough(egg_line(uid(331), 0, 1, 60), region='eu')
    top = bake(egg_line(uid(332), 0, 1, 50), sub(uid(333), 1, 1, 'x', inner))
    (eggs,) = item(shop_bake(top, inner, kitchen='eu'), 'Egg').required.totals
    assert eggs.amount == approx(110)
    assert eggs.kitchen == Translation(1.8, L, approx(108), per_item=10)


def test_eggs_of_unknown_region_are_weighed_as_the_kitchens_and_merged():
    # 2 US large = 100 g; the dough has no region, so its 2 large are taken as 2 EU large = 120 g: 220 g, of which
    # 2 eggs are assumed EU. Whole: L 3.67 -> 4 = 240 g (+9.1 %), M 4.31 -> 4 = 204 g (-7.3 %). Halves: L 3.67 -> 3½
    # = 210 g (-4.5 %): 3½ large.
    inner = dough(egg_line(uid(341), 0, 2, None), region=None)
    top = bake(egg_line(uid(342), 0, 2, 100), sub(uid(343), 1, 1, 'x', inner))
    (eggs,) = item(shop_bake(top, inner, kitchen='eu'), 'Egg').required.totals
    assert eggs == Total(
        approx(220),
        'g',
        entered=None,
        has_range=False,
        assumed=Assumed(approx(2), 'eu'),
        kitchen=Translation(3.5, L, 210, per_item=2),
    )


def test_eggs_all_of_the_kitchens_own_size_stay_as_entered():
    # 2 EU large in the bake and 1 of no region, taken as EU large: 3 large, 180 g, already the kitchen's eggs.
    inner = dough(egg_line(uid(351), 0, 1, None), region=None)
    top = bake(egg_line(uid(352), 0, 2, 120), sub(uid(353), 1, 1, 'x', inner), region='eu')
    (eggs,) = item(shop_bake(top, inner, kitchen='eu'), 'Egg').required.totals
    assert eggs.amount == approx(180)
    assert eggs.entered == Entered(unit=None, item_size=L, region='eu', amount=approx(3))
    assert eggs.assumed == Assumed(approx(1), 'eu')
    assert eggs.kitchen is None


def test_an_egg_of_unknown_region_in_a_size_the_kitchen_has_no_weight_for_stays_a_count():
    # The dough's 1 extra large egg has no region, and the EU kitchen has no extra-large weight: never guessed. It is
    # a count of its own beside the bake's 2 US large (100 g = 2 medium EU, 102 g, +2 %).
    inner = dough(egg_line(uid(361), 0, 1, None, item_size='xl'), region=None)
    top = bake(egg_line(uid(362), 0, 2, 100), sub(uid(363), 1, 1, 'x', inner))
    grams_total, count = item(shop_bake(top, inner, kitchen='eu'), 'Egg').required.totals
    assert (grams_total.amount, grams_total.assumed, grams_total.kitchen) == (approx(100), None, Translation(2, M, 102))
    assert count == CountTotal(approx(1), None, ItemSize.XL, None, UnknownWeight.REGION_UNKNOWN, has_range=False)


def test_with_no_kitchen_region_eggs_are_summed_in_grams_and_unknown_ones_counted_apart():
    # No kitchen: 2 US large (100 g) and 1 EU large (60 g) are 160 g, entered in two regions, so in grams. The
    # dough's 2 large of no region cannot be weighed: a count of 2 large, region unknown.
    eu = Recipe(
        id=uid(370),
        title='Brioche',
        yield_quantity=1,
        yield_unit='loaf',
        region='eu',
        lines=(egg_line(uid(371), 0, 1, 60),),
    )
    unknown = dough(egg_line(uid(372), 0, 2, None), region=None)
    top = bake(egg_line(uid(373), 0, 2, 100), sub(uid(374), 1, 1, 'x', eu), sub(uid(375), 2, 1, 'x', unknown))
    grams_total, count = item(shop_bake(top, eu, unknown, kitchen=None), 'Egg').required.totals
    assert grams_total == Total(approx(160), 'g', entered=None, has_range=False)
    assert count == CountTotal(approx(2), None, L, None, UnknownWeight.REGION_UNKNOWN, has_range=False)


def test_optional_eggs_are_merged_into_their_own_total():
    # Required: 2 US large = 100 g; EU kitchen, whole: L 1.67 -> 2 = 120 g (+20 %), M 1.96 -> 2 = 102 g (+2 %):
    # 2 medium.
    # Optional: 1 US large (50 g) + 1 of no region, taken as EU large (60 g) = 110 g: 1.8 large, as worked above.
    inner = dough(egg_line(uid(381), 0, 1, None), region=None)
    top = bake(
        egg_line(uid(382), 0, 2, 100),
        egg_line(uid(383), 1, 1, 50, optional=True),
        sub(uid(384), 2, 1, 'x', inner, optional=True),
    )
    eggs = item(shop_bake(top, inner, kitchen='eu'), 'Egg')
    (required,) = eggs.required.totals
    assert (required.amount, required.assumed, required.kitchen) == (approx(100), None, Translation(2, M, 102))
    (optional,) = eggs.optional.totals
    assert (optional.amount, optional.assumed) == (approx(110), Assumed(approx(1), 'eu'))
    assert optional.kitchen == Translation(1.8, L, approx(108), per_item=10)


# --- free-text units, summed by unit -----------------------------------------------------------------------


def test_cans_and_cans_are_summed_and_a_jar_stays_apart():
    # "2 cans" in the stew, and its sauce's "2 Cans" made twice: 2 + 4 = 6 cans, one unit whatever the case. The
    # sauce's "1 can" is the same unit, made twice: 6 + 2 = 8 cans. "1 jar" is another unit: 1 jar, apart.
    inner = curd(
        counted(uid(391), 0, 2, 'Cans', ONION),
        counted(uid(392), 1, 1, 'can', ONION),
    )
    top = Recipe(
        id=uid(393),
        title='Stew',
        lines=(
            counted(uid(394), 0, 2, 'cans', ONION),
            sub(uid(395), 1, 2, 'x', inner),
            counted(uid(396), 2, 1, 'jar', ONION),
        ),
    )
    found = shop_more(top, inner)
    assert item(found, 'Onion').required.totals == (
        FreeTextTotal(approx(8), 'cans', has_range=False),
        FreeTextTotal(approx(1), 'jar', has_range=False),
    )
    assert excluded(found, 'Onion') == []


# --- shares of eggs in the kitchen's own, across recipes ------------------------------------------------------


def shop_recipes(*recipes: Recipe, kitchen: str | None) -> ShoppingList:
    lib = library(*recipes)
    trees = [scale_resolved(resolve(r, None, lib), 1.0, leavening_ingredient_ids=()) for r in recipes]
    return combined_shopping_list(trees, INGREDIENTS.get, kitchen)


def egg_recipe(n: int, title: str, quantity: float, grams: float | None, region: str | None) -> Recipe:
    return Recipe(id=uid(400 + n), title=title, region=region, lines=(egg_line(uid(450 + n), 0, quantity, grams),))


def test_shares_of_merged_eggs_are_in_the_totals_size_and_add_up_to_it():
    # EU kitchen. The cake (US) has 2 large = 100 g; the tart (no region) 2 large, taken as EU large = 120 g. Total
    # 220 g: 3½ large (210 g), as worked above. Shares in halves of a 60 g egg: cake 100/30 = 3.33 halves, tart
    # 120/30 = 4 halves; rounded down 3 + 4 = 7 halves = 3½: cake 1½ large (90 g), tart 2 large (120 g).
    cake_ = egg_recipe(1, 'Cake', 2, 100, 'us')
    tart = egg_recipe(2, 'Tart', 2, None, None)
    eggs = item(shop_recipes(cake_, tart, kitchen='eu'), 'Egg')
    (total,) = eggs.required.totals
    assert (total.amount, total.kitchen, total.assumed) == (approx(220), Translation(3.5, L, 210, 2), Assumed(2, 'eu'))
    by_share = [(s.source, s.required.totals) for s in eggs.by_source]
    assert [(source, t.amount, t.kitchen, t.assumed) for source, (t,) in by_share] == [
        (0, approx(100), Translation(1.5, L, 90, 2), None),
        (1, approx(120), Translation(2, L, 120, 2), Assumed(2, 'eu')),
    ]


def test_shares_left_over_from_rounding_down_go_to_the_largest_remainders():
    # EU kitchen, three US recipes with 1 large egg each, 50 g: 150 g in all, 3 medium (153 g, +2 %). Each share is
    # 50/51 = 0.98 of a medium egg, rounded down to 0; the 3 eggs left go one each, so the shares are 1 + 1 + 1 = 3,
    # never 0 + 0 + 0 nor each rounded on its own.
    recipes = [egg_recipe(n, f'Bake {n}', 1, 50, 'us') for n in (3, 4, 5)]
    eggs = item(shop_recipes(*recipes, kitchen='eu'), 'Egg')
    (total,) = eggs.required.totals
    assert total.kitchen == Translation(3, M, 153)
    assert [s.required.totals[0].kitchen for s in eggs.by_source] == [Translation(1, M, 51)] * 3


def test_shares_are_not_given_in_the_kitchens_eggs_when_the_total_is_not():
    # No kitchen region: grams only, in the total and every share.
    eggs = item(
        shop_recipes(egg_recipe(6, 'Cake', 2, 100, 'us'), egg_recipe(7, 'Brioche', 1, 60, 'eu'), kitchen=None), 'Egg'
    )
    assert eggs.required.totals[0].kitchen is None
    assert [s.required.totals[0].kitchen for s in eggs.by_source] == [None, None]
    # A range in the total: not in the kitchen's eggs, so no share is either, though the cake alone has no range.
    ranged = Recipe(id=uid(408), title='Omelette', region='us', lines=(egg_line(uid(458), 0, 3, 150, text='2-3'),))
    eggs = item(shop_recipes(egg_recipe(9, 'Cake', 2, 100, 'us'), ranged, kitchen='eu'), 'Egg')
    assert eggs.required.totals[0].kitchen is None
    assert [s.required.totals[0].kitchen for s in eggs.by_source] == [None, None]


def test_eggs_all_the_kitchens_own_in_mixed_sizes_stay_in_grams():
    # 2 EU large (120 g) and 1 EU medium (51 g), in an EU kitchen: the cook's own eggs already, in two sizes, so 171 g
    # as summed, never re-sized into "3½ medium".
    top = bake(egg_line(uid(470), 0, 2, 120), egg_line(uid(471), 1, 1, 51, item_size='m'), region='eu')
    (eggs,) = item(shop_bake(top, kitchen='eu'), 'Egg').required.totals
    assert (eggs.amount, eggs.entered, eggs.kitchen) == (approx(171), None, None)


def test_free_text_units_of_different_sizes_stay_apart():
    # "2 small cans" and "1 large can" are no one count: 2 small cans and 1 large can.
    top = Recipe(
        id=uid(472),
        title='Stew',
        lines=(
            counted(uid(473), 0, 2, 'cans', ONION, item_size='s'),
            counted(uid(474), 1, 1, 'can', ONION, item_size='l'),
        ),
    )
    assert item(shop_more(top), 'Onion').required.totals == (
        FreeTextTotal(approx(2), 'cans', has_range=False, item_size=ItemSize.S),
        FreeTextTotal(approx(1), 'can', has_range=False, item_size=ItemSize.L),
    )


@pytest.mark.parametrize(
    ('units', 'expected'),
    [
        # "1 can" + "1 can": 2, and no part spelled for more than one: the plain plural.
        (('can', 'can'), '2 cans'),
        (('box', 'box'), '2 boxes'),
        (('bunch', 'Bunch'), '2 bunches'),
        # An irregular plural, by the inflection table of #124: never "2 loafs".
        (('loaf', 'loaf'), '2 loaves'),
        (('bay leaf', 'bay leaf'), '2 bay leaves'),
        # A plural typed by a part is kept as typed.
        (('can', 'Cans'), '3 Cans'),
    ],
)
def test_a_free_text_total_of_more_than_one_reads_in_the_plural(units, expected):
    first, second = units
    quantity = 2 if second[0].isupper() and second.endswith('s') else 1
    top = Recipe(
        id=uid(475),
        title='Stew',
        lines=(counted(uid(476), 0, 1, first, ONION), counted(uid(477), 1, quantity, second, ONION)),
    )
    (total,) = item(shop_more(top), 'Onion').required.totals
    assert f'{total.amount:g} {total.unit}' == expected


def test_an_irregular_plural_unit_is_one_unit_with_its_singular():
    # "1 bay leaf" and "2 bay leaves" are one free-text unit by #124's irregulars (leaf, leaves): 1 + 2 = 3 bay leaves,
    # spelled as the part typed for more than one.
    top = Recipe(
        id=uid(478),
        title='Stew',
        lines=(counted(uid(479), 0, 1, 'bay leaf', ONION), counted(uid(480), 1, 2, 'bay leaves', ONION)),
    )
    assert item(shop_more(top), 'Onion').required.totals == (FreeTextTotal(approx(3), 'bay leaves', has_range=False),)
