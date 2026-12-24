"""Whether a text and its English translation give the same measures (#442): each number with the unit after it.

A small model that translates also changes things: three minutes become five, 40 minutes at 180 degrees become 40 hours
at 180°F. So both texts are read into measures, (value, unit), numbers in digits and in words alike, and compared. The
rule fails safe: what is not understood on one side only is a difference, and the caller then keeps the original.

- Amounts, times, temperatures and lengths may change places with each other ("bake at 180 degrees for 40 minutes"), but
  two of a kind keep their order: "200 g sugar and 100 g flour" is not "100 g flour and 200 g sugar", which would read
  the same as a swap.
- "One" and a bare "a" may have no counterpart: they are often no amount. Nor may the Hebrew שני, which is also
  "second", when the English says "second".
- Only numbers and units are compared. Which ingredient or action they stand beside is not, and cannot be, checked here.

Hebrew is read best; French, German, Spanish and Italian by their small numbers and common units. A number word or unit
of another language is not understood, so its translation is mostly not taken.
"""

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, replace
from fractions import Fraction

from recipeasy.domain.units import Dimension, UnitError, get_unit

__all__ = ['may_be_amount', 'same_measures', 'same_sizes', 'sizes_in_words', 'starts_with_unit', 'values']

_VULGAR = '\u00bc-\u00be\u2150-\u215e'
_INT = r'\d{1,15}'  # a longer run of digits is read in pieces, the same on both sides
_NUMBER = (
    rf'(?P<whole>{_INT}(?:[.,]{_INT})?)\s?(?P<part>[{_VULGAR}])|(?P<mixed>{_INT})\s+(?P<a>{_INT})[/\u2044](?P<b>{_INT})'
    rf'|(?P<c>{_INT})[/\u2044](?P<d>{_INT})|(?P<alone>[{_VULGAR}])|(?P<number>{_INT}(?:[.,]{_INT})*)'
)
_TOKEN = re.compile(rf'{_NUMBER}|(?P<word>[^\W\d_]+(?:["\'][^\W\d_]+)*\'?)|(?P<mark>[°%×–—-]|(?<=\d)")')

_HALF, _THIRD, _QUARTER = Fraction(1, 2), Fraction(1, 3), Fraction(1, 4)


def _counted(words: str, start: int = 1, step: int = 1) -> dict[str, Fraction]:
    """Words for numbers in a row; a "|" holds forms of the same one."""
    return {
        word: Fraction(start + n * step) for n, forms in enumerate(words.split()) for word in forms.split('|') if word
    }


_ENGLISH = {
    **_counted(
        'one two three four five six seven eight nine ten eleven|| twelve|dozen thirteen fourteen fifteen sixteen '
        'seventeen eighteen nineteen'
    ),
    'both': Fraction(2),
    **_counted('twenty thirty forty fifty sixty seventy eighty ninety hundred', 20, 10),
}
_ENGLISH_PARTS = {
    **dict.fromkeys(('half', 'halves'), _HALF),
    **dict.fromkeys(('third', 'thirds'), _THIRD),
    **dict.fromkeys(('quarter', 'quarters', 'fourths'), _QUARTER),
}
_HEBREW = {
    **_counted(
        'אחד|אחת שניים|שתיים|שני|שתי שלוש|שלושה|שלושת ארבע|ארבעה|ארבעת חמש|חמישה|חמשת שש|שישה|ששת שבע|שבעה|שבעת '
        'שמונה|שמונת תשע|תשעה|תשעת עשר|עשרה|עשרת'
    ),
    'תריסר': Fraction(12),
    **_counted('עשרים שלושים ארבעים חמישים שישים שבעים שמונים תשעים מאה', 20, 10),
    'מאתיים': Fraction(200),
}
_HEBREW_PARTS = {
    **dict.fromkeys(('חצי', 'מחצית'), _HALF),
    **dict.fromkeys(('שליש', 'שלישי', 'שלישים'), _THIRD),
    **dict.fromkeys(('רבע', 'רבעי', 'רבעים'), _QUARTER),
}
# "Two of" in one word.
_HEBREW_PAIRS = {'שעתיים': 'hour', 'יומיים': 'day', 'שבועיים': 'week', 'חודשיים': 'month', 'פעמיים': 'times'}
_OTHERS = {  # French, German, Spanish and Italian, with their accents folded
    **dict.fromkeys(('un', 'une', 'ein', 'eine', 'einen', 'einer', 'una', 'uno'), Fraction(1)),
    **_counted(
        'deux|zwei|dos|due trois|drei|tres|tre quatre|vier|cuatro|quattro cinq|funf|cinco|cinque six|sechs|seis|sei '
        'sept|sieben|siete|sette huit|acht|ocho|otto neuf|neun|nueve|nove dix|zehn|diez|dieci',
        2,
    ),
    **dict.fromkeys(('douze', 'zwolf', 'doce', 'dodici'), Fraction(12)),
    **dict.fromkeys(('quinze', 'funfzehn', 'quindici'), Fraction(15)),
    **dict.fromkeys(('vingt', 'zwanzig', 'veinte', 'venti'), Fraction(20)),
    **dict.fromkeys(('trente', 'dreissig', 'dreißig', 'treinta', 'trenta'), Fraction(30)),
}
_OTHERS_PARTS = dict.fromkeys(
    ('demi', 'demie', 'moitie', 'halb', 'halbe', 'halben', 'halbes', 'medio', 'media', 'mezzo', 'mezza', 'meta'), _HALF
)


def _named(**names: str) -> dict[str, str]:
    return {word.replace('_', ' '): unit for unit, words in names.items() for word in words.split()}


# Units that are none of an ingredient's (`units`), each side's own.
_ENGLISH_UNITS = _named(
    hour='hour hours hr hrs h',
    minute='minute minutes min mins',
    second='seconds sec secs',
    day='day days',
    week='week weeks',
    month='month months',
    celsius='c celsius centigrade',
    fahrenheit='f fahrenheit',
    degree='° degree degrees',
    cm='cm centimeter centimeters centimetre centimetres',
    mm='mm millimeter millimeters millimetre millimetres',
    inch='" inch inches',
    percent='% percent',
    times='times',
)
_SOURCE_UNITS = _ENGLISH_UNITS | _named(
    hour='שעה שעות heure heures stunde stunden hora horas ora ore',
    minute="דקה דקות דק' דק minuten minuto minutos minuti",
    second='שנייה שניה שניות seconde secondes sekunde sekunden segundo segundos secondi',
    day='יום ימים jour jours tag tage tagen dia dias giorno giorni',
    week='שבוע שבועות semaine semaines woche wochen semana semanas settimana settimane',
    month='חודש חודשים mois monat monate mes meses mese mesi',
    celsius='צלזיוס צלסיוס',
    fahrenheit='פרנהייט',
    degree='מעלות מעלה degre degres grad grados grado gradi',
    cm='ס"מ סמ ס\'מ סנטימטר סנטימטרים centimetres zentimeter centimetro centimetros centimetri',
    mm='מ"מ מילימטר מילימטרים',
    inch="אינץ' אינץ pouce pouces zoll pulgada pulgadas pollici",
    percent='אחוז אחוזים prozent',
    times='פעמים fois mal veces volte',
    cup='tasse tasses tassen taza tazas tazza tazze',
    tbsp='el essloffel cucharada cucharadas cucchiaio cucchiai',
    tsp='tl teeloffel cucharadita cucharaditas cucchiaino cucchiaini',
)
_KINDS = {
    **dict.fromkeys(('hour', 'minute', 'second', 'day', 'week', 'month', 'times'), 'time'),
    **dict.fromkeys(('celsius', 'fahrenheit', 'degree'), 'heat'),
    **dict.fromkeys(('cm', 'mm', 'inch'), 'length'),
    'percent': 'percent',
}
# A unit said with no number: "bake for an hour", "כוס סוכר". A Hebrew spoon or glass may be only the tool.
_BARE_ENGLISH = frozenset(
    {'hour', 'minute', 'cup', 'teaspoon', 'tablespoon', 'tbsp', 'tsp', 'gram', 'kilo', 'kilogram', 'liter', 'litre'}
)
_BARE_TIMES = frozenset({'שעה', 'דקה'})
_TIME_UNITS = frozenset({'hour', 'minute', 'day', 'week', 'month'})
_SECOND = frozenset({'second'})
_FINE = frozenset({'fine', 'finely', 'thin', 'thinly'})
_BARE_TOOLS = frozenset({'כוס', 'כף', 'כפית'})
_BETWEEN = frozenset(
    {'a', 'an', 'of', 'heaping', 'heaped', 'level', 'rounded', 'generous', 'scant', 'more', 'additional', 'extra'}
    | {'-', 'full', 'fluid', 'של', 'de', 'd'}
)
_RANGE = frozenset(
    {'-', '–', '—', '×', 'x', 'to', 'or', 'by', 'and', 'עד', 'או', 'על', 'ל', 'a', 'ou', 'bis', 'oder', 'o'}
)
_AND = frozenset({'and', 'et', 'und', 'y', 'e'})
_HEBREW_AND_PART = {'וחצי': _HALF, 'ורבע': _QUARTER, 'ושליש': _THIRD}
_HEBREW_PREFIXES = 'ובלכהמש'


@dataclass(frozen=True)
class _Measure:
    value: Fraction
    unit: str | None
    may_drop: bool = False  # it may be no amount at all, so the other text may lack it
    # Words of the English that say it was no amount: שני is "second" as well as two, דקה "fine" as well as a minute.
    unless: frozenset[str] = frozenset()

    @property
    def kind(self) -> str:
        return _KINDS.get(self.unit or '', 'amount')


@dataclass(frozen=True)
class _Token:
    value: Fraction | None  # of a number in digits
    text: str  # of a word or a mark; '' for a number


def _fold(text: str) -> str:
    text = text.translate({0x5F3: "'", 0x5F4: '"', 0x2019: "'", 0x201D: '"', 0x2033: '"', 0x2103: '°C', 0x2109: '°F'})
    marks = unicodedata.normalize('NFD', text.casefold())
    # NFD leaves a vulgar fraction whole; casefold writes "ß" as "ss".
    return ''.join(char for char in marks if not unicodedata.category(char).startswith('M'))


def _tokens(text: str) -> list[_Token]:
    return [
        _Token(None, match['word'] or match['mark']) if match['word'] or match['mark'] else _Token(_digits(match), '')
        for match in _TOKEN.finditer(_fold(text))
    ]


def values(text: str) -> frozenset[Fraction]:
    """Every number written in digits or as a fraction sign."""
    return frozenset(token.value for token in _tokens(text) if token.value is not None)


def may_be_amount(text: str) -> bool:
    """Whether a line has a number, in digits or words, or a unit, one of time or heat included."""
    tokens = _tokens(text)
    words = [token.text for token in tokens if token.text]
    numbers = (_ENGLISH, _ENGLISH_PARTS, _HEBREW, _HEBREW_PARTS, _HEBREW_AND_PART, _OTHERS, _OTHERS_PARTS)
    return len(words) < len(tokens) or any(_is_unit(word) or any(word in names for names in numbers) for word in words)


def starts_with_unit(text: str) -> bool:
    """Whether a line begins with a unit: "cups sugar", "hour"."""
    tokens = _tokens(text)
    return bool(tokens) and _is_unit(tokens[0].text)


def _is_unit(word: str) -> bool:
    return len(word) > 1 and (word in _SOURCE_UNITS or word in _ENGLISH_UNITS or _ingredient_unit(word) is not None)


def _digits(match: re.Match[str]) -> Fraction:
    if match['part']:
        return _decimal(match['whole']) + _vulgar(match['part'])
    if match['mixed']:
        return int(match['mixed']) + _ratio(match['a'], match['b'])
    if match['c']:
        return _ratio(match['c'], match['d'])
    return _vulgar(match['alone']) if match['alone'] else _decimal(match['number'])


def _vulgar(char: str) -> Fraction:
    return Fraction(unicodedata.numeric(char)).limit_denominator(10)


def _ratio(top: str, bottom: str) -> Fraction:
    return Fraction(int(top), int(bottom)) if int(bottom) else Fraction(-1)


def _decimal(text: str) -> Fraction:
    if re.fullmatch(r'\d{1,3}(?:,\d{3})+', text):  # thousands
        return Fraction(text.replace(',', ''))
    try:
        return Fraction(text.replace(',', '.'))
    except ValueError:  # "1.2.3" is no number: only the same text is the same
        return Fraction(-int(text.replace(',', '').replace('.', '')))


class _Reader:
    """Reads one text's measures, in its order."""

    def __init__(self, text: str, *, english: bool) -> None:
        self._tokens = _tokens(text)
        self._english = english
        self._numbers = (
            _ENGLISH
            if english
            else _OTHERS
            | _HEBREW
            | {
                word: value
                for word, value in _ENGLISH.items()
                if value > 1 and word != 'four'  # an oven, in French
            }
        )
        self._parts = _ENGLISH_PARTS if english else _OTHERS_PARTS | _HEBREW_PARTS | _ENGLISH_PARTS
        self._units = _ENGLISH_UNITS if english else _SOURCE_UNITS

    def read(self) -> list[_Measure]:
        """The measures, a range's two numbers each with its unit."""
        found: list[_Measure] = []
        waiting = 0  # how many of the last numbers are the start of a range, and take the unit after its end
        at = 0
        while at < len(self._tokens):
            number = self._number(at)
            if number is None:
                single = self._without_number(at)
                waiting, at = 0, at + 1
                if single is not None:
                    found.append(single[0])
                    at = single[1]
                continue
            value, after, may_drop = number
            unless = _SECOND if after == at + 1 and self._text(at).endswith('שני') else frozenset()
            unit, end = self._unit(after)
            if unit is not None:
                more, end = self._and_a_part(end)
                value += more
            for index in range(len(found) - waiting, len(found)):
                found[index] = replace(found[index], unit=unit)
            found.append(_Measure(value, unit, may_drop and unit is None, unless if unit is None else frozenset()))
            next_one = self._range_end(end) if unit is None else None
            waiting = waiting + 1 if next_one is not None else 0
            at = end if next_one is None else next_one
        return found

    def _range_end(self, at: int) -> int | None:
        """Where the second number of a range starts ("10-15", "10 to 15", "10 ל-15"); None if no range goes on."""
        for step in (at + 1, at + 2):
            if self._text(step - 1) not in _RANGE:
                return None
            if self._number(step) is not None:
                return step
        return None

    def _text(self, at: int) -> str:
        return self._tokens[at].text if at < len(self._tokens) else ''

    def _look(self, table: Mapping[str, object], at: int) -> object | None:
        """A word in a table, without the letters Hebrew writes on to it: "כשעתיים" is about two hours."""
        word = self._text(at)
        if word in table or self._english:
            return table.get(word)
        for cut in (1, 2):
            if len(word) - cut >= 2 and set(word[:cut]) <= set(_HEBREW_PREFIXES) and word[cut:] in table:
                return table[word[cut:]]
        return None

    def _number(self, at: int) -> tuple[Fraction, int, bool] | None:
        """The number at a token, where it ends, and whether it may be no amount."""
        if at >= len(self._tokens):
            return None
        token = self._tokens[at]
        if token.value is not None:
            value, end, may_drop = token.value, at + 1, token.value == 1
        else:
            part = self._look(self._parts, at)
            whole = self._look(self._numbers, at)
            # "Third" and "שלישי" are the third one, "a third of" an amount, as שליש, "half" and "quarter" are.
            ordinal = token.text in ('שלישי', 'השלישי') or (token.text == 'third' and self._text(at + 1) != 'of')
            if part is not None and whole is None and not ordinal:
                return part, at + 1, False  # type: ignore[return-value]
            if whole is None:
                return None
            value, end = whole, at + 1  # type: ignore[assignment]
            may_drop = value == 1 or self._is_both_and(at)
            if 20 <= value < 100:  # twenty-five, עשרים וחמש
                step = end + (self._text(end) == '-')
                more = self._look(self._numbers, step)
                if more is not None and more < 10:  # type: ignore[operator]
                    value, end = value + more, step + 1  # type: ignore[operator]
            elif 2 < value < 10 and self._text(end) in ('עשר', 'עשרה'):
                value, end = value + 10, end + 1
        if value.denominator == 1 and token.value is None:
            step = end + (self._text(end) == '-')
            part = self._look(self._parts, step)  # "two thirds", "שלושת רבעי"
            if part is not None and not self._text(step).startswith('ו'):
                return value * part, step + 1, False  # type: ignore[operator]
            if self._text(end) == 'hundred':
                value, end = value * 100, end + 1
        more, end = self._and_a_part(end)
        return value + more, end, may_drop and not more

    def _is_both_and(self, at: int) -> bool:
        """Whether it is "both the milk and the oil", which counts nothing; "both eggs" are two."""
        return self._text(at) == 'both' and 'and' in (self._text(at + n) for n in range(2, 8))

    def _and_a_part(self, at: int) -> tuple[Fraction, int]:
        """ "and a half" after a number or its unit."""
        if (part := _HEBREW_AND_PART.get(self._text(at))) is not None:
            return part, at + 1
        if self._text(at) in _AND:
            step = at + 1 + (self._text(at + 1) in ('a', 'one'))
            part = self._parts.get(self._text(step))
            # "and a half" ends there; "1 cup and half an onion" is another amount.
            if part is not None and not (step == at + 1 and self._english) and not self._goes_on(step + 1):
                return part, step + 1
        return Fraction(0), at

    def _goes_on(self, at: int) -> bool:
        """Whether a fraction has something of its own: "a cup and half an onion", not "a cup and a half of milk"."""
        return self._text(at) == 'a' or (self._text(at) == 'of' and self._text(at + 1) in ('a', 'an', 'one'))

    def _unit(self, at: int) -> tuple[str | None, int]:
        """The unit after a number, a word or two between them at most, and where it ends; None if there is none."""
        for skipped in range(3):
            if skipped and self._text(at + skipped - 1) not in _BETWEEN:
                break
            found = self._unit_at(at + skipped)
            if found is not None:
                return found
        return None, at

    def _unit_at(self, at: int) -> tuple[str, int] | None:
        for length in (4, 3, 2):
            words = ' '.join(self._text(at + n) for n in range(length))
            if at + length <= len(self._tokens) and (name := _ingredient_unit(words)) is not None:
                return name, at + length
        unit = self._units.get(self._text(at)) or _ingredient_unit(self._text(at))
        if unit is None:
            return None
        if unit == 'degree':
            for step in (at + 1, at + 2):  # "180 degrees Celsius", "180 מעלות צלזיוס"
                if (scale := self._units.get(self._text(step))) in ('celsius', 'fahrenheit'):
                    return scale, step + 1
        return unit, at + 1

    def _without_number(self, at: int) -> tuple[_Measure, int] | None:
        """A measure with no number of its own, and where it ends: "שעתיים", "twice", or a unit alone, one of it."""
        word = self._text(at)
        if self._english:
            if word == 'twice':
                return _Measure(Fraction(2), 'times'), at + 1
            # "a day or two" is up to two days.
            if self._text(at + 1) == 'or' and self._text(at + 2) == 'two' and self._units.get(word) in _TIME_UNITS:
                return _Measure(Fraction(2), self._units[word]), at + 3
            unit = self._unit_at(at) if word in _BARE_ENGLISH else None
            if unit is None:
                return None
            more, end = self._and_a_part(unit[1])  # "an hour and a half"
            return _Measure(1 + more, unit[0]), end
        if (pair := self._look(_HEBREW_PAIRS, at)) is not None:
            more, end = self._and_a_part(at + 1)  # "שעתיים וחצי"
            return _Measure(2 + more, str(pair)), end
        for bare, may_drop in ((_BARE_TIMES, False), (_BARE_TOOLS, True)):
            name = self._look({word: word for word in bare}, at)
            if name is not None:
                if (
                    bare is _BARE_TIMES
                    and self._text(at + 1) in ('או', '-')
                    and self._text(at + 2) in ('שתיים', 'שתים')
                ):
                    return _Measure(Fraction(2), self._units[str(name)]), at + 3  # "a minute or two"
                more, end = self._and_a_part(at + 1)  # "שעה וחצי"
                unit_name = self._units.get(str(name)) or _ingredient_unit(str(name))
                unless = _FINE if name == 'דקה' and not more else frozenset()
                return _Measure(1 + more, unit_name, may_drop and not more, unless), end
        return None


_FAMILIES = {'il_cup': 'cup', 'us_cup': 'cup', 'uk_cup': 'cup', 'il_tsp': 'tsp', 'us_tsp': 'tsp'} | {
    'il_tbsp': 'tbsp',
    'us_tbsp': 'tbsp',
}


def _ingredient_unit(name: str) -> str | None:
    """A unit the app knows, any country's cup as a cup; None for a count (an egg is no unit) or an unknown word."""
    try:
        unit = get_unit(name) if name else None
    except UnitError:
        return None
    if unit is None or unit.dimension is Dimension.COUNT:
        return None
    return _FAMILIES.get(unit.name, unit.name)


_LEAST_HEAT = 40  # an oven or a sugar thermometer, never a count of anything


def same_measures(before: str, after: str) -> bool:
    """Whether an English translation gives the measures of the original: the same numbers, each with the same unit, and
    those of one kind in the same order."""
    old, new = _Reader(before, english=False).read(), _Reader(after, english=True).read()
    # "ב-180" is 180 degrees, and every scale but the American one is Celsius: English may say so, never °F.
    heats = {measure.value for measure in new if measure.unit in ('degree', 'celsius')}
    old = [
        replace(measure, unit='degree', may_drop=False, unless=frozenset())
        if measure.unit in (None, 'degree', 'celsius') and measure.value in heats and measure.value >= _LEAST_HEAT
        else measure
        for measure in old
    ]
    old, new = (
        [replace(measure, unit='degree') if measure.unit == 'celsius' else measure for measure in measures]
        for measures in (old, new)
    )
    said = {token.text for token in _tokens(after)}
    old = [
        replace(measure, may_drop=True) if not said.isdisjoint(measure.unless) else replace(measure, unless=frozenset())
        for measure in old
    ]
    kinds = {measure.kind for measure in (*old, *new)}
    return all(_aligned([m for m in old if m.kind == kind], [m for m in new if m.kind == kind]) for kind in kinds)


def _aligned(old: list[_Measure], new: list[_Measure]) -> bool:
    """Whether two lists hold the same measures in order, but for those that may be no amount."""
    i = j = 0
    while i < len(old) or j < len(new):
        if i < len(old) and j < len(new) and (old[i].value, old[i].unit) == (new[j].value, new[j].unit):
            i, j = i + 1, j + 1
        elif i < len(old) and j < len(new) and old[i].may_drop and new[j].may_drop and not old[i].unless:
            return False  # both may be no amount, but they are two that differ
        elif i < len(old) and old[i].may_drop:
            i += 1
        elif j < len(new) and new[j].may_drop:
            j += 1
        else:
            return False
    return True


# ---- the size of an egg ----

_SIZES = {
    'small': re.compile(r'small|קטנ(?:ה|ות|ים)|קטן|petit(?:e|s|es)?|klein(?:e|er|es|en)?|piccol[oaie]|pequen[oa]s?'),
    'medium': re.compile(r'medium|בינוני(?:ת|ות|ים)?|moyen(?:ne|s|nes)?|mittler(?:e|er|es|en)|medi[oaei]|median[oa]s?'),
    'large': re.compile(r'large|big|גדול(?:ה|ות|ים)?|gros(?:se|ses)?|grand(?:e|s|es|i)?|grandes|gross(?:e|er|es|en)?'),
}


_EGG = r'(?:ביצ(?:ה|ים)|חלבו(?:ן|נים)|חלמו(?:ן|נים)|eggs?(?:\s+(?:whites?|yolks?))?|yolks?)'
_LETTER_BEFORE = re.compile(rf'(?<![^\W_])([SML])(?=(?:[- ]sized?)?\s+{_EGG}(?![^\W_]))')
_LETTER_AFTER = re.compile(rf'(?<![^\W_])({_EGG}[\s,]+(?:בגודל\s+|size\s+)?\(?)([SML])(?![^\W_])')
_ENGLISH_LETTER_AFTER = re.compile(
    r'(?<![^\W_])(eggs?(?: (?:whites?|yolks?))?|yolks?),? (?:\((?:size )?([SML])\)|(?:size )?([SML]))(?![^\W_])',
    re.IGNORECASE,
)
_LETTERS = {'S': 'small', 'M': 'medium', 'L': 'large'}


def sizes_in_words(text: str) -> str:
    """The text with an English egg's size as a word before it: "3 L eggs", as a Hebrew recipe's size is translated,
    would be read as 3 litres, and the size of "3 eggs L" not at all."""
    text = _ENGLISH_LETTER_AFTER.sub(
        lambda match: f'{_LETTERS[(match[2] or match[3]).upper()]} {match[1].lower()}', text
    )
    return _LETTER_BEFORE.sub(lambda match: _LETTERS[match[1]], text)


def same_sizes(before: str, after: str) -> bool:
    """Whether an ingredient's translation names the sizes the original does ("large eggs"), none added or lost."""
    return _sizes(before) == _sizes(after)


def _sizes(text: str) -> set[str]:
    words = [
        token.text
        for token in _tokens(_LETTER_AFTER.sub(lambda match: match[1] + _LETTERS[match[2]], sizes_in_words(text)))
    ]
    found = {size for size, names in _SIZES.items() if any(names.fullmatch(word) for word in words)}
    larger = {'xl', 'xxl', 'jumbo', 'ענק', 'ענקית', 'ענקיות'} & set(words) or ('large' in found and 'extra' in words)
    return (found - {'large'}) | {'extra large'} if larger else found
