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
quantity, as for any text, or when a bracketed amount in the line's unit (compared through the unit
table's aliases) does. When it is the bracketed amount that was stored, the leading amount is in
another unit, so a range there ("1-2 sticks (226 g)") has no low end in the line's unit and the text
is read as no range.

A number is read only when it is unambiguous. A decimal comma is read ("1,5" is 1.5), but a comma
or point followed by exactly three digits after a non-zero whole part ("1,000", "1.000") may be a
thousands separator or a decimal, depending on where the recipe came from, and is never guessed:
it has two readings (1000 and 1), and only the line's quantity can pick one.
"""

import math
import re
import unicodedata

from recipeasy.domain.units import UnitError, get_unit

__all__ = ['quantity_text_problem', 'range_low_end', 'scaled_low_end', 'typed_range_low_end']

# The number forms are a US hyphenated mixed number ("1-1/2", one and a half), mixed ("1 1/2"),
# slash ("1/2"), decimal (point or comma) with an optional vulgar fraction ("1\u00bd", "1,5"), or a
# lone vulgar fraction ("\u00bd"). The slash may be the Unicode fraction slash ("1\u20442"). The
# group is atomic, so "1-1/2" is never backtracked into the range 1 to 1/2.
_FRACTIONS = '\u00bc\u00bd\u00be\u2150-\u215e'
_SLASH = '[/\u2044]'
_MIXED_HYPHEN = rf'\d+-\d+{_SLASH}\d+'
_NUMBER = rf'(?>{_MIXED_HYPHEN}|\d+\s+\d+{_SLASH}\d+|\d+{_SLASH}\d+|\d+(?:[.,]\d+)?\s*[{_FRACTIONS}]?|[{_FRACTIONS}])'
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
_MIXED_HYPHEN_RE = re.compile(_MIXED_HYPHEN)
# A bracketed amount with a unit word: "(113 g)", "(113g)", "(4 fl. oz)". The unit is checked against
# the unit table separately, so anything up to the closing bracket is taken as its name.
_ALTERNATIVE = re.compile(rf'\(\s*({_NUMBER})\s*([^\W\d_][^()\d]*?)\s*\)')


def _readings(text: str) -> tuple[float, ...]:
    """Every value one _NUMBER match may mean: one, or two for a possible thousands separator.

    "2", "1.5", "1,5", "1/2", "1 1/2", "1-1/2", "\u00bd", "1\u00bd" have one; "1,000" has 1000 and 1.
    Raises ValueError or ZeroDivisionError for text that is no number ("1/0").
    """
    text = ' '.join(text.split())  # every Unicode space (no-break, tab) as one plain space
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
    if len(readings) > 1:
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
        except (ValueError, ZeroDivisionError):
            return math.nan
    return math.nan if _RANGE_LIKE.search(_MIXED_HYPHEN_RE.sub(' ', quantity_text)) else None


def typed_range_low_end(quantity_text: str | None, quantity: float | None, unit: str | None) -> float | None:
    """`range_low_end` of a line's typed text, for the line's typed `quantity` and `unit`.

    None also when the stored amount is the text's bracketed one ("1-2 sticks (226 g)" stored as
    226 g): the leading range is then in another unit, so it has no low end in this one.
    """
    if quantity_text is not None and _reads_alternative(quantity_text, quantity, unit):
        return None
    return range_low_end(quantity_text)


def scaled_low_end(quantity_text: str | None, quantity: float, scaled_by: float, *, unit: str | None) -> float | None:
    """A line's current low end, in its unit: the typed one times `scaled_by`.

    `quantity` is the line's current (high-end) quantity and `unit` its unit. None if the text is not
    a range (or the range is not in the line's unit, see `typed_range_low_end`); NaN if the range
    cannot be read or its low end is above `quantity` ("3-2"), which no one means.
    """
    # The typed quantity is the current one before scaling, up to float error far inside the tolerance.
    low = typed_range_low_end(quantity_text, quantity / scaled_by, unit)
    if low is None or math.isnan(low):
        return low
    low *= scaled_by
    # Equal ends can differ by float error after repeated scaling; only a real excess is unreadable.
    if low > quantity and not math.isclose(low, quantity):
        return math.nan
    return low


# Typed text and quantity agree within this relative distance: a client may send 1/3 as 0.333333333.
_TEXT_TOLERANCE = 1e-6


def quantity_text_problem(quantity_text: str | None, quantity: float | None, unit: str | None = None) -> str | None:
    """Why the typed text disagrees with the line's quantity, or None when it agrees or can't be read.

    Display and scaling read a range's low end from the typed text, so text left stale by an edit
    to the quantity would show wrong amounts. A readable range must end at the quantity and not
    start above it; text starting with a readable number must give the quantity. A possible
    thousands separator ("1,000") must give the quantity in one of its two readings. Text that can't
    be read ("a pinch", "2 to about 3", "1/0") is accepted as is: only a reading that disagrees is a
    problem. A bracketed amount in the line's `unit` that gives the quantity also agrees ("1 stick
    (113 g)" as 113 g); a bare count (`unit` None) has no unit for one to be in.
    """
    if quantity_text is None:
        return None
    if _reads_alternative(quantity_text, quantity, unit):
        return None
    try:
        match = _RANGE.match(quantity_text)
        if match is not None:
            lows, highs = _readings(match.group(1)), _readings(match.group(2))
            high = _matching(highs, quantity)
            if high is None:
                return f'the range {quantity_text!r} has high end {_or(highs)}, but {_the_quantity(quantity)}'
            if all(low > high for low in lows):
                return f'the range {quantity_text!r} has its low end {_or(lows)} above its high end {high:g}'
            return None
        if range_low_end(quantity_text) is not None:
            return None  # looks like a range but can't be read: free text
        match = _LEADING_NUMBER.match(quantity_text)
        if match is None:
            return None
        readings = _readings(match.group(1))
    except (ValueError, ZeroDivisionError):
        return None  # "1/0": no number
    if _matching(readings, quantity) is None:
        return f'{quantity_text!r} reads {_or(readings)}, but {_the_quantity(quantity)}'
    return None


def _the_quantity(quantity: float | None) -> str:
    return 'the quantity is missing' if quantity is None else f'the quantity is {quantity}'


def _leading_matches(quantity_text: str, quantity: float | None) -> bool:
    """Whether the text's leading amount (a range's high end) gives the quantity."""
    try:
        match = _RANGE.match(quantity_text)
        if match is not None:
            return _matching(_readings(match.group(2)), quantity) is not None
        match = _LEADING_NUMBER.match(quantity_text)
        return match is not None and _matching(_readings(match.group(1)), quantity) is not None
    except (ValueError, ZeroDivisionError):
        return False


def _alternative_matches(quantity_text: str, quantity: float | None, unit: str | None) -> bool:
    """Whether a bracketed amount in the text ("(113 g)") is the quantity in the line's unit."""
    if quantity is None or unit is None or not unit.strip():
        return False
    try:
        line_unit = get_unit(unit)
    except UnitError:
        return False  # free text ("cans") has no aliases to compare through
    for match in _ALTERNATIVE.finditer(quantity_text):
        try:
            if get_unit(match.group(2)) != line_unit:
                continue
            readings = _readings(match.group(1))
        except (UnitError, ValueError, ZeroDivisionError):
            continue
        if _matching(readings, quantity) is not None:
            return True
    return False


def _reads_alternative(quantity_text: str, quantity: float | None, unit: str | None) -> bool:
    """Whether the stored amount is the text's bracketed one, rather than its leading one."""
    return not _leading_matches(quantity_text, quantity) and _alternative_matches(quantity_text, quantity, unit)


def _matching(readings: tuple[float, ...], quantity: float | None) -> float | None:
    """The reading that equals the quantity, within float tolerance; None if none does."""
    if quantity is None:
        return None
    return next((r for r in readings if math.isclose(r, quantity, rel_tol=_TEXT_TOLERANCE)), None)


def _or(readings: tuple[float, ...]) -> str:
    return ' or '.join(f'{r:g}' for r in readings)
