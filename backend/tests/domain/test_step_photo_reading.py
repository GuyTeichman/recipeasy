"""Where a model says the photos of a recipe's steps are (#310): what it is asked, and what of its answer is kept.

The answer is untrusted (rule 8): an entry off the rules is dropped, never failing the recipe. Everything is invented.
"""

import json

import pytest
from model_fakes import CARD, recipes

from recipeasy.domain import model_draft
from recipeasy.domain.draft import DraftError, dump_draft, parse_draft_text, validate_draft
from recipeasy.domain.model_draft import StepPhotoBox, parse_reply
from recipeasy.domain.photo_box import PhotoBox

ENTRY = {'step': 1, 'best_guess': False, 'page': 2, 'box': [200, 150, 100, 0, 200, 75]}
BOX = PhotoBox(page=2, width=200, height=150, left=100, top=0, right=200, bottom=75)
IDS = [f'{n:08d}-0000-4000-8000-000000000000' for n in range(8)]


def reading(step_photos):
    [recipe] = parse_reply(recipes(CARD | {'step_photos': step_photos})).recipes  # the card has two steps
    return recipe


# ---- what is asked ----


def types_of(schema) -> list[dict]:
    """Every schema object within `schema`, itself included."""
    if isinstance(schema, list):
        return [found for item in schema for found in types_of(item)]
    if not isinstance(schema, dict):
        return []
    return [schema, *(found for value in schema.values() for found in types_of(value))]


@pytest.mark.parametrize('translate', [False, True])
def test_the_schema_stays_within_what_claude_compiles(translate):
    # Its published limits: at most 16 fields of a union type and 24 optional ones; past them every reading is refused.
    objects = types_of(model_draft.output_schema(translate=translate))
    unions = [o for o in objects if isinstance(o.get('type'), list) or 'anyOf' in o]
    optional = [set(o['properties']) - set(o['required']) for o in objects if isinstance(o.get('properties'), dict)
                and isinstance(o.get('required'), list)]  # fmt: skip
    assert len(unions) <= 16
    assert sum(map(len, optional)) <= 24


def test_the_schema_names_no_more_fields_than_claude_was_seen_to_compile():
    # Its compiled size has a limit too, unpublished ("The compiled grammar is too large"): this many named fields
    # were accepted on 2026-12-22, and five more, a step photo's box as six fields, refused. Before raising it, send
    # one real request with the new schema.
    objects = types_of(model_draft.output_schema(translate=True))
    assert sum(len(o['properties']) for o in objects if isinstance(o.get('properties'), dict)) <= 40


def test_step_photos_are_optional_and_listed_after_every_required_field():
    names = list(model_draft.RECIPE_SCHEMA['properties'])
    assert 'step_photos' not in model_draft.RECIPE_SCHEMA['required']
    assert names[-1] == 'step_photos'


def test_the_instruction_pairs_by_number_first_and_says_when_it_guesses():
    instruction = model_draft.USER_INSTRUCTION
    assert '"step_photos"' in instruction and 'never the finished dish' in instruction
    assert 'on another page than the step' in instruction
    assert 'Leave out a photograph if you are unsure' in instruction


# ---- what is kept ----


def test_several_photos_a_step_are_read_in_order_with_their_pages_and_guesses():
    guess = ENTRY | {'step': 0, 'best_guess': True, 'page': 1}
    second = ENTRY | {'box': [200, 150, 0, 0, 100, 75]}
    recipe = reading([ENTRY, guess, second])
    assert recipe.step_photos == (
        StepPhotoBox(1, False, BOX),
        StepPhotoBox(0, True, PhotoBox(1, 200, 150, 100, 0, 200, 75)),
        StepPhotoBox(1, False, PhotoBox(2, 200, 150, 0, 0, 100, 75)),
    )
    assert recipe.step_photo_problems == ()


def test_a_reply_without_them_reads_as_before():
    [recipe] = parse_reply(recipes(CARD)).recipes
    assert (recipe.step_photos, recipe.step_photo_problems) == ((), ())


@pytest.mark.parametrize(
    'bad',
    [
        'photo 1',
        None,
        {'step': 1},
        ENTRY | {'step': 2},  # the card has steps 0 and 1
        ENTRY | {'step': -1},
        ENTRY | {'step': True},
        ENTRY | {'step': 1.0},
        ENTRY | {'best_guess': 'no'},
        ENTRY | {'box': [200, 150, 100, 0, 201, 75]},
        ENTRY | {'box': [200, 150, 199, 0, 200, 75]},  # a speck
        ENTRY | {'box': [200, 150, 100, 0, 200]},
        ENTRY | {'box': [200, 150, 100, 0, 200, 75, 1]},
        ENTRY | {'box': [200, 150, 100, 0, 200, '75']},
        ENTRY | {'box': {'width': 200}},
        ENTRY | {'page': 0},
        ENTRY | {'path': '/etc/passwd'},
        {'step': 1, 'best_guess': False},
    ],
)
def test_an_entry_off_the_rules_is_dropped_and_the_rest_kept(bad):
    recipe = reading([bad, ENTRY])
    assert recipe.title == CARD['title']
    assert recipe.step_photos == (StepPhotoBox(1, False, BOX),)
    assert len(recipe.step_photo_problems) == 1
    assert 'passwd' not in recipe.step_photo_problems[0]  # logged: never the reply's own text


@pytest.mark.parametrize('value', [None, 'none', {}, 3])
def test_anything_but_a_list_is_none(value):
    assert reading(value).step_photos == ()


def test_a_step_keeps_six_and_an_import_forty():
    assert len(reading([ENTRY] * 9).step_photos) == 6
    many = CARD | {'steps': [f'Step {n}.' for n in range(20)]}
    entries = [ENTRY | {'step': n // 3} for n in range(60)]
    [recipe] = parse_reply(json.dumps({'recipes': [many | {'step_photos': entries}]})).recipes
    assert len(recipe.step_photos) == 40


# ---- the draft's side ----


def test_a_step_names_its_photos_and_a_draft_stored_before_them_names_none():
    draft = validate_draft({'steps': [{'text': 'Whisk.', 'photos': [IDS[1], IDS[0]]}, {'text': 'Bake.'}]})
    assert [step['photos'] for step in draft['steps']] == [[IDS[1], IDS[0]], []]
    older = json.loads(dump_draft(draft))
    for step in older['steps']:
        del step['photos']
    assert [step['photos'] for step in parse_draft_text(json.dumps(older))['steps']] == [[], []]


@pytest.mark.parametrize(
    ('steps', 'problem'),
    [
        ([IDS[:7]], 'steps.0.photos: must hold at most 6 items'),
        ([[IDS[0], IDS[0]]], 'steps.0.photos.1: names a photo twice'),
        ([[IDS[0]], [IDS[0]]], 'steps.1.photos.0: names a photo twice'),
        ([['../recipeasy.db']], 'steps.0.photos.0: must be an id'),
    ],
)
def test_photos_off_the_rules_are_refused(steps, problem):
    with pytest.raises(DraftError) as refused:
        validate_draft({'steps': [{'text': 'Whisk.', 'photos': photos} for photos in steps]})
    assert str(refused.value) == problem
