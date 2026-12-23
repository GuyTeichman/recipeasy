"""The recipe view weighs each line in its own recipe's region (#67, PR 1).

Regions are not stored yet, so the view's tree-walking code (`recipe_display.shown_contents`) is driven with
an in-memory scaled tree. Weights are the plan's table (US L 50 g, EU L 60 g); expected values are
worked out by hand in comments. Recipes are invented.
"""

from dataclasses import replace

from recipeasy.domain.catalogue import Ingredient, ItemSize, ItemWeight
from recipeasy.domain.display import DisplayNote, DisplayPreference
from recipeasy.domain.recipe import IngredientLine, Recipe, derive_line
from recipeasy.domain.recipe_display import shown_contents
from recipeasy.domain.scaling import scale_tree


def uid(n: int) -> str:
    return f'00000000-0000-4000-8000-{n:012d}'


EGG = Ingredient(
    id=uid(1),
    name='Egg',
    default_item_size=ItemSize.L,
    item_weights={
        (ItemSize.M, 'us'): ItemWeight(44),
        (ItemSize.L, 'us'): ItemWeight(50),
        (ItemSize.M, 'eu'): ItemWeight(51),
        (ItemSize.L, 'eu'): ItemWeight(60),
    },
)
CAKE, FROSTING = uid(20), uid(21)
CAKE_EGGS, CAKE_FROSTING, FROSTING_EGGS = uid(30), uid(31), uid(32)


def ingredient(ingredient_id: str | None) -> Ingredient | None:
    return EGG if ingredient_id == EGG.id else None


def large_eggs(line_id: str, quantity: float) -> IngredientLine:
    return IngredientLine(
        id=line_id,
        position=0,
        quantity_text=f'{quantity:g} large eggs',
        quantity=quantity,
        unit='egg',
        item_size='l',
        ingredient_id=EGG.id,
    )


def saved(recipe: Recipe) -> Recipe:
    """The recipe as saving leaves it: its lines' derived values worked out in its own region."""
    lines = tuple(
        derive_line(
            line, ingredient=ingredient(line.ingredient_id), sub_recipe_yield=(None, None), region=recipe.region
        )
        for line in recipe.lines
    )
    return replace(recipe, lines=lines)


def text_of(lines, line_id: str):
    return next((line.text, line.note) for line in lines if line.line.id == line_id)


def test_each_sub_recipes_eggs_are_shown_in_its_own_regions_grams():
    frosting = saved(Recipe(id=FROSTING, title='Frosting', region='us', lines=(large_eggs(FROSTING_EGGS, 2),)))
    cake = saved(
        Recipe(
            id=CAKE,
            title='Cake',
            region='eu',
            lines=(
                large_eggs(CAKE_EGGS, 3),
                IngredientLine(id=CAKE_FROSTING, position=1, quantity_text='2', quantity=2, sub_recipe_id=FROSTING),
            ),
        )
    )
    recipes = {CAKE: cake, FROSTING: frosting}
    tree = scale_tree(cake, 1.5, recipes.__getitem__, leavening_ingredient_ids=())

    lines = shown_contents(tree, DisplayPreference.METRIC_WEIGHT, ingredient, None).lines

    assert text_of(lines, CAKE_EGGS) == ('270 g', None)  # 3 x 1.5 = 4.5 EU large eggs x 60 g
    sub_lines = next(line for line in lines if line.line.id == CAKE_FROSTING).sub_recipe.contents.lines
    # 2 x 2 x 1.5 = 6 US large eggs x 50 g; with the cake's EU weight it would be 360 g.
    assert text_of(sub_lines, FROSTING_EGGS) == ('300 g', None)


def test_eggs_in_a_recipe_with_no_region_are_shown_as_typed_with_the_region_unknown_note():
    omelette = saved(Recipe(id=uid(40), title='Omelette', lines=(large_eggs(uid(41), 2),)))
    tree = scale_tree(omelette, 1, {}.__getitem__, leavening_ingredient_ids=())

    lines = shown_contents(tree, DisplayPreference.METRIC_WEIGHT, ingredient, None).lines

    assert text_of(lines, uid(41)) == ('2', DisplayNote.REGION_UNKNOWN)  # the name says 'eggs' (#124)
