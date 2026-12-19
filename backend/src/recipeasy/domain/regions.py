"""Inferring where a recipe's text comes from (#67): its region, from the units and temperatures it is written in.

A recipe's region says what its item sizes mean (a US large egg is 50 g, an EU one 60 g), so a wrong guess
weighs its eggs wrongly. Inference therefore only decides on clues that agree, and otherwise says unknown:
it never picks a default (rule 7).

- **Strong clues** are a line's unit as typed and an oven temperature. US: cups, quarts, gallons, °F.
  EU/UK: metric weights and volumes, UK (imperial) units, °C, gas mark. Teaspoons and tablespoons are
  neutral (metric recipes use them too), and so are oz, lb, pint and fl oz, which older UK recipes use as
  well as US ones, and sticks: a stick is any count ("2 sticks celery", "1 cinnamon stick"), not only butter.
  The Israeli cup and spoons (#181) are neutral too: Israel is neither region, and its eggs are weighed by neither.
  A line's unit is the one typed first: "1 cup (125 g)" is a cup, whatever it is stored as, and
  "2 large eggs (100 g)" gives no clue. A step's bracketed temperature ("350°F (175°C)") is a conversion.
- **Weak clues** are ingredient names only one side uses ("all-purpose flour", "caster sugar").
- Strong clues decide when they all point one way and no clue, strong or weak, points the other. Weak
  clues decide only when there are no strong ones, at least two different ones agree and none disagree.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from recipeasy.domain.catalogue import Region
from recipeasy.domain.names import name_key
from recipeasy.domain.ranges import words_after_number
from recipeasy.domain.recipe import IngredientLine, Step
from recipeasy.domain.units import UnitError, get_unit

__all__ = ['RegionClue', 'RegionInference', 'infer_region']


@dataclass(frozen=True)
class RegionClue:
    """Something in a recipe's text that points to a region: 'cups' (US), '°C' (EU/UK), a weak ingredient name."""

    region: Region
    text: str  # as a cook would say it: "cups", "°F", "caster sugar"
    weak: bool = False


@dataclass(frozen=True)
class RegionInference:
    """The region a recipe's text points to, or None when unknown, and the clues that say so.

    With a region, `clues` are the ones it was decided by; without one, every clue found (none, or clues
    that disagree), so a cook can see why it is unknown.
    """

    region: Region | None
    clues: tuple[RegionClue, ...]


# A unit's canonical name (recipeasy.domain.units) -> the clue it gives. Units not listed are neutral.
_UNIT_CLUES: dict[str, RegionClue] = {
    'us_cup': RegionClue('us', 'cups'),
    'us_quart': RegionClue('us', 'quarts'),
    'us_gallon': RegionClue('us', 'gallons'),
    'g': RegionClue('eu', 'grams'),
    'kg': RegionClue('eu', 'kilograms'),
    'mg': RegionClue('eu', 'milligrams'),
    'ml': RegionClue('eu', 'millilitres'),
    'l': RegionClue('eu', 'litres'),
    'dl': RegionClue('eu', 'decilitres'),
    'cl': RegionClue('eu', 'centilitres'),
    'uk_fl_oz': RegionClue('eu', 'UK fl oz'),
    'uk_cup': RegionClue('eu', 'UK cups'),
    'uk_pint': RegionClue('eu', 'UK pints'),
    'uk_quart': RegionClue('eu', 'UK quarts'),
    'uk_gallon': RegionClue('eu', 'UK gallons'),
}
_FAHRENHEIT = RegionClue('us', '°F')
_CELSIUS = RegionClue('eu', '°C')
_GAS_MARK = RegionClue('eu', 'gas mark')
_STEP_UNITS = {'F': _FAHRENHEIT, 'C': _CELSIUS}

_DEGREE = '[°º˚]'
# A temperature scale in a step's text, in any case. A bare letter ("350F", "180c") needs a three-digit
# number, which only an oven temperature has: "2 c" is two cups, never two degrees. A gas mark needs its number.
_TEMPERATURE = re.compile(
    rf'(?i:{_DEGREE}\s*(?P<degree>[CF])\b'
    r'|(?P<symbol>[\u2103\u2109])'
    r'|\bdeg(?:ree)?s?\.?\s*(?P<word>[CF])\b'
    r'|\b(?P<name>fahrenheit|celsius|centigrade)\b'
    r'|\b\d{3}\s?(?P<bare>[CF])\b'
    r'|\b(?P<gas>gas(?:\s+mark)?)\s*(?:\d|[\u00bc\u00bd\u00be]))'
)
_BRACKETED = re.compile(r'\([^)]*\)')
_SCALE_LETTER = {'\u2103': 'C', '\u2109': 'F', 'fahrenheit': 'F', 'celsius': 'C', 'centigrade': 'C'}

# Ingredient names only one side uses, as a cook writes them. Matched as whole words of the name's
# name key with hyphens and apostrophes read as spaces ("All purpose flour", "confectioners' sugar").
_WEAK_NAMES: tuple[RegionClue, ...] = (
    RegionClue('us', 'all-purpose flour', weak=True),
    RegionClue('us', 'self-rising flour', weak=True),
    RegionClue('us', 'baking soda', weak=True),
    RegionClue('us', 'heavy cream', weak=True),
    RegionClue('us', 'powdered sugar', weak=True),
    RegionClue('us', 'confectioners’ sugar', weak=True),
    RegionClue('us', 'cornstarch', weak=True),
    RegionClue('eu', 'plain flour', weak=True),
    RegionClue('eu', 'self-raising flour', weak=True),
    RegionClue('eu', 'bicarbonate of soda', weak=True),
    RegionClue('eu', 'double cream', weak=True),
    RegionClue('eu', 'caster sugar', weak=True),
    RegionClue('eu', 'icing sugar', weak=True),
)


def infer_region(lines: Iterable[IngredientLine], steps: Iterable[Step], names: Iterable[str]) -> RegionInference:
    """The region a recipe's lines, steps and ingredient names point to; None unless the clues agree.

    `names` are the ingredient names as the recipe's own text writes them (an import's). A recipe typed in
    the app has none: its lines name catalogue ingredients, whose names say nothing about where the recipe
    comes from.
    """
    strong = _unique([*(_line_clue(line) for line in lines), *(clue for step in steps for clue in _step_clues(step))])
    weak = _unique(_name_clue(name) for name in names)
    found = strong + weak
    regions = {clue.region for clue in found}
    if len(regions) == 1:
        if strong:
            return RegionInference(strong[0].region, strong)
        if len(weak) >= 2:
            return RegionInference(weak[0].region, weak)
    return RegionInference(None, found)


def _unique(clues: Iterable[RegionClue | None]) -> tuple[RegionClue, ...]:
    """The clues in the order found, each once."""
    return tuple(dict.fromkeys(clue for clue in clues if clue is not None))


def _line_clue(line: IngredientLine) -> RegionClue | None:
    """The clue the unit a line was typed in gives, if any."""
    typed = line.quantity_text
    # With a bracketed amount, only what was typed outside the brackets counts: "2 large eggs (100 g)" is
    # stored as 100 g when its unit is g, but the cook wrote eggs, and the grams are a conversion.
    unit = _typed_unit(typed) if typed is not None and '(' in typed else _typed_unit(typed) or line.unit
    if unit is None or not unit.strip():
        return None
    try:
        return _UNIT_CLUES.get(get_unit(unit).name)
    except UnitError:
        return None  # free text ("sprigs"), the sub-recipe multiple


def _typed_unit(quantity_text: str | None) -> str | None:
    """The words after the typed text's number, with anything in brackets left out: "1 cup (125 g)" -> "cup"."""
    words = words_after_number(_BRACKETED.sub(' ', quantity_text)) if quantity_text is not None else None
    if not words:
        return None
    try:
        get_unit(words)
    except UnitError:
        return None  # "large", "-300 ml": the stored unit says it better
    return words


def _step_clues(step: Step) -> list[RegionClue]:
    """The temperature scales a step names, in its temperature field and its text."""
    clues = [_STEP_UNITS[step.temperature_unit]] if step.temperature_unit in _STEP_UNITS else []
    # A bracketed temperature is a conversion for other readers ("350°F (175°C)", "180C (160C fan)").
    for match in _TEMPERATURE.finditer(_BRACKETED.sub(' ', step.text)):
        if match['gas']:
            clues.append(_GAS_MARK)
            continue
        letter = (match['degree'] or match['word'] or match['bare'] or '').upper() or None
        if letter is None:
            letter = _SCALE_LETTER[(match['symbol'] or match['name']).lower()]
        clues.append(_STEP_UNITS[letter])
    return clues


def _words(text: str) -> str:
    """Text as space-separated words for matching: name key, hyphens and apostrophes read as spaces."""
    return ' '.join(re.sub(r"[-‐‑'’]", ' ', name_key(text)).split())


_WEAK_PATTERNS = tuple((re.compile(rf'(?<!\w){re.escape(_words(clue.text))}(?!\w)'), clue) for clue in _WEAK_NAMES)


def _name_clue(name: str) -> RegionClue | None:
    """The weak clue an ingredient name gives, if any."""
    words = _words(name)
    return next((clue for pattern, clue in _WEAK_PATTERNS if pattern.search(words)), None)
