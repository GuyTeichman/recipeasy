"""Patch format v1, extended in place by #76 (v1 is unreleased): a step body's inputs may carry a portion.

A stored step with no `portions` (every patch written before #76) still parses and means the whole of
each input. The base is an invented apricot slice; expected values are worked out by hand.
"""

from dataclasses import replace

import pytest

from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.patch import FORMAT_VERSION, StaleReason, apply, dump_operations, parse_operations
from recipeasy.domain.recipe import IngredientLine, Portion, Recipe, Step, validate_recipe
from recipeasy.domain.resolution import Library, resolve
from recipeasy.domain.scaling import FlagReason, FlagTarget, ScalingFlag, scale_resolved
from recipeasy.domain.variant import Variant


def uid(n: int) -> str:
    return f'00000000-0000-4000-8000-{n:012d}'


SLICE, JAM_ID = uid(1), uid(2)
JAM, OATS = uid(21), uid(22)
SPREAD, TOP, NEW_STEP = uid(31), uid(32), uid(33)

BASE = Recipe(
    id=SLICE,
    title='Apricot slice',
    lines=(
        IngredientLine(id=JAM, position=0, quantity=300, unit='g', ingredient_id=JAM_ID),
        IngredientLine(id=OATS, position=1, quantity=200, unit='g', ingredient_id=JAM_ID),
    ),
    steps=(
        Step(id=SPREAD, position=0, text='Spread half the jam.', input_line_ids=(JAM, OATS)),
        Step(id=TOP, position=1, text='Top with the rest.', input_line_ids=(JAM,), input_step_ids=(SPREAD,)),
    ),
)


def run(*raw_ops):
    return apply(BASE, parse_operations(list(raw_ops), FORMAT_VERSION), tags={}, variant_bases={})


def test_a_step_stored_without_portions_still_parses_and_uses_the_whole():
    # The form every stored patch had before #76.
    stored = [{'op': 'replace_step', 'step_id': SPREAD, 'step': {'text': 'Spread.', 'input_line_ids': [JAM]}}]
    result = apply(BASE, parse_operations(stored, 1), tags={}, variant_bases={})
    assert result.recipe.steps[0] == Step(id=SPREAD, position=0, text='Spread.', input_line_ids=(JAM,))
    assert dump_operations(parse_operations(stored, 1)) == stored  # and is stored back unchanged


def test_replace_and_add_step_carry_portions_by_input_id():
    result = run(
        {
            'op': 'replace_step',
            'step_id': SPREAD,
            'step': {
                'text': 'Spread a third of the jam.',
                'input_line_ids': [JAM, OATS],
                'portions': {
                    JAM: {'kind': 'fraction', 'value': 0.5},
                    OATS: {'kind': 'amount', 'value': 120.0, 'unit': 'g'},
                },
            },
        },
        {
            'op': 'add_step',
            'after_step_id': TOP,
            'step': {
                'id': NEW_STEP,
                'text': 'Crumble a quarter over.',
                'input_step_ids': [SPREAD],
                'portions': {SPREAD: {'kind': 'fraction', 'value': 0.25}},
            },
        },
    )
    assert result.stale == ()
    assert result.recipe.steps[0].portions == ((JAM, Portion('fraction', 0.5)), (OATS, Portion('amount', 120.0)))
    assert result.recipe.steps[2].portions == ((SPREAD, Portion('fraction', 0.25)),)


def test_a_portion_is_stored_as_given():
    raw = [
        {
            'op': 'replace_step',
            'step_id': TOP,
            'step': {
                'text': 'Top.',
                'input_line_ids': [JAM],
                'portions': {JAM: {'kind': 'amount', 'value': 150.0, 'unit': 'g'}},
            },
        }
    ]
    assert dump_operations(parse_operations(raw, 1)) == raw


def test_removing_a_line_drops_its_portion_with_the_input():
    replaced = {
        'op': 'replace_step',
        'step_id': SPREAD,
        'step': {
            'text': 'Spread.',
            'input_line_ids': [JAM, OATS],
            'portions': {JAM: {'kind': 'fraction', 'value': 0.5}, OATS: {'kind': 'fraction', 'value': 0.5}},
        },
    }
    result = run(replaced, {'op': 'remove_line', 'line_id': OATS})
    assert result.recipe.steps[0].input_line_ids == (JAM,)
    assert result.recipe.steps[0].portions == ((JAM, Portion('fraction', 0.5)),)


def test_removing_a_step_drops_later_portions_of_it():
    added = {
        'op': 'add_step',
        'after_step_id': TOP,
        'step': {
            'id': NEW_STEP,
            'text': 'Crumble.',
            'input_step_ids': [SPREAD],
            'portions': {SPREAD: {'kind': 'fraction', 'value': 0.25}},
        },
    }
    result = run(added, {'op': 'remove_step', 'step_id': SPREAD})
    assert result.recipe.steps[1].input_step_ids == ()
    assert result.recipe.steps[1].portions == ()


def refused(step_body: dict) -> InvalidFieldError:
    with pytest.raises(InvalidFieldError) as caught:
        parse_operations([{'op': 'replace_step', 'step_id': SPREAD, 'step': step_body}], 1)
    return caught.value


@pytest.mark.parametrize(
    'portion',
    [
        {'kind': 'fraction', 'value': 1.5},  # past the whole
        {'kind': 'fraction', 'value': 0},
        {'kind': 'amount', 'value': -1.0, 'unit': 'g'},
        {'kind': 'amount', 'value': 100.0},  # an amount names its unit, so it is never read in another one
        {'kind': 'fraction', 'value': 0.5, 'unit': None},  # a fraction has none
        {'kind': 'percent', 'value': 50.0},
        {'kind': 'fraction', 'value': '0.5'},  # strict: a string is no number
        {'kind': 'fraction', 'value': 0.5, 'unit': 'g'},  # a fraction has no unit
        {'kind': 'fraction', 'value': 0.5, 'per': 'g'},  # no unknown field
        {'kind': 'fraction'},
    ],
)
def test_a_bad_portion_is_refused(portion):
    error = refused({'text': 'Spread.', 'input_line_ids': [JAM], 'portions': {JAM: portion}})
    assert error.loc[:4] == ('operations', 0, 'replace_step', 'step')


def test_a_portion_must_be_for_one_of_the_steps_inputs():
    error = refused(
        {'text': 'Spread.', 'input_line_ids': [JAM], 'portions': {OATS: {'kind': 'fraction', 'value': 0.5}}}
    )
    assert 'not an input' in str(error)


def test_an_input_from_a_step_takes_a_fraction_only():
    error = refused(
        {
            'text': 'Top.',
            'input_step_ids': [SPREAD],
            'portions': {SPREAD: {'kind': 'amount', 'value': 100.0, 'unit': 'g'}},
        }
    )
    assert 'fraction' in str(error)


# ---- an amount keeps its meaning whatever the patch does to its line ----

MILK_BASE = Recipe(
    id=SLICE,
    title='Custard',
    lines=(IngredientLine(id=JAM, position=0, quantity_text='200', quantity=200, unit='g', ingredient_id=JAM_ID),),
    steps=(
        Step(
            id=SPREAD,
            position=0,
            text='Reserve 120 g of the milk.',
            input_line_ids=(JAM,),
            portions=((JAM, Portion('amount', 120.0)),),
        ),
    ),
)


def run_on_milk(*raw_ops):
    return apply(MILK_BASE, parse_operations(list(raw_ops), 1), tags={}, variant_bases={})


def milk_line(**fields):
    return {'op': 'replace_line', 'line_id': JAM, 'line': {'ingredient_id': JAM_ID, **fields}}


def test_a_stored_amount_is_put_in_the_resolved_lines_unit():
    # The step stores 4 oz; the base line is in grams: 4 x 28.349523125 g = 113.3980925 g
    result = run_on_milk(
        {
            'op': 'replace_step',
            'step_id': SPREAD,
            'step': {
                'text': 'Reserve 4 oz.',
                'input_line_ids': [JAM],
                'portions': {JAM: {'kind': 'amount', 'value': 4.0, 'unit': 'oz'}},
            },
        }
    )
    assert result.stale == ()
    ((_, portion),) = result.recipe.steps[0].portions
    assert portion.kind == 'amount'
    assert portion.value == pytest.approx(113.3980925)


def test_a_stored_amount_the_line_cannot_take_makes_the_step_stale():
    # 1 cup of a line in grams needs a density: never guessed
    step = {
        'text': 'Reserve a cup.',
        'input_line_ids': [JAM],
        'portions': {JAM: {'kind': 'amount', 'value': 1.0, 'unit': 'cup'}},
    }
    result = run_on_milk({'op': 'replace_step', 'step_id': SPREAD, 'step': step})
    assert [(s.missing_id, s.reason) for s in result.stale] == [(JAM, StaleReason.AMOUNT_NOT_CONVERTIBLE)]
    assert result.recipe.steps == MILK_BASE.steps


def test_replacing_a_line_with_another_unit_of_its_kind_converts_its_amounts():
    # 200 g -> 0.5 kg: the step's 120 g becomes 0.12 kg, not 120 kg
    result = run_on_milk(milk_line(quantity_text='0.5', quantity=0.5, unit='kg'))
    assert result.stale == ()
    assert result.recipe.steps[0].portions == ((JAM, Portion('amount', pytest.approx(0.12))),)
    validate_recipe(result.recipe)


def test_replacing_a_line_with_a_unit_its_amounts_cannot_take_is_stale():
    # grams to millilitres needs a density, so the 120 g cannot become 120 ml
    result = run_on_milk(milk_line(quantity_text='500', quantity=500, unit='ml'))
    assert [(s.index, s.missing_id, s.reason) for s in result.stale] == [(0, JAM, StaleReason.AMOUNT_NOT_CONVERTIBLE)]
    assert result.recipe == MILK_BASE
    validate_recipe(result.recipe)


def test_replacing_a_line_with_one_without_a_quantity_is_stale_while_a_step_takes_an_amount():
    result = run_on_milk(milk_line(quantity_text='to taste'))
    assert [s.reason for s in result.stale] == [StaleReason.AMOUNT_NOT_CONVERTIBLE]
    validate_recipe(result.recipe)


def test_replacing_a_line_in_the_same_unit_keeps_its_amounts():
    result = run_on_milk(milk_line(quantity_text='300', quantity=300, unit='g'))
    assert result.stale == ()
    assert result.recipe.steps[0].portions == ((JAM, Portion('amount', 120.0)),)


def test_rescaling_a_line_scales_its_amounts_too():
    # 200 g x 1.5 = 300 g; the step's 120 g x 1.5 = 180 g
    result = run_on_milk({'op': 'rescale_line', 'line_id': JAM, 'factor': 1.5})
    assert result.recipe.lines[0].quantity == 300
    assert result.recipe.steps[0].portions == ((JAM, Portion('amount', 180.0)),)


# ---- patch -> resolve -> validate -> scale ----


def test_a_variants_portions_resolve_to_a_valid_recipe_and_are_flagged_on_it():
    # The variant swaps 200 g milk for 0.25 kg and adds a step taking 0.2 kg of it. The base step's
    # 120 g becomes 0.12 kg; 0.12 + 0.2 = 0.32 kg of a 0.25 kg line: 128 %, over-used.
    ops = parse_operations(
        [
            milk_line(quantity_text='0.25', quantity=0.25, unit='kg'),
            {
                'op': 'add_step',
                'after_step_id': SPREAD,
                'step': {
                    'id': NEW_STEP,
                    'text': 'Warm 200 g for the glaze.',
                    'input_line_ids': [JAM],
                    'portions': {JAM: {'kind': 'amount', 'value': 200.0, 'unit': 'g'}},
                },
            },
        ],
        1,
    )
    library = Library(
        recipe={SLICE: MILK_BASE}.get,
        variant={}.__getitem__,
        ingredient={JAM_ID: Ingredient(JAM_ID, 'Milk')}.get,
        tags={},
        variant_bases={},
    )
    tree = resolve(MILK_BASE, Variant(id=uid(61), base_recipe_id=SLICE, name='Richer', operations=ops), library)
    assert tree.stale == ()
    validate_recipe(tree.recipe)
    assert [portions for step in tree.recipe.steps for portions in step.portions] == [
        (JAM, Portion('amount', pytest.approx(0.12))),
        (JAM, Portion('amount', pytest.approx(0.2))),
    ]
    # Doubled, each amount doubles with its line: 0.24 and 0.4 kg; still over-used, flagged on the resolved recipe.
    scaled = scale_resolved(tree, 2.0, leavening_ingredient_ids=())
    assert [p for step in scaled.recipe.steps for _, p in step.portions] == [
        Portion('amount', pytest.approx(0.24)),
        Portion('amount', pytest.approx(0.4)),
    ]
    assert ScalingFlag(FlagTarget.LINE, JAM, FlagReason.PORTION_OVERUSED) in scaled.flags


# ---- an amount a patch would push out of range is stale, never stored ----


def milk_base_taking(amount):
    step = replace(MILK_BASE.steps[0], portions=((JAM, Portion('amount', amount)),))
    return replace(MILK_BASE, steps=(step,))


def run_on(base, *raw_ops):
    return apply(base, parse_operations(list(raw_ops), 1), tags={}, variant_bases={})


@pytest.mark.parametrize(
    ('amount', 'factor'),
    [
        (5e-324, 0.5),  # the smallest float, halved, is 0: no amount
        (1e307, 1000.0),  # an over-used amount whose line still fits: 1e310 is past a float
    ],
)
def test_rescaling_an_amount_out_of_range_is_stale(amount, factor):
    base = milk_base_taking(amount)
    result = run_on(base, {'op': 'rescale_line', 'line_id': JAM, 'factor': factor})
    assert [(s.missing_id, s.reason) for s in result.stale] == [(JAM, StaleReason.OUT_OF_RANGE)]
    assert result.recipe == base
    validate_recipe(result.recipe)


def test_converting_an_amount_out_of_range_is_stale():
    # 1e306 g is 1e309 mg: past a float
    base = milk_base_taking(1e306)
    result = run_on(base, milk_line(quantity_text='200000', quantity=200000, unit='mg'))
    assert [(s.missing_id, s.reason) for s in result.stale] == [(JAM, StaleReason.OUT_OF_RANGE)]
    assert result.recipe == base


def test_a_stored_amount_out_of_range_in_the_lines_unit_is_stale():
    # 1e306 kg is 1e309 g
    step = {
        'text': 'Reserve it.',
        'input_line_ids': [JAM],
        'portions': {JAM: {'kind': 'amount', 'value': 1e306, 'unit': 'kg'}},
    }
    result = run_on_milk({'op': 'replace_step', 'step_id': SPREAD, 'step': step})
    assert [(s.missing_id, s.reason) for s in result.stale] == [(JAM, StaleReason.OUT_OF_RANGE)]
    assert result.recipe.steps == MILK_BASE.steps
