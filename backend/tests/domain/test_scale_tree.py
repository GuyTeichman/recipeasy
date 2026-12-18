"""Tests for scaling through sub-recipes (#26): a factor passes down a recipe tree.

Every expected value is worked out by hand in a comment next to it, not taken from the code.
Sample recipes are invented.
"""

from dataclasses import replace

import pytest

from recipeasy.domain.recipe import IngredientLine, Recipe, Step
from recipeasy.domain.scaling import (
    MAX_SUB_RECIPE_DEPTH,
    MAX_SUB_RECIPE_NODES,
    FlagReason,
    FlagTarget,
    ScaledTree,
    ScalingError,
    ScalingFlag,
    SubRecipeCycleError,
    scale,
    scale_tree,
)

# The caller's leavening set, from the ingredient catalogue: only baking powder here.
LEAVENERS = frozenset({'i-bp'})


def approx(value):
    return pytest.approx(value, rel=1e-12)


def ingredient(line_id, position, quantity, unit, name, **kwargs):
    return IngredientLine(
        id=line_id,
        position=position,
        quantity=quantity,
        unit=unit,
        ingredient_id=kwargs.pop('ingredient_id', f'i-{name}'),
        ingredient_name=name,
        **kwargs,
    )


def sub(line_id, position, quantity, unit, sub_recipe: Recipe):
    # As the repository reads it: the sub-recipe's yield comes with the line.
    return IngredientLine(
        id=line_id,
        position=position,
        quantity=quantity,
        unit=unit,
        sub_recipe_id=sub_recipe.id,
        sub_recipe_yield_quantity=sub_recipe.yield_quantity,
        sub_recipe_yield_unit=sub_recipe.yield_unit,
    )


def step(step_id, position, text):
    return Step(id=step_id, position=position, text=text)


def pound_cake() -> Recipe:
    """Invented: a 1 kg pound cake with eggs, a leavening line and a tin."""
    return Recipe(
        id='r-pound',
        title='Pound cake',
        yield_quantity=1,
        yield_unit='kg',
        tin_size='20 cm round',
        lines=(
            ingredient('p-butter', 0, 250, 'g', 'butter'),
            ingredient('p-sugar', 1, 250, 'g', 'sugar'),
            ingredient('p-eggs', 2, 4, 'egg', 'egg'),
            ingredient('p-flour', 3, 250, 'g', 'flour'),
            ingredient('p-bp', 4, 1, 'tsp', 'baking powder', ingredient_id='i-bp'),
        ),
        steps=(step('p-bake', 0, 'Bake for 50 minutes.'),),
    )


def buttercream() -> Recipe:
    """Invented: 800 g of meringue buttercream, no tin."""
    return Recipe(
        id='r-cream',
        title='Meringue buttercream',
        yield_quantity=800,
        yield_unit='g',
        lines=(
            ingredient('c-whites', 0, 3, 'egg', 'egg white'),
            ingredient('c-sugar', 1, 200, 'g', 'sugar'),
            ingredient('c-butter', 2, 400, 'g', 'butter'),
        ),
        steps=(step('c-beat', 0, 'Whisk the whites and sugar, then beat in the butter.'),),
    )


def layer_cake() -> Recipe:
    """Invented: 2x pound cake + 400 g buttercream + 100 g jam."""
    return Recipe(
        id='r-layer',
        title='Layer cake',
        yield_quantity=1,
        yield_unit='cake',
        lines=(
            sub('l-sponge', 0, 2, 'x', pound_cake()),
            sub('l-cream', 1, 400, 'g', buttercream()),
            ingredient('l-jam', 2, 100, 'g', 'jam'),
        ),
        steps=(step('l-stack', 0, 'Sandwich the cakes with jam and cover with buttercream.'),),
    )


def library(*recipes: Recipe):
    """A sub-recipe loader over invented recipes, as the caller would pass it."""
    return {recipe.id: recipe for recipe in recipes}.__getitem__


LOAD = library(pound_cake(), buttercream())


def by_id(recipe: Recipe) -> dict[str, IngredientLine]:
    return {ln.id: ln for ln in recipe.lines}


def flags_on(tree: ScaledTree, target_id: str) -> tuple[ScalingFlag, ...]:
    return tuple(flag for flag in tree.flags if flag.target_id == target_id)


def every_flag(tree: ScaledTree):
    """(recipe id, flag) for the whole tree: this level first, then each sub-recipe depth first."""
    for flag in tree.flags:
        yield tree.recipe.id, flag
    for node in tree.sub_recipes:
        yield from every_flag(node)


def child(tree: ScaledTree, line_id: str) -> ScaledTree:
    (found,) = [node for node in tree.sub_recipes if node.line_id == line_id]
    return found


# --- a sub-recipe line in scale() -----------------------------------------------------------------


def test_multiple_line_scales_as_a_multiple_without_an_unknown_unit_flag():
    result = scale(layer_cake(), 1.5, leavening_ingredient_ids=LEAVENERS)
    sponge = by_id(result.recipe)['l-sponge']
    assert sponge.quantity == approx(3)  # 2x pound cake x 1.5 = 3x
    assert sponge.scaled_by == approx(1.5)
    assert result.flags_for('l-sponge') == ()


def test_fractional_multiple_is_not_a_fractional_count():
    result = scale(layer_cake(), 1.25, leavening_ingredient_ids=LEAVENERS)
    assert by_id(result.recipe)['l-sponge'].quantity == approx(2.5)  # 2x x 1.25 = 2.5x: half a batch is fine
    assert result.flags_for('l-sponge') == ()


@pytest.mark.parametrize('unit', ['X', ' x '])
def test_multiple_unit_is_read_as_sub_recipe_factor_reads_it(unit):
    recipe = replace(layer_cake(), lines=(replace(layer_cake().lines[0], unit=unit),))
    result = scale(recipe, 2, leavening_ingredient_ids=LEAVENERS)
    assert result.recipe.lines[0].quantity == approx(4)  # 2x x 2 = 4x
    assert result.flags_for('l-sponge') == ()


def test_amount_line_scales_as_an_amount():
    result = scale(layer_cake(), 1.5, leavening_ingredient_ids=LEAVENERS)
    assert by_id(result.recipe)['l-cream'].quantity == approx(600)  # 400 g x 1.5 = 600 g
    assert result.flags_for('l-cream') == ()


def test_x_on_an_ingredient_line_is_a_free_text_unit():
    recipe = replace(layer_cake(), lines=(ingredient('l-jam', 0, 2.5, 'x', 'jam'),))
    result = scale(recipe, 2, leavening_ingredient_ids=LEAVENERS)
    # Only a sub-recipe has multiples: "x" here is free text, scaled as a count, 2.5 x 2 = 5.
    assert result.recipe.lines[0].quantity == approx(5)
    assert result.flags_for('l-jam') == ()
    # 2.5 x 1.5 = 3.75: not whole, so flagged as a count is (a multiple never would be).
    halves = scale(recipe, 1.5, leavening_ingredient_ids=LEAVENERS)
    assert halves.flags_for('l-jam') == (ScalingFlag(FlagTarget.LINE, 'l-jam', FlagReason.FRACTIONAL_COUNT),)


def cookies() -> Recipe:
    return Recipe(
        id='r-cookies',
        title='Cookies',
        yield_quantity=24,
        yield_unit='cookies',
        lines=(ingredient('k-eggs', 0, 2, 'egg', 'egg'),),
    )


def test_free_text_amount_of_the_sub_recipes_own_yield_unit_scales():
    tray = Recipe(id='r-tray', title='Cookie tray', lines=(sub('t-cookies', 0, 6, 'Cookies', cookies()),))
    result = scale(tray, 2, leavening_ingredient_ids=LEAVENERS)
    # "6 Cookies" of a batch yielding 24 cookies is a share of that batch, so proportional: 6 x 2 = 12.
    assert result.recipe.lines[0].quantity == approx(12)
    assert result.flags == ()


def test_a_share_of_the_sub_recipes_yield_is_not_flagged_as_a_count():
    tray = Recipe(id='r-tray', title='Cookie tray', lines=(sub('t-cookies', 0, 6, 'cookies', cookies()),))
    result = scale_tree(tray, 1.25, {'r-cookies': cookies()}.__getitem__, leavening_ingredient_ids=LEAVENERS)
    # 6 cookies x 1.25 = 7.5 cookies, a share of the batch: 7.5 / 24 = 0.3125 of it, not half a cookie to fix.
    assert result.recipe.lines[0].quantity == approx(7.5)
    assert result.sub_recipes[0].factor == approx(0.3125)
    assert flags_on(result, 't-cookies') == ()
    # The cookies' 2 eggs x 0.3125 = 0.625 eggs: flagged there, in the sub-recipe.
    assert flags_on(result.sub_recipes[0], 'k-eggs') == (
        ScalingFlag(FlagTarget.LINE, 'k-eggs', FlagReason.FRACTIONAL_COUNT),
    )


def test_free_text_amount_in_another_unit_scales_but_its_sub_recipe_is_unknown():
    tray = Recipe(id='r-tray', title='Cookie tray', lines=(sub('t-cookies', 0, 2, 'trays', cookies()),))
    result = scale_tree(tray, 2, {'r-cookies': cookies()}.__getitem__, leavening_ingredient_ids=LEAVENERS)
    # "2 trays" x 2 = 4 trays, as any free-text amount; how many cookies a tray is stays unknown, so the
    # cookies are shown as stored and the line says so.
    assert result.recipe.lines[0].quantity == approx(4)
    assert result.sub_recipes[0].factor is None
    assert result.flags == (ScalingFlag(FlagTarget.LINE, 't-cookies', FlagReason.UNKNOWN_SUB_RECIPE_FACTOR),)


def test_normalised_quantity_scales_with_the_line():
    recipe = replace(
        pound_cake(), lines=(replace(pound_cake().lines[0], normalised_quantity=250, normalised_unit='g'),)
    )
    scaled = scale(recipe, 1.5, leavening_ingredient_ids=LEAVENERS).recipe.lines[0]
    assert scaled.normalised_quantity == approx(375)  # 250 g x 1.5 = 375 g: never left at the stored amount
    assert scaled.normalised_unit == 'g'


# --- the layer cake at x1.5 ----------------------------------------------------------------------


def test_layer_cake_at_one_and_a_half():
    tree = scale_tree(layer_cake(), 1.5, LOAD, leavening_ingredient_ids=LEAVENERS)

    # The layer cake itself, factor 1.5.
    assert tree.line_id is None
    assert tree.factor == approx(1.5)
    top = by_id(tree.recipe)
    assert top['l-sponge'].quantity == approx(3)  # 2x x 1.5 = 3x pound cake
    assert top['l-cream'].quantity == approx(600)  # 400 g x 1.5 = 600 g buttercream
    assert top['l-jam'].quantity == approx(150)  # 100 g x 1.5 = 150 g
    assert tree.recipe.yield_quantity == approx(1.5)  # 1 cake x 1.5
    # Its own flags: its yield of 1.5 cakes (a count, not whole) and its one step. No tin, no
    # leavening, no unknown unit for "2 x".
    assert tree.flags == (
        ScalingFlag(FlagTarget.RECIPE, 'r-layer', FlagReason.FRACTIONAL_COUNT),
        ScalingFlag(FlagTarget.STEP, 'l-stack', FlagReason.STEP_NEEDS_REVIEW),
    )
    assert [node.line_id for node in tree.sub_recipes] == ['l-sponge', 'l-cream']  # line order

    # Pound cake: 1.5 x 2 = 3 batches.
    sponge = child(tree, 'l-sponge')
    assert sponge.recipe.id == 'r-pound'
    assert sponge.factor == approx(3)
    cake = by_id(sponge.recipe)
    assert cake['p-butter'].quantity == approx(750)  # 250 g x 3
    assert cake['p-sugar'].quantity == approx(750)  # 250 g x 3
    assert cake['p-eggs'].quantity == approx(12)  # 4 eggs x 3 = 12: whole, not flagged
    assert cake['p-flour'].quantity == approx(750)  # 250 g x 3
    assert cake['p-bp'].quantity == approx(3)  # 1 tsp x 3 (flagged: leavening)
    assert sponge.recipe.yield_quantity == approx(3)  # 1 kg x 3 = 3 kg
    assert sponge.flags == (
        ScalingFlag(FlagTarget.LINE, 'p-bp', FlagReason.LEAVENING),
        ScalingFlag(FlagTarget.RECIPE, 'r-pound', FlagReason.TIN_SIZE),  # 3 cakes' worth: not one 20 cm tin
        ScalingFlag(FlagTarget.STEP, 'p-bake', FlagReason.STEP_NEEDS_REVIEW),
    )
    assert sponge.recipe.tin_size == '20 cm round'
    assert sponge.sub_recipes == ()

    # Buttercream: 600 g of an 800 g batch = 0.75 batch (= 1.5 x 400/800).
    cream = child(tree, 'l-cream')
    assert cream.recipe.id == 'r-cream'
    assert cream.factor == approx(0.75)
    icing = by_id(cream.recipe)
    assert icing['c-whites'].quantity == approx(2.25)  # 3 whites x 0.75 = 2.25: fractional, flagged
    assert icing['c-sugar'].quantity == approx(150)  # 200 g x 0.75
    assert icing['c-butter'].quantity == approx(300)  # 400 g x 0.75
    assert cream.recipe.yield_quantity == approx(600)  # 800 g x 0.75 = the 600 g the cake asks for
    assert cream.flags == (
        ScalingFlag(FlagTarget.LINE, 'c-whites', FlagReason.FRACTIONAL_COUNT),
        ScalingFlag(FlagTarget.STEP, 'c-beat', FlagReason.STEP_NEEDS_REVIEW),
    )


def test_every_flag_in_the_tree_names_its_recipe():
    tree = scale_tree(layer_cake(), 1.5, LOAD, leavening_ingredient_ids=LEAVENERS)
    assert [(recipe_id, flag.reason) for recipe_id, flag in every_flag(tree)] == [
        ('r-layer', FlagReason.FRACTIONAL_COUNT),  # 1.5 cakes
        ('r-layer', FlagReason.STEP_NEEDS_REVIEW),
        ('r-pound', FlagReason.LEAVENING),
        ('r-pound', FlagReason.TIN_SIZE),
        ('r-pound', FlagReason.STEP_NEEDS_REVIEW),
        ('r-cream', FlagReason.FRACTIONAL_COUNT),
        ('r-cream', FlagReason.STEP_NEEDS_REVIEW),
    ]


def test_each_sub_recipe_tin_surfaces():
    cream_in_a_tin = replace(buttercream(), tin_size='piping bag')
    tree = scale_tree(layer_cake(), 1.5, library(pound_cake(), cream_in_a_tin), leavening_ingredient_ids=LEAVENERS)
    tins = [(recipe_id, flag.target_id) for recipe_id, flag in every_flag(tree) if flag.reason is FlagReason.TIN_SIZE]
    assert tins == [('r-pound', 'r-pound'), ('r-cream', 'r-cream')]


def test_at_factor_one_sub_recipes_still_scale_by_their_lines():
    tree = scale_tree(layer_cake(), 1, LOAD, leavening_ingredient_ids=LEAVENERS)
    assert tree.recipe == layer_cake()  # factor 1 changes nothing at the top...
    assert tree.flags == ()
    sponge = child(tree, 'l-sponge')
    assert sponge.factor == approx(2)  # ...but the cake takes 2x pound cake: 1 x 2
    assert by_id(sponge.recipe)['p-eggs'].quantity == approx(8)  # 4 eggs x 2
    assert ScalingFlag(FlagTarget.RECIPE, 'r-pound', FlagReason.TIN_SIZE) in sponge.flags
    cream = child(tree, 'l-cream')
    assert cream.factor == approx(0.5)  # 400 g of an 800 g batch
    assert by_id(cream.recipe)['c-whites'].quantity == approx(1.5)  # 3 x 0.5, flagged
    assert ScalingFlag(FlagTarget.LINE, 'c-whites', FlagReason.FRACTIONAL_COUNT) in cream.flags


def test_the_same_sub_recipe_twice_is_scaled_once_per_line():
    recipe = replace(
        layer_cake(),
        lines=(sub('l-cream', 0, 400, 'g', buttercream()), sub('l-cream-2', 1, 200, 'g', buttercream())),
    )
    tree = scale_tree(recipe, 2, LOAD, leavening_ingredient_ids=LEAVENERS)
    assert [(node.line_id, node.factor) for node in tree.sub_recipes] == [
        ('l-cream', approx(1)),  # 2 x 400/800
        ('l-cream-2', approx(0.5)),  # 2 x 200/800
    ]


def test_input_recipes_are_not_modified():
    cake = layer_cake()
    scale_tree(cake, 1.5, LOAD, leavening_ingredient_ids=LEAVENERS)
    assert cake == layer_cake()
    assert LOAD('r-pound') == pound_cake()


@pytest.mark.parametrize('factor', [0, -1, float('inf'), float('nan')])
def test_factor_must_be_positive_and_finite(factor):
    with pytest.raises(ValueError):
        scale_tree(layer_cake(), factor, LOAD, leavening_ingredient_ids=LEAVENERS)


# --- deeper trees --------------------------------------------------------------------------------


def chain() -> tuple[Recipe, Recipe, Recipe]:
    """Invented 3 levels: a party box takes 2x a cake box, which takes 300 g of a 600 g crumble."""
    crumble = Recipe(
        id='r-crumble',
        title='Crumble',
        yield_quantity=600,
        yield_unit='g',
        lines=(ingredient('cr-flour', 0, 200, 'g', 'flour'), ingredient('cr-egg', 1, 1, 'egg', 'egg')),
    )
    cake_box = Recipe(
        id='r-box',
        title='Cake box',
        yield_quantity=4,
        yield_unit='slices',
        lines=(sub('b-crumble', 0, 300, 'g', crumble), ingredient('b-fruit', 1, 500, 'g', 'apples')),
    )
    party = Recipe(id='r-party', title='Party box', lines=(sub('pa-box', 0, 2, 'x', cake_box),))
    return party, cake_box, crumble


def test_three_level_chain_multiplies_factors_down():
    party, cake_box, crumble = chain()
    tree = scale_tree(party, 3, library(cake_box, crumble), leavening_ingredient_ids=LEAVENERS)
    assert by_id(tree.recipe)['pa-box'].quantity == approx(6)  # 2x x 3 = 6x cake box
    box = child(tree, 'pa-box')
    assert box.factor == approx(6)  # 3 x 2
    assert by_id(box.recipe)['b-crumble'].quantity == approx(1800)  # 300 g x 6
    assert by_id(box.recipe)['b-fruit'].quantity == approx(3000)  # 500 g x 6
    assert box.recipe.yield_quantity == approx(24)  # 4 slices x 6
    bottom = child(box, 'b-crumble')
    assert bottom.factor == approx(3)  # 6 x 300/600 = 3 (= 1800 g of a 600 g batch)
    assert by_id(bottom.recipe)['cr-flour'].quantity == approx(600)  # 200 g x 3
    assert by_id(bottom.recipe)['cr-egg'].quantity == approx(3)  # 1 egg x 3: whole, not flagged
    assert bottom.flags == ()
    assert bottom.sub_recipes == ()


def test_sub_recipe_factor_uses_the_loaded_sub_recipes_yield():
    party, cake_box, crumble = chain()
    # The loaded crumble now yields 900 g; the line's copy of the yield (600 g) is out of date.
    bigger = replace(crumble, yield_quantity=900)
    tree = scale_tree(cake_box, 1, library(bigger), leavening_ingredient_ids=LEAVENERS)
    assert child(tree, 'b-crumble').factor == approx(1 / 3)  # 300 g of a 900 g batch


def test_cycle_is_refused():
    a = Recipe(
        id='r-a', title='A', lines=(IngredientLine(id='a-b', position=0, quantity=1, unit='x', sub_recipe_id='r-b'),)
    )
    b = Recipe(
        id='r-b', title='B', lines=(IngredientLine(id='b-a', position=0, quantity=1, unit='x', sub_recipe_id='r-a'),)
    )
    with pytest.raises(SubRecipeCycleError):
        scale_tree(a, 2, library(a, b), leavening_ingredient_ids=LEAVENERS)


def test_self_reference_is_refused():
    a = Recipe(
        id='r-a', title='A', lines=(IngredientLine(id='a-a', position=0, quantity=1, unit='x', sub_recipe_id='r-a'),)
    )
    with pytest.raises(SubRecipeCycleError):
        scale_tree(a, 2, library(a), leavening_ingredient_ids=LEAVENERS)


def nested(depth: int) -> tuple[Recipe, list[Recipe]]:
    """A chain of `depth` levels below the top: r-0 takes 1x r-1, ..., r-(depth-1) takes 1x r-depth."""
    recipes = [Recipe(id=f'r-{depth}', title=f'Level {depth}')]
    for level in range(depth - 1, -1, -1):
        line = IngredientLine(id=f'l-{level}', position=0, quantity=1, unit='x', sub_recipe_id=f'r-{level + 1}')
        recipes.append(Recipe(id=f'r-{level}', title=f'Level {level}', lines=(line,)))
    return recipes[-1], recipes


def test_tree_as_deep_as_the_limit_is_scaled():
    top, recipes = nested(MAX_SUB_RECIPE_DEPTH)
    tree = scale_tree(top, 2, library(*recipes), leavening_ingredient_ids=LEAVENERS)
    depth = 0
    while tree.sub_recipes:
        (tree,) = tree.sub_recipes
        depth += 1
    assert depth == MAX_SUB_RECIPE_DEPTH
    assert tree.factor == approx(2)  # 2 x 1 x 1 x ...


def test_tree_deeper_than_the_limit_is_refused():
    top, recipes = nested(MAX_SUB_RECIPE_DEPTH + 1)
    with pytest.raises(ScalingError, match='deep'):
        scale_tree(top, 2, library(*recipes), leavening_ingredient_ids=LEAVENERS)


def test_cycle_error_is_a_scaling_error():
    assert issubclass(SubRecipeCycleError, ScalingError)


# --- a factor that cannot be computed --------------------------------------------------------------


def test_sub_recipe_without_a_yield_is_shown_unscaled_and_flagged():
    # Stored before saving refused it: 400 g of a buttercream that no longer has a yield.
    no_yield = replace(buttercream(), yield_quantity=None, yield_unit=None)
    tree = scale_tree(layer_cake(), 1.5, library(pound_cake(), no_yield), leavening_ingredient_ids=LEAVENERS)
    # The line itself is still an amount, and scales as one: 400 g x 1.5 = 600 g.
    assert by_id(tree.recipe)['l-cream'].quantity == approx(600)
    assert flags_on(tree, 'l-cream') == (ScalingFlag(FlagTarget.LINE, 'l-cream', FlagReason.UNKNOWN_SUB_RECIPE_FACTOR),)
    cream = child(tree, 'l-cream')
    assert cream.factor is None  # not guessed
    assert cream.recipe == no_yield  # shown exactly as stored
    assert cream.flags == ()
    # The other sub-recipe is unaffected.
    assert child(tree, 'l-sponge').factor == approx(3)


def test_sub_recipe_in_an_unconvertible_unit_is_shown_unscaled_and_flagged():
    counted = replace(buttercream(), yield_quantity=12, yield_unit='rosettes')  # 400 g of 12 rosettes?
    tree = scale_tree(layer_cake(), 1.5, library(pound_cake(), counted), leavening_ingredient_ids=LEAVENERS)
    assert child(tree, 'l-cream').factor is None
    assert ScalingFlag(FlagTarget.LINE, 'l-cream', FlagReason.UNKNOWN_SUB_RECIPE_FACTOR) in tree.flags


def test_below_an_unscaled_sub_recipe_everything_is_unscaled():
    party, cake_box, crumble = chain()
    stuck = Recipe(id='r-top', title='Top', lines=(sub('t-box', 0, 2, 'kg', cake_box),))  # kg of 4 slices
    tree = scale_tree(stuck, 2, library(cake_box, crumble), leavening_ingredient_ids=LEAVENERS)
    box = child(tree, 't-box')
    assert box.factor is None
    assert box.recipe == cake_box
    bottom = child(box, 'b-crumble')
    assert bottom.factor is None  # its parent's size is unknown, so its own is too
    assert bottom.recipe == crumble
    assert bottom.flags == ()


def test_unknown_factor_at_factor_one_is_still_flagged():
    no_yield = replace(buttercream(), yield_quantity=None, yield_unit=None)
    tree = scale_tree(layer_cake(), 1, library(pound_cake(), no_yield), leavening_ingredient_ids=LEAVENERS)
    assert tree.flags == (ScalingFlag(FlagTarget.LINE, 'l-cream', FlagReason.UNKNOWN_SUB_RECIPE_FACTOR),)
    assert child(tree, 'l-cream').factor is None


def test_sub_recipe_line_without_a_quantity_is_unscaled_and_flagged():
    # Saving refuses this now; only a line stored before that rule can get here.
    recipe = replace(layer_cake(), lines=(replace(layer_cake().lines[0], quantity=None),))
    tree = scale_tree(recipe, 2, LOAD, leavening_ingredient_ids=LEAVENERS)
    assert child(tree, 'l-sponge').factor is None
    assert flags_on(tree, 'l-sponge') == (
        ScalingFlag(FlagTarget.LINE, 'l-sponge', FlagReason.UNKNOWN_SUB_RECIPE_FACTOR),
    )


def test_more_sub_recipes_than_the_node_limit_is_refused():
    # 1 top + 40 middles + 40 x 25 = 1000 leaves = 1041 recipes to scale: over the 1000 limit.
    leaf = Recipe(id='r-leaf', title='Leaf')
    middle = Recipe(id='r-mid', title='Middle', lines=tuple(sub(f'm-{i}', i, 1, 'x', leaf) for i in range(25)))
    top = Recipe(id='r-top', title='Top', lines=tuple(sub(f't-{i}', i, 1, 'x', middle) for i in range(40)))
    assert MAX_SUB_RECIPE_NODES == 1000
    with pytest.raises(ScalingError, match='too many'):
        scale_tree(top, 2, library(leaf, middle), leavening_ingredient_ids=LEAVENERS)


def test_as_many_sub_recipes_as_the_node_limit_is_scaled():
    # 1 top + 999 leaves = exactly 1000.
    leaf = Recipe(id='r-leaf', title='Leaf')
    top = Recipe(id='r-top', title='Top', lines=tuple(sub(f't-{i}', i, 1, 'x', leaf) for i in range(999)))
    tree = scale_tree(top, 2, library(leaf), leavening_ingredient_ids=LEAVENERS)
    assert len(tree.sub_recipes) == 999


# --- factors out of range ------------------------------------------------------------------------


def test_child_factor_that_underflows_to_zero_is_refused():
    # 5e-324 (the smallest float) x 400/800 = 2.5e-324, which rounds to 0: no batch size to scale to.
    with pytest.raises(ScalingError, match='out of range'):
        scale_tree(layer_cake(), 5e-324, LOAD, leavening_ingredient_ids=LEAVENERS)


def test_child_factor_that_overflows_is_refused():
    huge = replace(layer_cake(), lines=(sub('l-sponge', 0, 1e306, 'x', pound_cake()),))
    # 1000 x 1e306 = 1e309, beyond the largest float (about 1.8e308).
    with pytest.raises(ScalingError, match='out of range'):
        scale_tree(huge, 1000, LOAD, leavening_ingredient_ids=LEAVENERS)


def test_scaled_amount_that_overflows_is_refused():
    huge = Recipe(id='r-huge', title='Huge', lines=(ingredient('h-flour', 0, 1e306, 'g', 'flour'),))
    with pytest.raises(ScalingError, match='out of range'):
        scale(huge, 1000, leavening_ingredient_ids=LEAVENERS)


def test_yield_that_overflows_is_refused():
    huge = Recipe(id='r-huge', title='Huge', yield_quantity=1e306, yield_unit='g')
    with pytest.raises(ScalingError, match='out of range'):
        scale(huge, 1000, leavening_ingredient_ids=LEAVENERS)


def test_line_factor_that_cannot_be_computed_for_any_reason_is_flagged_not_raised():
    # A negative quantity cannot be saved; sub_recipe_factor refuses it with a plain ValueError.
    recipe = replace(layer_cake(), lines=(replace(layer_cake().lines[1], quantity=-400),))
    tree = scale_tree(recipe, 2, LOAD, leavening_ingredient_ids=LEAVENERS)
    assert child(tree, 'l-cream').factor is None
    assert ScalingFlag(FlagTarget.LINE, 'l-cream', FlagReason.UNKNOWN_SUB_RECIPE_FACTOR) in tree.flags


# --- multiples however spelled, and "as needed" ----------------------------------------------------


@pytest.mark.parametrize('unit', ['×', 'batch', 'Recipes', 'times', None, ''])
def test_spelled_or_bare_multiple_scales_as_a_multiple(unit):
    recipe = replace(layer_cake(), lines=(sub('l-sponge', 0, 0.5, unit, pound_cake()),))
    tree = scale_tree(recipe, 1.5, LOAD, leavening_ingredient_ids=LEAVENERS)
    # Half a pound cake x 1.5 = 0.75 of one: a multiple, never a fractional count or an unknown unit.
    assert tree.recipe.lines[0].quantity == approx(0.75)
    assert flags_on(tree, 'l-sponge') == ()
    assert child(tree, 'l-sponge').factor == approx(0.75)


def ganache() -> Recipe:
    return Recipe(id='r-ganache', title='Ganache', yield_quantity=300, yield_unit='g')


def garnished() -> Recipe:
    """Invented: a layer cake with an optional ganache drizzle "as needed" (no quantity)."""
    drizzle = replace(sub('l-drizzle', 3, None, None, ganache()), optional=True)
    return replace(layer_cake(), lines=(*layer_cake().lines, drizzle))


def test_as_needed_sub_recipe_at_factor_one_is_shown_as_stored_without_a_flag():
    tree = scale_tree(
        garnished(), 1, library(pound_cake(), buttercream(), ganache()), leavening_ingredient_ids=LEAVENERS
    )
    drizzle = child(tree, 'l-drizzle')
    assert (drizzle.factor, drizzle.recipe, drizzle.flags) == (None, ganache(), ())
    assert flags_on(tree, 'l-drizzle') == ()  # nothing was scaled, so nothing needs review


def test_as_needed_sub_recipe_in_a_scaled_recipe_is_shown_as_stored_and_flagged():
    tree = scale_tree(
        garnished(), 2, library(pound_cake(), buttercream(), ganache()), leavening_ingredient_ids=LEAVENERS
    )
    drizzle = child(tree, 'l-drizzle')
    assert (drizzle.factor, drizzle.recipe) == (None, ganache())
    assert by_id(tree.recipe)['l-drizzle'].quantity is None
    assert flags_on(tree, 'l-drizzle') == (
        ScalingFlag(FlagTarget.LINE, 'l-drizzle', FlagReason.UNKNOWN_SUB_RECIPE_FACTOR),
    )


def test_batch_of_a_recipe_yielding_batches_is_a_share_of_its_yield():
    stock = Recipe(id='r-stock', title='Stock', yield_quantity=2, yield_unit='batches')
    soup = Recipe(id='r-soup', title='Soup', lines=(sub('s-stock', 0, 1, 'batch', stock),))
    tree = scale_tree(soup, 2, library(stock), leavening_ingredient_ids=LEAVENERS)
    # 1 batch of 2 is half the stock; the soup x 2 takes 2 batches, the whole stock: 2 x 0.5 = 1.
    assert tree.recipe.lines[0].quantity == approx(2)
    assert tree.flags == ()  # a share of the yield, so scaled, never an unknown unit
    assert child(tree, 's-stock').factor == approx(1)


# --- a measured weight (#75) -----------------------------------------------------------------------


def sponge_layers(**fields) -> Recipe:
    """Invented: a sponge yielding 2 layers, weighed at 1200 g, serving 8."""
    return Recipe(
        id='r-layers',
        title='Sponge layers',
        yield_quantity=2,
        yield_unit='layers',
        measured_weight_g=1200,
        servings_low=8,
        lines=(ingredient('sl-flour', 0, 300, 'g', 'flour'), ingredient('sl-eggs', 1, 6, 'egg', 'egg')),
        **fields,
    )


def trifle(sponge: Recipe) -> Recipe:
    """Invented: 400 g of the sponge, and 200 g of fruit."""
    return Recipe(
        id='r-trifle',
        title='Trifle',
        lines=(sub('t-sponge', 0, 400, 'g', sponge), ingredient('t-fruit', 1, 200, 'g', 'raspberries')),
    )


def test_a_weight_of_a_sub_recipe_with_a_counted_yield_scales_through_its_measured_weight():
    layers = sponge_layers()
    tree = scale_tree(trifle(layers), 1.5, library(layers), leavening_ingredient_ids=LEAVENERS)
    assert flags_on(tree, 't-sponge') == ()
    assert by_id(tree.recipe)['t-sponge'].quantity == approx(600)  # 400 g x 1.5
    node = child(tree, 't-sponge')
    assert node.factor == approx(0.5)  # 1.5 x 400/1200 = 0.5 of the sponge
    assert by_id(node.recipe)['sl-flour'].quantity == approx(150)  # 300 g x 0.5
    assert by_id(node.recipe)['sl-eggs'].quantity == approx(3)  # 6 eggs x 0.5: whole
    assert node.recipe.yield_quantity == approx(1)  # 2 layers x 0.5
    assert node.recipe.measured_weight_g == approx(600)  # 1200 g x 0.5, the 600 g the line asks for
    assert node.recipe.servings_low == approx(4)  # 8 x 0.5


def test_the_measured_weight_comes_from_the_sub_recipe_as_loaded():
    layers = sponge_layers()
    heavier = replace(layers, measured_weight_g=1600)  # reweighed since the line was read
    tree = scale_tree(trifle(layers), 1, library(heavier), leavening_ingredient_ids=LEAVENERS)
    assert child(tree, 't-sponge').factor == approx(0.25)  # 400 g of 1600 g


def test_without_a_measured_weight_the_sub_recipe_is_shown_unscaled_and_flagged():
    unweighed = replace(sponge_layers(), measured_weight_g=None)
    tree = scale_tree(trifle(unweighed), 1.5, library(unweighed), leavening_ingredient_ids=LEAVENERS)
    assert flags_on(tree, 't-sponge') == (
        ScalingFlag(FlagTarget.LINE, 't-sponge', FlagReason.UNKNOWN_SUB_RECIPE_FACTOR),
    )
    node = child(tree, 't-sponge')
    assert node.factor is None
    assert node.recipe == unweighed
