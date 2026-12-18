"""English plurals and the line-text case rule for ingredient names (#124).

Every expected value is worked out by hand from the rules in the plan on #124, not from the code.
"""

import pytest

from recipeasy.domain.inflection import IRREGULAR_PLURALS, counted_name, hebrew_singulars, line_name, plural, singulars


@pytest.mark.parametrize(
    ('word', 'expected'),
    [
        ('egg', 'eggs'),  # otherwise +s
        ('berry', 'berries'),  # consonant + y
        ('key', 'keys'),  # vowel + y: just +s
        ('peach', 'peaches'),  # ch, sh, x, z: +es
        ('radish', 'radishes'),
        ('box', 'boxes'),
        ('leaf', 'leaves'),  # the irregulars table
        ('loaf', 'loaves'),
        ('half', 'halves'),
        ('knife', 'knives'),
        ('potato', 'potatoes'),
        ('tomato', 'tomatoes'),
        ('mango', 'mangoes'),
        ('avocado', 'avocados'),  # not in the table: +s
        ('Walnuts', 'Walnuts'),  # already ends in s
        ('oats', 'oats'),
        ('Leaf', 'Leaves'),  # a capital stays a capital
        ('LEAF', 'LEAVES'),
        ('BERRY', 'BERRIES'),
        ('ביצה', 'ביצה'),  # not Latin script: never inflected
        ('', ''),
    ],
)
def test_plural(word, expected):
    assert plural(word) == expected


@pytest.mark.parametrize(
    ('name', 'expected'),
    [
        ('Egg', 'egg'),
        ('Garlic clove', 'garlic clove'),
        ('Granny Smith apple', 'Granny Smith apple'),  # a later capital: a proper name
        ('UHT milk', 'UHT milk'),  # the first word is not plain sentence case
        ('McVitie biscuit', 'McVitie biscuit'),
        ('lemon', 'lemon'),
        ('ביצה', 'ביצה'),
    ],
)
def test_line_name_lower_cases_only_a_plain_sentence_case_name(name, expected):
    assert line_name(name) == expected


@pytest.mark.parametrize(
    ('amount', 'expected'),
    [
        (1, 'egg'),
        (0.5, 'egg'),  # "½ egg"
        (0.25, 'egg'),
        (1.5, 'eggs'),  # "1½ eggs": above 1
        (2, 'eggs'),
        (3, 'eggs'),
    ],
)
def test_counted_name_is_singular_at_one_or_less(amount, expected):
    assert counted_name('Egg', None, amount) == expected


def test_counted_name_inflects_only_the_last_word_and_applies_the_case_rule():
    assert counted_name('Garlic clove', None, 3) == 'garlic cloves'
    assert counted_name('Egg yolk', None, 2) == 'egg yolks'
    assert counted_name('Granny Smith apple', None, 2) == 'Granny Smith apples'
    assert counted_name('Bay leaf', None, 2) == 'bay leaves'
    assert counted_name('Walnuts', None, 1) == 'walnuts'  # a plural mass noun stays as named


def test_a_stored_plural_is_used_as_stored_above_one_and_the_name_at_or_below():
    assert counted_name('Loaf of bread', 'Loaves of bread', 2) == 'Loaves of bread'
    assert counted_name('Loaf of bread', 'Loaves of bread', 1) == 'loaf of bread'
    assert counted_name('חלה', 'חלות', 3) == 'חלות'  # the only way to inflect a Hebrew name
    assert counted_name('חלה', None, 3) == 'חלה'


@pytest.mark.parametrize('word', ['berries', 'peaches', 'tomatoes', 'eggs', 'leaves', 'knives', 'boxes'])
def test_singulars_reads_a_plural_back(word):
    # #43's reverse rule: the forms a plural's singular may take (a superset; matching checks each).
    assert {
        'berries': 'berry',
        'peaches': 'peach',
        'tomatoes': 'tomato',
        'eggs': 'egg',
        'leaves': 'leaf',
        'knives': 'knife',
        'boxes': 'box',
    }[word] in singulars(word)


def test_singulars_leaves_a_word_that_is_no_plural():
    assert singulars('egg') == []
    assert singulars('glass') == []
    assert singulars('couscous') == []
    assert singulars('pas') == []  # too short to tell


@pytest.mark.parametrize(
    'word', [*IRREGULAR_PLURALS, 'egg', 'berry', 'peach', 'radish', 'box', 'avocado', 'lemon', 'clove', 'apple']
)
def test_plural_and_singulars_agree(word):
    # Display and matching read the same rules, so a plural shown is always read back as its singular.
    assert word in singulars(plural(word))


# ---- Hebrew plurals, folded for matching only (#179) ----
# Invented examples, each worked by hand: the regular masculine ending ים comes off, the last letter of
# what is left taking its final form (לימונים: לימונ, then נ as ן); the regular feminine ending ות becomes
# ה (עגבניות: עגבניה). A word of three letters or fewer is never folded: its "ending" is most of the word.


@pytest.mark.parametrize(
    ('word', 'expected'),
    [
        ('תפוחים', ['תפוח']),  # apples: no final form needed
        ('לימונים', ['לימון']),  # lemons: נ to its final ן
        ('זיתים', ['זית']),  # olives
        ('צימוקים', ['צימוק']),  # raisins
        ('אגוזים', ['אגוז']),  # nuts
        ('עגבניות', ['עגבניה']),  # tomatoes
        ('בננות', ['בננה']),  # bananas
        ('גבינות', ['גבינה']),  # cheeses
        ('תותים', ['תות']),  # strawberries
    ],
)
def test_hebrew_singulars_folds_the_regular_endings(word, expected):
    assert hebrew_singulars(word) == expected


@pytest.mark.parametrize(
    'word',
    [
        'תות',  # strawberry, singular: ות is not an ending here, and "תה" (tea) would be a false friend
        'מים',  # water: ים is most of the word
        'קמח',  # flour: no plural ending
        'שמנת',  # cream: ends in ת, not ות
        'תפוחי',  # construct form: not folded
        'apples',  # not Hebrew: the English rules read it
        'תפוחיםx',  # mixed scripts
        'פירות',  # fruit: irregular (of פרי), and the rule would make it פירה, mashed potatoes
        '',
    ],
)
def test_hebrew_singulars_leaves_false_friends_and_other_words_alone(word):
    assert hebrew_singulars(word) == []


def test_singulars_stays_english_only():
    # Matching asks both; singulars itself never folds Hebrew, so display (plural) and units never meet it.
    assert singulars('תפוחים') == []
