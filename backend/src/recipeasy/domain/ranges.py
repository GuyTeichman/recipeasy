"""Reading a typed range ("1-2", "1 to 2", "1½–3 large") out of a line's quantity text.

Shared by scaling (to flag a range it cannot read, or a counted range whose scaled low end is not
whole) and display (to show both ends of a scaled range). A line's ``quantity`` holds a range's
high end; the low end exists only in the typed text, so this is the one place it is read from.

Precondition: ``quantity_text`` is the typed form of the line's ``quantity`` and ``unit``, so a
number read from it is in the line's unit. Text naming another unit ("1/2-1 kg" on a line in g) is
not detected here; saving a line (#17) is where the two are made to agree, with
``quantity_text_problem``.

Recipes often give an amount twice, the second in brackets: "1 stick (113 g)", "2 cups (475 ml)".
Either may be the stored one. The text agrees with the line when its leading amount gives the
quantity, as for any text, or when it holds exactly one bracketed amount, is no range, and that amount
is the quantity in the line's unit (compared through the unit table's aliases). A range never takes
its amount from a bracket, so a range read from the text is always in the line's unit. Whatever the
leading amount says, a bracketed amount comparable with the line's unit (same dimension) must agree
with the stored amount: within the float tolerance in the same unit, within 10 % in another, since a
printed conversion is rounded (1 US cup is 236.6 ml, printed as 240 or 250 ml).

A number is read only when it is unambiguous. A decimal comma is read ("1,5" is 1.5), but a comma
or point followed by exactly three digits after a non-zero whole part ("1,000", "1.000") may be a
thousands separator or a decimal, depending on where the recipe came from, and is never guessed:
it has two readings (1000 and 1), and only the line's quantity can pick one.

An amount given in two units of one measure and system, the larger first ("1 lb 2 oz", "2 kg 300 g"), is their sum
in the larger one, 1.125 lb (`compound_amount`). Two amounts that are not such a sum ("1 lb 2 cups", "1 cup plus
2 tbsp", three parts, a range) are refused when typed (`quantity_from_text`), never cut to the first; the same amount
said again ("1 cup 240 ml") is still read as the first. Text stored before this was read as its first number alone
and is left so.

Hebrew number words are numbers too (#181), so an amount an import read from "חצי כוס" is the one saving
reads: the fractions חצי ½, רבע ¼, שליש ⅓, שלושת רבעי ¾ and שני שליש ⅔, the numbers one to ten in their
masculine, feminine and construct forms (אחד, שתיים, שתי, שלושה, שלושת, …), and "וחצי" after a number or
one of these words ("2 וחצי", "שתיים וחצי": and a half). A word is read only whole: חציל (an aubergine) is
no חצי.
"""

import math
import re
import unicodedata
from decimal import Decimal
from itertools import islice
from typing import NamedTuple

from recipeasy.domain.limits import CONVERSION_TOLERANCE
from recipeasy.domain.units import UNITS, Dimension, Quantity, Unit, UnitError, convert, fold_accents, get_unit

__all__ = [
    'LeadingAmount',
    'QuantityTextError',
    'SHORTHAND_UNITS',
    'UNIT_NAME_WORD',
    'UNLISTED_ALIASES',
    'CompoundAmount',
    'amount_in_brackets',
    'compound_amount',
    'form_amount_text',
    'in_line_system',
    'is_foreign_letter',
    'is_whole_unit_name',
    'leading_amount',
    'plain_number',
    'quantity_from_text',
    'quantity_text_problem',
    'range_low_end',
    'scaled_low_end',
    'text_unit_problem',
    'words_after_number',
]

# The number forms are a US hyphenated mixed number ("1-1/2", one and a half), mixed ("1 1/2"),
# slash ("1/2"), decimal (point or comma) with an optional vulgar fraction ("1\u00bd", "1,5"), or a
# lone vulgar fraction ("\u00bd"). The slash may be the Unicode fraction slash ("1\u20442"). The
# group is atomic, so "1-1/2" is never backtracked into the range 1 to 1/2.
_FRACTIONS = '\u00bc\u00bd\u00be\u2150-\u215e'
_SLASH = '[/\u2044]'
# Hebrew fractions (#181), by value. Only the construct forms: "3 רבעי עוף" and "שלושה רבעי עוף" are three chicken
# quarters, not ¾ of a chicken, so they are not read.
_HEBREW_FRACTIONS: dict[str, float] = {
    'חצי': 1 / 2,
    'רבע': 1 / 4,
    'שליש': 1 / 3,
    'שלושת רבעי': 3 / 4,
    'שני שליש': 2 / 3,
    'שני שלישי': 2 / 3,
}
# Hebrew whole numbers, one to ten, masculine, feminine and construct; only these take "וחצי" (and a half).
_HEBREW_WHOLES: dict[str, float] = {
    **dict.fromkeys(('אחד', 'אחת'), 1.0),
    **dict.fromkeys(('שניים', 'שתיים', 'שני', 'שתי'), 2.0),
    **dict.fromkeys(('שלוש', 'שלושה', 'שלושת'), 3.0),
    **dict.fromkeys(('ארבע', 'ארבעה', 'ארבעת'), 4.0),
    **dict.fromkeys(('חמש', 'חמישה', 'חמשת'), 5.0),
    **dict.fromkeys(('שש', 'שישה', 'ששת'), 6.0),
    **dict.fromkeys(('שבע', 'שבעה', 'שבעת'), 7.0),
    **dict.fromkeys(('שמונה', 'שמונת'), 8.0),
    **dict.fromkeys(('תשע', 'תשעה', 'תשעת'), 9.0),
    **dict.fromkeys(('עשר', 'עשרה', 'עשרת'), 10.0),
}
_HEBREW_VALUES = _HEBREW_FRACTIONS | _HEBREW_WHOLES
_AND_A_HALF = 'וחצי'


def _alternatives(words: dict[str, float]) -> str:
    """The words as a regex alternation, longest first, so a phrase is tried before the word it starts with."""
    return '|'.join(word.replace(' ', r'\s+') for word in sorted(words, key=len, reverse=True))


_NOT_A_LETTER = r'(?![^\W\d_])'
_HEBREW = (
    rf'(?:{_alternatives(_HEBREW_FRACTIONS)}){_NOT_A_LETTER}'  # "חצי", "שלושת רבעי"
    rf'|(?:{_alternatives(_HEBREW_WHOLES)})(?:\s+{_AND_A_HALF})?{_NOT_A_LETTER}'  # "שתיים", "שתיים וחצי"
    rf'|\d+(?:[.,]\d+)?\s+{_AND_A_HALF}{_NOT_A_LETTER}'  # "2 וחצי"
)
_HEBREW_LETTER = re.compile('[\u05d0-\u05ea]')
_MIXED_HYPHEN = rf'\d+-\d+{_SLASH}\d+'
_NUMBER = (
    rf'(?>{_HEBREW}|{_MIXED_HYPHEN}|\d+\s+\d+{_SLASH}\d+|\d+{_SLASH}\d+'
    rf'|\d+(?:[.,]\d+)?\s*[{_FRACTIONS}]?|[{_FRACTIONS}])'
)
# The vulgar fraction characters themselves (_FRACTIONS is a regex class, "\u2150-\u215e" a range).
_FRACTION_CHARS = frozenset('\u00bc\u00bd\u00be' + ''.join(chr(c) for c in range(0x2150, 0x215F)))
# "1,000" or "1.000": a thousand, or one with three decimals. A zero whole part ("0,125") is clear,
# so the whole part is checked to be non-zero separately ("01,000" is still ambiguous).
_THOUSANDS_OR_DECIMAL = re.compile(r'(\d+)[.,](\d{3})')
_SEPARATOR = r'(?:[-\u2013\u2014]|\bto\b)'
# A unit word may follow the low end, as in "250g-300g" or "1 cup - 2 cups".
_UNIT_WORD = r'(?:[^\W\d_]+\.?\s*)?'
_RANGE = re.compile(rf'\s*({_NUMBER})\s*{_UNIT_WORD}{_SEPARATOR}\s*({_NUMBER})')
_LEADING_NUMBER = re.compile(rf'\s*({_NUMBER})')
# Anything with a separator next to a number might be a range, so one that _RANGE cannot read is
# reported as unreadable rather than passed as no range. A hyphen inside a word ("extra-large") is
# not next to a number, and the hyphen of a mixed number ("1-1/2") is not a separator.
_RANGE_LIKE = re.compile(rf'[\d{_FRACTIONS}]\s*{_SEPARATOR}|{_SEPARATOR}\s*[\d{_FRACTIONS}]')
# Not starting inside a number: a search restarting at every digit of a long run is quadratic.
_MIXED_HYPHEN_RE = re.compile(rf'(?<!\d){_MIXED_HYPHEN}')
# A bracketed amount with a unit word: "(113 g)", "(113g)", "(4 fl. oz)". The unit is checked against
# the unit table separately, so anything up to the closing bracket is taken as its name. The name ends
# on a non-space, so it and the spaces before the bracket can never both take a run of spaces: an
# unclosed "(1 g" and a long run of spaces would otherwise backtrack quadratically.
_BRACKETED = re.compile(rf'\(\s*({_NUMBER})\s*([^\W\d_](?:[^()\d]*[^()\d\s])?)\s*\)')


class _TooLarge(ArithmeticError):
    """A number too large to compute or store as a float ("1" * 400, or a fraction of it)."""


def _readings(text: str) -> tuple[float, ...]:
    """Every value one _NUMBER match may mean: one, or two for a possible thousands separator.

    "2", "1.5", "1,5", "1/2", "1 1/2", "1-1/2", "\u00bd", "1\u00bd" have one; "1,000" has 1000 and 1.
    Raises ValueError or ZeroDivisionError for text that is no number ("1/0"), and _TooLarge for a
    number too large for a float: float() quietly gives inf, int / int raises OverflowError.
    """
    try:
        values = _unchecked_readings(text)
    except OverflowError:
        raise _TooLarge from None
    if not all(math.isfinite(value) for value in values):
        raise _TooLarge
    return values


def _unchecked_readings(text: str) -> tuple[float, ...]:
    """_readings without the size checks."""
    text = ' '.join(text.split())  # every Unicode space (no-break, tab) as one plain space
    if text.endswith(f' {_AND_A_HALF}'):
        return tuple(value + 0.5 for value in _unchecked_readings(text.removesuffix(f' {_AND_A_HALF}')))
    if text in _HEBREW_VALUES:
        return (_HEBREW_VALUES[text],)
    fraction = 0.0
    whole = text
    if text[-1] in _FRACTION_CHARS:
        fraction, whole = unicodedata.numeric(text[-1]), text[:-1].rstrip()
    ambiguous = _THOUSANDS_OR_DECIMAL.fullmatch(whole)
    if ambiguous and int(ambiguous.group(1)) != 0:
        thousands = int(ambiguous.group(1) + ambiguous.group(2))
        decimal = float(f'{ambiguous.group(1)}.{ambiguous.group(2)}')
        return (thousands + fraction, decimal + fraction)
    return (_parse_one(text),)


def _parse_one(text: str) -> float:
    """Value of one unambiguous _NUMBER match, with its spaces already normalised."""
    text = text.replace('\u2044', '/').replace(',', '.')
    if '/' in text:
        whole, _, fraction = text.replace('-', ' ').rpartition(' ')
        numerator, denominator = fraction.split('/')
        return (float(whole) if whole else 0.0) + int(numerator) / int(denominator)
    if text[-1] in '0123456789':
        return float(text)
    return (float(text[:-1]) if text[:-1].strip() else 0.0) + unicodedata.numeric(text[-1])


def _parse_number(text: str) -> float:
    """Value of one _NUMBER match; ValueError for a number that may be read two ways ("1,000")."""
    readings = _readings(text)
    # Never empty: != 1, not > 1, so the checker knows one reading is left below.
    if len(readings) != 1:
        raise ValueError(f'{text!r} may be a thousands separator or a decimal')
    return readings[0]


def range_low_end(quantity_text: str | None) -> float | None:
    """The low end of a typed range ("1-2" -> 1); None if the text is not a range; NaN if unreadable."""
    if quantity_text is None:
        return None
    match = _RANGE.match(quantity_text)
    if match is not None:
        try:
            return _parse_number(match.group(1))
        except (ValueError, ArithmeticError):
            return math.nan
    return math.nan if _RANGE_LIKE.search(_MIXED_HYPHEN_RE.sub(' ', quantity_text)) else None


class LeadingAmount(NamedTuple):
    """Where a text's leading number or range ends, and the unit word typed after a range's low end."""

    end: int  # index just past the number, or the range's high end; trailing spaces not included
    low_unit: str | None  # "g" in "250g-300g"; None for a single number or a range with no word there


def leading_amount(text: str) -> LeadingAmount | None:
    """The number or readable range the text starts with, as the save-time readers see it; None without one.

    An import splits "2-3 cups flour" after "2-3" with it, so a line's quantity text is cut where
    `quantity_from_text` stops reading. Whether the numbers themselves can be read is not checked.
    """
    if (match := _RANGE.match(text)) is not None:
        # Between the two numbers: the low end's unit word, if any, then the separator, which ends it.
        between = text[match.end(1) : match.start(2)].strip()
        word = (between[:-2] if between.endswith('to') else between[:-1]).strip()
        return LeadingAmount(_end_of(match, 2), word or None)
    if (match := _LEADING_NUMBER.match(text)) is not None:
        return LeadingAmount(_end_of(match, 1), None)
    return None


def _end_of(match: re.Match[str], group: int) -> int:
    """Where a _NUMBER group ends without the spaces it may have taken after the number."""
    number = match.group(group)
    return match.end(group) - (len(number) - len(number.rstrip()))


def scaled_low_end(quantity_text: str | None, quantity: float, scaled_by: float) -> float | None:
    """A line's current low end, in its unit: the typed one times `scaled_by`.

    `quantity` is the line's current (high-end) quantity. None if the text is not a range; NaN if
    the range cannot be read or its low end is above `quantity` ("3-2"), which no one means.
    """
    low = range_low_end(quantity_text)
    if low is None or math.isnan(low):
        return low
    low *= scaled_by
    # Equal ends can differ by float error after repeated scaling; only a real excess is unreadable.
    if low > quantity and not math.isclose(low, quantity):
        return math.nan
    return low


# Typed text and quantity agree within this relative distance: a client may send 1/3 as 0.333333333.
_TEXT_TOLERANCE = 1e-6


def quantity_text_problem(
    quantity_text: str | None, quantity: float | None, unit: str | None = None, *, stored: bool = False
) -> str | None:
    """Why the typed text disagrees with the line's quantity, or None when it agrees or can't be read.

    Display and scaling read a range's low end from the typed text, so text left stale by an edit
    to the quantity would show wrong amounts. A readable range must end at the quantity and not
    start above it; text starting with a readable number must give the quantity. A possible
    thousands separator ("1,000") must give the quantity in one of its two readings. Text that can't
    be read ("a pinch", "2 to about 3", "1/0") is accepted as is: only a reading that disagrees is a
    problem. For the bracketed amount of a dual unit ("1 stick (113 g)"), see the module docstring; a
    bare count (`unit` None) is in pieces.

    `stored` text was accepted by an earlier save, when the unit table may not have known a bracket's unit ("1 boîte
    (2 pièces)" before #296), so its bracket is not checked again, and when "1 lb 2 oz" was read as 1 lb.
    """
    if quantity_text is None:
        return None
    if quantity is not None and not stored and (problem := _bracket_problem(quantity_text, quantity, unit)) is not None:
        return problem
    if _bracket_stands_in(quantity_text, quantity, unit):
        return None
    if range_low_end(quantity_text) is None and (compound := compound_amount(quantity_text, unit)) is not None:
        if _matching((compound.quantity,), quantity) is not None or _is_hebrew_reading(quantity_text[: compound.end]):
            return None
        if not stored:
            return f'{quantity_text!r} reads {compound.quantity:g}, but {_the_quantity(quantity)}'
    try:
        match = _RANGE.match(quantity_text)
        if match is not None and _is_hebrew_reading(match.group(0)):
            return None
        if match is not None:
            lows, highs = _readings(match.group(1)), _readings(match.group(2))
            if all(h <= 0 for h in highs):
                return _not_positive(quantity_text, highs)
            high = _matching(highs, quantity)
            if high is None:
                return f'the range {quantity_text!r} has high end {_or(highs)}, but {_the_quantity(quantity)}'
            if all(low > high for low in lows):
                return f'the range {quantity_text!r} has its low end {_or(lows)} above its high end {high:g}'
            return None
        if range_low_end(quantity_text) is not None:
            return None  # looks like a range but can't be read: free text
        match = _LEADING_NUMBER.match(quantity_text)
        if match is None or _is_hebrew_reading(match.group(1)):
            return None
        readings = _readings(match.group(1))
    except _TooLarge:
        return _too_large(quantity_text)
    except (ValueError, ArithmeticError):
        return None  # "1/0": no number
    if all(r <= 0 for r in readings):
        return _not_positive(quantity_text, readings)
    if _matching(readings, quantity) is None:
        return f'{quantity_text!r} reads {_or(readings)}, but {_the_quantity(quantity)}'
    return None


def _is_hebrew_reading(number: str) -> bool:
    """Whether a number was read from Hebrew words ("חצי", "2 וחצי").

    Such text was free text before #181, accepted whatever the quantity: it still is, so a line saved or exported
    then (a "חצי כוס" stored as 120 ml) still saves and imports. Its number is only read, never checked.
    """
    return _HEBREW_LETTER.search(number) is not None


def _the_quantity(quantity: float | None) -> str:
    return 'the quantity is missing' if quantity is None else f'the quantity is {quantity}'


def words_after_number(quantity_text: str | None) -> str | None:
    """What follows the text's leading number, trimmed ("3 pieces" -> "pieces"); None without one."""
    if quantity_text is None:
        return None
    match = _LEADING_NUMBER.match(quantity_text)
    return None if match is None else quantity_text[match.end() :].strip()


def _line_unit(unit: str | None) -> Unit | None:
    """The line's unit from the table, pieces for a bare count; None for free text ("cans")."""
    try:
        return get_unit(unit if unit is not None and unit.strip() else 'piece')
    except UnitError:
        return None


def _bracketed(quantity_text: str) -> list[tuple[tuple[float, ...], Unit | None]]:
    """Each bracketed amount's readings and unit (None if not in the table); unreadable numbers left out."""
    amounts: list[tuple[tuple[float, ...], Unit | None]] = []
    for match in _BRACKETED.finditer(quantity_text):
        try:
            readings = _readings(match.group(1))
        except (ValueError, ArithmeticError):
            continue  # "(1/0 g)", or a number too large to read: no amount to compare
        try:
            unit = get_unit(match.group(2))
        except UnitError:
            unit = None
        amounts.append((readings, unit))
    return amounts


def _comparable(a: Unit, b: Unit) -> bool:
    # Count units all have factor 1 but count different things: a clove is never an egg.
    return a.dimension is b.dimension and (a.dimension is not Dimension.COUNT or a == b)


def _bracket_problem(quantity_text: str, quantity: float, unit: str | None) -> str | None:
    """Why a bracketed amount comparable with the line's unit disagrees with the stored amount, if one does."""
    line_unit = _line_unit(unit)
    if line_unit is None:
        return None
    for readings, bracket_unit in _bracketed(quantity_text):
        if bracket_unit is None or not _comparable(bracket_unit, line_unit):
            continue  # grams of a stick: not comparable, so nothing to disagree with
        if bracket_unit == line_unit:
            agrees = _matching(readings, quantity) is not None
        else:
            stored = convert(Quantity(quantity, line_unit), bracket_unit).amount
            agrees = any(math.isclose(r, stored, rel_tol=CONVERSION_TOLERANCE) for r in readings)
        if not agrees:
            shown = f'{quantity:g} {unit}' if unit is not None and unit.strip() else f'{quantity:g}'
            return f'{quantity_text!r} gives {_or(readings)} {bracket_unit.name} in brackets, but the line is {shown}'
    return None


def _bracket_stands_in(quantity_text: str, quantity: float | None, unit: str | None) -> bool:
    """Whether the text's one bracketed amount, in text that is no range, is the quantity in the line's unit."""
    if quantity is None or unit is None or not unit.strip() or range_low_end(quantity_text) is not None:
        return False
    amounts = _bracketed(quantity_text)
    if len(amounts) != 1:
        return False
    readings, bracket_unit = amounts[0]
    return bracket_unit is not None and bracket_unit == _line_unit(unit) and _matching(readings, quantity) is not None


def _stand_in_amount(quantity_text: str, unit: str | None) -> float | None:
    """The one bracketed amount in the line's unit that stands in for the quantity, if the text has one."""
    if unit is None or not unit.strip() or range_low_end(quantity_text) is not None:
        return None
    amounts = _bracketed(quantity_text)
    if len(amounts) != 1:
        return None
    readings, bracket_unit = amounts[0]
    if bracket_unit is None or bracket_unit != _line_unit(unit) or len(readings) != 1 or readings[0] <= 0:
        return None
    return readings[0]


# The longest unit name is three words ("us fl oz"); brackets and punctuation around a word are no part of it.
_MAX_UNIT_WORDS = 3
# How far into the text a unit is looked for: past a word or two such as "heaped" or "level", no further.
_MAX_SCANNED_WORDS = 4
# One word of a unit name ("fl.", "oz"): a Hebrew abbreviation carries a geresh or gershayim, ASCII or Hebrew
# ("ג'", "ק\"ג", "מ״ל"), and an accent may be a combining mark of its own ("a\u0300"). The line parser reads it too.
UNIT_NAME_WORD = (
    r'(?:[\u05d0-\u05ea]+["\'\u05f3\u05f4\u2019\u201c\u201d][\u05d0-\u05ea]*|(?:[^\W\d_][\u0300-\u036f]*)+\.?)'
)
_UNIT_NAME_WORD = re.compile(UNIT_NAME_WORD)

# ---- a one-letter "c" or "t" that is no English cup or teaspoon (#296) ----

# "de", "di" and "d'" after an amount, as French, Spanish, Portuguese and Italian write "of": in small letters or
# all capitals, so a brand ("De Cecco", "Di Giorno", "D'Artagnan") and the English "de veined" are not one.
_NOT_OF = (
    r'(?!(?i:cecco|puy|arbol|la\s+rosa|giorno|saronno|bufala|anjou|artagnan|angelo|avignon|agen|espelette|lite|vita|olla|jour'
    r'|luxe|caf|veined|seeded|boned|stemmed|shelled|husked|hulled|skinned|pitted|ribbed|fatted|gassed|germinated)\b)'
)
_CAPITALS = r'(?=[A-Z]{2})'
FOREIGN_OF = (
    rf'(?:(?:de|di)\s+{_NOT_OF}|(?:DE|DI)\s+{_NOT_OF}{_CAPITALS}'
    rf"|d['\u2019]{_NOT_OF}(?=[a-z\u0153])|D['\u2019]{_NOT_OF}{_CAPITALS})"
)
"""A regex for a foreign "of" and what separates it from the name; the text's accents are folded first."""
# What a spoon's abbreviation says after its letter, in those languages: which spoon, or how full. Only with an "of"
# after it: "1 c. soupe de miel" is a spoon, "1 c. soupe mix" and "1 c creme de cassis" are cups.
_SPOON_WORD = (
    r'(?i:soupe|sopa|sopera|postre|sobremesa|dessert|table|cafe|caffe|cha|the|te'
    r'|rase?|rasa|raso|bombee?|colmada|colmo|cheia|pleine|grande|pequena|petite)'
)
_FOREIGN_AFTER = re.compile(
    rf'\s*(?:\(\s*)?(?:{FOREIGN_OF}|(?i:sopera|sobremesa)\b'
    rf'|(?:(?i:a|da)\s+(?:\w+\s+)?)?(?:{_SPOON_WORD}\s*\)?\s+){{0,2}}{FOREIGN_OF})'
)
# "c. à ..." in any spelling of the accent; "à la" is English too ("1 c à la king sauce").
_ACCENTED_A = re.compile(
    r'[\s-]*(?:\(\s*)?(?:[àáÀÁ]|[aA][\u0300\u0301])(?![^\W\d_]|[\u0300-\u036f]|\s+[lL][aA]\b|\s*\d)'
)
# "c.c.", "c.s.", "c/s": written as one word. "1 c. s.r. flour" and "1 c s/r flour" are cups.
_SECOND_LETTER = re.compile(r'(?:(?<=\.)|/)[csCS]\.?(?=[\s,;)]|$)')
# Without its accent "à" is also the English "a": "c. a s." is a spoon with an "of" (or nothing) after it, and no unit
# otherwise; "1 c a cafe blend" is a cup.
_PLAIN_A_LETTER = re.compile(r'\s*[aA](?:\s|\.\s*)[csCS]\.?(?=[\s,;)]|$)')
_AFTER_PLAIN_A = re.compile(rf'\s*(?:$|[(,/]|{FOREIGN_OF})')
# After a name ending in one letter ("c. à s."), a letter or a mark joined to it is another word: "c a s'mores".
_JOINED = re.compile(r"[^\W\d_]|['\u2019&-]|/[^\W\d_]")


def is_foreign_letter(typed: str, text: str, end: int) -> bool:
    """Whether `typed`, which ends at `end` in `text`, is a one-letter "c" or "t" of another language's abbreviation.

    "c. à table", "c. de miel", "c. rasa de azúcar" and "c.c." are no US cup, whichever measure they are, so nothing
    is read from them. When in doubt an English reading stays: "1 c. De Cecco pasta", "1 c crème de cassis".
    """
    if typed.lower().removesuffix('.') not in ('c', 't'):
        return False
    return (
        _ACCENTED_A.match(text, end) is not None
        or _PLAIN_A_LETTER.match(text, end) is not None
        or _SECOND_LETTER.match(text, end) is not None
        or _FOREIGN_AFTER.match(fold_accents(text[end:])) is not None
    )


def is_whole_unit_name(typed: str, text: str, end: int) -> bool:
    """Whether a spoon's name ("c. à s.") is one, not the start of other words ("c a s'mores", "c a cafe blend")."""
    words = [word.rstrip('.').lower() for word in unicodedata.normalize('NFC', typed).split()]
    if len(words) == 1:
        return True
    if words[0] == 'c' and words[1] == 'a' and words[-1] != 'soupe':
        return _AFTER_PLAIN_A.match(fold_accents(text[end:])) is not None
    return len(words[-1]) > 1 or _JOINED.match(text, end) is None


SHORTHAND_UNITS = {'T': 'us_tbsp', 't': 'us_tsp'}
"""The cook's one-letter spoons, told apart only by case, so matched by case."""
UNLISTED_ALIASES = {'tbs': 'us_tbsp', 'tbsps': 'us_tbsp', 'tbl': 'us_tbsp', 'tsps': 'us_tsp'}
"""Common spellings the unit table does not list, in lower case."""

_SYSTEM_PREFIXES = ('us_', 'uk_', 'il_')

# ---- one amount in two units: "1 lb 2 oz" ----


class CompoundAmount(NamedTuple):
    """An amount given in two units of one measure, the larger first: their sum, in the larger."""

    quantity: float  # 1.125 for "1 lb 2 oz"
    unit: Unit
    smaller: Unit
    end: int  # index just past the second unit


class _TwoAmounts(NamedTuple):
    """Two amounts at the start of a text; a number is None when it is a range, or can't be read as one value."""

    first: float | None
    unit: Unit
    second: float | None
    second_unit: Unit
    joiner: str  # what stands between them: "plus", "+", ","; '' for only a space
    end: int


# What may stand between two amounts besides spaces. Hebrew's "and" is a prefix ("ו-200 גרם").
_JOINER = re.compile(
    r'\s*(?:,?\s*(?:(?:plus|and|minus|less|ועוד|פחות)(?![^\W_])|[+&])|,|ו\s*[-–־]?(?=\s*\d))', re.IGNORECASE
)
_SPACED_UNIT_WORD = re.compile(rf'\s*({UNIT_NAME_WORD})')
_THEN_A_RANGE = re.compile(rf'\s*{_SEPARATOR}\s*[\d{_FRACTIONS}]')


def compound_amount(text: str, unit: str | None = None) -> CompoundAmount | None:
    """The amount in two units that `text` starts with, "1 lb 2 oz" as 1.125 lb; None when it is no such sum.

    Only two units of one measure and one system, the larger first, with less than one of it in the smaller. `unit` is
    the line's: "1 pint 5 fl oz" on a line in UK pints is in UK measures. Not a sum: a range, more parts, a word between
    them, and a second amount that may only say the first again ("1/3 cup 5 tbsp").
    """
    found = _two_amounts(text)
    if found is None or found.joiner or found.first is None or found.second is None:
        return None
    line_unit = _table_unit(unit)
    larger = line_unit if line_unit is not None and _same_measure(line_unit, found.unit) else found.unit
    smaller = _in_system_of(found.second_unit, larger)
    if larger.dimension is Dimension.COUNT or larger.dimension is not smaller.dimension:
        return None
    if _measures(larger) != _measures(smaller) or smaller.factor >= larger.factor:
        return None
    rest = found.second * smaller.factor / larger.factor
    if rest >= 1 or not found.first + rest > 0:
        return None
    if found.first < 1 and math.isclose(rest, found.first, rel_tol=CONVERSION_TOLERANCE):
        return None
    third = _next_amount(text, found.end)
    if _THEN_A_RANGE.match(text, found.end) or (third is not None and _adds(third.joiner, larger, third.unit)):
        return None
    return CompoundAmount(found.first + rest, larger, smaller, found.end)


def _two_amounts(text: str) -> _TwoAmounts | None:
    """The two amounts, each with a unit of the table, that `text` starts with; None when it does not."""
    lead = leading_amount(text)
    if lead is None or (unit := _unit_at(text, lead.end)) is None:
        return None
    following = _next_amount(text, unit[1])
    if following is None or not _adds(following.joiner, unit[0], following.unit):
        return None
    return _TwoAmounts(_one_value(text[: lead.end]), unit[0], *following)


class _NextAmount(NamedTuple):
    number: float | None
    unit: Unit
    joiner: str
    end: int


def _adds(joiner: str, unit: Unit, following: Unit) -> bool:
    """Whether an amount after another may be more of it: a comma's in another measure describes it ("8 oz, 2 cups
    grated")."""
    return joiner != ',' or unit.dimension is following.dimension


def _next_amount(text: str, pos: int) -> _NextAmount | None:
    """The amount with a unit right after another that ends at `pos`; None if there is none."""
    joiner = _JOINER.match(text, pos)
    start = joiner.end() if joiner is not None else pos
    lead = leading_amount(text[start:])
    if lead is None:
        return None
    end = start + lead.end
    hyphen = text.startswith('-', end)  # "2-oz": there, but not read
    unit = _unit_at(text, end + hyphen)
    if unit is None:
        return None
    number = None if hyphen else _one_value(text[start:end])
    return _NextAmount(number, unit[0], '' if joiner is None else joiner.group().strip(), unit[1])


def _one_value(number: str) -> float | None:
    """The one value of a leading number; None for a range, or a number read two ways or not at all."""
    if _RANGE.match(number) is not None:
        return None
    try:
        return _parse_number(number.strip())
    except (ValueError, ArithmeticError):
        return None


def _unit_at(text: str, pos: int) -> tuple[Unit, int] | None:
    """The unit of the table named right at `pos`, longest name first, and where it ends; None if there is none."""
    words: list[re.Match[str]] = []
    while len(words) < _MAX_UNIT_WORDS and (word := _SPACED_UNIT_WORD.match(text, words[-1].end() if words else pos)):
        words.append(word)
    for count in range(len(words), 0, -1):
        typed, end = ' '.join(word.group(1) for word in words[:count]), words[count - 1].end()
        if is_foreign_letter(typed, text, end):
            return None
        bare = typed.removesuffix('.')
        unit = _table_unit(SHORTHAND_UNITS.get(bare) or UNLISTED_ALIASES.get(bare.lower()) or typed)
        if unit is not None and is_whole_unit_name(typed, text, end):
            return unit, end
    return None


def _in_system_of(unit: Unit, other: Unit) -> Unit:
    """`unit`'s twin in the system of `other` ("fl oz" beside a UK pint is the UK one), or `unit` when it has none."""
    return UNITS.get(f'{other.system}_{_without_system(unit.name)}', unit)


# A word that names the system itself: "us cup", "uk_pint", "imperial pint".
_SYSTEM_WORD = re.compile(r'(?<![a-z])(?:us|uk|il|imperial)(?![a-z])', re.IGNORECASE)


def in_line_system(typed: str, line_unit: str | None) -> str:
    """The unit word `typed` as the line means it: "pint" beside a line in UK pints is the UK one.

    The line's own unit when `typed` is its twin in another system; `typed` when it is another measure, or names its
    system ("us cup").
    """
    unit, line = _table_unit(typed), _table_unit(line_unit)
    if unit is None or line is None or unit.dimension is Dimension.COUNT or _SYSTEM_WORD.search(typed):
        return typed
    return line.name if _same_measure(unit, line) else _in_system_of(unit, line).name


def _measures(unit: Unit) -> str | None:
    """The system a unit is written with; US and UK ones go together, since a spoon has no UK twin."""
    return 'us' if unit.system == 'uk' else unit.system


def _says_again(found: _TwoAmounts, unit: str | None) -> bool:
    """Whether the second amount is the first in another unit: exactly in one system, as rounded in two."""
    if found.joiner or found.first is None or found.second is None or not found.first > 0:
        return False
    larger, smaller = found.unit, found.second_unit
    if larger.dimension is Dimension.COUNT or larger.dimension is not smaller.dimension:
        return False
    tolerance = _TEXT_TOLERANCE if _measures(larger) == _measures(smaller) else CONVERSION_TOLERANCE
    line_unit = _table_unit(unit)
    ends = [larger, _in_system_of(larger, line_unit) if line_unit is not None else larger]
    return any(
        math.isclose(found.first * end.factor, found.second * _in_system_of(smaller, end).factor, rel_tol=tolerance)
        for end in ends
    )


def _unsummed(text: str, unit: str | None) -> bool:
    """Whether `text` starts with two amounts that are neither one sum nor one amount said twice."""
    found = _two_amounts(text)
    return found is not None and compound_amount(text, unit) is None and not _says_again(found, unit)


class UnitMismatch(NamedTuple):
    """Text naming a unit the line is not in: why, and the unit the text names (to offer as the line's)."""

    message: str
    unit: Unit


def text_unit_problem(quantity_text: str | None, unit: str | None) -> UnitMismatch | None:
    """Text read for its number that names a unit other than the line's ("1/2 cup" on a line in g); None if none.

    `quantity_from_text` reads only the number, so "1/2 cup" on a line in g would store 0.5 g, and "200 g" on a
    line with no unit 200 pieces. A lone bracketed amount in the line's unit stands in for the quantity ("1/2 tsp
    (3g)" in g is 3 g), so such text has no problem. The unit word is the one right after the leading number (or
    a range's low end), in the unit table; the line's US, UK or Israeli twin is the cook's word for it ("1 cup"
    of a UK cup), and counts never disagree ("2 whole" eggs, "3 cloves" with no unit). On a line that counts, an
    amount in brackets right after the count is the size of each item ("2 (6 oz)" fillets), so it is passed over. A
    line in a free-text unit ("cans") or a multiple has nothing to compare with.
    """
    if quantity_text is None or not quantity_text.strip():
        return None
    bare = unit is None or not unit.strip()
    line_unit = _line_unit(unit)  # the table's, pieces for a bare count
    if line_unit is None:
        return None
    if _stand_in_amount(quantity_text, unit) is not None:
        return None
    lead = leading_amount(quantity_text)
    if lead is None:
        return None
    rest = quantity_text[lead.end :]
    if line_unit.dimension is Dimension.COUNT and (size_of_each := _BRACKETED.match(rest.lstrip())) is not None:
        rest = rest.lstrip()[size_of_each.end() :]
    for typed in (lead.low_unit, _unit_word(rest)):
        named = _table_unit(typed)
        if named is not None and not _same_measure(named, line_unit):
            the_line = 'the line has no unit' if bare else f"the line's unit is {unit}"
            fix = f'set the unit to {typed}' + ('' if bare else f', or type the amount in {unit}')
            return UnitMismatch(f'{quantity_text!r} is in {typed}, but {the_line}: {fix}', named)
    return None


def _unit_word(rest: str) -> str | None:
    """The first unit name among `rest`'s first few words, longest first ("fl oz" before "fl"); None if none.

    Words are split as the line parser splits them, so "200g/7oz" names g and "1 cup(240ml)" a cup; a word in no
    table before it ("2 heaped tbsp") is passed over, so the unit after it still counts. "c. à table" names none.
    """
    words = list(islice(_UNIT_NAME_WORD.finditer(rest), _MAX_SCANNED_WORDS))
    for start in range(len(words)):
        for count in range(min(_MAX_UNIT_WORDS, len(words) - start), 0, -1):
            typed = ' '.join(word.group() for word in words[start : start + count])
            end = words[start + count - 1].end()
            if is_foreign_letter(typed, rest, end):
                return None
            # "C A&S flour": the words of a one-letter abbreviation have nothing but spaces and dots between them.
            if len(words[start].group().rstrip('.')) == 1 and _table_unit(rest[words[start].start() : end]) is None:
                continue
            if _table_unit(typed) is not None and is_whole_unit_name(typed, rest, end):
                return typed
    return None


def _table_unit(typed: str | None) -> Unit | None:
    if typed is None:
        return None
    try:
        return get_unit(typed)
    except UnitError:
        return None


def _same_measure(a: Unit, b: Unit) -> bool:
    """The same unit, its US/UK/Israeli twin, or both counts."""
    if a == b or (a.dimension is Dimension.COUNT and b.dimension is Dimension.COUNT):
        return True
    return _without_system(a.name) == _without_system(b.name)


def _without_system(name: str) -> str:
    return next((name.removeprefix(p) for p in _SYSTEM_PREFIXES if name.startswith(p)), name)


class QuantityTextError(ValueError):
    """Typed quantity text names a number that cannot be stored as it is; the message says why."""


def quantity_from_text(
    quantity_text: str | None, *, unit: str | None = None, allow_range: bool = True, sum_parts: bool = True
) -> float | None:
    """The quantity a line's typed text gives: its number, or a range's high end; None when it has no number.

    Text that is no range and holds exactly one bracketed amount in the line's `unit` gives that amount,
    so "1 stick (113 g)" on a line in g is 113, as `quantity_text_problem` accepts it. An amount in two units
    ("1 lb 2 oz") gives their sum in the larger (`compound_amount`).

    This is how a line saved with text alone gets its quantity, so the two always agree (see
    `quantity_text_problem`, which checks a quantity sent alongside the text). Text that can't be read
    ("a pinch", "2 to about 3", "1/0") has no quantity. Raises QuantityTextError for a number that
    can't be decided ("1,000": a thousand or one), a range whose low end is above its high end, a
    quantity of zero, a range where `allow_range` is False, or two amounts that are no one sum ("1 lb 2 cups").

    `sum_parts` False reads the first of two amounts alone, as before they were summed: an export's text keeps its
    meaning.
    """
    if quantity_text is None or not quantity_text.strip():
        return None
    if (bracketed := _stand_in_amount(quantity_text, unit)) is not None:
        return bracketed
    if sum_parts and _unsummed(quantity_text, unit):
        raise QuantityTextError(
            f'{quantity_text!r} holds more than one amount, and only two units of one measure add up, the larger first '
            '("1 lb 2 oz"): type one amount and put the rest in the note, or in brackets if it is the same amount again'
        )
    try:
        if sum_parts and range_low_end(quantity_text) is None:
            if (compound := compound_amount(quantity_text, unit)) is not None:
                if unit is not None and unit.strip() and _table_unit(unit) is None:
                    raise QuantityTextError(f'{quantity_text!r} is a weight or a volume, but the unit is {unit}')
                return compound.quantity
        match = _RANGE.match(quantity_text)
        if match is not None:
            lows, highs = _readings(match.group(1)), _readings(match.group(2))
            number, end = match.group(2), match.end(2)
            if not allow_range:
                raise QuantityTextError(
                    f'{quantity_text!r} is a range; a sub-recipe line takes a single amount or multiple, not a range'
                )
            readings = highs
            if len(highs) == 1 and all(low > highs[0] for low in lows):
                raise QuantityTextError(
                    f'the range {quantity_text!r} has its low end {_or(lows)} above its high end {highs[0]:g}'
                )
        elif range_low_end(quantity_text) is not None:
            return None  # looks like a range but can't be read: free text
        elif (leading := _LEADING_NUMBER.match(quantity_text)) is not None:
            readings = _readings(leading.group(1))
            number, end = leading.group(1), leading.end(1)
        else:
            return None
    except QuantityTextError:
        raise
    except _TooLarge:
        raise QuantityTextError(_too_large(quantity_text)) from None
    except (ValueError, ArithmeticError):
        return None  # "1/0": no number
    if len(readings) != 1:  # never empty: see _parse_number
        # "1,000.5": the separator must be a thousands one, but the number is still written two ways.
        if (decimals := re.match(r'[.,](\d+)', quantity_text[end:])) is not None:
            plain = re.sub(r'[.,\s]', '', number)
            raise QuantityTextError(
                f'{quantity_text!r} has a thousands separator: write the number without it, as {plain}.{decimals[1]}'
            )
        thousands, decimal = readings
        raise QuantityTextError(
            f'{quantity_text!r} reads {_or(readings)}: '
            f'write {plain_number(thousands)}, or {_unambiguous(decimal)} for the decimal'
        )
    if readings[0] <= 0:
        raise QuantityTextError(_not_positive(quantity_text, readings))
    return readings[0]


def amount_in_brackets(quantity_text: str | None, quantity: float | None, unit: str | None) -> bool:
    """Whether the quantity is its text's bracketed amount in `unit`, where the leading number says other."""
    if quantity is None or not quantity_text:
        return False
    try:
        in_unit = quantity_from_text(quantity_text, unit=unit)
        alone = quantity_from_text(quantity_text)
    except QuantityTextError:
        return False
    # Only text that gives the quantity in the line's unit backs it: a stale number beside edited text is no measure.
    return (
        in_unit is not None
        and math.isclose(in_unit, quantity, rel_tol=1e-6)
        and (alone is None or not math.isclose(alone, quantity, rel_tol=1e-6))
    )


def form_amount_text(quantity_text: str | None, quantity: float | None, unit: str | None) -> str | None:
    """An imported amount's text as the review form shows and saves it (`reviewFromImport` in web/): the plain number
    when the quantity is the bracketed amount ("1/2 tsp (3g)" kept as 3 g is "3"), if six digits write it exactly."""
    if (
        quantity is None
        or not amount_in_brackets(quantity_text, quantity, unit)
        or float(f'{quantity:.6g}') != quantity
    ):
        return quantity_text
    return plain_number(quantity)


def _too_large(quantity_text: str) -> str:
    return f'{quantity_text!r} is too large a number'


def _not_positive(quantity_text: str, readings: tuple[float, ...]) -> str:
    return f'{quantity_text!r} reads {_or(readings)}: a quantity must be above zero'


def _matching(readings: tuple[float, ...], quantity: float | None) -> float | None:
    """The reading that equals the quantity, within float tolerance; None if none does."""
    if quantity is None:
        return None
    return next((r for r in readings if math.isclose(r, quantity, rel_tol=_TEXT_TOLERANCE)), None)


def plain_number(value: float) -> str:
    """A number in plain notation, every digit that round-trips and no trailing zeros: '1125', '1.5'."""
    text = format(Decimal(repr(value)), 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def _unambiguous(value: float) -> str:
    """A decimal no reader takes for a thousands separator: three decimals get a fourth ('1.125' -> '1.1250')."""
    text = plain_number(value)
    return f'{text}0' if len(text.partition('.')[2]) == 3 and abs(value) >= 1 else text


def _or(readings: tuple[float, ...]) -> str:
    return ' or '.join(f'{r:g}' for r in readings)
