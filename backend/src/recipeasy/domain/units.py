"""Units and conversion: a small fixed table, normalising to grams or millilitres.

Design choices (see docs/design/design-doc.md, "Units and scaling"):

- Own table, not the `pint` library: recipes need ~15 units, recipe-specific aliases
  ("cloves", "fl. oz.") and counted items, none of which pint gives for free, and pint's
  bare "cup"/"pint" are US anyway. A table keeps the domain dependency-free.
- Amounts are floats. Every factor below is an exact decimal definition; float error (~1e-16
  relative) is far below any kitchen measurement, and floats store and serialise plainly
  (SQLite REAL, JSON). Display rounding (#20) decides what the user sees.
- An unqualified "cup", "pint", "quart", "gallon" or "fl oz" (and "tsp"/"tbsp") is the US customary unit; UK
  (imperial) units must be named as such. An import records which one the source meant.
- The Israeli measures (#181) are units of their own, system 'il': a cup (כוס) of 240 ml and the
  15 ml and 5 ml spoons (כף, כפית). Only its Hebrew words name the cup, so an English "cup" is never
  one, and an Israeli cup is never taken for a metric amount: a bracketed metric one after it is
  preferred, as after a US cup. Hebrew words for metric units are aliases too, written with an
  ASCII or a Hebrew geresh and gershayim ("ק\"ג", "ק״ג"), or with none where the bare letters are no word of their
  own ("מל", "קג", "גר"; #438). A single bare letter ("ג", "ל") is left out: it is a list's letter or a prefix.
- The French spoons (#296) are the same 15 ml and 5 ml, so their names ("c. à soupe", "càc") are aliases of
  `il_tbsp` and `il_tsp`: a second pair of equal units would only be a second name to keep apart. "cc" is left
  out (also a cubic centimetre), and so is "tasse", a cup of no single size.
- Volume <-> weight needs the ingredient's density (g/ml); counted items need its weight per
  item (g). Either one missing raises, never a guess.
"""

import unicodedata
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

__all__ = [
    'Dimension',
    'GRAM',
    'IncompatibleUnitsError',
    'MILLILITRE',
    'MissingDensityError',
    'MissingWeightPerItemError',
    'Quantity',
    'System',
    'UNITS',
    'Unit',
    'UnitError',
    'UnknownUnitError',
    'convert',
    'fold_accents',
    'get_unit',
    'normalise',
]


class Dimension(StrEnum):
    """What a unit measures; each has one base unit that normalised quantities use."""

    MASS = 'mass'  # base: gram
    VOLUME = 'volume'  # base: millilitre
    COUNT = 'count'  # base: one item of the ingredient


class UnitError(ValueError):
    """Base class for unit lookup and conversion errors."""


class UnknownUnitError(UnitError):
    """The unit name or alias is not in the table."""


class MissingDensityError(UnitError):
    """Volume <-> weight was asked for but the ingredient has no density."""


class MissingWeightPerItemError(UnitError):
    """A counted unit was converted to weight or volume but the ingredient has no weight per item."""


class IncompatibleUnitsError(UnitError):
    """The two units can never be converted into each other (e.g. cloves to eggs)."""


System = Literal['metric', 'us', 'uk', 'il']
"""A measuring system; US, UK and Israeli units of the same name (cup, pint, fl oz) differ in size."""


@dataclass(frozen=True)
class Unit:
    """A unit of measure; `factor` is how many base units (g, ml, items) one of it is.

    `system` is 'metric', or 'us'/'uk'/'il' for a unit whose size differs between them; None for one
    they share (lb, oz) and for counted items.
    """

    name: str
    dimension: Dimension
    factor: float
    aliases: tuple[str, ...] = field(default=(), compare=False)
    system: System | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Quantity:
    """An amount in a unit. Immutable; conversions return a new Quantity."""

    amount: float
    unit: Unit


# Exact legal definitions; everything else is derived from these.
_POUND_G = 453.59237  # international pound (1959)
_US_FL_OZ_ML = 231 * 16.387064 / 128  # US gallon is 231 in^3; 1 in = 2.54 cm -> 29.5735295625
_UK_FL_OZ_ML = 4546.09 / 160  # imperial gallon is 4.54609 l -> 28.4130625

GRAM = Unit('g', Dimension.MASS, 1.0, ('gram', 'grams', 'gr', 'גרם', 'גרמים', "ג'", "גר'", 'גר'), 'metric')
MILLILITRE = Unit(
    'ml',
    Dimension.VOLUME,
    1.0,
    ('millilitre', 'millilitres', 'milliliter', 'milliliters', 'מ"ל', "מ'ל", 'מל', 'מיליליטר', 'מיליליטרים'),
    'metric',
)

# How French writes "spoon" before "à soupe" or "à café": "c. à soupe", "cuil. à café", "cuillères à soupe".
_CUILLERE = ('c', 'cuil', 'cuill', 'cuillère', 'cuillères', 'cuillerée', 'cuillerées')
_A_SOUPE = (*(f'{spoon} à soupe' for spoon in _CUILLERE), 'c à s', 'cs', 'càs')
_A_CAFE = (*(f'{spoon} à {drink}' for spoon in _CUILLERE for drink in ('café', 'thé')), 'c à c', 'càc')

_TABLE = (
    GRAM,
    Unit(
        'kg',
        Dimension.MASS,
        1000.0,
        ('kilogram', 'kilograms', 'kilo', 'kilos', 'kgs', 'ק"ג', "ק'ג", 'קג', 'קילו', 'קילוגרם', 'קילוגרמים'),
        'metric',
    ),
    Unit('lb', Dimension.MASS, _POUND_G, ('lbs', 'pound', 'pounds')),
    Unit('oz', Dimension.MASS, _POUND_G / 16, ('ounce', 'ounces')),
    Unit('mg', Dimension.MASS, 0.001, ('milligram', 'milligrams'), 'metric'),
    MILLILITRE,
    Unit('l', Dimension.VOLUME, 1000.0, ('litre', 'litres', 'liter', 'liters', 'ליטר', 'ליטרים', "ל'"), 'metric'),
    Unit('dl', Dimension.VOLUME, 100.0, ('decilitre', 'decilitres', 'deciliter', 'deciliters'), 'metric'),
    Unit('cl', Dimension.VOLUME, 10.0, ('centilitre', 'centilitres', 'centiliter', 'centiliters'), 'metric'),
    Unit('us_tsp', Dimension.VOLUME, _US_FL_OZ_ML / 6, ('tsp', 'teaspoon', 'teaspoons', 'us tsp', 'us teaspoon'), 'us'),
    Unit(
        'us_tbsp',
        Dimension.VOLUME,
        _US_FL_OZ_ML / 2,
        ('tbsp', 'tablespoon', 'tablespoons', 'us tbsp', 'us tablespoon'),
        'us',
    ),
    Unit(
        'us_fl_oz',
        Dimension.VOLUME,
        _US_FL_OZ_ML,
        ('fl oz', 'floz', 'fl. oz', 'fluid ounce', 'fluid ounces', 'us fl oz', 'us fluid ounce', 'us fluid ounces'),
        'us',
    ),
    Unit('us_cup', Dimension.VOLUME, 8 * _US_FL_OZ_ML, ('cup', 'cups', 'c', 'us cup', 'us cups'), 'us'),
    Unit('us_pint', Dimension.VOLUME, 16 * _US_FL_OZ_ML, ('pint', 'pints', 'pt', 'us pint', 'us pints', 'us pt'), 'us'),
    Unit(
        'us_quart',
        Dimension.VOLUME,
        32 * _US_FL_OZ_ML,
        ('quart', 'quarts', 'qt', 'qts', 'us quart', 'us quarts', 'us qt'),
        'us',
    ),
    Unit(
        'us_gallon',
        Dimension.VOLUME,
        128 * _US_FL_OZ_ML,
        ('gallon', 'gallons', 'gal', 'us gallon', 'us gallons', 'us gal'),
        'us',
    ),
    Unit(
        'uk_fl_oz',
        Dimension.VOLUME,
        _UK_FL_OZ_ML,
        ('uk fl oz', 'uk fluid ounce', 'uk fluid ounces', 'imperial fl oz', 'imperial fluid ounce'),
        'uk',
    ),
    # The imperial cup is half an imperial pint; the 250 ml "metric cup" is a different unit.
    Unit('uk_cup', Dimension.VOLUME, 10 * _UK_FL_OZ_ML, ('uk cup', 'uk cups', 'imperial cup', 'imperial cups'), 'uk'),
    Unit(
        'uk_pint',
        Dimension.VOLUME,
        20 * _UK_FL_OZ_ML,
        ('uk pint', 'uk pints', 'uk pt', 'imperial pint', 'imperial pints', 'imperial pt'),
        'uk',
    ),
    Unit(
        'uk_quart',
        Dimension.VOLUME,
        40 * _UK_FL_OZ_ML,
        ('uk quart', 'uk quarts', 'uk qt', 'imperial quart', 'imperial quarts', 'imperial qt'),
        'uk',
    ),
    Unit(
        'uk_gallon',
        Dimension.VOLUME,
        160 * _UK_FL_OZ_ML,
        ('uk gallon', 'uk gallons', 'uk gal', 'imperial gallon', 'imperial gallons', 'imperial gal'),
        'uk',
    ),
    # The measures Israeli recipes mean by כוס, כף and כפית: a 240 ml cup and the metric spoons,
    # which are the French ones too.
    Unit('il_tsp', Dimension.VOLUME, 5.0, ('כפית', 'כפיות', *_A_CAFE), 'il'),
    Unit('il_tbsp', Dimension.VOLUME, 15.0, ('כף', 'כפות', *_A_SOUPE), 'il'),
    Unit('il_cup', Dimension.VOLUME, 240.0, ('כוס', 'כוסות'), 'il'),
    Unit('piece', Dimension.COUNT, 1.0, ('pieces', 'pc', 'pcs', 'item', 'items', 'whole')),
    Unit('clove', Dimension.COUNT, 1.0, ('cloves',)),
    Unit('egg', Dimension.COUNT, 1.0, ('eggs',)),
    # A stick (of butter) is a count, not a fixed weight: its grams are the ingredient's `each` weight.
    Unit('stick', Dimension.COUNT, 1.0, ('sticks',)),
)

UNITS: dict[str, Unit] = {unit.name: unit for unit in _TABLE}
"""Every known unit, by canonical name."""


# Hebrew's geresh and gershayim, and the typographic quotes often typed for them, read as ASCII ' and ".
_QUOTES = str.maketrans({'\u05f3': "'", '\u2019': "'", '\u05f4': '"', '\u201d': '"', '\u201c': '"'})


def fold_accents(text: str) -> str:
    """The text without its accents ("cuillère" -> "cuillere"), whether typed as one character or as a mark."""
    return ''.join(c for c in unicodedata.normalize('NFD', text) if not unicodedata.category(c).startswith('M'))


def _normalise_name(name: str) -> str:
    """Lookup key: case, accents, dots and underscores ignored, whitespace collapsed, Hebrew quotes as ASCII."""
    return ' '.join(fold_accents(name.lower()).translate(_QUOTES).replace('.', ' ').replace('_', ' ').split())


_BY_ALIAS: dict[str, Unit] = {_normalise_name(alias): unit for unit in _TABLE for alias in (unit.name, *unit.aliases)}


def get_unit(name: str) -> Unit:
    """Look up a unit by canonical name or alias; raise UnknownUnitError if there is none."""
    try:
        return _BY_ALIAS[_normalise_name(name)]
    except KeyError:
        raise UnknownUnitError(f'unknown unit: {name!r}') from None


def _require_positive(value: float | None, what: str, missing: type[UnitError]) -> float:
    if value is None:
        raise missing(f'no {what} for this ingredient')
    if not value > 0:  # also rejects NaN
        raise ValueError(f'{what} must be positive, got {value!r}')
    return value


def _to_grams(base_amount: float, dimension: Dimension, density: float | None, weight_per_item: float | None) -> float:
    match dimension:
        case Dimension.MASS:
            return base_amount
        case Dimension.VOLUME:
            return base_amount * _require_positive(density, 'density', MissingDensityError)
        case Dimension.COUNT:
            return base_amount * _require_positive(weight_per_item, 'weight per item', MissingWeightPerItemError)


def _from_grams(grams: float, dimension: Dimension, density: float | None, weight_per_item: float | None) -> float:
    match dimension:
        case Dimension.MASS:
            return grams
        case Dimension.VOLUME:
            return grams / _require_positive(density, 'density', MissingDensityError)
        case Dimension.COUNT:
            return grams / _require_positive(weight_per_item, 'weight per item', MissingWeightPerItemError)


def convert(
    quantity: Quantity, target: Unit, *, density: float | None = None, weight_per_item: float | None = None
) -> Quantity:
    """Convert to `target`, using density (g/ml) and weight per item (g) only where the dimensions differ."""
    source = quantity.unit
    base_amount = quantity.amount * source.factor
    if source.dimension is target.dimension:
        # Count units all have factor 1 but name different items; never treat a clove as an egg.
        if source.dimension is Dimension.COUNT and source != target:
            raise IncompatibleUnitsError(f'cannot convert {source.name} to {target.name}')
        return Quantity(base_amount / target.factor, target)
    grams = _to_grams(base_amount, source.dimension, density, weight_per_item)
    return Quantity(_from_grams(grams, target.dimension, density, weight_per_item) / target.factor, target)


def normalise(quantity: Quantity, *, weight_per_item: float | None = None) -> Quantity:
    """Express a quantity in grams (mass, counted items) or millilitres (volume)."""
    target = MILLILITRE if quantity.unit.dimension is Dimension.VOLUME else GRAM
    return convert(quantity, target, weight_per_item=weight_per_item)
