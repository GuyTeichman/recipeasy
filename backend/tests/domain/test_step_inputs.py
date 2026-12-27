"""Suggesting the lines each imported step uses, from its text (#46), on invented recipes.

Every expected suggestion is worked out by hand from the rules in `step_inputs`: a line is named by its parsed
name, its matched ingredient's name or an alias (high), or that name without harmless modifiers or by its last word
alone (medium); the longest name wins at each place; a name two lines share offers both (low); a fraction is a
portion only when it stands right before the name ("half the butter").
"""

import time

import pytest
from cpu_time import cpu_time_under

from recipeasy.domain.draft import validate_draft
from recipeasy.domain.ingredient_matching import CatalogueEntry
from recipeasy.domain.step_inputs import StepInputSuggester, Suggestion, suggest_step_inputs


def _id(n: int) -> str:
    return f'00000000-0000-4000-8000-{n:012d}'


BUTTER, CASTER_SUGAR, EGG, CREAM = _id(1), _id(2), _id(3), _id(4)
CATALOGUE = [
    CatalogueEntry(BUTTER, 'Butter', ('unsalted butter',)),
    CatalogueEntry(CASTER_SUGAR, 'Caster sugar', ('superfine sugar',)),
    CatalogueEntry(EGG, 'Egg'),
    CatalogueEntry(CREAM, 'Double cream', ('heavy cream',)),
]


def line(name: str | None, ingredient_id: str | None = None, **rest) -> dict:
    return {'text': f'1 {name}', 'name': name, 'ingredient_id': ingredient_id} | rest


# An invented lemon sponge: what a page's draft would hold once its lines are matched (#43).
SPONGE = [
    line('unsalted butter', BUTTER),  # 0: the catalogue's Butter, through its alias
    line('superfine sugar', CASTER_SUGAR),  # 1: Caster sugar, through its alias
    line('eggs', EGG),  # 2
    line('self-raising flour'),  # 3: matched nothing
    line('lemons'),  # 4
]


def suggest(lines: list[dict], text: str, catalogue=CATALOGUE) -> list[Suggestion]:
    return StepInputSuggester(lines, catalogue).suggest(text)


def s(lines, mention, portion=None, confidence='high') -> Suggestion:
    return Suggestion(tuple(lines), mention, portion, confidence)


def test_a_step_with_no_ingredient_named_gets_no_suggestion():
    assert suggest(SPONGE, 'Heat the oven to 180 °C and line a 20 cm tin.') == []


def test_a_line_is_named_by_its_matched_ingredient_or_by_its_last_word():
    # "butter" is the catalogue's name for line 0 (high); "sugar" is only the last word of line 1's names (medium).
    assert suggest(SPONGE, 'Beat the butter and sugar until pale.') == [
        s([0], 'butter'),
        s([1], 'sugar', confidence='medium'),
    ]


def test_a_plural_or_singular_names_the_same_line():
    # Line 2 is "eggs" and matched Egg; "egg" and "Eggs" both name it.
    assert suggest(SPONGE, 'Beat in one egg at a time.') == [s([2], 'egg')]
    assert suggest(SPONGE, 'Then the Eggs, one at a time.') == [s([2], 'Eggs')]
    assert suggest(SPONGE, 'Zest the lemon.') == [s([4], 'lemon')]


def test_the_full_name_and_an_alias_are_high_and_case_and_punctuation_do_not_matter():
    assert suggest(SPONGE, 'Sift the Self Raising Flour.') == [s([3], 'Self Raising Flour')]
    assert suggest(SPONGE, 'Add the caster sugar.') == [s([1], 'caster sugar')]


def test_half_the_line_is_a_portion_of_one_half():
    assert suggest(SPONGE, 'Fold in half the flour.') == [s([3], 'flour', '½', 'medium')]
    assert suggest(SPONGE, 'Fold in half of the flour.') == [s([3], 'flour', '½', 'medium')]
    assert suggest(SPONGE, 'Beat in half of the softened butter.') == [s([0], 'butter', '½')]


@pytest.mark.parametrize(
    ('text', 'portion'),
    [
        ('Add a third of the butter.', '⅓'),
        ('Add one third of the butter.', '⅓'),
        ('Add two thirds of the butter.', '⅔'),
        ('Add a quarter of the butter.', '¼'),
        ('Add three quarters of the butter.', '¾'),
        ('Add ½ of the butter.', '½'),
        ('Add 1/3 of the butter.', '⅓'),
    ],
)
def test_a_fraction_said_in_words_or_figures_is_a_portion(text, portion):
    assert suggest(SPONGE, text) == [s([0], 'butter', portion)]


@pytest.mark.parametrize(
    'text',
    [
        'Add the remaining butter.',
        'Add the rest of the butter.',
        'Add the other half of the butter.',  # what is left: the input with no portion
        'Add the second half of the butter.',
        'Cut the butter in half.',  # a fraction after the name says how it is cut, not how much is used
        'Add half a cup of the butter.',  # an amount, which a suggestion never reads
        'Add 2 tbsp of the butter.',
        'Add half the cream and butter.',  # the fraction is the cream's; this is not the cream line
    ],
)
def test_a_step_that_does_not_clearly_say_a_fraction_suggests_no_portion(text):
    assert suggest(SPONGE, text) == [s([0], 'butter')]


def test_a_line_named_twice_in_a_step_gets_one_suggestion_and_no_portion():
    # Half now and the rest later: the step uses it all.
    text = 'Beat half the butter until soft, then add the remaining butter.'
    assert suggest(SPONGE, text) == [s([0], 'butter')]


def test_a_name_two_lines_share_offers_both_to_pick_from():
    lines = [line('brown sugar'), line('white sugar'), line('eggs', EGG)]
    assert suggest(lines, 'Whisk the eggs with the sugar.') == [s([2], 'eggs'), s([0, 1], 'sugar', None, 'low')]
    # The full name wins over the shared last word.
    assert suggest(lines, 'Whisk the eggs with the brown sugar.') == [s([2], 'eggs'), s([0], 'brown sugar')]
    assert suggest(lines, 'Add half the sugar.') == [s([0, 1], 'sugar', '½', 'low')]


def test_two_lines_of_the_same_name_are_offered_both():
    # The cake's sugar and the icing's: which one the step means is the cook's to say.
    lines = [line('sugar', group_label='Cake'), line('sugar', group_label='Icing')]
    assert suggest(lines, 'Beat in the sugar.') == [s([0, 1], 'sugar', None, 'low')]


def test_a_full_name_and_another_lines_last_word_that_collide_are_both_offered():
    lines = [line('sugar'), line('brown sugar')]
    assert suggest(lines, 'Add the sugar.') == [s([0, 1], 'sugar', None, 'low')]


def test_harmless_modifiers_in_the_parsed_name_are_left_out_at_medium():
    lines = [line('finely chopped walnuts')]
    assert suggest(lines, 'Scatter over the walnuts.') == [s([0], 'walnuts', confidence='medium')]
    assert suggest(lines, 'Scatter over half the chopped walnuts.') == [s([0], 'walnuts', '½', 'medium')]


@pytest.mark.parametrize(
    'text',
    [
        'Butter and flour a 20 cm tin.',  # the start of a sentence is its verb
        'Grease and flour the tin.',  # a name followed by "the" or "a" is a verb
        'Cream the margarine until light.',
        'Lightly flour a work surface. Roll out the dough.',
        'Juice the lemon.',
    ],
)
def test_a_name_used_as_a_verb_is_not_suggested(text):
    lines = [line('butter', BUTTER), line('plain flour'), line('heavy cream', CREAM), line('lemon juice')]
    assert suggest(lines, text) == []


@pytest.mark.parametrize(
    'text',
    [
        'Fold the flour into the egg mixture.',
        'Brush with the egg wash.',
        'Pour over the butter sauce.',
    ],
)
def test_a_name_that_only_describes_something_made_from_it_is_not_that_line(text):
    lines = [line('eggs', EGG), line('butter', BUTTER)]
    assert suggest(lines, text) == []


def test_a_last_word_that_names_a_made_thing_is_never_a_name_on_its_own():
    # "the sauce" in a step is the sauce being made, not the line of soy sauce.
    lines = [line('soy sauce'), line('chicken stock')]
    assert suggest(lines, 'Pour the sauce over and add the stock.') == [s([1], 'stock', confidence='medium')]


def test_a_mention_keeps_the_text_as_written_and_accents_fold():
    lines = [line('crème fraîche')]
    assert suggest(lines, 'Stir in the CREME FRAICHE.') == [s([0], 'CREME FRAICHE')]


def test_unparsed_lines_and_lines_with_no_name_are_never_suggested():
    lines = [{'text': '2 eggs', 'status': 'unparsed', 'name': 'eggs'}, {'text': 'a pinch', 'name': None}]
    assert suggest(lines, 'Beat the eggs with a pinch of salt.') == []


def test_suggestions_follow_the_order_of_the_text():
    assert suggest(SPONGE, 'Grate the lemons, then add the eggs and the butter.') == [
        s([4], 'lemons'),
        s([2], 'eggs'),
        s([0], 'butter'),
    ]


def test_suggest_step_inputs_fills_every_step_of_a_draft_and_keeps_it_valid():
    draft = validate_draft(
        {
            'lines': SPONGE,
            'steps': [
                {'text': 'Heat the oven to 180 °C.'},
                {'text': 'Beat the butter and sugar until pale, then beat in the eggs.'},
                {'text': 'Fold in half the flour, then the remaining flour and the zest of both lemons.'},
            ],
        }
    )
    suggested = suggest_step_inputs(draft, CATALOGUE)
    # Each with why (#484); step 2 takes no earlier step (step 1 only heats the oven), step 3 follows on from it, and
    # as the last step takes the oven step 1 heated, which no step used.
    assert [step['suggested_inputs'] for step in suggested['steps']] == [
        [],
        [
            {'lines': [0], 'steps': [], 'mention': 'butter', 'portion': None, 'confidence': 'high', 'reason': 'named'},
            {
                'lines': [1],
                'steps': [],
                'mention': 'sugar',
                'portion': None,
                'confidence': 'medium',
                'reason': 'named loosely',
            },
            {'lines': [2], 'steps': [], 'mention': 'eggs', 'portion': None, 'confidence': 'high', 'reason': 'named'},
        ],
        [
            # Named twice (half, then the rest): no portion.
            {
                'lines': [3],
                'steps': [],
                'mention': 'flour',
                'portion': None,
                'confidence': 'medium',
                'reason': 'named loosely',
            },
            {'lines': [4], 'steps': [], 'mention': 'lemons', 'portion': None, 'confidence': 'high', 'reason': 'named'},
            {
                'lines': [],
                'steps': [1],
                'mention': '',
                'portion': None,
                'confidence': 'low',
                'reason': 'follows on from step 2',
            },
            {
                'lines': [],
                'steps': [0],
                'mention': '',
                'portion': None,
                'confidence': 'low',
                'reason': 'the last step takes what is left',
            },
        ],
    ]
    assert validate_draft(suggested) == suggested


def test_suggesting_again_works_every_suggestion_out_afresh():
    # A draft suggested before (or by a model's reading, before #484): what it held is replaced, not added to.
    stale = {'lines': [0], 'steps': [], 'mention': 'butter', 'portion': None, 'confidence': 'high'}
    draft = validate_draft(
        {
            'lines': SPONGE,
            'steps': [
                {'text': 'Whisk the eggs.'},
                {'text': 'Fold the egg mixture into the flour.', 'suggested_inputs': [stale]},
            ],
        }
    )
    suggested = suggest_step_inputs(draft, CATALOGUE)
    # "The egg mixture" is what step 1 made of the eggs (#484): named, so medium.
    assert suggested['steps'][1]['suggested_inputs'] == [
        {
            'lines': [3],
            'steps': [],
            'mention': 'flour',
            'portion': None,
            'confidence': 'medium',
            'reason': 'named loosely',
        },
        {
            'lines': [],
            'steps': [0],
            'mention': 'egg mixture',
            'portion': None,
            'confidence': 'medium',
            'reason': 'named',
        },
    ]
    assert validate_draft(suggested) == suggested


def test_a_matched_ingredient_missing_from_the_catalogue_falls_back_to_the_parsed_name():
    lines = [line('unsalted butter', _id(99))]
    assert suggest(lines, 'Melt the unsalted butter.') == [s([0], 'unsalted butter')]
    assert suggest(lines, 'Melt the butter.') == [s([0], 'butter', confidence='medium')]


def test_hostile_long_steps_are_suggested_in_bounded_time():
    # 500 lines of long, overlapping names and 80 steps built from those very names and fraction words: every place in
    # the text is a candidate. A limit in seconds depends on the machine (5 s failed on GitHub's Windows runner, #372),
    # so the test compares the same work at a quarter of the length: linear work takes about 4 times as long at full
    # length, work that grows with the square of a step's length about 16 times.
    words = [f'w{n}' for n in range(30)]
    lines = [line(' '.join(words[n % 23 : n % 23 + 7]) + ' sugar') for n in range(500)]
    text = (' half of the ' + ' '.join(words) + ' sugar,') * 200

    def cpu_time_for(length: int) -> float:
        draft = validate_draft({'lines': lines, 'steps': [{'text': text[:length]}] * 80})
        started = time.thread_time()
        suggest_step_inputs(draft, CATALOGUE)
        return time.thread_time() - started

    quarter = cpu_time_for(2_500)
    with cpu_time_under(60):  # a backstop: about 2 s on a fast PC, 6 s on GitHub's Windows runner
        full = cpu_time_for(10_000)
    assert full / quarter < 8, f'{full:.2f} s at 10 000 characters, {quarter:.2f} s at 2 500'


# ---- from review ----


def test_a_case_fold_look_alike_in_a_fraction_is_no_portion_and_no_crash():
    # "ſ" (long s) case-folds to "s"; it is not a fraction the text clearly says.
    assert suggest(SPONGE, 'Add two thirdſ of the butter.') == [s([0], 'butter')]


@pytest.mark.parametrize(
    ('text', 'portion'),
    [
        ('Add two-thirds of the butter.', '⅔'),
        ('Add three-quarters of the butter.', '¾'),
        ('Add one-third of the butter.', '⅓'),
        ('Add 1⁄2 of the butter.', '½'),  # with the fraction slash
    ],
)
def test_hyphenated_fractions_and_the_fraction_slash_are_portions(text, portion):
    assert suggest(SPONGE, text) == [s([0], 'butter', portion)]


@pytest.mark.parametrize(
    ('lines', 'text'),
    [
        ([line('lemons'), line('orange juice')], 'Squeeze the lemon juice.'),
        ([line('cocoa'), line('baking powder')], 'Add the cocoa powder.'),
        ([line('orange juice')], 'Add the lime juice.'),
        ([line('brown sugar'), line('white sugar')], 'Add the caster sugar.'),
    ],
)
def test_a_last_word_after_another_word_of_a_name_is_not_that_line(lines, text):
    found = suggest(lines, text)
    names = [lines[i]['name'] for sg in found for i in sg.lines]
    assert 'orange juice' not in names and 'baking powder' not in names
    assert 'brown sugar' not in names and 'white sugar' not in names


def test_a_last_word_after_a_determiner_amount_or_sentence_start_still_names_the_line():
    lines = [line('self-raising flour')]
    for text in ('Fold in the flour.', 'Fold in flour.', 'Add 100 g flour.', 'Sift and add the sifted flour.'):
        assert suggest(lines, text) == [s([0], 'flour', confidence='medium')], text


def test_a_line_used_again_through_a_shared_name_loses_its_portion():
    lines = [line('brown sugar'), line('white sugar')]
    assert suggest(lines, 'Beat in half the brown sugar, then the remaining sugar.') == [
        s([0], 'brown sugar'),
        s([0, 1], 'sugar', None, 'low'),
    ]


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('Add the eggs a little at a time.', [s([2], 'eggs')]),
        ('Add the eggs an hour later.', [s([2], 'eggs')]),
        ('For the topping: butter and eggs.', [s([0], 'butter'), s([2], 'eggs')]),
    ],
)
def test_a_name_after_a_determiner_or_a_colon_is_not_read_as_a_verb(text, expected):
    assert suggest(SPONGE, text) == expected


def test_a_stored_plural_names_its_line_as_an_alias_does():
    # #124: an ingredient's stored plural ("loaves of test bread") is a name the cook may write, as ingredient
    # matching reads it. The line's own parsed name ("test bread") says nothing of "loaves", so only the plural
    # can name the line from "the loaves of test bread": high, as its name or an alias would be.
    loaf = _id(9)
    catalogue = [*CATALOGUE, CatalogueEntry(loaf, 'Test loaf of bread', plural_name='loaves of test bread')]
    lines = [line('test bread', loaf)]
    assert suggest(lines, 'Slice the loaves of test bread thinly.', catalogue) == [s([0], 'loaves of test bread')]


def test_a_hebrew_plural_or_singular_names_the_same_line():
    # #179: לימונים folds to לימון, as "lemons" to "lemon", less surely (medium). An invented line matched
    # nothing. (A joined prefix, הלימון, is still not split off: that is a separate rule.)
    assert suggest([line('לימונים')], 'סוחטים לימון.') == [s([0], 'לימון', confidence='medium')]
    assert suggest([line('לימון')], 'מגרדים לימונים.') == [s([0], 'לימונים', confidence='medium')]
    assert suggest([line('לימון')], 'סוחטים לימון.') == [s([0], 'לימון')]  # its own name: high


# ---- Hebrew one-letter prefixes (#484): "the", "and", "and the" are written onto the word ----

CAKE_HE = [line('חמאה'), line('סוכר'), line('קמח'), line('קקאו'), line('שמנת מתוקה'), line('שוקולד מריר')]


def test_a_hebrew_word_with_the_or_and_written_onto_it_names_the_line():
    # החמאה is ה + חמאה ("the butter"); והקקאו is וה + קקאו ("and the cocoa").
    assert suggest(CAKE_HE, 'מערבבים את החמאה עם הסוכר.') == [s([0], 'החמאה'), s([1], 'הסוכר')]
    assert suggest(CAKE_HE, 'מוסיפים את הקמח והקקאו.') == [s([2], 'הקמח'), s([3], 'והקקאו')]


def test_a_hebrew_name_is_named_less_surely_by_its_first_word():
    # Hebrew puts the noun first: שמנת מתוקה is a cream, שוקולד מריר a chocolate. "The cream" is that line, medium,
    # as "sugar" is the caster sugar.
    assert suggest(CAKE_HE, 'ממיסים את השוקולד עם השמנת.') == [
        s([5], 'השוקולד', confidence='medium'),
        s([4], 'השמנת', confidence='medium'),
    ]


def test_a_prefix_is_cut_only_when_two_letters_or_more_are_left():
    # ההל is ה + הל ("the cardamom"): a name of two letters is still a name.
    lines = [line('הל')]
    assert suggest(lines, 'מוסיפים את ההל.') == [s([0], 'ההל')]
    # Too short a word after the cut is no name: "הם" ("they") is not ה + ם.
    assert suggest([line('ם')], 'הם מוסיפים.') == []
