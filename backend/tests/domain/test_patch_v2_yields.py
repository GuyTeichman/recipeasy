"""Patch format v2's yields (#287, ADR-0007): a variant's own main yield and extra yields.

The base is an invented vanilla sponge baked as two layers, with an extra yield of 18 cupcakes; the variant bakes it as
24 cupcakes. Expected values are worked out by hand from the plan on #287, not read from the code.
"""

from dataclasses import replace

import pytest

from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.patch import (
    FORMAT_VERSION,
    SetMeta,
    apply,
    count_changes,
    dump_operations,
    meta_overrides,
    parse_operations,
    version_needed,
)
from recipeasy.domain.recipe import ExtraYield, Recipe, validate_yields


def uid(n: int) -> str:
    return f'00000000-0000-4000-8000-{n:012d}'


BASE = Recipe(
    id=uid(1),
    title='Vanilla sponge',
    description='A light sponge for layering.',
    yield_quantity=2,
    yield_unit='layers',
    extra_yields=(ExtraYield(quantity=18, unit='cupcakes', tin='muffin tin'),),
    tin_size='20 cm round',
    notes='Cool in the tin for 10 minutes.',
    work_time_s=1200,
    total_time_s=3000,
    complexity=3,
    servings_low=8,
    servings_high=10,
    measured_weight_g=900,
)

# The plan's example (#287, section 2), written out literally.
CUPCAKES = {
    'op': 'set_meta',
    'yield_quantity': 24,
    'yield_unit': 'cupcakes',
    'yield_label': None,
    'extra_yields': [],
    'tin_size': 'muffin tin',
    'notes': 'Bake 18 minutes; cool on a rack.',
}


def resolved(*raw):
    return apply(BASE, parse_operations(list(raw), FORMAT_VERSION), tags={}, variant_bases={}).recipe


# ---- the format: what set_meta accepts ----


@pytest.mark.parametrize(
    'raw',
    [
        CUPCAKES,
        # A label, the quantity and unit null.
        {
            'op': 'set_meta',
            'yield_quantity': None,
            'yield_unit': None,
            'yield_label': 'one tall cake',
            'extra_yields': [],
        },
        # All three null: the variant has no main yield (nor extra yields, which need one).
        {'op': 'set_meta', 'yield_quantity': None, 'yield_unit': None, 'yield_label': None, 'extra_yields': []},
        # Extra yields alone keep the base's main yield; each may have a note and a tin.
        {'op': 'set_meta', 'extra_yields': [{'quantity': 6, 'unit': 'cups', 'note': 'to frost'}]},
        {'op': 'set_meta', 'extra_yields': [{'quantity': 12, 'unit': 'muffins', 'tin': 'muffin tin'}]},
        {'op': 'set_meta', 'extra_yields': []},
        # A fractional quantity, and five extra yields (the most).
        {
            'op': 'set_meta',
            'yield_quantity': 1.5,
            'yield_unit': 'kg',
            'yield_label': None,
            'extra_yields': [{'quantity': n, 'unit': f'unit {n}'} for n in range(1, 6)],
        },
    ],
)
def test_each_yield_shape_is_accepted_and_stored_as_written(raw):
    (op,) = parse_operations([raw], 2)
    assert isinstance(op, SetMeta)
    assert dump_operations((op,)) == [raw]


def at(*loc):
    return ('operations', 0, 'set_meta', *loc)


@pytest.mark.parametrize(
    ('raw', 'loc'),
    [
        # The group: all three keys, or none.
        ({'op': 'set_meta', 'yield_quantity': 24, 'yield_unit': 'cupcakes', 'extra_yields': []}, at()),
        ({'op': 'set_meta', 'yield_label': 'one cake', 'extra_yields': []}, at()),
        # A quantity without a unit, and the reverse.
        ({'op': 'set_meta', 'yield_quantity': 24, 'yield_unit': None, 'yield_label': None, 'extra_yields': []}, at()),
        (
            {
                'op': 'set_meta',
                'yield_quantity': None,
                'yield_unit': 'cupcakes',
                'yield_label': None,
                'extra_yields': [],
            },
            at(),
        ),
        # A label beside a quantity.
        (
            {
                'op': 'set_meta',
                'yield_quantity': 24,
                'yield_unit': 'cupcakes',
                'yield_label': 'a tray',
                'extra_yields': [],
            },
            at(),
        ),
        # A main yield without its extra yields (#257: a new batch never keeps the base's).
        ({'op': 'set_meta', 'yield_quantity': 24, 'yield_unit': 'cupcakes', 'yield_label': None}, at()),
        # Values: no zero, no blank text, strict types.
        (
            {'op': 'set_meta', 'yield_quantity': 0, 'yield_unit': 'cupcakes', 'yield_label': None, 'extra_yields': []},
            at('yield_quantity'),
        ),
        (
            {'op': 'set_meta', 'yield_quantity': 24, 'yield_unit': ' ', 'yield_label': None, 'extra_yields': []},
            at('yield_unit'),
        ),
        (
            {
                'op': 'set_meta',
                'yield_quantity': '24',
                'yield_unit': 'cupcakes',
                'yield_label': None,
                'extra_yields': [],
            },
            at('yield_quantity'),
        ),
        ({'op': 'set_meta', 'extra_yields': None}, at('extra_yields')),  # [] for none, never null
        ({'op': 'set_meta', 'extra_yields': {'quantity': 6, 'unit': 'cups'}}, at('extra_yields')),
        # An extra yield: strict, its keys known, a quantity above 0, no blank text.
        (
            {'op': 'set_meta', 'extra_yields': [{'quantity': 6, 'unit': 'cups', 'size': 'l'}]},
            at('extra_yields', 0, 'size'),
        ),
        ({'op': 'set_meta', 'extra_yields': [{'quantity': 6}]}, at('extra_yields', 0, 'unit')),
        ({'op': 'set_meta', 'extra_yields': [{'quantity': -1, 'unit': 'cups'}]}, at('extra_yields', 0, 'quantity')),
        ({'op': 'set_meta', 'extra_yields': [{'quantity': '6', 'unit': 'cups'}]}, at('extra_yields', 0, 'quantity')),
        ({'op': 'set_meta', 'extra_yields': [{'quantity': True, 'unit': 'cups'}]}, at('extra_yields', 0, 'quantity')),
        ({'op': 'set_meta', 'extra_yields': 'cups'}, at('extra_yields')),
        (
            {'op': 'set_meta', 'extra_yields': [{'quantity': 6, 'unit': 'cups', 'note': ''}]},
            at('extra_yields', 0, 'note'),
        ),
        ({'op': 'set_meta', 'extra_yields': [{'quantity': 6, 'unit': 'cups', 'tin': 3}]}, at('extra_yields', 0, 'tin')),
        # At most five.
        (
            {'op': 'set_meta', 'extra_yields': [{'quantity': n, 'unit': f'unit {n}'} for n in range(1, 7)]},
            at('extra_yields'),
        ),
    ],
)
def test_bad_yields_are_refused_by_the_format(raw, loc):
    with pytest.raises(InvalidFieldError) as error:
        parse_operations([raw], 2)
    assert error.value.loc == loc


def test_a_v1_set_meta_with_a_yield_is_refused_as_damaged():
    raw = [{'op': 'set_meta', 'complexity': 2, 'extra_yields': []}]
    with pytest.raises(InvalidFieldError) as error:
        parse_operations(raw, 1)
    assert error.value.loc == ('operations', 0, 'extra_yields')


@pytest.mark.parametrize(
    'raw',
    [
        [CUPCAKES],
        [{'op': 'set_meta', 'extra_yields': []}],
        [{'op': 'set_meta', 'yield_quantity': None, 'yield_unit': None, 'yield_label': 'a cake', 'extra_yields': []}],
    ],
)
def test_a_patch_with_its_own_yields_needs_v2(raw):
    assert version_needed(parse_operations(raw, 2)) == 2


def test_the_stored_form_round_trips_literally():
    raw = [
        {'op': 'set_meta', 'extra_yields': [{'quantity': 6, 'unit': 'cups', 'note': 'to frost'}]},
        {
            'op': 'set_meta',
            'yield_quantity': 24,
            'yield_unit': 'cupcakes',
            'yield_label': None,
            'extra_yields': [{'quantity': 2, 'unit': 'trays', 'tin': 'muffin tin'}],
        },
    ]
    assert dump_operations(parse_operations(raw, 2)) == [
        {'op': 'set_meta', 'extra_yields': [{'quantity': 6, 'unit': 'cups', 'note': 'to frost'}]},
        {
            'op': 'set_meta',
            'yield_quantity': 24,
            'yield_unit': 'cupcakes',
            'yield_label': None,
            'extra_yields': [{'quantity': 2, 'unit': 'trays', 'tin': 'muffin tin'}],
        },
    ]


# ---- applying ----


def test_the_cupcake_variant_resolves_to_its_own_yield_and_keeps_the_rest():
    recipe = resolved(CUPCAKES)
    assert (recipe.yield_quantity, recipe.yield_unit, recipe.yield_label) == (24, 'cupcakes', None)
    assert recipe.extra_yields == ()
    assert (recipe.tin_size, recipe.notes) == ('muffin tin', 'Bake 18 minutes; cool on a rack.')
    assert recipe.description == 'A light sponge for layering.'
    assert (recipe.work_time_s, recipe.total_time_s, recipe.complexity) == (1200, 3000, 3)
    assert (recipe.servings_low, recipe.servings_high, recipe.measured_weight_g) == (8, 10, 900)
    assert recipe == replace(
        BASE,
        yield_quantity=24,
        yield_unit='cupcakes',
        extra_yields=(),
        tin_size='muffin tin',
        notes='Bake 18 minutes; cool on a rack.',
    )


def test_a_label_clears_the_quantity_and_unit():
    recipe = resolved(
        {
            'op': 'set_meta',
            'yield_quantity': None,
            'yield_unit': None,
            'yield_label': 'one tall cake',
            'extra_yields': [],
        }
    )
    assert (recipe.yield_quantity, recipe.yield_unit, recipe.yield_label, recipe.extra_yields) == (
        None,
        None,
        'one tall cake',
        (),
    )


def test_extra_yields_alone_keep_the_bases_main_yield():
    recipe = resolved({'op': 'set_meta', 'extra_yields': [{'quantity': 6, 'unit': 'cups', 'note': 'to frost'}]})
    assert (recipe.yield_quantity, recipe.yield_unit) == (2, 'layers')
    assert recipe.extra_yields == (ExtraYield(quantity=6, unit='cups', note='to frost'),)


def test_two_set_metas_fold_in_order():
    # The later main yield wins; extra yields alone in the second keep the first's main yield.
    raw = [
        {'op': 'set_meta', 'yield_quantity': 24, 'yield_unit': 'cupcakes', 'yield_label': None, 'extra_yields': []},
        {'op': 'set_meta', 'extra_yields': [{'quantity': 2, 'unit': 'trays'}]},
    ]
    recipe = resolved(*raw)
    assert (recipe.yield_quantity, recipe.yield_unit, recipe.yield_label) == (24, 'cupcakes', None)
    assert recipe.extra_yields == (ExtraYield(quantity=2, unit='trays'),)
    assert meta_overrides(parse_operations(raw, 2)) == {
        'yield_quantity': 24,
        'yield_unit': 'cupcakes',
        'yield_label': None,
        'extra_yields': (ExtraYield(quantity=2, unit='trays'),),
    }
    later = resolved(
        *raw, {'op': 'set_meta', 'yield_quantity': 3, 'yield_unit': 'trays', 'yield_label': None, 'extra_yields': []}
    )
    assert (later.yield_quantity, later.yield_unit, later.extra_yields) == (3, 'trays', ())


def test_the_yields_count_as_one_change():
    # The main yield and the extra yields, given twice: one detail; with the notes, two.
    operations = parse_operations(
        [CUPCAKES | {'tin_size': None, 'notes': None}, {'op': 'set_meta', 'extra_yields': []}], 2
    )
    assert count_changes(operations, ()) == 3  # yields, tin size, notes
    assert count_changes(parse_operations([{'op': 'set_meta', 'extra_yields': []}], 2), ()) == 1


# ---- the recipe's yield rules, as the variant resolves ----


def test_the_recipes_yield_rules_are_one_function():
    validate_yields(resolved(CUPCAKES))  # 24 cupcakes, no extra yields: fine
    # Extra yields need a main yield.
    no_main = resolved(
        {
            'op': 'set_meta',
            'yield_quantity': None,
            'yield_unit': None,
            'yield_label': None,
            'extra_yields': [{'quantity': 6, 'unit': 'cups'}],
        }
    )
    with pytest.raises(InvalidFieldError) as error:
        validate_yields(no_main)
    assert error.value.loc == ('extra_yields',)
    # No multiple's word as an extra yield.
    with pytest.raises(InvalidFieldError) as error:
        validate_yields(resolved({'op': 'set_meta', 'extra_yields': [{'quantity': 2, 'unit': 'batches'}]}))
    assert error.value.loc == ('extra_yields', 0, 'unit')
    # Each in its own measure: 12 cupcakes beside 24 cupcakes.
    two = {
        'op': 'set_meta',
        'yield_quantity': 24,
        'yield_unit': 'cupcakes',
        'yield_label': None,
        'extra_yields': [{'quantity': 12, 'unit': 'cupcakes'}],
    }
    with pytest.raises(InvalidFieldError) as error:
        validate_yields(resolved(two))
    assert error.value.loc == ('extra_yields', 0, 'unit')
    # None by weight beside the measured weight (the base's 900 g).
    with pytest.raises(InvalidFieldError) as error:
        validate_yields(resolved({'op': 'set_meta', 'extra_yields': [{'quantity': 850, 'unit': 'g'}]}))
    assert error.value.loc == ('extra_yields', 0, 'unit')
    # ...which the variant may clear beside it.
    validate_yields(
        resolved({'op': 'set_meta', 'measured_weight_g': None, 'extra_yields': [{'quantity': 850, 'unit': 'g'}]})
    )
