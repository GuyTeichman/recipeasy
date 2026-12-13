"""Resolution: a base recipe or a named variant turned into its resolved tree, sub-recipes and their variants included.

The recipes are an invented layer cake (2x sponge + 400 g buttercream) with vegan variants. Recipes
are written here as the repository reads them back (normalised quantities, ingredient names and
sub-recipe yields filled in). Expected values are worked out by hand in comments, not read from the code.
"""

from dataclasses import replace

import pytest

from recipeasy.domain.catalogue import Ingredient, ItemSize, ItemWeight, Tag
from recipeasy.domain.errors import NotFoundError
from recipeasy.domain.patch import (
    AddLine,
    AddTag,
    RemoveLine,
    ReplaceLine,
    RescaleLine,
    StaleOperation,
    StaleReason,
    SwitchSubVariant,
)
from recipeasy.domain.recipe import IngredientLine, Recipe, Step
from recipeasy.domain.resolution import Library, ResolvedTree, resolve, stale_operations
from recipeasy.domain.scaling import (
    MAX_SUB_RECIPE_DEPTH,
    MAX_SUB_RECIPE_NODES,
    ScalingError,
    SubRecipeCycleError,
    scale_resolved,
    scale_tree,
)
from recipeasy.domain.variant import Variant


def uid(n: int) -> str:
    """A readable, valid lowercase uuid for test ids (patch operations only take uuids)."""
    return f'00000000-0000-4000-8000-{n:012d}'


def approx(value):
    return pytest.approx(value, rel=1e-12)


# Ingredients
FLOUR_ID, BUTTER_ID, EGG_ID, SUGAR_ID, ICING_ID = uid(1), uid(2), uid(3), uid(4), uid(5)
OIL_ID, AQUAFABA_ID, VEGAN_BUTTER_ID, WHOLEMEAL_ID = uid(6), uid(7), uid(8), uid(9)
# Recipes
SPONGE, CREAM, CAKE = uid(11), uid(12), uid(13)
# Lines and steps
S_FLOUR, S_BUTTER, S_EGGS, S_SUGAR = uid(21), uid(22), uid(23), uid(24)
C_BUTTER, C_ICING = uid(31), uid(32)
K_SPONGE, K_CREAM, K_ASSEMBLE = uid(41), uid(42), uid(43)
NEW_LINE, GONE = uid(51), uid(99)
# Variants
V_SPONGE, V_CREAM, V_CAKE = uid(61), uid(62), uid(63)
# Tags
VEGAN_TAG = uid(71)

INGREDIENTS = {
    i.id: i
    for i in (
        Ingredient(FLOUR_ID, 'Flour'),
        Ingredient(BUTTER_ID, 'Butter', density_g_per_ml=0.911),
        Ingredient(EGG_ID, 'Egg', default_item_size=ItemSize.EACH, item_weights={ItemSize.EACH: ItemWeight(50)}),
        Ingredient(SUGAR_ID, 'Caster sugar'),
        Ingredient(ICING_ID, 'Icing sugar'),
        Ingredient(OIL_ID, 'Sunflower oil', density_g_per_ml=0.92),
        Ingredient(AQUAFABA_ID, 'Aquafaba', density_g_per_ml=1.0),
        Ingredient(VEGAN_BUTTER_ID, 'Vegan butter'),
        Ingredient(WHOLEMEAL_ID, 'Wholemeal flour'),
    )
}
TAGS = {VEGAN_TAG: Tag(VEGAN_TAG, 'Plant-based', 'type')}


def stored(line_id, position, quantity, unit, ingredient_id, normalised, normalised_unit='g', **fields):
    """An ingredient line as the repository reads it back."""
    return IngredientLine(
        id=line_id,
        position=position,
        quantity_text=f'{quantity:g}' if unit is None else f'{quantity:g} {unit}',
        quantity=quantity,
        unit=unit,
        ingredient_id=ingredient_id,
        ingredient_name=INGREDIENTS[ingredient_id].name,
        normalised_quantity=normalised,
        normalised_unit=normalised_unit,
        **fields,
    )


def sponge() -> Recipe:
    return Recipe(
        id=SPONGE,
        title='Sponge',
        yield_quantity=1,
        yield_unit='cake',
        lines=(
            stored(S_FLOUR, 0, 200, 'g', FLOUR_ID, 200),
            stored(S_BUTTER, 1, 200, 'g', BUTTER_ID, 200),
            stored(S_EGGS, 2, 4, None, EGG_ID, 200),  # 4 eggs of 50 g
            stored(S_SUGAR, 3, 200, 'g', SUGAR_ID, 200),
        ),
    )


def cream() -> Recipe:
    return Recipe(
        id=CREAM,
        title='Buttercream',
        yield_quantity=500,
        yield_unit='g',
        lines=(stored(C_BUTTER, 0, 250, 'g', BUTTER_ID, 250), stored(C_ICING, 1, 250, 'g', ICING_ID, 250)),
    )


def sub(line_id, position, quantity, unit, sub_recipe: Recipe, variant_id=None, normalised=None) -> IngredientLine:
    return IngredientLine(
        id=line_id,
        position=position,
        quantity_text=f'{quantity:g}' if unit == 'x' else f'{quantity:g} {unit}',
        quantity=quantity,
        unit=unit,
        sub_recipe_id=sub_recipe.id,
        sub_recipe_variant_id=variant_id,
        sub_recipe_yield_quantity=sub_recipe.yield_quantity,
        sub_recipe_yield_unit=sub_recipe.yield_unit,
        normalised_quantity=normalised,
        normalised_unit=None if normalised is None else 'g',
    )


def cake() -> Recipe:
    return Recipe(
        id=CAKE,
        title='Layer cake',
        yield_quantity=1,
        yield_unit='cake',
        lines=(sub(K_SPONGE, 0, 2, 'x', sponge()), sub(K_CREAM, 1, 400, 'g', cream(), normalised=400)),
        steps=(Step(id=K_ASSEMBLE, position=0, text='Sandwich the sponges.', input_line_ids=(K_SPONGE, K_CREAM)),),
    )


def body(quantity, unit, *, ingredient_id=None, sub_recipe_id=None, quantity_text=None):
    """A patch line body (no derived values), as the variant editor would send it."""
    text = quantity_text if quantity_text is not None else f'{quantity:g} {unit}'
    fields = {'quantity_text': text, 'quantity': quantity, 'unit': unit}
    if ingredient_id is not None:
        fields['ingredient_id'] = ingredient_id
    if sub_recipe_id is not None:
        fields['sub_recipe_id'] = sub_recipe_id
    return fields


def replace_line(line_id, **line):
    return ReplaceLine.model_validate({'op': 'replace_line', 'line_id': line_id, 'line': line})


def add_line(after, new_id, **line):
    return AddLine.model_validate({'op': 'add_line', 'after_line_id': after, 'line': {'id': new_id, **line}})


def switch(line_id, variant_id):
    return SwitchSubVariant(op='switch_sub_variant', line_id=line_id, variant_id=variant_id)


def vegan_sponge() -> Variant:
    return Variant(
        id=V_SPONGE,
        base_recipe_id=SPONGE,
        name='Vegan',
        operations=(
            replace_line(S_BUTTER, **body(1, 'cup', ingredient_id=OIL_ID)),
            replace_line(S_EGGS, **body(180, 'ml', ingredient_id=AQUAFABA_ID)),
        ),
    )


def vegan_cream() -> Variant:
    return Variant(
        id=V_CREAM,
        base_recipe_id=CREAM,
        name='Vegan',
        operations=(replace_line(C_BUTTER, **body(250, 'g', ingredient_id=VEGAN_BUTTER_ID)),),
    )


def vegan_cake() -> Variant:
    return Variant(
        id=V_CAKE,
        base_recipe_id=CAKE,
        name='Vegan',
        operations=(
            switch(K_SPONGE, V_SPONGE),
            switch(K_CREAM, V_CREAM),
            AddTag(op='add_tag', tag_id=VEGAN_TAG),
        ),
    )


def library(recipes=(), variants=()) -> Library:
    recipes = {r.id: r for r in (sponge(), cream(), cake(), *recipes)}
    variants = {v.id: v for v in (vegan_sponge(), vegan_cream(), vegan_cake(), *variants)}
    return Library(
        recipe=recipes.get,
        variant=variants.__getitem__,
        ingredient=INGREDIENTS.get,
        tags=TAGS,
        variant_bases={v.id: v.base_recipe_id for v in variants.values()},
    )


def by_id(recipe: Recipe) -> dict[str, IngredientLine]:
    return {line.id: line for line in recipe.lines}


def child(tree, line_id: str):
    (found,) = [node for node in tree.sub_recipes if node.line_id == line_id]
    return found


# --- a base recipe ----------------------------------------------------------------------------------


def test_base_resolves_to_itself_with_its_sub_recipes_as_stored():
    tree = resolve(cake(), None, library())
    assert tree == ResolvedTree(
        line_id=None,
        recipe=cake(),
        variant_id=None,
        stale=(),
        sub_recipes=(
            ResolvedTree(line_id=K_SPONGE, recipe=sponge(), variant_id=None, stale=(), sub_recipes=()),
            ResolvedTree(line_id=K_CREAM, recipe=cream(), variant_id=None, stale=(), sub_recipes=()),
        ),
    )
    assert tree.stale_by_variant() == {}


def test_a_base_line_naming_a_variant_resolves_that_variant():
    party = Recipe(id=uid(14), title='Party cake', lines=(sub(uid(44), 0, 1, 'x', sponge(), V_SPONGE),))
    tree = resolve(party, None, library([party]))
    (sponge_node,) = tree.sub_recipes
    assert sponge_node.variant_id == V_SPONGE
    lines = by_id(sponge_node.recipe)
    assert lines[S_BUTTER].ingredient_name == 'Sunflower oil'
    assert tree.stale_by_variant() == {V_SPONGE: ()}


# --- applying a variant -----------------------------------------------------------------------------


def test_replaced_lines_get_their_derived_values_worked_out():
    tree = resolve(sponge(), vegan_sponge(), library())
    assert tree.variant_id == V_SPONGE
    assert tree.stale == ()
    flour, oil, aquafaba, sugar = tree.recipe.lines
    # 1 US cup = 236.5882365 ml; a volume is normalised to millilitres, density or not.
    assert (oil.id, oil.position, oil.ingredient_name, oil.quantity, oil.unit) == (
        S_BUTTER,
        1,
        'Sunflower oil',
        1,
        'cup',
    )
    assert oil.normalised_quantity == approx(236.5882365)
    assert oil.normalised_unit == 'ml'
    assert (aquafaba.ingredient_name, aquafaba.normalised_quantity, aquafaba.normalised_unit) == ('Aquafaba', 180, 'ml')
    # Lines the patch does not touch are exactly as stored.
    assert flour == sponge().lines[0]
    assert sugar == sponge().lines[3]


def test_operations_apply_in_order():
    wholemeal = body(250, 'g', ingredient_id=WHOLEMEAL_ID)
    rescale = RescaleLine(op='rescale_line', line_id=S_FLOUR, factor=1.5)
    # Rescaled, then replaced: the replacement wins whole, 250 g as typed.
    first = Variant(
        id=uid(64), base_recipe_id=SPONGE, name='A', operations=(rescale, replace_line(S_FLOUR, **wholemeal))
    )
    line = by_id(resolve(sponge(), first, library(variants=[first])).recipe)[S_FLOUR]
    assert (line.ingredient_name, line.quantity, line.scaled_by, line.normalised_quantity) == (
        'Wholemeal flour',
        250,
        1,
        250,
    )
    # Replaced, then rescaled: 250 g x 1.5 = 375 g, and its grams follow.
    second = Variant(
        id=uid(65), base_recipe_id=SPONGE, name='B', operations=(replace_line(S_FLOUR, **wholemeal), rescale)
    )
    line = by_id(resolve(sponge(), second, library(variants=[second])).recipe)[S_FLOUR]
    assert (line.ingredient_name, line.quantity, line.scaled_by, line.normalised_quantity) == (
        'Wholemeal flour',
        375,
        1.5,
        375,
    )


def test_an_added_sub_recipe_line_is_resolved_and_its_multiple_stored_as_x():
    # "1 batch" of a sponge yielding 1 cake is one whole sponge: a multiple, stored as 'x' as saving does.
    extra = Variant(
        id=uid(64),
        base_recipe_id=CAKE,
        name='Three layers',
        operations=(add_line(K_SPONGE, NEW_LINE, **body(1, 'batch', sub_recipe_id=SPONGE)),),
    )
    tree = resolve(cake(), extra, library(variants=[extra]))
    assert [line.id for line in tree.recipe.lines] == [K_SPONGE, NEW_LINE, K_CREAM]
    added = tree.recipe.lines[1]
    assert (added.unit, added.quantity_text, added.position) == ('x', '1 batch', 1)
    assert (added.sub_recipe_yield_quantity, added.sub_recipe_yield_unit) == (1, 'cake')
    assert added.normalised_quantity is None  # batches have no grams of their own
    assert [node.line_id for node in tree.sub_recipes] == [K_SPONGE, NEW_LINE, K_CREAM]
    assert child(tree, NEW_LINE).recipe == sponge()


def test_a_parent_variant_switches_its_sub_recipes_variants():
    # Vegan layer cake = vegan sponge + vegan buttercream.
    tree = resolve(cake(), vegan_cake(), library())
    assert tree.variant_id == V_CAKE
    assert [(line.id, line.sub_recipe_variant_id) for line in tree.recipe.lines] == [
        (K_SPONGE, V_SPONGE),
        (K_CREAM, V_CREAM),
    ]
    assert [tag.name for tag in tree.recipe.tags] == ['Plant-based']
    sponge_node, cream_node = tree.sub_recipes
    assert (sponge_node.line_id, sponge_node.variant_id) == (K_SPONGE, V_SPONGE)
    assert [line.ingredient_name for line in sponge_node.recipe.lines] == [
        'Flour',
        'Sunflower oil',
        'Aquafaba',
        'Caster sugar',
    ]
    assert (cream_node.line_id, cream_node.variant_id) == (K_CREAM, V_CREAM)
    assert [(line.ingredient_name, line.normalised_quantity) for line in cream_node.recipe.lines] == [
        ('Vegan butter', 250),
        ('Icing sugar', 250),
    ]
    assert tree.stale_by_variant() == {V_CAKE: (), V_SPONGE: (), V_CREAM: ()}


def test_a_variant_of_another_recipe_is_refused():
    with pytest.raises(ValueError, match='not a variant of'):
        resolve(sponge(), vegan_cream(), library())


def test_inputs_are_not_modified():
    base, variant = cake(), vegan_cake()
    resolve(base, variant, library())
    assert base == cake()
    assert variant == vegan_cake()


# --- stale operations -------------------------------------------------------------------------------


def test_stale_operations_are_reported_with_their_place_in_the_patch_and_the_rest_applies():
    ops = (
        replace_line(S_FLOUR, **body(250, 'g', ingredient_id=uid(98))),  # an ingredient since deleted
        RemoveLine(op='remove_line', line_id=GONE),  # the base has no such line
        RescaleLine(op='rescale_line', line_id=S_SUGAR, factor=2),
        add_line(None, NEW_LINE, **body(1, 'x', sub_recipe_id=uid(97), quantity_text='1')),  # a recipe since deleted
    )
    broken = Variant(id=uid(64), base_recipe_id=SPONGE, name='Broken', operations=ops)
    tree = resolve(sponge(), broken, library(variants=[broken]))
    assert tree.stale == (
        StaleOperation(0, ops[0], uid(98), StaleReason.MISSING),
        StaleOperation(1, ops[1], GONE, StaleReason.MISSING),
        StaleOperation(3, ops[3], uid(97), StaleReason.MISSING),
    )
    lines = by_id(tree.recipe)
    assert lines[S_FLOUR] == sponge().lines[0]  # not replaced
    assert lines[S_SUGAR].quantity == 400  # 200 g x 2
    assert NEW_LINE not in lines
    assert tree.sub_recipes == ()
    assert tree.stale_by_variant() == {uid(64): tree.stale}


def test_stale_operations_of_sub_recipe_variants_are_collected_per_variant():
    gone = RemoveLine(op='remove_line', line_id=GONE)
    broken_cream = Variant(id=uid(64), base_recipe_id=CREAM, name='Broken', operations=(gone,))
    # The cake uses the broken cream twice, through two lines: it is reported once.
    twice = Variant(
        id=uid(65),
        base_recipe_id=CAKE,
        name='Twice',
        operations=(
            switch(K_CREAM, broken_cream.id),
            add_line(K_CREAM, NEW_LINE, **body(100, 'g', sub_recipe_id=CREAM)),
            switch(NEW_LINE, broken_cream.id),
        ),
    )
    tree = resolve(cake(), twice, library(variants=[broken_cream, twice]))
    expected = (StaleOperation(0, gone, GONE, StaleReason.MISSING),)
    assert tree.stale_by_variant() == {twice.id: (), broken_cream.id: expected}
    assert [node.variant_id for node in tree.sub_recipes] == [None, broken_cream.id, broken_cream.id]


def test_derived_tags_are_hidden_when_any_patch_in_the_resolved_tree_is_stale():
    # Derived tags read the whole tree, so one broken patch anywhere in it makes them unreliable (rule 7).
    gone = RemoveLine(op='remove_line', line_id=GONE)
    broken_cream = Variant(id=uid(64), base_recipe_id=CREAM, name='Broken', operations=(gone,))
    chooser = Variant(id=uid(65), base_recipe_id=CAKE, name='Chooser', operations=(switch(K_CREAM, broken_cream.id),))
    lib = library(variants=[broken_cream, chooser])
    # The top variant's own patch is clean; the sub-recipe variant it switches to is not.
    assert resolve(cake(), chooser, lib).derived_tags_hidden is True
    # A base (no variant at all) whose stored line names the broken variant.
    naming = replace(cake(), lines=(cake().lines[0], sub(K_CREAM, 1, 400, 'g', cream(), broken_cream.id, 400)))
    assert resolve(naming, None, lib).derived_tags_hidden is True
    # The top variant's own patch is stale.
    broken_sponge = Variant(id=uid(66), base_recipe_id=SPONGE, name='Broken', operations=(gone,))
    assert resolve(sponge(), broken_sponge, library(variants=[broken_sponge])).derived_tags_hidden is True
    # Clean trees show them: the base, and the vegan cake through its two clean sub-recipe variants.
    assert resolve(cake(), None, lib).derived_tags_hidden is False
    assert resolve(cake(), vegan_cake(), library()).derived_tags_hidden is False


def test_stale_operations_checks_only_the_variants_own_patch_without_walking_sub_recipes():
    # The sponge has lost its eggs line: the vegan sponge's second replacement (index 1) targets it.
    eggless = replace(sponge(), lines=tuple(line for line in sponge().lines if line.id != S_EGGS))
    ops = vegan_sponge().operations
    assert stale_operations(eggless, vegan_sponge(), library()) == (
        StaleOperation(1, ops[1], S_EGGS, StaleReason.MISSING),
    )
    assert stale_operations(sponge(), vegan_sponge(), library()) == ()
    # A cake variant whose sub-recipe variant is broken is not itself stale: each patch is checked on its own.
    broken_cream = Variant(
        id=uid(64), base_recipe_id=CREAM, name='Broken', operations=(RemoveLine(op='remove_line', line_id=GONE),)
    )
    chooser = Variant(id=uid(65), base_recipe_id=CAKE, name='Chooser', operations=(switch(K_CREAM, broken_cream.id),))
    assert stale_operations(cake(), chooser, library(variants=[broken_cream, chooser])) == ()


def test_stale_operations_refuses_a_variant_of_another_recipe():
    with pytest.raises(ValueError, match='not a variant of'):
        stale_operations(cake(), vegan_sponge(), library())


def test_an_overflowing_rescale_of_an_added_line_is_stale_as_on_a_stored_line():
    # 1e305 lb is 4.5359237e307 g, still a float; x1000 makes the grams infinite, so the rescale cannot apply.
    add = add_line(None, NEW_LINE, **body(1e305, 'lb', ingredient_id=FLOUR_ID))
    rescale = RescaleLine(op='rescale_line', line_id=NEW_LINE, factor=1000)
    huge = Variant(id=uid(64), base_recipe_id=SPONGE, name='Huge', operations=(add, rescale))
    tree = resolve(sponge(), huge, library(variants=[huge]))
    assert tree.stale == (StaleOperation(1, rescale, NEW_LINE, StaleReason.OUT_OF_RANGE),)
    added = by_id(tree.recipe)[NEW_LINE]
    assert (added.quantity, added.scaled_by) == (1e305, 1)  # as added, not rescaled
    assert (added.normalised_quantity, added.normalised_unit) == (approx(4.5359237e307), 'g')


def test_a_stored_line_whose_sub_recipe_is_missing_is_not_found():
    recipes = {r.id: r for r in (cake(), cream())}  # the sponge is gone, though the cake's line names it
    gone = Library(recipe=recipes.get, variant={}.__getitem__, ingredient=INGREDIENTS.get, tags={}, variant_bases={})
    with pytest.raises(NotFoundError):
        resolve(cake(), None, gone)


# --- limits -----------------------------------------------------------------------------------------


def test_a_cycle_made_only_by_a_variant_patch_is_refused():
    # The buttercream's variant adds the layer cake, which already contains the buttercream.
    looping = Variant(
        id=uid(64),
        base_recipe_id=CREAM,
        name='Looping',
        operations=(add_line(None, NEW_LINE, **body(1, 'x', sub_recipe_id=CAKE, quantity_text='1')),),
    )
    with pytest.raises(SubRecipeCycleError):
        resolve(cream(), looping, library(variants=[looping]))
    # And through a parent variant that selects it.
    choosing = Variant(id=uid(65), base_recipe_id=CAKE, name='Choosing', operations=(switch(K_CREAM, looping.id),))
    with pytest.raises(SubRecipeCycleError):
        resolve(cake(), choosing, library(variants=[looping, choosing]))


def nested(depth: int) -> tuple[Recipe, list[Recipe]]:
    """A chain of `depth` levels below the top, each taking 1x the next."""
    recipes = [Recipe(id=uid(1000 + depth), title=f'Level {depth}', yield_quantity=1, yield_unit='x')]
    for level in range(depth - 1, -1, -1):
        line = sub(uid(2000 + level), 0, 1, 'x', recipes[-1])
        recipes.append(Recipe(id=uid(1000 + level), title=f'Level {level}', lines=(line,)))
    return recipes[-1], recipes


def test_a_tree_as_deep_as_the_scaling_limit_resolves():
    top, recipes = nested(MAX_SUB_RECIPE_DEPTH)
    tree = resolve(top, None, library(recipes))
    depth = 0
    while tree.sub_recipes:
        (tree,) = tree.sub_recipes
        depth += 1
    assert depth == MAX_SUB_RECIPE_DEPTH


def test_a_tree_deeper_than_the_scaling_limit_is_refused():
    top, recipes = nested(MAX_SUB_RECIPE_DEPTH + 1)
    with pytest.raises(ScalingError, match='deep'):
        resolve(top, None, library(recipes))


def test_a_tree_with_more_recipes_than_the_scaling_limit_is_refused():
    # Ten levels of two lines each: 2**11 - 1 = 2047 recipes, over the limit of 1000.
    assert MAX_SUB_RECIPE_NODES < 2047
    recipes = [Recipe(id=uid(1010), title='Leaf')]
    for level in range(9, -1, -1):
        below = recipes[-1]
        lines = (sub(uid(3000 + 2 * level), 0, 1, 'x', below), sub(uid(3001 + 2 * level), 1, 1, 'x', below))
        recipes.append(Recipe(id=uid(1000 + level), title=f'Level {level}', lines=lines))
    with pytest.raises(ScalingError, match='too many'):
        resolve(recipes[-1], None, library(recipes))


# --- scaling a resolved tree ------------------------------------------------------------------------


def test_a_resolved_variant_tree_scales_through_its_sub_variants():
    tree = scale_resolved(resolve(cake(), vegan_cake(), library()), 1.5, leavening_ingredient_ids=())
    assert (tree.factor, tree.variant_id) == (1.5, V_CAKE)
    sponge_node, cream_node = tree.sub_recipes
    # 1.5 x 2 sponges = 3 sponges: 3 cups of oil (709.7647095 ml) and 540 ml of aquafaba.
    assert (sponge_node.variant_id, sponge_node.factor) == (V_SPONGE, approx(3))
    oil = by_id(sponge_node.recipe)[S_BUTTER]
    assert (oil.quantity, oil.normalised_quantity) == (approx(3), approx(709.7647095))
    assert by_id(sponge_node.recipe)[S_EGGS].quantity == approx(540)
    # 1.5 x 400 g = 600 g of a 500 g batch = 1.2 batches: 300 g of vegan butter.
    assert (cream_node.variant_id, cream_node.factor) == (V_CREAM, approx(1.2))
    vegan_butter = by_id(cream_node.recipe)[C_BUTTER]
    assert (vegan_butter.ingredient_name, vegan_butter.quantity) == ('Vegan butter', approx(300))


def test_a_resolved_base_tree_scales_as_scale_tree_scales_it():
    recipes = {r.id: r for r in (sponge(), cream())}
    resolved = scale_resolved(resolve(cake(), None, library()), 1.5, leavening_ingredient_ids=())
    assert resolved == scale_tree(cake(), 1.5, recipes.__getitem__, leavening_ingredient_ids=())
    assert [node.factor for node in resolved.sub_recipes] == [approx(3), approx(1.2)]  # 1.5 x 2; 600 g of 500 g
    assert [node.variant_id for node in resolved.sub_recipes] == [None, None]


def test_scale_resolved_refuses_a_bad_factor():
    with pytest.raises(ValueError):
        scale_resolved(resolve(cake(), None, library()), 0, leavening_ingredient_ids=())


# ---- a measured weight (#75) ----


def test_an_added_weight_line_of_a_weighed_sub_recipe_scales_through_its_measured_weight():
    # The sponge yields "1 cake" and is weighed at 800 g; a variant adds 200 g more of it.
    weighed = Recipe(
        id=SPONGE, title='Sponge', yield_quantity=1, yield_unit='cake', measured_weight_g=800, lines=sponge().lines
    )
    extra = Variant(
        id=uid(66),
        base_recipe_id=CAKE,
        name='Extra crumbs',
        operations=(add_line(K_CREAM, NEW_LINE, **body(200, 'g', sub_recipe_id=SPONGE)),),
    )
    tree = resolve(cake(), extra, library(recipes=[weighed], variants=[extra]))
    added = by_id(tree.recipe)[NEW_LINE]
    assert added.sub_recipe_measured_weight_g == 800
    scaled = scale_resolved(tree, 2, leavening_ingredient_ids=())
    (node,) = [n for n in scaled.sub_recipes if n.line_id == NEW_LINE]
    assert node.factor == approx(0.5)  # 2 x 200/800
    assert node.recipe.measured_weight_g == approx(400)  # 800 g x 0.5
