"""Patch format v1: validating stored operations, upgrading by format version, and applying a patch to a base.

The base is an invented cardamom bun. Expected values are worked out by hand in comments, from the
plan on #27 (and ADR-0003), not read from the code.
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from recipeasy.domain.catalogue import Tag
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.patch import (
    FORMAT_VERSION,
    AddLine,
    AddStep,
    AddTag,
    RemoveLine,
    RemoveStep,
    RemoveTag,
    ReplaceLine,
    ReplaceStep,
    RescaleLine,
    SetMeta,
    StaleReason,
    SwitchSubVariant,
    apply,
    count_changes,
    dump_operations,
    meta_overrides,
    parse_operations,
    upgrade,
)
from recipeasy.domain.recipe import IngredientLine, Recipe, Step


def uid(n: int) -> str:
    """A readable, valid lowercase uuid for test ids."""
    return f'00000000-0000-4000-8000-{n:012d}'


BUN, SUGAR = uid(1), uid(2)
FLOUR_ID, BUTTER_ID, EGG_ID, VANILLA_ID = uid(11), uid(12), uid(13), uid(14)
FLOUR, BUTTER, EGGS, TOPPING = uid(21), uid(22), uid(23), uid(24)
MIX, SHAPE, BAKE = uid(31), uid(32), uid(33)
SWEET, VEGAN, BRUNCH = uid(41), uid(42), uid(43)
SUGAR_VANILLA, OTHER_VARIANT = uid(51), uid(52)
NEW_LINE, NEW_STEP, GONE = uid(61), uid(62), uid(99)

TAGS = {
    SWEET: Tag(SWEET, 'Sweet', 'type'),
    VEGAN: Tag(VEGAN, 'Swedish', 'cuisine'),
    BRUNCH: Tag(BRUNCH, 'Brunch', 'occasion'),
}
# Variant id -> the recipe it is a variant of: SUGAR_VANILLA is a variant of the cardamom sugar.
VARIANT_BASES = {SUGAR_VANILLA: SUGAR, OTHER_VARIANT: uid(3)}

BASE = Recipe(
    id=BUN,
    title='Cardamom bun',
    yield_quantity=12,
    yield_unit='buns',
    work_time_s=3600,
    total_time_s=10800,
    complexity=6,
    photo='photos/bun.jpg',
    lines=(
        IngredientLine(
            id=FLOUR,
            position=0,
            quantity_text='500',
            quantity=500,
            unit='g',
            normalised_quantity=500,
            normalised_unit='g',
            ingredient_id=FLOUR_ID,
            ingredient_name='Bread flour',
        ),
        IngredientLine(
            id=BUTTER,
            position=1,
            quantity_text='80',
            quantity=80,
            unit='g',
            normalised_quantity=80,
            normalised_unit='g',
            ingredient_id=BUTTER_ID,
            ingredient_name='Butter',
            prep_note='soft',
        ),
        IngredientLine(
            id=EGGS, position=2, quantity_text='2-3', quantity=3, ingredient_id=EGG_ID, ingredient_name='Egg'
        ),
        IngredientLine(id=TOPPING, position=3, quantity_text='1', quantity=1, unit='x', sub_recipe_id=SUGAR),
    ),
    steps=(
        Step(id=MIX, position=0, text='Knead everything.', duration_s=600, input_line_ids=(FLOUR, BUTTER, EGGS)),
        Step(id=SHAPE, position=1, text='Shape the buns.', input_step_ids=(MIX,), input_line_ids=(TOPPING,)),
        Step(id=BAKE, position=2, text='Bake.', temperature=220.0, temperature_unit='C', input_step_ids=(SHAPE,)),
    ),
    tags=(TAGS[SWEET], TAGS[VEGAN]),
)


def run(*raw_ops):
    """Parse raw (stored-form) operations and apply them to BASE."""
    return apply(BASE, parse_operations(list(raw_ops), FORMAT_VERSION), tags=TAGS, variant_bases=VARIANT_BASES)


def line_ids(recipe):
    return [line.id for line in recipe.lines]


def positions(items):
    return [item.position for item in items]


# ---- format: validation ----


def test_format_version_is_1():
    assert FORMAT_VERSION == 1


def test_an_empty_patch_is_valid_and_leaves_the_base_unchanged():
    result = run()
    assert result.recipe == BASE
    assert result.stale == ()


def test_each_op_parses_into_its_own_type():
    ops = parse_operations(
        [
            {'op': 'replace_line', 'line_id': FLOUR, 'line': {'quantity': 450, 'unit': 'g', 'ingredient_id': FLOUR_ID}},
            {'op': 'add_line', 'after_line_id': None, 'line': {'id': NEW_LINE, 'ingredient_id': VANILLA_ID}},
            {'op': 'remove_line', 'line_id': EGGS},
            {'op': 'rescale_line', 'line_id': BUTTER, 'factor': 1.5},
            {'op': 'switch_sub_variant', 'line_id': TOPPING, 'variant_id': SUGAR_VANILLA},
            {'op': 'replace_step', 'step_id': BAKE, 'step': {'text': 'Bake hot.'}},
            {'op': 'add_step', 'after_step_id': BAKE, 'step': {'id': NEW_STEP, 'text': 'Glaze.'}},
            {'op': 'remove_step', 'step_id': SHAPE},
            {'op': 'add_tag', 'tag_id': BRUNCH},
            {'op': 'remove_tag', 'tag_id': SWEET},
            {'op': 'set_meta', 'complexity': 7},
        ],
        1,
    )
    assert [type(op) for op in ops] == [
        ReplaceLine,
        AddLine,
        RemoveLine,
        RescaleLine,
        SwitchSubVariant,
        ReplaceStep,
        AddStep,
        RemoveStep,
        AddTag,
        RemoveTag,
        SetMeta,
    ]


@pytest.mark.parametrize(
    ('raw', 'loc'),
    [
        # An op this version does not know is refused, never skipped.
        ({'op': 'rename_recipe', 'title': 'Buns'}, ('operations', 0)),
        ({'line_id': FLOUR}, ('operations', 0)),  # no op at all
        # An unknown field is refused, never ignored: it could be a misspelt target.
        ({'op': 'remove_line', 'line_id': FLOUR, 'colour': 'red'}, ('operations', 0, 'remove_line', 'colour')),
        ({'op': 'remove_line'}, ('operations', 0, 'remove_line', 'line_id')),  # missing target
        ({'op': 'remove_line', 'line_id': 'FLOUR'}, ('operations', 0, 'remove_line', 'line_id')),  # not a uuid
        (
            {'op': 'remove_line', 'line_id': 'ABCDEF00-0000-4000-8000-000000000021'},
            ('operations', 0, 'remove_line', 'line_id'),
        ),
        ({'op': 'rescale_line', 'line_id': FLOUR, 'factor': 0}, ('operations', 0, 'rescale_line', 'factor')),
        ({'op': 'rescale_line', 'line_id': FLOUR, 'factor': -2}, ('operations', 0, 'rescale_line', 'factor')),
        ({'op': 'rescale_line', 'line_id': FLOUR, 'factor': '2'}, ('operations', 0, 'rescale_line', 'factor')),
        ({'op': 'rescale_line', 'line_id': FLOUR, 'factor': float('inf')}, ('operations', 0, 'rescale_line', 'factor')),
        # Bounded to what a cook means by rescaling one line: between a thousandth and a thousandfold.
        ({'op': 'rescale_line', 'line_id': FLOUR, 'factor': 0.0009}, ('operations', 0, 'rescale_line', 'factor')),
        ({'op': 'rescale_line', 'line_id': FLOUR, 'factor': 1000.5}, ('operations', 0, 'rescale_line', 'factor')),
        # A variant photo comes later, with the variant owning its file (ADR-0003).
        ({'op': 'set_meta', 'photo': None}, ('operations', 0, 'set_meta', 'photo')),
        ({'op': 'set_meta'}, ('operations', 0, 'set_meta')),  # overrides nothing
        ({'op': 'set_meta', 'complexity': 11}, ('operations', 0, 'set_meta', 'complexity')),
        ({'op': 'set_meta', 'work_time_s': -1}, ('operations', 0, 'set_meta', 'work_time_s')),
        ({'op': 'set_meta', 'title': 'Buns'}, ('operations', 0, 'set_meta', 'title')),
        ({'op': 'add_tag', 'tag_id': SWEET, 'name': 'Sweet'}, ('operations', 0, 'add_tag', 'name')),
        # A line names exactly one of an ingredient and a sub-recipe, and a variant only with a sub-recipe.
        ({'op': 'replace_line', 'line_id': FLOUR, 'line': {}}, ('operations', 0, 'replace_line', 'line')),
        (
            {'op': 'replace_line', 'line_id': FLOUR, 'line': {'ingredient_id': FLOUR_ID, 'sub_recipe_id': SUGAR}},
            ('operations', 0, 'replace_line', 'line'),
        ),
        (
            {
                'op': 'replace_line',
                'line_id': FLOUR,
                'line': {'sub_recipe_id': SUGAR, 'sub_recipe_variant_id': SUGAR_VANILLA},
            },
            # A patch chooses a sub-variant only with switch_sub_variant, which checks it.
            ('operations', 0, 'replace_line', 'line', 'sub_recipe_variant_id'),
        ),
        (
            {'op': 'replace_line', 'line_id': FLOUR, 'line': {'ingredient_id': FLOUR_ID, 'quantity': 0}},
            ('operations', 0, 'replace_line', 'line', 'quantity'),
        ),
        (
            {'op': 'replace_line', 'line_id': FLOUR, 'line': {'ingredient_id': FLOUR_ID, 'id': NEW_LINE}},
            ('operations', 0, 'replace_line', 'line', 'id'),  # a replaced line keeps its id: none is given
        ),
        (
            {'op': 'add_line', 'after_line_id': None, 'line': {'ingredient_id': FLOUR_ID}},
            ('operations', 0, 'add_line', 'line', 'id'),  # an added line needs its minted id
        ),
        (
            {'op': 'add_line', 'line': {'id': NEW_LINE, 'ingredient_id': FLOUR_ID}},
            ('operations', 0, 'add_line', 'after_line_id'),
        ),
        (
            {'op': 'replace_step', 'step_id': BAKE, 'step': {'text': '  '}},
            ('operations', 0, 'replace_step', 'step', 'text'),
        ),
        (
            {'op': 'replace_step', 'step_id': BAKE, 'step': {'text': 'Bake.', 'temperature': 200}},
            ('operations', 0, 'replace_step', 'step'),  # temperature without its unit
        ),
    ],
)
def test_invalid_operations_are_refused_naming_the_field(raw, loc):
    with pytest.raises(InvalidFieldError) as error:
        parse_operations([raw], FORMAT_VERSION)
    assert error.value.loc == loc


def test_operations_must_be_a_list():
    with pytest.raises(InvalidFieldError) as error:
        parse_operations({'op': 'remove_line', 'line_id': FLOUR}, FORMAT_VERSION)
    assert error.value.loc == ('operations',)


def test_a_true_quantity_is_not_read_as_1():
    # Strict types: JSON true is not a number, so it cannot slip in as a quantity of 1.
    with pytest.raises(InvalidFieldError):
        parse_operations(
            [{'op': 'replace_line', 'line_id': FLOUR, 'line': {'ingredient_id': FLOUR_ID, 'quantity': True}}], 1
        )


def test_dump_round_trips_to_the_same_stored_form():
    raw = [
        {'op': 'replace_line', 'line_id': FLOUR, 'line': {'quantity': 450, 'unit': 'g', 'ingredient_id': FLOUR_ID}},
        {'op': 'add_line', 'after_line_id': None, 'line': {'id': NEW_LINE, 'ingredient_id': VANILLA_ID}},
        {'op': 'rescale_line', 'line_id': BUTTER, 'factor': 1.5},
        {'op': 'switch_sub_variant', 'line_id': TOPPING, 'variant_id': None},
        {
            'op': 'add_step',
            'after_step_id': None,
            'step': {'id': NEW_STEP, 'text': 'Prove.', 'input_line_ids': [FLOUR]},
        },
        {'op': 'set_meta', 'total_time_s': None, 'complexity': 7},
    ]
    dumped = dump_operations(parse_operations(raw, FORMAT_VERSION))
    # Only what was given is stored: nothing left out comes back as a default, and an explicit
    # null (total time cleared, the base's variant chosen, add at the start) is kept as null.
    assert dumped == raw


# ---- format: upgrades ----


def test_the_current_version_is_returned_unchanged():
    raw = [{'op': 'remove_line', 'line_id': FLOUR}]
    assert upgrade(raw, 1) == raw


@pytest.mark.parametrize('version', [0, -1])
def test_a_version_below_1_is_refused(version):
    with pytest.raises(InvalidFieldError) as error:
        upgrade([], version)
    assert error.value.loc == ('format_version',)


def test_a_version_newer_than_this_recipeasy_is_refused():
    with pytest.raises(InvalidFieldError, match='newer') as error:
        parse_operations([], FORMAT_VERSION + 1)
    assert error.value.loc == ('format_version',)


def test_upgrades_run_one_step_at_a_time_up_to_the_target():
    # Plumbing for a future v2/v3: each step function takes version n's operations to n + 1.
    steps = {
        1: lambda ops: [op | {'seen': [1]} for op in ops],
        2: lambda ops: [op | {'seen': [*op.get('seen', []), 2]} for op in ops],
    }
    assert upgrade([{'op': 'x'}], 1, to_version=3, steps=steps) == [{'op': 'x', 'seen': [1, 2]}]
    assert upgrade([{'op': 'x'}], 2, to_version=3, steps=steps) == [{'op': 'x', 'seen': [2]}]


def test_upgrade_does_not_modify_its_input():
    raw = [{'op': 'x'}]
    upgrade(raw, 1, to_version=2, steps={1: lambda ops: [op | {'v': 2} for op in ops]})
    assert raw == [{'op': 'x'}]


# ---- apply: lines ----


def test_replace_line_keeps_its_id_and_position_and_takes_the_new_body():
    result = run(
        {
            'op': 'replace_line',
            'line_id': BUTTER,
            'line': {
                'quantity_text': '60',
                'quantity': 60,
                'unit': 'ml',
                'ingredient_id': VANILLA_ID,
                'optional': True,
                'group_label': 'Dough',
            },
        }
    )
    assert result.stale == ()
    butter = result.recipe.lines[1]
    assert butter == IngredientLine(
        id=BUTTER,
        position=1,
        quantity_text='60',
        quantity=60,
        unit='ml',
        ingredient_id=VANILLA_ID,
        optional=True,
        group_label='Dough',
    )  # the base's prep note "soft" is gone: the line body is replaced whole
    assert line_ids(result.recipe) == [FLOUR, BUTTER, EGGS, TOPPING]
    assert result.recipe.lines[0] == BASE.lines[0]


def test_add_line_after_a_line_inserts_it_there_and_renumbers_positions():
    result = run({'op': 'add_line', 'after_line_id': BUTTER, 'line': {'id': NEW_LINE, 'ingredient_id': VANILLA_ID}})
    assert result.stale == ()
    assert line_ids(result.recipe) == [FLOUR, BUTTER, NEW_LINE, EGGS, TOPPING]
    assert positions(result.recipe.lines) == [0, 1, 2, 3, 4]
    assert result.recipe.lines[2] == IngredientLine(id=NEW_LINE, position=2, ingredient_id=VANILLA_ID)


def test_add_line_after_null_puts_it_first():
    result = run({'op': 'add_line', 'after_line_id': None, 'line': {'id': NEW_LINE, 'ingredient_id': VANILLA_ID}})
    assert line_ids(result.recipe) == [NEW_LINE, FLOUR, BUTTER, EGGS, TOPPING]
    assert positions(result.recipe.lines) == [0, 1, 2, 3, 4]


def test_remove_line_drops_it_and_the_step_inputs_pointing_at_it():
    result = run({'op': 'remove_line', 'line_id': BUTTER})
    assert result.stale == ()
    assert line_ids(result.recipe) == [FLOUR, EGGS, TOPPING]
    assert positions(result.recipe.lines) == [0, 1, 2]
    assert result.recipe.steps[0].input_line_ids == (FLOUR, EGGS)
    assert result.recipe.steps[1:] == BASE.steps[1:]


def test_rescale_line_multiplies_quantity_normalised_quantity_and_scaled_by():
    result = run({'op': 'rescale_line', 'line_id': BUTTER, 'factor': 1.5})
    butter = result.recipe.lines[1]
    # 80 g x 1.5 = 120 g; the typed '80' is kept, and scaled_by 1.5 says it no longer describes 120.
    assert (butter.quantity, butter.normalised_quantity, butter.scaled_by) == (120, 120, 1.5)
    assert (butter.quantity_text, butter.unit, butter.prep_note) == ('80', 'g', 'soft')


def test_rescale_line_on_a_range_scales_both_ends():
    result = run({'op': 'rescale_line', 'line_id': EGGS, 'factor': 2})
    eggs = result.recipe.lines[2]
    # "2-3" eggs x 2: the high end 3 -> 6 is the quantity; the low end 2 is read from the typed text
    # times scaled_by 2 -> 4, as scaling does, so the line shows "4-6".
    assert (eggs.quantity, eggs.scaled_by, eggs.quantity_text) == (6, 2, '2-3')


def test_rescale_line_twice_compounds():
    result = run(
        {'op': 'rescale_line', 'line_id': FLOUR, 'factor': 2}, {'op': 'rescale_line', 'line_id': FLOUR, 'factor': 0.5}
    )
    flour = result.recipe.lines[0]
    assert (flour.quantity, flour.normalised_quantity, flour.scaled_by) == (500, 500, 1)  # 500 x 2 x 0.5


def test_rescale_line_without_a_quantity_leaves_it_as_is():
    to_taste = Recipe(id=BUN, title='Bun', lines=(IngredientLine(id=FLOUR, position=0, ingredient_id=FLOUR_ID),))
    ops = parse_operations([{'op': 'rescale_line', 'line_id': FLOUR, 'factor': 3}], 1)
    result = apply(to_taste, ops, tags=TAGS, variant_bases=VARIANT_BASES)
    assert result.recipe == to_taste
    assert result.stale == ()


def test_switch_sub_variant_names_a_variant_of_that_sub_recipe():
    result = run({'op': 'switch_sub_variant', 'line_id': TOPPING, 'variant_id': SUGAR_VANILLA})
    assert result.stale == ()
    assert result.recipe.lines[3] == replace(BASE.lines[3], sub_recipe_variant_id=SUGAR_VANILLA)
    assert result.recipe.lines[:3] == BASE.lines[:3]


def test_switch_sub_variant_to_null_goes_back_to_the_base():
    on_variant = run({'op': 'switch_sub_variant', 'line_id': TOPPING, 'variant_id': SUGAR_VANILLA}).recipe
    ops = parse_operations([{'op': 'switch_sub_variant', 'line_id': TOPPING, 'variant_id': None}], 1)
    result = apply(on_variant, ops, tags=TAGS, variant_bases=VARIANT_BASES)
    assert result.recipe.lines[3].sub_recipe_variant_id is None
    assert result.stale == ()


def test_ops_apply_in_order_so_a_later_op_can_target_an_added_line():
    result = run(
        {
            'op': 'add_line',
            'after_line_id': TOPPING,
            'line': {'id': NEW_LINE, 'quantity': 5, 'ingredient_id': VANILLA_ID},
        },
        {'op': 'rescale_line', 'line_id': NEW_LINE, 'factor': 2},
    )
    assert result.recipe.lines[4].quantity == 10  # 5 x 2
    assert result.stale == ()


def test_apply_does_not_modify_the_base():
    before = BASE
    run({'op': 'remove_line', 'line_id': FLOUR}, {'op': 'set_meta', 'complexity': 2})
    assert BASE is before
    assert len(BASE.lines) == 4
    assert BASE.complexity == 6


# ---- apply: steps ----


def test_replace_step_keeps_its_id_and_position():
    result = run(
        {
            'op': 'replace_step',
            'step_id': BAKE,
            'step': {
                'text': 'Bake in a hot oven.',
                'duration_s': 900,
                'temperature': 450.0,
                'temperature_unit': 'F',
                'input_step_ids': [SHAPE],
            },
        }
    )
    assert result.stale == ()
    assert result.recipe.steps[2] == Step(
        id=BAKE,
        position=2,
        text='Bake in a hot oven.',
        duration_s=900,
        temperature=450.0,
        temperature_unit='F',
        input_step_ids=(SHAPE,),
    )


def test_add_step_after_a_step_inserts_it_there():
    result = run(
        {
            'op': 'add_step',
            'after_step_id': SHAPE,
            'step': {'id': NEW_STEP, 'text': 'Prove for an hour.', 'duration_s': 3600, 'input_step_ids': [SHAPE]},
        }
    )
    assert result.stale == ()
    assert [step.id for step in result.recipe.steps] == [MIX, SHAPE, NEW_STEP, BAKE]
    assert positions(result.recipe.steps) == [0, 1, 2, 3]
    assert result.recipe.steps[2] == Step(
        id=NEW_STEP, position=2, text='Prove for an hour.', duration_s=3600, input_step_ids=(SHAPE,)
    )


def test_add_step_after_null_puts_it_first():
    result = run({'op': 'add_step', 'after_step_id': None, 'step': {'id': NEW_STEP, 'text': 'Warm the milk.'}})
    assert [step.id for step in result.recipe.steps] == [NEW_STEP, MIX, SHAPE, BAKE]


def test_remove_step_drops_it_and_later_inputs_from_it():
    result = run({'op': 'remove_step', 'step_id': SHAPE})
    assert result.stale == ()
    assert [step.id for step in result.recipe.steps] == [MIX, BAKE]
    assert positions(result.recipe.steps) == [0, 1]
    assert result.recipe.steps[1].input_step_ids == ()  # bake took its input from shape


def test_a_step_input_on_a_line_or_step_that_is_not_there_makes_the_op_stale():
    result = run(
        {'op': 'replace_step', 'step_id': BAKE, 'step': {'text': 'Bake.', 'input_line_ids': [GONE]}},
        {'op': 'add_step', 'after_step_id': BAKE, 'step': {'id': NEW_STEP, 'text': 'Cool.', 'input_step_ids': [GONE]}},
    )
    assert [(s.index, s.missing_id) for s in result.stale] == [(0, GONE), (1, GONE)]
    assert result.recipe.steps == BASE.steps


def test_a_step_input_from_a_later_step_makes_the_op_stale():
    # Inputs come from earlier steps only; MIX taking BAKE's output would be a loop.
    result = run({'op': 'replace_step', 'step_id': MIX, 'step': {'text': 'Knead.', 'input_step_ids': [BAKE]}})
    assert [(s.index, s.missing_id) for s in result.stale] == [(0, BAKE)]
    assert result.recipe.steps == BASE.steps


# ---- apply: tags and metadata ----


def test_add_tag_and_remove_tag():
    result = run({'op': 'add_tag', 'tag_id': BRUNCH}, {'op': 'remove_tag', 'tag_id': SWEET})
    assert result.stale == ()
    assert result.recipe.tags == (TAGS[VEGAN], TAGS[BRUNCH])


def test_adding_a_tag_the_base_already_has_changes_nothing():
    result = run({'op': 'add_tag', 'tag_id': SWEET})
    assert result.recipe.tags == BASE.tags
    assert result.stale == ()


def test_removing_a_tag_the_base_does_not_have_changes_nothing():
    # The variant wanted the tag gone, and it is: nothing to review.
    result = run({'op': 'remove_tag', 'tag_id': BRUNCH})
    assert result.recipe.tags == BASE.tags
    assert result.stale == ()


def test_adding_a_tag_that_no_longer_exists_is_stale():
    result = run({'op': 'add_tag', 'tag_id': GONE})
    assert [(s.index, s.missing_id) for s in result.stale] == [(0, GONE)]
    assert result.recipe.tags == BASE.tags


def test_set_meta_overrides_only_the_fields_given():
    result = run({'op': 'set_meta', 'work_time_s': 2400, 'complexity': 4})
    recipe = result.recipe
    assert (recipe.work_time_s, recipe.total_time_s, recipe.complexity, recipe.photo) == (
        2400,
        10800,
        4,
        'photos/bun.jpg',  # the base's photo: a patch cannot change it yet
    )


def test_set_meta_null_clears_a_field():
    result = run({'op': 'set_meta', 'total_time_s': None})
    assert (result.recipe.total_time_s, result.recipe.work_time_s) == (None, 3600)


# ---- apply: stale targets ----


@pytest.mark.parametrize(
    'raw',
    [
        {'op': 'replace_line', 'line_id': GONE, 'line': {'ingredient_id': FLOUR_ID}},
        {'op': 'add_line', 'after_line_id': GONE, 'line': {'id': NEW_LINE, 'ingredient_id': FLOUR_ID}},
        {'op': 'remove_line', 'line_id': GONE},
        {'op': 'rescale_line', 'line_id': GONE, 'factor': 2},
        {'op': 'switch_sub_variant', 'line_id': GONE, 'variant_id': None},
        {'op': 'replace_step', 'step_id': GONE, 'step': {'text': 'Bake.'}},
        {'op': 'add_step', 'after_step_id': GONE, 'step': {'id': NEW_STEP, 'text': 'Cool.'}},
        {'op': 'remove_step', 'step_id': GONE},
    ],
)
def test_an_op_whose_target_is_gone_is_not_applied_and_is_reported(raw):
    result = run(raw)
    assert result.recipe == BASE
    assert len(result.stale) == 1
    stale = result.stale[0]
    assert (stale.index, stale.missing_id, stale.reason) == (0, GONE, StaleReason.MISSING)
    assert stale.operation == parse_operations([raw], 1)[0]


def test_switch_sub_variant_on_a_line_that_is_no_longer_a_sub_recipe_is_stale():
    result = run({'op': 'switch_sub_variant', 'line_id': FLOUR, 'variant_id': SUGAR_VANILLA})
    assert [(s.index, s.missing_id) for s in result.stale] == [(0, FLOUR)]
    assert result.recipe == BASE


@pytest.mark.parametrize('variant_id', [GONE, OTHER_VARIANT])
def test_switch_sub_variant_to_a_variant_gone_or_of_another_recipe_is_stale(variant_id):
    # GONE was deleted; OTHER_VARIANT belongs to a recipe other than the line's sub-recipe.
    result = run({'op': 'switch_sub_variant', 'line_id': TOPPING, 'variant_id': variant_id})
    assert [(s.index, s.missing_id) for s in result.stale] == [(0, variant_id)]
    assert result.recipe == BASE


def test_adding_a_line_or_step_whose_id_is_already_there_is_stale():
    # Ids are minted once, so this only happens to a corrupt patch; it is never applied twice.
    result = run(
        {'op': 'add_line', 'after_line_id': None, 'line': {'id': FLOUR, 'ingredient_id': VANILLA_ID}},
        {'op': 'add_step', 'after_step_id': None, 'step': {'id': MIX, 'text': 'Again.'}},
    )
    assert [(s.index, s.missing_id) for s in result.stale] == [(0, FLOUR), (1, MIX)]
    assert result.recipe == BASE


def test_stale_ops_are_skipped_and_the_rest_still_apply():
    result = run(
        {'op': 'remove_line', 'line_id': GONE},
        {'op': 'rescale_line', 'line_id': FLOUR, 'factor': 2},
        {'op': 'remove_step', 'step_id': GONE},
    )
    assert [s.index for s in result.stale] == [0, 2]
    assert result.recipe.lines[0].quantity == 1000  # 500 g x 2


def test_removing_a_line_then_targeting_it_is_stale():
    result = run({'op': 'remove_line', 'line_id': EGGS}, {'op': 'rescale_line', 'line_id': EGGS, 'factor': 2})
    assert [(s.index, s.missing_id) for s in result.stale] == [(1, EGGS)]
    assert line_ids(result.recipe) == [FLOUR, BUTTER, TOPPING]


def test_a_rescale_too_large_for_a_float_is_stale_not_raised():
    # 1e306 g x 1000 = 1e309, past the largest float (about 1.8e308): no amount anyone can weigh.
    # Applying never raises, so resolving a recipe cannot fail on it; the line is left as it was.
    huge = Recipe(
        id=BUN,
        title='Bun',
        lines=(IngredientLine(id=FLOUR, position=0, quantity=1e306, unit='g', ingredient_id=FLOUR_ID),),
    )
    ops = parse_operations(
        [{'op': 'set_meta', 'complexity': 2}, {'op': 'rescale_line', 'line_id': FLOUR, 'factor': 1000}], 1
    )
    result = apply(huge, ops, tags=TAGS, variant_bases=VARIANT_BASES)
    assert [(s.index, s.missing_id, s.reason) for s in result.stale] == [(1, FLOUR, StaleReason.OUT_OF_RANGE)]
    assert result.recipe.lines == huge.lines
    assert result.recipe.complexity == 2


def test_a_rescale_whose_grams_overflow_is_stale_too():
    # 1 lb stored as 1e306 g (an invented, extreme case) x 1000: the quantity fits, its grams do not.
    huge = Recipe(
        id=BUN,
        title='Bun',
        lines=(
            IngredientLine(
                id=FLOUR,
                position=0,
                quantity=1,
                unit='lb',
                normalised_quantity=1e306,
                normalised_unit='g',
                ingredient_id=FLOUR_ID,
            ),
        ),
    )
    ops = parse_operations([{'op': 'rescale_line', 'line_id': FLOUR, 'factor': 1000}], 1)
    result = apply(huge, ops, tags=TAGS, variant_bases=VARIANT_BASES)
    assert [s.reason for s in result.stale] == [StaleReason.OUT_OF_RANGE]
    assert result.recipe.lines == huge.lines


@pytest.mark.parametrize('factor', [0.001, 1000])
def test_rescale_factor_bounds_are_inclusive(factor):
    result = run({'op': 'rescale_line', 'line_id': FLOUR, 'factor': factor})
    assert result.recipe.lines[0].quantity == pytest.approx(500 * factor)  # 0.5 g or 500 kg


# ---- stale reasons ----


def test_each_kind_of_stale_operation_says_why():
    result = run(
        {'op': 'remove_line', 'line_id': GONE},
        {'op': 'add_line', 'after_line_id': None, 'line': {'id': FLOUR, 'ingredient_id': VANILLA_ID}},
        {'op': 'switch_sub_variant', 'line_id': FLOUR, 'variant_id': None},
        {'op': 'switch_sub_variant', 'line_id': TOPPING, 'variant_id': GONE},
        {'op': 'switch_sub_variant', 'line_id': TOPPING, 'variant_id': OTHER_VARIANT},
        {'op': 'replace_step', 'step_id': MIX, 'step': {'text': 'Knead.', 'input_step_ids': [BAKE]}},
        {'op': 'add_tag', 'tag_id': GONE},
    )
    assert [(s.index, s.missing_id, s.reason) for s in result.stale] == [
        (0, GONE, StaleReason.MISSING),
        (1, FLOUR, StaleReason.ALREADY_PRESENT),
        (2, FLOUR, StaleReason.NOT_A_SUB_RECIPE_LINE),
        (3, GONE, StaleReason.MISSING),  # the variant was deleted
        (4, OTHER_VARIANT, StaleReason.NOT_A_VARIANT_OF_THE_SUB_RECIPE),
        (5, BAKE, StaleReason.INPUT_NOT_EARLIER),
        (6, GONE, StaleReason.MISSING),  # the tag was deleted
    ]


# ---- replace_line and the line's sub-variant ----


def test_replace_line_keeps_the_sub_variant_while_the_sub_recipe_is_the_same():
    # The variant chose the vanilla cardamom sugar; replacing the amount keeps that choice.
    result = run(
        {'op': 'switch_sub_variant', 'line_id': TOPPING, 'variant_id': SUGAR_VANILLA},
        {
            'op': 'replace_line',
            'line_id': TOPPING,
            'line': {'quantity_text': '2', 'quantity': 2, 'unit': 'x', 'sub_recipe_id': SUGAR},
        },
    )
    assert result.stale == ()
    assert result.recipe.lines[3] == IngredientLine(
        id=TOPPING,
        position=3,
        quantity_text='2',
        quantity=2,
        unit='x',
        sub_recipe_id=SUGAR,
        sub_recipe_variant_id=SUGAR_VANILLA,
    )


@pytest.mark.parametrize(
    'body',
    [
        {'quantity': 1, 'unit': 'x', 'sub_recipe_id': BUN},  # another sub-recipe: the variant is not one of its
        {'quantity': 50, 'unit': 'g', 'ingredient_id': VANILLA_ID},  # no longer a sub-recipe line at all
    ],
)
def test_replace_line_clears_the_sub_variant_when_the_sub_recipe_changes(body):
    result = run(
        {'op': 'switch_sub_variant', 'line_id': TOPPING, 'variant_id': SUGAR_VANILLA},
        {'op': 'replace_line', 'line_id': TOPPING, 'line': body},
    )
    assert result.recipe.lines[3].sub_recipe_variant_id is None


def test_replace_line_on_a_base_line_naming_a_variant_keeps_it_for_the_same_sub_recipe():
    # The base itself may name the variant (a stored sub_recipe_variant_id), not only the patch.
    base = replace(BASE, lines=(*BASE.lines[:3], replace(BASE.lines[3], sub_recipe_variant_id=SUGAR_VANILLA)))
    ops = parse_operations(
        [{'op': 'replace_line', 'line_id': TOPPING, 'line': {'quantity': 3, 'unit': 'x', 'sub_recipe_id': SUGAR}}], 1
    )
    result = apply(base, ops, tags=TAGS, variant_bases=VARIANT_BASES)
    assert result.recipe.lines[3].sub_recipe_variant_id == SUGAR_VANILLA


def test_an_added_line_starts_on_the_sub_recipe_itself():
    result = run(
        {
            'op': 'add_line',
            'after_line_id': None,
            'line': {'id': NEW_LINE, 'quantity': 1, 'unit': 'x', 'sub_recipe_id': SUGAR},
        }
    )
    assert result.recipe.lines[0].sub_recipe_variant_id is None


# ---- set_meta: servings and a measured weight (#75) ----


def test_set_meta_sets_servings_and_a_measured_weight():
    base = replace(BASE, servings_low=12, servings_high=None, measured_weight_g=900)
    ops = parse_operations(
        [{'op': 'set_meta', 'servings_low': 6, 'servings_high': 8, 'measured_weight_g': 450.5}], FORMAT_VERSION
    )
    recipe = apply(base, ops, tags=TAGS, variant_bases=VARIANT_BASES).recipe
    assert (recipe.servings_low, recipe.servings_high, recipe.measured_weight_g) == (6, 8, 450.5)
    assert (recipe.work_time_s, recipe.complexity) == (3600, 6)  # left out: the base's


def test_set_meta_null_clears_servings_and_the_measured_weight():
    base = replace(BASE, servings_low=12, servings_high=14, measured_weight_g=900)
    ops = parse_operations(
        [{'op': 'set_meta', 'servings_low': None, 'servings_high': None, 'measured_weight_g': None}], FORMAT_VERSION
    )
    recipe = apply(base, ops, tags=TAGS, variant_bases=VARIANT_BASES).recipe
    assert (recipe.servings_low, recipe.servings_high, recipe.measured_weight_g) == (None, None, None)


def test_set_meta_without_servings_keeps_the_bases():
    base = replace(BASE, servings_low=12, servings_high=14, measured_weight_g=900)
    recipe = apply(
        base, parse_operations([{'op': 'set_meta', 'complexity': 2}], FORMAT_VERSION), tags=TAGS, variant_bases={}
    ).recipe
    assert (recipe.servings_low, recipe.servings_high, recipe.measured_weight_g, recipe.complexity) == (12, 14, 900, 2)


def test_a_set_meta_written_before_servings_existed_still_parses_and_dumps_unchanged():
    raw = [{'op': 'set_meta', 'work_time_s': 1200, 'total_time_s': None}]
    (op,) = parse_operations(raw, FORMAT_VERSION)
    assert op.model_fields_set == {'op', 'work_time_s', 'total_time_s'}
    assert dump_operations((op,)) == raw  # no new field appears in a stored patch


@pytest.mark.parametrize(
    ('raw', 'loc'),
    [
        # Servings are set together, so a variant's range never mixes with its base's: 12 low + a base high of 10.
        ({'op': 'set_meta', 'servings_low': 6}, ('operations', 0, 'set_meta')),
        ({'op': 'set_meta', 'servings_high': 8}, ('operations', 0, 'set_meta')),
        ({'op': 'set_meta', 'servings_low': None, 'servings_high': 8}, ('operations', 0, 'set_meta')),
        ({'op': 'set_meta', 'servings_low': 8, 'servings_high': 6}, ('operations', 0, 'set_meta')),
        ({'op': 'set_meta', 'servings_low': 0, 'servings_high': None}, ('operations', 0, 'set_meta', 'servings_low')),
        ({'op': 'set_meta', 'servings_low': 6.0, 'servings_high': None}, ('operations', 0, 'set_meta', 'servings_low')),
        ({'op': 'set_meta', 'servings_low': 6, 'servings_high': '8'}, ('operations', 0, 'set_meta', 'servings_high')),
        ({'op': 'set_meta', 'measured_weight_g': 0}, ('operations', 0, 'set_meta', 'measured_weight_g')),
        ({'op': 'set_meta', 'measured_weight_g': -1.5}, ('operations', 0, 'set_meta', 'measured_weight_g')),
        ({'op': 'set_meta', 'measured_weight_g': '900'}, ('operations', 0, 'set_meta', 'measured_weight_g')),
    ],
)
def test_bad_servings_or_measured_weight_in_set_meta_are_refused(raw, loc):
    with pytest.raises(InvalidFieldError) as error:
        parse_operations([raw], FORMAT_VERSION)
    assert error.value.loc == loc


def test_meta_overrides_fold_set_meta_in_order_as_apply_does():
    raw = [
        {'op': 'set_meta', 'measured_weight_g': 900.0},
        {'op': 'remove_line', 'line_id': FLOUR},
        {'op': 'set_meta', 'complexity': 2},
        {'op': 'set_meta', 'measured_weight_g': None},  # the later one wins: cleared
    ]
    operations = parse_operations(raw, FORMAT_VERSION)
    assert meta_overrides(operations) == {'measured_weight_g': None, 'complexity': 2}
    applied = apply(replace(BASE, measured_weight_g=1200), operations, tags=TAGS, variant_bases={}).recipe
    assert (applied.measured_weight_g, applied.complexity) == (None, 2)
    assert meta_overrides(parse_operations([{'op': 'remove_line', 'line_id': FLOUR}], FORMAT_VERSION)) == {}


# ---- counting changes ----

# Shared with the web app's test of the variant editor's own count (web/src/variant/rows.test.ts), so that a variant's
# row and its editor say the same number.
CHANGE_COUNTS = json.loads((Path(__file__).parents[1] / 'fixtures/variant/change-counts.json').read_text('utf-8'))


@pytest.mark.parametrize('case', CHANGE_COUNTS['cases'], ids=lambda case: case['name'])
def test_changes_are_counted_as_the_editor_counts_them(case):
    base = replace(BASE, tags=(TAGS[SWEET],))
    operations = parse_operations(case['operations'], FORMAT_VERSION)
    result = apply(base, operations, tags=TAGS, variant_bases=VARIANT_BASES)
    # The table's own claims about each patch, which the web test takes as given.
    assert [stale.index for stale in result.stale] == case['stale']
    assert sorted(tag.id for tag in result.recipe.tags) == sorted(case['tags'])
    applied = [operation for index, operation in enumerate(operations) if index not in case['stale']]
    assert count_changes(applied, {tag.id for tag in base.tags}) == case['count']
