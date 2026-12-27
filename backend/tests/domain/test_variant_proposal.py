"""Proposing a variant's patch from an import draft: pairing a base's lines and steps with the draft's.

The base is an invented vanilla sponge, written as the repository reads it back (ingredient names filled in):

    200 g flour, 100 g butter, 150 g sugar, 3 eggs
    1. Cream the butter and sugar until pale.         (uses butter, sugar)
    2. Beat in the eggs one at a time.                (uses eggs)
    3. Fold in the flour and bake for 30 minutes.     (uses flour, 30 min)

Each draft is a stored draft (version 1) as the review would save it. Every expected operation and pairing is worked
out by hand in the comments, and each proposal is applied to the base (`patch.apply`) to check that it gives back the
draft's lines and steps, value by value.
"""

import difflib
import itertools
import random
from dataclasses import replace

import pytest

from recipeasy.domain.catalogue import Tag
from recipeasy.domain.draft import validate_draft
from recipeasy.domain.patch import (
    AddLine,
    AddStep,
    AddTag,
    LineBody,
    RemoveLine,
    RemoveStep,
    ReplaceLine,
    ReplaceStep,
    RescaleLine,
    SetMeta,
    apply,
)
from recipeasy.domain.recipe import IngredientLine, Portion, Recipe, Step
from recipeasy.domain.variant_proposal import (
    NOT_EXPRESSED_FIELDS,
    LinePairing,
    ProblemReason,
    StepPairing,
    UnreadLine,
    _mutual_bests,
    propose,
    read_draft,
    unread_lines,
)


def uid(n: int) -> str:
    return f'00000000-0000-4000-8000-{n:012d}'


FLOUR, BUTTER, SUGAR, EGG, OIL, COCOA, MARGARINE, CASTER, VANILLA = (uid(n) for n in range(1, 10))
L_FLOUR, L_BUTTER, L_SUGAR, L_EGGS = uid(21), uid(22), uid(23), uid(24)
S_CREAM, S_EGGS, S_BAKE = uid(31), uid(32), uid(33)
BASE_ID, DRAFT_ID = uid(41), uid(42)
CHOCOLATE_TAG = uid(51)
NAMES = {
    FLOUR: 'All-purpose flour',
    BUTTER: 'Butter',
    SUGAR: 'Granulated sugar',
    EGG: 'Egg',
    OIL: 'Sunflower oil',
    COCOA: 'Cocoa powder',
    MARGARINE: 'Margarine',
    CASTER: 'Caster sugar',
    VANILLA: 'Vanilla extract',
}
# Top categories: butter and margarine are both dairy here; the two sugars are sugars; oil is an oil.
CATEGORIES = {
    FLOUR: 'flours',
    BUTTER: 'dairy',
    MARGARINE: 'dairy',
    SUGAR: 'sugars',
    CASTER: 'sugars',
    EGG: 'eggs',
    OIL: 'oils',
    COCOA: 'chocolate',
    VANILLA: 'flavourings',
}


def stored(line_id, position, quantity, unit, ingredient_id, **fields) -> IngredientLine:
    text = f'{quantity:g}' if unit is None else f'{quantity:g} {unit}'
    return IngredientLine(
        id=line_id,
        position=position,
        quantity_text=text,
        quantity=quantity,
        unit=unit,
        ingredient_id=ingredient_id,
        ingredient_name=NAMES[ingredient_id],
        **fields,
    )


BASE = Recipe(
    id=BASE_ID,
    title='Invented vanilla sponge',
    total_time_s=3600,
    lines=(
        stored(L_FLOUR, 0, 200, 'g', FLOUR),
        stored(L_BUTTER, 1, 100, 'g', BUTTER),
        stored(L_SUGAR, 2, 150, 'g', SUGAR),
        stored(L_EGGS, 3, 3, None, EGG),
    ),
    steps=(
        Step(id=S_CREAM, position=0, text='Cream the butter and sugar until pale.', input_line_ids=(L_BUTTER, L_SUGAR)),
        Step(id=S_EGGS, position=1, text='Beat in the eggs one at a time.', input_line_ids=(L_EGGS,)),
        Step(
            id=S_BAKE,
            position=2,
            text='Fold in the flour and bake for 30 minutes.',
            duration_s=1800,
            input_line_ids=(L_FLOUR,),
        ),
    ),
)

BASE_STEPS = [
    {'text': 'Cream the butter and sugar until pale.'},
    {'text': 'Beat in the eggs one at a time.'},
    {'text': 'Fold in the flour and bake for 30 minutes.'},
]


def line(text, quantity, unit, ingredient_id, **fields) -> dict:
    """A draft line as the review would save it: parsed, matched, nothing unsure."""
    return {
        'text': text,
        'quantity_text': text.split(' ')[0] if unit is None else ' '.join(text.split(' ')[:2]),
        'quantity': quantity,
        'unit': unit,
        'ingredient_id': ingredient_id,
        'name': NAMES.get(ingredient_id),
    } | fields


def base_lines() -> list[dict]:
    return [
        line('200 g flour', 200, 'g', FLOUR),
        line('100 g butter', 100, 'g', BUTTER),
        line('150 g sugar', 150, 'g', SUGAR),
        line('3 eggs', 3, None, EGG),
    ]


def draft(lines=None, steps=None, **fields) -> dict:
    return validate_draft(
        {
            'title': 'Invented chocolate sponge',
            'lines': base_lines() if lines is None else lines,
            'steps': BASE_STEPS if steps is None else steps,
        }
        | fields
    )


def ids():
    """New ids in order: the first line or step the patch adds is 901, the next 902."""
    counter = itertools.count(901)
    return lambda: uid(next(counter))


def reading(document: dict):
    return read_draft(
        document, recipe_id=DRAFT_ID, mint=lambda kind, index: uid({'line': 100, 'step': 200, 'tag': 300}[kind] + index)
    )


def proposal_for(document: dict, *, whole=True, base=BASE, tags=None, create_tags=()):
    return propose(
        base,
        reading(document),
        whole=whole,
        category_of=CATEGORIES.get,
        tags=tags or {},
        create_tags=create_tags,
        new_id=ids(),
    )


def applied(proposal, base=BASE, tags=None) -> Recipe:
    result = apply(base, proposal.operations, tags=tags or {}, variant_bases={})
    assert result.stale == ()  # the proposal applies cleanly to the base it was made against
    return result.recipe


def lines_of(recipe: Recipe) -> list[tuple]:
    """What a line says: (ingredient, quantity, unit, prep note, optional)."""
    return [(line.ingredient_id, line.quantity, line.unit, line.prep_note, line.optional) for line in recipe.lines]


def test_the_same_recipe_gives_no_operations_and_pairs_everything_for_certain():
    proposal = proposal_for(draft())

    assert proposal.operations == ()
    assert proposal.name == 'Invented chocolate sponge'  # the draft's title names the variant
    assert proposal.problems == ()
    assert proposal.lines == (
        LinePairing(L_FLOUR, 0, 'same', True, 'ingredient'),
        LinePairing(L_BUTTER, 1, 'same', True, 'ingredient'),
        LinePairing(L_SUGAR, 2, 'same', True, 'ingredient'),
        LinePairing(L_EGGS, 3, 'same', True, 'ingredient'),
    )
    assert [(s.base_step_id, s.draft_step, s.change, s.certain) for s in proposal.steps] == [
        (S_CREAM, 0, 'same', True),
        (S_EGGS, 1, 'same', True),
        (S_BAKE, 2, 'same', True),
    ]


def test_a_different_amount_is_a_rescale_and_resolves_to_the_drafts_amount():
    lines = base_lines()
    lines[0] = line('300 g flour', 300, 'g', FLOUR)  # 300 / 200 = 1.5

    proposal = proposal_for(draft(lines))

    assert proposal.operations == (RescaleLine(op='rescale_line', line_id=L_FLOUR, factor=1.5),)
    assert proposal.lines[0] == LinePairing(L_FLOUR, 0, 'rescale', True, 'ingredient')
    assert lines_of(applied(proposal)) == [
        (FLOUR, 300, 'g', None, False),
        (BUTTER, 100, 'g', None, False),
        (SUGAR, 150, 'g', None, False),
        (EGG, 3, None, None, False),
    ]


def test_a_changed_unit_or_note_is_a_replace_never_a_rescale():
    lines = base_lines()
    lines[1] = line('1 stick butter', 1, 'stick', BUTTER)  # another unit: a rescale cannot say it
    lines[2] = line('150 g sugar', 150, 'g', SUGAR, prep_note='superfine')  # the same amount, a new note

    proposal = proposal_for(draft(lines))

    assert proposal.operations == (
        ReplaceLine(
            op='replace_line',
            line_id=L_BUTTER,
            line=LineBody(quantity_text='1 stick', quantity=1, unit='stick', ingredient_id=BUTTER),
        ),
        ReplaceLine(
            op='replace_line',
            line_id=L_SUGAR,
            line=LineBody(quantity_text='150 g', quantity=150, unit='g', ingredient_id=SUGAR, prep_note='superfine'),
        ),
    )
    assert [p.change for p in proposal.lines] == ['same', 'replace', 'replace', 'same']
    assert lines_of(applied(proposal))[1:3] == [
        (BUTTER, 1, 'stick', None, False),
        (SUGAR, 150, 'g', 'superfine', False),
    ]


def test_a_swap_in_the_same_place_is_a_guessed_replace_that_keeps_the_steps_link():
    # Oil where the butter was: a different ingredient and another category, but the same place (between flour and
    # sugar), so a swap, flagged as a guess. Replacing keeps the line's id, so step 1 still uses it.
    lines = base_lines()
    lines[1] = line('90 g oil', 90, 'g', OIL)
    steps = [{'text': 'Whisk the oil and sugar until pale.'}, *BASE_STEPS[1:]]

    proposal = proposal_for(draft(lines, steps))

    assert proposal.lines[1] == LinePairing(L_BUTTER, 1, 'swap', False, 'place')
    assert proposal.operations[0] == ReplaceLine(
        op='replace_line',
        line_id=L_BUTTER,
        line=LineBody(quantity_text='90 g', quantity=90, unit='g', ingredient_id=OIL),
    )
    # Step 1's text changed in place (similar enough): a replace, its inputs kept since the draft names none.
    assert proposal.steps[0] == StepPairing(S_CREAM, 0, 'replace', False, 'place')
    assert proposal.operations[1] == ReplaceStep(
        op='replace_step',
        step_id=S_CREAM,
        step={'text': 'Whisk the oil and sugar until pale.', 'input_line_ids': [L_BUTTER, L_SUGAR]},
    )
    result = applied(proposal)
    assert lines_of(result)[1] == (OIL, 90, 'g', None, False)
    assert result.steps[0].text == 'Whisk the oil and sugar until pale.'
    assert result.steps[0].input_line_ids == (L_BUTTER, L_SUGAR)  # the oil, under the butter's id
    assert result.lines[1].id == L_BUTTER


# ---- a base still in review, with lines that could not be read (#318) ----


def test_a_draft_says_which_lines_it_was_read_without_and_where_they_sit():
    lines = [
        {'text': '1 jar of something', 'status': 'unparsed'},
        base_lines()[0],
        # The cook made the source's 120 g 130 g, and has not picked its ingredient.
        line('120 g plum puree', 130, 'g', None, name='plum puree', quantity_text='130 g', prep_note='sieved'),
        base_lines()[1] | {'confidence': {'quantity': 'low'}},
        base_lines()[2],
    ]
    document = draft(lines)
    read = reading(document)
    flour = read.recipe.lines[0].id

    assert unread_lines(validate_draft(document), read) == (
        UnreadLine(0, '1 jar of something', ProblemReason.UNPARSED, None, None),
        UnreadLine(2, '130 g plum puree, sieved', ProblemReason.NO_INGREDIENT, flour, None),
        UnreadLine(3, '100 g butter', ProblemReason.UNSURE, flour, None),
    )


@pytest.mark.parametrize(
    ('amount', 'text'),
    [
        # The unit in the text, or only in its own field: one text.
        ({'quantity_text': '175 g', 'quantity': 175, 'unit': 'g'}, '175 g plum puree'),
        ({'quantity_text': '175g', 'quantity': 175, 'unit': 'g'}, '175g plum puree'),
        ({'quantity_text': '175', 'quantity': 175, 'unit': 'g'}, '175 g plum puree'),
        ({'quantity_text': '175', 'unit': 'g'}, '175 g plum puree'),
        ({'quantity_text': '2-3', 'quantity': 3, 'unit': 'us_cup'}, '2-3 cups plum puree'),
        ({'quantity_text': '2', 'quantity': 2, 'unit': 'jars'}, '2 jars plum puree'),
        ({'quantity_text': '2 jars', 'quantity': 2, 'unit': 'jars'}, '2 jars plum puree'),
        # No unit, no number, an amount that cannot be read, or none at all: as it is written.
        ({'quantity_text': '3', 'quantity': 3}, '3 plum puree'),
        ({'quantity_text': 'a dollop'}, 'a dollop plum puree'),
        ({'quantity_text': '3-2', 'unit': 'g'}, '3-2 plum puree'),
        ({}, 'plum puree'),
    ],
)
def test_a_line_not_read_says_its_amount_with_its_unit(amount, text):
    document = draft([{'text': 'plum puree', 'name': 'plum puree', **amount}])
    [unread] = unread_lines(validate_draft(document), reading(document))
    assert (unread.text, unread.reason) == (text, ProblemReason.NO_INGREDIENT)


@pytest.mark.parametrize(
    ('text', 'quantity', 'unit', 'kept'),
    [
        # The bracket is the quantity: the plain number, as the review form saves it (`reviewFromImport`).
        ('1/2 tsp (3g)', 3, 'g', '3'),
        ('1/2 tsp (3g)', None, 'g', '3'),
        ('1 stick (113.4 g)', 113.4, 'g', '113.4'),
        # The leading number is, or both are.
        ('2 cups (475 ml)', 2, 'us_cup', '2 cups (475 ml)'),
        ('100 g (100 g)', 100, 'g', '100 g (100 g)'),
        ('200 g', 200, 'g', '200 g'),
        ('a pinch', None, None, 'a pinch'),
        # Not a number that writes short and exactly.
        ('1 stick (113.39809 g)', 113.39809, 'g', '1 stick (113.39809 g)'),
    ],
)
def test_a_bracketed_amount_taken_as_the_quantity_is_read_as_the_plain_number(text, quantity, unit, kept):
    raw = {'text': f'{text} sugar', 'quantity_text': text, 'quantity': quantity, 'unit': unit, 'ingredient_id': SUGAR}
    read = reading(draft([raw]))
    assert read.problems == ()
    [found] = read.recipe.lines
    assert (found.quantity_text, found.unit) == (kept, unit)
    assert found.quantity == (3 if kept == '3' else quantity)


@pytest.mark.parametrize('after', [None, L_FLOUR, L_BUTTER, L_SUGAR])
@pytest.mark.parametrize(('group', 'paired'), [(None, False), ('For the icing', True)])
def test_no_swap_is_guessed_by_place_while_a_base_line_of_its_group_is_not_read(after, group, paired):
    # Oil between the flour and the sugar, where the base has butter; the line not read may be the one it replaces,
    # wherever that sits in the group, but not from another group.
    lines = base_lines()
    lines[1] = line('90 g oil', 90, 'g', OIL)
    unread = UnreadLine(1, '120 g plum puree', ProblemReason.NO_INGREDIENT, after, group)

    proposal = propose(BASE, reading(draft(lines)), category_of=CATEGORIES.get, new_id=ids(), base_unread=[unread])

    if paired:
        assert LinePairing(L_BUTTER, 1, 'swap', False, 'place') in proposal.lines
    else:
        assert LinePairing(None, 1, 'add', True, None) in proposal.lines
        assert LinePairing(L_BUTTER, None, 'remove', True, None) in proposal.lines


@pytest.mark.parametrize(
    ('whole', 'unread_group', 'paired'),
    [
        (True, None, False),
        (True, 'For the icing', True),  # the margarine is in no group: in a whole draft, not the icing's
        (False, None, False),
        (False, 'For the icing', False),  # a changes-only line with no group may be any group's
    ],
)
def test_no_swap_is_guessed_by_category_while_a_base_line_it_may_replace_is_not_read(whole, unread_group, paired):
    # 250 g flour is the base's flour, x1.25, for certain. Margarine is dairy like the butter, but the line not read
    # may be dairy too. It comes last, so its place says nothing.
    lines = [line('250 g flour', 250, 'g', FLOUR), line('100 g margarine', 100, 'g', MARGARINE)]
    unread = UnreadLine(4, '120 g invented ricotta', ProblemReason.NO_INGREDIENT, L_EGGS, unread_group)

    proposal = propose(
        BASE, reading(draft(lines)), whole=whole, category_of=CATEGORIES.get, new_id=ids(), base_unread=[unread]
    )

    assert proposal.lines[0] == LinePairing(L_FLOUR, 0, 'rescale', True, 'ingredient')
    assert proposal.lines[1] == (
        LinePairing(L_BUTTER, 1, 'swap', False, 'category') if paired else LinePairing(None, 1, 'add', True, None)
    )


def test_a_swap_in_the_same_category_pairs_even_out_of_place():
    # Margarine (dairy, like butter) last instead of second: no place match, but the one dairy line each side.
    lines = [base_lines()[0], base_lines()[2], base_lines()[3], line('100 g margarine', 100, 'g', MARGARINE)]

    proposal = proposal_for(draft(lines))

    assert LinePairing(L_BUTTER, 3, 'swap', False, 'category') in proposal.lines
    assert proposal.operations == (
        ReplaceLine(
            op='replace_line',
            line_id=L_BUTTER,
            line=LineBody(quantity_text='100 g', quantity=100, unit='g', ingredient_id=MARGARINE),
        ),
    )
    assert proposal.not_expressed == ('line_order',)  # v1 cannot move a line: it stays second
    assert [line.ingredient_id for line in applied(proposal).lines] == [FLOUR, MARGARINE, SUGAR, EGG]


def test_two_equally_good_candidates_pair_neither_they_become_a_remove_and_an_add():
    # The base has two sugars in no paired place; the draft one caster sugar, last. Both base sugars are its
    # category: a tie, never chosen for the cook, so both are removed and the caster sugar is added.
    base = Recipe(
        id=BASE_ID,
        title='Invented two-sugar sponge',
        lines=(
            stored(L_FLOUR, 0, 200, 'g', FLOUR),
            stored(L_SUGAR, 1, 100, 'g', SUGAR),
            stored(L_BUTTER, 2, 50, 'g', SUGAR),
        ),
    )
    lines = [line('200 g flour', 200, 'g', FLOUR), line('150 g caster sugar', 150, 'g', CASTER)]

    proposal = proposal_for(draft(lines, []), base=base)

    assert proposal.operations == (
        AddLine(
            op='add_line',
            after_line_id=L_FLOUR,
            line={'id': uid(901), 'quantity_text': '150 g', 'quantity': 150, 'unit': 'g', 'ingredient_id': CASTER},
        ),
        RemoveLine(op='remove_line', line_id=L_SUGAR),
        RemoveLine(op='remove_line', line_id=L_BUTTER),
    )
    assert LinePairing(None, 1, 'add', True, None) in proposal.lines
    assert [line.ingredient_id for line in applied(proposal, base).lines] == [FLOUR, CASTER]


def test_an_added_line_goes_after_the_draft_line_before_it_and_a_step_can_use_it():
    # Cocoa after the flour; the bake step now uses both, by the draft's indexes (0: flour, 1: cocoa).
    lines = base_lines()
    lines.insert(1, line('30 g cocoa', 30, 'g', COCOA))
    steps = [*BASE_STEPS[:2], {'text': 'Fold in the flour and bake for 30 minutes.', 'input_lines': [0, 1]}]

    proposal = proposal_for(draft(lines, steps))

    cocoa = uid(901)
    assert proposal.operations == (
        AddLine(
            op='add_line',
            after_line_id=L_FLOUR,
            line={'id': cocoa, 'quantity_text': '30 g', 'quantity': 30, 'unit': 'g', 'ingredient_id': COCOA},
        ),
        # Only the inputs changed: the step now also uses the cocoa. Its duration stays the base's (the draft gives
        # none).
        ReplaceStep(
            op='replace_step',
            step_id=S_BAKE,
            step={
                'text': 'Fold in the flour and bake for 30 minutes.',
                'duration_s': 1800,
                'input_line_ids': [L_FLOUR, cocoa],
            },
        ),
    )
    result = applied(proposal)
    assert [line.ingredient_id for line in result.lines] == [FLOUR, COCOA, BUTTER, SUGAR, EGG]
    assert result.steps[2].input_line_ids == (L_FLOUR, cocoa)
    assert result.steps[2].duration_s == 1800


def test_a_line_and_a_step_the_draft_lacks_are_removed():
    # No eggs, and no egg step: the line and the step go, and nothing else changes.
    proposal = proposal_for(draft(base_lines()[:3], [BASE_STEPS[0], BASE_STEPS[2]]))

    assert proposal.operations == (
        RemoveLine(op='remove_line', line_id=L_EGGS),
        RemoveStep(op='remove_step', step_id=S_EGGS),
    )
    assert LinePairing(L_EGGS, None, 'remove', True, None) in proposal.lines
    assert StepPairing(S_EGGS, None, 'remove', True, None) in proposal.steps
    result = applied(proposal)
    assert [line.ingredient_id for line in result.lines] == [FLOUR, BUTTER, SUGAR]
    assert [step.text for step in result.steps] == [
        'Cream the butter and sugar until pale.',
        'Fold in the flour and bake for 30 minutes.',
    ]


def test_a_changed_step_is_replaced_and_an_unrelated_new_one_added():
    steps = [
        BASE_STEPS[0],
        BASE_STEPS[1],
        {'text': 'Fold in the flour and bake for 35 minutes.', 'duration_s': 2100},  # one word and the time differ
        {'text': 'Dust with icing sugar once cool.'},  # nothing like any base step: added after it
    ]

    proposal = proposal_for(draft(steps=steps))

    assert proposal.steps[2] == StepPairing(S_BAKE, 2, 'replace', False, 'place')
    assert proposal.steps[3] == StepPairing(None, 3, 'add', True, None)
    assert proposal.operations == (
        ReplaceStep(
            op='replace_step',
            step_id=S_BAKE,
            step={
                'text': 'Fold in the flour and bake for 35 minutes.',
                'duration_s': 2100,
                'input_line_ids': [L_FLOUR],
            },
        ),
        AddStep(op='add_step', after_step_id=S_BAKE, step={'id': uid(901), 'text': 'Dust with icing sugar once cool.'}),
    )
    result = applied(proposal)
    assert [(step.text, step.duration_s) for step in result.steps] == [
        ('Cream the butter and sugar until pale.', None),
        ('Beat in the eggs one at a time.', None),
        ('Fold in the flour and bake for 35 minutes.', 2100),
        ('Dust with icing sugar once cool.', None),
    ]


def test_an_unmatched_ingredient_is_reported_never_guessed_and_its_base_line_is_kept():
    # The butter line names no catalogue ingredient (the import matched none): it is left out and reported. Its
    # name is the base butter's, so the base butter is kept rather than removed: removing it would be a guess.
    lines = base_lines()
    lines[1] = {'text': '100 g butter', 'quantity_text': '100 g', 'quantity': 100, 'unit': 'g', 'name': 'butter'}

    proposal = proposal_for(draft(lines))

    [problem] = proposal.problems
    assert (problem.part, problem.index, problem.reason) == ('line', 1, ProblemReason.NO_INGREDIENT)
    assert proposal.operations == ()
    assert LinePairing(L_BUTTER, None, 'kept', False, 'name') in proposal.lines
    assert all(p.draft_line != 1 for p in proposal.lines)


def test_an_unparsed_or_unsure_line_is_reported_and_its_amount_never_guessed():
    lines = base_lines()
    lines[0] = line('200 g flour', 200, 'g', FLOUR, confidence={'quantity': 'low'})  # read low, not checked
    lines[2] = {'text': 'sugar to your liking (lots)', 'status': 'unparsed'}
    lines.append(
        line('1 tsp vanilla', 1, 'tsp', VANILLA, confidence={'unit': 'low'}, checked=['unit'])
    )  # checked: fine

    proposal = proposal_for(draft(lines))

    assert [(p.index, p.reason) for p in proposal.problems] == [
        (0, ProblemReason.UNSURE),
        (2, ProblemReason.UNPARSED),
    ]
    assert proposal.problems[0].field == 'quantity'
    # The flour is kept (a line of its name was unreadable); the sugar has no name to hold it by, so it is removed.
    assert LinePairing(L_FLOUR, None, 'kept', False, 'name') in proposal.lines
    assert RemoveLine(op='remove_line', line_id=L_SUGAR) in proposal.operations


def test_title_times_and_servings_become_the_name_and_a_set_meta_only_where_they_differ():
    proposal = proposal_for(draft(total_time_s=3600, work_time_s=1200, servings_low=8, servings_high=10))

    # Total time is the base's already; the work time and the servings are new.
    assert proposal.operations == (SetMeta(op='set_meta', work_time_s=1200, servings_low=8, servings_high=10),)
    result = applied(proposal)
    assert (result.work_time_s, result.total_time_s, result.servings_low, result.servings_high) == (1200, 3600, 8, 10)


def test_what_no_operation_can_set_is_listed_and_kept_from_the_base():
    proposal = proposal_for(
        draft(yield_quantity=2, yield_unit='layers', tin_size='20 cm round', notes='Keeps for 3 days.')
    )

    assert proposal.operations == ()
    assert proposal.not_expressed == ('yield', 'tin_size', 'notes')


def test_a_draft_that_changes_all_no_operation_can_set_lists_every_not_expressed_field():
    # Everything v1 has no operation for, at once: the last two lines swapped, and the steps reversed.
    lines = base_lines()
    document = draft(
        [*lines[:-2], lines[-1], lines[-2]],
        BASE_STEPS[::-1],
        yield_quantity=2,
        yield_unit='layers',
        extra_yields=[{'quantity': 18, 'unit': 'cupcakes'}],
        tin_size='20 cm round',
        description='An invented sponge.',
        notes='Keeps for 3 days.',
    )
    every = ('yield', 'extra_yields', 'tin_size', 'description', 'notes', 'line_order', 'step_order')
    assert every == NOT_EXPRESSED_FIELDS
    assert proposal_for(document).not_expressed == every


def test_a_tag_the_library_has_is_added_by_id_and_a_new_one_reported():
    tags = {CHOCOLATE_TAG: Tag(CHOCOLATE_TAG, 'Chocolate', 'other')}
    document = draft(tags=[{'name': 'chocolate', 'kind': 'other'}, {'name': 'Invented party', 'kind': 'occasion'}])

    proposal = proposal_for(document, tags=tags)

    assert proposal.operations == (AddTag(op='add_tag', tag_id=CHOCOLATE_TAG),)
    [problem] = proposal.problems
    assert (problem.part, problem.reason, problem.field) == ('tag', ProblemReason.NEW_TAG, 'Invented party')
    assert problem.message == (
        'no tag "Invented party" yet: to add it, press "Create tag" under Tags in this variant\'s full review'
    )
    assert proposal.new_tags == ()


def test_a_new_tag_the_cook_asked_for_is_for_the_save_to_create_and_no_problem():
    tags = {CHOCOLATE_TAG: Tag(CHOCOLATE_TAG, 'Chocolate', 'other')}
    names = [('Chocolate', 'other'), ('Invented party', 'occasion'), ('Invented picnic', 'occasion')]
    document = draft(tags=[{'name': name, 'kind': kind} for name, kind in names])

    # By name key; one there is now is added by its id, and one the draft has not is nothing to create.
    proposal = proposal_for(document, tags=tags, create_tags=['invented  PARTY', 'chocolate', 'Invented feast'])

    assert proposal.operations == (AddTag(op='add_tag', tag_id=CHOCOLATE_TAG),)
    assert [(tag.name, tag.kind) for tag in proposal.new_tags] == [('Invented party', 'occasion')]
    assert [(p.reason, p.field) for p in proposal.problems] == [(ProblemReason.NEW_TAG, 'Invented picnic')]


def test_a_tag_of_no_name_is_neither_added_nor_asked_for():
    # A tag row left empty in the import's review, as a draft stored before #383 may hold.
    proposal = proposal_for(draft(tags=[{'name': '', 'kind': 'type'}, {'name': '\u200f', 'kind': 'type'}]))

    assert proposal.operations == ()
    assert proposal.problems == ()


def test_a_draft_with_no_title_reports_it():
    proposal = proposal_for(draft(title=None))

    assert proposal.name is None
    assert [p.reason for p in proposal.problems] == [ProblemReason.NO_NAME]


def test_a_changes_only_draft_keeps_what_it_does_not_list():
    # A model's reading of a variant beside its base lists only what it changes: more flour and some cocoa, and one
    # new step. Nothing the draft leaves out is removed.
    lines = [line('300 g flour', 300, 'g', FLOUR), line('30 g cocoa', 30, 'g', COCOA)]
    steps = [{'text': 'Sift the cocoa with the flour.'}]

    proposal = proposal_for(draft(lines, steps), whole=False)

    cocoa, sift = uid(901), uid(902)
    assert proposal.operations == (
        RescaleLine(op='rescale_line', line_id=L_FLOUR, factor=1.5),
        AddLine(
            op='add_line',
            after_line_id=L_FLOUR,
            line={'id': cocoa, 'quantity_text': '30 g', 'quantity': 30, 'unit': 'g', 'ingredient_id': COCOA},
        ),
        # No draft step before it to follow: placed last, a guess.
        AddStep(op='add_step', after_step_id=S_BAKE, step={'id': sift, 'text': 'Sift the cocoa with the flour.'}),
    )
    assert LinePairing(L_BUTTER, None, 'kept', True, None) in proposal.lines
    assert StepPairing(None, 0, 'add', False, None) in proposal.steps
    result = applied(proposal)
    assert lines_of(result) == [
        (FLOUR, 300, 'g', None, False),
        (COCOA, 30, 'g', None, False),
        (BUTTER, 100, 'g', None, False),
        (SUGAR, 150, 'g', None, False),
        (EGG, 3, None, None, False),
    ]
    assert [step.text for step in result.steps][-1] == 'Sift the cocoa with the flour.'


def test_a_whole_variant_resolves_back_to_the_draft_line_for_line_and_step_for_step():
    # The round trip: a chocolate sponge with cocoa added first, more flour, oil for butter (in its place), no eggs;
    # steps changed to match. Resolving the base with the proposal gives the draft's lines and steps, each value as
    # the draft has it.
    lines = [
        line('30 g cocoa', 30, 'g', COCOA, prep_note='sifted'),
        line('250 g flour', 250, 'g', FLOUR),
        line('90 g oil', 90, 'g', OIL),
        line('150 g sugar', 150, 'g', SUGAR),
    ]
    steps = [
        {'text': 'Whisk the oil and sugar until pale.', 'input_lines': [2, 3]},
        {'text': 'Fold in the flour and cocoa and bake for 30 minutes.', 'duration_s': 1800, 'input_lines': [1, 0]},
    ]

    proposal = proposal_for(draft(lines, steps))

    assert proposal.problems == ()
    assert [(p.base_line_id, p.draft_line, p.change, p.certain) for p in proposal.lines] == [
        (None, 0, 'add', True),
        (L_FLOUR, 1, 'rescale', True),
        (L_BUTTER, 2, 'swap', False),
        (L_SUGAR, 3, 'same', True),
        (L_EGGS, None, 'remove', True),
    ]
    result = applied(proposal)
    cocoa = uid(901)
    assert [line.id for line in result.lines] == [cocoa, L_FLOUR, L_BUTTER, L_SUGAR]
    assert lines_of(result) == [
        (COCOA, 30, 'g', 'sifted', False),
        (FLOUR, 250, 'g', None, False),
        (OIL, 90, 'g', None, False),
        (SUGAR, 150, 'g', None, False),
    ]
    assert [(s.id, s.text, s.duration_s, s.input_line_ids) for s in result.steps] == [
        (S_CREAM, 'Whisk the oil and sugar until pale.', None, (L_BUTTER, L_SUGAR)),
        (S_BAKE, 'Fold in the flour and cocoa and bake for 30 minutes.', 1800, (L_FLOUR, cocoa)),
    ]


def test_a_portion_typed_in_the_draft_is_kept_in_the_lines_unit():
    # The cream step takes half the sugar; the draft types it as "75 g" of line 2.
    steps = [
        {
            'text': 'Cream the butter and sugar until pale.',
            'input_lines': [1, 2],
            'portions': [{'line': 2, 'text': '75 g'}],
        },
        *BASE_STEPS[1:],
    ]

    proposal = proposal_for(draft(steps=steps))

    [operation] = proposal.operations
    assert operation.step.portions[L_SUGAR].model_dump() == {'kind': 'amount', 'value': 75, 'unit': 'g'}
    result = applied(proposal)
    assert result.steps[0].portion(L_SUGAR).value == pytest.approx(75)


# ---- after review ----


def test_a_reworded_step_keeps_its_amount_of_a_rescaled_line_scaled():
    # The cream step takes 50 g of the 100 g butter. The draft doubles the butter and rewords the step, naming no
    # inputs: the step keeps the base's inputs, and its 50 g scales with the line to 100 g, as the rescale scales it.
    base = Recipe(
        id=BASE_ID,
        title='Invented vanilla sponge',
        lines=(stored(L_BUTTER, 0, 100, 'g', BUTTER), stored(L_SUGAR, 1, 150, 'g', SUGAR)),
        steps=(
            Step(
                id=S_CREAM,
                position=0,
                text='Cream half the butter with the sugar.',
                input_line_ids=(L_BUTTER, L_SUGAR),
                portions=((L_BUTTER, Portion('amount', 50)),),
            ),
        ),
    )
    lines = [line('200 g butter', 200, 'g', BUTTER), line('150 g sugar', 150, 'g', SUGAR)]

    proposal = proposal_for(draft(lines, [{'text': 'Cream half the butter with all the sugar.'}]), base=base)

    result = applied(proposal, base)
    assert result.lines[0].quantity == 200
    assert result.steps[0].portion(L_BUTTER).value == pytest.approx(100)


def test_an_amount_a_line_cannot_hold_is_a_problem_not_an_error():
    # A draft allows a quantity of 0 (validate_draft already refuses a typed amount over 200 characters).
    lines = base_lines()
    lines[0] = lines[0] | {'quantity': 0}

    proposal = proposal_for(draft(lines))

    assert [(p.index, p.reason) for p in proposal.problems] == [(0, ProblemReason.AMOUNT)]


def test_a_base_line_of_quantity_0_is_never_divided_by():
    base = Recipe(id=BASE_ID, title='Invented sponge', lines=(stored(L_FLOUR, 0, 200, 'g', FLOUR),))
    base = Recipe(id=BASE_ID, title=base.title, lines=(replace(base.lines[0], quantity=0.0),))

    proposal = proposal_for(draft([line('250 g flour', 250, 'g', FLOUR)], []), base=base)

    assert [op.op for op in proposal.operations] == ['replace_line']


def test_a_step_time_too_long_is_reported_and_left_unset():
    steps = [*BASE_STEPS[:2], {'text': BASE_STEPS[2]['text'], 'duration_s': 400 * 24 * 3600}]

    proposal = proposal_for(draft(steps=steps))

    assert [(p.part, p.index, p.field) for p in proposal.problems] == [('step', 2, 'duration_s')]
    assert proposal.operations == ()  # the base's 30 minutes stay


def test_a_line_written_without_its_group_pairs_only_as_a_guess_and_never_between_two():
    base = Recipe(
        id=BASE_ID,
        title='Invented crumble cake',
        lines=(
            stored(L_BUTTER, 0, 100, 'g', BUTTER, group_label='Cake'),
            stored(L_SUGAR, 1, 50, 'g', BUTTER, group_label='Streusel'),
        ),
    )
    # Butter twice in the base, once with no group in a changes-only draft: which one is a choice, never made.
    two = proposal_for(draft([line('75 g butter', 75, 'g', BUTTER)], []), whole=False, base=base)
    assert [op.op for op in two.operations] == ['add_line']
    # With one butter only, it pairs, as a guess.
    one_base = Recipe(id=BASE_ID, title='Invented cake', lines=(base.lines[0],))
    one = proposal_for(draft([line('75 g butter', 75, 'g', BUTTER)], []), whole=False, base=one_base)
    assert one.lines[0] == LinePairing(L_BUTTER, 0, 'rescale', False, 'ingredient_other_group')


# ---- one sub-recipe on several lines (#446): 1 ganache (white) and 1 ganache (dark), by their variants ----

GANACHE, WHITE, DARK, MINT = uid(61), uid(62), uid(63), uid(64)
L_WHITE, L_DARK = uid(71), uid(72)


def ganache_cake(*groups: str | None) -> Recipe:
    """A cake with 1 white and 1 dark ganache, in these groups."""
    lines = tuple(
        IngredientLine(
            id=line_id,
            position=i,
            group_label=group,
            quantity_text='1',
            quantity=1,
            sub_recipe_id=GANACHE,
            sub_recipe_variant_id=variant,
        )
        for i, (line_id, variant, group) in enumerate(zip((L_WHITE, L_DARK), (WHITE, DARK), groups, strict=True))
    )
    return Recipe(id=BASE_ID, title='Invented ganache cake', lines=lines)


def ganache(variant: str | None, **fields) -> dict:
    return line('1 ganache', 1, None, None, sub_recipe_id=GANACHE, sub_recipe_variant_id=variant, **fields)


def pairs_of(proposal) -> list[tuple]:
    return [(p.base_line_id, p.draft_line, p.change, p.certain, p.basis) for p in proposal.lines]


def operations_of(proposal) -> list[tuple]:
    """Each operation's name, its line and the variant it switches to."""
    return [(op.op, op.line_id, getattr(op, 'variant_id', None)) for op in proposal.operations]


@pytest.mark.parametrize(('whole', 'left'), [(True, 'remove'), (False, 'kept')])
def test_a_sub_recipe_line_pairs_with_the_one_of_its_own_variant(whole, left):
    proposal = proposal_for(draft([ganache(DARK)], []), whole=whole, base=ganache_cake(None, None))

    assert pairs_of(proposal) == [(L_DARK, 0, 'same', True, 'ingredient'), (L_WHITE, None, left, True, None)]
    assert operations_of(proposal) == ([('remove_line', L_WHITE, None)] if whole else [])


def test_sub_recipe_lines_in_another_order_pair_by_variant():
    proposal = proposal_for(draft([ganache(DARK), ganache(WHITE)], []), base=ganache_cake(None, None))

    assert proposal.operations == ()
    assert [p.base_line_id for p in proposal.lines] == [L_DARK, L_WHITE]


def test_an_exact_match_is_taken_before_a_line_listed_earlier_is_switched():
    # Mint comes first in the draft, but the dark one is there as it was: the white one became mint.
    proposal = proposal_for(draft([ganache(MINT), ganache(DARK)], []), base=ganache_cake(None, None))

    assert pairs_of(proposal) == [
        (L_WHITE, 0, 'replace', True, 'ingredient'),
        (L_DARK, 1, 'same', True, 'ingredient'),
    ]
    assert operations_of(proposal) == [('switch_sub_variant', L_WHITE, MINT)]


@pytest.mark.parametrize('variant', [MINT, None])
def test_with_no_exact_match_two_equally_good_lines_are_a_guess(variant):
    proposal = proposal_for(draft([ganache(variant)], []), whole=False, base=ganache_cake(None, None))

    assert pairs_of(proposal) == [(L_WHITE, 0, 'replace', False, 'ingredient'), (L_DARK, None, 'kept', True, None)]
    assert operations_of(proposal) == [('switch_sub_variant', L_WHITE, variant)]


def test_two_draft_lines_that_may_be_the_one_base_line_are_a_guess():
    base = replace(ganache_cake(None, None), lines=ganache_cake(None, None).lines[:1])

    proposal = proposal_for(draft([ganache(MINT), ganache(DARK)], []), base=base)

    assert [(p.base_line_id, p.draft_line, p.certain) for p in proposal.lines] == [(L_WHITE, 0, False), (None, 1, True)]


def test_a_sub_recipe_line_without_its_group_finds_the_one_of_its_variant_as_a_guess():
    base = ganache_cake('Filling', 'Topping')

    exact = proposal_for(draft([ganache(DARK)], []), whole=False, base=base)
    neither = proposal_for(draft([ganache(MINT)], []), whole=False, base=base)

    assert pairs_of(exact)[0] == (L_DARK, 0, 'same', False, 'ingredient_other_group')
    assert exact.operations == ()
    assert pairs_of(neither)[0][:3] == (None, 0, 'add')  # two groups it may belong to: never chosen


# White in no group, dark in "Topping"; a draft's "2 dark ganache" with no group.
TWO_DARK = ganache(DARK) | {'quantity': 2, 'quantity_text': '2'}


def test_a_changes_only_line_without_its_group_is_the_one_of_its_variant_in_any_group():
    # Not the white one in no group, rescaled and switched to dark.
    proposal = proposal_for(draft([TWO_DARK], []), whole=False, base=ganache_cake(None, 'Topping'))

    assert pairs_of(proposal) == [
        (L_DARK, 0, 'rescale', False, 'ingredient_other_group'),
        (L_WHITE, None, 'kept', True, None),
    ]
    result = [(row.id, row.quantity, row.sub_recipe_variant_id, row.group_label) for row in applied_lines(proposal)]
    assert result == [(L_WHITE, 1, WHITE, None), (L_DARK, 2, DARK, 'Topping')]


def applied_lines(proposal, base=None):
    result = apply(base or ganache_cake(None, 'Topping'), proposal.operations, tags={}, variant_bases={})
    return result.recipe.lines


L_SIDE = uid(73)


def test_a_changes_only_line_without_its_group_is_one_of_its_variant_when_two_groups_have_it():
    # White in no group, dark in "Topping" and in "Side" (#471): "2 dark ganache" is one of the dark ones, a guess
    # the cook is asked about, never the white one switched to dark.
    cake = ganache_cake(None, 'Topping')
    side = replace(cake.lines[1], id=L_SIDE, position=2, group_label='Side')
    base = replace(cake, lines=(*cake.lines, side))

    proposal = proposal_for(draft([TWO_DARK], []), whole=False, base=base)

    assert pairs_of(proposal) == [
        (L_DARK, 0, 'rescale', False, 'ingredient_other_group'),
        (L_WHITE, None, 'kept', True, None),
        (L_SIDE, None, 'kept', True, None),
    ]
    result = [
        (row.id, row.quantity, row.sub_recipe_variant_id, row.group_label) for row in applied_lines(proposal, base)
    ]
    assert result == [(L_WHITE, 1, WHITE, None), (L_DARK, 2, DARK, 'Topping'), (L_SIDE, 1, DARK, 'Side')]


def test_in_a_whole_recipe_a_line_of_its_group_pairs_as_a_guess_while_its_variant_is_elsewhere():
    # The white one became dark and the topping went, or the white one went and the topping moved: not known which.
    proposal = proposal_for(draft([TWO_DARK], []), base=ganache_cake(None, 'Topping'))

    assert pairs_of(proposal) == [(L_WHITE, 0, 'rescale', False, 'ingredient'), (L_DARK, None, 'remove', False, None)]


def test_a_base_line_whose_variant_the_draft_has_in_another_group_pairs_as_a_guess():
    # Mint where the white one was, and white in a new group: switched, or moved with mint added.
    base = replace(ganache_cake(None, None), lines=ganache_cake(None, None).lines[:1])
    proposal = proposal_for(draft([ganache(MINT), ganache(WHITE, group_label='Topping')], []), base=base)

    assert pairs_of(proposal)[0] == (L_WHITE, 0, 'replace', False, 'ingredient')


def test_a_whole_recipes_line_is_certain_when_the_other_group_has_its_own():
    lines = [ganache(MINT), ganache(DARK, group_label='Topping')]
    proposal = proposal_for(draft(lines, []), base=ganache_cake(None, 'Topping'))

    assert pairs_of(proposal) == [
        (L_WHITE, 0, 'replace', True, 'ingredient'),
        (L_DARK, 1, 'same', True, 'ingredient'),
    ]


def test_a_changes_only_line_without_its_group_is_a_guess_while_another_group_has_the_recipe():
    base = ganache_cake(None, 'Topping')
    twice = replace(base, lines=(base.lines[0], replace(base.lines[1], sub_recipe_variant_id=WHITE)))

    mint = proposal_for(draft([ganache(MINT)], []), whole=False, base=base)
    white = proposal_for(draft([ganache(WHITE)], []), whole=False, base=twice)
    known = proposal_for(draft([ganache(WHITE)], []), whole=False, base=base)

    assert pairs_of(mint)[0] == (L_WHITE, 0, 'replace', False, 'ingredient')
    assert pairs_of(white)[0] == (L_WHITE, 0, 'same', False, 'ingredient')  # a white one in each place
    assert pairs_of(known)[0] == (L_WHITE, 0, 'same', True, 'ingredient')


def test_a_removal_that_hangs_on_a_guessed_pairing_is_a_guess_until_the_cook_pairs_it():
    base = ganache_cake(None, None)
    document = draft([ganache(MINT)], [])
    paired = propose(base, reading(document), new_id=ids(), line_pairs={0: L_DARK})

    assert pairs_of(proposal_for(document, base=base)) == [
        (L_WHITE, 0, 'replace', False, 'ingredient'),
        (L_DARK, None, 'remove', False, None),
    ]
    assert pairs_of(paired) == [(L_DARK, 0, 'replace', True, 'cook'), (L_WHITE, None, 'remove', True, None)]


def test_a_base_line_held_by_an_unread_line_of_its_name_is_never_swapped_away():
    # "eggs" names no ingredient yet: the base's Egg is held (plural or not), so the vanilla added in its place is an
    # add, never a swap of the eggs. The butter's removal is no longer sure while a draft line is unread.
    lines = [*base_lines()[:3], {'text': '3 eggs', 'quantity_text': '3', 'quantity': 3, 'name': 'eggs'}]
    lines.append(line('1 tsp vanilla', 1, 'tsp', VANILLA))

    proposal = proposal_for(draft(lines, BASE_STEPS))

    assert LinePairing(L_EGGS, None, 'kept', False, 'name') in proposal.lines
    assert [op.op for op in proposal.operations] == ['add_line']


def test_a_changes_only_draft_asks_the_cook_to_check_each_change_its_source_words():
    document = draft([line('300 g flour', 300, 'g', FLOUR)], [], variant_changes=['Leave out the eggs.'])

    proposal = proposal_for(document, whole=False)

    [problem] = proposal.problems
    assert (problem.reason, problem.field) == (ProblemReason.CHANGES_TEXT, 'variant_changes')
    assert 'Leave out the eggs.' in problem.message
    # Beside a whole draft too (#320): changes in words are the best sign that it is not whole after all.
    [problem] = [p for p in proposal_for(document).problems if p.reason == ProblemReason.CHANGES_TEXT]
    assert 'Leave out the eggs.' in problem.message


LINKED = uid(61)
VEGAN_LINES = [
    line('200 g flour', 200, 'g', FLOUR),
    line('100 g margarine', 100, 'g', MARGARINE),
    line('150 g sugar', 150, 'g', SUGAR),
]


def vegan(lines, steps, **fields):
    """A version the model read as written out in full, beside its base."""
    return draft(lines, steps, variant_of_import=LINKED, variant_complete=True, **fields)


def reasons(proposal):
    return [(p.reason, p.field) for p in proposal.problems]


def test_an_ordinary_vegan_version_has_nothing_to_check():
    # The butter swapped, the eggs and their step left out: 3 of 4 lines and 2 of 3 steps.
    proposal = proposal_for(vegan(VEGAN_LINES, [BASE_STEPS[0], BASE_STEPS[2]]))
    assert proposal.problems == ()
    assert [op for op in proposal.operations if isinstance(op, RemoveLine)] == [
        RemoveLine(op='remove_line', line_id=L_EGGS)
    ]


def test_a_method_written_in_other_words_has_nothing_to_check():
    # No step pairs, so all three are removed, but as many take their place.
    steps = [{'text': 'Whisk everything wet.'}, {'text': 'Stir through dry goods.'}, {'text': 'Cook till golden.'}]
    assert proposal_for(vegan(VEGAN_LINES, steps)).problems == ()


@pytest.mark.parametrize('steps', [[], [{'text': 'Make as the loaf above.'}]])
def test_a_complete_version_that_loses_most_of_the_method_is_for_the_cook_to_check(steps):
    proposal = proposal_for(vegan(VEGAN_LINES, steps))
    assert reasons(proposal) == [(ProblemReason.MOSTLY_REMOVED, 'steps')]


def test_a_complete_version_that_loses_most_of_the_ingredients_is_for_the_cook_to_check():
    for lines in ([], VEGAN_LINES[:2]):  # none, or 2 of the base's 4
        proposal = proposal_for(vegan(lines, BASE_STEPS))
        assert reasons(proposal) == [(ProblemReason.MOSTLY_REMOVED, 'lines')]


def test_an_import_the_cook_compares_with_a_recipe_is_not_asked_about():
    # Not the model's link: the cook chose the base, and sees what is removed.
    assert proposal_for(draft(VEGAN_LINES, [])).problems == ()


def test_a_changes_only_version_that_says_no_change_is_for_the_cook_to_check():
    # A full list with "method as above" is not complete, so the base's eggs are kept: never unseen.
    document = draft(VEGAN_LINES, [], variant_of_import=LINKED)
    [problem] = proposal_for(document, whole=False).problems
    assert problem.reason == ProblemReason.KEPT_UNSAID
    assert problem.message.startswith('1 ingredient ')  # the eggs; the margarine takes the butter's place


def test_a_changes_only_version_is_not_asked_about_twice_or_with_nothing_kept():
    said = draft(VEGAN_LINES, [], variant_of_import=LINKED, variant_changes=['Leave out the eggs.'])
    assert [reason for reason, _ in reasons(proposal_for(said, whole=False))] == [ProblemReason.CHANGES_TEXT]
    eggs = line('2 eggs', 2, None, EGG)
    nothing_kept = draft([*VEGAN_LINES, eggs], [], variant_of_import=LINKED)
    assert proposal_for(nothing_kept, whole=False).problems == ()


@pytest.mark.parametrize(('whole', 'fate'), [(True, 'removed'), (False, 'kept from the original recipe')])
def test_a_version_cut_off_at_the_documents_edge_is_for_the_cook_to_check(whole, fate):
    document = draft(VEGAN_LINES, BASE_STEPS, variant_of_import=LINKED, variant_cut_off=True)
    [problem] = proposal_for(document, whole=whole).problems
    assert problem.reason == ProblemReason.CUT_OFF
    assert fate in problem.message


# ---- pairing long recipes takes work in proportion to the pairs, not to their square ----


def test_mutual_bests_are_each_the_others_single_best():
    # Base 0: draft 0 is its best (3), and it is draft 0's. Base 1: its best (2) is draft 1, tied there with base 2.
    # Base 3: two equal bests. Base 4 and draft 5 have only each other.
    scores = {(0, 0): 3, (0, 1): 1, (1, 0): 1, (1, 1): 2, (2, 1): 2, (3, 3): 2, (3, 4): 2, (4, 5): 1}
    assert _mutual_bests(scores) == [(0, 0), (4, 5)]


def test_mutual_bests_agree_with_their_definition_on_many_ties():
    rng = random.Random(7)
    for _ in range(200):
        scores = {(b, d): rng.randint(1, 4) for b in range(6) for d in range(6) if rng.random() < 0.6}
        expected = []
        for (b, d), value in scores.items():
            rivals = [v for (bb, dd), v in scores.items() if (bb == b) != (dd == d)]  # in its row or its column
            if all(v < value for v in rivals):
                expected.append((b, d))
        assert _mutual_bests(scores) == expected


def test_mutual_bests_reads_each_score_a_fixed_number_of_times():
    reads = 0

    class Counted(dict):
        def items(self):
            nonlocal reads
            for item in super().items():
                reads += 1
                yield item

    _mutual_bests(Counted({(b, d): b + d for b in range(40) for d in range(40)}))
    assert reads <= 2 * 1600  # two passes over 40 x 40 scores, not one pass for each


def test_steps_that_cannot_be_similar_are_not_compared_in_full(monkeypatch):
    built, compared = 0, 0

    class Counted(difflib.SequenceMatcher):
        def __init__(self, *args, **kwargs):
            nonlocal built
            built += 1
            super().__init__(*args, **kwargs)

        def ratio(self):
            nonlocal compared
            compared += 1
            return super().ratio()

    monkeypatch.setattr(difflib, 'SequenceMatcher', Counted)
    steps = [Step(id=uid(500 + n), position=n, text=f'base{n} old{n} way{n}') for n in range(30)]
    document = draft(steps=[{'text': f'draft{n} new{n} words{n}'} for n in range(30)])

    proposal = proposal_for(document, base=replace(BASE, steps=tuple(steps)))

    assert [pairing.change for pairing in proposal.steps] == ['add'] * 30 + ['remove'] * 30
    assert (built, compared) == (30, 0)  # one matcher per draft step; no word is shared, so no pair needs more


def test_two_changes_only_lines_of_one_variant_elsewhere_are_both_guesses():
    # White in no group, dark in "Topping"; the draft lists "2 dark" and "3 dark", neither with a group (#471). Either
    # may be the topping's, so neither pairing is certain, and the white one is never switched without a question.
    three_dark = ganache(DARK) | {'quantity': 3, 'quantity_text': '3'}
    proposal = proposal_for(draft([TWO_DARK, three_dark], []), whole=False, base=ganache_cake(None, 'Topping'))

    paired = [(p.draft_line, p.certain) for p in proposal.lines if p.draft_line is not None]
    assert paired == [(0, False), (1, False)]
