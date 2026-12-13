"""Reading a typed range ("1-2", "1 to 2", "1½–3 large") out of a line's quantity text.

Shared by scaling (to flag a counted range whose scaled low end is not whole) and display (to show
both ends of a scaled range). A line's ``quantity`` holds a range's high end; the low end exists
only in the typed text, so this is the one place it is read from.
"""

import math
import re
import unicodedata

__all__ = ['range_low_end']

# A typed range of counted items: "1-2", "1 to 2", "1\u00bd\u20132", "1 1/2-3 large". The number forms
# are mixed ("1 1/2"), slash ("1/2"), decimal with an optional vulgar fraction ("1\u00bd"), or a lone
# vulgar fraction ("\u00bd"); mixed comes first so "1 1/2" is not read as "1".
_FRACTIONS = '\u00bc\u00bd\u00be\u2150-\u215e'
_NUMBER = rf'(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?\s*[{_FRACTIONS}]?|[{_FRACTIONS}])'
_SEPARATOR = r'(?:[-\u2013\u2014]|\bto\b)'
_RANGE = re.compile(rf'\s*({_NUMBER})\s*{_SEPARATOR}\s*{_NUMBER}')
# Anything with a separator next to a number might be a range, so one that _RANGE cannot read is
# reported as unreadable rather than passed as no range. A hyphen inside a word ("extra-large") is
# not next to a number.
_RANGE_LIKE = re.compile(rf'[\d{_FRACTIONS}]\s*{_SEPARATOR}|{_SEPARATOR}\s*[\d{_FRACTIONS}]')


def _parse_number(text: str) -> float:
    """Value of one _NUMBER match: "2", "1.5", "1/2", "1 1/2", "\u00bd", "1\u00bd"."""
    text = text.strip()
    if '/' in text:
        whole, _, fraction = text.rpartition(' ')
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
    return math.nan if _RANGE_LIKE.search(quantity_text) else None
