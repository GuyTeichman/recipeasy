"""Reading numbers and ranges out of typed quantity text, and checking that text against the quantity.

Every expected value is worked out by hand in a comment next to it, not taken from the code.
"""

import math

import pytest

from recipeasy.domain.ranges import quantity_text_problem, range_low_end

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
