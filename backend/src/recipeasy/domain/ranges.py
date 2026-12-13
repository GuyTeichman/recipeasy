"""Reading a typed range ("1-2", "1 to 2", "1½–3 large") out of a line's quantity text.

Shared by scaling (to flag a range it cannot read, or a counted range whose scaled low end is not
whole) and display (to show both ends of a scaled range). A line's ``quantity`` holds a range's
high end; the low end exists only in the typed text, so this is the one place it is read from.

Precondition: ``quantity_text`` is the typed form of the line's ``quantity`` and ``unit``, so a
number read from it is in the line's unit. Text naming another unit ("1/2-1 kg" on a line in g) is
not detected here; saving a line (#17) is where the two are made to agree, with
``quantity_text_problem``.

A number is read only when it is unambiguous. A decimal comma is read ("1,5" is 1.5), but a comma
or point followed by exactly three digits after a non-zero whole part ("1,000", "1.000") may be a
thousands separator or a decimal, depending on where the recipe came from, and is never guessed.
"""

import math
import re
import unicodedata

__all__ = ['quantity_text_problem', 'range_low_end', 'scaled_low_end']

# The number forms are a US hyphenated mixed number ("1-1/2", one and a half), mixed ("1 1/2"),
# slash ("1/2"), decimal (point or comma) with an optional vulgar fraction ("1\u00bd", "1,5"), or a
# lone vulgar fraction ("\u00bd"). The slash may be the Unicode fraction slash ("1\u20442"). The
# group is atomic, so "1-1/2" is never backtracked into the range 1 to 1/2.
_FRACTIONS = '\u00bc\u00bd\u00be\u2150-\u215e'
_SLASH = '[/\u2044]'
_MIXED_HYPHEN = rf'\d+-\d+{_SLASH}\d+'
_NUMBER = rf'(?>{_MIXED_HYPHEN}|\d+\s+\d+{_SLASH}\d+|\d+{_SLASH}\d+|\d+(?:[.,]\d+)?\s*[{_FRACTIONS}]?|[{_FRACTIONS}])'
# "1,000" or "1.000": a thousand, or one with three decimals. A zero whole part ("0,125") is clear.
_THOUSANDS_OR_DECIMAL = re.compile(r'[1-9]\d{0,2}[.,]\d{3}')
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


def _parse_number(text: str) -> float:
    """Value of one _NUMBER match: "2", "1.5", "1,5", "1/2", "1 1/2", "1-1/2", "\u00bd", "1\u00bd".

    Raises ValueError for a number that may be read two ways ("1,000").
    """
    text = text.strip()
    if _THOUSANDS_OR_DECIMAL.fullmatch(text.rstrip(_FRACTIONS + ' ')):
        raise ValueError(f'{text!r} may be a thousands separator or a decimal')
    text = text.replace('\u2044', '/').replace(',', '.')
    if '/' in text:
        whole, _, fraction = text.replace('-', ' ').rpartition(' ')
        numerator, denominator = fraction.split('/')
        return (float(whole) if whole else 0.0) + int(numerator) / int(denominator)
    if text[-1] in '0123456789':
        return float(text)
    return (float(text[:-1]) if text[:-1].strip() else 0.0) + unicodedata.numeric(text[-1])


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


def quantity_text_problem(quantity_text: str | None, quantity: float | None) -> str | None:
    """Why the typed text disagrees with the line's quantity, or None when it agrees or can't be read.

    Display and scaling read a range's low end from the typed text, so text left stale by an edit
    to the quantity would show wrong amounts. A readable range must end at the quantity and not
    start above it; text starting with a readable number must give the quantity. Text that can't be
    read with confidence ("a pinch", "1,000", "2 to about 3") is accepted as is: only a confident
    reading that disagrees is a problem.
    """
    if quantity_text is None:
        return None
    try:
        match = _RANGE.match(quantity_text)
        if match is not None:
            low, high = _parse_number(match.group(1)), _parse_number(match.group(2))
            if quantity is None or not math.isclose(high, quantity, rel_tol=_TEXT_TOLERANCE):
                return f'the range {quantity_text!r} has high end {high:g}, but the quantity is {quantity}'
            if low > high:
                return f'the range {quantity_text!r} has its low end {low:g} above its high end {high:g}'
            return None
        if range_low_end(quantity_text) is not None:
            return None  # looks like a range but can't be read: free text
        match = _LEADING_NUMBER.match(quantity_text)
        if match is None:
            return None
        number = _parse_number(match.group(1))
    except (ValueError, ZeroDivisionError):
        return None  # "1,000", "1/0": not read with confidence
    if quantity is None or not math.isclose(number, quantity, rel_tol=_TEXT_TOLERANCE):
        return f'{quantity_text!r} reads {number:g}, but the quantity is {quantity}'
    return None
