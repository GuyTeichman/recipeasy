"""Splitting one free-text ingredient line into its parts, for import (#42).

"2 1/2 cups (300 g) all-purpose flour, sifted" becomes the quantity text "2 1/2 cups (300 g)", the
quantity 300 in g (a dual unit's metric amount is preferred, the cups kept as the alternate), the
name "all-purpose flour" and the prep note "sifted". The parts are the fields of an ingredient line,
so a draft line saves as it was read: the quantity text gives the quantity through the reader saving
uses (``ranges.quantity_from_text``), with its rules for numbers (fractions, mixed numbers, decimal
commas, a possible thousands separator never guessed).

Design choices (see docs/design/07-import-pipeline.md and 04-units-and-scaling.md):

- Own rules over the unit table, not an ingredient-parser library. ingredient-parser-nlp, the
  maintained one, is an English-only statistical model pulling in nltk, numpy and pint, whose unit
  model the unit table was chosen over; the others are unmaintained. Every imported line is reviewed
  beside its original anyway.
- Never a guess. A part that could be read two ways is left unset with low confidence, and a line
  with nothing certain to read ("1 cup plus 2 tbsp", "1 lb 200 g", an unreadable range, no ingredient) comes back
  unparsed with its text kept, never as an exception. Matching the name to the catalogue is #43's.
- "1 lb 2 oz beef" is 1.125 lb: an amount in two units of one measure is their sum, where saving reads it as one
  (`ranges.compound_amount`).
- The text is untrusted data: read, never run or rendered here. Lines past MAX_LINE_LENGTH are not
  read at all; that cap is what bounds a parse's time, since the readers it shares with saving are
  not all linear in every shape of input. The patterns here are anchored or linear.
  Non-Latin text passes through as typed: no part is case-folded or normalised.
- An unqualified cup, pint, quart, gallon or fl oz is the US unit, unless the caller says the source
  is UK, or a comparable metric amount beside it agrees with only the UK one.
- Hebrew lines (#181) are read by the same rules: Hebrew unit words name the Israeli cup and spoons and
  the metric units (the unit table's aliases), number words and "וחצי" are numbers (`ranges`), package
  words are free-text units, "(לא חובה)" marks a line optional, and a name "X או Y" (X or Y) keeps X as
  the name and "או Y" in the note, so the name can match the catalogue. A line starting with a unit
  word in the singular ("כוס סוכר", a cup of sugar; "כוס וחצי", a cup and a half) is one of it, as
  the singular says. A number after its noun ("ביצה אחת") is not read.
- French spoons are the 15 ml and 5 ml ones (#296), and a "tasse" is a free-text unit: it has no single size. A
  one-letter "c" or "t" is no US unit where `ranges.is_foreign_letter` says what follows is foreign ("c. de miel").
- A line written name first, "Heavy Cream 2 cups (475ml)", is read as "2 cups (475ml) Heavy Cream" would be,
  further brackets going to the note, but only when everything after the name is one amount with a unit or an
  item size; and its amount, unit, size and name are at most medium, since the order is assumed. A number glued
  to the name is read only with a unit after it ("Cake Flour1 Cup"), a size word before the count is read as after
  it ("Egg Yolks Large 4"), and a tail that is no single amount ("½ cup +2 Tablespoons (125g)", "1 cup packed
  (200g)") is read only from one bracketed metric weight or volume closing the line, the rest kept as the note.
- An amount in brackets (#438). Alone on the line, "cream (200 ml)" is 200 ml of cream. A bracketed metric amount is
  the more precise one, so it wins over a cup or spoon it contradicts ("1 cup (200 ml) cream"), and over one can, tub
  or other container ("1 can tomatoes (400 g)"); two cans are counted. All three are medium. A bracket saying one
  amount twice, "(14.6 oz / 423 g)", is read as its metric one.
- How full a measure is (#384): "1 heaped tbsp sugar", "2 scant cups", and in Hebrew after the spoon, "1 כף גדושה סוכר",
  is read as "1 tbsp sugar" would be, the word ("heaped", "גדושה") put first in the note so nothing written is lost.
- "1 Recipe Chocolate Cake", "½ batch Ganache": a recipe or batch word is a free-text unit (medium), so the name
  is the other recipe's title, which a draft offers as a sub-recipe and never links.
"""

import math
import re
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Literal, NotRequired, TypedDict

from recipeasy.domain.catalogue import ItemSize
from recipeasy.domain.limits import CONVERSION_TOLERANCE
from recipeasy.domain.ranges import (
    FOREIGN_OF,
    SHORTHAND_UNITS,
    UNIT_NAME_WORD,
    UNLISTED_ALIASES,
    QuantityTextError,
    compound_amount,
    is_foreign_letter,
    is_whole_unit_name,
    leading_amount,
    quantity_from_text,
    quantity_text_problem,
    range_low_end,
)
from recipeasy.domain.units import UNITS, Dimension, Quantity, Unit, UnitError, convert, fold_accents, get_unit

__all__ = [
    'CONTAINER_WORDS',
    'HEBREW_MEASURE_WORDS',
    'MAX_LINE_LENGTH',
    'NOT_UNITS',
    'Confidence',
    'Customary',
    'ParseStatus',
    'ParsedAmount',
    'ParsedLine',
    'amount_word',
    'assumed_parts',
    'parse_ingredient_line',
    'starts_with_measure',
]

MAX_LINE_LENGTH = 500
"""Longer than any ingredient line: such text comes back unparsed without being read."""

Customary = Literal['us', 'uk']
"""Which cup, pint, quart, gallon and fl oz a source means when it names no system."""


class ParseStatus(StrEnum):
    """Whether a line was split into parts, or is kept only as its text, to fix by hand."""

    PARSED = 'parsed'
    UNPARSED = 'unparsed'


class Confidence(StrEnum):
    """How sure a part is; a review highlights anything below HIGH.

    Levels, not a number: the rules know only "read as written", "read with an assumption" and
    "written but not read", and a finer score would claim more than they know.
    """

    HIGH = 'high'  # read as written, or nothing there to read
    MEDIUM = 'medium'  # read with an assumption the text does not state (US cups, a bare count, "T")
    LOW = 'low'  # written but not read: the part is left unset


@dataclass(frozen=True)
class ParsedAmount:
    """An amount read beside the line's own: a dual unit's other amount, or the size of each package."""

    text: str  # as typed: "300 g", "2 1/2 cups"
    quantity: float | None  # a range's high end; None when the number cannot be read
    unit: str  # a canonical unit name from the unit table, or a container as typed ("tub")


_PARTS = ('quantity', 'unit', 'item_size', 'name', 'prep_note', 'optional')


@dataclass(frozen=True, kw_only=True)
class ParsedLine:
    """One ingredient line split into the fields of an ingredient line, with a confidence for each part.

    `quantity_text`, `quantity` and `unit` are what a line saves: the amount as the cook would type it
    ("2 1/2 cups (300 g)"), the number it gives (a range's high end), and a canonical unit name
    ("us_cup") or a package word as typed ("cans"); no unit is a bare count. A part left unset was not
    in the text or could not be read; `confidence` says which. A unit left unset with low confidence
    is not a bare count: a draft with any low part must be fixed by hand before it is saved.
    """

    text: str  # the line exactly as given
    status: ParseStatus
    quantity_text: str | None = None
    quantity: float | None = None
    range_low: float | None = None
    unit: str | None = None
    item_size: ItemSize | None = None
    name: str | None = None
    prep_note: str | None = None
    optional: bool = False
    alternate: ParsedAmount | None = None  # a dual unit's other amount: the "2 1/2 cups" of "(300 g)"
    package_size: ParsedAmount | None = None  # of each package or item: the "14 oz" of "1 (14 oz) can"
    # The amount was read only from a bracket ("cream (200 ml)"), so it says less of whether this is an ingredient line.
    only_in_bracket: bool = False
    # One entry per part in _PARTS; empty for an unparsed line, where nothing was read.
    confidence: dict[str, Confidence] = field(default_factory=dict[str, Confidence])


def parse_ingredient_line(text: str, *, customary: Customary | None = None) -> ParsedLine:
    """Split one ingredient line into its parts; text that cannot be read comes back unparsed, never raised.

    `customary` is which cup, pint, quart, gallon and fl oz the source means, from the source or the
    cook; None leaves an unqualified one US, at medium confidence.
    """
    if len(text) > MAX_LINE_LENGTH or not text.strip():
        return ParsedLine(text=text, status=ParseStatus.UNPARSED)
    try:
        parts = _Parser(text.strip(), customary).parse()
    except (ValueError, ArithmeticError):  # a safety net for untrusted text: no input is known to get here
        parts = None
    if parts is None:
        return ParsedLine(text=text, status=ParseStatus.UNPARSED)
    return ParsedLine(text=text, status=ParseStatus.PARSED, **parts)


def assumed_parts(text: str) -> list[str]:
    """The parts of a line its reading assumes something about, in the parser's order; none for an unparsed line."""
    parsed = parse_ingredient_line(text)
    assumed = [part for part in _PARTS if parsed.confidence.get(part) is Confidence.MEDIUM]
    # "Salt" has no amount because none is written; "juice of half a lemon" has one that was not read.
    if parsed.quantity_text is None and not _says_how_much(text.strip()):
        return [part for part in assumed if part != 'quantity']
    return assumed


def _says_how_much(text: str) -> bool:
    """Whether a line holds a number, in digits or in words, or a word for an amount ("some", "a can of")."""
    return any(char.isnumeric() for char in text) or _HOW_MUCH.search(text) is not None


def starts_with_measure(text: str) -> bool:
    """Whether a line starts with a number and a unit, then more words: "1 cup plus 2 tbsp flour", not "2 cups".

    True of a line whose whole amount `parse_ingredient_line` cannot read, so it can still be told for an ingredient.
    """
    line = text.strip()
    if len(line) > MAX_LINE_LENGTH:
        return False
    parser = _Parser(line, None)
    # The parser's own steps, read from outside the class: this module's helper, not another module's.
    if (read := parser._amount_at(0)) is not None:  # pyright: ignore[reportPrivateUsage]
        return _has_name(line, read[1])
    # "כוס וכף סוכר": one of a Hebrew unit in the singular.
    unit = parser._unit(0)  # pyright: ignore[reportPrivateUsage]
    return unit is not None and line[: unit.end].strip() in _HEBREW_SINGULAR_UNITS and _has_name(line, unit.end)


def amount_word(quantity_text: str | None) -> str | None:
    """The amount word a quantity is, lower case ('pinch' for "a pinch" or "Pinch of"); None for any other text."""
    if quantity_text is None:
        return None
    found = _AMOUNT_WORD_ONLY.fullmatch(' '.join(quantity_text.split()))
    return None if found is None else found.group('word').lower()


# ---- vocabulary ----

# Words that hold or bundle an ingredient, read as a free-text unit ("2 cans", "1 bunch"), which the
# line model allows; they convert to grams only through the ingredient's weight per item.
_PACKAGE_WORDS = frozenset(
    {
        *('can', 'cans', 'tin', 'tins', 'jar', 'jars', 'bottle', 'bottles', 'carton', 'cartons'),
        *('packet', 'packets', 'package', 'packages', 'pack', 'packs', 'bag', 'bags', 'box', 'boxes'),
        *('bunch', 'bunches', 'sprig', 'sprigs', 'head', 'heads', 'stalk', 'stalks', 'slice', 'slices'),
        *('pinch', 'pinches', 'dash', 'dashes'),
        # Hebrew: a can, a packet, a bag, a box, a jar, a bottle, a pinch; singular, construct and plural.
        *('פחית', 'פחיות', 'חבילה', 'חבילת', 'חבילות', 'שקית', 'שקיות', 'קופסה', 'קופסת', 'קופסאות'),
        *('צנצנת', 'צנצנות', 'בקבוק', 'בקבוקים', 'קורט', 'קורטים'),
        # A French or German cup, of no single size (150 to 250 ml): kept as typed, never the US cup (#296).
        *('tasse', 'tasses', 'tassen'),
    }
)
# Hebrew unit words in the singular, which say "one" when no number comes before them ("כוס סוכר": a cup of
# sugar), and may be followed by "וחצי" ("כוס וחצי": a cup and a half).
_HEBREW_SINGULAR_UNITS = frozenset(
    {'כוס', 'כף', 'כפית', 'פחית', 'חבילה', 'חבילת', 'שקית', 'קופסה', 'קופסת', 'צנצנת', 'בקבוק'}
)
# One container, at the start of a line: "1 can", "a large tub", "מיכל קטן". With a metric amount beside it, that amount
# is the line's: a can has no usual size. A tub's words are read only here: alone, "גביע קינוח" may be no amount.
_ONE_CONTAINER = re.compile(
    r'(?P<one>1\s+|an?\s+|one\s+)?(?:(?:extra[- ]large|x-large|xl|small|medium|large)\s+)?'
    r'(?P<word>can|tin|jar|bottle|carton|packet|package|pack|bag|box|tub|container|tasse'
    r'|פחית|חבילה|חבילת|שקית|קופסה|קופסת|צנצנת|בקבוק|מיכל|גביע)'
    r'(?:\s+(?:אחד|אחת|קטן|קטנה|בינוני|בינונית|גדול|גדולה))*(?=\s)',
    re.IGNORECASE,
)
# One container's size right after its count, with no bracket: "1 x 400 g can", "a 400 g tin".
_ONE_OF_SIZE = re.compile(r'(?P<one>1|an?|one)\s*(?:[x×]\s*|(?<=\s))(?=\d)', re.IGNORECASE)
# Several containers, or one, at the start of a name: "cans tomatoes (400 g)".
_CONTAINER_NAMES = _PACKAGE_WORDS | {'tub', 'tubs', 'container', 'containers', 'מיכל', 'מיכלים', 'גביע', 'גביעים'}
# After one of these an amount is not the name's own: "1 can beans in 100 ml".
_BEFORE_OTHER_AMOUNTS = frozenset({'in', 'into', 'with', 'at', 'by', 'per', 'each', 'x', '×'})
# "And a half", "and a quarter", after a unit ("כוס ורבע": a cup and a quarter) or before it ("2 ורבע כוסות").
_AND_A_PART = re.compile(
    r'\s+ו\s*[-–־]?\s*(?P<part>חצי|רבע|שליש|שלושת\s+רבעי|שני\s+שלישי?|\d+[/\u2044]\d+|[¼½¾⅓⅔])(?![^\W_])'
)
# Words asking for a portion of another recipe ("1 Recipe Chocolate Cake", "½ batch Ganache"): read as a free-text
# unit, so the name left is the recipe's title for the draft to offer. Assumed (the word could be part of a name),
# so the unit and name are medium. Saving stores them as a sub-recipe multiple (`recipe.is_multiple_unit`).
_MULTIPLE_WORDS = frozenset({'recipe', 'recipes', 'batch', 'batches'})
# Unit table aliases that are no unit at the start of a line: "1 egg" and "3 egg yolks" are a bare
# count of the ingredient, and "6 whole cloves" the spice.
_NOT_UNITS = frozenset({'egg', 'eggs', 'whole', 'item', 'items'})
CONTAINER_WORDS = _CONTAINER_NAMES
"""Words that hold or bundle an ingredient ("tins", "מיכל"): after a number, part of the amount."""
NOT_UNITS = _NOT_UNITS
"""Unit table aliases that are the ingredient after a number ("3 egg yolks", "6 whole cloves"), no unit."""
# A one-letter T or t is the cook's shorthand for a tablespoon or a teaspoon, told apart only by case,
# so it is matched by case (`SHORTHAND_UNITS`) and read at medium confidence: the two differ threefold.
# Table units a recipe may mean something else by: a bare "oz" before a liquid is often fluid ounces,
# "cl" is shorthand for a clove as well as a centilitre, and "cs" for a case. Read, but at medium confidence.
_AMBIGUOUS_ALIASES = frozenset({'oz', 'ounce', 'ounces', 'cl', 'gr', 'cs', 'cas', 'cac'})
# "gr" is a gram from this many up; "2 gr. onions" are as likely green.
_LEAST_GR = 5
_QUALIFIERS = frozenset({'us', 'uk', 'imperial'})

_SIZE = re.compile(r'\s*(extra[- ]large|x-large|xl|small|medium|large)(?![\w-])', re.IGNORECASE)
_SIZES = {'small': ItemSize.S, 'medium': ItemSize.M, 'large': ItemSize.L}  # any other size word is XL
# A name-first line's name ending in a size word, which sizes the count after it: "Egg Yolks Large 4".
_NAME_ENDING_IN_SIZE = re.compile(r'\s(extra[- ]large|x-large|xl|small|medium|large)$', re.IGNORECASE)
# A name ending in one of these is tied to the amount after it ("Zest of 2 lemons", "Juice from 1 lime").
_TYING_WORDS = frozenset({'of', 'from', 'for', 'to', 'about', 'approx', 'approx.', 'approximately', 'and', 'or'})

# One word of a unit name; a unit name is at most three ("us fl oz", "c. à soupe").
_WORD = re.compile(rf'\s*({UNIT_NAME_WORD})')
_MAX_UNIT_WORDS = 3

# An amount that is no number: "a pinch of", "pinch of", "a handful".
_AMOUNT_WORDS = ('pinch', 'dash', 'handful', 'splash', 'knob', 'drizzle', 'קורט')
_FREE_AMOUNT = re.compile(
    rf'(?P<amount>(?:an?\s+)?(?P<word>{"|".join(_AMOUNT_WORDS)}))(?:\s+of\b|(?=\s))', re.IGNORECASE
)
# A saved quantity that is only such an amount: "a pinch", "pinch of".
_AMOUNT_WORD_ONLY = re.compile(rf'(?:an?\s+)?(?P<word>{"|".join(_AMOUNT_WORDS)})(?:\s+of)?', re.IGNORECASE)
# A line without digits that still says how much, though no amount was read from it. A measure alone is not enough,
# since it may be the food ("lemon slices", "ground cloves"): it needs an article or "of", or, for a weight or a
# volume, to start the line ("Cup sugar": its number was lost). "Half and half" and "five spice" are foods.
_WEIGHTS_AND_VOLUMES = '|'.join(
    re.escape(name)
    for unit in UNITS.values()
    if unit.dimension is not Dimension.COUNT
    for name in (unit.name, *unit.aliases)
    if len(name) > 1
)
_FREE_WORDS = '|'.join(_AMOUNT_WORDS)
_HOW_MUCH = re.compile(
    r'(?<![^\W_])(?:'
    r'(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)(?![\s-]+spices?\b)'
    r'|(?<!and[\s-])half(?![\s-]and[\s-]half)|quarter|thirds?|dozen|couple|few|several|some|a\s(?:little|bit|lot)'
    rf'|(?:^|of\s)an?|an?\s(?:[^\W\d_]+\s)?(?:{_FREE_WORDS})'
    rf'|(?:{_FREE_WORDS}|{"|".join(sorted(_PACKAGE_WORDS))}|cloves?|pieces?|sticks?|{_WEIGHTS_AND_VOLUMES})\sof'
    rf'|^(?:{_WEIGHTS_AND_VOLUMES})(?!\scake)'
    # Hebrew: half, quarter, third, one to three, a little, a few; a preposition is written onto the word.
    r'|[ובהלמש]?(?:חצי|רבע|שליש|אחד|אחת|שני|שתי|שלוש|שלושה|מעט|קצת|כמה)'
    r')(?![^\W_])',
    re.IGNORECASE,
)
# Said in place of an amount: "salt, to taste", "oil, as needed".
_UNMEASURED = ('to taste', 'as needed')
# Right after an amount, another is added or offered: "1 cup plus 2 tbsp", "2 or 3", "2 to about 3".
# Hebrew: או (or), עד (to), ועוד (plus).
# French: à (to), before a number.
_COMPOUND = re.compile(r'\s*(?:[-–—+&]|(?:to|or|and|plus|או|עד|ועוד)\b|(?:à|a\u0300)\s*\d)', re.IGNORECASE)
# After the leading number: a space, a glued unit ("200g"), a bracket, a times sign or the end. "2% milk",
# "1, 2 eggs" and "2-inch" start with no amount this parser can read.
_AFTER_NUMBER = re.compile(r'$|[\s(×]|[^\W\d_]')
# Hebrew's "and" is a prefix: "1 ק"ג ו-200 גרם" is 1 kg and 200 g, "כוס ו-2 כפות" a cup and 2 tablespoons.
_HEBREW_AND = re.compile(r'\s*ו\s*[-–־]?')
# An amount taken off or added after the first, or after the name: "1 cup less 2 tbsp", "1 cup flour plus 2 tbsp".
_ADDS = re.compile(r'(?<![^\W_])(?:plus|minus|less|ועוד|פחות)(?![\w-])|\+', re.IGNORECASE)
# A number `leading_amount` does not read before a unit: "2-oz", "two oz", "half an oz".
_SPELLED_NUMBER = re.compile(
    r'\s*(?:\d+(?:[./]\d+)?-'
    r'|(?:half(?:\s+an?)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+)',
    re.IGNORECASE,
)
_PACKAGE_TIMES = re.compile(r'\s*[x×]\s*', re.IGNORECASE)
_OPENING = re.compile(r'\s*\(')
# A slash after the number with a space before it: "1 / 2 cup" is a spaced fraction, not 1.
_SPACED_SLASH = re.compile(r'\s*/')
# "of" between the amount and the name. The foreign one ("de miel", "d'huile") is dropped only after a unit those
# languages write too: "1 lb de Cecco pasta" and "2 d'anjou pears" keep their names.
_OF = re.compile(r'(?:of|של)\s+', re.IGNORECASE)
_FOREIGN_OF = re.compile(FOREIGN_OF)
_FOREIGN_UNIT_WORDS = frozenset({'tasse', 'tasses', 'tassen'})
# A one-letter "C" for a unit, which after a name may be degrees Celsius ("Oven 180 C").
_CAPITAL_C = re.compile(r'(?<![^\W\d_])C(?![^\W\d_])')
# Between a name and the amount after it: "Flour - 2 cups", "Flour: 2 cups".
_NAME_SEPARATORS = ' -–—:'
# A verb alone before an amount is a step, not an ingredient: "Add 1 cup", "Reserve 1 cup".
_INSTRUCTION_VERBS = frozenset(
    {
        *('add', 'reserve', 'use', 'mix', 'stir', 'pour', 'whisk', 'beat', 'fold', 'bake', 'heat', 'combine'),
        *('measure', 'set aside', 'take', 'remove', 'transfer', 'sift', 'melt', 'keep', 'save', 'divide', 'cook'),
        *('boil', 'simmer', 'chill', 'cool', 'freeze', 'drizzle', 'sprinkle', 'top', 'spread', 'whip'),
    }
)
# "The", which a step says of an ingredient ("Pour over the cream (200 ml)") and a list does not.
_STEP_ARTICLES = frozenset({'the', 'את', 'ואת'})
# A cup written with one letter, which in a bracket may as well be degrees: "oven (180 c)".
_ONE_LETTER_CUP = re.compile(r'(?<![^\W\d_])c\.?$', re.IGNORECASE)
# Between two ways of saying one amount in a bracket: "(14.6 oz / 423 g)", "(1 lb or 450 g)".
_SAME_AGAIN = re.compile(r'\s*(?:[/,=]|(?:or|או)(?![^\W_]))\s*', re.IGNORECASE)
# How full a measure is (#384): "1 heaped tbsp", and in Hebrew after the spoon, "כף גדושה" (a heaped spoon), "כפיות
# שטוחות" (level teaspoons). The amount is read past the word, which goes to the note so nothing written is lost. A
# line still unread without it ("1 heaped tbsp", "1 heaped tbsp, sugar") stays unparsed, as "1 cup, packed sugar" does.
_MEASURE_WORD = re.compile(r'\s*(heaped|heaping|level|rounded|scant|generous)\s+', re.IGNORECASE)
HEBREW_MEASURE_WORDS = frozenset(
    {'גדוש', 'גדושה', 'גדושים', 'גדושות', 'שטוח', 'שטוחה', 'שטוחים', 'שטוחות', 'מחוק', 'מחוקה', 'מחוקים', 'מחוקות'}
)
"""Hebrew words after a spoon or cup saying how full it is: heaped (גדוש), level (שטוח, מחוק), in each form."""
_HEBREW_MEASURE_WORD = re.compile(rf'\s+({"|".join(sorted(HEBREW_MEASURE_WORDS, key=len, reverse=True))})(?=\s|$)')

# Words that mark a line optional, alone in brackets or as a piece of the note: English and Hebrew.
_OPTIONAL_WORDS = frozenset({'optional', 'לא חובה', 'אופציונלי', 'אופציונאלי', 'רשות'})
# "X או Y": an alternative to the ingredient (#181), kept in the note.
_HEBREW_OR = re.compile(r'\s+(?=או\s)')


@dataclass(frozen=True)
class _UnitRead:
    """A unit word read from the line."""

    stored: str  # what the line stores: a canonical unit name, or a package word as typed
    unit: Unit | None  # None for a package word
    end: int
    assumed: bool = False  # US by rule, or a one-letter T/t: read at medium confidence
    few_is_green: bool = False  # "gr": a gram, or in a small count ("2 gr. onions") perhaps "green"
    uk_twin: Unit | None = None  # the UK unit an unqualified US one may be, when no one said which


@dataclass(frozen=True)
class _Amount:
    """An amount with a table unit read from the line."""

    text: str
    unit: _UnitRead
    quantity: float | None
    is_range: bool
    said_twice: bool = False  # the metric one of a bracket's two: "(14.6 oz / 423 g)"


@dataclass
class _Lead:
    """What the start of a line holds: the amount, then an item size; `end` is where the name starts."""

    quantity_text: str | None = None
    has_number: bool = False
    unit: _UnitRead | None = None
    size: ItemSize | None = None
    package: ParsedAmount | None = None
    first: _Amount | None = None
    dual: _Amount | None = None
    dual_in_brackets: bool = False
    size_unread: bool = False
    implied: float | None = (
        None  # the amount a Hebrew unit word says with no number: 1, or 1.5 with "וחצי", 1.25 with "ורבע"
    )
    end: int = 0


class _Parts(TypedDict):
    """A read line's fields as `_Parser` gives them: a ParsedLine's, but for its text and status."""

    quantity_text: str | None
    quantity: float | None
    range_low: float | None
    unit: str | None
    item_size: ItemSize | None
    name: str
    prep_note: str | None
    optional: bool
    alternate: ParsedAmount | None
    package_size: ParsedAmount | None
    confidence: dict[str, Confidence]
    only_in_bracket: NotRequired[bool]  # set only by the readings that take the amount from a bracket


class _Parser:
    """One parse of one stripped line, left to right: amount, item size, name, note."""

    def __init__(self, line: str, customary: Customary | None, *, measure_word_read: bool = False) -> None:
        self.line = line
        self.customary: Customary | None = customary
        self.measure_word_read = measure_word_read  # one is read at most: "כף גדושה גדושה" keeps the second

    def parse(self) -> _Parts | None:
        """The parts of the line, or None when it cannot be read without a guess."""
        if not self.measure_word_read and (measured := self._without_measure_word()) is not None:
            line, word = measured
            parts = _Parser(line, self.customary, measure_word_read=True).parse()
            if parts is not None:
                parts['prep_note'] = ', '.join(note for note in (word, parts['prep_note']) if note)
            return parts
        if (container := self._one_container()) is not None:
            return container
        lead = self._lead()
        if lead is None:
            return None
        if lead.quantity_text is None and (name_first := self._name_first()) is not None:
            return name_first
        if lead.quantity_text is None and (bracketed := self._only_in_bracket()) is not None:
            return bracketed
        rest, optional, notes = _take_optional(self.line[lead.end :])
        name, note = _split_top_level_comma(rest)
        note, note_optional = _drop_optional_pieces(note)
        name = name.strip()

        # A bracket closing the name: an amount restated ("1 cup buttermilk (240 ml)"), or a note ("(softened)").
        if (trailing := _trailing_bracket(name)) is not None:
            start, inner = trailing
            restated = self._restated(lead, inner)
            if restated is not None:
                lead.dual, lead.dual_in_brackets = restated, True
                lead.quantity_text = f'{lead.quantity_text} ({restated.text})'
            else:
                notes.insert(0, inner.strip())
            name = name[:start].rstrip()
        if note is not None and note.strip():
            notes.append(note.strip())
        if lead.quantity_text is not None:
            name = _without_of(name, lead.unit)
        if lead.first is not None and self._added_in_name(lead.first.unit, name):
            return None  # "1 cup flour plus 2 tbsp"
        name, alternative = _split_alternative(name)
        if alternative is not None:
            notes.insert(0, alternative)
            alternative_named = True
        else:
            alternative_named = False
        if lead.quantity_text is None:
            name, notes, lead.quantity_text = _unmeasured(name, notes)
        if not name or name.endswith(':'):
            return None  # no ingredient, or a heading ("For the frosting:")
        parts = self._parts(lead, name, notes, optional or note_optional)
        if alternative_named:
            # "מים או חלב": the name is one of two, so a match to it (and its diet tags) is for the cook to confirm.
            parts['confidence']['name'] = Confidence.MEDIUM
        return parts

    def _without_measure_word(self) -> tuple[str, str] | None:
        """The line without the word saying how full its measure is, and the word ("heaped"); None without one.

        Only between an amount and a table unit ("1 heaped tbsp"), or right after a Hebrew spoon or cup ("כף גדושה").
        """
        line = self.line
        number = leading_amount(line)
        pos = 0 if number is None else number.end
        if number is not None and (word := _MEASURE_WORD.match(line, pos)) is not None:
            unit = self._unit(word.end())
            if unit is not None and unit.unit is not None:
                return f'{line[:pos]} {line[word.end() :]}', word.group(1)
        unit = self._unit(pos)
        if unit is not None and unit.unit is not None and unit.unit.system == 'il':
            if (word := _HEBREW_MEASURE_WORD.match(line, unit.end)) is not None:
                return line[: unit.end] + line[word.end() :], word.group(1)
        return None

    def _lead(self) -> _Lead | None:
        """The amount and item size the line starts with; None when it starts with an amount it can't read."""
        line = self.line
        if (free := _FREE_AMOUNT.match(line)) is not None:
            return _Lead(quantity_text=free.group('amount'), end=free.end())
        number = leading_amount(line)
        if number is None:
            return self._hebrew_unit_lead()
        pos = number.end
        if not _AFTER_NUMBER.match(line, pos) or _COMPOUND.match(line, pos) or _SPACED_SLASH.match(line, pos):
            return None
        if _AND_A_PART.match(line, pos):
            return None  # "2 ורבע כוסות": saving would read it as 2
        lead = _Lead(has_number=True)
        lead.package, pos = self._package(pos)
        size_written = _SIZE.match(line, pos) is not None
        if lead.package is not None:
            lead.unit = self._unit(pos, packages_only=True)
        elif self._size_at(pos) is None:
            lead.unit = self._unit(pos)
        if lead.unit is not None and lead.unit.few_is_green and (_quantity(line[:pos], None) or 0) < _LEAST_GR:
            lead.unit = None
        if lead.unit is not None and not _has_name(line, lead.unit.end):
            if lead.unit.unit is None or lead.unit.unit.dimension is not Dimension.COUNT:
                return None  # "2 cups": no ingredient
            lead.unit = None  # "3 cloves" is the spice, counted
        if lead.unit is not None:
            pos = lead.unit.end
        if number.low_unit is not None and not self._same_unit(number.low_unit, lead.unit):
            return None  # "1 cup to 2 tbsp": the ends are in different units
        if lead.unit is not None and lead.unit.unit is not None:
            compound = compound_amount(line, lead.unit.stored)
            if compound is not None and compound.unit == lead.unit.unit:
                pos = compound.end  # "1 lb 2 oz": one amount
            else:
                compound = None
            text = line[:pos]
            lead.first = self._amount_of(text, lead.unit, is_range=range_low_end(text) is not None)
            lead.dual, dual_end, lead.dual_in_brackets = self._dual(lead.first, pos)
            pos = dual_end
            if lead.dual is None and compound is None:
                if (again := self._said_again(lead.first, pos)) is None:
                    return None
                lead.dual, pos = again
        if _COMPOUND.match(line, pos) or self._amount_continues(lead.unit, pos):
            return None  # "1 cup plus 2 tbsp", "1 lb 200 g": neither amount alone is the quantity
        lead.quantity_text = self._amount_text(pos)
        if lead.unit is None and lead.package is None and (size := self._size_at(pos)) is not None:
            lead.size = _SIZES.get(size.group(1).lower(), ItemSize.XL)
            pos = size.end()
        # A size word left unread ("1 large can": it sizes the can) is written but not read.
        lead.size_unread = size_written and lead.size is None
        lead.end = pos
        return lead

    def _name_first(self) -> _Parts | None:
        """A line written name first, "Heavy Cream 2 cups (475ml)": read as "2 cups (475ml) Heavy Cream" would be.

        Only when everything after the name is one amount with a unit or an item size, then brackets of notes; a
        name with a digit ("7up 2 cups"), a percentage ("Chocolate 70%") or words after the amount ("Flour 2 cups
        sifted") leave the line as it was. Three shapes scanned pages print are read too: a number glued to the
        name with a unit after it ("Cake Flour1 Cup"), a size word before the count ("Egg Yolks Large 4"), and a
        line closed by one bracketed metric figure (`_metric_bracket`). The order is an assumption the text does
        not state: the amount, unit, size and name are at most medium.
        """
        start = next((index for index, char in enumerate(self.line) if char.isnumeric()), None)
        if start is None or start == 0:
            return None
        # "Cake Flour1 Cup": a number glued to the name is read only when a unit follows it (`_read_name_first`).
        glued = not self.line[start - 1].isspace()
        if glued and not self.line[start - 1].isalpha():
            return None
        # A separator between the name and the amount ("Flour - 2 cups", "Flour: 2 cups") is neither's.
        name, tail = self.line[:start].strip().rstrip(_NAME_SEPARATORS).rstrip(), self.line[start:]
        if not any(char.isalpha() for char in name) or name.casefold() in _INSTRUCTION_VERBS:
            return None  # no name, or a step ("Add 1 cup", "Reserve 1 cup")
        if _SIZE.fullmatch(name):
            return None  # "Large 4 (72g)": a size word alone names nothing
        parts = self._read_name_first(name, tail, glued=glued)
        if parts is None and not glued:
            parts = self._size_before_count(name, tail)
        if parts is None and not glued:
            parts = self._metric_bracket(name, tail)
        if parts is None:
            return None
        confidence = parts['confidence']
        _assume(confidence, 'quantity', 'unit', 'name', *(('item_size',) if parts['item_size'] is not None else ()))
        return parts

    def _read_name_first(self, name: str, tail: str, *, glued: bool = False, sized: bool = False) -> _Parts | None:
        """The parts of `tail` read as the amount of `name`, when it is wholly one amount, then bracketed notes.

        `glued`: the tail was glued to the name, so only a table unit after its number says the number is not the
        name's. `sized`: the tail had a size word moved in after its count, so it must be read as that size.
        """
        # The name after the amount, so the amount is read as at the start of a line; it must end inside the tail.
        lead = _Parser(f'{tail} {name}', self.customary)._lead()
        if lead is None or lead.quantity_text is None or lead.end > len(tail):
            return None
        if lead.unit is None and lead.size is None:
            return None  # "Eggs 2": a bare count after a name could be anything
        if glued and (lead.unit is None or lead.unit.unit is None):
            return None  # "Egg Yolks4": with no unit after it, a glued number may be the name's own
        if sized and lead.size is None:
            return None
        if _CAPITAL_C.search(tail[: lead.end]):
            return None  # "Oven 180 C": a capital C after a name is as likely Celsius as a cup
        rest = tail[lead.end :]
        brackets = _top_level_brackets(rest)
        bounds = [0, *(edge for pair in brackets for edge in pair), len(rest)]
        if any(rest[bounds[i] : bounds[i + 1]].strip() for i in range(0, len(bounds), 2)):
            return None  # words, or a bracket left open, after the amount: the tail is not wholly an amount
        notes = [rest[at + 1 : end - 1].strip() for at, end in brackets]
        sizes = [note for note in notes if (size := self._whole_amount(note)) is not None and _is_one_metric(size)]
        others = [note for note in notes if note and note not in sizes]
        sized_name = ' '.join([tail[: lead.end].strip(), name, *(f'({size})' for size in sizes)])
        if (container := _Parser(', '.join([sized_name, *others]), self.customary)._one_container()) is not None:
            return container  # "Tomatoes 1 can (400 g)"
        reordered = ', '.join([f'{tail[: lead.end].strip()} {name}', *(note for note in notes if note)])
        return _Parser(reordered, self.customary).parse()

    def _size_before_count(self, name: str, tail: str) -> _Parts | None:
        """A size word closing the name before a count, "Egg Yolks Large 4 (72g)", read as "Egg Yolks 4 Large (72g)"."""
        size = _NAME_ENDING_IN_SIZE.search(name)
        number = leading_amount(tail)
        if size is None or number is None:
            return None
        short = name[: size.start()].rstrip().rstrip(_NAME_SEPARATORS).rstrip()
        if not any(char.isalpha() for char in short):
            return None  # "Large 4": the size word is all the name there is
        moved = f'{tail[: number.end]} {size.group(1)}{tail[number.end :]}'
        return self._read_name_first(short, moved, sized=True)

    def _metric_bracket(self, name: str, tail: str) -> _Parts | None:
        """A name-first line closed by one bracketed metric weight or volume: that figure is the amount.

        "Granulated Sugar ½ cup +2 Tablespoons (125g)" is 125 g of Granulated Sugar, whatever the amount before the
        bracket says (two amounts added, a prep word); that text is kept in the note, never summed or read. Only one
        bracket, holding one number with a metric weight or volume unit; a name ending in a word that ties it to
        the amount ("Zest of 2 lemons (10g)") is left as it was, since the amount is part of what it names.
        """
        tail = tail.rstrip()
        trailing = _trailing_bracket(tail)
        if trailing is None:
            return None
        open_at, inner = trailing
        before = tail[:open_at].strip()
        if not before or '(' in before or ')' in before:
            return None  # nothing before the bracket, or another bracket: which figure is the amount is a guess
        if name.split()[-1].casefold() in _TYING_WORDS:
            return None
        if '%' in before:
            return None  # "Chocolate 70% (100g)", "Milk 2% 1 cup": the percentage is the name's
        folded = ' '.join(name.casefold().split())
        if any(folded == verb or folded.startswith(f'{verb} ') for verb in _INSTRUCTION_VERBS):
            return None  # a step: "Whisk in 2 eggs (100g)"
        amount = self._whole_amount(inner)
        if amount is None or not _is_one_metric(amount):
            return None
        return _Parser(f'{amount.text} {name}, {before}', self.customary).parse()

    def _one_container(self) -> _Parts | None:
        """One can, tub or other container with its metric amount: "1 can tomatoes (400 g)" is 400 g of tomatoes.

        Wherever the bracket stands ("1 (400 g) can tomatoes"), or with none, after the count ("1 x 400 g can") or at
        the end ("מיכל שמנת 250 מ"ל"). None for several, for any other amount, or for two of them. The container stays
        in the amount's text; amount and unit are medium, and with no count before the container so is the name. An
        English one with neither a count nor an "of" may be the food's own word ("pack choi"), so it is not read here.
        """
        brackets = [
            (start, end, amount)
            for start, end in _top_level_brackets(self.line)
            if (amount := self._whole_amount(self.line[start + 1 : end - 1])) is not None and _is_one_metric(amount)
        ]
        if len(brackets) > 1:
            return None
        line, amount = self.line, None
        if brackets:
            [(start, end, amount)] = brackets
            line = _without_bracket(line.removesuffix('.') if line.endswith(').') else line, start, end)
        elif (count := _ONE_OF_SIZE.match(line)) is not None and self._number_ends_by(count.end('one')):
            amounts, end = self._amounts_at(count.end())
            amount = _the_metric_one(amounts)
            if amount is None or not _is_one_metric(amount):
                return None
            line = f'{count["one"]} {line[end:].lstrip()}'
        if (container := _ONE_CONTAINER.match(line)) is None:
            return None
        rest = line[container.end() :].strip()
        word = container['word'].casefold()
        if container['one'] is None and word.isascii() and word != 'tasse' and _OF.match(rest) is None:
            return None
        after_name = amount is None
        if after_name:
            if (found := _Parser(rest, self.customary)._metric_after_name()) is None:
                return None
            amount, rest = found
        if container['one'] is None and not _STEP_ARTICLES.isdisjoint(rest.casefold().split()):
            return None  # "Can the peaches (400 g)"
        if _ADDS.search(rest):
            return None  # "1 can beans plus 2 tbsp oil (400 g)": of which, or of both?
        parts = self._amount_then_name(amount, rest)
        if parts is None or parts['quantity'] is None:
            return None
        text = container.group().strip()
        parts['quantity_text'] = f'{text} ({amount.text})'
        parts['alternate'] = ParsedAmount(text, 1.0, container['word'])
        if container['one'] is None or after_name:
            _assume(parts['confidence'], 'name')
        # "1" and a lone "פחית" say one, as before a line without a bracket; "a can" and "מיכל" are not read there.
        said = (container['one'] or '').strip() == '1' or container['word'] in _HEBREW_SINGULAR_UNITS
        parts['only_in_bracket'] = not (said or after_name)
        return parts

    def _number_ends_by(self, pos: int) -> bool:
        """Whether the line's leading number is no longer than `pos`: "1" alone, not the "1" of "1 1/2 kg"."""
        number = leading_amount(self.line)
        return number is None or number.end <= pos

    def _metric_after_name(self) -> tuple[_Amount, str] | None:
        """A name, then its one metric amount, then only brackets, "butter, 50 g (soft)": the amount, and the rest.

        Only a comma or a dash may stand between; not "potatoes, cut into 50 g" or "beans in 100 ml".
        """
        start = next((index for index, char in enumerate(self.line) if char.isnumeric()), None)
        if not start or not self.line[start - 1].isspace() or (read := self._amount_at(start)) is None:
            return None
        amount, end = read
        name, after = self.line[:start].rstrip(_NAME_SEPARATORS + ','), self.line[end:].strip()
        if not name or ',' in name or name.split()[-1].casefold() in _TYING_WORDS | _BEFORE_OTHER_AMOUNTS:
            return None
        if not _is_one_metric(amount) or (after and _trailing_bracket(after) != (0, after[1:-1])):
            return None
        return amount, f'{name} {after}'.strip()

    def _amount_then_name(self, amount: _Amount, rest: str) -> _Parts | None:
        """The parts of a bracket's amount put before the rest of its line, the amount and unit at most medium."""
        # "yeast (2 gr)": in a bracket a small "gr" is no "green" of the name's.
        text = re.sub(r'gr\.?$', 'g', amount.text, flags=re.IGNORECASE) if amount.unit.few_is_green else amount.text
        parts = _Parser(f'{text} {rest}', self.customary).parse()
        if parts is not None:
            parts['quantity_text'] = amount.text
            _assume(parts['confidence'], 'quantity', 'unit')
        return parts

    def _only_in_bracket(self) -> _Parts | None:
        """A line whose only amount fills a bracket, "cream (200 ml)": read as "200 ml cream" would be.

        Wherever the bracket stands; None when it holds anything else, or the rest of the line says how much too, in
        any words, or reads as a step. That the bracket is the whole amount is assumed, so amount and unit are medium.
        """
        found = next(
            (
                (start, end, amount)
                for start, end in _top_level_brackets(self.line)
                if (amount := self._whole_amount(self.line[start + 1 : end - 1])) is not None
            ),
            None,
        )
        if found is None:
            return None
        start, end, amount = found
        if amount.unit.stored.endswith('_cup') and _ONE_LETTER_CUP.search(amount.text):
            return None  # "hot oven (180 C)"
        rest = _without_bracket(self.line, start, end)
        words = rest.casefold().split()
        if not words or words[0] in _INSTRUCTION_VERBS or not _STEP_ARTICLES.isdisjoint(words):
            return None
        if rest[-1] in '.!?:' or _SIZE.fullmatch(rest):
            return None  # a sentence, a heading, or a size that names nothing
        if _says_how_much(rest) or any(leading_amount(word) is not None for word in words):
            return None
        if any(phrase in ' '.join(words) for phrase in _UNMEASURED):
            return None  # "salt (5 g), to taste"
        parts = self._amount_then_name(amount, rest)
        if parts is not None:
            parts['only_in_bracket'] = True
            if _ONE_CONTAINER.match(rest) is not None or words[0] in _CONTAINER_NAMES:
                _assume(parts['confidence'], 'name')  # "can tomatoes (400 g)": a can, or the food's own word
        return parts

    def _hebrew_unit_lead(self) -> _Lead | None:
        """A line starting with a Hebrew unit word in the singular is one of it ("כוס סוכר"), or 1½ ("כוס וחצי")."""
        unit = self._unit(0)
        if unit is None or self.line[: unit.end].strip() not in _HEBREW_SINGULAR_UNITS:
            return _Lead()
        end, implied = unit.end, 1.0
        if (part := _AND_A_PART.match(self.line, end)) is not None:
            fraction = _quantity(part['part'], None)
            if fraction is None or self._unit(part.end()) is not None:
                return None  # "כוס ורבע ליטר": the part is of another unit
            end, implied = part.end(), 1 + fraction
        if not _has_name(self.line, end):
            return _Lead()
        lead = _Lead(has_number=True, unit=unit, implied=implied)
        text = self.line[:end]
        if unit.unit is not None:
            lead.first = _Amount(text.strip(), unit, implied, is_range=False)
            lead.dual, end, lead.dual_in_brackets = self._dual(lead.first, end)
            if lead.dual is None:
                if (again := self._said_again(lead.first, end)) is None:
                    return None
                lead.dual, end = again
        if _COMPOUND.match(self.line, end) or self._amount_continues(unit, end):
            return None  # "כוס או שתיים": a cup or two, neither alone the quantity
        lead.quantity_text = self._amount_text(end)
        lead.end = end
        return lead

    def _size_at(self, pos: int) -> re.Match[str] | None:
        """The item size word at `pos`, if it sizes the food: a size before a unit sizes the can, so is none."""
        size = _SIZE.match(self.line, pos)
        return size if size is not None and self._unit(size.end()) is None else None

    def _parts(self, lead: _Lead, name: str, notes: list[str], optional: bool) -> _Parts:
        """The parsed line's fields, with each part's confidence."""
        confidence: dict[str, Confidence] = dict.fromkeys(_PARTS, Confidence.HIGH)
        chosen, alternate, agree = _choose(lead.first, lead.dual, lead.dual_in_brackets)
        bracket_wins = not agree and _bracket_outranks(lead)
        if bracket_wins:
            assert lead.first is not None  # `_bracket_outranks` holds only when there is a first amount
            chosen, agree = lead.dual, True
            alternate = ParsedAmount(lead.first.text, lead.first.quantity, lead.first.unit.stored)
        unit: str | None = None
        if not agree:
            confidence['unit'] = Confidence.LOW
        elif chosen is not None:
            unit = chosen.unit.stored
            if chosen.unit.assumed:
                confidence['unit'] = Confidence.MEDIUM
        elif lead.unit is not None:
            unit = lead.unit.stored  # a package word, or a recipe's multiple
            if lead.unit.assumed:
                confidence['unit'] = confidence['name'] = Confidence.MEDIUM
        if lead.has_number and lead.unit is None and lead.size is None:
            # A bare count, assumed: the name's first word may be a unit this parser does not know.
            confidence['unit'] = confidence['name'] = Confidence.MEDIUM
        if any(char.isdigit() for char in name):
            confidence['name'] = Confidence.MEDIUM  # an amount may be left in the name

        if lead.size_unread:
            confidence['item_size'] = Confidence.LOW
        quantity = range_low = None
        if lead.has_number and agree:
            quantity = _quantity(lead.quantity_text, unit)
            if quantity is None and lead.implied is not None and (chosen is None or chosen is lead.first):
                quantity = lead.implied  # said by the unit word, not by a number saving would read
            if quantity is not None and quantity_text_problem(lead.quantity_text, quantity, unit) is not None:
                # What saving would refuse, such as a range's bracket disagreeing with its high end
                # ("1-2 cups (250 ml)"): the amounts disagree, so neither is claimed.
                agree, quantity, unit, alternate = False, None, None, None
                confidence['unit'] = Confidence.LOW
            low = range_low_end(lead.quantity_text)
            range_low = None if low is None or math.isnan(low) else low
        if lead.has_number and quantity is None:
            confidence['quantity'] = Confidence.LOW
        elif lead.quantity_text is None:
            confidence['quantity'] = Confidence.MEDIUM  # no amount at all: perhaps a dropped number
        if bracket_wins:
            _assume(confidence, 'quantity', 'unit')

        return {
            'quantity_text': lead.quantity_text,
            'quantity': quantity,
            'range_low': range_low,
            'unit': unit,
            'item_size': lead.size,
            'name': name,
            'prep_note': ', '.join(notes) or None,
            'optional': optional,
            'alternate': alternate,
            'package_size': lead.package,
            'confidence': confidence,
        }

    # ---- units and amounts ----

    def _unit(self, pos: int, *, packages_only: bool = False) -> _UnitRead | None:
        """The unit word(s) at `pos`, longest first ("fl oz" before "fl"); None if there are none."""
        words: list[str] = []
        ends: list[int] = []
        for _ in range(_MAX_UNIT_WORDS):
            match = _WORD.match(self.line, ends[-1] if ends else pos)
            if match is None:
                break
            words.append(match.group(1))
            ends.append(match.end())
        for count in range(len(words), 0, -1):
            typed, end = ' '.join(words[:count]), ends[count - 1]
            read = None
            if not packages_only and not is_foreign_letter(typed, self.line, end):
                read = self._table_unit(typed, end) if is_whole_unit_name(typed, self.line, end) else None
            if read is None and typed.lower() in _PACKAGE_WORDS:
                read = _UnitRead(typed, None, end)
            if read is None and not packages_only and typed.lower() in _MULTIPLE_WORDS:
                read = _UnitRead(typed, None, end, assumed=True)
            if read is not None:
                return read
        return None

    def _table_unit(self, typed: str, end: int) -> _UnitRead | None:
        """The unit table's unit for `typed`, US or UK as the source says; None if it names none."""
        if (shorthand := typed.removesuffix('.')) in SHORTHAND_UNITS:
            return _UnitRead(SHORTHAND_UNITS[shorthand], UNITS[SHORTHAND_UNITS[shorthand]], end, assumed=True)
        key = ' '.join(typed.lower().replace('.', ' ').split())
        if key in _NOT_UNITS:
            return None
        try:
            unit = UNITS[UNLISTED_ALIASES[key]] if key in UNLISTED_ALIASES else get_unit(typed)
        except UnitError:
            return None
        twin = UNITS.get('uk_' + unit.name.removeprefix('us_')) if unit.name.startswith('us_') else None
        if twin is None or key.split()[0] in _QUALIFIERS or self.customary == 'us':
            return _UnitRead(
                unit.name, unit, end, assumed=fold_accents(key) in _AMBIGUOUS_ALIASES, few_is_green=key == 'gr'
            )
        if self.customary == 'uk':
            return _UnitRead(twin.name, twin, end)
        return _UnitRead(unit.name, unit, end, assumed=True, uk_twin=twin)

    def _same_unit(self, typed: str, unit: _UnitRead | None) -> bool:
        """Whether a range's low-end unit word ("250g-300g") names the unit read after its high end."""
        low = self._table_unit(typed, 0)
        if low is None and typed.lower() in _PACKAGE_WORDS:
            low = _UnitRead(typed, None, 0)
        return low is not None and unit is not None and low.stored.lower() == unit.stored.lower()

    def _amount_at(self, pos: int) -> tuple[_Amount, int] | None:
        """A number or range with a table unit at `pos` ("400g", "250-375 g"), and where it ends."""
        text = self.line[pos:]
        start = pos + len(text) - len(text.lstrip())
        number = leading_amount(self.line[start:])
        if number is None:
            return None
        unit = self._unit(start + number.end)
        if unit is None or unit.unit is None:
            return None
        if number.low_unit is not None and not self._same_unit(number.low_unit, unit):
            return None
        amount_text = self.line[start : unit.end]
        return self._amount_of(amount_text, unit, is_range=range_low_end(amount_text) is not None), unit.end

    def _amount_continues(self, unit: _UnitRead | None, pos: int) -> bool:
        """Whether more of the amount in `unit` follows it: "1 lb" then "200 g", "2 כוסות" then "ורבע" (and a quarter).

        Only a weight or volume of the same kind is more of it: not "1 tsp 5 g salt", nor a count ("1 clove 2 garlic").
        """
        if unit is None:
            return False
        if _AND_A_PART.match(self.line, pos):
            return True
        if unit.unit is None or unit.unit.dimension is Dimension.COUNT:
            return False
        follows = [self._measure_at(pos)]
        if (joined := _HEBREW_AND.match(self.line, pos)) is not None:
            follows += [self._measure_at(joined.end()), self._unit(joined.end())]  # "וכף": and a tablespoon
        if (adds := _ADDS.match(self.line, pos + _spaces(self.line, pos))) is not None:
            follows.append(self._measure_at(adds.end()))
        return any(more is not None and _same_kind(more, unit) for more in follows)

    def _added_in_name(self, unit: _UnitRead, name: str) -> bool:
        """Whether the name ends up adding to the amount before it, or taking from it: "flour plus 2 tbsp"."""
        if unit.unit is None or unit.unit.dimension is Dimension.COUNT:
            return False
        inner = _Parser(name, self.customary)
        measures = (inner._measure_at(adds.end()) for adds in _ADDS.finditer(name))
        return any(more is not None and _same_kind(more, unit) for more in measures)

    def _measure_at(self, pos: int) -> _UnitRead | None:
        """The unit of an amount at `pos`, its number in figures or words ("2 oz", "2-oz", "two oz"); None if none."""
        if (read := self._amount_at(pos)) is not None:
            return read[0].unit
        lead = leading_amount(self.line[pos:])
        if lead is not None and lead.low_unit is not None:
            return self._table_unit(lead.low_unit, pos)  # "1 lb 2 oz to 1 lb 4 oz": a range that starts in ounces
        number = _SPELLED_NUMBER.match(self.line, pos)
        return None if number is None else self._unit(number.end())

    def _said_again(self, first: _Amount, pos: int) -> tuple[_Amount | None, int] | None:
        """The amount right after the first that gives it in another unit ("1 cup 240 ml"), and where it ends.

        Then any more in brackets or after a slash ("(8 fl oz)", "/ 8 fl oz"); None if one of those is not the first.
        """
        read = self._amount_at(pos)
        if read is None or read[0].unit.stored == first.unit.stored or not _may_agree(first, read[0], sure=True):
            return None, pos
        again, pos = read
        while True:
            more = self._bracketed_amount(pos)
            if more is not None and more[0].said_twice:
                more = None
            if more is None and (slash := _SPACED_SLASH.match(self.line, pos)) is not None:
                more = self._amount_at(slash.end())
            if more is None:
                return again, pos
            if not _may_agree(first, more[0]):
                return None
            pos = more[1]

    def _amount_of(self, text: str, unit: _UnitRead, *, is_range: bool) -> _Amount:
        return _Amount(text.strip(), unit, _quantity(text.strip(), unit.stored), is_range)

    def _whole_amount(self, text: str) -> _Amount | None:
        """The amount `text` consists of, and nothing else ("300 g", not "about 300 g"); None otherwise.

        One amount said in several units ("14.6 oz / 423 g") is its metric one, the more precise. Only one may be
        metric ("1 kg, 200 g" is a sum), and each other must agree with it as a printed conversion does.
        """
        inner = _Parser(text.strip(), self.customary)
        amounts, end = inner._amounts_at(0)
        return _the_metric_one(amounts) if end == len(inner.line) else None

    def _amounts_at(self, pos: int) -> tuple[list[_Amount], int]:
        """The amounts at `pos`, one or several a slash, "=", comma or "or" apart, and where they end."""
        amounts: list[_Amount] = []
        read = self._amount_at(pos)
        while read is not None:
            amounts.append(read[0])
            pos = read[1]
            again = _SAME_AGAIN.match(self.line, pos)
            read = None if again is None else self._amount_at(again.end())
        return amounts, pos

    def _amount_text(self, end: int) -> str:
        """The line's amount up to `end` as typed, a bracket saying one amount twice cut to the one read from it.

        Saving reads a bracket's amount only when it stands there alone ("3 cups (423 g)").
        """
        text = self.line[:end]
        for start, stop in reversed(_top_level_brackets(text)):
            inner = text[start + 1 : stop - 1].strip()
            if (amount := self._whole_amount(inner)) is not None and amount.said_twice:
                text = f'{text[:start]}({amount.text}){text[stop:]}'
        return text.strip()

    def _bracketed_amount(self, pos: int) -> tuple[_Amount, int] | None:
        """The amount filling a bracket opening at or after spaces from `pos`, and the index past its ")"."""
        if (opening := _OPENING.match(self.line, pos)) is None:
            return None
        open_at = opening.end() - 1
        close = _closing_bracket(self.line, open_at)
        if close is None:
            return None
        amount = self._whole_amount(self.line[open_at + 1 : close])
        return None if amount is None else (amount, close + 1)

    def _package(self, pos: int) -> tuple[ParsedAmount | None, int]:
        """The size of each package or item right after the count: "1 (14 oz) can", "2 x 400g tins"."""
        read = self._bracketed_amount(pos)
        if read is not None and read[0].said_twice:
            read = None
        if read is None and (times := _PACKAGE_TIMES.match(self.line, pos)) is not None:
            read = self._amount_at(times.end())
        if read is None:
            return None, pos
        amount, end = read
        return ParsedAmount(amount.text, amount.quantity, amount.unit.stored), end

    def _dual(self, first: _Amount, pos: int) -> tuple[_Amount | None, int, bool]:
        """A dual unit's second amount right after the first, "(300 g)" or "/7oz"; where it ends; if bracketed."""
        if (read := self._bracketed_amount(pos)) is not None and _restates(first, read[0]):
            return read[0], read[1], True
        if self.line.startswith('/', pos) and (read := self._amount_at(pos + 1)) is not None:
            return read[0], read[1], False
        return None, pos, False

    def _restated(self, lead: _Lead, inner: str) -> _Amount | None:
        """A bracketed amount after the name restating a weighed or measured amount; None otherwise.

        After a count it may be each item or all of them ("4 fillets (6 oz)"), so it is not read.
        """
        if lead.first is None or lead.dual is not None or lead.first.unit.unit is None:
            return None
        if lead.first.unit.unit.dimension is Dimension.COUNT:
            return None
        restated = self._whole_amount(inner)
        return restated if restated is not None and _restates(lead.first, restated) else None


# ---- choosing between a dual unit's amounts ----


def _choose(
    first: _Amount | None, dual: _Amount | None, in_brackets: bool
) -> tuple[_Amount | None, ParsedAmount | None, bool]:
    """Which of a dual unit's amounts the line stores, the other one, and whether the two agree.

    The metric one is preferred when it is a single number in brackets, where saving reads it; a
    range or a slash keeps the first. Two comparable amounts more than 10 % apart are a misprint or
    the other system's cup: neither is claimed here (`_bracket_outranks` settles a cup against a bracket).
    """
    if first is None or dual is None:
        return first, None, True
    first, dual, agree = _reconcile(first, dual)
    if not agree:
        return None, None, False
    prefer_dual = (
        in_brackets
        and _is_metric(dual)
        and not _is_metric(first)
        and not first.is_range
        and not dual.is_range
        and dual.quantity is not None
    )
    chosen, other = (dual, first) if prefer_dual else (first, dual)
    return chosen, ParsedAmount(other.text, other.quantity, other.unit.stored), True


def _bracket_outranks(lead: _Lead) -> bool:
    """Whether a bracketed metric amount wins over the cup or spoon it contradicts, as the more precise (#438).

    Not over a weight or a metric volume, each as precise as the bracket, nor over a range, whose text saving never
    reads a bracket from.
    """
    first, dual = lead.first, lead.dual
    return (
        first is not None
        and dual is not None
        and lead.dual_in_brackets
        and _is_loose_volume(first)
        and _is_one_metric(dual)
    )


def _is_loose_volume(amount: _Amount) -> bool:
    """Whether an amount is one number of cups, spoons or another volume that is not metric."""
    unit = amount.unit.unit
    return unit is not None and unit.dimension is Dimension.VOLUME and not _is_metric(amount) and not amount.is_range


def _restates(first: _Amount, amount: _Amount) -> bool:
    """Whether a bracket's amount is read beside the first one. One said twice only where it can be the line's.

    Beside a metric amount ("200 g pasta (7 oz / 198 g)"), a range, or a weight it contradicts, it stays as written.
    """
    if not amount.said_twice:
        return True
    return not _is_metric(first) and not first.is_range and (_may_agree(first, amount) or _is_loose_volume(first))


def _reconcile(first: _Amount, second: _Amount) -> tuple[_Amount, _Amount, bool]:
    """A dual unit's amounts, an assumed US unit settled where only its US or only its UK reading agrees.

    Also whether they agree; amounts that cannot be compared (cups and grams) are taken to agree.
    """
    checked = [(a, b, _agrees(a, b)) for a in _readings(first) for b in _readings(second)]
    if all(result is None for *_, result in checked):
        return first, second, True
    agreeing = [(a, b) for a, b, result in checked if result]
    if not agreeing:
        return first, second, False
    if len(agreeing) == 1:
        return agreeing[0][0], agreeing[0][1], True
    return first, second, True  # more than one reading agrees: nothing is settled


def _readings(amount: _Amount) -> list[_Amount]:
    """The amount as read; for a US unit that was only assumed, as US and as UK, neither assumed."""
    twin = amount.unit.uk_twin
    if twin is None or amount.unit.unit is None:
        return [amount]
    return [
        _Amount(
            amount.text,
            _UnitRead(unit.name, unit, amount.unit.end),
            _quantity(amount.text, unit.name),  # "1 pint 5 fl oz" is another number of UK pints than of US ones
            amount.is_range,
        )
        for unit in (amount.unit.unit, twin)
    ]


def _agrees(a: _Amount, b: _Amount) -> bool | None:
    """Whether two amounts are equal within a printed conversion's rounding; None if they can't be compared."""
    unit_a, unit_b = a.unit.unit, b.unit.unit
    if unit_a is None or unit_b is None or unit_a.dimension is not unit_b.dimension:
        return None
    if unit_a.dimension is Dimension.COUNT and unit_a != unit_b:
        return None
    if a.is_range or b.is_range or a.quantity is None or b.quantity is None:
        return None
    converted = convert(Quantity(a.quantity, unit_a), unit_b).amount
    return math.isclose(converted, b.quantity, rel_tol=CONVERSION_TOLERANCE)


def _may_agree(a: _Amount, b: _Amount, *, sure: bool = False) -> bool:
    """Whether some reading of two amounts agrees; also, unless `sure`, whether they cannot be compared."""
    results = [_agrees(x, y) for x in _readings(a) for y in _readings(b)]
    return any(results) or (not sure and all(result is None for result in results))


def _same_kind(a: _UnitRead, b: _UnitRead) -> bool:
    """Whether two units are table units of one dimension, so amounts in them could be parts of one amount."""
    return a.unit is not None and b.unit is not None and a.unit.dimension is b.unit.dimension


def _is_metric(amount: _Amount) -> bool:
    return amount.unit.unit is not None and amount.unit.unit.system == 'metric'


def _the_metric_one(amounts: list[_Amount]) -> _Amount | None:
    """The amount that several say: the only one, or the only metric one when each other agrees with it."""
    if len(amounts) == 1:
        return amounts[0]
    metric = [amount for amount in amounts if _is_metric(amount)]
    if len(metric) != 1 or not all(_says_the_same(a, metric[0]) for a in amounts if a is not metric[0]):
        return None
    return replace(metric[0], said_twice=True)


def _says_the_same(amount: _Amount, metric: _Amount) -> bool:
    """Whether two amounts agree, an "oz" beside a volume read as a fluid ounce ("13.5 oz / 400 ml")."""
    if amount.unit.stored == 'oz' and metric.unit.unit is not None and metric.unit.unit.dimension is Dimension.VOLUME:
        fluid = _UnitRead('us_fl_oz', UNITS['us_fl_oz'], amount.unit.end, uk_twin=UNITS['uk_fl_oz'])
        amount = replace(amount, unit=fluid)
    return _may_agree(amount, metric, sure=True)


def _is_one_metric(amount: _Amount) -> bool:
    """Whether an amount is one readable number of a metric weight or volume (no metric unit is a count)."""
    return _is_metric(amount) and not amount.is_range and amount.quantity is not None


def _assume(confidence: dict[str, Confidence], *parts: str) -> None:
    """Lower these parts to medium: read, on an assumption the text does not state. One not read stays low."""
    for part in parts:
        if confidence[part] is Confidence.HIGH:
            confidence[part] = Confidence.MEDIUM


# ---- text helpers ----


def _quantity(quantity_text: str | None, unit: str | None) -> float | None:
    """The quantity the text gives, read as saving reads it; None when it gives none or can't decide."""
    try:
        return quantity_from_text(quantity_text, unit=unit)
    except QuantityTextError:
        return None


def _without_of(name: str, unit: _UnitRead | None) -> str:
    """The name without the "of" before it ("of flour", "de miel"); a foreign one only after a unit that may be too."""
    if (of := _OF.match(name)) is not None:
        return name[of.end() :]
    if unit is None:
        return name
    table_unit = unit.unit
    foreign = (
        unit.stored.lower() in _FOREIGN_UNIT_WORDS if table_unit is None else table_unit.system in ('metric', 'il')
    )
    # What matches has no accent itself, so it ends at the same place in the name as typed.
    found = _FOREIGN_OF.match(fold_accents(name)) if foreign else None
    return name if found is None else name[found.end() :]


def _spaces(line: str, pos: int) -> int:
    return len(line) - pos - len(line[pos:].lstrip())


def _has_name(line: str, pos: int) -> bool:
    """Whether something other than a note follows `pos`: a name for the amount to measure."""
    rest = line[pos:].lstrip()
    return bool(rest) and rest[0] != ','


def _without_bracket(text: str, start: int, end: int) -> str:
    """The text with the bracket at `start` to `end` cut out, and a separator that stood before it."""
    before, after = text[:start].rstrip().rstrip(_NAME_SEPARATORS), text[end:].lstrip()
    return f'{before}{"" if after[:1] in (",", ".", ";") else " "}{after}'.strip().lstrip(_NAME_SEPARATORS)


def _closing_bracket(text: str, open_at: int) -> int | None:
    """The ")" closing the bracket at `open_at`, if it closes before another one opens."""
    close = text.find(')', open_at + 1)
    if close == -1 or '(' in text[open_at + 1 : close]:
        return None
    return close


def _top_level_brackets(text: str) -> list[tuple[int, int]]:
    """Each (start, end) of a bracket pair outside any other, `end` past its ")"; unbalanced ones left out."""
    pairs: list[tuple[int, int]] = []
    depth = start = 0
    for index, char in enumerate(text):
        if char == '(':
            if depth == 0:
                start = index
            depth += 1
        elif char == ')' and depth > 0:
            depth -= 1
            if depth == 0:
                pairs.append((start, index + 1))
    return pairs


def _take_optional(text: str) -> tuple[str, bool, list[str]]:
    """The text without its "(optional)" brackets, whether it had one, and what else they said."""
    optional = False
    notes: list[str] = []
    kept: list[str] = []
    last = 0
    for start, end in _top_level_brackets(text):
        pieces = [piece.strip() for piece in text[start + 1 : end - 1].split(',')]
        if any(_is_optional_word(piece) for piece in pieces):
            optional = True
            notes.extend(piece for piece in pieces if piece and not _is_optional_word(piece))
            kept.append(text[last:start])
            last = end
    kept.append(text[last:])
    return ''.join(kept), optional, notes


def _split_top_level_comma(text: str) -> tuple[str, str | None]:
    """The text before and after its first comma outside brackets; the second is None without one."""
    depth = 0
    for index, char in enumerate(text):
        if char == '(':
            depth += 1
        elif char == ')' and depth > 0:
            depth -= 1
        elif char == ',' and depth == 0:
            return text[:index], text[index + 1 :]
    return text, None


def _drop_optional_pieces(note: str | None) -> tuple[str | None, bool]:
    """The note without its "optional" pieces ("chopped, optional" -> "chopped"), and whether it had one."""
    if note is None:
        return None, False
    pieces = note.split(',')
    kept = [piece for piece in pieces if not _is_optional_word(piece)]
    if len(kept) == len(pieces):
        return note, False
    return ','.join(kept).strip() or None, True


def _is_optional_word(piece: str) -> bool:
    """Whether a piece of a note or bracket says only that the line is optional: "optional", "לא חובה"."""
    return ' '.join(piece.lower().split()) in _OPTIONAL_WORDS


def _split_alternative(name: str) -> tuple[str, str | None]:
    """A Hebrew name "X או Y" as X and "או Y", the alternative for the note; outside brackets only."""
    brackets = _top_level_brackets(name)
    for found in _HEBREW_OR.finditer(name):
        at = found.start()
        if at > 0 and not any(start <= at < end for start, end in brackets):
            return name[:at].rstrip(), name[found.end() :].strip()
    return name, None


def _trailing_bracket(name: str) -> tuple[int, str] | None:
    """Where a bracket closing the name starts, and what it holds; None when the name ends otherwise."""
    if not name.endswith(')'):
        return None
    pairs = _top_level_brackets(name)
    if not pairs or pairs[-1][1] != len(name):
        return None
    start, end = pairs[-1]
    return start, name[start + 1 : end - 1]


def _unmeasured(name: str, notes: list[str]) -> tuple[str, list[str], str | None]:
    """A line with no amount may say "to taste" or "as needed" in its place: that is its quantity text."""
    for phrase in _UNMEASURED:
        if notes and notes[-1].lower() == phrase:
            return name, notes[:-1], notes[-1]
        if name.lower() == phrase:
            return '', notes, name
        if name.lower().endswith(' ' + phrase):
            return name[: -len(phrase)].rstrip(), notes, name[-len(phrase) :]
    return name, notes, None
