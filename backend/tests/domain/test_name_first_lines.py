"""Ingredient lines written name first, the amount after: "Heavy Cream 2 cups (475ml)".

Some blogs print every line this way. Every line here is invented, shaped like theirs. Expected values are worked
out by hand from the same rules as an amount-first line: a metric amount in brackets is preferred and the cups kept
as the alternate (1 US cup = 236.59 ml, so 2 cups = 473.2 ml, within 10 % of 475; 1 lb = 453.6 g, within 10 % of
454); cups and grams cannot be compared, so they are taken to agree. A name-first reading is an assumption the
text does not state, so its quantity, unit and name are at most medium. A tail that is not wholly an amount with
a unit is never read name first (rule 7): the line is left as it was.
"""

import pytest

from recipeasy.domain.ingredient_parser import Confidence, ParsedAmount, ParseStatus, parse_ingredient_line

MEDIUM, HIGH = Confidence.MEDIUM, Confidence.HIGH


def _read(text):
    parsed = parse_ingredient_line(text)
    return (
        parsed.status,
        parsed.quantity_text,
        parsed.quantity,
        parsed.unit,
        parsed.item_size,
        parsed.name,
        parsed.prep_note,
        parsed.alternate,
    )


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        (
            'Heavy Cream 2 cups (475ml)',
            ('2 cups (475ml)', 475.0, 'ml', None, 'Heavy Cream', None, ParsedAmount('2 cups', 2.0, 'us_cup')),
        ),
        # "c" is a cup; ½ cup and 100 g cannot be compared, so the grams are kept.
        ('Sugar 1/2c (100g)', ('1/2c (100g)', 100.0, 'g', None, 'Sugar', None, ParsedAmount('1/2c', 0.5, 'us_cup'))),
        (
            'Butter 1 stick (112g)',
            ('1 stick (112g)', 112.0, 'g', None, 'Butter', None, ParsedAmount('1 stick', 1.0, 'stick')),
        ),
        (
            'Salt 1/2 tsp (3g)',
            ('1/2 tsp (3g)', 3.0, 'g', None, 'Salt', None, ParsedAmount('1/2 tsp', 0.5, 'us_tsp')),
        ),
        # A count with a size word, as "2 large egg yolks (36g)" reads: the grams after a count go to the note.
        ('Egg Yolks 2 Large (36g)', ('2', 2.0, None, 'l', 'Egg Yolks', '36g', None)),
        ('Evaporated milk 6 fl oz', ('6 fl oz', 6.0, 'us_fl_oz', None, 'Evaporated milk', None, None)),
        # A second bracket that is no amount is a note.
        (
            'Semi Sweet Baking Chocolate 1lb (454g) (approx 2½ cups chopped chocolate)',
            (
                '1lb (454g)',
                454.0,
                'g',
                None,
                'Semi Sweet Baking Chocolate',
                'approx 2½ cups chopped chocolate',
                ParsedAmount('1lb', 1.0, 'lb'),
            ),
        ),
        (
            'Lightly Toasted Pecan Pieces 1 cup (110g)',
            (
                '1 cup (110g)',
                110.0,
                'g',
                None,
                'Lightly Toasted Pecan Pieces',
                None,
                ParsedAmount('1 cup', 1.0, 'us_cup'),
            ),
        ),
        ('Vanilla Extract 1 tsp', ('1 tsp', 1.0, 'us_tsp', None, 'Vanilla Extract', None, None)),
        # A note the name carries stays a note.
        ('Butter, softened 1 stick', ('1 stick', 1.0, 'stick', None, 'Butter', 'softened', None)),
    ],
)
def test_a_name_first_line_reads_its_trailing_amount(text, expected):
    assert _read(text) == (ParseStatus.PARSED, *expected)


def test_a_name_first_reading_is_marked_medium():
    confidence = parse_ingredient_line('Heavy Cream 2 cups (475ml)').confidence
    assert (confidence['quantity'], confidence['unit'], confidence['name']) == (MEDIUM, MEDIUM, MEDIUM)
    assert confidence['prep_note'] is HIGH
    sized = parse_ingredient_line('Egg Yolks 2 Large (36g)').confidence
    assert (sized['quantity'], sized['unit'], sized['name'], sized['item_size']) == (MEDIUM, MEDIUM, MEDIUM, MEDIUM)


def test_an_amount_first_line_reads_as_before():
    parsed = parse_ingredient_line('2 cups (475ml) heavy cream')
    assert (parsed.quantity, parsed.unit, parsed.name) == (475.0, 'ml', 'heavy cream')
    assert parsed.confidence['name'] is HIGH


@pytest.mark.parametrize(
    'text',
    [
        'Chocolate 70%',  # a percentage, not an amount
        'Flour 2 cups sifted',  # words after the amount: the tail is not only an amount
        'Eggs 2',  # a bare count: no unit to say the tail is an amount
        'Bake 20 minutes',  # minutes are no unit of an ingredient
        'Sugar 1 cup or more',  # an amount with another offered
        'Oven 180 C to 200 C',  # a capital C after a name may be Celsius
        'Oven 180C',
        'For the cream 2 cups:',
    ],
)
def test_a_tail_that_is_not_wholly_an_amount_is_not_read_name_first(text):
    parsed = parse_ingredient_line(text)
    assert (parsed.quantity_text, parsed.quantity, parsed.unit) == (None, None, None)


def test_a_name_with_a_digit_is_not_read_name_first():
    # "7up" starts with a number, so it is read amount first, as before: 7 of "up 2 cups", unsure.
    parsed = parse_ingredient_line('7up 2 cups')
    assert parsed.name != '7up'
    assert parsed.confidence['name'] is MEDIUM
    flavoured = parse_ingredient_line('Cocoa 70 2 tbsp')
    assert (flavoured.quantity_text, flavoured.unit) == (None, None)


@pytest.mark.parametrize('text', ['Flour - 2 cups', 'Flour – 2 cups', 'Flour: 2 cups', 'Flour — 2 cups'])
def test_a_separator_between_the_name_and_the_amount_is_not_the_names(text):
    parsed = parse_ingredient_line(text)
    assert (parsed.quantity_text, parsed.quantity, parsed.unit, parsed.name) == ('2 cups', 2.0, 'us_cup', 'Flour')


@pytest.mark.parametrize('text', ['Add 1 cup', 'Reserve 1 cup', 'Stir 2 tbsp', 'Bake 1 hour'])
def test_an_instruction_ending_in_an_amount_is_not_read_name_first(text):
    parsed = parse_ingredient_line(text)
    assert (parsed.quantity_text, parsed.quantity, parsed.unit) == (None, None, None)
