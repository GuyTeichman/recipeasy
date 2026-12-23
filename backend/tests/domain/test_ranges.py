"""Reading numbers and ranges out of typed quantity text, and checking that text against the quantity.

Every expected value is worked out by hand in a comment next to it, not taken from the code.
"""

import math

import pytest
from cpu_time import cpu_time_under

from recipeasy.domain.ranges import (
    LeadingAmount,
    QuantityTextError,
    compound_amount,
    leading_amount,
    quantity_from_text,
    quantity_text_problem,
    range_low_end,
    text_unit_problem,
    words_after_number,
)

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
    with cpu_time_under(0.5):  # about 2 ms when linear; quadratic took minutes
        assert quantity_text_problem(text, 1, 'g') is None


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('2-3 cups', LeadingAmount(3, None)),  # "2-3" ends at index 3
        ('250g-300g flour', LeadingAmount(8, 'g')),  # "300" spans 5-7; the low end's unit word is kept apart
        ('1 cup - 2 cups', LeadingAmount(9, 'cup')),
        ('2 1/2 cups', LeadingAmount(5, None)),  # trailing spaces are not part of the amount
        ('1-1/2 tsp', LeadingAmount(5, None)),  # one and a half, not a range
        ('300g', LeadingAmount(3, None)),
        ('1 to 2 eggs', LeadingAmount(6, None)),
        ('\u00bd tsp', LeadingAmount(1, None)),
        ('flour', None),
    ],
)
def test_leading_amount_says_where_the_typed_amount_ends(text, expected):
    assert leading_amount(text) == expected


def test_a_long_run_of_digits_is_read_in_linear_time():
    # An unanchored "digits-digits/digits" search restarted inside every run of digits: quadratic.
    with cpu_time_under(0.5):  # a few ms when linear; quadratic took seconds
        assert range_low_end('1' * 50_000) is None


def test_words_after_the_leading_number():
    assert words_after_number('3 pieces') == 'pieces'
    assert words_after_number(' \u00bd ') == ''
    assert words_after_number('1/2 batch') == 'batch'
    assert words_after_number('a pinch') is None
    assert words_after_number(None) is None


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
        ('1,000 g', "'1,000 g' reads 1000 or 1: write 1000, or 1 for the decimal"),
        ('1-1.500', "'1-1.500' reads 1500 or 1.5: write 1500, or 1.5 for the decimal"),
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
    assert str(error.value) == "'1-2' is a range; a sub-recipe line takes a single amount or multiple, not a range"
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


# ---- a bracketed amount in the line's unit gives the quantity read from text ----


@pytest.mark.parametrize(
    ('text', 'unit', 'quantity'),
    [
        ('1 stick (113 g)', 'g', 113),  # the one bracketed amount is in grams: it is the quantity
        ('1 stick (113 g)', 'grams', 113),  # compared through aliases
        ('1 cup (250 ml)', 'ml', 250),
        ('1 stick (113 g)', 'stick', 1),  # in sticks, the leading 1 is the quantity
        ('1 stick (113 g)', None, 1),  # no unit: nothing for the bracket to be in
        ('113 g (4 oz)', 'g', 113),  # the bracket is in another unit
        ('2-3 sticks (113 g)', 'g', 3),  # a range never takes its amount from a bracket
        ('1 (100 g) or (120 g)', 'g', 1),  # two bracketed amounts: neither stands in
    ],
)
def test_quantity_from_text_takes_a_lone_bracketed_amount_in_the_line_unit(text, unit, quantity):
    assert quantity_from_text(text, unit=unit) == pytest.approx(quantity)


def test_a_bracketed_number_too_large_to_read_is_no_error():
    # A huge fraction in brackets overflows a float; it is no amount to compare, never a server error.
    text = f'1 stick ({"1" * 400}/1 g)'
    assert quantity_text_problem(text, 1, 'stick') is None
    assert quantity_from_text(text, unit='g') == 1


# ---- text naming a unit other than the line's: never stored in the line's unit ----


@pytest.mark.parametrize(
    ('text', 'unit'),
    [
        ('1/2 tsp (3g)', 'g'),  # the lone bracketed 3 g stands in: no disagreement
        ('1/2 tsp (3g)', 'us_tsp'),  # "tsp" is the US teaspoon
        ('1/2c (100g)', 'g'),  # "c" is the cup, but the bracketed 100 g stands in
        ('6 fl oz', 'us_fl_oz'),  # "fl oz" is the US fluid ounce
        ('1 cup', 'uk_cup'),  # the cook's word for the line's cup: the UK twin of the US cup
        ('2 tsp', 'il_tsp'),  # likewise the Israeli teaspoon
        ('2', 'g'),  # no unit in the text: the number is in the line's unit
        ('100g', 'g'),
        ('2 heaped', 'us_tbsp'),  # no unit word after the number
        ('2 heaped tbsp', 'us_tbsp'),  # a word in no table is passed over; the tablespoon is the line's
        ('200g/7oz', 'g'),  # the first unit named is the line's
        ('2 cloves, about 10 g', None),  # cloves are a count: the first unit named decides
        ("100 ג'", 'g'),  # a Hebrew abbreviation of gram
        ('2 whole', 'egg'),  # count words differ freely ("whole" is a piece): both are counts
        ('2 eggs', None),  # no unit is a count, and a count word is a count too
        ('3 cloves', None),
        ('2 (6 oz)', None),  # two of 6 oz each: the bracket sizes each item, the count has no unit
        ('1-2 (6 oz)', None),
        ('3 (6 oz)', 'piece'),
        ('1 can', None),  # "can" is in no table: free text, nothing to compare
        ('2', None),
        ('2 cups', 'cans'),  # a free-text unit: nothing to compare
        ('2 cups', 'x'),  # a sub-recipe multiple: not a table unit
        ('a pinch', 'g'),  # no number
        ('', 'g'),
        (None, 'g'),
    ],
)
def test_text_in_the_line_unit_or_naming_none_has_no_unit_problem(text, unit):
    assert text_unit_problem(text, unit) is None


@pytest.mark.parametrize(
    ('text', 'unit', 'named'),
    [
        ('1/2 cup', 'g', 'cup'),  # read alone it is 0.5, which in g would be 0.5 g of a half cup
        ('1/2 tsp', 'g', 'tsp'),  # the bracket was edited away
        ('1/2 tsp (about 3g)', 'g', 'tsp'),  # "about 3g" is no lone bracketed amount
        ('1/2c', 'g', 'c'),
        ('6 fl oz', 'oz', 'fl oz'),  # a fluid ounce is no ounce of weight
        ('2 cups', 'ml', 'cups'),  # same dimension, still not the line's unit: 2 ml is not 2 cups
        ('1-2 cups', 'g', 'cups'),  # a range's high end is no more grams than a single number
        ('250g-300', 'ml', 'g'),  # the low end's unit word counts too
        ('1 stick', 'g', 'stick'),  # a stick is a count, a gram a weight
        ('2 heaped tbsp', 'g', 'tbsp'),  # past "heaped", the tablespoon: 2 g is no one's 2 tbsp
        ('1 cup(240ml)', 'g', 'cup'),  # no space before the bracket: still a cup, and 240 ml is not in g
    ],
)
def test_text_naming_another_unit_is_a_unit_problem(text, unit, named):
    mismatch = text_unit_problem(text, unit)
    assert mismatch is not None
    assert mismatch.message == (
        f"{text!r} is in {named}, but the line's unit is {unit}: set the unit to {named}, or type the amount in {unit}"
    )


@pytest.mark.parametrize(
    ('text', 'named', 'offered'),
    [
        ('200 g', 'g', 'g'),  # stored with no unit it would be 200 pieces of flour, the g lost
        ('2 cups', 'cups', 'us_cup'),  # an unqualified cup is the US one
        ('1-2 kg', 'kg', 'kg'),
        ('2 (6 oz) cups', 'cups', 'us_cup'),  # past the size of each, a unit still counts
        ('2 cups (475 ml)', 'cups', 'us_cup'),  # the bracket restates the cups
        ('200g/7oz', 'g', 'g'),  # #228 with the ounces beside it: still 200 g, never 200 pieces
    ],
)
def test_text_naming_a_unit_on_a_line_with_none_is_a_unit_problem(text, named, offered):
    mismatch = text_unit_problem(text, None)
    assert mismatch is not None
    assert mismatch.message == f'{text!r} is in {named}, but the line has no unit: set the unit to {named}'
    assert mismatch.unit.name == offered  # the unit a form can offer to set


# ---- one amount in two units: "1 lb 2 oz" is their sum ----


@pytest.mark.parametrize(
    ('text', 'unit', 'quantity'),
    [
        ('1 lb 2 oz', 'lb', 1.125),  # 2/16
        ('1lb2oz', 'lb', 1.125),
        ('1 lb. 2 oz.', 'lb', 1.125),
        ('1 pound 2 ounces', 'pounds', 1.125),
        ('1 lb 15 oz', 'lb', 1.9375),  # 15/16: near one pound, but no conversion of it
        ('1½ lb 2 oz', 'lb', 1.625),
        ('1 lb 0 oz', 'lb', 1),
        ('0 lb 8 oz', 'lb', 0.5),
        ('2 kg 300 g', 'kg', 2.3),
        ('1 l 50 ml', 'l', 1.05),
        ('1 cup 2 tbsp', 'cup', 1.125),  # 16 tbsp in a cup
        ('1 cup 2 tbsp', None, 1.125),
        ('1 cup 2 T', 'cup', 1.125),
        ('1 cup 1 t', 'cup', 1 + 1 / 48),  # 48 tsp in a cup
        ('1 cup 2 tbs', 'cup', 1.125),
        ('1 pint 4 fl oz', 'pint', 1.25),  # 16 fl oz in a US pint
        ('1 pint 5 fl oz', 'uk_pint', 1.25),  # 20 in a UK one
        ('1 כוס 2 כפות', 'il_cup', 1.125),  # 30 of 240 ml
        ('חצי ק"ג 100 גרם', 'kg', 0.6),
        ('1 lb 2 oz, trimmed', 'lb', 1.125),
        ('1 lb 2 oz (510 g)', 'lb', 1.125),
        ('1 lb 2 oz (510 g)', 'g', 510),  # the bracket is the amount in the line's unit
        ('1 lb 2 oz/510 g', 'lb', 1.125),
    ],
)
def test_an_amount_in_two_units_is_their_sum(text, unit, quantity):
    assert quantity_from_text(text, unit=unit) == pytest.approx(quantity, rel=1e-12)
    assert quantity_text_problem(text, quantity, unit) is None


@pytest.mark.parametrize(
    ('text', 'unit'),
    [
        ('1 lb 2 cups', 'lb'),  # a weight and a volume
        ('1 cup 120 g', 'cup'),
        ('2 oz 1 lb', 'oz'),  # the smaller unit first
        ('1 lb 2 lb', 'lb'),
        ('1 lb 20 oz', 'lb'),  # more than the pound it would be part of
        ('1 lb 200 g', 'lb'),  # two systems
        ('1/3 cup 5 tbsp', 'cup'),  # 5.33 tbsp are the third of a cup: said again, or added?
        ('1 lb 2 oz 3 g', 'lb'),  # three parts
        ('1 lb 2-3 oz', 'lb'),  # ranges
        ('1-2 lb 3 oz', 'lb'),
        ('1 lb 2 oz - 1 lb 4 oz', 'lb'),
        ('1 lb 2-oz', 'lb'),
        ('1 kg 1,250 g', 'kg'),  # a thousand, or one and a quarter
        ('1 cup plus 2 tbsp', 'cup'),
        ('1 cup, plus 2 tbsp', 'cup'),
        ('1 cup + 2 tbsp', 'cup'),
        ('1 cup less 2 tbsp', 'cup'),
        ('1 cup, 2 tbsp', 'cup'),
        ('1 stick 2 tbsp', 'stick'),
        ('1 ק"ג ו-200 גרם', 'kg'),
    ],
)
def test_two_amounts_that_are_not_one_sum_are_refused_never_cut(text, unit):
    assert compound_amount(text, unit) is None
    with pytest.raises(QuantityTextError, match='more than one amount'):
        quantity_from_text(text, unit=unit)


@pytest.mark.parametrize(
    ('text', 'unit', 'quantity'),
    [
        ('1 cup 240 ml', 'cup', 1),  # the same amount again, 236.6 ml rounded
        ('1 pint 570 ml', 'uk_pint', 1),  # 568 ml
        ('1 lb 16 oz', 'lb', 1),
        ('½ lb 8 oz', 'lb', 0.5),
        ('8 oz, 2 cups grated', 'oz', 8),
        ('1 lb 80/20', 'lb', 1),
        ('2 (6 oz) fillets', None, 2),
        ('250g-300g', 'g', 300),
    ],
)
def test_a_number_that_adds_nothing_leaves_the_amount_as_it_reads(text, unit, quantity):
    assert compound_amount(text, unit) is None
    assert quantity_from_text(text, unit=unit) == quantity


def test_an_amount_in_two_units_must_give_the_quantity():
    problem = quantity_text_problem('1 lb 2 oz', 1, 'lb')
    assert problem == "'1 lb 2 oz' reads 1.125, but the quantity is 1"
    # Saved before the two were summed, as the pound alone: it still loads.
    assert quantity_text_problem('1 lb 2 oz', 1, 'lb', stored=True) is None
    assert quantity_text_problem('1 lb 2 oz', 1.125, 'lb', stored=True) is None
    assert quantity_text_problem('1 lb 2 oz', 3, 'lb', stored=True) is not None


def test_an_export_reads_an_amount_in_two_units_as_it_was_read():
    assert quantity_from_text('1 lb 2 oz', unit='lb', sum_parts=False) == 1
    assert quantity_from_text('1 lb 2 cups', unit='lb', sum_parts=False) == 1


def test_an_amount_in_two_units_is_no_number_of_cans():
    with pytest.raises(QuantityTextError, match='cans'):
        quantity_from_text('1 lb 2 oz', unit='cans')


def test_an_amount_in_two_units_on_a_line_in_another_offers_the_larger():
    found = text_unit_problem('1 lb 2 oz', None)
    assert found is not None and found.unit.name == 'lb'
