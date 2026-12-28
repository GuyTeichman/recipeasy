"""Temperatures of a method step in the chosen units (#455): "Bake at 350°F" read as "Bake at 175°C".

Display only. Leaving a step as written is always acceptable; a wrong or half conversion never is (rule 7). So a step
is converted whole or not at all, and only when every number in it is accounted for:

- each number with a scale is plainly how hot, never how much hotter ("rises 10°F", "minus 25°F"). From 100 °C up no
  kitchen difference goes, so only a word of change stops it; below, the words before it must say so ("to", "at"), and
  one of a difference's size (up to 30 °C) must be of something cool or warm too ("chill to 4°C");
- each number without one is counted ("20 minutes", "200 g"), a gas mark, or too small for an oven. A number left over
  ("180°C, or 160 with a fan"; "45°C, then cool to 27") may be a temperature, and keeps the whole step as written, its
  field too.

A temperature given in both scales ("350°F (180°C)", or a text in °F over a field in °C) is not converted: the cook
reads the source's own number.

The text is untrusted and unbounded: each number is read with patterns that look at a bounded stretch around it.
"""

import math
import re
from dataclasses import dataclass
from typing import Literal

from recipeasy.domain.display import DisplayPreference

__all__ = ['SCALE', 'Scale', 'ShownTemperatures', 'scale_of', 'show_step', 'temperature_scale']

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
"""From here up a temperature said of an oven is shown to the nearest 5, as a dial has it; any other to the degree,
which matters for sugar, chocolate, yeast and meat."""
_OVEN = re.compile(
    r'(?i)(?<!dutch )\bovens?\b(?![\s-]{0,3}(?:proof|safe|gloves?|mitts?|rack|tray|dish))|\b(?:bak(?:e|es|ed)|'
    r'roast\w{0,3}|preheat\w{0,3}|broil\w{0,3}|grill\w{0,3}|fan|gas|four|enfourn\w{0,3}|umluft|\w{0,4}ofen|backen)\b|'
    r'\bbaking\b(?!\s{1,3}(?:sheet|tray|soda|powder|paper|parchment|dish|tin|pan|stone|mat))|תנור|אופים|לאפות|אפייה'
)
_SUGAR = re.compile(
    r'(?i)\b(?:sugar|boil\w{0,3}|syrups?|caramel\w{0,4}|toffee|brittle|fudge|nougat|praline|marshmallows?|cand(?:y|ies)|'
    r'honey|jam|thermometer|temper(?:ed|ing)?|(?:soft|firm|hard)[\s-](?:ball|crack))\b'
)
_SENTENCE_END = re.compile(r'[.;!?\n](?=\s|$)')

_CLOSE_C = 8
"""How far apart, in °C, the two numbers of one oven temperature may be: 350 °F is printed as 175 or 180 °C."""
_SAME_C = 2
"""The same for anything cooler, or for sugar: 165 °F is 74 °C, and never 70."""
_LOWEST_C, _HIGHEST_C = -80, 550

_DEGREE_WORD = rf'(?:{_DEGREE}|deg(?:ree)?s?\b\.?|degrés?\b|מעלות)'
_NUMBER = re.compile(
    r'(?i)(?P<number>[0-9]+(?:[.,][0-9]+)*)'
    rf'(?:\s{{0,3}}(?P<lead>{_DEGREE_WORD}\s{{0,3}})??(?:{SCALE}|(?P<bare>[CF])\b))?'
)
_READABLE = re.compile(r'[0-9]{1,3}(?:[.,][0-9]{1,2})?')  # not "1,000", which may be a thousand or one

_DASH = r'[-\u2010\u2011–—\u2212\u05be]'
_LONGEST_GAP = 40
# Between the two ends of a range that names its scale once: "170-180°C", "170 to 180°C", "170 עד 180°C".
_RANGE = re.compile(rf'(?i)\s*(?:{_DASH}|to|through|or|à|ou|bis|עד|או|ל[-\u05be]?)\s*')
_AND = re.compile(r'(?i)\s*(?:and|et|ו-?)\s*')
_BETWEEN = re.compile(r'(?i)(?:\bbetween|\bentre|בין)\s+$')
# What stands between two readings of one oven: "180°C (160°C fan)/gas 4/350°F".
_GLUE = re.compile(
    rf'(?i)(?:[\s()\[\]/,;=≈~|]|{_DASH}|gas(?:\s+mark)?\s*[0-9½¼¾]+|\b(?:gas|mark|or|about|approx|around|fan|forced|'
    r'assisted|ovens?|conventional|convection|static|electric|to|and|is|à|ou|et|או|עד)\b\.?)*'
)
_GAS = re.compile(r'(?i)\bgas(?:\s{1,3}mark)?\s{0,3}$')
_MINUS_WORD = re.compile(r'(?i)\b(?:minus|moins|negative|מינוס)\s{1,3}$')
_UNIT_AFTER = re.compile(
    r'(?i)\s{0,3}-?(?:min(?:s|utes?|uten)?\b|hours?\b|hrs?\b|h\b|sec(?:s|onds?)?\b|days?\b|g\b|gr\b|grams?\b|kg|mg|ml|cl|dl|l\b|'
    r'litres?\b|liters?\b|cm|mm|inch|oz\b|lbs?\b|pounds?\b|cups?\b|tsp|tbsp|teaspoon|tablespoon|times\b|pieces?\b|'
    r'portions?\b|servings?\b|k?cal\b|watts?\b|heures?\b|stunden?\b|דק|שע|גר|מ"?ל|[%"″×]|x\s{0,3}[0-9])'
)
_TIMES_BEFORE = re.compile(r'[0-9][x×]$')
_RESTATES = re.compile(r'(?i)[(\[/|=≈]|\bor\b')
_FAN = re.compile(r'(?i)\b(?:fan|convection|umluft|heißluft|tournante)\b|טורבו')  # another number than the oven's


_WINDOW = 120
# Words that hedge a number, looked through for what stands before them.
_HEDGE = re.compile(
    r'(?i)(?:\b(?:about|around|approximately|approx\.?|roughly|circa|ca\.?|environ|exactly|just|at\s+least|at\s+most)\s{1,3}'
    r'|[~≈]\s?){1,3}$'
)
# What makes the number after it a level: "to", but not "up to" or "rises to", which may be a change.
_LEVEL = re.compile(
    r'(?i)(?:(?<!up )(?<!close )(?<!rise )(?<!rises )\bto|\b(?:at|below|under|until|reach(?:es|ed)?|between|reads?|'
    r'registers|hits|exceed|à|entre|auf|bei)|\b(?:temp(?:erature)?|chicken|turkey|meat|pork|fish|cent(?:re|er)|middle|core|'
    r'inside|oil|water|milk|it)\s+(?:is|should\s+be)|\binternal\s+temp(?:erature)?(?:\s+of)?)\s{1,3}$|(?<!\w)ל[-\u05be]?$'
)
_FROZEN_WORDS = r'freez|frozen|ice\b|surgel|congel|gefrier'
_COOL_WORDS = (
    rf'{_FROZEN_WORDS}|cool|cold|chill|warm|lukewarm|tepid|heat|bring|fridge|refrigerat|stor|keep|kept|room|prov|proof|'
    r'ferment|dough|thaw|rest\b|water|melt|temper|hold|cellar|ripen|refroid|réfrig|lever\b|kühl|lager'
)
# What a level of a difference's size is said of, and one below freezing.
_COOL = re.compile(rf'(?i)\b(?:{_COOL_WORDS})|קרר|קפיא|תפח|מים')
_FROZEN = re.compile(rf'(?i)\b(?:{_FROZEN_WORDS})|קפיא')
# The same named right before its temperature: "freezer (-18°C)", "warm water (30°C)".
_PLACE = re.compile(
    rf'(?i)\b(?:{_COOL_WORDS})\w{{0,8}}(?:\s+(?:water|milk|place|room|spot|temp(?:erature)?))?\s{{0,3}}[(:]\s?$'
)
# A change, by what stands right before the number ("reduce by 20") or after it ("10 °C lower").
_CHANGE_BEFORE = re.compile(r'(?i)(?:\bby|\bplus|\bminus|\bless|[±+−]|\+/-)\s{0,3}$')
_CHANGE_AFTER = re.compile(
    r'(?i)\s{0,3}(?:or\s+(?:so|more)\s+)?(?:/\s?(?:min|h)|too\s|per\s|a\s+(?:minute|time)|at a time|either\s|apart|'
    r'(?:lower|higher|less|more|hotter|cooler|warmer|colder|hot|early|late|off|of|above|below|short|shy|difference|drops?|'
    r'rise|jump|swing|gap|increments?|intervals?|steps?|weniger|mehr|kühler|kälter|wärmer|heißer|höher|niedriger)\b'
    r'|away\b|(?:under|over|from|beyond)\s+(?:(?:the|your|its)\s+)?'
    r'(?:(?:target|final|desired|ideal|done|doneness|(?:\w+\s)?temperature)\b|\d+\s?°)'
    r'|de\s+(?:plus|moins)\b|פחות|יותר|נמוך|גבוה)'
)
_SMALL_C, _SMALL_F = 30, 55  # the largest usual difference
_HOT_C = 100  # what no difference reaches

# After a letter alone that is a scale, no noun it could measure: "bake at 180c for", but "100 c rice".
_NO_NOUN = re.compile(
    r'(?i)\s{0,3}(?:$|[.,;:()\[\]/]|'
    + _DASH
    + r'|(?:for|until|and|then|fan|ovens?|or|to|in|on|with|while|when|once|if|gas|'
    r'convection|conventional|inside)\b)'
)
_DEGREES_AFTER = re.compile(rf'(?i)\s{{0,3}}{_DEGREE_WORD}')
_TURNS = re.compile(r'(?i)\b(?:rotat|turn|spin|flip|twist)\w{0,3}\b[^.;]{0,30}$')
# Before a bare number, that it is a temperature: "until it reads 70", "the core is 75".
_BARE_LEVEL = re.compile(
    r'(?i)\b(?:(?:to|at|reads?|reach(?:es)?|until|hits|is)|(?:core|internal|cent(?:re|er)|inside)\b[^.;]{0,30})\s{1,3}$'
)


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
    """A temperature of the text, or a range of them ("170-180°C"), its scale named by the last at least."""

    numbers: tuple[_Number, ...]
    scale: Scale
    values: tuple[float, ...]
    celsius: tuple[float, ...]


@dataclass(frozen=True)
class _Reading:
    """What a step's text says of temperatures; `whole` when every number in it is accounted for."""

    temperatures: tuple[_Temperature, ...]
    whole: bool


@dataclass(frozen=True)
class ShownTemperatures:
    """A step's text and its temperature field as shown."""

    text: str
    temperature: float | None
    unit: Scale | None


def show_step(text: str, value: float | None, unit: Scale | None, scale: Scale | None) -> ShownTemperatures:
    """A step's `text` and temperature field (`value` in `unit`) in `scale`; None shows both as written.

    Both are converted, or neither. A temperature the step itself gives in `scale` too, in brackets or in the other of
    text and field, is shown as that number, so a step never says 175 °C and 180 °C of one oven.
    """
    written = ShownTemperatures(text, value, unit)
    if scale is None:
        return written
    field = None if value is None or unit is None else _celsius(value, unit)
    reading = _read(text, field)
    paired, restated = _paired(text, reading.temperatures, scale)
    if field is not None and unit != scale:
        stated = [other for other in restated if _is_same(_celsius(other, scale), field)]
        if stated:
            return ShownTemperatures(text, min(stated, key=lambda other: abs(_celsius(other, scale) - field)), scale)
    if not reading.whole:
        return written

    shown = {} if paired else _converted(text, reading.temperatures, scale)
    if shown is None:
        return written
    temperature: float | None = value
    if value is not None and unit is not None and field is not None:
        twins = [found for found in reading.temperatures if found.scale == unit and value in found.values]
        close = [
            found
            for found in reading.temperatures
            if found.scale != unit and any(abs(other - field) <= _CLOSE_C for other in found.celsius)
        ]
        if close and not twins:
            # The text says it in the other scale: one number for both, if it is plainly one temperature.
            said = {found.values for found in close}
            exact = _SUGAR.search(text) is not None and not _is_oven(*_sentence(text, close[0].numbers[0].start))
            if paired or len(said) > 1 or len(close[0].values) != 1 or not _is_same(close[0].celsius[0], field, exact):
                return written
            if unit == scale:
                shown |= {found.numbers[0].start: value for found in close}
            else:
                return ShownTemperatures(
                    _rewritten(text, reading.temperatures, shown, scale), close[0].values[0], scale
                )
        if unit != scale:
            if any(_is_same(other, field) for found in close for other in found.celsius):
                return written  # the text says it in `scale` too, but not plainly as the same one
            twin = shown.get(twins[0].numbers[twins[0].values.index(value)].start) if twins else None
            alone = _rounded([value], unit, 5 if _is_oven(text) else 1)
            if twin is not None:
                temperature = twin
            elif alone is not None:
                temperature = alone[0]
            else:
                return written
    return ShownTemperatures(
        _rewritten(text, reading.temperatures, shown, scale), temperature, unit if unit is None else scale
    )


def _celsius(value: float, scale: Scale) -> float:
    return value if scale == 'C' else (value - 32) / 1.8


def _is_same(one: float, other: float, exact: bool = False) -> bool:
    """Whether two temperatures in °C may be one, printed in two scales; `exact` for sugar, where 5 degrees matter."""
    return abs(one - other) <= (_CLOSE_C if min(one, other) >= _OVEN_FROM_C and not exact else _SAME_C)


def _paired(text: str, temperatures: tuple[_Temperature, ...], scale: Scale) -> tuple[bool, list[float]]:
    """Whether the text gives a temperature in both scales, and the numbers in `scale` that plainly restate another."""
    paired = False
    restated: list[float] = []
    for before, after in zip(temperatures, temperatures[1:], strict=False):
        if before.scale == after.scale:
            continue
        gap = _gap(text, before.numbers[-1], after.numbers[0])
        if gap is None or _GLUE.fullmatch(gap) is None:
            continue
        paired = True
        end = after.numbers[-1].end
        if _RESTATES.search(gap) and not _FAN.search(gap) and not _FAN.match(text[end : end + 20].lstrip()):
            restated += (before if before.scale == scale else after).values
    if not paired:
        # "Heat the oven to 350°F. That is 180°C.": by their size alone, in whole degrees.
        given = {round(other) for found in temperatures if found.scale == scale for other in found.celsius}
        paired = any(
            here + off in given and _is_same(here, here + off)
            for found in temperatures
            if found.scale != scale
            for here in map(round, found.celsius)
            for off in range(-_CLOSE_C, _CLOSE_C + 1)
        )
    return paired, restated


def _converted(text: str, temperatures: tuple[_Temperature, ...], scale: Scale) -> dict[int, float] | None:
    """What each number in the other scale is in `scale`, by where it starts; None when one cannot be shown."""
    # One temperature said twice reads the same both times.
    ovens: set[tuple[float, ...]] = set()
    if _OVEN.search(text):
        ovens = {found.values for found in temperatures if _is_oven(*_sentence(text, found.numbers[0].start))}
    shown: dict[int, float] = {}
    for found in temperatures:
        if found.scale == scale:
            continue
        values = _rounded(list(found.values), found.scale, 5 if found.values in ovens else 1)
        if values is None:
            return None
        shown |= {number.start: value for number, value in zip(found.numbers, values, strict=True)}
    return shown


def _rewritten(text: str, temperatures: tuple[_Temperature, ...], shown: dict[int, float], scale: Scale) -> str:
    """The text with the numbers in `shown` in place of its own, each naming `scale` as it named its own."""
    parts: list[str] = []
    done = 0
    for number in (number for found in temperatures for number in found.numbers):
        value = shown.get(number.start)
        if value is None:
            continue
        sign = '' if value >= 0 else text[number.start : number.digits] or '\u2212'
        named = text[number.digits_end : number.end] if number.scale is None else _rescaled(number, scale)
        parts += [text[done : number.start], sign, f'{abs(value):g}', named]
        done = number.end
    return ''.join([*parts, text[done:]])


def _sentence(text: str, start: int) -> tuple[str, str]:
    """What stands before and after a place in its sentence, as far as a bounded look goes."""
    before = text[max(0, start - _WINDOW) : start]
    ends = [match.end() for match in _SENTENCE_END.finditer(before)]
    after = text[start : start + _WINDOW]
    end = _SENTENCE_END.search(after)
    return before[ends[-1] if ends else 0 :], after if end is None else after[: end.start()]


def _is_oven(before: str, after: str = '') -> bool:
    """Whether a temperature between the two is an oven's: the nearest word before it, else one after, says so, and not
    sugar."""
    oven, sugar = (max((m.end() for m in words.finditer(before)), default=0) for words in (_OVEN, _SUGAR))
    if oven or sugar:
        return oven > sugar
    return _OVEN.search(after) is not None and _SUGAR.search(after) is None


def _rounded(values: list[float], scale: Scale, coarse: int) -> list[int] | None:
    """The values of one temperature or range in the other scale, all rounded alike, so a range keeps its order.

    None when they are no kitchen's, or two ends would read the same.
    """
    celsius = [_celsius(value, scale) for value in values]
    if not all(_LOWEST_C <= value <= _HIGHEST_C for value in celsius):
        return None
    exact = celsius if scale == 'F' else [value * 1.8 + 32 for value in values]
    for step in (1,) if min(celsius) < _OVEN_FROM_C else (coarse, 1):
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
        if match['bare'] and not match['lead'] and not _is_scale(text, start, match, found):
            scale = None
        gas = _GAS.search(text, max(0, start - 15), start) is not None
        if not gas and found and found[-1].gas and scale is None:
            gas = _RANGE.fullmatch(text, previous_end, start) is not None  # "gas mark 3-4"
        found.append(
            _Number(start, digits, digits_end, digits_end if scale is None else match.end(), value, scale, gas, match)
        )
    return found


def _is_scale(text: str, start: int, match: re.Match[str], earlier: list[_Number]) -> bool:
    """Whether a letter alone after a number is a scale: "2 c", "10C flour" and "100 c rice" are cups.

    A number of two or three digits with an F, which no measure has, or with a minus sign, is a temperature. With a C it
    is one only where a temperature is due and nothing is measured: "bake at 180c for", "cook to 60C, then"."""
    digits = match['number']
    if not digits.isdigit() or not 2 <= len(digits) <= 3:
        return False
    if start < match.start('number'):
        return True
    if match['bare'] in 'Ff':
        return len(digits) == 3 or match['bare'] == 'F'
    if _NO_NOUN.match(text, match.end()) is None:
        return False
    if earlier and earlier[-1].scale == 'C' and start - earlier[-1].end <= _LONGEST_GAP:
        return True
    if earlier and _RANGE.fullmatch(text[earlier[-1].end : start][:_LONGEST_GAP]):
        start = earlier[-1].start  # "at 95-100C": what stands before the range counts
    if (len(digits) == 3 or match['bare'] == 'C') and _LEVEL.search(_before(text, start)):
        return True
    before, _ = _sentence(text, start)
    return len(digits) == 3 and (not before.strip(' (') or _OVEN.search(before) is not None)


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


def _read(text: str, field: float | None) -> _Reading:
    """The temperatures of a text whose scale it names, in order, and whether all its numbers are accounted for.

    `field` is the step's own temperature, in °C: beside one below 100 °C, a smaller bare number may be one too."""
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
    used = {index for first, last in spans for index in range(first, last + 1)}
    found: list[_Temperature] = []
    for first, last in spans:
        own = tuple(numbers[first : last + 1])
        scale = own[-1].scale
        values = tuple(number.value for number in own if number.value is not None)
        if scale is None or len(values) < len(own):
            return _Reading((), False)
        found.append(_Temperature(own, scale, values, tuple(_celsius(value, scale) for value in values)))
    said = [celsius for temperature in found for celsius in temperature.celsius]
    cool = min(said if field is None else [*said, field], default=_HOT_C) < _HOT_C
    counted = _counted(text, numbers)
    bare = {index: n for index, n in enumerate(numbers) if index not in used and index not in counted and not n.gas}
    whole = (
        not any(_is_left_over(text, number, cool) for number in bare.values())
        and not any(
            _is_tied(text, bare.get(first - 1), numbers[first], cool)
            or _is_tied(text, numbers[last], bare.get(last + 1))
            for first, last in spans
        )
        and all(_is_level(text, temperature) for temperature in found)
    )
    return _Reading(tuple(found), whole)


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
    if _RANGE.fullmatch(gap) is None and not (
        _AND.fullmatch(gap) and _BETWEEN.search(text, max(0, low.start - 15), low.start)
    ):
        return False
    if low.scale is not None:
        return low.scale == high.scale
    if low.value < 30 and high.value >= 100:
        return False  # "20 to 180°C": twenty of something else
    if low.value < 0 and high.value < 0:
        return True  # -20 °F and -20 °C are too near to tell apart, and nobody gives a freezer in both
    other: Scale = 'F' if high.scale == 'C' else 'C'
    return abs(_celsius(low.value, other) - _celsius(high.value, high.scale)) > 2 * _CLOSE_C  # not "180 or 350°F"


def _counted(text: str, numbers: list[_Number]) -> set[int]:
    """The numbers of an amount, a time or a count: "20 minutes", both of "30 to 35 minutes", "9x13"."""
    counted: set[int] = set()
    for index in range(len(numbers) - 1, -1, -1):
        number = numbers[index]
        if number.scale is not None:
            continue
        following = _gap(text, number, numbers[index + 1]) if index + 1 in counted else None
        if (
            _UNIT_AFTER.match(text, number.digits_end)
            or _TIMES_BEFORE.search(text, max(0, number.digits - 2), number.digits)
            or (following is not None and (_RANGE.fullmatch(following) or _AND.fullmatch(following)))
        ):
            counted.add(index)
    return counted


def _is_left_over(text: str, number: _Number, cool: bool) -> bool:
    """Whether a number with no scale and nothing it counts may be a temperature: "160 with a fan", and beside a `cool`
    temperature, "then cool to 27"."""
    before = _before(text, number.start)
    if _DEGREES_AFTER.match(text, number.digits_end):
        return _TURNS.search(before) is None
    if number.value is None or (number.match['bare'] in ('C', 'c') and number.value >= 10):
        return True
    if _CHANGE_BEFORE.search(before) or _CHANGE_AFTER.match(text, number.digits_end):
        return True  # "reduce by 20", "20 less"
    lowest = 15 if cool else 30 if _BARE_LEVEL.search(before) else 90
    return lowest <= number.value <= 550


def _is_tied(text: str, low: _Number | None, high: _Number | None, listed: bool = False) -> bool:
    """Whether a small bare number is joined to a temperature beside it: "20 to 180°C", "5°C or 6"; `listed`, by a
    comma too."""
    gap = None if low is None or high is None else _gap(text, low, high)
    if gap is None:
        return False
    return _RANGE.fullmatch(gap) is not None or gap.strip() in ('/', '±', '+') or (listed and gap.strip() == ',')


def _before(text: str, start: int) -> str:
    """What stands before a number, the words that hedge it left out."""
    before = text[max(0, start - _WINDOW) : start]
    hedge = _HEDGE.search(before)
    return before if hedge is None else before[: hedge.start()]


def _is_level(text: str, found: _Temperature) -> bool:
    """Whether the text plainly says how hot, and not how much hotter or colder."""
    start = found.numbers[0].start
    before = _before(text, start)
    if _CHANGE_AFTER.match(text, found.numbers[-1].end) or _CHANGE_BEFORE.search(before):
        return False
    for low, high in zip(found.numbers, found.numbers[1:], strict=False):
        dashed = re.fullmatch(rf'\s*{_DASH}\s*', _gap(text, low, high) or '')
        if dashed and (low.value or 0) >= (high.value or 0):
            return False  # "180°C - 20°C": a subtraction
    if found.celsius[0] >= _HOT_C or _PLACE.search(before):
        return True
    if _LEVEL.search(before) is None:
        return False
    if found.values[0] > (_SMALL_C if found.scale == 'C' else _SMALL_F):
        return True
    return (_FROZEN if found.celsius[0] < -1 else _COOL).search(' '.join(_sentence(text, start))) is not None
