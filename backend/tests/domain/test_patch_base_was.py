"""Patch format v2's `set_meta.base_was` (#287, Q4, ADR-0007): what the base said when the variant set its own detail.

The base is an invented vanilla sponge baked as two layers; its "Cupcakes" variant sets its own notes, tin size and
yields. `record_base_was` is what a save runs (the server writes `base_was`, never the client), `base_changes` what the
variant's view reads. Expected values are worked out by hand from ADR-0007, not read from the code.
"""

from dataclasses import replace

import pytest

from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.patch import (
    FORMAT_VERSION,
    UPGRADES,
    BaseChange,
    apply,
    base_changes,
    count_changes,
    dump_operations,
    meta_overrides,
    own_details,
    own_value,
    parse_operations,
    record_base_was,
    version_needed,
)
from recipeasy.domain.recipe import ExtraYield, Recipe
from recipeasy.domain.recipe_display import detail_lines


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
)

OWN_NOTES = 'Bake 18 minutes; cool on a rack.'
BASE_NOTES = 'Cool in the tin for 10 minutes.'


def ops(*raw):
    return parse_operations(list(raw), FORMAT_VERSION)


def recorded(raw, *, base=BASE, kept=(), keep_own=()):
    """The stored form of `raw` after a save recorded its base_was against `base`."""
    return dump_operations(record_base_was(ops(*raw), base, kept=ops(*kept), keep_own=keep_own))


# ---- the format ----


@pytest.mark.parametrize(
    'raw',
    [
        {'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'notes': BASE_NOTES}},
        # The base had none: null is what it said.
        {'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'notes': None}},
        {'op': 'set_meta', 'description': None, 'base_was': {'description': 'A light sponge for layering.'}},
        {
            'op': 'set_meta',
            'yield_quantity': 24,
            'yield_unit': 'cupcakes',
            'yield_label': None,
            'extra_yields': [],
            'tin_size': 'muffin tin',
            'base_was': {
                'main_yield': {'quantity': 2, 'unit': 'layers', 'label': None},
                'extra_yields': [{'quantity': 18, 'unit': 'cupcakes', 'note': None, 'tin': 'muffin tin'}],
                'tin_size': '20 cm round',
            },
        },
        # Only some of the details it sets may have one (a patch saved before it was recorded, then one changed).
        {'op': 'set_meta', 'notes': OWN_NOTES, 'tin_size': 'muffin tin', 'base_was': {'tin_size': None}},
    ],
)
def test_base_was_is_accepted_and_round_trips(raw):
    assert dump_operations(ops(raw)) == [raw]


@pytest.mark.parametrize(
    ('raw', 'message'),
    [
        # Only details the same set_meta sets.
        ({'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'description': 'A sponge.'}}, 'description'),
        (
            {
                'op': 'set_meta',
                'extra_yields': [],
                'base_was': {'main_yield': {'quantity': 2, 'unit': 'layers', 'label': None}},
            },
            'main_yield',
        ),
        ({'op': 'set_meta', 'work_time_s': 600, 'base_was': {'notes': BASE_NOTES}}, 'notes'),
        # Never on its own, never empty.
        ({'op': 'set_meta', 'base_was': {}}, 'at least one'),
        ({'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {}}, 'base_was'),
    ],
)
def test_base_was_names_only_details_its_set_meta_sets(raw, message):
    with pytest.raises(InvalidFieldError) as error:
        ops(raw)
    assert error.value.loc[:3] == ('operations', 0, 'set_meta')
    assert message in error.value.message


@pytest.mark.parametrize(
    'base_was',
    [
        {'notes': 5},  # strict: no number for text
        {'notes': BASE_NOTES, 'servings': 4},  # unknown key
        {'main_yield': None},  # an object, {quantity, unit, label} with nulls, never null
        {'main_yield': {'quantity': 2, 'unit': 'layers'}},  # all three keys
        {'extra_yields': None},  # a list, [] for none
        {'extra_yields': [{'quantity': 18, 'unit': 'cupcakes', 'colour': 'red'}]},
    ],
)
def test_a_bad_base_was_is_refused(base_was):
    raw = {
        'op': 'set_meta',
        'notes': OWN_NOTES,
        'yield_quantity': 24,
        'yield_unit': 'cupcakes',
        'yield_label': None,
        'extra_yields': [],
        'base_was': base_was,
    }
    with pytest.raises(InvalidFieldError) as error:
        ops(raw)
    assert error.value.loc[:4] == ('operations', 0, 'set_meta', 'base_was')


def test_base_was_is_v2_and_a_v1_set_meta_carrying_it_is_damaged():
    raw = {'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'notes': BASE_NOTES}}
    assert version_needed(ops(raw)) == 2
    with pytest.raises(InvalidFieldError) as error:
        UPGRADES[1]([{'op': 'set_meta', 'work_time_s': 600, 'base_was': {}}])
    assert error.value.loc == ('operations', 0, 'base_was')


def test_base_was_changes_nothing_the_variant_resolves_to_or_counts():
    patch = ops({'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'notes': 'Cool for 5 minutes.'}})
    assert meta_overrides(patch) == {'notes': OWN_NOTES}
    recipe = apply(BASE, patch, tags={}, variant_bases={}).recipe
    assert recipe == replace(BASE, notes=OWN_NOTES)
    assert count_changes(patch, ()) == 1  # the notes; base_was is no detail


# ---- what a save records (the server writes it) ----


def test_a_new_own_detail_records_the_bases_value_then():
    raw = {'op': 'set_meta', 'notes': OWN_NOTES, 'tin_size': 'muffin tin', 'description': None, 'complexity': 2}
    assert recorded([raw]) == [
        raw
        | {
            'base_was': {
                'notes': 'Cool in the tin for 10 minutes.',
                'tin_size': '20 cm round',
                'description': 'A light sponge for layering.',
            }
        }
    ]


def test_the_base_having_none_records_null():
    raw = {'op': 'set_meta', 'notes': OWN_NOTES}
    assert recorded([raw], base=replace(BASE, notes=None)) == [raw | {'base_was': {'notes': None}}]


def test_own_yields_record_the_bases_main_and_extra_yields():
    raw = {
        'op': 'set_meta',
        'yield_quantity': 24,
        'yield_unit': 'cupcakes',
        'yield_label': None,
        'extra_yields': [{'quantity': 6, 'unit': 'cups', 'note': 'to frost'}],
    }
    assert recorded([raw]) == [
        raw
        | {
            'base_was': {
                'main_yield': {'quantity': 2, 'unit': 'layers', 'label': None},
                'extra_yields': [{'quantity': 18, 'unit': 'cupcakes', 'note': None, 'tin': 'muffin tin'}],
            }
        }
    ]
    # Extra yields alone record the base's extra yields only; a base with none recorded as [].
    alone = {'op': 'set_meta', 'extra_yields': []}
    assert recorded([alone], base=replace(BASE, extra_yields=())) == [alone | {'base_was': {'extra_yields': []}}]


def test_a_client_sent_base_was_is_ignored():
    sent = {'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'notes': 'Something the base never said.'}}
    assert recorded([sent]) == [{'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'notes': BASE_NOTES}}]


def test_a_detail_sent_back_unchanged_keeps_its_stored_base_was():
    # Stored when the base said "5 minutes"; the base says "10 minutes" now. Sending the notes back as they were (with
    # a time changed beside them, and no base_was, as a client may) keeps "5 minutes": the warning stays.
    stored = {'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'notes': 'Cool in the tin for 5 minutes.'}}
    sent = {'op': 'set_meta', 'notes': OWN_NOTES, 'work_time_s': 900}
    assert recorded([sent], kept=[stored]) == [sent | {'base_was': {'notes': 'Cool in the tin for 5 minutes.'}}]


def test_changing_ones_own_value_keeps_the_stored_record_so_a_pending_warning_stays():
    # The base said "5 minutes" when the notes were set and says "10 minutes" now: a warning is pending. The cook
    # rewording their own notes has not seen the base's change, so the record stays; only "keep mine" refreshes it.
    stored = {'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'notes': 'Cool in the tin for 5 minutes.'}}
    sent = {'op': 'set_meta', 'notes': 'Bake 20 minutes; cool on a rack.'}
    assert recorded([sent], kept=[stored]) == [sent | {'base_was': {'notes': 'Cool in the tin for 5 minutes.'}}]
    assert base_changes(record_base_was(ops(sent), BASE, kept=ops(stored)), BASE) == (
        BaseChange('notes', 'Cool in the tin for 5 minutes.', BASE_NOTES),
    )


def test_a_detail_given_back_to_the_base_drops_its_entry():
    stored = {
        'op': 'set_meta',
        'notes': OWN_NOTES,
        'tin_size': 'muffin tin',
        'base_was': {'notes': 'Cool in the tin for 5 minutes.', 'tin_size': '20 cm round'},
    }
    sent = {'op': 'set_meta', 'tin_size': 'muffin tin'}
    assert recorded([sent], kept=[stored]) == [sent | {'base_was': {'tin_size': '20 cm round'}}]
    assert recorded([{'op': 'set_meta', 'complexity': 2}], kept=[stored]) == [{'op': 'set_meta', 'complexity': 2}]


def test_a_stored_detail_with_no_base_was_gets_none_invented():
    # Saved before base_was was recorded (test data): unchanged, nothing is recorded, so it never warns; changed, it is.
    legacy = {'op': 'set_meta', 'notes': OWN_NOTES, 'tin_size': 'muffin tin'}
    assert recorded([legacy], kept=[legacy]) == [legacy]
    changed = {'op': 'set_meta', 'notes': OWN_NOTES, 'tin_size': '12-hole muffin tin'}
    assert recorded([changed], kept=[legacy]) == [changed | {'base_was': {'tin_size': '20 cm round'}}]


def test_keep_mine_refreshes_base_was_to_the_bases_value_now():
    stored = {'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'notes': 'Cool in the tin for 5 minutes.'}}
    assert recorded([stored], kept=[stored], keep_own={'notes'}) == [
        {'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'notes': BASE_NOTES}}
    ]
    # Also for a detail stored with none: the cook confirms it now.
    legacy = {'op': 'set_meta', 'notes': OWN_NOTES}
    assert recorded([legacy], kept=[legacy], keep_own={'notes'}) == [legacy | {'base_was': {'notes': BASE_NOTES}}]


def test_keep_mine_on_two_details_at_once_refreshes_both_and_leaves_the_rest():
    # Notes and tin recorded when the base said other things; the description's record is left as it was.
    stored = {
        'op': 'set_meta',
        'notes': OWN_NOTES,
        'tin_size': 'muffin tin',
        'description': None,
        'base_was': {
            'notes': 'Cool in the tin for 5 minutes.',
            'tin_size': '22 cm round',
            'description': 'A plain sponge.',
        },
    }
    assert recorded([stored], kept=[stored], keep_own=('notes', 'tin_size')) == [
        stored
        | {
            'base_was': {
                'notes': 'Cool in the tin for 10 minutes.',
                'tin_size': '20 cm round',
                'description': 'A plain sponge.',
            }
        }
    ]


def test_the_last_set_meta_setting_a_detail_holds_its_base_was():
    first = {'op': 'set_meta', 'notes': 'Bake 15 minutes.', 'base_was': {'notes': 'old'}}
    last = {'op': 'set_meta', 'notes': OWN_NOTES, 'complexity': 2}
    times = {'op': 'set_meta', 'work_time_s': 900}
    assert recorded([first, last, times]) == [
        {'op': 'set_meta', 'notes': 'Bake 15 minutes.'},
        last | {'base_was': {'notes': BASE_NOTES}},
        times,
    ]
    # Unchanged across a rebuild that merges the two into one: the stored last setter's base_was is kept.
    stored = [
        {'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'notes': 'Cool in the tin for 5 minutes.'}},
        {'op': 'set_meta', 'tin_size': 'muffin tin', 'base_was': {'tin_size': '22 cm round'}},
    ]
    merged = {'op': 'set_meta', 'notes': OWN_NOTES, 'tin_size': 'muffin tin', 'complexity': 2}
    assert recorded([merged], kept=stored) == [
        merged | {'base_was': {'notes': 'Cool in the tin for 5 minutes.', 'tin_size': '22 cm round'}}
    ]


def test_own_details_are_the_details_a_patch_sets_for_itself():
    patch = ops(
        {'op': 'set_meta', 'notes': OWN_NOTES, 'work_time_s': 600},
        {'op': 'set_meta', 'yield_quantity': 24, 'yield_unit': 'cupcakes', 'yield_label': None, 'extra_yields': []},
    )
    assert own_details(patch) == {'notes', 'main_yield', 'extra_yields'}
    assert own_details(ops({'op': 'set_meta', 'complexity': 2})) == set()


# ---- the warning, worked out on read ----


def test_no_warning_while_the_base_says_what_it_said():
    patch = record_base_was(ops({'op': 'set_meta', 'notes': OWN_NOTES, 'tin_size': 'muffin tin'}), BASE)
    assert base_changes(patch, BASE) == ()


def test_a_base_edit_of_an_own_detail_warns_with_both_values():
    patch = record_base_was(ops({'op': 'set_meta', 'notes': OWN_NOTES, 'tin_size': 'muffin tin'}), BASE)
    edited = replace(BASE, notes='Cool in the tin for 15 minutes.', title='Vanilla sponge cake', work_time_s=900)
    assert base_changes(patch, edited) == (
        BaseChange('notes', 'Cool in the tin for 10 minutes.', 'Cool in the tin for 15 minutes.'),
    )
    # The base clearing it is a change too.
    assert base_changes(patch, replace(BASE, tin_size=None)) == (BaseChange('tin_size', '20 cm round', None),)


def test_a_base_yield_edit_warns_a_variant_with_its_own_yields():
    patch = record_base_was(
        ops(
            {'op': 'set_meta', 'yield_quantity': 24, 'yield_unit': 'cupcakes', 'yield_label': None, 'extra_yields': []}
        ),
        BASE,
    )
    doubled = replace(
        BASE, yield_quantity=4, extra_yields=(ExtraYield(quantity=36, unit='cupcakes', tin='muffin tin'),)
    )
    assert base_changes(patch, doubled) == (
        BaseChange(
            'main_yield',
            {'quantity': 2, 'unit': 'layers', 'label': None},
            {'quantity': 4, 'unit': 'layers', 'label': None},
        ),
        BaseChange(
            'extra_yields',
            [{'quantity': 18, 'unit': 'cupcakes', 'note': None, 'tin': 'muffin tin'}],
            [{'quantity': 36, 'unit': 'cupcakes', 'note': None, 'tin': 'muffin tin'}],
        ),
    )


def test_a_detail_with_no_base_was_never_warns():
    assert base_changes(ops({'op': 'set_meta', 'notes': OWN_NOTES}), replace(BASE, notes='Anything new.')) == ()


def test_only_the_last_setters_base_was_counts():
    patch = ops(
        {'op': 'set_meta', 'notes': 'Bake 15 minutes.', 'base_was': {'notes': 'Cool for 1 minute.'}},
        {'op': 'set_meta', 'notes': OWN_NOTES, 'base_was': {'notes': BASE_NOTES}},
    )
    assert base_changes(patch, BASE) == ()


def test_an_extra_yield_sent_back_with_its_unset_note_as_null_is_unchanged():
    stored = {
        'op': 'set_meta',
        'extra_yields': [{'quantity': 6, 'unit': 'cups'}],
        'base_was': {'extra_yields': []},
    }
    sent = {'op': 'set_meta', 'extra_yields': [{'quantity': 6.0, 'unit': 'cups', 'note': None, 'tin': None}]}
    assert recorded([sent], kept=[stored]) == [sent | {'base_was': {'extra_yields': []}}]


# ---- the variant's own value beside the warning, and both as the page shows them (#287 Q4 banner) ----


def test_own_value_is_the_last_setters_in_base_was_shape():
    patch = ops(
        {'op': 'set_meta', 'notes': 'Bake 15 minutes.'},
        {
            'op': 'set_meta',
            'notes': OWN_NOTES,
            'description': None,
            'yield_quantity': 24,
            'yield_unit': 'cupcakes',
            'yield_label': None,
            'extra_yields': [{'quantity': 1500, 'unit': 'ml', 'note': 'batter'}],
        },
    )
    assert own_value(patch, 'notes') == OWN_NOTES
    assert own_value(patch, 'description') is None
    assert own_value(patch, 'main_yield') == {'quantity': 24, 'unit': 'cupcakes', 'label': None}
    assert own_value(patch, 'extra_yields') == [{'quantity': 1500, 'unit': 'ml', 'note': 'batter', 'tin': None}]
    assert own_value(patch, 'tin_size') is None  # not set at all


def test_detail_lines_show_texts_as_they_are():
    assert detail_lines('notes', 'Cool on a rack.\nThen frost.') == ('Cool on a rack.\nThen frost.',)
    assert detail_lines('tin_size', None) == ()
    # A blank text says nothing: shown as none, not as an empty box.
    assert detail_lines('notes', '') == ()
    assert detail_lines('description', '  \n ') == ()


def test_detail_lines_show_a_main_yield_rounded_as_the_page_shows_it():
    # A known unit is shown as any quantity is: 1500 ml reads 1.5 l, 1.5 cups 1½ cups, 333.333 g 333 g.
    assert detail_lines('main_yield', {'quantity': 1500, 'unit': 'ml', 'label': None}) == ('1.5 l',)
    assert detail_lines('main_yield', {'quantity': 1.5, 'unit': 'cup', 'label': None}) == ('1\u00bd cups',)
    assert detail_lines('main_yield', {'quantity': 333.333, 'unit': 'g', 'label': None}) == ('333 g',)
    # A free-text unit keeps two decimals; a label alone is itself; none is nothing.
    assert detail_lines('main_yield', {'quantity': 31.25, 'unit': 'biscuits', 'label': None}) == ('31.25 biscuits',)
    assert detail_lines('main_yield', {'quantity': None, 'unit': None, 'label': 'one big tray'}) == ('one big tray',)
    assert detail_lines('main_yield', {'quantity': None, 'unit': None, 'label': None}) == ()


def test_detail_lines_show_each_extra_yield_with_its_note_and_tin():
    assert detail_lines(
        'extra_yields',
        [
            {'quantity': 1500, 'unit': 'ml', 'note': 'to fill', 'tin': 'loaf tin'},
            {'quantity': 30, 'unit': 'cupcakes', 'note': None, 'tin': 'muffin tin'},
            {'quantity': 900, 'unit': 'g', 'note': '  ', 'tin': None},
        ],
    ) == ('1.5 l (to fill; loaf tin)', '30 cupcakes (muffin tin)', '900 g')
    assert detail_lines('extra_yields', []) == ()
