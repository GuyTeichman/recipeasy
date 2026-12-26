"""The draft schema, version 1: what an import's draft may hold, how its text is cleaned, and how a problem is named."""

import traceback

import pytest

from recipeasy.domain.draft import DraftError, clean_text, dump_draft, empty_draft, parse_draft_text, validate_draft

SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'


def test_an_empty_document_is_the_empty_draft_with_every_field():
    assert validate_draft({}) == empty_draft()
    assert empty_draft() == {
        'title': None,
        'description': None,
        'yield_quantity': None,
        'yield_unit': None,
        'yield_label': None,
        'servings_low': None,
        'servings_high': None,
        'work_time_s': None,
        'total_time_s': None,
        'complexity': None,
        'tin_size': None,
        'source': None,
        'notes': None,
        'region': None,
        'image_url': None,
        'variant_of_import': None,
        'variant_changes': [],
        'region_inferred': False,
        'region_clues': [],
        'tags': [],
        'extra_yields': [],
        'aliases': [],
        'alias_suggestions': [],
        'lines': [],
        'steps': [],
        'confidence': {},
        'checked': [],
        'measured_weight_g': None,
        'source_language': None,
        'variant_complete': False,
        'variant_cut_off': False,
    }


@pytest.mark.parametrize('url', ['https://example.com/img/loaf.jpg', 'HTTP://example.com/a.png'])
def test_an_image_url_is_kept_as_an_http_address(url):
    assert validate_draft({'image_url': url})['image_url'] == url


@pytest.mark.parametrize(
    'url', ['javascript:alert(1)', 'data:image/png;base64,AAAA', '/img/loaf.jpg', 'https://example.com/a b.jpg']
)
def test_an_image_url_that_is_not_an_http_address_is_refused(url):
    with pytest.raises(DraftError, match=r'^image_url: must be an http or https address$'):
        validate_draft({'image_url': url})


def test_a_line_and_a_step_keep_their_values_and_gain_their_defaults():
    draft = validate_draft(
        {
            'title': 'Lemon drizzle',
            'lines': [
                {
                    'text': '1 ½ cups (180 g) flour, sifted',
                    'quantity_text': '180 g',
                    'quantity': 180,
                    'unit': 'g',
                    'name': 'flour',
                    'prep_note': 'sifted',
                    'confidence': {'unit': 'medium'},
                }
            ],
            'steps': [{'text': 'Bake at 180 °C.', 'temperature': 180, 'temperature_unit': 'C'}],
            'tags': [{'name': 'Cake', 'kind': 'type'}],
            'confidence': {'title': 'low'},
        }
    )
    assert draft['lines'] == [
        {
            'text': '1 ½ cups (180 g) flour, sifted',
            'status': 'parsed',
            'group_label': None,
            'quantity_text': '180 g',
            'quantity': 180,
            'unit': 'g',
            'item_size': None,
            'name': 'flour',
            'ingredient_id': None,
            'candidates': [],
            'new_ingredient_name': None,
            'sub_recipe_id': None,
            'sub_recipe_variant_id': None,
            'recipe_offers': [],
            'optional': False,
            'prep_note': 'sifted',
            'confidence': {'unit': 'medium'},
            'checked': [],
        }
    ]
    assert draft['steps'] == [
        {
            'text': 'Bake at 180 °C.',
            'duration_s': None,
            'temperature': 180,
            'temperature_unit': 'C',
            'confidence': {},
            'checked': [],
            'suggested_inputs': [],
            'input_lines': [],
            'input_steps': [],
            'portions': [],
            'photos': [],
        }
    ]
    assert draft['tags'] == [{'name': 'Cake', 'kind': 'type'}]
    assert draft['confidence'] == {'title': 'low'}


def test_a_draft_may_be_looser_than_a_recipe():
    # No title, a line naming no ingredient yet, an unparsed line, a negative oven temperature (a freezer).
    draft = validate_draft(
        {
            'lines': [{'text': 'a little of this and that', 'status': 'unparsed'}],
            'steps': [{'text': 'Freeze.', 'temperature': -18}],
        }
    )
    assert draft['lines'][0]['status'] == 'unparsed'
    assert draft['steps'][0]['temperature'] == -18


@pytest.mark.parametrize(
    ('document', 'problem'),
    [
        ({'title': 5}, 'title: must be text'),
        ({'lines': [{'text': 'a'}] * 3 + [{'text': '2 eggs', 'quantity': '2'}]}, 'lines.3.quantity: must be a number'),
        ({'yield_quantity': float('nan')}, 'yield_quantity: must be a number'),
        ({'yield_quantity': -1}, 'yield_quantity: must not be negative'),
        ({'work_time_s': 1.5}, 'work_time_s: must be a whole number'),
        ({'complexity': True}, 'complexity: must be a whole number'),
        ({'region_inferred': 1}, 'region_inferred: must be true or false'),
        ({'region': 'mars'}, 'region: must be one of us, eu'),
        ({'lines': {}}, 'lines: must be a list'),
        ({'lines': ['2 eggs']}, 'lines.0: must be an object'),
        ({'lines': [{}]}, 'lines.0.text: is required'),
        ({'lines': [{'text': 'x', 'status': 'maybe'}]}, 'lines.0.status: must be one of parsed, unparsed'),
        ({'lines': [{'text': 'x', 'ingredient_id': '42'}]}, 'lines.0.ingredient_id: must be an id'),
        (
            {'lines': [{'text': 'x', 'candidates': [{'ingredient_id': '42', 'score': 1}]}]},
            'lines.0.candidates.0.ingredient_id: must be an id',
        ),
        (
            {'lines': [{'text': 'x', 'candidates': [{'ingredient_id': SUGAR, 'score': 1.01}]}]},
            'lines.0.candidates.0.score: must be at most 1',
        ),
        (
            {'lines': [{'text': 'x', 'candidates': [{'ingredient_id': SUGAR}]}]},
            'lines.0.candidates.0.score: is required',
        ),
        (
            {'lines': [{'text': 'x', 'candidates': [{'ingredient_id': SUGAR, 'score': 1}] * 6}]},
            'lines.0.candidates: must hold at most 5 items',
        ),
        (
            {'lines': [{'text': 'x', 'new_ingredient_name': 'x' * 201}]},
            'lines.0.new_ingredient_name: must be at most 200 characters',
        ),
        ({'lines': [{'text': 'x', 'item_size': 'huge'}]}, 'lines.0.item_size: must be one of each, s, m, l, xl'),
        ({'lines': [{'text': 'x' * 501}]}, 'lines.0.text: must be at most 500 characters'),
        ({'lines': [{'text': 'x'}] * 501}, 'lines: must hold at most 500 items'),
        ({'steps': [{'text': 'x'}] * 201}, 'steps: must hold at most 200 items'),
        ({'tags': [{'name': 'x', 'kind': 'type'}] * 51}, 'tags: must hold at most 50 items'),
        ({'tags': [{'name': 'x', 'kind': 'diet'}]}, 'tags.0.kind: must be one of type, cuisine, occasion, other'),
        ({'title': 'x' * 201}, 'title: must be at most 200 characters'),
        ({'notes': 'x' * 10_001}, 'notes: must be at most 10000 characters'),
        (
            {'lines': [{'text': 'x', 'confidence': {'unit': 'sure'}}]},
            'lines.0.confidence.unit: must be one of high, medium, low',
        ),
        ({'lines': [{'text': 'x', 'confidence': {'colour': 'low'}}]}, 'lines.0.confidence.colour: is not a field'),
        ({'confidence': {'lines': 'low'}}, 'confidence.lines: is not a field'),
        ({'steps': [{'text': 'x', 'temperature_unit': 'K'}]}, 'steps.0.temperature_unit: must be one of C, F'),
        ({'calories': 300}, 'calories: is not a field'),
        ({'region_clues': ['x' * 201]}, 'region_clues.0: must be at most 200 characters'),
        (
            {'lines': [{'text': 'x'}], 'steps': [{'text': 'x', 'suggested_inputs': [{'lines': [], 'mention': 'x'}]}]},
            'steps.0.suggested_inputs.0: must name lines or an earlier step',
        ),
        (
            {'lines': [{'text': 'x'}], 'steps': [{'text': 'x', 'suggested_inputs': [{'lines': [1], 'mention': 'x'}]}]},
            'steps.0.suggested_inputs.0.lines.0: is not a line of this draft',
        ),
        (
            {
                'lines': [{'text': 'x'}],
                'steps': [{'text': 'x', 'suggested_inputs': [{'lines': [0, 0], 'mention': 'x'}]}],
            },
            'steps.0.suggested_inputs.0.lines.1: names a line twice',
        ),
        (
            {
                'lines': [{'text': 'x'}] * 6,
                'steps': [{'text': 'x', 'suggested_inputs': [{'lines': [0, 1, 2, 3, 4, 5], 'mention': 'x'}]}],
            },
            'steps.0.suggested_inputs.0.lines: must hold at most 5 items',
        ),
        (
            {'lines': [{'text': 'x'}], 'steps': [{'text': 'x', 'suggested_inputs': [{'lines': [0]}]}]},
            'steps.0.suggested_inputs.0.mention: is required',
        ),
        (
            {
                'lines': [{'text': 'x'}],
                'steps': [{'text': 'x', 'suggested_inputs': [{'lines': [0], 'mention': 'x', 'portion': '2'}]}],
            },
            'steps.0.suggested_inputs.0.portion: must be one of ½, ⅓, ⅔, ¼, ¾',
        ),
        (
            {
                'lines': [{'text': 'x'}],
                'steps': [{'text': 'x', 'suggested_inputs': [{'lines': [0], 'mention': 'x', 'confidence': 'sure'}]}],
            },
            'steps.0.suggested_inputs.0.confidence: must be one of high, medium, low',
        ),
        # A suggested earlier step (#230): only an earlier one, named once, and never beside lines.
        (
            {'steps': [{'text': 'x'}, {'text': 'y', 'suggested_inputs': [{'steps': [1], 'mention': 'y'}]}]},
            'steps.1.suggested_inputs.0.steps.0: is not an earlier step of this draft',
        ),
        (
            {'steps': [{'text': 'x', 'suggested_inputs': [{'steps': [1], 'mention': 'x'}]}, {'text': 'y'}]},
            'steps.0.suggested_inputs.0.steps.0: is not an earlier step of this draft',
        ),
        (
            {'steps': [{'text': 'x'}, {'text': 'y', 'suggested_inputs': [{'steps': [5], 'mention': 'y'}]}]},
            'steps.1.suggested_inputs.0.steps.0: is not an earlier step of this draft',
        ),
        (
            {'steps': [{'text': 'x'}, {'text': 'y', 'suggested_inputs': [{'steps': [0, 0], 'mention': 'y'}]}]},
            'steps.1.suggested_inputs.0.steps.1: names a step twice',
        ),
        (
            {
                'lines': [{'text': 'x'}],
                'steps': [
                    {'text': 'x'},
                    {'text': 'y', 'suggested_inputs': [{'lines': [0], 'steps': [0], 'mention': 'y'}]},
                ],
            },
            'steps.1.suggested_inputs.0: must name lines or an earlier step, not both',
        ),
        (
            {
                'steps': [{'text': 'x'}] * 7
                + [{'text': 'y', 'suggested_inputs': [{'steps': [0, 1, 2, 3, 4, 5], 'mention': 'y'}]}]
            },
            'steps.7.suggested_inputs.0.steps: must hold at most 5 items',
        ),
        ([], 'the draft must be an object'),
    ],
)
def test_a_problem_is_named_by_its_place_in_plain_words(document, problem):
    with pytest.raises(DraftError) as caught:
        validate_draft(document)
    assert str(caught.value) == problem


def test_a_step_keeps_its_suggested_inputs_with_their_defaults():
    draft = validate_draft(
        {
            'lines': [{'text': '100 g brown sugar'}, {'text': '50 g white sugar'}, {'text': '2 eggs'}],
            'steps': [
                {
                    'text': 'Beat the eggs with half the sugar.',
                    'suggested_inputs': [
                        {'lines': [2], 'mention': 'eggs'},
                        {'lines': [0, 1], 'mention': 'sugar', 'portion': '½', 'confidence': 'low'},
                    ],
                }
            ],
        }
    )
    assert draft['steps'][0]['suggested_inputs'] == [
        {'lines': [2], 'steps': [], 'mention': 'eggs', 'portion': None, 'confidence': 'high', 'reason': None},
        {'lines': [0, 1], 'steps': [], 'mention': 'sugar', 'portion': '½', 'confidence': 'low', 'reason': None},
    ]


def test_a_step_may_be_suggested_an_earlier_step_it_uses():
    # Model extraction (#230): "Fold the egg mixture into half the batter" uses step 1's eggs and step 2's batter.
    draft = validate_draft(
        {
            'steps': [
                {'text': 'Whisk the eggs.'},
                {'text': 'Make the batter.'},
                {
                    'text': 'Fold the egg mixture into half the batter.',
                    'suggested_inputs': [
                        {'steps': [0], 'mention': 'the egg mixture', 'confidence': 'medium'},
                        {'steps': [1], 'mention': 'the batter', 'portion': '½', 'confidence': 'medium'},
                    ],
                },
            ],
        }
    )
    assert draft['steps'][2]['suggested_inputs'] == [
        {
            'lines': [],
            'steps': [0],
            'mention': 'the egg mixture',
            'portion': None,
            'confidence': 'medium',
            'reason': None,
        },
        {'lines': [], 'steps': [1], 'mention': 'the batter', 'portion': '½', 'confidence': 'medium', 'reason': None},
    ]


def test_a_draft_stored_before_step_suggestions_reads_its_line_suggestions_unchanged():
    # As a version 1 draft was stored before #230: each suggestion names lines, and has no `steps`.
    stored = (
        '{"lines": [{"text": "2 eggs", "name": "eggs"}], "steps": [{"text": "Beat the eggs.", '
        '"suggested_inputs": [{"lines": [0], "mention": "eggs", "portion": null, "confidence": "high"}]}]}'
    )
    draft = parse_draft_text(stored)
    assert draft['steps'][0]['suggested_inputs'] == [
        {'lines': [0], 'steps': [], 'mention': 'eggs', 'portion': None, 'confidence': 'high', 'reason': None}
    ]


def test_a_draft_over_one_mebibyte_is_refused():
    # 200 steps of 6000 characters each is 1 200 000 characters of text, past 1 048 576 once stored.
    with pytest.raises(DraftError, match='^the draft is larger than 1 MiB$'):
        validate_draft({'steps': [{'text': 'x' * 6000}] * 200})


def test_ids_must_be_lowercase_uuids():
    assert validate_draft({'lines': [{'text': 'x', 'ingredient_id': SUGAR}]})['lines'][0]['ingredient_id'] == SUGAR
    with pytest.raises(DraftError):
        validate_draft({'lines': [{'text': 'x', 'sub_recipe_id': SUGAR.upper()}]})


@pytest.mark.parametrize(
    ('text', 'cleaned'),
    [
        ('Bake\u202e at 180', 'Bake at 180'),  # a right-to-left override cannot reorder what follows
        ('a\u202ab\u202bc\u202cd\u202de', 'abcde'),  # every explicit embedding and override goes
        ('two\r\nlines', 'two\nlines'),
        ('old\rmac', 'old\nmac'),
        ('tab\tand\nnewline', 'tab\tand\nnewline'),
        ('bell\x07 null\x00 del\x7f c1\x85\x9b', 'bell null del c1'),
        ('קמח \u200f(200 g)\u200e', 'קמח \u200f(200 g)\u200e'),  # LRM, RLM kept
        ('\u2067קמח\u2069', '\u2067קמח\u2069'),  # isolates kept
        ('cafe\u0301', 'café'),  # NFC
    ],
)
def test_clean_text(text, cleaned):
    assert clean_text(text) == cleaned


def test_every_string_in_a_draft_is_cleaned():
    draft = validate_draft(
        {
            'title': 'Lemon\u202e drizzle',
            'lines': [{'text': '2\x00 eggs', 'name': 'egg\u202d', 'prep_note': 'beaten\r\n'}],
            'steps': [{'text': 'Bake\u202e at 180'}],
            'tags': [{'name': 'Ca\x07ke', 'kind': 'type'}],
            'region_clues': ['\u202ebutter'],
        }
    )
    assert draft['title'] == 'Lemon drizzle'
    assert draft['lines'][0]['text'] == '2 eggs'
    assert draft['lines'][0]['name'] == 'egg'
    assert draft['lines'][0]['prep_note'] == 'beaten\n'
    assert draft['steps'][0]['text'] == 'Bake at 180'
    assert draft['tags'][0]['name'] == 'Cake'
    assert draft['region_clues'] == ['butter']


def test_parse_draft_text_reads_json_and_refuses_what_is_not():
    assert parse_draft_text('{"title": "Scones"}')['title'] == 'Scones'
    with pytest.raises(DraftError, match='^the draft is not valid JSON'):
        parse_draft_text('{"title": ')
    with pytest.raises(DraftError, match='^yield_quantity: must be a number$'):
        parse_draft_text('{"yield_quantity": NaN}')


@pytest.mark.parametrize('field', ['yield_quantity', 'work_time_s'])
def test_a_number_too_large_for_a_float_is_a_problem_not_a_crash(field):
    with pytest.raises(DraftError, match=f'^{field}: must be a'):
        parse_draft_text('{"' + field + '": 1' + '0' * 400 + '}')


def test_a_lone_surrogate_is_removed_from_draft_text():
    assert clean_text('a\ud800b\udfffc') == 'abc'
    assert validate_draft({'title': 'Scones\ud83d'})['title'] == 'Scones'


IMPORT = '3f1c2b9e-8d4a-4c3b-9e2f-1a2b3c4d5e6f'


def test_a_line_may_offer_recipes_its_name_could_be_never_linking_one():
    line = {'text': '1 vanilla sponge', 'recipe_offers': [{'recipe_id': SUGAR}, {'import_id': IMPORT}]}
    read = validate_draft({'lines': [line]})['lines'][0]
    assert read['recipe_offers'] == [{'recipe_id': SUGAR, 'import_id': None}, {'recipe_id': None, 'import_id': IMPORT}]
    assert read['sub_recipe_id'] is None


@pytest.mark.parametrize(
    ('offer', 'problem'),
    [
        ({}, 'lines.0.recipe_offers.0: must name either a recipe or an import'),
        ({'recipe_id': SUGAR, 'import_id': IMPORT}, 'lines.0.recipe_offers.0: must name either a recipe or an import'),
        ({'recipe_id': 'Pound cake'}, 'lines.0.recipe_offers.0.recipe_id: must be an id'),
        ({'recipe_id': SUGAR, 'title': 'x'}, 'lines.0.recipe_offers.0.title: is not a field'),
    ],
)
def test_a_malformed_offer_is_refused(offer, problem):
    with pytest.raises(DraftError) as raised:
        validate_draft({'lines': [{'text': 'x', 'recipe_offers': [offer]}]})
    assert str(raised.value) == problem


def test_at_most_five_offers_a_line():
    offers = [{'recipe_id': SUGAR}] * 6
    with pytest.raises(DraftError, match='recipe_offers: must hold at most 5 items'):
        validate_draft({'lines': [{'text': 'x', 'recipe_offers': offers}]})


def test_a_variant_names_the_import_of_its_base_and_its_changes():
    draft = validate_draft({'variant_of_import': IMPORT, 'variant_changes': ['Use cocoa for 30 g of the flour.']})
    assert draft['variant_of_import'] == IMPORT
    assert draft['variant_changes'] == ['Use cocoa for 30 g of the flour.']
    with pytest.raises(DraftError, match='variant_of_import: must be an id'):
        validate_draft({'variant_of_import': 'the vanilla one'})


# ---- what the cook has checked, and the step inputs and weight the review keeps (#220) ----


def test_a_draft_stored_before_checked_marks_reads_with_none_checked():
    # As a draft of version 1 was stored before #220: no `checked`, no step inputs, no measured weight.
    stored = (
        '{"title": "Lemon drizzle", "confidence": {"title": "low"}, '
        '"lines": [{"text": "2 eggs", "quantity": 2, "name": "eggs", "confidence": {"quantity": "medium"}}], '
        '"steps": [{"text": "Beat the eggs.", "confidence": {"text": "low"}}]}'
    )
    draft = parse_draft_text(stored)
    assert draft['checked'] == []
    assert draft['measured_weight_g'] is None
    assert draft['lines'][0]['checked'] == []
    assert draft['steps'][0]['checked'] == []
    assert draft['steps'][0]['input_lines'] == []
    assert draft['steps'][0]['input_steps'] == []
    assert draft['steps'][0]['portions'] == []
    # What the import read is untouched: the confidence still says how sure it was.
    assert draft['confidence'] == {'title': 'low'}
    assert draft['lines'][0]['confidence'] == {'quantity': 'medium'}


def test_checked_parts_are_kept_beside_the_confidence_the_import_read():
    draft = validate_draft(
        {
            'title': 'Lemon drizzle',
            'confidence': {'title': 'low', 'yield_unit': 'medium'},
            'checked': ['title'],
            'lines': [{'text': '2 eggs', 'confidence': {'quantity': 'medium'}, 'checked': ['quantity', 'ingredient']}],
            'steps': [{'text': 'Bake.', 'confidence': {'temperature': 'low'}, 'checked': ['temperature']}],
        }
    )
    # A checked part keeps the import's level: "checked" says the cook confirmed it, never that the import was sure.
    assert draft['confidence'] == {'title': 'low', 'yield_unit': 'medium'}
    assert draft['checked'] == ['title']
    assert draft['lines'][0]['confidence'] == {'quantity': 'medium'}
    assert draft['lines'][0]['checked'] == ['quantity', 'ingredient']
    assert draft['steps'][0]['checked'] == ['temperature']


def test_a_step_keeps_its_inputs_and_portions_and_the_draft_its_weight():
    draft = validate_draft(
        {
            'measured_weight_g': 950,
            'lines': [{'text': '200 g butter'}, {'text': '200 g sugar'}],
            'steps': [
                {'text': 'Cream the butter and sugar.', 'input_lines': [0, 1], 'portions': [{'line': 1, 'text': '½'}]},
                {'text': 'Fold in the rest.', 'input_lines': [1], 'input_steps': [0]},
            ],
        }
    )
    assert draft['measured_weight_g'] == 950
    assert draft['steps'][0]['input_lines'] == [0, 1]
    assert draft['steps'][0]['portions'] == [{'line': 1, 'step': None, 'text': '½'}]
    assert draft['steps'][1]['input_steps'] == [0]


@pytest.mark.parametrize(
    ('document', 'problem'),
    [
        (
            {'checked': ['colour']},
            'checked.0: must be one of '
            + ', '.join(
                [
                    'title',
                    'description',
                    'yield_quantity',
                    'yield_unit',
                    'yield_label',
                    'servings_low',
                    'servings_high',
                    'work_time_s',
                    'total_time_s',
                    'complexity',
                    'tin_size',
                    'source',
                    'notes',
                    'region',
                ]
            ),
        ),
        ({'checked': ['title', 'title']}, 'checked.1: names a part twice'),
        (
            {'lines': [{'text': 'x', 'checked': ['flavour']}]},
            'lines.0.checked.0: must be one of quantity, unit, item_size, name, prep_note, optional, ingredient',
        ),
        (
            {'steps': [{'text': 'x', 'checked': ['colour']}]},
            'steps.0.checked.0: must be one of text, duration_s, temperature, temperature_unit',
        ),
        ({'measured_weight_g': -1}, 'measured_weight_g: must not be negative'),
        (
            {'lines': [{'text': 'x'}], 'steps': [{'text': 'x', 'input_lines': [1]}]},
            'steps.0.input_lines.0: is not a line of this draft',
        ),
        (
            {'lines': [{'text': 'x'}], 'steps': [{'text': 'x', 'input_lines': [0, 0]}]},
            'steps.0.input_lines.1: names a line twice',
        ),
        ({'steps': [{'text': 'x', 'input_steps': [0]}]}, 'steps.0.input_steps.0: is not another step of this draft'),
        (
            {'steps': [{'text': 'x'}, {'text': 'y', 'input_steps': [2]}]},
            'steps.1.input_steps.0: is not another step of this draft',
        ),
        ({'steps': [{'text': 'x'}, {'text': 'y', 'input_steps': [0, 0]}]}, 'steps.1.input_steps.1: names a step twice'),
        (
            {'lines': [{'text': 'x'}], 'steps': [{'text': 'x', 'portions': [{'line': 0, 'text': '½'}]}]},
            "steps.0.portions.0: must be one of the step's inputs",
        ),
        (
            {'lines': [{'text': 'x'}], 'steps': [{'text': 'x', 'input_lines': [0], 'portions': [{'text': '½'}]}]},
            'steps.0.portions.0: must name either a line or a step',
        ),
        (
            {
                'lines': [{'text': 'x'}],
                'steps': [
                    {'text': 'x', 'input_lines': [0], 'portions': [{'line': 0, 'text': '½'}, {'line': 0, 'text': '¼'}]}
                ],
            },
            'steps.0.portions.1: names an input twice',
        ),
        (
            {'lines': [{'text': 'x'}], 'steps': [{'text': 'x', 'input_lines': [0], 'portions': [{'line': 0}]}]},
            'steps.0.portions.0.text: is required',
        ),
    ],
)
def test_a_checked_mark_or_a_step_input_that_does_not_fit_is_refused(document, problem):
    with pytest.raises(DraftError) as caught:
        validate_draft(document)
    assert str(caught.value) == problem


# ---- what is coerced, cleaned or refused, value by value: a stored draft must keep loading as it always has ----


@pytest.mark.parametrize(
    ('document', 'problem'),
    [
        # A number is never read from a boolean or text, and must be finite.
        ({'yield_quantity': True}, 'yield_quantity: must be a number'),
        ({'yield_quantity': '2'}, 'yield_quantity: must be a number'),
        ({'yield_quantity': float('inf')}, 'yield_quantity: must be a number'),
        ({'yield_quantity': float('-inf')}, 'yield_quantity: must be a number'),
        ({'steps': [{'text': 'x', 'temperature': float('nan')}]}, 'steps.0.temperature: must be a number'),
        ({'work_time_s': '60'}, 'work_time_s: must be a whole number'),
        ({'work_time_s': float('nan')}, 'work_time_s: must be a whole number'),
        ({'work_time_s': float('inf')}, 'work_time_s: must be a whole number'),
        ({'work_time_s': -1}, 'work_time_s: must not be negative'),
        ({'work_time_s': 2**53}, 'work_time_s: must be a whole number of at most 9007199254740991'),
        ({'region_inferred': 'true'}, 'region_inferred: must be true or false'),
        ({'region_inferred': None}, 'region_inferred: must be true or false'),
        # Only a field that may be empty takes null; a list, an object or a required text does not.
        ({'lines': None}, 'lines: must be a list'),
        ({'confidence': None}, 'confidence: must be an object'),
        ({'confidence': {'title': None}}, 'confidence.title: must be one of high, medium, low'),
        ({'checked': 'title'}, 'checked: must be a list'),
        ({'lines': [{'text': None}]}, 'lines.0.text: must be text'),
        ({'lines': [{'text': 'x', 'status': None}]}, 'lines.0.status: must be one of parsed, unparsed'),
        ({'region': ['us']}, 'region: must be one of us, eu'),
        # Limits, each at one past the most.
        ({'description': 'x' * 10_001}, 'description: must be at most 10000 characters'),
        ({'source_language': 'x' * 41}, 'source_language: must be at most 40 characters'),
        ({'image_url': 'https://example.com/' + 'x' * 2029}, 'image_url: must be at most 2048 characters'),
        ({'image_url': 'https://example.com/a.png\n'}, 'image_url: must be an http or https address'),
        ({'image_url': ''}, 'image_url: must be an http or https address'),
        ({'variant_changes': ['x'] * 101}, 'variant_changes: must hold at most 100 items'),
        ({'variant_changes': ['x' * 10_001]}, 'variant_changes.0: must be at most 10000 characters'),
        ({'region_clues': ['x'] * 51}, 'region_clues: must hold at most 50 items'),
        ({'extra_yields': [{}] * 6}, 'extra_yields: must hold at most 5 items'),
        ({'aliases': ['x'] * 11}, 'aliases: must hold at most 10 items'),
        ({'aliases': ['x' * 201]}, 'aliases.0: must be at most 200 characters'),
        ({'alias_suggestions': ['x'] * 11}, 'alias_suggestions: must hold at most 10 items'),
        ({'alias_suggestions': ['x' * 201]}, 'alias_suggestions.0: must be at most 200 characters'),
        (
            {'steps': [{'text': 'x', 'suggested_inputs': [{'mention': 'x'}] * 101}]},
            'steps.0.suggested_inputs: must hold at most 100 items',
        ),
        ({'steps': [{'text': 'x', 'input_lines': [0] * 501}]}, 'steps.0.input_lines: must hold at most 500 items'),
        ({'steps': [{'text': 'x', 'input_steps': [0] * 201}]}, 'steps.0.input_steps: must hold at most 200 items'),
        ({'steps': [{'text': 'x', 'portions': [{}] * 701}]}, 'steps.0.portions: must hold at most 700 items'),
        # An unknown field at every level; `amount_in_brackets` is worked out when a draft is served, never stored.
        ({'lines': [{'text': 'x', 'amount_in_brackets': True}]}, 'lines.0.amount_in_brackets: is not a field'),
        ({'lines': [{'text': 'x', 'assumed': ['unit']}]}, 'lines.0.assumed: is not a field'),
        ({'lines': [{'text': 'x', 'range_low': 2}]}, 'lines.0.range_low: is not a field'),
        ({'steps': [{'text': 'x', 'colour': 1}]}, 'steps.0.colour: is not a field'),
        ({'tags': [{'name': 'x', 'kind': 'type', 'id': 1}]}, 'tags.0.id: is not a field'),
        ({'extra_yields': [{'label': 'x'}]}, 'extra_yields.0.label: is not a field'),
        (
            {'extra_yields': [{'checked': ['label']}]},
            'extra_yields.0.checked.0: must be one of quantity, unit, note, tin',
        ),
        ({'steps': [{'text': 'x', 'portions': [{'text': 'x', 'of': 1}]}]}, 'steps.0.portions.0.of: is not a field'),
        ({3: 'x'}, '3: is not a field'),
        ({'\ud800': 1}, '\ud800: is not a field'),
        # Of several problems one is reported: an unknown field, then the fields in the order they are stored (rules
        # between fields, such as a part checked twice, only once every field is sound).
        ({'title': 5, 'calories': 300}, 'calories: is not a field'),
        ({'steps': 5, 'lines': 5, 'title': 5}, 'title: must be text'),
        ({'steps': [{'text': 'x', 'suggested_inputs': 5, 'checked': 5}]}, 'steps.0.checked: must be a list'),
    ],
)
def test_a_value_of_the_wrong_kind_or_past_a_limit_is_refused_never_coerced(document, problem):
    with pytest.raises(DraftError) as caught:
        validate_draft(document)
    assert str(caught.value) == problem


def test_a_refused_drafts_traceback_does_not_quote_the_recipe():
    # Failures are logged with their traceback, and a recipe's text does not belong in the log.
    document = {'title': ['An invented secret cake']}  # apart from the call, whose own line a traceback shows
    with pytest.raises(DraftError) as caught:
        validate_draft(document)
    assert 'invented secret cake' not in ''.join(traceback.format_exception(caught.value))


@pytest.mark.parametrize(
    ('field', 'value', 'read'),
    [
        ('work_time_s', 3.0, 3),  # the one coercion: a model may well write 3.0
        ('work_time_s', 2**53 - 1, 9007199254740991),
        ('yield_quantity', 2, 2),
        ('yield_quantity', 2.5, 2.5),
        ('yield_quantity', 0, 0),
        ('title', '', ''),
        ('title', None, None),
        # A limit counts the cleaned text: what is removed or composed does not count.
        ('title', 'x' * 200 + '\x07\u202e\ud800', 'x' * 200),
        ('title', 'e\u0301' * 200, 'é' * 200),
        ('image_url', 'https://example.com/\u202ea.png', 'https://example.com/a.png'),
        ('aliases', ['a\x00b'], ['ab']),
        ('source_language', 'Hebrew\u202e', 'Hebrew'),
    ],
)
def test_a_value_that_fits_is_kept_cleaned(field, value, read):
    kept = validate_draft({field: value})[field]
    assert kept == read
    assert type(kept) is type(read)


def test_a_draft_stored_before_complete_variants_reads_as_changes_only():
    stored = empty_draft()
    del stored['variant_complete'], stored['variant_cut_off']
    read = validate_draft(stored)
    assert (read['variant_complete'], read['variant_cut_off']) == (False, False)


def test_a_draft_is_stored_as_exactly_this_text():
    # What the database holds, character for character: every field, in this order, its text not escaped.
    draft = validate_draft(
        {
            'lines': [{'text': '½ cup', 'candidates': [{'score': 1, 'ingredient_id': SUGAR}]}],
            'steps': [{'text': 'Mix.', 'suggested_inputs': [{'mention': 'cup', 'lines': [0]}], 'input_lines': [0]}],
            'tags': [{'kind': 'type', 'name': 'Cake'}],
            'extra_yields': [{'unit': 'cupcakes'}],
        }
    )
    assert dump_draft(draft) == (
        '{"title": null, "description": null, "yield_quantity": null, "yield_unit": null, "yield_label": null, '
        '"servings_low": null, "servings_high": null, "work_time_s": null, "total_time_s": null, "complexity": null, '
        '"tin_size": null, "source": null, "notes": null, "region": null, "image_url": null, '
        '"variant_of_import": null, "variant_changes": [], "region_inferred": false, "region_clues": [], '
        '"tags": [{"name": "Cake", "kind": "type"}], '
        '"extra_yields": [{"quantity": null, "unit": "cupcakes", "note": null, "tin": null, "confidence": {}, '
        '"checked": []}], "aliases": [], "alias_suggestions": [], '
        '"lines": [{"text": "½ cup", "status": "parsed", "group_label": null, "quantity_text": null, '
        '"quantity": null, "unit": null, "item_size": null, "name": null, "ingredient_id": null, '
        f'"candidates": [{{"ingredient_id": "{SUGAR}", "score": 1}}], "new_ingredient_name": null, '
        '"sub_recipe_id": null, "sub_recipe_variant_id": null, "recipe_offers": [], "optional": false, '
        '"prep_note": null, "confidence": {}, "checked": []}], '
        '"steps": [{"text": "Mix.", "duration_s": null, "temperature": null, "temperature_unit": null, '
        '"confidence": {}, "checked": [], '
        '"suggested_inputs": [{"lines": [0], "steps": [], "mention": "cup", "portion": null, "confidence": "high", '
        '"reason": null}], '
        '"input_lines": [0], "input_steps": [], "portions": [], "photos": []}], '
        '"confidence": {}, "checked": [], "measured_weight_g": null, "source_language": null, '
        '"variant_complete": false, "variant_cut_off": false}'
    )


def test_no_two_drafts_share_a_default():
    first = validate_draft({'lines': [{'text': 'x'}]})
    first['tags'].append('changed')
    first['lines'][0]['confidence']['unit'] = 'low'
    second = validate_draft({'lines': [{'text': 'x'}]})
    assert second['tags'] == []
    assert second['lines'][0]['confidence'] == {}


def test_a_suggested_input_keeps_why_it_was_suggested_and_one_from_before_the_field_reads_with_none():
    # #484: a short reason beside each suggestion ("named", "follows on from step 1"), cleaned as any text.
    lines = [{'text': '1 egg'}]
    told = {'lines': [0], 'mention': 'egg', 'reason': 'first unused\u202e egg'}
    draft = validate_draft({'lines': lines, 'steps': [{'text': 'Beat the egg.', 'suggested_inputs': [told]}]})
    [suggestion] = draft['steps'][0]['suggested_inputs']
    assert suggestion == {
        'lines': [0],
        'steps': [],
        'mention': 'egg',
        'portion': None,
        'confidence': 'high',
        'reason': 'first unused egg',  # the bidi override is cleaned out
    }
    # A draft stored before #484 has no reason: it loads, reading it as none.
    older = validate_draft(
        {'lines': lines, 'steps': [{'text': 'Beat the egg.', 'suggested_inputs': [{'lines': [0], 'mention': 'egg'}]}]}
    )
    assert older['steps'][0]['suggested_inputs'][0]['reason'] is None


def test_a_reason_longer_than_a_name_is_refused():
    lines = [{'text': '1 egg'}]
    long = {'lines': [0], 'mention': 'egg', 'reason': 'x' * 201}
    with pytest.raises(DraftError, match='reason'):
        validate_draft({'lines': lines, 'steps': [{'text': 'x', 'suggested_inputs': [long]}]})
