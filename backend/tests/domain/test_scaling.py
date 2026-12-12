"""Tests for scaling one recipe (no sub-recipes, no display rounding).

Every expected value is worked out by hand in a comment next to it, not taken from the code.
Sample recipes are invented.
"""

import ast
import math
from dataclasses import replace
from pathlib import Path

import pytest

from recipeasy.domain import scaling
from recipeasy.domain.recipe import IngredientLine, Recipe, Step
from recipeasy.domain.scaling import (
    FlagReason,
    FlagTarget,
    IncompatibleYieldError,
    NoYieldError,
    ScalingError,
    ScalingFlag,
    scale,
    scale_to_yield,
)


def approx(value):
    return pytest.approx(value, rel=1e-12)


def line(line_id, position, quantity, unit, name, *, text=None, leavening=False, **kwargs):
    return IngredientLine(
        id=line_id,
        position=position,
        quantity_text=text,
        quantity=quantity,
        unit=unit,
        ingredient_name=name,
        leavening=leavening,
        **kwargs,
    )


def cookies() -> Recipe:
    """Invented sample: 24 oat cookies."""
    return Recipe(
        id='r-cookies',
        title='Oat cookies',
        yield_quantity=24,
        yield_unit='cookies',
        yield_label=None,
        lines=(
            line('l-butter', 0, 225, 'g', 'butter', text='225 g', prep_note='softened', group_label='dough'),
            line('l-sugar', 1, 1.5, 'cup', 'sugar', text='1 1/2 cups'),
            line('l-eggs', 2, 2, 'egg', 'egg', text='2'),
            line('l-soda', 3, 1, 'tsp', 'baking soda', text='1 tsp', leavening=True),
            line('l-salt', 4, None, None, 'salt', text='to taste'),
            line('l-chips', 5, 100, 'g', 'chocolate chips', text='100 g', optional=True),
        ),
        steps=(
            Step(id='s-cream', position=0, text='Cream the butter and sugar.', input_line_ids=('l-butter', 'l-sugar')),
            Step(
                id='s-mix',
                position=1,
                text='Beat in the eggs.',
                input_line_ids=('l-eggs',),
                input_step_ids=('s-cream',),
            ),
            Step(
                id='s-bake',
                position=2,
                text='Bake until golden.',
                duration_s=720,
                temperature=180,
                temperature_unit='C',
                input_step_ids=('s-mix',),
            ),
        ),
    )


def by_id(recipe: Recipe) -> dict[str, IngredientLine]:
    return {ln.id: ln for ln in recipe.lines}


# --- scale by factor -------------------------------------------------------------------------


def test_factor_multiplies_each_measured_line():
    result = scale(cookies(), 1.5)
    lines = by_id(result.recipe)
    assert lines['l-butter'].quantity == approx(337.5)  # 225 g x 1.5 = 337.5 g
    assert lines['l-sugar'].quantity == approx(2.25)  # 1.5 cup x 1.5 = 2.25 cup
    assert lines['l-eggs'].quantity == approx(3)  # 2 eggs x 1.5 = 3 eggs (whole: not flagged)
    assert lines['l-soda'].quantity == approx(1.5)  # 1 tsp x 1.5 = 1.5 tsp (flagged below)
    assert lines['l-chips'].quantity == approx(150)  # 100 g x 1.5 = 150 g


def test_scaled_line_changes_only_quantity_and_scaled_by():
    original = by_id(cookies())['l-butter']
    scaled = by_id(scale(cookies(), 1.5).recipe)['l-butter']
    # quantity 225 g x 1.5 = 337.5 g; the typed "225 g" is kept, marked as 1.5x out of date.
    assert scaled == replace(original, quantity=approx(337.5), scaled_by=approx(1.5))
    assert scaled.quantity_text == '225 g'
    assert scaled.unit == 'g'
    assert scaled.prep_note == 'softened'
    assert scaled.group_label == 'dough'


def test_entered_text_is_current_only_when_unscaled():
    assert by_id(cookies())['l-butter'].scaled_by == 1  # stored lines: the text is the quantity
    assert by_id(scale(cookies(), 1).recipe)['l-butter'].scaled_by == 1


def test_range_keeps_typed_text_and_scales_its_high_end():
    # "2-3 tbsp oil": quantity holds the high end, 3.
    recipe = replace(cookies(), steps=(), lines=(line('l-oil', 0, 3, 'tbsp', 'oil', text='2\u20133'),))
    scaled = by_id(scale(recipe, 2).recipe)['l-oil']
    assert scaled.quantity == approx(6)  # 3 tbsp x 2 = 6 tbsp (the range is now 4-6)
    assert scaled.quantity_text == '2\u20133'  # as typed; scaled_by says it is 2x out of date
    assert scaled.scaled_by == approx(2)


def test_scaling_a_scaled_recipe_compounds_scaled_by():
    once = scale(cookies(), 1.5).recipe
    twice = by_id(scale(once, 2).recipe)['l-butter']
    assert twice.quantity == approx(675)  # 225 g x 1.5 x 2 = 675 g
    assert twice.scaled_by == approx(3)  # 1.5 x 2 = 3, relative to the typed "225 g"
    assert twice.quantity_text == '225 g'


def test_item_size_is_carried_through():
    recipe = replace(cookies(), steps=(), lines=(line('l-eggs', 0, 2, 'egg', 'egg', item_size='l'),))
    scaled = by_id(scale(recipe, 2).recipe)['l-eggs']
    assert scaled.quantity == approx(4)  # 2 large eggs x 2 = 4 large eggs, still a count
    assert scaled.unit == 'egg'
    assert scaled.item_size == 'l'


def test_quantityless_line_is_unchanged_and_not_flagged():
    result = scale(cookies(), 2)
    assert by_id(result.recipe)['l-salt'] == by_id(cookies())['l-salt']  # "to taste" stays "to taste"
    assert not [f for f in result.flags if f.target_id == 'l-salt']


def test_recipe_fields_and_yield_scale():
    result = scale(cookies(), 1.5)
    original = cookies()
    assert result.factor == 1.5
    assert result.recipe.yield_quantity == approx(36)  # 24 cookies x 1.5 = 36 cookies
    assert result.recipe.yield_unit == 'cookies'
    assert result.recipe.yield_label is None
    assert result.recipe.id == original.id
    assert result.recipe.title == original.title
    assert [ln.id for ln in result.recipe.lines] == [ln.id for ln in original.lines]


def test_steps_are_unchanged():
    assert scale(cookies(), 3).recipe.steps == cookies().steps


def test_input_recipe_is_not_modified():
    original = cookies()
    snapshot = cookies()
    scale(original, 2)
    assert original == snapshot


def test_factor_one_changes_nothing_and_flags_nothing():
    result = scale(cookies(), 1)
    assert result.recipe == cookies()
    assert result.flags == ()


@pytest.mark.parametrize('factor', [0, -1, math.nan, math.inf])
def test_factor_must_be_positive_and_finite(factor):
    with pytest.raises(ValueError):
        scale(cookies(), factor)


# --- flags ---------------------------------------------------------------------------------


def test_fractional_count_is_scaled_and_flagged():
    result = scale(cookies(), 1.25)
    assert by_id(result.recipe)['l-eggs'].quantity == approx(2.5)  # 2 eggs x 1.25 = 2.5 eggs
    assert ScalingFlag(FlagTarget.LINE, 'l-eggs', FlagReason.FRACTIONAL_COUNT) in result.flags


def test_whole_count_is_not_flagged():
    result = scale(cookies(), 1.5)  # 2 eggs x 1.5 = 3 eggs
    assert not [f for f in result.flags if f.reason is FlagReason.FRACTIONAL_COUNT]


def test_count_that_is_whole_up_to_float_error_is_not_flagged():
    recipe = replace(cookies(), steps=(), lines=(line('l-eggs', 0, 10, 'eggs', 'egg'),))
    result = scale(recipe, 0.1 * 3)  # 10 eggs x 0.3 = 3 eggs; in floats 3.0000000000000004
    assert by_id(result.recipe)['l-eggs'].quantity == approx(3)
    assert result.flags == ()


def test_bare_number_without_unit_is_a_count():
    recipe = replace(cookies(), steps=(), lines=(line('l-lemons', 0, 3, None, 'lemon', text='3'),))
    result = scale(recipe, 1.5)
    assert by_id(result.recipe)['l-lemons'].quantity == approx(4.5)  # 3 lemons x 1.5 = 4.5 lemons
    assert result.flags == (ScalingFlag(FlagTarget.LINE, 'l-lemons', FlagReason.FRACTIONAL_COUNT),)


def test_fractional_weight_is_not_flagged():
    recipe = replace(cookies(), steps=(), lines=(line('l-flour', 0, 125, 'g', 'flour'),))
    result = scale(recipe, 1.25)
    assert by_id(result.recipe)['l-flour'].quantity == approx(156.25)  # 125 g x 1.25 = 156.25 g
    assert result.flags == ()


def test_leavening_is_scaled_and_flagged():
    result = scale(cookies(), 2)
    assert by_id(result.recipe)['l-soda'].quantity == approx(2)  # 1 tsp x 2 = 2 tsp
    assert ScalingFlag(FlagTarget.LINE, 'l-soda', FlagReason.LEAVENING) in result.flags


def test_leavening_is_only_what_the_line_says():
    # "baking powder" by name alone is not leavening: the flag comes from the line, never the text.
    recipe = replace(cookies(), steps=(), lines=(line('l-bp', 0, 1, 'tsp', 'baking powder'),))
    assert scale(recipe, 2).flags == ()


def test_unknown_unit_is_left_unchanged_and_flagged():
    recipe = replace(cookies(), steps=(), lines=(line('l-tomatoes', 0, 2, 'cans', 'tomatoes', text='2 cans'),))
    result = scale(recipe, 2)
    assert result.recipe.lines == recipe.lines  # 2 cans stays 2 cans (scaled_by 1), not silently doubled
    assert result.flags == (ScalingFlag(FlagTarget.LINE, 'l-tomatoes', FlagReason.UNKNOWN_UNIT),)


def test_tin_size_is_flagged_and_kept():
    recipe = replace(cookies(), tin_size='23 cm round', lines=(), steps=())
    result = scale(recipe, 2)
    assert result.recipe.tin_size == '23 cm round'
    assert result.flags == (ScalingFlag(FlagTarget.RECIPE, 'r-cookies', FlagReason.TIN_SIZE),)


def test_no_tin_no_tin_flag():
    assert not [f for f in scale(cookies(), 2).flags if f.reason is FlagReason.TIN_SIZE]


def test_steps_with_time_or_temperature_are_flagged():
    timed = Step(id='s-rest', position=0, text='Rest the dough.', duration_s=1800)
    heated = Step(id='s-oven', position=1, text='Heat the oven.', temperature=350, temperature_unit='F')
    plain = Step(id='s-shape', position=2, text='Shape into balls.')
    recipe = replace(cookies(), lines=(), steps=(timed, heated, plain))
    result = scale(recipe, 2)
    assert result.recipe.steps == recipe.steps
    assert result.flags == (
        ScalingFlag(FlagTarget.STEP, 's-rest', FlagReason.STEP_TIME_TEMPERATURE),
        ScalingFlag(FlagTarget.STEP, 's-oven', FlagReason.STEP_TIME_TEMPERATURE),
    )


def test_all_flags_for_the_sample_in_order():
    result = scale(cookies(), 1.25)
    assert result.flags == (
        ScalingFlag(FlagTarget.LINE, 'l-eggs', FlagReason.FRACTIONAL_COUNT),  # 2 x 1.25 = 2.5
        ScalingFlag(FlagTarget.LINE, 'l-soda', FlagReason.LEAVENING),
        ScalingFlag(FlagTarget.STEP, 's-bake', FlagReason.STEP_TIME_TEMPERATURE),
    )


def test_flags_for_looks_up_one_target():
    result = scale(cookies(), 1.25)
    assert result.flags_for('l-eggs') == (ScalingFlag(FlagTarget.LINE, 'l-eggs', FlagReason.FRACTIONAL_COUNT),)
    assert result.flags_for('l-butter') == ()


# --- step inputs -----------------------------------------------------------------------------


def test_step_inputs_carry_scaled_quantities():
    scaled = scale(cookies(), 1.5).recipe
    cream = scaled.steps[0]
    inputs = scaled.input_lines(cream)
    assert [ln.id for ln in inputs] == ['l-butter', 'l-sugar']
    assert [ln.quantity for ln in inputs] == [approx(337.5), approx(2.25)]  # 225 g, 1.5 cup x 1.5


def test_step_without_line_inputs_has_none():
    assert cookies().input_lines(cookies().steps[2]) == ()


def test_step_input_missing_from_recipe_raises():
    recipe = cookies()
    with pytest.raises(KeyError):
        recipe.input_lines(Step(id='s-x', position=0, text='?', input_line_ids=('l-gone',)))


# --- scale to a target yield -------------------------------------------------------------------


def test_target_yield_computes_factor():
    result = scale_to_yield(cookies(), 36)  # 36 / 24 = 1.5
    assert result.factor == approx(1.5)
    assert result.recipe.yield_quantity == approx(36)
    assert by_id(result.recipe)['l-butter'].quantity == approx(337.5)  # 225 g x 1.5


def test_target_yield_in_same_free_text_unit():
    result = scale_to_yield(cookies(), 12, 'Cookies')  # case and spacing ignored; 12 / 24 = 0.5
    assert result.factor == approx(0.5)
    assert result.recipe.yield_unit == 'cookies'


def test_target_yield_in_convertible_unit():
    dough = Recipe(id='r-dough', title='Dough', yield_quantity=1, yield_unit='kg', yield_label=None, lines=(), steps=())
    result = scale_to_yield(dough, 1500, 'g')  # 1500 g = 1.5 kg; 1.5 / 1 = 1.5
    assert result.factor == approx(1.5)
    assert result.recipe.yield_quantity == approx(1.5)  # still stated in the recipe's own unit, kg
    assert result.recipe.yield_unit == 'kg'


def test_target_yield_volume_to_volume():
    sauce = Recipe(
        id='r-sauce', title='Sauce', yield_quantity=2, yield_unit='cup', yield_label=None, lines=(), steps=()
    )
    # 2 US cups = 2 x 236.5882365 ml = 473.176473 ml; target 946.352946 ml -> factor 2
    assert scale_to_yield(sauce, 946.352946, 'ml').factor == approx(2)


def test_no_yield_raises():
    recipe = replace(cookies(), yield_quantity=None, yield_unit=None, yield_label='one tray')
    with pytest.raises(NoYieldError):
        scale_to_yield(recipe, 36)


def test_zero_yield_raises():
    with pytest.raises(NoYieldError):
        scale_to_yield(replace(cookies(), yield_quantity=0), 36)


@pytest.mark.parametrize(
    ('recipe_unit', 'target_unit'),
    [
        ('cookies', 'g'),  # free text vs a real unit
        ('cookies', 'bars'),  # two different free-text units
        ('kg', 'ml'),  # mass vs volume: needs a density a recipe yield doesn't have
        ('egg', 'clove'),  # two different counted items
    ],
)
def test_incompatible_yield_units_raise(recipe_unit, target_unit):
    recipe = replace(cookies(), yield_unit=recipe_unit)
    with pytest.raises(IncompatibleYieldError):
        scale_to_yield(recipe, 36, target_unit)


def test_yield_without_unit_needs_target_without_unit():
    recipe = replace(cookies(), yield_unit=None)  # "makes 24"
    assert scale_to_yield(recipe, 36).factor == approx(1.5)
    with pytest.raises(IncompatibleYieldError):
        scale_to_yield(recipe, 36, 'cookies')


@pytest.mark.parametrize('target', [0, -12, math.nan, math.inf])
def test_target_yield_must_be_positive_and_finite(target):
    with pytest.raises(ValueError):
        scale_to_yield(cookies(), target)


def test_scaling_errors_share_a_base():
    assert issubclass(NoYieldError, ScalingError)
    assert issubclass(IncompatibleYieldError, ScalingError)
    assert issubclass(ScalingError, ValueError)


# --- purity ----------------------------------------------------------------------------------


@pytest.mark.parametrize('module', ['scaling', 'recipe'])
def test_domain_module_has_no_framework_or_db_imports(module):
    source = Path(scaling.__file__).with_name(f'{module}.py').read_text(encoding='utf-8')
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split('.')[0])
    assert imported <= {'dataclasses', 'enum', 'math', 'typing', 'collections', 'recipeasy', '__future__'}
