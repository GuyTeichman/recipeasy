"""Temperatures of a method step in the chosen units (#455): "Bake at 350°F" read as "Bake at 175°C".

Display only. A wrong temperature is worse than an unconverted one (rule 7), so a number is converted only when the
text plainly says it is a temperature and in which scale. Everything else stays as written:

- a number with no scale ("175 degrees"), a gas mark, and "2 c", which is cups (see `_is_scale`);
- a temperature the text also gives in the other scale ("350°F (175°C)", "180C (160C fan)/350F"): the cook reads the
  source's own number;
- a difference ("10 °C lower", "by 25°F"), which converts by another rule than a temperature;
- a temperature beside a number that may be one too, in a scale the text does not say ("180/350°F", "180°C (fan
  160)", "350°F, then lower to 325"), since converting only half of it would mix the two.

The text is untrusted and unbounded: each number is read with patterns that look at a bounded stretch around it.
"""

import math
import re
from dataclasses import dataclass
from itertools import takewhile
from typing import Literal

from recipeasy.domain.display import DisplayPreference

__all__ = ['SCALE', 'Scale', 'convert_text', 'scale_of', 'shown_temperature', 'temperature_scale']

Scale = Literal['C', 'F']

_DEGREE = '[°º˚]'
SCALE = (
    rf'{_DEGREE}\s*(?P<degree>[CF])\b'
    r'|(?P<symbol>[\u2103\u2109])'
    r'|\bdeg(?:ree)?s?\.?\s*(?P<word>[CF])\b'
    r'|\b(?P<name>fahrenheit|celsius|centigrade)\b'
)
"""A temperature scale as written, in any case, for a pattern of its own (with a group `bare` for a letter alone)."""
_NAMES: dict[str, Scale] = {'\u2103': 'C', '\u2109': 'F', 'fahrenheit': 'F', 'celsius': 'C', 'centigrade': 'C'}


def scale_of(match: re.Match[str]) -> Scale | None:
    """The scale a match of `SCALE` (or of a `bare` letter beside it) names; None if it names none."""
    letter = match['degree'] or match['word'] or match['bare']
    if letter:
        return 'C' if letter in 'Cc' else 'F'
    named = match['symbol'] or match['name']
    return _NAMES[named.lower()] if named else None


def temperature_scale(units: DisplayPreference) -> Scale | None:
    """The scale temperatures are shown in under `units`; None leaves them as entered."""
    if units is DisplayPreference.AS_ENTERED:
        return None
    return 'F' if units is DisplayPreference.IMPERIAL else 'C'


_OVEN_FROM_C = 120
"""From here up a temperature is an oven's or a fryer's, shown to the nearest 5 as a dial has it; below, and for sugar
and chocolate, a whole degree matters."""
_PRECISE = re.compile(r'(?i)\b(?:sugar|syrup|caramel|toffee|cand(?:y|ies)|thermometer|temper(?:ed|ing)?|chocolate)\b')
_OVEN = re.compile(r'(?i)\b(?:ovens?|bak(?:e|ed|ing)|roast(?:ed|ing)?|preheat(?:ed)?|broil|grill|fan)\b')
_SAME_C = 8
"""How far apart, in °C, two numbers of a step may be and still be one temperature in both scales: 350 °F is printed
as 175 or 180 °C, 325 °F as 160, 165 or 170."""
_LOWEST_C, _HIGHEST_C = -80, 550

_DEGREE_WORD = rf'(?:{_DEGREE}|deg(?:ree)?s?\b\.?|degrés?\b|מעלות)'
_NUMBER = re.compile(
    r'(?i)(?P<number>[0-9]+(?:[.,][0-9]+)*)'
    rf'(?:\s{{0,3}}(?P<lead>{_DEGREE_WORD}\s{{0,3}})??(?:{SCALE}|(?P<bare>[CF])\b))?'
)
_READABLE = re.compile(r'[0-9]{1,3}(?:[.,][0-9]{1,2})?')  # not "1,000", which may be a thousand or one

_DASH = r'[-\u2010\u2011–—\u2212]'
_LONGEST_GAP = 40
# Between the two ends of a range that names its scale once: "170-180°C", "170 to 180°C", "170 עד 180°C".
_RANGE = re.compile(rf'(?i)\s*(?:{_DASH}|to|through|or|à|ou|bis|עד|או|ל-?)\s*')
_AND = re.compile(r'(?i)\s*(?:and|et|ו-?)\s*')
_BETWEEN = re.compile(r'(?i)(?:\bbetween|\bentre|בין)\s+$')
# A number tied to the temperature by nothing more than this may be one too: "170, 180°C", "170 auf 180 °C".
_TIE = re.compile(rf'\s*(?:[/,&+×~]|{_DASH}|(?P<word>[^\W\d_]{{1,3}})-?)?\s*')
_NO_TIE = frozenset('min mn hr hrs h sec s g gr kg mg ml cl dl l cm mm m oz lb lbs tsp c in at for g on'.split())
# What stands between two readings of one oven: "180°C (160°C fan)/gas 4/350°F".
_GLUE = re.compile(
    rf'(?i)(?:[\s()\[\]/,;=≈~|]|{_DASH}|gas(?:\s+mark)?\s*[0-9½¼¾]+|\b(?:gas|mark|or|about|approx|around|fan|forced|'
    r'assisted|ovens?|conventional|convection|static|electric|to|and|is|à|ou|et|או|עד)\b\.?)*'
)
_GAS = re.compile(r'(?i)\bgas(?:\s{1,3}mark)?\s{0,3}$')
_MINUS_WORD = re.compile(r'(?i)\b(?:minus|moins|negative|מינוס)\s{1,3}$')
_UNIT_AFTER = re.compile(
    r'(?i)\s{0,3}-?(?:min|hour|hr|h\b|sec|s\b|days?\b|g\b|gr\b|grams?|kg|mg|ml|cl|dl|l\b|cm|mm|in\b|inch|oz|lbs?\b|'
    r'pound|cups?\b|tsp|tbsp|tea|table|times|pieces?|portions?|servings?|heures?|דק|שע|גר|מ"?ל|[%"″×x])'
)

# A difference, by the words before it ("lower the oven by about 10 °C", "+5 °C") or after it ("10 °C lower").
_HEDGE = r'(?:(?:about|around|approximately|roughly|another|a|further|up|to|at|least|most|some|only|just)\s+){0,3}'
_DIFFERENCE_BEFORE = re.compile(
    rf'(?i)(?:[+±~]\s?|\b(?:by|within|every|each|another|extra|additional|further|plus|um)\s+{_HEDGE}'
    r'|\b(?:lower|reduc|decreas|increas|rais|drop|turn|cut|bump)\w{0,3}\s+'
    r'(?:(?:the|your|it|its|oven|heat|temperature|temp|thermostat|dial|up|down|about|around|another|a|further)\s+){0,6}'
    r'|(?:baiss|rédui|dimin|augment|mont)\w{0,8}\s+(?:\w{1,20}\s+){0,5}de\s+)$'
)
_APPROXIMATELY = re.compile(r'(?:^|[^\w+±])~\s?$')
_DIFFERENCE_AFTER = re.compile(
    r'(?i)\s{0,3}(?:or\s+(?:so|more)\s+)?(?:/\s?(?:min|h)|too\s|per\s|at a time|either way|apart|'
    r'(?:lower|higher|less|more|hotter|cooler|warmer|colder|off|difference|drops?|rise|increments?|intervals?)\b'
    r'|de\s+(?:plus|moins)\b|פחות|יותר|נמוך|גבוה)'
)
_NEAR_AFTER = re.compile(r'(?i)\s{0,3}(?:above|below|under|over|short|shy|either side)\b')
_HEBREW_BY = re.compile(rf'(?<![\w])ב{_DASH}?$')  # "ב-10°C": by 10, or at 10
_SMALL_C, _SMALL_F = 30, 55

# A bare number that reads as a temperature elsewhere in the step: "then lower to 325", "lower it to 160 degrees".
_LOOSE_BEFORE = re.compile(r'(?i)\b(?:to|at|then)\s+(?:about\s+)?$')
_LETTER_BEFORE = re.compile(r'(?i)(?<!up )\b(?:to|at|between|below|above|reach(?:es)?|until)\s+(?:about\s+)?$')
_LOOSE_AFTER = re.compile(r'(?i)\s{0,3}(?:$|[.,;:)]|(?:for|until|and|then|fan|on|once|when)\b)')
_DEGREES_AFTER = re.compile(rf'(?i)\s{{0,3}}{_DEGREE_WORD}')
_TURNS = re.compile(r'(?i)\b(?:rotat|turn|spin|flip|twist)\w{0,3}\b[^.;]{0,30}$')


@dataclass(frozen=True)
class _Number:
    """A number of the text, with the scale written after it, if any."""

    start: int  # of the number, its minus sign or word included
    digits: int  # where the digits start
    digits_end: int
    end: int  # after the scale
    value: float | None  # None when it cannot be read one way
    scale: Scale | None
    gas: bool
    match: re.Match[str]


@dataclass(frozen=True)
class _Temperature:
    """A temperature of the text, or a range or list of them ("170-180°C"), its scale named by the last at least."""

    numbers: tuple[_Number, ...]
    scale: Scale
    unsure: bool  # unreadable, or beside a bare number that may be a temperature of the same oven

    @property
    def values(self) -> list[float]:
        return [number.value for number in self.numbers if number.value is not None]


def convert_text(text: str, scale: Scale | None) -> str:
    """`text` with its temperatures in `scale`; None, or a text with nothing surely convertible, gives it as written."""
    if scale is None:
        return text
    temperatures, alone = _temperatures(text)
    if not alone:
        return text
    precise = _is_precise(text)
    parts: list[str] = []
    done = 0
    for found in _convertible(text, temperatures, scale):
        shown = _rounded(found.values, found.scale, precise)
        if shown is None:
            continue
        for number, value in zip(found.numbers, shown, strict=True):
            sign = '' if value >= 0 else text[number.start : number.digits] or '\u2212'
            named = text[number.digits_end : number.end] if number.scale is None else _rescaled(number, scale)
            parts += [text[done : number.start], sign, str(abs(value)), named]
            done = number.end
    return ''.join([*parts, text[done:]])


def shown_temperature(
    value: float | None, unit: Scale | None, text: str, scale: Scale | None
) -> tuple[float | None, Scale | None]:
    """A step's temperature field in `scale`, rounded as `convert_text` rounds; `text` is the step's.

    Where the text gives the same temperature in `scale` itself ("350°F (180°C)"), that number is the one shown, so
    the field never says 175 °C beside it.
    """
    if value is None or unit is None or scale is None or unit == scale:
        return value, unit
    here = _celsius(value, unit)
    given = [
        other
        for found in _temperatures(text)[0]
        if found.scale == scale and not _is_difference(text, found)
        for other in found.values
    ]
    nearest = min(given, key=lambda other: abs(_celsius(other, scale) - here), default=None)
    if nearest is not None and abs(_celsius(nearest, scale) - here) <= _SAME_C:
        return nearest, scale
    shown = _rounded([value], unit, _is_precise(text))
    return (value, unit) if shown is None else (shown[0], scale)


def _celsius(value: float, scale: Scale) -> float:
    return value if scale == 'C' else (value - 32) / 1.8


def _is_precise(text: str) -> bool:
    """Whether a step is about sugar or chocolate, and not an oven, where 5 degrees are a different sweet."""
    return _PRECISE.search(text) is not None and _OVEN.search(text) is None


def _rounded(values: list[float], scale: Scale, precise: bool) -> list[int] | None:
    """The values of one temperature or range in the other scale, all rounded alike, so a range keeps its order.

    None when they are no kitchen's, or two ends would read the same.
    """
    celsius = [_celsius(value, scale) for value in values]
    if not all(_LOWEST_C <= value <= _HIGHEST_C for value in celsius):
        return None
    exact = celsius if scale == 'F' else [value * 1.8 + 32 for value in values]
    for step in (1,) if precise or min(celsius) < _OVEN_FROM_C else (5, 1):
        shown = [step * math.floor(value / step + 0.5) for value in exact]
        if len(set(shown)) == len(set(values)):
            return shown
    return None


def _rescaled(number: _Number, scale: Scale) -> str:
    """What followed the number, naming `scale` the way the text named its own: "°F", " degrees Celsius"."""
    match = number.match
    group = next(name for name in ('degree', 'symbol', 'word', 'name', 'bare') if match[name])
    before = match.string[number.digits_end : match.start(group)]
    if group == 'symbol':
        return before + ('\u2103' if scale == 'C' else '\u2109')
    if group == 'name':
        return before + ('Celsius' if scale == 'C' else 'Fahrenheit')
    # A letter alone gets its degree sign: "104 f" as "40 c" would read as cups.
    return before + ('°' if group == 'bare' and not match['lead'] else '') + scale


def _numbers(text: str) -> list[_Number]:
    """Every number of the text, in order."""
    found: list[_Number] = []
    for match in _NUMBER.finditer(text):
        digits, digits_end = match.span('number')
        previous_end = found[-1].end if found else 0
        start = _signed_start(text, digits, previous_end if found else None)
        before = text[start - 1] if start > 0 else ' '
        readable = (
            _READABLE.fullmatch(match['number']) is not None
            and before not in '.,'
            and not (before.isascii() and before.isalnum())
        )
        value = float(match['number'].replace(',', '.')) if readable else None
        if value is not None and start < digits:
            value = -value
        scale = scale_of(match)
        if match['bare'] and not match['lead'] and not _is_scale(text, start, match):
            scale = None
        gas = _GAS.search(text, max(0, start - 15), start) is not None
        if not gas and found and found[-1].gas and scale is None:
            gas = _RANGE.fullmatch(text, previous_end, start) is not None  # "gas mark 3-4"
        found.append(
            _Number(start, digits, digits_end, digits_end if scale is None else match.end(), value, scale, gas, match)
        )
    return found


def _is_scale(text: str, start: int, match: re.Match[str]) -> bool:
    """Whether a letter alone after a number is a scale: "2 c", or "10C flour", is cups.

    Three digits are an oven's. Two are a temperature with a capital F, which no measure has, with a minus sign, or
    with a capital C where one is due and nothing is measured: "cook to 60C, then ..."."""
    digits = match['number']
    if not digits.isdigit() or not 2 <= len(digits) <= 3:
        return False
    if len(digits) == 3 or match['bare'] == 'F' or start < match.start('number'):
        return True
    return (
        match['bare'] == 'C'
        and _LETTER_BEFORE.search(text[max(0, start - 20) : start]) is not None
        and _LOOSE_AFTER.match(text, match.end()) is not None
    )


def _signed_start(text: str, digits: int, previous_end: int | None) -> int:
    """Where the number starting at `digits` starts with its minus: a dash after a number or a letter is none."""
    if digits > 0 and text[digits - 1] in '-–\u2212':
        dash = digits - 1
        if previous_end is not None and digits - previous_end <= _LONGEST_GAP and not text[previous_end:dash].strip():
            return digits  # "170 -180°C"
        if dash == 0 or text[dash - 1].isspace() or text[dash - 1] in '(["\'/:-–—':
            return dash
        return digits
    word = _MINUS_WORD.search(text, max(0, digits - 15), digits)
    return digits if word is None else word.start()


def _temperatures(text: str) -> tuple[list[_Temperature], bool]:
    """The temperatures of a text whose scale it names, in order, and whether they can be converted alone: not when a
    bare number elsewhere in it reads as one too ("then lower to 325")."""
    numbers = _numbers(text)
    spans: list[list[int]] = []  # the first and last number of each
    for index, number in enumerate(numbers):
        if number.scale is None:
            continue
        if index == 0 or not _is_range(text, numbers[index - 1], number):
            spans.append([index, index])
        elif numbers[index - 1].scale is None:
            spans.append([index - 1, index])
        else:
            spans[-1][1] = index
    if not spans:
        return [], False
    used = {index for first, last in spans for index in range(first, last + 1)}
    found: list[_Temperature] = []
    for first, last in spans:
        own = tuple(numbers[first : last + 1])
        before = numbers[first - 1] if first > 0 and first - 1 not in used else None
        after = numbers[last + 1] if last + 1 < len(numbers) and last + 1 not in used else None
        unsure = any(number.value is None for number in own) or _is_tied(text, before, own, after)
        scale = own[-1].scale
        assert scale is not None  # what makes it a temperature
        found.append(_Temperature(own, scale, unsure))
    return found, not any(index not in used and _is_loose(text, number) for index, number in enumerate(numbers))


def _gap(text: str, before: _Number, after: _Number) -> str | None:
    """The text between two numbers, a degree sign with no scale left out; None when long."""
    if after.start - before.end > _LONGEST_GAP:
        return None
    gap = text[before.end : after.start]
    degrees = _DEGREES_AFTER.match(gap) if before.scale is None else None
    return gap if degrees is None else gap[degrees.end() :]


def _is_range(text: str, low: _Number, high: _Number) -> bool:
    """Whether two numbers beside each other are the ends of one range, in the scale of the second."""
    gap = _gap(text, low, high)
    if gap is None or low.gas or low.value is None or high.value is None or high.scale is None:
        return False
    if low.scale is not None:
        return low.scale == high.scale and _RANGE.fullmatch(gap) is not None
    if _RANGE.fullmatch(gap) is None and not (
        _AND.fullmatch(gap) and _BETWEEN.search(text, max(0, low.start - 15), low.start)
    ):
        return False
    if low.value < 30 and high.value >= 100:
        return False  # "20 to 180°C": twenty of something else
    if low.value < 0 and high.value < 0:
        return True  # -20 °F and -20 °C are too near to tell apart, and nobody gives a freezer in both
    other: Scale = 'F' if high.scale == 'C' else 'C'
    return abs(_celsius(low.value, other) - _celsius(high.value, high.scale)) > 2 * _SAME_C  # not "180 or 350°F"


def _is_tied(text: str, before: _Number | None, own: tuple[_Number, ...], after: _Number | None) -> bool:
    """Whether a bare number `before` or `after` stands so close that it may be a temperature of the same oven."""
    if before is not None and not before.gas:
        gap = _gap(text, before, own[0])
        if gap is not None:
            tie = _TIE.fullmatch(gap)
            if tie is not None and (tie['word'] or '').lower() not in _NO_TIE:
                return True
            if _alike(before, own[0]) and _GLUE.fullmatch(gap):
                return True
    if after is None or after.gas or not _alike(after, own[-1]):
        return False
    gap = _gap(text, own[-1], after)
    return gap is not None and _GLUE.fullmatch(gap) is not None and _UNIT_AFTER.match(text, after.end) is None


def _alike(bare: _Number, other: _Number) -> bool:
    """Whether a bare number is of the size of a temperature, in either scale: "350°F, 180" but not "350°F, 20"."""
    if bare.value is None or other.value is None:
        return True
    size = abs(other.value)
    return size < 10 or 0.4 * size <= abs(bare.value) <= 2.5 * size


def _is_loose(text: str, number: _Number) -> bool:
    """Whether a number with no scale reads as an oven's temperature on its own: "then lower to 325"."""
    if number.gas or number.value is None:
        return False
    if number.match['bare'] == 'C' and number.value >= 10:
        return True  # "warm to 40C with ..."; not surely a temperature, nor surely cups
    if not 90 <= number.value <= 550:
        return False
    if _DEGREES_AFTER.match(text, number.end):
        return _TURNS.search(text[max(0, number.start - 50) : number.start]) is None
    return (
        _LOOSE_BEFORE.search(text[max(0, number.start - 20) : number.start]) is not None
        and _LOOSE_AFTER.match(text, number.end) is not None
    )


def _is_difference(text: str, found: _Temperature) -> bool:
    """Whether it says how much hotter or colder, not how hot."""
    start, end = found.numbers[0].start, found.numbers[-1].end
    before = text[max(0, start - 80) : start]
    if _DIFFERENCE_BEFORE.search(before) and not _APPROXIMATELY.search(before):
        return True
    if _DIFFERENCE_AFTER.match(text, end):
        return True
    small = all(abs(value) <= (_SMALL_C if found.scale == 'C' else _SMALL_F) for value in found.values)
    return small and (_NEAR_AFTER.match(text, end) is not None or _HEBREW_BY.search(before) is not None)


def _convertible(text: str, temperatures: list[_Temperature], scale: Scale) -> list[_Temperature]:
    """Those to show in `scale`: the ones in the other scale that the text does not itself give in `scale`."""
    # Side by side they are one oven read several ways: with both scales among them, all stay as written.
    clusters: list[list[_Temperature]] = []
    for found in temperatures:
        gap = _gap(text, clusters[-1][-1].numbers[-1], found.numbers[0]) if clusters else None
        if gap is not None and _GLUE.fullmatch(gap):
            clusters[-1].append(found)
        else:
            clusters.append([found])
    convertible: list[_Temperature] = []
    given: set[int] = set()  # in whole °C
    for cluster in clusters:
        # What follows a difference is that difference again: "by 20 °C (25 °C for a fan oven)".
        own = list(takewhile(lambda found: not _is_difference(text, found), cluster))
        given.update(round(_celsius(value, scale)) for found in own if found.scale == scale for value in found.values)
        if all(found.scale != scale and not found.unsure for found in cluster):
            convertible += own
    return [found for found in convertible if not all(_is_given(value, found.scale, given) for value in found.values)]


def _is_given(value: float, scale: Scale, given: set[int]) -> bool:
    """Whether one of the temperatures `given`, in whole °C, is this one."""
    here = round(_celsius(value, scale))
    return any(here + off in given for off in range(-_SAME_C, _SAME_C + 1))
