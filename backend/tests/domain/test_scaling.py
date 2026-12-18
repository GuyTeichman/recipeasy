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

# The caller's leavening set, from the ingredient catalogue: only baking soda here.
LEAVENERS = frozenset({'i-soda'})


def approx(value):
    return pytest.approx(value, rel=1e-12)


def line(line_id, position, quantity, unit, name, *, text=None, **kwargs):
    return IngredientLine(
        id=line_id,
        position=position,
        quantity_text=text,
        quantity=quantity,
        unit=unit,
        ingredient_name=name,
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
            line('l-soda', 3, 1, 'tsp', 'baking soda', text='1 tsp', ingredient_id='i-soda'),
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
    result = scale(cookies(), 1.5, leavening_ingredient_ids=LEAVENERS)
    lines = by_id(result.recipe)
    assert lines['l-butter'].quantity == approx(337.5)  # 225 g x 1.5 = 337.5 g
    assert lines['l-sugar'].quantity == approx(2.25)  # 1.5 cup x 1.5 = 2.25 cup
    assert lines['l-eggs'].quantity == approx(3)  # 2 eggs x 1.5 = 3 eggs (whole: not flagged)
    assert lines['l-soda'].quantity == approx(1.5)  # 1 tsp x 1.5 = 1.5 tsp (flagged below)
    assert lines['l-chips'].quantity == approx(150)  # 100 g x 1.5 = 150 g


def test_scaled_line_changes_only_quantity_and_scaled_by():
    original = by_id(cookies())['l-butter']
    scaled = by_id(scale(cookies(), 1.5, leavening_ingredient_ids=LEAVENERS).recipe)['l-butter']
    # quantity 225 g x 1.5 = 337.5 g; the typed "225 g" is kept, marked as 1.5x out of date.
    assert scaled == replace(original, quantity=approx(337.5), scaled_by=approx(1.5))
    assert scaled.quantity_text == '225 g'
    assert scaled.unit == 'g'
    assert scaled.prep_note == 'softened'
    assert scaled.group_label == 'dough'


def test_entered_text_is_current_only_when_unscaled():
    assert by_id(cookies())['l-butter'].scaled_by == 1  # stored lines: the text is the quantity
    assert by_id(scale(cookies(), 1, leavening_ingredient_ids=LEAVENERS).recipe)['l-butter'].scaled_by == 1


def test_range_keeps_typed_text_and_scales_its_high_end():
    # "2-3 tbsp oil": quantity holds the high end, 3.
    recipe = replace(cookies(), steps=(), lines=(line('l-oil', 0, 3, 'tbsp', 'oil', text='2\u20133'),))
    scaled = by_id(scale(recipe, 2, leavening_ingredient_ids=LEAVENERS).recipe)['l-oil']
    assert scaled.quantity == approx(6)  # 3 tbsp x 2 = 6 tbsp (the range is now 4-6)
    assert scaled.quantity_text == '2\u20133'  # as typed; scaled_by says it is 2x out of date
    assert scaled.scaled_by == approx(2)


def test_scaling_a_scaled_recipe_compounds_scaled_by():
    once = scale(cookies(), 1.5, leavening_ingredient_ids=LEAVENERS).recipe
    twice = by_id(scale(once, 2, leavening_ingredient_ids=LEAVENERS).recipe)['l-butter']
    assert twice.quantity == approx(675)  # 225 g x 1.5 x 2 = 675 g
    assert twice.scaled_by == approx(3)  # 1.5 x 2 = 3, relative to the typed "225 g"
    assert twice.quantity_text == '225 g'


def test_item_size_is_carried_through():
    recipe = replace(cookies(), steps=(), lines=(line('l-eggs', 0, 2, 'egg', 'egg', item_size='l'),))
    scaled = by_id(scale(recipe, 2, leavening_ingredient_ids=LEAVENERS).recipe)['l-eggs']
    assert scaled.quantity == approx(4)  # 2 large eggs x 2 = 4 large eggs, still a count
    assert scaled.unit == 'egg'
    assert scaled.item_size == 'l'


def test_quantityless_line_is_unchanged_and_not_flagged():
    result = scale(cookies(), 2, leavening_ingredient_ids=LEAVENERS)
    assert by_id(result.recipe)['l-salt'] == by_id(cookies())['l-salt']  # "to taste" stays "to taste"
    assert not [f for f in result.flags if f.target_id == 'l-salt']


def test_recipe_fields_and_yield_scale():
    result = scale(cookies(), 1.5, leavening_ingredient_ids=LEAVENERS)
    original = cookies()
    assert result.factor == 1.5
    assert result.recipe.yield_quantity == approx(36)  # 24 cookies x 1.5 = 36 cookies
    assert result.recipe.yield_unit == 'cookies'
    assert result.recipe.yield_label is None
    assert result.recipe.id == original.id
    assert result.recipe.title == original.title
    assert [ln.id for ln in result.recipe.lines] == [ln.id for ln in original.lines]


def test_steps_are_unchanged():
    assert scale(cookies(), 3, leavening_ingredient_ids=LEAVENERS).recipe.steps == cookies().steps


def test_input_recipe_is_not_modified():
    original = cookies()
    snapshot = cookies()
    scale(original, 2, leavening_ingredient_ids=LEAVENERS)
    assert original == snapshot


def test_factor_one_changes_nothing_and_flags_nothing():
    result = scale(cookies(), 1, leavening_ingredient_ids=LEAVENERS)
    assert result.recipe == cookies()
    assert result.flags == ()


@pytest.mark.parametrize('factor', [0, -1, math.nan, math.inf])
def test_factor_must_be_positive_and_finite(factor):
    with pytest.raises(ValueError):
        scale(cookies(), factor, leavening_ingredient_ids=LEAVENERS)


# --- flags ---------------------------------------------------------------------------------


def test_fractional_count_is_scaled_and_flagged():
    result = scale(cookies(), 1.25, leavening_ingredient_ids=LEAVENERS)
    assert by_id(result.recipe)['l-eggs'].quantity == approx(2.5)  # 2 eggs x 1.25 = 2.5 eggs
    assert ScalingFlag(FlagTarget.LINE, 'l-eggs', FlagReason.FRACTIONAL_COUNT) in result.flags


def test_whole_count_is_not_flagged():
    result = scale(cookies(), 1.5, leavening_ingredient_ids=LEAVENERS)  # 2 eggs x 1.5 = 3 eggs
    assert not [f for f in result.flags if f.reason is FlagReason.FRACTIONAL_COUNT]


def test_count_that_is_whole_up_to_float_error_is_not_flagged():
    # 10 cookies so the yield stays whole too: 10 x 0.3 = 3 cookies.
    recipe = replace(cookies(), yield_quantity=10, steps=(), lines=(line('l-eggs', 0, 10, 'eggs', 'egg'),))
    result = scale(
        recipe, 0.1 * 3, leavening_ingredient_ids=LEAVENERS
    )  # 10 eggs x 0.3 = 3 eggs; in floats 3.0000000000000004
    assert by_id(result.recipe)['l-eggs'].quantity == approx(3)
    assert result.flags == ()


def test_bare_number_without_unit_is_a_count():
    recipe = replace(cookies(), steps=(), lines=(line('l-lemons', 0, 3, None, 'lemon', text='3'),))
    result = scale(recipe, 1.5, leavening_ingredient_ids=LEAVENERS)
    assert by_id(result.recipe)['l-lemons'].quantity == approx(4.5)  # 3 lemons x 1.5 = 4.5 lemons
    assert result.flags == (ScalingFlag(FlagTarget.LINE, 'l-lemons', FlagReason.FRACTIONAL_COUNT),)


def test_blank_unit_is_a_bare_count():
    recipe = replace(cookies(), steps=(), lines=(line('l-lemons', 0, 3, '  ', 'lemon', text='3'),))
    result = scale(recipe, 1.5, leavening_ingredient_ids=LEAVENERS)
    assert by_id(result.recipe)['l-lemons'].quantity == approx(4.5)  # 3 lemons x 1.5 = 4.5, not left unchanged
    assert result.flags == (ScalingFlag(FlagTarget.LINE, 'l-lemons', FlagReason.FRACTIONAL_COUNT),)


def eggs(text: str, high: float) -> Recipe:
    """A one-line recipe: a range of eggs; quantity holds the high end."""
    return replace(cookies(), steps=(), lines=(line('l-eggs', 0, high, 'egg', 'egg', text=text),))


@pytest.mark.parametrize(
    ('text', 'high', 'factor'),
    [
        ('1-2', 2, 1.5),  # 1-2 eggs x 1.5 = 1.5-3: the high end is whole, the low end is not
        ('1 to 2', 2, 1.5),  # same range in words
        ('1\u20132 large', 2, 1.5),  # en dash, with a size word after
        ('1/2-2', 2, 1.5),  # 1/2-2 eggs x 1.5 = 0.75-3
        ('\u00bd-1', 1, 3),  # 1/2-1 egg x 3 = 1.5-3
    ],
)
def test_counted_range_with_fractional_low_end_is_flagged(text, high, factor):
    result = scale(eggs(text, high), factor, leavening_ingredient_ids=LEAVENERS)
    assert by_id(result.recipe)['l-eggs'].quantity == approx(3)  # the high end is whole in every case
    assert result.flags == (ScalingFlag(FlagTarget.LINE, 'l-eggs', FlagReason.FRACTIONAL_COUNT),)


@pytest.mark.parametrize(
    ('text', 'high', 'factor'),
    [
        ('2-4', 4, 1.5),  # 2-4 eggs x 1.5 = 3-6: both whole
        ('1\u20132', 2, 2),  # 1-2 eggs x 2 = 2-4: both whole
        ('2\u20144', 4, 0.5),  # em dash; 2-4 x 0.5 = 1-2
        ('1 1/2-3', 3, 2),  # 1 1/2-3 x 2 = 3-6
        ('½-1', 1, 2),  # 1/2-1 x 2 = 1-2
        ('1½ to 3', 3, 2),  # 1 1/2 to 3 x 2 = 3-6
        ('2.5-3', 3, 2),  # 2.5-3 x 2 = 5-6
        ('1,5-2', 2, 2),  # decimal comma: 1.5-2 x 2 = 3-4
    ],
)
def test_counted_range_with_whole_ends_is_not_flagged(text, high, factor):
    result = scale(eggs(text, high), factor, leavening_ingredient_ids=LEAVENERS)
    assert by_id(result.recipe)['l-eggs'].quantity == approx(high * factor)
    assert result.flags == ()


def test_counted_range_low_end_uses_cumulative_factor():
    # 1-2 eggs x 2 = 2-4 (whole), then x 0.75 = 1.5-3: the low end comes from the typed 1 x 2 x 0.75.
    once = scale(eggs('1-2', 2), 2, leavening_ingredient_ids=LEAVENERS)
    assert once.flags == ()
    twice = scale(once.recipe, 0.75, leavening_ingredient_ids=LEAVENERS)
    assert by_id(twice.recipe)['l-eggs'].quantity == approx(3)  # 2 x 2 x 0.75 = 3
    assert twice.flags == (ScalingFlag(FlagTarget.LINE, 'l-eggs', FlagReason.FRACTIONAL_COUNT),)


@pytest.mark.parametrize('text', ['1,000-2,000', 'one to 2', '2 or 3-ish', 'a-2'])
def test_counted_range_that_cannot_be_read_is_flagged(text):
    # Can't tell where the low end lands, so say so rather than pass it as clean.
    result = scale(eggs(text, 2), 2, leavening_ingredient_ids=LEAVENERS)
    assert result.flags == (ScalingFlag(FlagTarget.LINE, 'l-eggs', FlagReason.UNREADABLE_RANGE),)


@pytest.mark.parametrize(
    ('quantity', 'unit', 'text'),
    [
        (2, 'cup', 'about 1-2 cups'),
        (1, 'cup', '.5-1'),
        (1, 'cup', '~1/2-1'),
        (300, 'g', 'roughly 250-300'),
        (2, 'tbsp', 'a-2'),
        # A low end above the high end: not a range anyone meant.
        (2, 'egg', '3-2'),
        (800, 'g', '1500-800'),
    ],
)
def test_unreadable_range_is_flagged_whatever_the_unit(quantity, unit, text):
    recipe = replace(cookies(), steps=(), lines=(line('l-x', 0, quantity, unit, 'x', text=text),))
    result = scale(recipe, 2, leavening_ingredient_ids=LEAVENERS)
    assert by_id(result.recipe)['l-x'].quantity == approx(quantity * 2)  # still scaled
    assert result.flags == (ScalingFlag(FlagTarget.LINE, 'l-x', FlagReason.UNREADABLE_RANGE),)


@pytest.mark.parametrize(
    ('quantity', 'unit', 'text', 'factor'),
    [
        (1.5, 'cup', '1-1/2 cups', 2),  # one and a half cups, not 1 to ½
        (2, 'cup', '1-1/2 - 2 cups', 2),
        (1.5, 'egg', '1-1/2', 2),  # 1½ eggs x 2 = 3: whole, and not a range 1-½ (2-1 after scaling)
        (300, 'g', '250g-300g', 1.5),
        (2, 'egg', '2-2', 1 / 3),  # equal ends stay equal through float error: 2/3-2/3 is fractional, not unreadable
    ],
)
def test_readable_ranges_and_mixed_numbers_are_not_unreadable(quantity, unit, text, factor):
    recipe = replace(cookies(), steps=(), lines=(line('l-x', 0, quantity, unit, 'x', text=text),))
    flags = scale(recipe, factor, leavening_ingredient_ids=LEAVENERS).flags
    assert ScalingFlag(FlagTarget.LINE, 'l-x', FlagReason.UNREADABLE_RANGE) not in flags


def test_hyphen_in_a_word_is_not_a_range():
    result = scale(eggs('2 extra-large', 2), 2, leavening_ingredient_ids=LEAVENERS)  # 2 x 2 = 4: whole, and no range
    assert result.flags == ()


def test_range_on_a_weight_is_not_checked():
    recipe = replace(cookies(), steps=(), lines=(line('l-flour', 0, 300, 'g', 'flour', text='250-300'),))
    assert (
        scale(recipe, 1.5, leavening_ingredient_ids=LEAVENERS).flags == ()
    )  # 375-450 g: fractional grams are fine anyway


def test_fractional_weight_is_not_flagged():
    recipe = replace(cookies(), steps=(), lines=(line('l-flour', 0, 125, 'g', 'flour'),))
    result = scale(recipe, 1.25, leavening_ingredient_ids=LEAVENERS)
    assert by_id(result.recipe)['l-flour'].quantity == approx(156.25)  # 125 g x 1.25 = 156.25 g
    assert result.flags == ()


def test_leavening_is_scaled_and_flagged():
    result = scale(cookies(), 2, leavening_ingredient_ids=LEAVENERS)
    assert by_id(result.recipe)['l-soda'].quantity == approx(2)  # 1 tsp x 2 = 2 tsp
    assert ScalingFlag(FlagTarget.LINE, 'l-soda', FlagReason.LEAVENING) in result.flags


def test_leavening_comes_from_the_ingredient_ids_given():
    recipe = replace(cookies(), steps=(), lines=(line('l-soda', 0, 1, 'tsp', 'baking soda', ingredient_id='i-soda'),))
    flagged = scale(recipe, 2, leavening_ingredient_ids={'i-soda'})
    assert flagged.flags == (ScalingFlag(FlagTarget.LINE, 'l-soda', FlagReason.LEAVENING),)
    assert by_id(flagged.recipe)['l-soda'].quantity == approx(2)  # 1 tsp x 2 = 2 tsp: still scaled
    # Same line, ingredient not in the set: not flagged, whatever its name says.
    assert scale(recipe, 2, leavening_ingredient_ids={'i-yeast'}).flags == ()
    assert scale(recipe, 2, leavening_ingredient_ids=()).flags == ()


def test_line_without_ingredient_id_is_not_leavening():
    recipe = replace(cookies(), steps=(), lines=(line('l-bp', 0, 1, 'tsp', 'baking powder'),))
    assert scale(recipe, 2, leavening_ingredient_ids=LEAVENERS).flags == ()


def test_leavening_ids_are_required():
    # No default, so a caller cannot silently skip the leavening check.
    with pytest.raises(TypeError):
        scale(cookies(), 2)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        scale_to_yield(cookies(), 36)  # type: ignore[call-arg]


def test_scale_to_yield_passes_leavening_on():
    result = scale_to_yield(cookies(), 48, leavening_ingredient_ids=LEAVENERS)  # 48 / 24 = 2
    assert ScalingFlag(FlagTarget.LINE, 'l-soda', FlagReason.LEAVENING) in result.flags


def one_line(free_text_line) -> Recipe:
    return replace(cookies(), steps=(), lines=(free_text_line,))


def test_a_free_text_unit_scales_like_a_count():
    recipe = one_line(line('l-tomatoes', 0, 2, 'cans', 'tomatoes', text='2'))
    result = scale(recipe, 2, leavening_ingredient_ids=LEAVENERS)
    # 2 cans x 2 = 4 cans: whole, so nothing to flag. The typed text and unit word are kept.
    assert result.recipe.lines == (replace(recipe.lines[0], quantity=4, scaled_by=2),)
    assert result.recipe.lines[0].normalised_quantity is None  # still no grams: a can never converts (rule 7)
    assert result.flags == ()


def test_a_free_text_range_scales_at_both_ends_and_flags_a_fractional_end():
    recipe = one_line(line('l-thyme', 0, 3, 'sprigs', 'thyme', text='2-3'))
    result = scale(recipe, 1.5, leavening_ingredient_ids=LEAVENERS)
    # 2-3 sprigs x 1.5: low 2 x 1.5 = 3, high 3 x 1.5 = 4.5, half a sprig: flagged as a count would be.
    assert result.recipe.lines[0].quantity == approx(4.5)
    assert result.recipe.lines[0].scaled_by == approx(1.5)
    assert result.flags == (ScalingFlag(FlagTarget.LINE, 'l-thyme', FlagReason.FRACTIONAL_COUNT),)


def test_half_a_free_text_unit_is_flagged():
    result = scale(one_line(line('l-dill', 0, 1, 'bunch', 'dill', text='1')), 0.5, leavening_ingredient_ids=LEAVENERS)
    assert result.recipe.lines[0].quantity == approx(0.5)  # 1 bunch x 0.5 = half a bunch
    assert result.flags == (ScalingFlag(FlagTarget.LINE, 'l-dill', FlagReason.FRACTIONAL_COUNT),)


def test_an_unreadable_free_text_range_is_scaled_and_flagged():
    recipe = one_line(line('l-thyme', 0, 3, 'sprigs', 'thyme', text='about 2-3'))
    result = scale(recipe, 2, leavening_ingredient_ids=LEAVENERS)
    assert result.recipe.lines[0].quantity == approx(6)  # the high end, 3 x 2; the low end cannot be read
    assert result.flags == (ScalingFlag(FlagTarget.LINE, 'l-thyme', FlagReason.UNREADABLE_RANGE),)


def test_an_amount_word_with_no_number_stays_as_typed():
    pinch = line('l-salt', 0, None, None, 'salt', text='a pinch')
    handful = line('l-herbs', 1, None, 'handful', 'herbs', text='a handful')
    recipe = replace(cookies(), steps=(), lines=(pinch, handful))
    result = scale(recipe, 2, leavening_ingredient_ids=LEAVENERS)
    assert result.recipe.lines == recipe.lines  # no quantity, nothing to multiply: still a pinch
    assert result.flags == ()


def test_tin_size_is_flagged_and_kept():
    recipe = replace(cookies(), tin_size='23 cm round', lines=(), steps=())
    result = scale(recipe, 2, leavening_ingredient_ids=LEAVENERS)
    assert result.recipe.tin_size == '23 cm round'
    assert result.flags == (ScalingFlag(FlagTarget.RECIPE, 'r-cookies', FlagReason.TIN_SIZE),)


def test_no_tin_no_tin_flag():
    assert not [
        f for f in scale(cookies(), 2, leavening_ingredient_ids=LEAVENERS).flags if f.reason is FlagReason.TIN_SIZE
    ]


def test_every_step_is_flagged():
    timed = Step(id='s-rest', position=0, text='Rest the dough.', duration_s=1800)
    heated = Step(id='s-oven', position=1, text='Heat the oven.', temperature=350, temperature_unit='F')
    text_only = Step(id='s-bake', position=2, text='Bake 30 min at 180 C.')  # time only in the text
    plain = Step(id='s-shape', position=3, text='Shape into balls.')
    recipe = replace(cookies(), lines=(), steps=(timed, heated, text_only, plain))
    result = scale(recipe, 2, leavening_ingredient_ids=LEAVENERS)
    assert result.recipe.steps == recipe.steps
    assert result.flags == (
        ScalingFlag(FlagTarget.STEP, 's-rest', FlagReason.STEP_NEEDS_REVIEW),
        ScalingFlag(FlagTarget.STEP, 's-oven', FlagReason.STEP_NEEDS_REVIEW),
        ScalingFlag(FlagTarget.STEP, 's-bake', FlagReason.STEP_NEEDS_REVIEW),
        ScalingFlag(FlagTarget.STEP, 's-shape', FlagReason.STEP_NEEDS_REVIEW),
    )


def test_all_flags_for_the_sample_in_order():
    result = scale(cookies(), 1.25, leavening_ingredient_ids=LEAVENERS)
    assert result.flags == (
        ScalingFlag(FlagTarget.LINE, 'l-eggs', FlagReason.FRACTIONAL_COUNT),  # 2 x 1.25 = 2.5
        ScalingFlag(FlagTarget.LINE, 'l-soda', FlagReason.LEAVENING),
        ScalingFlag(FlagTarget.STEP, 's-cream', FlagReason.STEP_NEEDS_REVIEW),
        ScalingFlag(FlagTarget.STEP, 's-mix', FlagReason.STEP_NEEDS_REVIEW),
        ScalingFlag(FlagTarget.STEP, 's-bake', FlagReason.STEP_NEEDS_REVIEW),
    )


def test_flags_for_looks_up_one_target():
    result = scale(cookies(), 1.25, leavening_ingredient_ids=LEAVENERS)
    assert result.flags_for('l-eggs') == (ScalingFlag(FlagTarget.LINE, 'l-eggs', FlagReason.FRACTIONAL_COUNT),)
    assert result.flags_for('l-butter') == ()


# --- step inputs -----------------------------------------------------------------------------


def test_step_inputs_carry_scaled_quantities():
    scaled = scale(cookies(), 1.5, leavening_ingredient_ids=LEAVENERS).recipe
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
    result = scale_to_yield(cookies(), 36, leavening_ingredient_ids=LEAVENERS)  # 36 / 24 = 1.5
    assert result.factor == approx(1.5)
    assert result.recipe.yield_quantity == approx(36)
    assert by_id(result.recipe)['l-butter'].quantity == approx(337.5)  # 225 g x 1.5


def test_target_yield_in_same_free_text_unit():
    result = scale_to_yield(
        cookies(), 12, 'Cookies', leavening_ingredient_ids=LEAVENERS
    )  # case and spacing ignored; 12 / 24 = 0.5
    assert result.factor == approx(0.5)
    assert result.recipe.yield_unit == 'cookies'


def test_target_yield_in_convertible_unit():
    dough = Recipe(id='r-dough', title='Dough', yield_quantity=1, yield_unit='kg', yield_label=None, lines=(), steps=())
    result = scale_to_yield(dough, 1500, 'g', leavening_ingredient_ids=LEAVENERS)  # 1500 g = 1.5 kg; 1.5 / 1 = 1.5
    assert result.factor == approx(1.5)
    assert result.recipe.yield_quantity == approx(1.5)  # still stated in the recipe's own unit, kg
    assert result.recipe.yield_unit == 'kg'


def test_target_yield_volume_to_volume():
    sauce = Recipe(
        id='r-sauce', title='Sauce', yield_quantity=2, yield_unit='cup', yield_label=None, lines=(), steps=()
    )
    # 2 US cups = 2 x 236.5882365 ml = 473.176473 ml; target 946.352946 ml -> factor 2
    assert scale_to_yield(sauce, 946.352946, 'ml', leavening_ingredient_ids=LEAVENERS).factor == approx(2)


def test_no_yield_raises():
    recipe = replace(cookies(), yield_quantity=None, yield_unit=None, yield_label='one tray')
    with pytest.raises(NoYieldError):
        scale_to_yield(recipe, 36, leavening_ingredient_ids=LEAVENERS)


def test_zero_yield_raises():
    with pytest.raises(NoYieldError):
        scale_to_yield(replace(cookies(), yield_quantity=0), 36, leavening_ingredient_ids=LEAVENERS)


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
        scale_to_yield(recipe, 36, target_unit, leavening_ingredient_ids=LEAVENERS)


@pytest.mark.parametrize(
    ('yield_quantity', 'yield_unit'),
    [
        (24, None),  # "makes 24" of what? The schema needs both or neither.
        (None, 'cookies'),
    ],
)
def test_yield_quantity_and_unit_come_together(yield_quantity, yield_unit):
    with pytest.raises(ValueError):
        Recipe(id='r-x', title='X', yield_quantity=yield_quantity, yield_unit=yield_unit)


def test_label_only_yield_is_valid_but_cannot_be_scaled_to():
    recipe = Recipe(id='r-x', title='X', yield_label='one tray')
    assert scale(recipe, 2, leavening_ingredient_ids=LEAVENERS).recipe.yield_label == 'one tray'
    with pytest.raises(NoYieldError):
        scale_to_yield(recipe, 2, 'trays', leavening_ingredient_ids=LEAVENERS)


def test_target_equal_to_yield_after_float_round_trip_is_a_no_op():
    sauce = Recipe(
        id='r-sauce',
        title='Sauce',
        yield_quantity=250,
        yield_unit='ml',
        tin_size='1 l jug',
        lines=(line('l-stock', 0, 200, 'ml', 'stock'),),
        steps=(Step(id='s-simmer', position=0, text='Simmer.', duration_s=600),),
    )
    # 1.0566882094325938 US cup x 236.5882365 ml = 250 ml, but 250.00000000000003 in floats:
    # the factor is 1 up to float error, so nothing changes and nothing is flagged.
    result = scale_to_yield(sauce, 1.0566882094325938, 'us_cup', leavening_ingredient_ids=LEAVENERS)
    assert result.factor == 1.0
    assert result.recipe == sauce
    assert result.flags == ()


@pytest.mark.parametrize('target', [0, -12, math.nan, math.inf])
def test_target_yield_must_be_positive_and_finite(target):
    with pytest.raises(ValueError):
        scale_to_yield(cookies(), target, leavening_ingredient_ids=LEAVENERS)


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
    assert imported <= {
        'dataclasses',
        'enum',
        'math',
        're',
        'unicodedata',
        'typing',
        'collections',
        'recipeasy',
        '__future__',
    }


# --- a yield in counted or free-text units ---------------------------------------------------------


def layers(yield_quantity: float, yield_unit: str) -> Recipe:
    """An invented sponge with no lines, tin or steps: only its yield can be flagged."""
    return Recipe(id='r-sponge', title='Sponge layers', yield_quantity=yield_quantity, yield_unit=yield_unit)


@pytest.mark.parametrize(
    ('yield_quantity', 'yield_unit', 'factor', 'expected'),
    [
        (2, 'layers', 1.25, 2.5),  # free text: 2 x 1.25 = 2.5 layers, half a layer to think about
        (12, 'pieces', 0.125, 1.5),  # a counted unit from the table: 12 x 0.125 = 1.5 pieces
        (3, ' ', 0.5, 1.5),  # a blank unit is a bare count, as on a line: 3 x 0.5 = 1.5
    ],
)
def test_counted_yield_that_is_not_whole_is_flagged_on_the_recipe(yield_quantity, yield_unit, factor, expected):
    result = scale(layers(yield_quantity, yield_unit), factor, leavening_ingredient_ids=LEAVENERS)
    assert result.recipe.yield_quantity == approx(expected)
    assert result.flags == (ScalingFlag(FlagTarget.RECIPE, 'r-sponge', FlagReason.FRACTIONAL_COUNT),)


@pytest.mark.parametrize(
    ('yield_quantity', 'yield_unit', 'factor'),
    [
        (2, 'layers', 1.5),  # 2 x 1.5 = 3 layers: whole
        (24, 'cookies', 0.1 * 5),  # 24 x 0.5 = 12; float noise in the factor is not a fraction
        (1, 'kg', 1.25),  # 1.25 kg is a weight, not a count: never flagged
        (2, 'cups', 1.25),  # nor is a volume
    ],
)
def test_whole_or_measured_yield_is_not_flagged(yield_quantity, yield_unit, factor):
    assert scale(layers(yield_quantity, yield_unit), factor, leavening_ingredient_ids=LEAVENERS).flags == ()


def test_yield_flag_comes_after_lines_and_before_the_tin():
    recipe = replace(
        layers(2, 'layers'),
        tin_size='20 cm round',
        lines=(line('l-eggs', 0, 3, 'egg', 'egg'),),
        steps=(Step(id='s-bake', position=0, text='Bake.'),),
    )
    result = scale(recipe, 1.25, leavening_ingredient_ids=LEAVENERS)
    assert result.flags == (
        ScalingFlag(FlagTarget.LINE, 'l-eggs', FlagReason.FRACTIONAL_COUNT),  # 3 x 1.25 = 3.75 eggs
        ScalingFlag(FlagTarget.RECIPE, 'r-sponge', FlagReason.FRACTIONAL_COUNT),  # 2.5 layers
        ScalingFlag(FlagTarget.RECIPE, 'r-sponge', FlagReason.TIN_SIZE),
        ScalingFlag(FlagTarget.STEP, 's-bake', FlagReason.STEP_NEEDS_REVIEW),
    )


# --- servings and a measured weight (#75) -------------------------------------------------------


def loaf(**fields) -> Recipe:
    """Invented sample: a fig loaf making 2 loaves, serving 8-10, weighed at 1200 g."""
    defaults = {
        'yield_quantity': 2,
        'yield_unit': 'loaves',
        'servings_low': 8,
        'servings_high': 10,
        'measured_weight_g': 1200,
    }
    return Recipe(id='r-loaf', title='Fig loaf', **(defaults | fields))


def test_servings_and_the_measured_weight_scale_with_the_factor():
    result = scale(loaf(), 1.5, leavening_ingredient_ids=LEAVENERS)
    # 8-10 servings x 1.5 = 12-15; 1200 g x 1.5 = 1800 g
    assert (result.recipe.servings_low, result.recipe.servings_high) == (approx(12), approx(15))
    assert result.recipe.measured_weight_g == approx(1800)


def test_scaled_servings_keep_their_fraction_for_display_to_round():
    result = scale(loaf(servings_high=None), 0.3, leavening_ingredient_ids=LEAVENERS)
    assert (result.recipe.servings_low, result.recipe.servings_high) == (approx(2.4), None)  # 8 x 0.3
    assert result.recipe.measured_weight_g == approx(360)  # 1200 x 0.3


def test_fractional_servings_are_not_flagged():
    # Display rounds servings down, so a fraction is never claimed; there is nothing for a cook to review.
    result = scale(loaf(), 0.3, leavening_ingredient_ids=LEAVENERS)  # 2 loaves x 0.3 = 0.6 loaves: flagged
    assert result.flags == (ScalingFlag(FlagTarget.RECIPE, 'r-loaf', FlagReason.FRACTIONAL_COUNT),)


def test_no_servings_and_no_measured_weight_stay_none():
    result = scale(cookies(), 2, leavening_ingredient_ids=LEAVENERS)
    assert (result.recipe.servings_low, result.recipe.servings_high, result.recipe.measured_weight_g) == (
        None,
        None,
        None,
    )


def test_a_measured_weight_out_of_range_raises():
    with pytest.raises(ScalingError):
        scale(loaf(measured_weight_g=1e308), 10, leavening_ingredient_ids=LEAVENERS)


@pytest.mark.parametrize(
    ('fields', 'amount', 'unit', 'expected'),
    [
        ({}, 1800, 'g', 1.5),  # 1800 g of a 1200 g loaf recipe yielding loaves
        ({}, 0.6, 'kg', 0.5),  # 600 g / 1200 g
        ({'yield_quantity': None, 'yield_unit': None, 'yield_label': 'two loaves'}, 300, 'g', 0.25),  # no yield
        ({'yield_quantity': 1, 'yield_unit': 'l'}, 2400, 'g', 2),  # a volume yield: 2400 / 1200
        ({'yield_quantity': 1, 'yield_unit': 'kg'}, 1500, 'g', 1.5),  # a weight yield comes first: 1500 / 1000
    ],
)
def test_a_target_weight_of_a_recipe_whose_yield_is_not_a_weight_uses_its_measured_weight(
    fields, amount, unit, expected
):
    result = scale_to_yield(loaf(**fields), amount, unit, leavening_ingredient_ids=LEAVENERS)
    assert result.factor == approx(expected)


def test_a_target_in_the_yields_own_unit_ignores_the_measured_weight():
    assert scale_to_yield(loaf(), 3, leavening_ingredient_ids=LEAVENERS).factor == approx(1.5)  # 3 / 2 loaves


@pytest.mark.parametrize('unit', ['ml', 'cup', 'slices'])
def test_a_target_volume_or_count_is_not_taken_from_the_measured_weight(unit):
    with pytest.raises(IncompatibleYieldError):
        scale_to_yield(loaf(), 500, unit, leavening_ingredient_ids=LEAVENERS)


def test_without_a_measured_weight_a_target_weight_of_a_counted_yield_is_still_refused():
    with pytest.raises(IncompatibleYieldError):
        scale_to_yield(loaf(measured_weight_g=None), 1800, 'g', leavening_ingredient_ids=LEAVENERS)
    with pytest.raises(NoYieldError):
        recipe = loaf(measured_weight_g=None, yield_quantity=None, yield_unit=None)
        scale_to_yield(recipe, 1800, 'g', leavening_ingredient_ids=LEAVENERS)
