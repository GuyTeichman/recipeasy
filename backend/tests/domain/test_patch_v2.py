"""Patch format v2 (#287, ADR-0007): a variant's own description, notes and tin size.

The base is an invented vanilla sponge baked as two layers; the variant bakes it as cupcakes. Expected values are worked
out by hand from the plan on #287, not read from the code.
"""

from dataclasses import replace

import pytest

from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.patch import (
    FORMAT_VERSION,
    UPGRADES,
    SetMeta,
    apply,
    count_changes,
    dump_operations,
    meta_overrides,
    parse_leniently,
    parse_operations,
    upgrade,
    version_needed,
)
from recipeasy.domain.recipe import ExtraYield, IngredientLine, Recipe, Step


def uid(n: int) -> str:
    return f'00000000-0000-4000-8000-{n:012d}'


SPONGE, BUTTER_ID, FLOUR_ID = uid(1), uid(11), uid(12)
BUTTER, FLOUR = uid(21), uid(22)
MIX, BAKE = uid(31), uid(32)
NEW_LINE, NEW_STEP, TAG = uid(61), uid(62), uid(41)

BASE = Recipe(
    id=SPONGE,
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
    lines=(
        IngredientLine(id=BUTTER, position=0, quantity_text='200 g', quantity=200, unit='g', ingredient_id=BUTTER_ID),
        IngredientLine(id=FLOUR, position=1, quantity_text='200 g', quantity=200, unit='g', ingredient_id=FLOUR_ID),
    ),
    steps=(
        Step(id=MIX, position=0, text='Cream and fold.', input_line_ids=(BUTTER, FLOUR)),
        Step(id=BAKE, position=1, text='Bake 25 minutes.', input_step_ids=(MIX,)),
    ),
)

CUPCAKES = {'op': 'set_meta', 'tin_size': 'muffin tin', 'notes': 'Bake 18 minutes; cool on a rack.'}


def resolved(*raw):
    return apply(BASE, parse_operations(list(raw), FORMAT_VERSION), tags={}, variant_bases={}).recipe


def test_the_format_is_version_2():
    assert FORMAT_VERSION == 2
    assert sorted(UPGRADES) == [1]


# ---- the format: what set_meta accepts ----


@pytest.mark.parametrize(
    'raw',
    [
        {'op': 'set_meta', 'description': 'Baked as cupcakes.'},
        {'op': 'set_meta', 'description': None},
        {'op': 'set_meta', 'notes': 'Bake 18 minutes; cool on a rack.'},
        {'op': 'set_meta', 'notes': None},
        {'op': 'set_meta', 'tin_size': 'muffin tin'},
        {'op': 'set_meta', 'tin_size': None},
        # With v1's fields beside them.
        {'op': 'set_meta', 'notes': 'Freeze unfrosted.', 'complexity': 2, 'servings_low': 24, 'servings_high': None},
    ],
)
def test_each_text_field_is_accepted_as_text_or_null(raw):
    (op,) = parse_operations([raw], 2)
    assert isinstance(op, SetMeta)
    assert dump_operations((op,)) == [raw]


@pytest.mark.parametrize(
    ('raw', 'loc'),
    [
        ({'op': 'set_meta', 'description': ''}, ('operations', 0, 'set_meta', 'description')),
        ({'op': 'set_meta', 'notes': '   '}, ('operations', 0, 'set_meta', 'notes')),
        ({'op': 'set_meta', 'notes': '\u200b'}, ('operations', 0, 'set_meta', 'notes')),  # invisible: blank
        ({'op': 'set_meta', 'tin_size': ' '}, ('operations', 0, 'set_meta', 'tin_size')),
        ({'op': 'set_meta', 'tin_size': 20}, ('operations', 0, 'set_meta', 'tin_size')),  # strict: no number for text
        ({'op': 'set_meta', 'notes': ['Bake.']}, ('operations', 0, 'set_meta', 'notes')),
        # Still refused: what v2 does not override, and the PR 2 yields until they are built.
        ({'op': 'set_meta', 'title': 'Cupcakes'}, ('operations', 0, 'set_meta', 'title')),
        ({'op': 'set_meta', 'source': 'A book'}, ('operations', 0, 'set_meta', 'source')),
    ],
)
def test_bad_text_fields_are_refused_naming_the_field(raw, loc):
    with pytest.raises(InvalidFieldError) as error:
        parse_operations([raw], 2)
    assert error.value.loc == loc


def test_a_long_text_is_no_format_error():
    # The caps are save rules (`recipe_checks.check_patch_texts`), so a later cap never makes a stored patch unreadable.
    (op,) = parse_operations([{'op': 'set_meta', 'notes': 'x' * 20_000}], 2)
    assert isinstance(op, SetMeta) and op.notes is not None and len(op.notes) == 20_000


def test_the_stored_form_round_trips_with_an_explicit_null():
    raw = [
        {'op': 'set_meta', 'description': None},
        {'op': 'set_meta', 'tin_size': 'muffin tin', 'notes': 'Bake 18 minutes; cool on a rack.', 'complexity': 2},
    ]
    assert dump_operations(parse_operations(raw, 2)) == [
        {'op': 'set_meta', 'description': None},
        {'op': 'set_meta', 'tin_size': 'muffin tin', 'notes': 'Bake 18 minutes; cool on a rack.', 'complexity': 2},
    ]


# ---- upgrading v1 ----

V1_PATCH = [
    {'op': 'replace_line', 'line_id': BUTTER, 'line': {'quantity': 180, 'unit': 'g', 'ingredient_id': BUTTER_ID}},
    {'op': 'add_line', 'after_line_id': None, 'line': {'id': NEW_LINE, 'ingredient_id': FLOUR_ID}},
    {'op': 'remove_line', 'line_id': FLOUR},
    {'op': 'rescale_line', 'line_id': BUTTER, 'factor': 0.5},
    {'op': 'switch_sub_variant', 'line_id': BUTTER, 'variant_id': None},
    {'op': 'replace_step', 'step_id': BAKE, 'step': {'text': 'Bake 18 minutes.'}},
    {'op': 'add_step', 'after_step_id': MIX, 'step': {'id': NEW_STEP, 'text': 'Fill the cases.'}},
    {'op': 'remove_step', 'step_id': MIX},
    {'op': 'add_tag', 'tag_id': TAG},
    {'op': 'remove_tag', 'tag_id': TAG},
    {'op': 'set_meta', 'work_time_s': 900, 'total_time_s': None, 'servings_low': 24, 'servings_high': None},
    {'op': 'set_meta', 'complexity': 2, 'measured_weight_g': 880.5},
]


def test_every_v1_operation_comes_through_the_upgrade_as_it_was():
    assert UPGRADES[1](V1_PATCH) == V1_PATCH
    assert upgrade(V1_PATCH, 1) == V1_PATCH
    # And reads as v2, storing back exactly as written.
    assert dump_operations(parse_operations(V1_PATCH, 1)) == V1_PATCH


@pytest.mark.parametrize('field', ['description', 'notes', 'tin_size'])
def test_a_v1_set_meta_with_a_v2_field_is_refused_as_damaged(field):
    # v1 never had the field, so data claiming v1 with it is damaged; refusing keeps the version number meaningful.
    raw = [{'op': 'remove_line', 'line_id': FLOUR}, {'op': 'set_meta', 'complexity': 2, field: 'Some text.'}]
    with pytest.raises(InvalidFieldError) as error:
        parse_operations(raw, 1)
    assert error.value.loc == ('operations', 1, 'set_meta', field)
    # The same operations as v2 are fine.
    assert len(parse_operations(raw, 2)) == 2


def test_a_damaged_v1_set_meta_hides_nothing_of_the_rest_when_read_leniently():
    raw = [
        {'op': 'add_tag', 'tag_id': TAG},
        {'op': 'set_meta', 'notes': f'see {uid(77)}'},
    ]
    read = parse_leniently(raw, 1)
    assert [op.model_dump(mode='json', exclude_unset=True) for op in read.operations] == [raw[0]]
    assert read.unread_ids == {uid(77)}


def test_a_v2_patch_read_by_a_recipeasy_that_knows_only_v1_is_unread_whole():
    raw = [{'op': 'add_tag', 'tag_id': TAG}, CUPCAKES]
    with pytest.raises(InvalidFieldError, match='newer') as error:
        upgrade(raw, 2, to_version=1)
    assert error.value.loc == ('format_version',)
    # Nothing in it can be read, and every id counts as a use.
    read = parse_leniently(raw, 2, to_version=1)
    assert (read.operations, read.unread_ids) == ((), {TAG})


# ---- which version a save writes (Q1: the lowest that holds the patch) ----


@pytest.mark.parametrize(
    ('raw', 'version'),
    [
        ([], 1),
        (V1_PATCH, 1),
        ([{'op': 'set_meta', 'complexity': 2}], 1),
        ([{'op': 'set_meta', 'notes': 'Bake 18 minutes.'}], 2),
        ([{'op': 'set_meta', 'description': None}], 2),  # clearing the base's is a v2 field too
        ([{'op': 'set_meta', 'tin_size': 'muffin tin'}], 2),
        ([*V1_PATCH, {'op': 'set_meta', 'complexity': 2, 'notes': 'Bake 18 minutes.'}], 2),
    ],
)
def test_a_patch_needs_v2_only_when_it_uses_a_v2_field(raw, version):
    assert version_needed(parse_operations(raw, 2)) == version


def test_a_patch_stored_as_v1_reads_back_the_same():
    # What a v1 save writes is what a Recipeasy from before v2 reads.
    operations = parse_operations(V1_PATCH, 2)
    assert version_needed(operations) == 1
    assert parse_operations(dump_operations(operations), 1) == operations


# ---- applying ----


def test_the_variants_own_texts_replace_the_bases_and_nothing_else_changes():
    recipe = resolved(CUPCAKES)
    assert (recipe.tin_size, recipe.notes) == ('muffin tin', 'Bake 18 minutes; cool on a rack.')
    # Every other field is the base's.
    assert recipe.description == 'A light sponge for layering.'
    assert (recipe.yield_quantity, recipe.yield_unit, recipe.yield_label) == (2, 'layers', None)
    assert recipe.extra_yields == (ExtraYield(quantity=18, unit='cupcakes', tin='muffin tin'),)
    assert (recipe.work_time_s, recipe.total_time_s, recipe.complexity) == (1200, 3000, 3)
    assert (recipe.servings_low, recipe.servings_high, recipe.measured_weight_g) == (8, 10, 900)
    assert (recipe.title, recipe.lines, recipe.steps) == (BASE.title, BASE.lines, BASE.steps)
    assert recipe == replace(BASE, tin_size='muffin tin', notes='Bake 18 minutes; cool on a rack.')


def test_null_clears_the_bases_text():
    recipe = resolved({'op': 'set_meta', 'description': None, 'tin_size': None})
    assert (recipe.description, recipe.tin_size, recipe.notes) == (None, None, 'Cool in the tin for 10 minutes.')


def test_two_set_metas_fold_in_order():
    raw = [
        {'op': 'set_meta', 'notes': 'First note.', 'tin_size': 'muffin tin'},
        {'op': 'remove_line', 'line_id': FLOUR},
        {'op': 'set_meta', 'notes': 'Second note.'},  # the later one wins; the tin stays the first's
    ]
    recipe = resolved(*raw)
    assert (recipe.notes, recipe.tin_size, recipe.description) == (
        'Second note.',
        'muffin tin',
        'A light sponge for layering.',
    )
    assert meta_overrides(parse_operations(raw, 2)) == {'notes': 'Second note.', 'tin_size': 'muffin tin'}


def test_each_text_counts_as_one_change():
    # The description, the notes and the tin size: three details; set again later, still three.
    operations = parse_operations(
        [
            {'op': 'set_meta', 'description': None, 'notes': 'First note.'},
            {'op': 'set_meta', 'tin_size': 'muffin tin', 'notes': 'Second note.'},
        ],
        2,
    )
    assert count_changes(operations, ()) == 3
