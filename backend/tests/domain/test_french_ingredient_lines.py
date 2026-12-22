"""Reading French spoons (#296), and never taking another language's "c." for a US cup.

Every line here is invented. A "cuillère à soupe" is 15 ml and a "cuillère à café" (or "à thé") 5 ml; a "tasse" has no
single size.
"""

import unicodedata

import pytest

from recipeasy.domain.ingredient_parser import ParseStatus, parse_ingredient_line
from recipeasy.domain.ranges import text_unit_problem
from recipeasy.domain.recipe import IngredientLine
from recipeasy.domain.regions import infer_region
from recipeasy.domain.units import UnknownUnitError, get_unit

TABLESPOONS = [
    *('c. à soupe', 'c à soupe', 'c.à soupe', 'c. a soupe', 'C. À SOUPE', 'c. à s.', 'c.à.s', 'c.à.s.', 'c. a s.'),
    *('cs', 'c.s.', 'càs', 'cas', 'cuil. à soupe', 'cuill. à soupe', 'cuillère à soupe', 'cuillères à soupe'),
    *('cuillere a soupe', 'cuillerée à soupe'),
]
TEASPOONS = [
    *('c. à café', 'c à café', 'c. a cafe', 'c. à c.', 'c.à.c', 'càc', 'cac', 'cuil. à café', 'cuillère à café'),
    *('cuillères à café', 'cuillerées à café', 'c. à thé', 'cuillère à thé', 'cuillères à the'),
]


@pytest.mark.parametrize('form', ['NFC', 'NFD'])
@pytest.mark.parametrize(('typed', 'millilitres'), [*((t, 15.0) for t in TABLESPOONS), *((t, 5.0) for t in TEASPOONS)])
def test_a_french_spoon_is_15_or_5_ml(typed, millilitres, form):
    typed = unicodedata.normalize(form, typed)
    parsed = parse_ingredient_line(f'2 {typed} de miel')
    assert (parsed.quantity_text, parsed.quantity, parsed.name) == (f'2 {typed}', 2, 'miel')
    unit = get_unit(parsed.unit)
    assert unit.factor == millilitres
    # The text a save sends back names the same unit, and it says nothing about the recipe's region.
    assert text_unit_problem(parsed.quantity_text, parsed.unit) is None
    line = IngredientLine(id='l', position=0, quantity=2, unit=parsed.unit, quantity_text=parsed.quantity_text)
    assert infer_region([line], [], []).clues == ()


@pytest.mark.parametrize(
    ('text', 'quantity_text', 'quantity', 'unit', 'name'),
    [
        ('1 c. à soupe honey', '1 c. à soupe', 1, 'il_tbsp', 'honey'),
        ("1/2 cuillère à soupe d'huile", '1/2 cuillère à soupe', 0.5, 'il_tbsp', 'huile'),
        ('1 c. à café d’eau', '1 c. à café', 1, 'il_tsp', 'eau'),
        ('1-2 c. à soupe de miel', '1-2 c. à soupe', 2, 'il_tbsp', 'miel'),
        # The metric amount is preferred, as after an English spoon.
        ('1 c. à soupe (15 ml) de miel', '1 c. à soupe (15 ml)', 15, 'ml', 'miel'),
        ('Miel 2 c. à soupe', '2 c. à soupe', 2, 'il_tbsp', 'Miel'),
        ('200 g de farine', '200 g', 200, 'g', 'farine'),
        # A cup of no single size: free text, to weigh by hand.
        ('1 tasse de farine', '1 tasse', 1, 'tasse', 'farine'),
        ('2 tasses de lait', '2 tasses', 2, 'tasses', 'lait'),
    ],
)
def test_a_french_line_is_split_into_its_parts(text, quantity_text, quantity, unit, name):
    parsed = parse_ingredient_line(text)
    assert parsed.status is ParseStatus.PARSED
    assert (parsed.quantity_text, parsed.quantity, parsed.unit, parsed.name) == (quantity_text, quantity, unit, name)


@pytest.mark.parametrize(
    'text',
    [
        '1 c. à table de miel',
        '1 c. à dessert de miel',
        '1 c. soupe de miel',
        '1 c. de azúcar',
        "1 c. d'huile",
        '1 c. sopera de azúcar',
        '1 c/s de azúcar',
        '250 c.c. de agua',
        '1 t. de farine',
    ],
)
@pytest.mark.parametrize('form', ['NFC', 'NFD'])
def test_an_unknown_abbreviation_is_left_in_the_text_never_a_cup_or_spoon(text, form):
    text = unicodedata.normalize(form, text)
    parsed = parse_ingredient_line(text)
    assert parsed.unit is None
    assert parsed.name == text.split(' ', 1)[1]
    assert parsed.confidence['unit'] == 'medium'  # highlighted in the review


@pytest.mark.parametrize(
    ('text', 'unit', 'name'),
    [
        ('1 c flour', 'us_cup', 'flour'),
        ('1 c. sugar', 'us_cup', 'sugar'),
        ('1 C milk', 'us_cup', 'milk'),
        ('1 c. cocoa', 'us_cup', 'cocoa'),
        ('1 c almonds', 'us_cup', 'almonds'),
        ('1 c. of desiccated coconut', 'us_cup', 'desiccated coconut'),
        ('1 c. C&H sugar', 'us_cup', 'C&H sugar'),
        ('1 c. De Cecco pasta', 'us_cup', 'De Cecco pasta'),
        ('1 c/240 ml milk', 'us_cup', 'milk'),
        ('1 t. salt', 'us_tsp', 'salt'),
        ("2 d'Anjou pears", None, "d'Anjou pears"),
    ],
)
def test_an_english_line_reads_as_before(text, unit, name):
    parsed = parse_ingredient_line(text)
    assert (parsed.unit, parsed.name) == (unit, name)


def test_cc_and_tasse_are_no_unit_of_the_table():
    # "cc" is a cuillère à café, or a cubic centimetre; a tasse is anything from 150 to 250 ml.
    for name in ('cc', 'c.c.', 'tasse', 'tasses'):
        with pytest.raises(UnknownUnitError):
            get_unit(name)
