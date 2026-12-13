"""Reading numbers and ranges out of typed quantity text, and checking that text against the quantity.

Every expected value is worked out by hand in a comment next to it, not taken from the code.
"""

import math

import pytest

from recipeasy.domain.ranges import QuantityTextError, quantity_from_text, quantity_text_problem, range_low_end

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


# ---- deriving the quantity from typed text ----


@pytest.mark.parametrize(
    ('text', 'quantity'),
    [
        ('2', 2),
        ('250 g', 250),
        ('1,5 kg', 1.5),  # decimal comma
        ('0,125', 0.125),  # a zero whole part is no thousands separator
        ('1 1/2 cups', 1.5),
        ('1-1/2 cups', 1.5),  # US hyphenated mixed number, not a range
        ('\u00bd', 0.5),
        ('1\u00bd', 1.5),
        ('1\u20444', 0.25),  # fraction slash
        ('2-3', 3),  # a range: its high end, the most you need
        ('1 to 2 cups', 2),
        ('250g-300g', 300),
        ('1-1 1/2', 1.5),
    ],
)
def test_quantity_from_text_reads_numbers_and_range_high_ends(text, quantity):
    assert quantity_from_text(text) == pytest.approx(quantity)


@pytest.mark.parametrize('text', [None, '', '   ', 'a pinch', 'to taste', '2 to about 3', '1/0'])
def test_quantity_from_text_is_none_for_no_number(text):
    assert quantity_from_text(text) is None


@pytest.mark.parametrize(
    ('text', 'message'),
    [
        ('1,000 g', "'1,000 g' reads 1000 or 1: write the number without the separator"),
        ('1-1.500', "'1-1.500' reads 1500 or 1.5: write the number without the separator"),
        ('3-2', "the range '3-2' has its low end 3 above its high end 2"),
        ('0', "'0' reads 0: a quantity must be above zero"),
        ('0-0', "'0-0' reads 0: a quantity must be above zero"),
    ],
)
def test_quantity_from_text_refuses_what_it_cannot_decide(text, message):
    with pytest.raises(QuantityTextError) as error:
        quantity_from_text(text)
    assert str(error.value) == message


def test_quantity_from_text_can_refuse_a_range():
    # A sub-recipe line is a multiple of a recipe: "1-2" batches has no one amount to scale.
    with pytest.raises(QuantityTextError) as error:
        quantity_from_text('1-2', allow_range=False)
    assert str(error.value) == "'1-2' is a range; a multiple of a recipe must be one number"
    assert quantity_from_text('1 1/2', allow_range=False) == 1.5
    assert quantity_from_text('1-1/2', allow_range=False) == 1.5


HUGE = '1' * 400  # parses as float('inf'): no amount anyone means


@pytest.mark.parametrize('text', [HUGE, f'{HUGE} g', f'1-{HUGE}', f'{HUGE}.5'])
def test_quantity_from_text_refuses_a_number_too_large_to_store(text):
    with pytest.raises(QuantityTextError) as error:
        quantity_from_text(text)
    assert str(error.value) == f'{text!r} is too large a number'


@pytest.mark.parametrize('text', [f'{HUGE}/2', f'1 {HUGE}/3', f'1-{HUGE}/2'])
def test_quantity_from_text_refuses_a_fraction_too_large_to_compute(text):
    # int / int overflows a float: an OverflowError, which must never escape as a server error.
    with pytest.raises(QuantityTextError) as error:
        quantity_from_text(text)
    assert str(error.value) == f'{text!r} is too large a number'


@pytest.mark.parametrize('text', [HUGE, f'{HUGE}/2', f'1-{HUGE}'])
def test_a_number_too_large_is_a_problem_whatever_the_quantity(text):
    assert quantity_text_problem(text, 5) == f'{text!r} is too large a number'
    assert quantity_text_problem(text, None) == f'{text!r} is too large a number'


def test_range_low_end_of_a_huge_fraction_is_unreadable_not_an_error():
    assert math.isnan(range_low_end(f'{HUGE}/2-3'))


def test_a_zero_reading_is_a_problem_even_with_a_zero_quantity():
    assert quantity_text_problem('0 g', 0) == "'0 g' reads 0: a quantity must be above zero"


def test_thousands_separator_followed_by_decimals_says_so():
    # "1,000.5" is a thousand and a half written with a separator; "reads 1000 or 1" would mislead.
    with pytest.raises(QuantityTextError) as error:
        quantity_from_text('1,000.5 g')
    assert str(error.value) == "'1,000.5 g' has a thousands separator: write the number without it, as 1000.5"
