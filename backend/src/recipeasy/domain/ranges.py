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
thousands separator or a decimal, depending on where the recipe came from, and is never guessed:
it has two readings (1000 and 1), and only the line's quantity can pick one.
"""

import math
import re
import unicodedata

__all__ = ['QuantityTextError', 'quantity_from_text', 'quantity_text_problem', 'range_low_end', 'scaled_low_end']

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
        except (ValueError, ArithmeticError):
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
    start above it; text starting with a readable number must give the quantity. A possible
    thousands separator ("1,000") must give the quantity in one of its two readings. Text that can't
    be read ("a pinch", "2 to about 3", "1/0") is accepted as is: only a reading that disagrees is a
    problem.
    """
    if quantity_text is None:
        return None
    try:
        match = _RANGE.match(quantity_text)
        if match is not None:
            lows, highs = _readings(match.group(1)), _readings(match.group(2))
            if all(h <= 0 for h in highs):
                return _not_positive(quantity_text, highs)
            high = _matching(highs, quantity)
            if high is None:
                return f'the range {quantity_text!r} has high end {_or(highs)}, but the quantity is {quantity}'
            if all(low > high for low in lows):
                return f'the range {quantity_text!r} has its low end {_or(lows)} above its high end {high:g}'
            return None
        if range_low_end(quantity_text) is not None:
            return None  # looks like a range but can't be read: free text
        match = _LEADING_NUMBER.match(quantity_text)
        if match is None:
            return None
        readings = _readings(match.group(1))
    except _TooLarge:
        return _too_large(quantity_text)
    except (ValueError, ArithmeticError):
        return None  # "1/0": no number
    if all(r <= 0 for r in readings):
        return _not_positive(quantity_text, readings)
    if _matching(readings, quantity) is None:
        return f'{quantity_text!r} reads {_or(readings)}, but the quantity is {quantity}'
    return None


class QuantityTextError(ValueError):
    """Typed quantity text names a number that cannot be stored as it is; the message says why."""


def quantity_from_text(quantity_text: str | None, *, allow_range: bool = True) -> float | None:
    """The quantity a line's typed text gives: its number, or a range's high end; None when it has no number.

    This is how a line saved with text alone gets its quantity, so the two always agree (see
    `quantity_text_problem`, which checks a quantity sent alongside the text). Text that can't be read
    ("a pinch", "2 to about 3", "1/0") has no quantity. Raises QuantityTextError for a number that
    can't be decided ("1,000": a thousand or one), a range whose low end is above its high end, a
    quantity of zero, or a range where `allow_range` is False.
    """
    if quantity_text is None or not quantity_text.strip():
        return None
    try:
        match = _RANGE.match(quantity_text)
        if match is not None:
            lows, highs = _readings(match.group(1)), _readings(match.group(2))
            number, end = match.group(2), match.end(2)
            if not allow_range:
                raise QuantityTextError(f'{quantity_text!r} is a range; a multiple of a recipe must be one number')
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
    if len(readings) > 1:
        # "1,000.5": the separator must be a thousands one, but the number is still written two ways.
        if (decimals := re.match(r'[.,](\d+)', quantity_text[end:])) is not None:
            plain = re.sub(r'[.,\s]', '', number)
            raise QuantityTextError(
                f'{quantity_text!r} has a thousands separator: write the number without it, as {plain}.{decimals[1]}'
            )
        raise QuantityTextError(f'{quantity_text!r} reads {_or(readings)}: write the number without the separator')
    if readings[0] <= 0:
        raise QuantityTextError(_not_positive(quantity_text, readings))
    return readings[0]


def _too_large(quantity_text: str) -> str:
    return f'{quantity_text!r} is too large a number'


def _not_positive(quantity_text: str, readings: tuple[float, ...]) -> str:
    return f'{quantity_text!r} reads {_or(readings)}: a quantity must be above zero'


def _matching(readings: tuple[float, ...], quantity: float | None) -> float | None:
    """The reading that equals the quantity, within float tolerance; None if none does."""
    if quantity is None:
        return None
    return next((r for r in readings if math.isclose(r, quantity, rel_tol=_TEXT_TOLERANCE)), None)


def _or(readings: tuple[float, ...]) -> str:
    return ' or '.join(f'{r:g}' for r in readings)
