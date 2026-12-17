"""The resolved-recipe row (#33, #34): what one resolved tree stores for search.

Trees are built by `resolution.resolve` from invented recipes (a layer cake of 2x pound cake and
buttercream), so the input is the real resolved shape. Expected values are worked out by hand.
"""

from recipeasy.domain.catalogue import Ingredient, Tag
from recipeasy.domain.derived_tags import FLAG_KEYS, TAG_KEYS, TagValue
from recipeasy.domain.patch import AddTag, RemoveLine, RemoveTag, SetMeta
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.resolution import Library, resolve
from recipeasy.domain.resolved import ResolvedIngredient, problem_row, resolved_row
from recipeasy.domain.variant import Variant


def uid(n: int) -> str:
    return f'00000000-0000-4000-8000-{n:012d}'


FLOUR, BUTTER, SUGAR, HAZELNUT, ICING = uid(1), uid(2), uid(3), uid(4), uid(5)
POUND, CREAM, CAKE = uid(11), uid(12), uid(13)
CAKE_TAG, BIRTHDAY_TAG, PICNIC_TAG, FROSTING_TAG = uid(21), uid(22), uid(23), uid(24)
TAGS = {
    CAKE_TAG: Tag(CAKE_TAG, 'Cake', 'type'),
    BIRTHDAY_TAG: Tag(BIRTHDAY_TAG, 'Birthday', 'occasion'),
    PICNIC_TAG: Tag(PICNIC_TAG, 'Picnic', 'occasion'),
    FROSTING_TAG: Tag(FROSTING_TAG, 'Frosting', 'type'),
}
INGREDIENTS = {i.id: i for i in (Ingredient(FLOUR, 'Flour'), Ingredient(BUTTER, 'Butter'), Ingredient(SUGAR, 'Sugar'))}
INGREDIENTS |= {HAZELNUT: Ingredient(HAZELNUT, 'Hazelnut'), ICING: Ingredient(ICING, 'Icing sugar')}


def line(n: int, ingredient_id=None, sub_recipe_id=None, optional=False) -> IngredientLine:
    return IngredientLine(
        id=uid(100 + n),
        position=n,
        quantity=100,
        unit='g' if ingredient_id else 'x',
        ingredient_id=ingredient_id,
        sub_recipe_id=sub_recipe_id,
        optional=optional,
    )


POUND_CAKE = Recipe(
    id=POUND,
    title='Pound cake',
    lines=(line(0, FLOUR), line(1, BUTTER), line(2, SUGAR)),
    work_time_s=1200,
    total_time_s=4800,
    complexity=3,
    tags=(TAGS[CAKE_TAG],),
)
BUTTERCREAM = Recipe(
    id=CREAM,
    title='Buttercream',
    lines=(line(3, BUTTER), line(4, ICING), line(5, HAZELNUT, optional=True)),
    tags=(TAGS[FROSTING_TAG],),
)
LAYER_CAKE = Recipe(
    id=CAKE,
    title='Layer cake',
    lines=(line(6, sub_recipe_id=POUND), line(7, sub_recipe_id=CREAM)),
    work_time_s=1800,
    total_time_s=9000,
    complexity=6,
    tags=(TAGS[CAKE_TAG], TAGS[BIRTHDAY_TAG]),
)
RECIPES = {r.id: r for r in (POUND_CAKE, BUTTERCREAM, LAYER_CAKE)}
LIBRARY = Library(
    recipe=RECIPES.get,
    variant=lambda variant_id: None,
    ingredient=INGREDIENTS.get,
    tags=TAGS,
    variant_bases={},
)


def test_a_base_row_holds_its_own_title_times_complexity_and_tags():
    row = resolved_row(resolve(LAYER_CAKE, None, LIBRARY), variant_name=None, ingredient=INGREDIENTS.get, kitniyot=True)
    assert (row.recipe_id, row.variant_id, row.title, row.variant_name) == (CAKE, None, 'Layer cake', None)
    # The layer cake's own times, not summed with the pound cake's (decision 5).
    assert (row.work_time_s, row.total_time_s, row.complexity) == (1800, 9000, 6)
    assert (row.derived_tags_hidden, row.problem) == (False, None)
    # Manual tags are the cake's own; the buttercream's Frosting does not pass up (decision 4).
    assert row.tag_ids == frozenset({CAKE_TAG, BIRTHDAY_TAG})


def test_ingredients_are_flattened_through_sub_recipes_each_once_in_first_use_order():
    row = resolved_row(resolve(LAYER_CAKE, None, LIBRARY), variant_name=None, ingredient=INGREDIENTS.get, kitniyot=True)
    # Pound cake: flour, butter, sugar; then buttercream: butter (already listed), icing sugar, hazelnut (optional).
    # Butter is used required both times; hazelnut only optionally.
    assert row.ingredients == (
        ResolvedIngredient(FLOUR, False),
        ResolvedIngredient(BUTTER, False),
        ResolvedIngredient(SUGAR, False),
        ResolvedIngredient(ICING, False),
        ResolvedIngredient(HAZELNUT, True),
    )


def test_everything_under_an_optional_sub_recipe_line_is_optional_unless_also_used_required():
    garnished = Recipe(
        id=uid(14),
        title='Plain sponge with optional buttercream',
        lines=(line(8, FLOUR), line(9, sub_recipe_id=CREAM, optional=True)),
    )
    row = resolved_row(resolve(garnished, None, LIBRARY), variant_name=None, ingredient=INGREDIENTS.get, kitniyot=True)
    assert row.ingredients == (
        ResolvedIngredient(FLOUR, False),
        ResolvedIngredient(BUTTER, True),
        ResolvedIngredient(ICING, True),
        ResolvedIngredient(HAZELNUT, True),
    )


def test_an_ingredient_used_optional_first_and_required_later_is_required():
    recipe = Recipe(id=uid(15), title='Twice', lines=(line(10, SUGAR, optional=True), line(11, SUGAR)))
    row = resolved_row(resolve(recipe, None, LIBRARY), variant_name=None, ingredient=INGREDIENTS.get, kitniyot=True)
    assert row.ingredients == (ResolvedIngredient(SUGAR, False),)


def test_a_variant_row_takes_its_patched_times_tags_and_lines():
    variant = Variant(
        id=uid(31),
        base_recipe_id=CAKE,
        name='Picnic',
        operations=(
            RemoveTag(op='remove_tag', tag_id=BIRTHDAY_TAG),
            AddTag(op='add_tag', tag_id=PICNIC_TAG),
            SetMeta(op='set_meta', total_time_s=5400),
            RemoveLine(op='remove_line', line_id=uid(107)),  # no buttercream
        ),
    )
    row = resolved_row(
        resolve(LAYER_CAKE, variant, LIBRARY), variant_name='Picnic', ingredient=INGREDIENTS.get, kitniyot=True
    )
    assert (row.recipe_id, row.variant_id, row.title, row.variant_name) == (CAKE, uid(31), 'Layer cake', 'Picnic')
    assert (row.work_time_s, row.total_time_s, row.complexity) == (1800, 5400, 6)
    assert row.tag_ids == frozenset({CAKE_TAG, PICNIC_TAG})
    assert [i.ingredient_id for i in row.ingredients] == [FLOUR, BUTTER, SUGAR]
    assert row.derived_tags_hidden is False


def test_a_stale_operation_hides_derived_tags():
    variant = Variant(
        id=uid(32), base_recipe_id=CAKE, name='Broken', operations=(RemoveLine(op='remove_line', line_id=uid(999)),)
    )
    row = resolved_row(
        resolve(LAYER_CAKE, variant, LIBRARY), variant_name='Broken', ingredient=INGREDIENTS.get, kitniyot=True
    )
    assert (row.derived_tags_hidden, row.problem, row.derived) == (True, None, None)  # hidden, never the base's


def test_a_problem_row_holds_only_names_with_derived_tags_hidden():
    row = problem_row(CAKE, uid(33), title='Layer cake', variant_name='Future', problem='unreadable')
    assert (row.recipe_id, row.variant_id, row.title, row.variant_name) == (CAKE, uid(33), 'Layer cake', 'Future')
    assert (row.work_time_s, row.total_time_s, row.complexity) == (None, None, None)
    assert (row.derived_tags_hidden, row.problem, row.tag_ids, row.ingredients) == (True, 'unreadable', frozenset(), ())
    assert row.derived is None


# ---- derived tags over the tree (#35) ----

ALL_NO = dict.fromkeys(FLAG_KEYS, False)
OIL, SPONGE_FLOUR, WALNUT, MYSTERY = uid(41), uid(42), uid(43), uid(44)
FLAGGED = {
    OIL: Ingredient(OIL, 'Sunflower oil', flags=ALL_NO),
    SPONGE_FLOUR: Ingredient(SPONGE_FLOUR, 'Flour', flags=ALL_NO | {'gluten': True, 'chametz': True}),
    WALNUT: Ingredient(WALNUT, 'Walnuts', flags=ALL_NO | {'tree_nut': True}),
    MYSTERY: Ingredient(MYSTERY, 'Mystery spice'),
}
EMPTY = Recipe(id=uid(51), title='Filling, to be written')
NUT_TOPPING = Recipe(id=uid(52), title='Nut topping', lines=(line(20, WALNUT),))
FLAGGED_RECIPES = {r.id: r for r in (EMPTY, NUT_TOPPING)}
FLAGGED_LIBRARY = Library(
    recipe=FLAGGED_RECIPES.get, variant=lambda variant_id: None, ingredient=FLAGGED.get, tags={}, variant_bases={}
)


def derived_row(*lines: IngredientLine, kitniyot: bool = True):
    recipe = Recipe(id=uid(53), title='Oil sponge', lines=lines)
    return resolved_row(
        resolve(recipe, None, FLAGGED_LIBRARY), variant_name=None, ingredient=FLAGGED.get, kitniyot=kitniyot
    )


def test_a_row_derives_its_tags_from_every_ingredient_flag():
    row = derived_row(line(21, OIL), line(22, SPONGE_FLOUR))
    # Every flag recorded; only gluten and chametz yes: gluten free and Kosher for Passover fail.
    assert {key: found.value for key, found in row.derived.tags.items()} == dict.fromkeys(TAG_KEYS, 'yes') | {
        'gluten_free': 'no',
        'kosher_for_passover': 'no',
    }
    assert row.derived.kosher_label == 'parve'


def test_an_unclassified_ingredient_keeps_every_unfailed_tag_unknown():
    row = derived_row(line(21, OIL), line(23, MYSTERY))
    assert {found.value for found in row.derived.tags.values()} == {'unknown'}


def test_a_sub_recipe_with_no_lines_makes_the_contents_unknown_not_empty():
    row = derived_row(line(21, OIL), line(24, sub_recipe_id=EMPTY.id))
    assert {found.value for found in row.derived.tags.values()} == {'unknown'}
    assert row.derived.kosher_label == 'unknown'


def test_tags_failing_only_under_an_optional_sub_recipe_line_are_optional_only():
    row = derived_row(line(21, OIL), line(25, sub_recipe_id=NUT_TOPPING.id, optional=True))
    assert row.derived.tags['tree_nut_free'] == TagValue('no', optional_only=True)
    assert row.derived.tags['vegan'] == TagValue('yes')


def test_the_kitniyot_setting_reaches_the_row():
    cornstarch = Ingredient(uid(45), 'Cornstarch', flags=ALL_NO | {'kitniyot': True})
    recipe = Recipe(id=uid(54), title='Custard', lines=(line(26, cornstarch.id),))
    library = Library(
        recipe=lambda _: None,
        variant=lambda _: None,
        ingredient={cornstarch.id: cornstarch}.get,
        tags={},
        variant_bases={},
    )
    for kitniyot, expected in ((True, 'no'), (False, 'yes')):
        row = resolved_row(
            resolve(recipe, None, library), variant_name=None, ingredient=library.ingredient, kitniyot=kitniyot
        )
        assert row.derived.tags['kosher_for_passover'].value == expected
