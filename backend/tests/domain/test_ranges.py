"""Reading numbers and ranges out of typed quantity text, and checking that text against the quantity.

Every expected value is worked out by hand in a comment next to it, not taken from the code.
"""

import math

import pytest

from recipeasy.domain.ranges import quantity_text_problem, range_low_end, scaled_low_end

# ---- the shared parser: comma decimals, the fraction slash, thousands separators ----


@pytest.mark.parametrize(
    ('text', 'low'),
    [
        ('1,5-2', 1.5),  # European decimal comma: 1.5 to 2
        ('0,5-1 l', 0.5),
        ('1⁄2-1 cup', 0.5),  # Unicode fraction slash: 1/2 to 1
        ('1-1⁄2-2', 1.5),  # US hyphenated mixed number with a fraction slash
        ('0.125-0.25', 0.125),  # three decimals after a leading zero cannot be a thousands separator
    ],
)
def test_range_low_end_reads_comma_decimals_and_fraction_slashes(text, low):
    assert range_low_end(text) == pytest.approx(low)


@pytest.mark.parametrize('text', ['1,000-2,000', '1.500-2.000 g'])
def test_range_with_a_possible_thousands_separator_is_unreadable(text):
    # "1,000" is a thousand in English and one in German: never guessed.
    assert math.isnan(range_low_end(text))


# ---- quantity text consistent with quantity (checked on save) ----


@pytest.mark.parametrize(
    ('text', 'quantity'),
    [
        ('2-3', 3),  # a range's high end is the quantity
        ('1 1/2-2 cups', 2),  # trailing words are fine
        ('½–1', 1),  # vulgar fraction low end, en dash
        ('1 to 2', 2.0000000001),  # within float tolerance
        ('2-2', 2),  # low end equal to high end
        ('100g-150g', 150),  # a unit on both ends
        ('150', 150),
        ('150 g', 150),
        ('1 1/2 cups', 1.5),
        ('1-1/2 cups', 1.5),  # US hyphenated mixed number: one and a half, not a range
        ('1½', 1.5),
        ('1⁄2 tsp', 0.5),  # fraction slash
        ('1,5', 1.5),  # decimal comma
        ('0,5 l', 0.5),
        ('1,5-2', 2),
        ('1/3', 0.333333333),  # 1/3 = 0.3333333333..., a client rounding it to 9 places is fine
        ('1,000', 1000),  # a thousand or one: unreadable, so accepted as free text
        ('1.000 g', 1000),
        ('1,000', 1),
        ('2 to about 3', 3),  # looks like a range but can't be read: free text, not "reads 2"
        ('a pinch', None),  # free text: accepted as is
        ('to taste', 5),
        (None, 2),
        (None, None),
    ],
)
def test_consistent_or_unreadable_quantity_text_has_no_problem(text, quantity):
    assert quantity_text_problem(text, quantity) is None


@pytest.mark.parametrize(
    ('text', 'quantity', 'message'),
    [
        ('2-3', 2, 'high end'),  # high end 3, quantity 2: stale after an edit
        ('1-2', 5, 'high end'),
        ('2-3', None, 'high end'),
        ('3-2', 2, 'low end'),  # low end 3 above high end 2
        ('3 cups', 2, 'reads 3'),
        ('2', 3, 'reads 2'),
        ('1 1/2 cups', 2, 'reads 1.5'),
        ('1,5', 15, 'reads 1.5'),
        ('2', None, 'reads 2'),
    ],
)
def test_inconsistent_quantity_text_is_a_problem(text, quantity, message):
    assert message in quantity_text_problem(text, quantity)


@pytest.mark.parametrize(
    ('text', 'message'),
    [
        ('1 cup', "'1 cup' reads 1, but the quantity is missing"),
        ('1-2', "the range '1-2' has high end 2, but the quantity is missing"),
    ],
)
def test_a_number_without_a_quantity_says_the_quantity_is_missing(text, message):
    problem = quantity_text_problem(text, None)
    assert problem == message
    assert 'None' not in problem


# ---- dual units: a parenthesised amount may be the stored one ----


@pytest.mark.parametrize(
    ('text', 'quantity', 'unit'),
    [
        ('1 stick (113g)', 113, 'g'),  # the parenthesised 113 g is what was stored
        ('1 stick (113 g)', 113, 'grams'),  # units compare through their aliases
        ('2 cups (475 ml)', 475, 'ml'),
        ('1/2 c (100 g)', 100, 'g'),
        ('1 stick (113 g)', 113.00000001, 'g'),  # within the float tolerance
        ('2 cups (475 ml)', 2, 'cups'),  # the leading amount, as before
        ('1-2 sticks (226 g)', 226, 'g'),  # a leading range that is not the stored amount
    ],
)
def test_parenthesised_amount_in_the_lines_unit_agrees(text, quantity, unit):
    assert quantity_text_problem(text, quantity, unit) is None


@pytest.mark.parametrize(
    ('text', 'quantity', 'unit'),
    [
        ('1 stick (113g)', 200, 'g'),  # neither 1 nor 113 is 200
        ('1 cup (475 ml)', 475, 'g'),  # 475, but in ml, not g
        ('1 stick (113 g)', 113, None),  # a bare count has no unit for the parenthesised amount to match
        ('1 stick (113 cans)', 113, 'cans'),  # free text is not in the unit table: no alias to match through
    ],
)
def test_parenthesised_amount_must_match_quantity_and_unit(text, quantity, unit):
    assert quantity_text_problem(text, quantity, unit) == f'{text!r} reads 1, but the quantity is {quantity}'


def test_range_low_end_is_read_only_when_the_leading_amount_is_stored():
    # Stored as 2 cups: the leading range 1-2 is the stored amount, so its low end 1 counts (x 1).
    assert scaled_low_end('1-2 cups (475 ml)', 2, 1, unit='cup') == 1
    # Stored as 226 g: the leading "1-2 sticks" is not the stored amount, so there is no range in g.
    assert scaled_low_end('1-2 sticks (226 g)', 226, 1, unit='g') is None
    # Scaled x 2 to 452 g: still the parenthesised amount (452 / 2 = 226 as typed), still no range.
    assert scaled_low_end('1-2 sticks (226 g)', 452, 2, unit='g') is None


# ---- a possible thousands separator has two readings, never guessed between ----


@pytest.mark.parametrize(
    'text',
    [
        '1,000\u2153-2',  # 1,000 then a third: 1000 1/3 or 1 1/3
        '1.000\u215b-2',  # then an eighth
        '1,000\xa0\u00bd-2',  # no-break space before the fraction
        '1,000\t\u00bd-2',  # tab before the fraction
        '01,000-2',  # a non-zero whole part, even with a leading zero
        '1000,000-2000',  # a comma and exactly three digits, however long the whole part
    ],
)
def test_more_possible_thousands_separators_are_unreadable(text):
    assert math.isnan(range_low_end(text))


def test_zero_whole_part_with_three_decimals_is_still_readable():
    assert range_low_end('0,125-1') == pytest.approx(0.125)  # "0,125" can't be a thousands separator


@pytest.mark.parametrize(
    ('text', 'quantity'),
    [
        ('750-1,000 g', 1000),  # high end 1000 (thousands) matches
        ('2-1,500 g', 1500),
        ('1/2-1.000 l', 1),  # high end 1 (three decimals) matches
        ('1,000\u2153', 1 + 1 / 3),  # 1,000 1/3 read as 1 1/3
        ('1,000', 1),
    ],
)
def test_ambiguous_number_matching_one_of_its_readings_has_no_problem(text, quantity):
    assert quantity_text_problem(text, quantity) is None


@pytest.mark.parametrize(
    ('text', 'quantity', 'message'),
    [
        # High end 1000 or 1, quantity 1200: the clear low end 750 would show as 750-1200 g.
        ('750-1,000 g', 1200, 'high end 1000 or 1'),
        ('2-1,500 g', 3, 'high end 1500 or 1.5'),
        ('1/2-1.000 l', 2, 'high end 1000 or 1'),
        ('1/2-1.000 l', None, 'high end 1000 or 1'),
        ('1,000', 1200, 'reads 1000 or 1'),
        ('750-1,000 g', 1, 'low end'),  # high end 1 matches, but 750 is above it
    ],
)
def test_ambiguous_number_matching_neither_reading_is_a_problem(text, quantity, message):
    assert message in quantity_text_problem(text, quantity)
