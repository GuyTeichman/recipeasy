"""Portions of a step input (#76): validation, reading typed text, over-use, and the share shown in a step.

Every expected value is worked out by hand in a comment next to it, not taken from the code.
Sample recipes are invented.
"""

from dataclasses import replace
from fractions import Fraction

import pytest

from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.portions import (
    OVERUSE_TOLERANCE,
    fraction_text,
    overused_inputs,
    portion_share,
    portion_text,
    read_portion,
)
from recipeasy.domain.ranges import quantity_from_text
from recipeasy.domain.recipe import IngredientLine, Portion, Recipe, Step, validate_recipe
from recipeasy.domain.scaling import FlagReason, FlagTarget, ScalingFlag, scale, scale_tree

HALF = Portion('fraction', 0.5)


def line(line_id='l-jam', quantity=200.0, unit='g', **fields):
    return IngredientLine(id=line_id, position=0, quantity=quantity, unit=unit, ingredient_id='i-jam', **fields)


def step(step_id, position, **fields):
    return Step(id=step_id, position=position, text='Spread.', **fields)


def recipe(lines, steps):
    return Recipe(id='r-slice', title='Damson slice', lines=tuple(lines), steps=tuple(steps))


# ---- the step ----


def test_a_step_gives_the_portion_of_each_input_by_id():
    spread = step('s1', 0, input_line_ids=('l-jam', 'l-oats'), portions=(('l-jam', HALF),))
    assert spread.portion('l-jam') == HALF
    assert spread.portion('l-oats') is None  # no portion: the whole


def test_dropping_an_input_drops_its_portion_too():
    spread = step('s1', 0, input_line_ids=('l-jam', 'l-oats'), portions=(('l-jam', HALF),))
    assert spread.without_input('l-jam') == step('s1', 0, input_line_ids=('l-oats',))
    top = step('s2', 1, input_step_ids=('s1',), portions=(('s1', HALF),))
    assert top.without_input('s1') == step('s2', 1)


# ---- validation ----


def test_a_recipe_with_portions_passes():
    validate_recipe(
        recipe(
            [line()],
            [
                step('s1', 0, input_line_ids=('l-jam',), portions=(('l-jam', Portion('amount', 120.0)),)),
                step(
                    's2',
                    1,
                    input_line_ids=('l-jam',),
                    input_step_ids=('s1',),
                    portions=(('s1', Portion('fraction', 1.0)),),
                ),
            ],
        )
    )


def invalid(steps, lines=None) -> InvalidFieldError:
    with pytest.raises(InvalidFieldError) as caught:
        validate_recipe(recipe(lines or [line()], steps))
    return caught.value


def test_a_portion_must_be_for_one_of_the_steps_inputs():
    error = invalid([step('s1', 0, portions=(('l-jam', HALF),))])
    assert error.loc == ('steps', 0, 'portions', 0)


def test_an_input_has_one_portion():
    error = invalid([step('s1', 0, input_line_ids=('l-jam',), portions=(('l-jam', HALF), ('l-jam', HALF)))])
    assert error.loc == ('steps', 0, 'portions', 1)


@pytest.mark.parametrize('value', [0.0, -0.5, 1.5, float('nan'), float('inf')])
def test_a_fraction_is_above_zero_and_at_most_the_whole(value):
    error = invalid([step('s1', 0, input_line_ids=('l-jam',), portions=(('l-jam', Portion('fraction', value)),))])
    assert error.loc == ('steps', 0, 'portions', 0, 'value')


@pytest.mark.parametrize('value', [0.0, float('inf')])
def test_an_amount_is_above_zero_and_finite(value):
    error = invalid([step('s1', 0, input_line_ids=('l-jam',), portions=(('l-jam', Portion('amount', value)),))])
    assert error.loc == ('steps', 0, 'portions', 0, 'value')


def test_an_input_from_a_step_takes_a_fraction_only():
    error = invalid(
        [
            step('s1', 0, input_line_ids=('l-jam',)),
            step('s2', 1, input_step_ids=('s1',), portions=(('s1', Portion('amount', 100.0)),)),
        ]
    )
    assert error.loc == ('steps', 1, 'portions', 0, 'kind')


def test_an_amount_needs_a_line_with_a_quantity():
    error = invalid(
        [step('s1', 0, input_line_ids=('l-jam',), portions=(('l-jam', Portion('amount', 1.0)),))],
        lines=[line(quantity=None, unit=None, quantity_text='to taste')],
    )
    assert error.loc == ('steps', 0, 'portions', 0, 'kind')


# ---- reading typed text ----

LOC = ('steps', 0, 'portions', 0)


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('½', 0.5),
        ('1/3', 1 / 3),
        (' 3/4 ', 0.75),
        ('1', 1.0),  # the whole
        ('0.25', 0.25),
    ],
)
def test_a_number_alone_is_a_fraction(text, expected):
    assert read_portion(text, line(), LOC) == Portion('fraction', pytest.approx(expected))


def test_a_fraction_of_an_earlier_step():
    assert read_portion('½', None, LOC) == HALF


def test_an_amount_in_the_lines_own_unit_is_kept():
    assert read_portion('120 g', line(), LOC) == Portion('amount', 120.0)


def test_an_amount_in_another_unit_of_the_same_kind_is_converted_to_the_lines():
    # ½ US cup = 4 US fl oz = 4 x 29.5735295625 ml = 118.29411825 ml
    assert read_portion('½ cup', line(quantity=500.0, unit='ml'), LOC) == Portion('amount', pytest.approx(118.29411825))
    # 0.25 kg = 250 g
    assert read_portion('1 cup 2 tbsp', line(quantity=2.0, unit='cups'), LOC) == Portion('amount', 1.125)  # 2/16
    assert read_portion('0.25 kg', line(quantity=1.0, unit='kg'), LOC) == Portion('amount', 0.25)
    assert read_portion('100 g', line(quantity=1.0, unit='kg'), LOC) == Portion('amount', pytest.approx(0.1))


def test_a_unit_spelt_another_way_is_the_same_unit():
    # The line says "cups", the portion "cup": both are the US cup, so no conversion.
    assert read_portion('½ cup', line(quantity=2.0, unit='cups'), LOC) == Portion('amount', 0.5)


def test_a_bare_count_takes_an_amount_in_a_count_unit():
    eggs = line('l-eggs', quantity=3.0, unit=None)
    assert read_portion('2 eggs', eggs, LOC) == Portion('amount', 2.0)
    assert read_portion('1 piece', eggs, LOC) == Portion('amount', 1.0)


def test_a_free_text_unit_matches_itself_only():
    sprigs = line('l-thyme', quantity=6.0, unit='sprigs')
    assert read_portion('2 Sprigs', sprigs, LOC) == Portion('amount', 2.0)
    with pytest.raises(InvalidFieldError) as caught:
        read_portion('2 leaves', sprigs, LOC)
    assert caught.value.loc == (*LOC, 'text')


def test_a_multiple_line_takes_an_amount_in_batches():
    filling = IngredientLine(id='l-fill', position=0, quantity=2.0, unit='x', sub_recipe_id='r-fill')
    assert read_portion('1 batch', filling, LOC) == Portion('amount', 1.0)
    assert read_portion('½', filling, LOC) == HALF


@pytest.mark.parametrize(
    ('text', 'portion_line', 'message'),
    [
        ('', line(), 'gives no amount'),
        ('a little', line(), 'gives no amount'),
        ('1-2', line(), 'range'),
        ('0', line(), 'above zero'),
        ('1,000', line(), 'write 1000, or 1 for the decimal'),
        ('1.125 g', line(), 'write 1125, or 1.1250 for the decimal'),
        ('2', line(), 'at most 1'),  # a bare number is a fraction
        ('½ cup', line(), "can't be converted"),  # cups of a line in grams: no density guessed
        ('2 cloves', line('l-eggs', quantity=3.0, unit='eggs'), "can't be converted"),  # a clove is never an egg
        ('100 g', None, 'fraction'),  # an earlier step's output has no amount
        ('1 tsp', line(quantity=None, unit=None, quantity_text='to taste'), 'fraction'),
    ],
)
def test_text_that_gives_no_portion_is_refused_on_the_text(text, portion_line, message):
    with pytest.raises(InvalidFieldError, match=message) as caught:
        read_portion(text, portion_line, LOC)
    assert caught.value.loc == (*LOC, 'text')


# ---- the portion as text, to edit again ----


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        (0.5, '½'),
        (1 / 3, '⅓'),
        (2 / 3, '⅔'),
        (0.125, '⅛'),
        (0.75, '¾'),
        (1.0, '1'),
        (0.4, '0.4'),
        (1 / 6, '0.167'),  # shown to 3 significant digits
        (1e-5, '0.00001'),  # never an exponent
    ],
)
def test_a_fraction_reads_as_a_kitchen_fraction_where_there_is_one(value, expected):
    assert fraction_text(value) == expected


def test_a_portion_reads_back_as_text_its_reader_takes():
    assert portion_text(HALF, line()) == '½'
    assert portion_text(Portion('amount', 0.5), line(quantity=2.0, unit='cups')) == '½ cups'
    assert portion_text(Portion('amount', 120.0), line()) == '120 g'
    assert portion_text(Portion('amount', 2.0), line('l-eggs', quantity=3.0, unit=None)) == '2 pieces'
    assert portion_text(Portion('amount', 1.0), line('l-eggs', quantity=3.0, unit=None)) == '1 piece'
    for portion, portion_line in [
        (HALF, line()),
        (Portion('amount', 120.0), line()),
        (Portion('amount', 2.0), line('l-eggs', quantity=3.0, unit=None)),
        (Portion('amount', 0.5), line(quantity=2.0, unit='cups')),
    ]:
        assert read_portion(portion_text(portion, portion_line), portion_line, LOC) == portion


# ---- over-use ----


def jam_slice(*portions_by_step):
    """A recipe whose steps each use the 200 g of jam, with the given portion (None for no portion)."""
    steps = [
        step(f's{i}', i, input_line_ids=('l-jam',), portions=() if portion is None else (('l-jam', portion),))
        for i, portion in enumerate(portions_by_step)
    ]
    return recipe([line()], steps)


def test_portions_up_to_the_whole_are_not_overused():
    # ½ + ½ = 1; ¼ + 100 g of 200 g = 0.25 + 0.5 = 0.75; a step with no portion takes what is left
    assert overused_inputs(jam_slice(HALF, HALF)) == ((), ())
    assert overused_inputs(jam_slice(Portion('fraction', 0.25), Portion('amount', 100.0), None)) == ((), ())


def test_portions_past_the_whole_are_overused():
    # ½ + ⅔ = 7/6, past 1.01
    assert overused_inputs(jam_slice(HALF, Portion('fraction', 2 / 3))) == (('l-jam',), ())
    # 150 g + 100 g = 250 g of 200 g = 1.25
    assert overused_inputs(jam_slice(Portion('amount', 150.0), Portion('amount', 100.0))) == (('l-jam',), ())
    # one amount larger than the line: 250 g of 200 g
    assert overused_inputs(jam_slice(Portion('amount', 250.0))) == (('l-jam',), ())


def test_rounding_within_one_percent_is_not_overuse():
    # ⅓ + ⅓ + 0.34 = 1.00667, within 1.01; 202 g of 200 g = 1.01 exactly, not past it
    assert OVERUSE_TOLERANCE == 0.01
    assert overused_inputs(
        jam_slice(Portion('fraction', 1 / 3), Portion('fraction', 1 / 3), Portion('fraction', 0.34))
    ) == ((), ())
    assert overused_inputs(jam_slice(Portion('amount', 202.0))) == ((), ())
    # 203 g of 200 g = 1.015
    assert overused_inputs(jam_slice(Portion('amount', 203.0))) == (('l-jam',), ())


def test_an_amount_of_a_line_with_no_quantity_cannot_be_overuse():
    salt = line(quantity=None, unit=None, quantity_text='to taste')
    slice_ = replace(jam_slice(Portion('amount', 5.0), Portion('amount', 5.0)), lines=(salt,))
    assert overused_inputs(slice_) == ((), ())


def test_fractions_of_an_earlier_step_past_the_whole_are_overused():
    # step 0's output: ¾ to step 1 and ½ to step 2 = 1.25
    slice_ = recipe(
        [line()],
        [
            step('s0', 0, input_line_ids=('l-jam',)),
            step('s1', 1, input_step_ids=('s0',), portions=(('s0', Portion('fraction', 0.75)),)),
            step('s2', 2, input_step_ids=('s0',), portions=(('s0', HALF),)),
        ],
    )
    assert overused_inputs(slice_) == ((), ('s0',))


def test_overused_lines_and_steps_come_in_recipe_order():
    lines = [line('l-a'), line('l-b')]
    over = Portion('fraction', 0.6)
    slice_ = recipe(
        lines,
        [
            step('s0', 0, input_line_ids=('l-b', 'l-a'), portions=(('l-b', over), ('l-a', over))),
            step(
                's1', 1, input_line_ids=('l-b', 'l-a'), input_step_ids=('s0',), portions=(('l-b', over), ('l-a', over))
            ),
        ],
    )
    assert overused_inputs(slice_) == (('l-a', 'l-b'), ())


# ---- the share a step uses, to show ----


def test_a_fraction_takes_that_share_of_the_line_as_scaled():
    # 200 g scaled x 1.5 = 300 g; ½ of it = 150 g
    scaled = line(quantity=300.0, scaled_by=1.5, normalised_quantity=300.0, normalised_unit='g')
    share = portion_share(scaled, HALF)
    assert (share.quantity, share.normalised_quantity, share.scaled_by) == (150.0, 150.0, 0.75)


def test_a_fraction_of_a_range_is_a_range():
    # "2-3 cups": ⅓ of it reads, through scaled_by, ⅔ to 1 cup
    cups = line(quantity=3.0, unit='cups', quantity_text='2-3')
    share = portion_share(cups, Portion('fraction', 1 / 3))
    assert share.quantity == pytest.approx(1.0)
    assert share.scaled_by == pytest.approx(1 / 3)
    assert share.quantity_text == '2-3'


def test_an_amount_is_that_amount_with_no_range():
    # 300 ml of a "2-3 cups" line... in its unit: 1 cup of the 3 the line holds, so a third of its millilitres
    cups = line(quantity=3.0, unit='cups', quantity_text='2-3', normalised_quantity=709.76, normalised_unit='ml')
    share = portion_share(cups, Portion('amount', 1.0))
    assert share.quantity == 1.0
    assert share.normalised_quantity == pytest.approx(709.76 / 3)
    assert share.quantity_text is None


def test_a_line_with_no_quantity_has_no_share_to_show():
    assert portion_share(line(quantity=None, unit=None), HALF) is None


# ---- scaling ----


def test_scaling_scales_an_amount_and_keeps_a_fraction():
    # x 1.5: 120 g -> 180 g; ½ stays ½
    slice_ = recipe(
        [line(), line('l-oats', quantity=100.0)],
        [
            step(
                's1',
                0,
                input_line_ids=('l-jam', 'l-oats'),
                portions=(('l-jam', Portion('amount', 120.0)), ('l-oats', HALF)),
            )
        ],
    )
    scaled = scale(slice_, 1.5, leavening_ingredient_ids=()).recipe
    assert scaled.steps[0].portions == (('l-jam', Portion('amount', 180.0)), ('l-oats', HALF))


def test_the_tree_flags_overused_lines_and_steps_at_any_scale():
    slice_ = recipe(
        [line()],
        [
            step('s0', 0, input_line_ids=('l-jam',), portions=(('l-jam', Portion('amount', 150.0)),)),
            step('s1', 1, input_line_ids=('l-jam',), input_step_ids=('s0',), portions=(('l-jam', HALF), ('s0', HALF))),
            step('s2', 2, input_step_ids=('s0',), portions=(('s0', Portion('fraction', 0.75)),)),
        ],
    )
    # jam: 150 g of 200 g + ½ = 1.25; step 0's output: ½ + ¾ = 1.25
    overused = [
        ScalingFlag(FlagTarget.LINE, 'l-jam', FlagReason.PORTION_OVERUSED),
        ScalingFlag(FlagTarget.STEP, 's0', FlagReason.PORTION_OVERUSED),
    ]
    unscaled = scale_tree(slice_, 1.0, {}.__getitem__, leavening_ingredient_ids=())
    assert list(unscaled.flags) == overused
    doubled = scale_tree(slice_, 2.0, {}.__getitem__, leavening_ingredient_ids=())
    assert [f for f in doubled.flags if f.reason is FlagReason.PORTION_OVERUSED] == overused
    # lines first, then steps, as every flag list is ordered
    assert doubled.flags.index(overused[0]) < doubled.flags.index(overused[1])


def test_an_amount_of_a_free_text_line_scales_with_it():
    # "2 cans" x 2 = 4 cans, so the step's 1 can of it is 1 x 2 = 2 cans.
    cans = line('l-cans', quantity=2.0, unit='cans', quantity_text='2')
    grams = line('l-jam')
    slice_ = recipe(
        [cans, grams],
        [
            step(
                's1',
                0,
                input_line_ids=('l-cans', 'l-jam'),
                portions=(('l-cans', Portion('amount', 1.0)), ('l-jam', Portion('amount', 50.0))),
            )
        ],
    )
    scaled = scale(slice_, 2.0, leavening_ingredient_ids=()).recipe
    # and the jam as always: 50 g x 2 = 100 g
    assert scaled.steps[0].portions == (('l-cans', Portion('amount', 2.0)), ('l-jam', Portion('amount', 100.0)))


# ---- portion text round-trips exactly ----


@pytest.mark.parametrize(
    ('portion', 'portion_line'),
    [
        (Portion('fraction', 1e-5), line()),
        (Portion('fraction', 0.12345), line()),
        (Portion('fraction', 1 / 3), line()),
        (Portion('fraction', 1 / 7), line()),
        (Portion('amount', 1.125), line()),  # "1.125" alone would read as 1125 or 1.125
        (Portion('amount', 12345.678), line(quantity=20000.0)),
        (Portion('amount', 1e-5), line()),
        (Portion('amount', 1 + 1 / 3), line(quantity=3.0, unit='cups')),
    ],
)
def test_portion_text_reads_back_to_exactly_the_same_portion(portion, portion_line):
    text = portion_text(portion, portion_line)
    assert 'e' not in text.split(' ')[0].lower()  # never an exponent
    assert read_portion(text, portion_line, LOC) == portion


@pytest.mark.parametrize(
    ('typed', 'portion_line'),
    [
        ('1 tsp', line(quantity=3.0, unit='tbsp')),  # a third of a tbsp, in float
        ('⅛ tsp', line(quantity=1.0, unit='gal')),  # 1/768 gal
        ('1 fl oz', line(quantity=2.0, unit='cups')),
        ('1 oz', line(quantity=1.0, unit='kg')),
    ],
)
def test_a_converted_amount_reads_back_to_exactly_the_same_portion(typed, portion_line):
    portion = read_portion(typed, portion_line, LOC)
    assert read_portion(portion_text(portion, portion_line), portion_line, LOC) == portion


def test_many_values_read_back_exactly():
    import random

    rng = random.Random(76)
    for _ in range(500):
        fraction = Portion('fraction', rng.uniform(1e-6, 1.0))
        amount = Portion('amount', 10 ** rng.uniform(-6, 5))
        assert read_portion(portion_text(fraction, line()), line(), LOC) == fraction
        assert read_portion(portion_text(amount, line()), line(), LOC) == amount


def test_exponent_text_is_refused_for_what_it_is():
    with pytest.raises(InvalidFieldError, match='exponent') as caught:
        read_portion('1e-05', line(), LOC)
    assert caught.value.loc == (*LOC, 'text')


def test_a_free_text_unit_spelled_another_way_is_refused_with_the_lines_spelling():
    sprigs = line('l-thyme', quantity=6.0, unit='sprigs')
    with pytest.raises(InvalidFieldError, match="the line says 'sprigs'"):
        read_portion('1 sprig', sprigs, LOC)


def test_over_use_measures_an_amount_against_a_ranges_high_end():
    # "2-3 cups" has quantity 3 (its high end): 2 cups + ⅓ = 2/3 + 1/3 = 1, within the whole
    cups = line('l-milk', quantity=3.0, unit='cups', quantity_text='2-3')
    steps = [
        step('s1', 0, input_line_ids=('l-milk',), portions=(('l-milk', Portion('amount', 2.0)),)),
        step('s2', 1, input_line_ids=('l-milk',), portions=(('l-milk', Portion('fraction', 1 / 3)),)),
    ]
    assert overused_inputs(recipe([cups], steps)) == ((), ())


@pytest.mark.parametrize('unit', ['cup', 'cups', 'oz', 'tbsp', 'kg', 'lb'])
@pytest.mark.parametrize('typed', ['1⅛', '3⅝', '1⅔', '0.3', '2.75'])
def test_an_amount_in_the_lines_own_unit_is_taken_as_typed(unit, typed):
    # "1⅛ cup" of a cup line is 1 + 0.125 = 1.125 exactly, never converted through millilitres and back
    portion_line = line(quantity=4.0, unit=unit)
    portion = read_portion(f'{typed} {unit}', portion_line, LOC)
    assert portion.value == quantity_from_text(typed)
    assert read_portion(portion_text(portion, portion_line), portion_line, LOC) == portion


def test_amounts_in_kitchen_units_read_back_exactly():
    import random

    rng = random.Random(112)
    for unit in ('cup', 'oz', 'tbsp', 'kg'):
        portion_line = line(quantity=1000.0, unit=unit)
        for value in [1.125, 3.625, *(round(rng.uniform(0.01, 500), rng.randint(0, 6)) for _ in range(200))]:
            portion = Portion('amount', value)
            text = portion_text(portion, portion_line)
            assert read_portion(text, portion_line, LOC) == portion, text


@pytest.mark.parametrize('whole', range(21))
@pytest.mark.parametrize('char', ['⅓', '⅔', '⅛', '¾'])
def test_a_kitchen_fraction_reads_back_both_ways(whole, char):
    typed = f'{whole or ""}{char}'
    reading = quantity_from_text(typed)
    if reading > 1:
        amount = Portion('amount', reading)
        assert portion_text(amount, line()) == f'{typed} g'  # text -> value -> the same text
        assert read_portion(portion_text(amount, line()), line(), LOC) == amount
    # value -> text -> the same value, for the true fraction too (one ulp from the reader's sum)
    for value in {reading, whole + float(Fraction(char_value(char)))}:
        if value > 1:
            stored = Portion('amount', value)
            assert read_portion(portion_text(stored, line()), line(), LOC) == stored
        else:
            stored = Portion('fraction', value)
            assert read_portion(portion_text(stored, line()), line(), LOC) == stored


def char_value(char):
    return {'⅓': '1/3', '⅔': '2/3', '⅛': '1/8', '¾': '3/4'}[char]


@pytest.mark.parametrize(
    ('text', 'unit', 'amount'),
    [
        ('1 pint 5 fl oz', 'uk_pint', 1.25),  # 20 fl oz to a UK pint
        ('1 pint 4 fl oz', 'us_pint', 1.25),  # 16 to a US one
        ('1 cup 2 tbsp', 'il_cup', 1.125),  # 240 ml and 2 x 15
        ('1 pint 5 fl oz (700 ml)', 'uk_pint', 1.25),
        ('1/2 pint', 'uk_pint', 0.5),
        ('2 cups', 'il_cup', 2),
        ('1/2 us cup', 'uk_cup', 0.5 * 236.5882365 / 284.130625),  # named: the US one
        ('0.5 us_cup', 'uk_cup', 0.5 * 236.5882365 / 284.130625),
    ],
)
def test_a_portion_is_read_in_the_measures_of_its_line(text, unit, amount):
    portion = read_portion(text, line(quantity=3.0, unit=unit), LOC)
    assert (portion.kind, portion.value) == ('amount', pytest.approx(amount, rel=1e-6))
