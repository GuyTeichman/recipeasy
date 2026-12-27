"""Reading Hebrew ingredient lines (#181): unit words, number words, optional marks and alternatives.

Every line here is invented. Expected values are worked out by hand: an Israeli cup (כוס) is 240 ml, a
tablespoon (כף) 15 ml and a teaspoon (כפית) 5 ml, the measures Israeli recipes mean; חצי is ½, רבע ¼, שליש
⅓, שלושת רבעי ¾, שני שליש ⅔, and "X וחצי" is X and a half.
"""

import pytest
from cpu_time import cpu_time_under

from recipeasy.domain.ingredient_parser import (
    MAX_LINE_LENGTH,
    Confidence,
    ParsedAmount,
    ParseStatus,
    amount_word,
    parse_ingredient_line,
)
from recipeasy.domain.ranges import quantity_from_text, quantity_text_problem
from recipeasy.domain.units import UNITS, Dimension, Quantity, convert, get_unit


def _expected(
    quantity_text=None, quantity=None, unit=None, name=None, *, prep_note=None, optional=False, alternate=None
):
    """Every part a parsed line has, so each case asserts all of them."""
    return {
        'quantity_text': quantity_text,
        'quantity': quantity,
        'range_low': None,
        'unit': unit,
        'item_size': None,
        'name': name,
        'prep_note': prep_note,
        'optional': optional,
        'alternate': alternate,
        'package_size': None,
    }


def _parts(parsed) -> dict:
    return {key: getattr(parsed, key) for key in _expected()}


def _approx(expected: dict) -> dict:
    return {key: pytest.approx(value) if isinstance(value, float) else value for key, value in expected.items()}


# ---- the units ----


def test_the_israeli_measures_are_240_15_and_5_ml():
    assert UNITS['il_cup'].factor == 240.0
    assert UNITS['il_tbsp'].factor == 15.0
    assert UNITS['il_tsp'].factor == 5.0
    for name in ('il_cup', 'il_tbsp', 'il_tsp'):
        assert UNITS[name].dimension is Dimension.VOLUME
        assert UNITS[name].system == 'il'
    # 1½ Israeli cups are 360 ml; 2 tbsp are 30 ml; 2 Israeli cups are 480 / 236.588 = 2.029 US cups.
    assert convert(Quantity(1.5, UNITS['il_cup']), get_unit('ml')).amount == pytest.approx(360)
    assert convert(Quantity(2, UNITS['il_tbsp']), get_unit('ml')).amount == pytest.approx(30)
    assert convert(Quantity(2, UNITS['il_cup']), get_unit('us_cup')).amount == pytest.approx(2.0288, abs=1e-4)


@pytest.mark.parametrize(
    ('typed', 'unit'),
    [
        ('כוס', 'il_cup'),
        ('כוסות', 'il_cup'),
        ('כף', 'il_tbsp'),
        ('כפות', 'il_tbsp'),
        ('כפית', 'il_tsp'),
        ('כפיות', 'il_tsp'),
        ('גרם', 'g'),
        ("ג'", 'g'),
        ("גר'", 'g'),
        ('ג׳', 'g'),  # Hebrew geresh, U+05F3
        ('ק"ג', 'kg'),
        ('ק״ג', 'kg'),  # Hebrew gershayim, U+05F4
        ('קילו', 'kg'),
        ('קילוגרם', 'kg'),
        ('מ"ל', 'ml'),
        ('מיליליטר', 'ml'),
        ('ליטר', 'l'),
    ],
)
def test_hebrew_unit_words_name_their_units(typed, unit):
    assert get_unit(typed).name == unit


def test_an_english_cup_is_never_the_israeli_one():
    assert get_unit('cup').name == 'us_cup'
    assert get_unit('tbsp').name == 'us_tbsp'


# ---- lines ----

CASES = [
    # A bare count: the name may hold a unit this parser does not know, so it is assumed (medium).
    ('4 חלבונים', _expected('4', 4.0, None, 'חלבונים')),
    ('1 כוס סוכר', _expected('1 כוס', 1.0, 'il_cup', 'סוכר')),
    ('2 כוסות קמח', _expected('2 כוסות', 2.0, 'il_cup', 'קמח')),
    ('1 כף שמן', _expected('1 כף', 1.0, 'il_tbsp', 'שמן')),
    ('3 כפות מים', _expected('3 כפות', 3.0, 'il_tbsp', 'מים')),
    ('2 כפיות אבקת אפייה', _expected('2 כפיות', 2.0, 'il_tsp', 'אבקת אפייה')),
    ('1 כוס של קמח', _expected('1 כוס', 1.0, 'il_cup', 'קמח')),  # "של" (of) is no part of the name
    # Metric units, with and without geresh and gershayim.
    ('200 גרם שוקולד מריר', _expected('200 גרם', 200.0, 'g', 'שוקולד מריר')),
    ("100 ג' חמאה", _expected("100 ג'", 100.0, 'g', 'חמאה')),
    ("250 גר' סוכר", _expected("250 גר'", 250.0, 'g', 'סוכר')),
    ('100 ג׳ חמאה', _expected('100 ג׳', 100.0, 'g', 'חמאה')),
    ('1 ק"ג קמח', _expected('1 ק"ג', 1.0, 'kg', 'קמח')),
    ('1 ק״ג קמח', _expected('1 ק״ג', 1.0, 'kg', 'קמח')),
    ('1 קילו קמח', _expected('1 קילו', 1.0, 'kg', 'קמח')),
    ('200 מ"ל שמנת מתוקה', _expected('200 מ"ל', 200.0, 'ml', 'שמנת מתוקה')),
    ('1 ליטר חלב', _expected('1 ליטר', 1.0, 'l', 'חלב')),
    # Number words.
    ('חצי כוס חלב', _expected('חצי כוס', 0.5, 'il_cup', 'חלב')),
    ('רבע כוס סוכר', _expected('רבע כוס', 0.25, 'il_cup', 'סוכר')),
    ('שליש כוס שמן', _expected('שליש כוס', 1 / 3, 'il_cup', 'שמן')),
    ('שלושת רבעי כוס סוכר', _expected('שלושת רבעי כוס', 0.75, 'il_cup', 'סוכר')),
    ('3 רבעי עוף', _expected('3', 3.0, None, 'רבעי עוף')),  # three chicken quarters, never ¾ of a chicken
    ('שלושה רבעי עוף', _expected('שלושה', 3.0, None, 'רבעי עוף')),
    ('שני שליש כוס מים', _expected('שני שליש כוס', 2 / 3, 'il_cup', 'מים')),
    ('חצי לימון', _expected('חצי', 0.5, None, 'לימון')),  # half a lemon: a bare count
    ('שתי ביצים', _expected('שתי', 2.0, None, 'ביצים')),
    ('שלוש ביצים', _expected('שלוש', 3.0, None, 'ביצים')),
    ('עשרה תפוזים', _expected('עשרה', 10.0, None, 'תפוזים')),
    ('ביצה אחת', _expected(None, None, None, 'ביצה אחת')),  # a number after its noun is not read
    # X and a half, the number before or after the unit.
    ('2 וחצי כוסות קמח', _expected('2 וחצי כוסות', 2.5, 'il_cup', 'קמח')),
    ('1 וחצי כוסות קמח', _expected('1 וחצי כוסות', 1.5, 'il_cup', 'קמח')),
    ('שתיים וחצי כוסות קמח', _expected('שתיים וחצי כוסות', 2.5, 'il_cup', 'קמח')),
    ('כוס וחצי חלב', _expected('כוס וחצי', 1.5, 'il_cup', 'חלב')),
    # A unit with no number is one of it, as "a cup of sugar" is.
    ('כוס סוכר', _expected('כוס', 1.0, 'il_cup', 'סוכר')),
    ('כף סוכר', _expected('כף', 1.0, 'il_tbsp', 'סוכר')),
    ('כפית תמצית וניל', _expected('כפית', 1.0, 'il_tsp', 'תמצית וניל')),
    # How full the spoon is, after it (#384): heaped, level. The amount is read past it; the word goes to the note.
    ('1 כף גדושה סוכר', _expected('1 כף', 1.0, 'il_tbsp', 'סוכר', prep_note='גדושה')),
    ('2 כפיות שטוחות מלח', _expected('2 כפיות', 2.0, 'il_tsp', 'מלח', prep_note='שטוחות')),
    ('כף גדושה סוכר', _expected('כף', 1.0, 'il_tbsp', 'סוכר', prep_note='גדושה')),
    ('1 כף מחוקה סוכר', _expected('1 כף', 1.0, 'il_tbsp', 'סוכר', prep_note='מחוקה')),  # level
    ('1 כוס גדוש קמח', _expected('1 כוס', 1.0, 'il_cup', 'קמח', prep_note='גדוש')),  # heaped, masculine
    ('שקית סוכר וניל', _expected('שקית', 1.0, 'שקית', 'סוכר וניל')),
    # Package words are free-text units, as "1 can" is.
    ('1 פחית קרם קוקוס', _expected('1 פחית', 1.0, 'פחית', 'קרם קוקוס')),
    ('2 פחיות חלב קוקוס', _expected('2 פחיות', 2.0, 'פחיות', 'חלב קוקוס')),
    ('1 חבילה ביסקוויטים', _expected('1 חבילה', 1.0, 'חבילה', 'ביסקוויטים')),
    ('2 קופסאות שמנת', _expected('2 קופסאות', 2.0, 'קופסאות', 'שמנת')),
    # A pinch has no number, as "a pinch of" has none.
    ('קורט מלח', _expected('קורט', None, None, 'מלח')),
    # Optional marks.
    ('1 כוס סוכר (לא חובה)', _expected('1 כוס', 1.0, 'il_cup', 'סוכר', optional=True)),
    ('1 כוס סוכר (אופציונלי)', _expected('1 כוס', 1.0, 'il_cup', 'סוכר', optional=True)),
    ('1 כוס סוכר (רשות)', _expected('1 כוס', 1.0, 'il_cup', 'סוכר', optional=True)),
    ('חצי כוס אגוזים, לא חובה', _expected('חצי כוס', 0.5, 'il_cup', 'אגוזים', optional=True)),
    # Alternatives: the first is the name, the others go in the note.
    (
        '1 כף קורנפלור או קמח תפו"א (לא חובה)',
        _expected('1 כף', 1.0, 'il_tbsp', 'קורנפלור', prep_note='או קמח תפו"א', optional=True),
    ),
    (
        '1 פחית קרם קוקוס או חלב קוקוס, או כוס וחצי חלב רגיל',
        _expected('1 פחית', 1.0, 'פחית', 'קרם קוקוס', prep_note='או חלב קוקוס, או כוס וחצי חלב רגיל'),
    ),
    ('2 כפות חמאה או שמן (מומסת)', _expected('2 כפות', 2.0, 'il_tbsp', 'חמאה', prep_note='או שמן, מומסת')),
    # A bracketed metric amount is preferred, as after an English cup; the Israeli cup is no metric amount.
    (
        '1 כוס (240 מ"ל) חלב',
        _expected('1 כוס (240 מ"ל)', 240.0, 'ml', 'חלב', alternate=ParsedAmount('1 כוס', 1.0, 'il_cup')),
    ),
    # A word starting like a number word is no number: חציל is an aubergine.
    ('חציל', _expected(None, None, None, 'חציל')),
    ('2 חצילים', _expected('2', 2.0, None, 'חצילים')),
]


@pytest.mark.parametrize(('text', 'expected'), CASES, ids=[case[0] for case in CASES])
def test_parses_each_part_of_a_hebrew_line(text, expected):
    parsed = parse_ingredient_line(text)
    assert parsed.status is ParseStatus.PARSED
    assert _parts(parsed) == _approx(expected)


@pytest.mark.parametrize(('text', 'expected'), CASES, ids=[case[0] for case in CASES])
def test_a_parsed_hebrew_amount_saves_as_it_is_read(text, expected):
    # Saving accepts the parts as they are; where the text holds a number, saving's reader gives the same one.
    parsed = parse_ingredient_line(text)
    if parsed.quantity is None:
        return
    assert quantity_text_problem(parsed.quantity_text, parsed.quantity, parsed.unit) is None
    read = quantity_from_text(parsed.quantity_text, unit=parsed.unit)
    implied = parsed.quantity_text.split()[0] in ('כוס', 'כף', 'כפית', 'שקית')  # one, by the noun alone
    assert read == (None if implied else pytest.approx(parsed.quantity))


@pytest.mark.parametrize(
    ('text', 'field', 'confidence'),
    [
        ('1 כוס סוכר', 'unit', Confidence.HIGH),  # כוס names the Israeli cup: no assumption
        ('1 כוס סוכר', 'quantity', Confidence.HIGH),
        ('כוס סוכר', 'quantity', Confidence.HIGH),  # one cup, as the singular says
        ('4 חלבונים', 'unit', Confidence.MEDIUM),  # a bare count, assumed
        ('קורט מלח', 'quantity', Confidence.HIGH),  # an amount, just no number
        # One of two: a match to it, and the diet tags it brings, are for the cook to confirm.
        ('1 כוס מים או חלב', 'name', Confidence.MEDIUM),
        ('1 כוס מים', 'name', Confidence.HIGH),
    ],
)
def test_confidence_of_hebrew_parts(text, field, confidence):
    assert parse_ingredient_line(text).confidence[field] is confidence


@pytest.mark.parametrize(
    'text',
    [
        '2 או 3 ביצים',  # two amounts offered: neither alone is the quantity
        'כוס או שתיים קמח',  # a cup or two
        '2 עד 3 ביצים',
        '1 כוס ועוד 2 כפות קמח',  # two amounts added
        '1 ק"ג ו-200 גרם קמח',  # and 200 g: Hebrew's "and" is a prefix
        'כוס ו-2 כפות סוכר',  # a cup and 2 tablespoons
        'כוס ושתי כפות סוכר',
        'כוס וכף סוכר',  # a cup and a tablespoon
        '2 כפות וכפית סוכר',
        '2 כוסות ורבע חלב',  # 2¼ cups: saving would read the text as 2
        '2 כוסות וחצי סוכר',
        '1 ק"ג ורבע קמח',
        '2 ורבע כוסות חלב',
        'כוס ורבע ליטר חלב',  # a cup and a quarter of a litre
        'לפבלובה:',  # a heading
        '2 כוסות',  # no ingredient
        '1 כף גדושה',  # a heaped spoon of nothing, as "1 heaped tbsp"
    ],
)
def test_hebrew_text_that_cannot_be_read_is_unparsed(text):
    assert parse_ingredient_line(text).status is ParseStatus.UNPARSED


def test_a_hebrew_amount_in_two_units_is_their_sum():
    kilos = parse_ingredient_line('1 ק"ג 200 גרם קמח')
    assert (kilos.quantity_text, kilos.quantity, kilos.unit, kilos.name) == ('1 ק"ג 200 גרם', 1.2, 'kg', 'קמח')
    cups = parse_ingredient_line('2 כוסות 2 כפות סוכר')  # 30 ml of a 240 ml cup
    assert (cups.quantity, cups.unit, cups.name) == (2.125, 'il_cup', 'סוכר')


def test_a_hebrew_pinch_is_an_amount_word():
    assert amount_word('קורט') == 'קורט'


@pytest.mark.parametrize(
    ('text', 'quantity'),
    [
        ('חצי', 0.5),
        ('רבע כוס', 0.25),
        ('שני שליש כוס', 2 / 3),
        ('שלושה רבעים', 3.0),  # three quarters, counted: the number word alone, never ¾
        ('חצי וחצי', 0.5),  # only a whole number takes "and a half": the חצי alone, never 1
        ('שתיים וחצי', 2.5),
        ('2 וחצי', 2.5),
        ('אחת', 1.0),
        ('אחד', 1.0),
        ('שניים', 2.0),
        ('ארבע', 4.0),
        ('חמישה', 5.0),
        ('שש', 6.0),
        ('שבעה', 7.0),
        ('שמונה', 8.0),
        ('תשע', 9.0),
        ('עשר', 10.0),
        ('חציל', None),
    ],
)
def test_saving_reads_hebrew_number_words(text, quantity):
    # A cook typing the amount in the form gets the same number the import read.
    assert quantity_from_text(text) == (None if quantity is None else pytest.approx(quantity))


@pytest.mark.parametrize(
    'text',
    [
        'חצי ' * (MAX_LINE_LENGTH // 4),
        '1 ' + 'וחצי ' * ((MAX_LINE_LENGTH - 2) // 5),
        'כוס ' + 'ו' * (MAX_LINE_LENGTH - 4),
        '1 ' + "ג'" * ((MAX_LINE_LENGTH - 2) // 2),
        '1 ' + 'א' * (MAX_LINE_LENGTH - 3) + '"',
        '1 כוס ' + 'או ' * ((MAX_LINE_LENGTH - 6) // 3),
    ],
)
def test_hostile_hebrew_lines_are_parsed_in_bounded_time(text):
    with cpu_time_under(0.5):
        parse_ingredient_line(text)


def test_hebrew_number_text_saved_before_181_still_saves_whatever_its_quantity():
    # Hebrew number words were free text then: a stored "חצי כוס" of 120 ml was accepted, and still is, so older
    # data and exports keep loading. The words are read for a line saved without a quantity, never checked.
    assert quantity_text_problem('חצי כוס', 120, 'ml') is None
    assert quantity_text_problem('2 וחצי', 2) is None
    assert quantity_text_problem('שתי כפות', 30, 'g') is None
    assert quantity_text_problem('2 כוסות', 3, 'il_cup') is not None  # a number is checked as before


def test_a_curly_gershayim_names_the_unit_too():
    parsed = parse_ingredient_line('200 מ“ל חלב')
    assert (parsed.quantity, parsed.unit, parsed.name) == (200.0, 'ml', 'חלב')


@pytest.mark.parametrize(
    ('text', 'quantity_text', 'quantity', 'name'),
    [
        ('כוס וחצי סוכר', 'כוס וחצי', 1.5, 'סוכר'),
        ('כוס ורבע חלב', 'כוס ורבע', 1.25, 'חלב'),
        ('כוס ושליש חלב', 'כוס ושליש', 4 / 3, 'חלב'),
        ('כוס ושלושת רבעי חלב', 'כוס ושלושת רבעי', 1.75, 'חלב'),
    ],
)
def test_a_cup_and_a_part_of_one_is_read(text, quantity_text, quantity, name):
    parsed = parse_ingredient_line(text)
    assert (parsed.quantity_text, parsed.unit, parsed.name) == (quantity_text, 'il_cup', name)
    assert parsed.quantity == pytest.approx(quantity)
    assert quantity_text_problem(parsed.quantity_text, parsed.quantity, parsed.unit) is None


def test_a_hebrew_amount_said_again_is_its_other_measure():
    # An Israeli cup is 240 ml.
    parsed = parse_ingredient_line('2 כוסות 480 מ"ל חלב')
    assert (parsed.quantity, parsed.unit, parsed.name, parsed.alternate.quantity) == (2, 'il_cup', 'חלב', 480)
