"""Did you mean (#392): the closest words of the library's own vocabulary for a query that finds nothing.

Expected values are worked out by hand: each distance counts the single-letter insertions, deletions,
substitutions and swaps of neighbours that turn one word into the other. Words are invented or common
baking words, in English and Hebrew.
"""

import pytest

from recipeasy.domain.spelling import (
    CANDIDATES_PER_WORD,
    MAX_CORRECTED,
    MAX_TRIES,
    allowed_distance,
    edit_distance,
    suggested_terms,
    suggestions,
)

# ---- distance ----


@pytest.mark.parametrize(
    ('a', 'b', 'expected'),
    [
        ('chocolate', 'chocolate', 0),
        ('choclate', 'chocolate', 1),  # one letter left out
        ('chocolatte', 'chocolate', 1),  # one too many
        ('chocolabe', 'chocolate', 1),  # one wrong
        ('cohcolate', 'chocolate', 1),  # two neighbours swapped count once
        ('choclat', 'chocolate', 2),  # two left out
        ('flour', 'flower', 2),  # u→w, then e added
        ('שקולד', 'שוקולד', 1),  # Hebrew, the vav left out
        ('שוקולט', 'שוקולד', 1),  # Hebrew, ט for ד
        ('', 'abc', 3),
    ],
)
def test_the_distance_counts_single_letter_edits(a, b, expected):
    assert edit_distance(a, b, limit=5) == expected
    assert edit_distance(b, a, limit=5) == expected


def test_a_distance_past_the_limit_is_reported_as_just_past_it():
    # 'vanilla' to 'chocolate' takes far more than 2 edits: the count stops at 3, not the full distance.
    assert edit_distance('vanilla', 'chocolate', limit=2) == 3
    # Lengths 3 apart can never be within 2.
    assert edit_distance('abc', 'abcdef', limit=2) == 3


@pytest.mark.parametrize(
    ('word', 'expected'),
    [
        ('pie', 0),  # three letters or fewer: too short to tell a typo from another word
        ('cake', 1),
        ('tarte', 1),
        ('biscuit', 2),
        ('עוגה', 1),  # four Hebrew letters
        ('350', 0),  # numbers are never corrected
        ('egg2', 0),
    ],
)
def test_how_far_a_word_may_be_corrected_depends_on_its_length(word, expected):
    assert allowed_distance(word) == expected


# ---- suggestions ----

# What the library indexes, every column (known) and, of the names (titles, tags, ingredients), how many recipes
# hold each word.
KNOWN = sorted(['chocolate', 'chocolat', 'cake', 'cookies', 'hazelnut', 'butter', 'עוגת', 'שוקולד', 'whisk', 'flour'])
NAMES = {'chocolate': 4, 'cake': 6, 'cookies': 2, 'hazelnut': 1, 'butter': 5, 'עוגת': 2, 'שוקולד': 3, 'flour': 3}


def test_a_typo_is_suggested_as_the_closest_name():
    assert suggested_terms(['choclate'], KNOWN, NAMES) == ['chocolate']


def test_a_hebrew_typo_is_suggested_too():
    assert suggested_terms(['עוגת', 'שקולד'], KNOWN, NAMES) == ['עוגת', 'שוקולד']


def test_only_the_word_that_finds_nothing_changes():
    # 'cake' is in the library; 'choclate' is not.
    assert suggested_terms(['choclate', 'cake'], KNOWN, NAMES) == ['chocolate', 'cake']


def test_a_word_that_starts_a_known_word_is_kept_as_typed():
    # A query word matches as a prefix: 'hazel' already finds hazelnut, so it is no typo.
    assert suggested_terms(['hazel', 'choclate'], KNOWN, NAMES) == ['hazel', 'chocolate']


def test_no_suggestion_when_every_word_is_already_known():
    assert suggested_terms(['chocolate', 'cake'], KNOWN, NAMES) is None
    assert suggested_terms(['whisk'], KNOWN, NAMES) is None  # a step word: known, if not a name


def test_no_suggestion_when_nothing_is_close():
    assert suggested_terms(['pineapple'], KNOWN, NAMES) is None
    # One word close, one not: the query cannot be put right, so nothing is offered.
    assert suggested_terms(['choclate', 'pineapple'], KNOWN, NAMES) is None


def test_a_short_word_or_a_number_is_never_corrected():
    # 'cae' is three letters (one from cake); every word must match, so the whole query has no suggestion.
    assert suggested_terms(['cae'], ['cake'], {'cake': 1}) is None
    assert suggested_terms(['350'], ['360'], {'360': 1}) is None


def test_suggestions_come_only_from_names_not_from_steps_or_notes():
    # 'whisks' is one letter from the step word 'whisk', which no title, tag or ingredient holds.
    assert suggested_terms(['whisks'], KNOWN, NAMES) is None


def test_the_nearest_wins_then_the_most_used():
    # 'buttor': butter at 1; 'chocolatee': chocolate at 1 (held by 4) and chocolat at 2.
    assert suggested_terms(['buttor'], KNOWN, NAMES) == ['butter']
    assert suggested_terms(['chocolatee'], KNOWN, NAMES) == ['chocolate']
    # Two at the same distance: the one more recipes hold.
    assert suggested_terms(['tart'], ['taro', 'tara'], {'taro': 1, 'tara': 3}) == ['tara']
    # Held by as many: alphabetical, so the answer never depends on the order read.
    assert suggested_terms(['tart'], ['taro', 'tara'], {'taro': 2, 'tara': 2}) == ['tara']


def test_too_many_unknown_words_get_no_suggestion():
    words = ['choclate'] * (MAX_CORRECTED + 1)
    assert suggested_terms(words, KNOWN, NAMES) is None
    assert suggested_terms(['choclate'] * MAX_CORRECTED, KNOWN, NAMES) == ['chocolate'] * MAX_CORRECTED


def test_no_words_no_suggestion():
    assert suggested_terms([], KNOWN, NAMES) is None


# ---- the next closest, for when the closest finds nothing with the filters ----


def test_the_next_closest_words_follow_the_closest():
    # 'tart': tara and taro at 1 (tara held more), then nothing else within 1.
    assert list(suggestions(['tart'], ['taro', 'tara'], {'taro': 1, 'tara': 3})) == [['tara'], ['taro']]
    # A known word stays in every one.
    assert list(suggestions(['cake', 'tart'], ['cake', 'taro', 'tara'], {'taro': 1, 'tara': 3})) == [
        ['cake', 'tara'],
        ['cake', 'taro'],
    ]


def test_at_most_a_few_candidates_per_word_and_a_few_tries_in_all():
    names = {name: 1 for name in ['tara', 'taro', 'tare', 'tars']}
    # Four names at 1 from 'tart': only the first CANDIDATES_PER_WORD, alphabetical when held alike.
    assert list(suggestions(['tart'], sorted(names), names)) == [['tara'], ['tare'], ['taro']][:CANDIDATES_PER_WORD]
    # Two such words: 9 pairings, of which only MAX_TRIES, nearest in total first, then by rank.
    tried = list(suggestions(['tart', 'tart'], sorted(names), names))
    assert len(tried) == MAX_TRIES
    assert tried[0] == ['tara', 'tara']
    assert tried[1:3] == [['tara', 'tare'], ['tare', 'tara']]


def test_the_nearer_pairing_is_tried_before_a_farther_one():
    # 'biscote': biscotte at 1 (a t added), biscotti at 2 (e to t, an i added): held more, but farther.
    names = {'biscotte': 1, 'biscotti': 9}
    assert list(suggestions(['biscote'], sorted(names), names)) == [['biscotte'], ['biscotti']]
