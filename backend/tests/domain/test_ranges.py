"""Reading numbers and ranges out of typed quantity text, and checking that text against the quantity.

Every expected value is worked out by hand in a comment next to it, not taken from the code.
"""

import math
import time

import pytest

from recipeasy.domain.ranges import quantity_text_problem, range_low_end, words_after_number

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


# ---- dual units: a bracketed amount may be the stored one ----


@pytest.mark.parametrize(
    ('text', 'quantity', 'unit'),
    [
        ('1 stick (113g)', 113, 'g'),  # the bracketed 113 g is what was stored
        ('1 stick (113 g)', 113, 'grams'),  # units compare through their aliases
        ('2 cups (475 ml)', 475, 'ml'),
        ('1/2 c (100 g)', 100, 'g'),
        ('1 stick (113 g)', 113.00000001, 'g'),  # within the float tolerance
        ('1 stick (113 g)', 1, 'stick'),  # "stick" is no unit in the table: grams can't be compared with it
        ('1 (14 oz) can', 14, 'oz'),
        ('1 (14 oz) can', 1, 'can'),
        # The leading amount stored, the bracket a rounded conversion in the same dimension: 2 US cups
        # are 473.18 ml, 1 US cup 236.59 ml; both within the 10 % a printed conversion is allowed.
        ('2 cups (475 ml)', 2, 'cups'),
        ('1 cup (250 ml)', 1, 'cup'),
        ('1-2 cups (475 ml)', 2, 'cups'),  # a leading range that is the stored amount
        ('2 (100 g)', 2, None),  # 2 eggs of about 100 g: grams are not comparable with a bare count
    ],
)
def test_bracketed_amount_agrees_or_is_not_comparable(text, quantity, unit):
    assert quantity_text_problem(text, quantity, unit) is None


@pytest.mark.parametrize(
    ('text', 'quantity', 'unit', 'message'),
    [
        ('1 cup (475 ml)', 475, 'g', "'1 cup (475 ml)' reads 1, but the quantity is 475"),  # ml is not g
        ('1 stick (113 cans)', 113, 'cans', "'1 stick (113 cans)' reads 1, but the quantity is 113"),
        # Only a single bracketed amount in text that is no range may stand in for the leading one.
        ('2-3 sticks (113 g)', 113, 'g', "the range '2-3 sticks (113 g)' has high end 3, but the quantity is 113"),
    ],
)
def test_bracketed_amount_that_cannot_stand_in_leaves_the_leading_reading(text, quantity, unit, message):
    assert quantity_text_problem(text, quantity, unit) == message


@pytest.mark.parametrize(
    ('text', 'quantity', 'unit'),
    [
        ('a stick (113 g)', 200, 'g'),  # stale: the bracket says 113 g
        ('1 stick (113g)', 200, 'g'),
        ('1 stick (113 g)', 1, 'g'),  # the leading 1 agrees, but it counts sticks; the bracket says 113 g
        ('2 cups (300 ml)', 2, 'cups'),  # 2 cups are 473.18 ml, far from 300 ml
        ('1 (14 oz) can', 1, 'lb'),  # 14 oz is 0.875 lb
        ('2 (100 g) - 3 (150 g)', 150, 'g'),  # 100 g disagrees, whatever 150 g does
    ],
)
def test_bracketed_amount_comparable_with_the_line_must_agree(text, quantity, unit):
    problem = quantity_text_problem(text, quantity, unit)
    assert problem is not None and 'in brackets' in problem


def test_unclosed_bracket_with_a_long_run_of_spaces_is_read_in_linear_time():
    # A regex whose unit word and the spaces after it can both take the run backtracks quadratically.
    text = '(1 g' + ' ' * 100_000
    started = time.perf_counter()
    assert quantity_text_problem(text, 1, 'g') is None
    assert time.perf_counter() - started < 0.5  # about 2 ms when linear; quadratic took minutes


def test_words_after_the_leading_number():
    assert words_after_number('3 pieces') == 'pieces'
    assert words_after_number(' \u00bd ') == ''
    assert words_after_number('1/2 batch') == 'batch'
    assert words_after_number('a pinch') is None
    assert words_after_number(None) is None
