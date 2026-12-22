"""Tests for the unit model.

Every expected value is derived by hand from the exact legal definitions, not from the code:
  1 lb       = 453.59237 g                       (international pound, 1959)
  1 oz       = 1/16 lb        = 28.349523125 g
  1 US gal   = 231 in^3 = 231 * 16.387064 ml     = 3785.411784 ml
  1 mg       = 1/1000 g; 1 dl = 100 ml; 1 cl = 10 ml
  1 US fl oz = 1/128 US gal   = 29.5735295625 ml
  1 US cup   = 8 US fl oz     = 236.5882365 ml
  1 US pint  = 16 US fl oz    = 473.176473 ml
  1 US quart = 32 US fl oz    = 946.352946 ml  (two US pints, a quarter US gallon)
  1 US tbsp  = 1/2 US fl oz   = 14.78676478125 ml
  1 US tsp   = 1/6 US fl oz   = 4.92892159375 ml
  1 UK gal   = 4.54609 l      (Weights and Measures Act 1985)
  1 UK fl oz = 1/160 UK gal   = 28.4130625 ml
  1 UK cup   = 10 UK fl oz    = 284.130625 ml  (imperial half pint)
  1 UK pint  = 20 UK fl oz    = 568.26125 ml
  1 UK quart = 40 UK fl oz    = 1136.5225 ml   (two UK pints, a quarter UK gallon)
"""

import ast
from pathlib import Path

import pytest

from recipeasy.domain import units
from recipeasy.domain.units import (
    Dimension,
    IncompatibleUnitsError,
    MissingDensityError,
    MissingWeightPerItemError,
    Quantity,
    UnitError,
    UnknownUnitError,
    convert,
    get_unit,
    normalise,
)


def approx(value):
    """Float comparison tight enough to catch a wrong factor, loose enough for float rounding."""
    return pytest.approx(value, rel=1e-12)


def q(amount, unit_name):
    return Quantity(amount, get_unit(unit_name))


# --- fixed factors -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('name', 'grams'),
    [
        ('g', 1),
        ('kg', 1000),
        ('lb', 453.59237),
        ('oz', 28.349523125),
        ('mg', 0.001),
    ],
)
def test_mass_units_normalise_to_grams(name, grams):
    result = normalise(q(1, name))
    assert result.unit.name == 'g'
    assert result.amount == approx(grams)


@pytest.mark.parametrize(
    ('name', 'millilitres'),
    [
        ('ml', 1),
        ('l', 1000),
        ('dl', 100),
        ('cl', 10),
        ('us_tsp', 4.92892159375),
        ('us_tbsp', 14.78676478125),
        ('us_fl_oz', 29.5735295625),
        ('us_cup', 236.5882365),
        ('us_pint', 473.176473),
        ('us_quart', 946.352946),
        ('us_gallon', 3785.411784),
        ('uk_fl_oz', 28.4130625),
        ('uk_cup', 284.130625),
        ('uk_pint', 568.26125),
        ('uk_quart', 1136.5225),
        ('uk_gallon', 4546.09),
    ],
)
def test_volume_units_normalise_to_millilitres(name, millilitres):
    result = normalise(q(1, name))
    assert result.unit.name == 'ml'
    assert result.amount == approx(millilitres)


def test_normalise_scales_with_amount():
    # 2.5 lb = 2.5 * 453.59237 = 1133.980925 g
    assert normalise(q(2.5, 'lb')).amount == approx(1133.980925)


def test_us_and_uk_volumes_are_distinct_units():
    assert get_unit('us_cup') != get_unit('uk_cup')
    assert get_unit('us_pint') != get_unit('uk_pint')
    assert get_unit('us_fl_oz') != get_unit('uk_fl_oz')
    assert get_unit('us_quart') != get_unit('uk_quart')
    assert get_unit('us_gallon') != get_unit('uk_gallon')


def test_weight_to_weight():
    # 1 lb = 16 oz exactly; 1 kg = 1000 / 28.349523125 oz = 35.27396194958041 oz
    assert convert(q(1, 'lb'), get_unit('oz')).amount == approx(16)
    assert convert(q(1, 'kg'), get_unit('oz')).amount == approx(35.27396194958041)


def test_volume_to_volume():
    # 1 US cup = 16 US tbsp; 1 UK pint = 568.26125 / 473.176473 US pint = 1.2009499255398...
    assert convert(q(1, 'us_cup'), get_unit('us_tbsp')).amount == approx(16)
    assert convert(q(1, 'uk_pint'), get_unit('us_pint')).amount == approx(568.26125 / 473.176473)
    assert convert(q(1, 'uk_pint'), get_unit('uk_fl_oz')).amount == approx(20)
    # 1 quart = 2 pints = 4 cups in its own system; 1 UK quart = 1136.5225 / 946.352946 US quart
    assert convert(q(1, 'us_quart'), get_unit('us_pint')).amount == approx(2)
    assert convert(q(1, 'us_quart'), get_unit('us_cup')).amount == approx(4)
    assert convert(q(1, 'uk_quart'), get_unit('uk_pint')).amount == approx(2)
    assert convert(q(1, 'uk_quart'), get_unit('us_quart')).amount == approx(1136.5225 / 946.352946)
    # 1 gallon = 4 quarts in either system; 1 l = 10 dl = 100 cl; 1 g = 1000 mg
    assert convert(q(1, 'us_gallon'), get_unit('us_quart')).amount == approx(4)
    assert convert(q(1, 'uk_gallon'), get_unit('uk_quart')).amount == approx(4)
    assert convert(q(1, 'l'), get_unit('dl')).amount == approx(10)
    assert convert(q(1, 'l'), get_unit('cl')).amount == approx(100)
    assert convert(q(1, 'g'), get_unit('mg')).amount == approx(1000)


def test_convert_returns_target_unit():
    # 3 US tsp = 3 * 4.92892159375 = 14.78676478125 ml = 1 US tbsp
    result = convert(q(3, 'tsp'), get_unit('tbsp'))
    assert result.unit is get_unit('us_tbsp')
    assert result.amount == approx(1)


# --- volume <-> weight via density ---------------------------------------------------------------


def test_volume_to_weight_uses_density():
    # 1 US cup of a 0.53 g/ml flour = 236.5882365 * 0.53 = 125.391765345 g
    result = convert(q(1, 'us_cup'), get_unit('g'), density=0.53)
    assert result.unit.name == 'g'
    assert result.amount == approx(125.391765345)


def test_weight_to_volume_uses_density():
    # 500 g of a 1.03 g/ml milk = 500 / 1.03 ml = 485.43689320388347 ml
    result = convert(q(500, 'g'), get_unit('ml'), density=1.03)
    assert result.amount == approx(485.43689320388347)


def test_volume_to_weight_without_density_raises():
    with pytest.raises(MissingDensityError):
        convert(q(1, 'us_cup'), get_unit('g'))


def test_weight_to_volume_without_density_raises():
    with pytest.raises(MissingDensityError):
        convert(q(100, 'g'), get_unit('us_cup'))


def test_missing_density_is_a_unit_error():
    assert issubclass(MissingDensityError, UnitError)


def test_density_is_not_needed_within_a_dimension():
    # A density passed in where none is needed must not change the answer.
    assert convert(q(1, 'kg'), get_unit('g'), density=0.5).amount == approx(1000)


@pytest.mark.parametrize('bad', [0, -1, float('nan')])
def test_non_positive_density_is_rejected(bad):
    with pytest.raises(ValueError):
        convert(q(1, 'us_cup'), get_unit('g'), density=bad)


# --- counted units via weight per item -----------------------------------------------------------


@pytest.mark.parametrize('name', ['piece', 'clove', 'egg', 'stick'])
def test_counted_units_exist(name):
    assert get_unit(name).dimension is Dimension.COUNT


def test_counted_unit_normalises_to_grams_via_weight_per_item():
    # 3 eggs at 50 g each = 150 g
    result = normalise(q(3, 'egg'), weight_per_item=50)
    assert result.unit.name == 'g'
    assert result.amount == approx(150)


def test_a_stick_is_a_count_through_the_ingredients_each_weight():
    # "2 sticks butter" at butter's 113 g per stick (USDA) = 226 g; a stick has no weight of its own.
    assert normalise(q(2, 'sticks'), weight_per_item=113) == Quantity(226, get_unit('g'))
    with pytest.raises(MissingWeightPerItemError):
        normalise(q(1, 'stick'))
    # Its own count unit, so it keeps its name; a stick is not a generic piece.
    assert get_unit('sticks').dimension is Dimension.COUNT
    with pytest.raises(IncompatibleUnitsError):
        convert(q(1, 'stick'), get_unit('piece'))


def test_half_c_is_half_a_us_cup():
    # 1/2 c = 0.5 * 236.5882365 ml = 118.29411825 ml
    assert normalise(q(0.5, 'c')).amount == approx(118.29411825)


def test_counted_unit_without_weight_per_item_raises():
    with pytest.raises(MissingWeightPerItemError):
        normalise(q(2, 'clove'))
    assert issubclass(MissingWeightPerItemError, UnitError)


def test_weight_to_counted_unit():
    # 200 g of garlic at 5 g per clove = 40 cloves
    assert convert(q(200, 'g'), get_unit('clove'), weight_per_item=5).amount == approx(40)


def test_counted_unit_to_volume_needs_weight_per_item_and_density():
    # 2 eggs * 50 g = 100 g; at 1.03 g/ml = 100 / 1.03 = 97.0873786407767 ml
    result = convert(q(2, 'egg'), get_unit('ml'), weight_per_item=50, density=1.03)
    assert result.amount == approx(97.0873786407767)
    with pytest.raises(MissingDensityError):
        convert(q(2, 'egg'), get_unit('ml'), weight_per_item=50)
    with pytest.raises(MissingWeightPerItemError):
        convert(q(2, 'egg'), get_unit('ml'), density=1.03)


def test_same_counted_unit_converts_without_weight_per_item():
    assert convert(q(2, 'egg'), get_unit('eggs')).amount == 2


def test_different_counted_units_are_incompatible():
    # A clove and an egg are not the same item; never treat them as 1:1.
    with pytest.raises(IncompatibleUnitsError):
        convert(q(2, 'clove'), get_unit('piece'), weight_per_item=5)


@pytest.mark.parametrize('bad', [0, -5])
def test_non_positive_weight_per_item_is_rejected(bad):
    with pytest.raises(ValueError):
        normalise(q(1, 'egg'), weight_per_item=bad)


# --- lookup by name / alias ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ('alias', 'canonical'),
    [
        ('gram', 'g'),
        ('grams', 'g'),
        ('Kilograms', 'kg'),
        ('lbs', 'lb'),
        ('ounces', 'oz'),
        ('millilitres', 'ml'),
        ('milliliter', 'ml'),
        ('litre', 'l'),
        ('L', 'l'),
        ('teaspoons', 'us_tsp'),
        ('Tbsp', 'us_tbsp'),
        ('cup', 'us_cup'),
        ('cups', 'us_cup'),
        ('c', 'us_cup'),
        ('c.', 'us_cup'),
        ('C', 'us_cup'),
        ('US cup', 'us_cup'),
        ('uk cups', 'uk_cup'),
        ('imperial cup', 'uk_cup'),
        ('pint', 'us_pint'),
        ('pt', 'us_pint'),
        ('UK pint', 'uk_pint'),
        ('imperial pints', 'uk_pint'),
        ('quart', 'us_quart'),
        ('Quarts', 'us_quart'),
        ('qt', 'us_quart'),
        ('qt.', 'us_quart'),
        ('qts', 'us_quart'),
        ('US quart', 'us_quart'),
        ('US qt', 'us_quart'),
        ('UK qt', 'uk_quart'),
        ('imperial qt', 'uk_quart'),
        ('US pt', 'us_pint'),
        ('UK pt', 'uk_pint'),
        ('imperial pt', 'uk_pint'),
        ('UK quart', 'uk_quart'),
        ('uk quarts', 'uk_quart'),
        ('imperial quart', 'uk_quart'),
        ('gallon', 'us_gallon'),
        ('Gallons', 'us_gallon'),
        ('gal', 'us_gallon'),
        ('gal.', 'us_gallon'),
        ('US gallon', 'us_gallon'),
        ('us gal', 'us_gallon'),
        ('UK gallon', 'uk_gallon'),
        ('uk gal', 'uk_gallon'),
        ('imperial gallons', 'uk_gallon'),
        ('dl', 'dl'),
        ('decilitre', 'dl'),
        ('deciliters', 'dl'),
        ('cl', 'cl'),
        ('centilitres', 'cl'),
        ('centiliter', 'cl'),
        ('mg', 'mg'),
        ('milligram', 'mg'),
        ('Milligrams', 'mg'),
        ('fl oz', 'us_fl_oz'),
        ('fl. oz.', 'us_fl_oz'),
        ('fluid ounces', 'us_fl_oz'),
        ('UK fl oz', 'uk_fl_oz'),
        ('  cloves ', 'clove'),
        ('pieces', 'piece'),
        ('stick', 'stick'),
        ('Sticks', 'stick'),
        ('eggs', 'egg'),
    ],
)
def test_get_unit_by_alias(alias, canonical):
    assert get_unit(alias).name == canonical


def test_bare_cup_pint_quart_and_fl_oz_mean_us():
    # Documented decision: an unqualified cup / pint / quart / fl oz is the US unit.
    assert get_unit('cup') is get_unit('us_cup')
    assert get_unit('pint') is get_unit('us_pint')
    assert get_unit('quart') is get_unit('us_quart')
    assert get_unit('qt') is get_unit('us_quart')
    assert get_unit('gallon') is get_unit('us_gallon')
    assert get_unit('gal') is get_unit('us_gallon')
    assert get_unit('fl oz') is get_unit('us_fl_oz')


def test_unknown_unit_raises():
    with pytest.raises(UnknownUnitError):
        get_unit('smidgen')
    assert issubclass(UnknownUnitError, UnitError)


def test_every_alias_maps_to_one_unit():
    seen = {}
    for unit in units.UNITS.values():
        for alias in (unit.name, *unit.aliases):
            key = units._normalise_name(alias)
            assert seen.setdefault(key, unit.name) == unit.name, f'{alias!r} is ambiguous'


# --- value type -----------------------------------------------------------------------------------


def test_quantity_is_immutable_and_hashable():
    a = q(1, 'cup')
    with pytest.raises(AttributeError):
        a.amount = 2
    assert {a, q(1, 'us_cup')} == {a}


# --- purity ----------------------------------------------------------------------------------------


def test_domain_package_has_no_framework_or_database_imports():
    forbidden = {'fastapi', 'starlette', 'sqlite3', 'sqlalchemy', 'pydantic', 'recipeasy.main', 'recipeasy.config'}
    # The patch format (ADR-0003), the export format (#49) and the import draft are stored contracts validated with
    # pydantic models; pydantic does no I/O, so those three modules may use it. No other domain module may.
    allowed = {'patch.py': {'pydantic'}, 'export_format.py': {'pydantic'}, 'draft.py': {'pydantic'}}
    domain_dir = Path(units.__file__).parent
    for path in domain_dir.glob('*.py'):
        forbidden_here = forbidden - allowed.get(path.name, set())
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or '']
            else:
                continue
            for name in names:
                assert not any(name == f or name.startswith(f + '.') for f in forbidden_here), f'{path.name}: {name}'


def test_each_unit_names_its_measuring_system():
    # Metric units; US and UK units that differ between the two; units both share, and counts, have none.
    systems = {name: unit.system for name, unit in units.UNITS.items()}
    assert systems == {
        'g': 'metric',
        'kg': 'metric',
        'ml': 'metric',
        'l': 'metric',
        'dl': 'metric',
        'cl': 'metric',
        'mg': 'metric',
        'lb': None,
        'oz': None,
        'us_tsp': 'us',
        'us_tbsp': 'us',
        'us_fl_oz': 'us',
        'us_cup': 'us',
        'us_pint': 'us',
        'us_quart': 'us',
        'us_gallon': 'us',
        'uk_fl_oz': 'uk',
        'uk_cup': 'uk',
        'uk_pint': 'uk',
        'uk_quart': 'uk',
        'uk_gallon': 'uk',
        'il_tsp': 'il',
        'il_tbsp': 'il',
        'il_cup': 'il',
        'piece': None,
        'clove': None,
        'egg': None,
        'stick': None,
    }
