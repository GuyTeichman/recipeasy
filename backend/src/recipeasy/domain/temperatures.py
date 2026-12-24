"""Temperatures of a method step in the chosen units (#455): "Bake at 350°F" read as "Bake at 175°C".

Display only. Leaving a step as written is always acceptable; a wrong or half conversion never is (rule 7). So a step
is converted whole or not at all, and only when every number in it is accounted for:

- each number with a scale is plainly a *level*, how hot, by the words around it ("to", "at", "a 180°C oven"), never a
  difference ("rises 10°F", "minus 25°F"). One of a difference's size (up to 30 °C) must be of something cold or
  lukewarm too ("chill to 4°C");
- each number without one is counted ("20 minutes", "200 g"), a gas mark, or too small for an oven. A number left over
  ("180°C, or 160 with a fan") may be a temperature, and keeps the whole step as written, its field too.

A temperature given in both scales ("350°F (180°C)", or a text in °F over a field in °C) is not converted: the cook
reads the source's own number.

The text is untrusted and unbounded: each number is read with patterns that look at a bounded stretch around it.
"""

import math
import re
from bisect import bisect_right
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
_SUGAR_WORK = re.compile(
    r'(?i)\b(?:boil\w{0,3}|syrups?|caramel\w{0,4}|toffee|brittle|fudge|nougat|praline|marshmallows?|cand(?:y|ies)|honey|'
    r'jam|thermometer|temper(?:ed|ing)?|(?:soft|firm|hard)[\s-](?:ball|crack))\b'
)
_SUGAR = re.compile(r'(?i)\bsugar\b')
_BAKED = re.compile(r'(?i)\b(?:bak(?:e|es|ed)|roast\w{0,3}|broil\w{0,3})\b')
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
    r'(?i)\s{0,3}-?(?:min(?:s|utes?|uten)?\b|hours?\b|hrs?\b|h\b|sec(?:s|onds?)?\b|days?\b|g\b|gr\b|grams?\b|kg|mg|ml|cl|dl|l\b|'
    r'litres?\b|liters?\b|cm|mm|inch|oz\b|lbs?\b|pounds?\b|cups?\b|tsp|tbsp|teaspoon|tablespoon|times\b|pieces?\b|'
    r'portions?\b|servings?\b|k?cal\b|watts?\b|heures?\b|stunden?\b|דק|שע|גר|מ"?ל|[%"″×]|x\s{0,3}[0-9])'
)
_TIMES_BEFORE = re.compile(r'(?i)[0-9]\s{0,3}[x×]\s{0,3}$')
_TIE_AFTER = re.compile(rf'(?i)\s*(?:[/±+]|{_DASH}|to|or|à|ou|bis|עד|או)\s*')
_RESTATES = re.compile(r'(?i)[(\[/|=≈]|\bor\b')


_WINDOW = 80
# Words that hedge a number, looked through for what stands before them.
_HEDGE = re.compile(
    r'(?i)(?:\b(?:about|around|approximately|approx\.?|roughly|circa|ca\.?|environ|exactly|just|at\s+least|at\s+most)\s{1,3}'
    r'|[~≈]\s?){1,3}$'
)
# What makes the number after it a level, whatever its size.
_LEVEL = re.compile(
    r'(?i)(?:(?<!up )(?<!close )\bto|\bat|\bbelow|\bunder|\buntil|\breach(?:es|ed)?|\bbetween|\bà|\bentre|\bauf|'
    r'\bbei)\s{1,3}$'
    r'|(?<!\w)ל[-\u05be]?$'
)
# The same for a number larger than most differences.
_WARM_LEVEL = re.compile(
    r'(?i)\b(?:from|reads?|registers|hits|exceed|temp(?:erature)?(?:\s+of)?)\s{1,3}$|(?<!\w)מ[-\u05be]?$'
)
# The same from 100 °C up, which no difference is: an oven, oil or sugar.
_LARGE_LEVEL = re.compile(
    r'(?i)\b(?:to|above|from|into|in|an?|the|and|or|then|ovens?|fan|convection|conventional|(?:pre)?heat(?:ed)?|'
    r'bak(?:e|ed|ing)|roast(?:ed|ing)?|grill|broil|fry|temp(?:erature)?(?:\s+of)?|reads?|registers|hits|exceed|oil|four|'
    r'umluft|\w{0,4}ofen|tournante)\s{1,3}$|(?<!\w)[בלמ][-\u05be]?$|עד\s{1,3}$'
)
_FROM = re.compile(r'(?i)\bde\s{1,3}$')  # "de 170 à 180 °C", but "baisser de 20 °C"
# A cold or lukewarm thing named right before its temperature: "freezer (-18°C)", "warm water (30°C)".
_PLACE = re.compile(
    r'(?i)\b(?:freez\w{0,4}|frozen|fridge|refrigerator|cellar|room\s+temp(?:erature)?|(?:dough|water)\s+temperature|'
    r'(?:cold|cool|warm|lukewarm|tepid)(?:\s+(?:water|milk|place|room|spot))?)\s{0,3}[(:]\s?$'
)
# What a level of a difference's size is said of.
_COOL_OR_WARM = re.compile(
    r'(?i)\b(?:cool|chill|warm|heat|bring|freez|frozen|fridge|refrigerat|stor|keep|kept|room|prov|proof|ferment|dough|thaw|'
    r'rest\b|water|melt|temper|hold|cellar|ripen|refroid|réfrig|congel|lever\b|kühl|gefrier|lager)|קרר|קפיא|תפח|מים'
)
# A change, whatever its size, by the verb before it ("turn the oven down 75°F") or the words after it.
_CHANGE_BEFORE = re.compile(
    r'(?i)\b(?:lower|reduc|decreas|increas|rais|drop|turn|cut|bump|add|subtract|deduct|tak|knock|adjust|chang|var|swing|ris|'
    r'fall|climb|gain|los)\w{0,4}\s{1,3}(?:\w{1,20}\s{1,3}){0,8}?(?:up\s+to|up|down|off|oven|heat|temperature|temp|it)\s{1,3}$'
    r'|\b(?:drop|rise|fall|increase|decrease|change|difference)\s+in\s+(?:\w{1,20}\s+)?temperature\s+of\s+$'
)
_CHANGE_AFTER = re.compile(
    r'(?i)\s{0,3}(?:or\s+(?:so|more)\s+)?(?:/\s?(?:min|h)|too\s|per\s|a\s+(?:minute|time)|at a time|either way|apart|'
    r'(?:lower|higher|less|more|hotter|cooler|warmer|colder|hot|early|late|off|of|difference|drops?|rise|jump|swing|gap|'
    r'increments?|intervals?|steps?|weniger|mehr|kühler|kälter|wärmer|heißer|höher|niedriger)\b'
    r'|de\s+(?:plus|moins)\b|פחות|יותר|נמוך|גבוה)'
)
_NEAR_AFTER = re.compile(r'(?i)\s{0,3}(?:above|below|under|over|short|shy|either side)\b')
_RISES_TO = re.compile(r'(?i)\b(?:ris|rose|climb|increas|gain|chang|var)\w{0,4}\s{1,3}to\s{1,3}$')
_VARIES = re.compile(r'(?i)\b(?:var|differ|fluctuat|swing|off)\w{0,4}\s{1,3}(?:\w{1,20}\s{1,3}){0,4}?from\s{1,3}$')
_FROZEN = re.compile(r'(?i)\b(?:freez|frozen|ice\b|surgel|congel|gefrier)|קפיא')
_SMALL_C, _SMALL_F = 30, 55  # the largest usual difference
_HOT_C = 100

# After a letter alone that is a scale, no noun it could measure: "bake at 180c for", but "100 c rice".
_NO_NOUN = re.compile(
    r'(?i)\s{0,3}(?:$|[.,;:()\[\]/]|'
    + _DASH
    + r'|(?:for|until|and|then|fan|ovens?|or|to|in|on|with|while|when|once|if|gas|'
    r'convection|conventional|inside)\b)'
)
_RANGE_LEAD = re.compile(rf'(?i)[0-9]{{1,3}}\s?(?:{_DEGREE}\s?)?[CF]?\s{{0,3}}(?:{_DASH}|to|or|and)\s{{0,3}}$')
_DEGREES_AFTER = re.compile(rf'(?i)\s{{0,3}}{_DEGREE_WORD}')
_TURNS = re.compile(r'(?i)\b(?:rotat|turn|spin|flip|twist)\w{0,3}\b[^.;]{0,30}$')
_BARE_CHANGE = re.compile(r'(?i)(?:\bby|\bplus|\bminus|[±+−]|\+/-)\s{0,3}$')
_BARE_LEVEL = re.compile(r'(?i)\b(?:to|at|reads?|reach(?:es)?|until|hits)\s{1,3}$')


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
    reading = _read(text)
    field = None if value is None or unit is None else _celsius(value, unit)
    paired, restated = _paired(text, reading.temperatures, scale)
    if field is not None and unit != scale:
        stated = _nearest([other for other in restated if _is_same(_celsius(other, scale), field)], field, scale)
        if stated is not None:
            return ShownTemperatures(text, stated, scale)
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
            exact = _SUGAR_WORK.search(text) is not None
            if paired or len(said) > 1 or len(close[0].values) > 1 or not _is_same(close[0].celsius[0], field, exact):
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
            if twin is None and alone is None:
                return written
            temperature = twin if twin is not None else alone and alone[0]
    return ShownTemperatures(
        _rewritten(text, reading.temperatures, shown, scale), temperature, unit if unit is None else scale
    )


def _celsius(value: float, scale: Scale) -> float:
    return value if scale == 'C' else (value - 32) / 1.8


def _is_same(one: float, other: float, exact: bool = False) -> bool:
    """Whether two temperatures in °C may be one, printed in two scales; `exact` for sugar, where 5 degrees matter."""
    return abs(one - other) <= (_CLOSE_C if min(one, other) >= _OVEN_FROM_C and not exact else _SAME_C)


def _nearest(values: list[float], celsius: float, scale: Scale) -> float | None:
    return min(values, key=lambda value: abs(_celsius(value, scale) - celsius), default=None)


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
        if _RESTATES.search(gap):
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
    steps = _roundings(text, temperatures)
    shown: dict[int, float] = {}
    for found, step in zip(temperatures, steps, strict=True):
        if found.scale == scale:
            continue
        values = _rounded(list(found.values), found.scale, step)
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


def _is_oven(text: str) -> bool:
    """Whether a text speaks of an oven, and not of boiling sugar."""
    if _OVEN.search(text) is None or _SUGAR_WORK.search(text):
        return False
    return _SUGAR.search(text) is None or _BAKED.search(text) is not None


def _roundings(text: str, temperatures: tuple[_Temperature, ...]) -> list[int]:
    """The step each temperature is rounded to, by the sentences it is said in: 5 for an oven, else 1."""
    ends = [match.end() for match in _SENTENCE_END.finditer(text)]
    starts = [0, *ends]
    ovens: dict[int, tuple[bool, bool]] = {}
    said: dict[tuple[tuple[float, ...], Scale], list[tuple[bool, bool]]] = {}
    for found in temperatures:
        first = bisect_right(ends, found.numbers[0].start)
        last = bisect_right(ends, found.numbers[-1].end - 1)
        for index in {first, last}:
            if index not in ovens:
                sentence = text[starts[index] : ends[index] if index < len(ends) else None]
                ovens[index] = (_is_oven(sentence), _SUGAR_WORK.search(sentence) is not None)
            said.setdefault((found.values, found.scale), []).append(ovens[index])
    # One temperature said twice reads the same both times.
    steps = {
        key: 5 if any(oven for oven, _ in where) and not any(sugar for _, sugar in where) else 1
        for key, where in said.items()
    }
    return [steps[found.values, found.scale] for found in temperatures]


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
    before = text[max(0, start - _WINDOW) : start]
    lead = _RANGE_LEAD.search(before)
    before = _unhedged(before if lead is None else before[: lead.start()])
    if len(digits) == 2:
        return match['bare'] == 'C' and _LEVEL.search(before) is not None
    if _LEVEL.search(before) or _LARGE_LEVEL.search(before):
        return True
    return match['bare'] == 'C' and _follows_punctuation(before)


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


def _read(text: str) -> _Reading:
    """The temperatures of a text whose scale it names, in order, and whether all its numbers are accounted for."""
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
    counted = _counted(text, numbers)
    whole = not any(
        index not in used and index not in counted and _is_left_over(text, number)
        for index, number in enumerate(numbers)
    )
    ends = [match.end() for match in _SENTENCE_END.finditer(text)]
    found: list[_Temperature] = []
    for first, last in spans:
        own = tuple(numbers[first : last + 1])
        scale = own[-1].scale
        values = tuple(number.value for number in own if number.value is not None)
        if scale is None or len(values) < len(own):
            whole = False
            continue
        before = numbers[first - 1] if first > 0 and first - 1 not in used and first - 1 not in counted else None
        after = (
            numbers[last + 1] if last + 1 < len(numbers) and last + 1 not in used and last + 1 not in counted else None
        )
        temperature = _Temperature(own, scale, values, tuple(_celsius(value, scale) for value in values))
        found.append(temperature)
        if whole and (_is_tied(text, before, own, after) or not _is_level(text, temperature, ends)):
            whole = False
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
            or _TIMES_BEFORE.search(text[max(0, number.digits - 12) : number.digits])
            or (following is not None and (_RANGE.fullmatch(following) or _AND.fullmatch(following)))
        ):
            counted.add(index)
    return counted


def _is_left_over(text: str, number: _Number) -> bool:
    """Whether a number with no scale and nothing it counts may be a temperature: "160 with a fan", "until it reads
    70"."""
    if number.gas:
        return False
    before = text[max(0, number.start - _WINDOW) : number.start]
    if _DEGREES_AFTER.match(text, number.digits_end):
        return _TURNS.search(before) is None
    if number.value is None or (number.match['bare'] in ('C', 'c') and number.value >= 10):
        return True
    if _BARE_CHANGE.search(_unhedged(before)) or _CHANGE_AFTER.match(text, number.digits_end):
        return True  # "reduce by 20", "20 less"
    return 90 <= number.value <= 550 or (number.value >= 30 and _BARE_LEVEL.search(_unhedged(before)) is not None)


def _is_tied(text: str, before: _Number | None, own: tuple[_Number, ...], after: _Number | None) -> bool:
    """Whether a small bare number stands so close that it may be part of the temperature: "20 to 180°C", "5°C or 6"."""
    if before is not None and not before.gas:
        gap = _gap(text, before, own[0])
        tie = None if gap is None else _TIE.fullmatch(gap)
        if tie is not None and (tie['word'] or '').lower() not in _NO_TIE:
            return True
    if after is None or after.gas:
        return False
    gap = _gap(text, own[-1], after)
    return gap is not None and _TIE_AFTER.fullmatch(gap) is not None


def _unhedged(before: str) -> str:
    hedge = _HEDGE.search(before)
    return before if hedge is None else before[: hedge.start()]


def _follows_punctuation(before: str) -> bool:
    """Whether a number starts a text, a clause or a bracket: "(180°C)", "Oven: 180°C", "fan 160°C/180°C"."""
    end = before.rstrip()
    return not end or before.endswith('\n') or end[-1] in '.,;:([/|–—-"“'


def _is_level(text: str, found: _Temperature, ends: list[int]) -> bool:
    """Whether the text plainly says how hot, and not how much hotter or colder."""
    start, end = found.numbers[0].start, found.numbers[-1].end
    raw = text[max(0, start - _WINDOW) : start]
    before = _unhedged(raw)
    if _CHANGE_AFTER.match(text, end) or _CHANGE_BEFORE.search(before) or _VARIES.search(before):
        return False
    for low, high in zip(found.numbers, found.numbers[1:], strict=False):
        dashed = re.fullmatch(rf'\s*{_DASH}\s*', _gap(text, low, high) or '')
        if dashed and (low.value or 0) >= (high.value or 0):
            return False  # "180°C - 20°C": a subtraction
    first = found.values[0]
    small = first <= (_SMALL_C if found.scale == 'C' else _SMALL_F)
    if not small:
        if _LEVEL.search(before) or _WARM_LEVEL.search(before) or _PLACE.search(before):
            return True
        if len(found.numbers) > 1 and _FROM.search(before):
            return True
        hot = found.celsius[0] >= _HOT_C
        return hot and (_LARGE_LEVEL.search(before) is not None or _follows_punctuation(before))
    if _NEAR_AFTER.match(text, end):
        return False
    if _PLACE.search(before):
        return True
    if _LEVEL.search(before) is None or _RISES_TO.search(before):
        return False
    index = bisect_right(ends, start)
    sentence_start = max(ends[index - 1] if index else 0, start - 200)
    sentence_end = min(ends[index] if index < len(ends) else len(text), end + 200)
    sentence = text[sentence_start:sentence_end]
    if found.celsius[0] < -1 and _FROZEN.search(sentence) is None:
        return False
    return _COOL_OR_WARM.search(sentence) is not None
