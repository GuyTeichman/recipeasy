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
    *('cs', 'càs', 'cas', 'cuil. à soupe', 'cuill. à soupe', 'cuillère à soupe', 'cuillères à soupe'),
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
        ('200 gr farine', '200 gr', 200, 'g', 'farine'),
        ('1 pièce de gingembre', '1 pièce', 1, 'piece', 'de gingembre'),  # accents are ignored in unit names
        ('2 gr. onions', '2', 2, None, 'gr. onions'),  # as likely "green": left in the text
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
        # Capitals, other accents, brackets, and the other languages that write a spoon "c.".
        '1 C. DE AZÚCAR',
        "1 C. D'HUILE",
        '1 C. SOPERA DE AZÚCAR',
        '1 c. á table de miel',
        '1 c. (à soupe) de miel',
        '1 c. sopa de azúcar',
        '1 c. postre de azúcar',
        '1 c. rasa de azúcar',
        '1 c. bombée de sucre',
        '1 c. da tè di zucchero',
        '1 c. di zucchero',
        '1 c. chá de sal',
        '1 c.s. de miel',
        '1 c. a s. miel',
        '1 C. A.C. flour',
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
        # An initial, an abbreviation or a brand after the cup is the name's.
        ('1 c. s.r. flour', 'us_cup', 's.r. flour'),
        ('1 c s/r flour', 'us_cup', 's/r flour'),
        ('1 c. S. Pellegrino', 'us_cup', 'S. Pellegrino'),
        ("1 c S'mores mix", 'us_cup', "S'mores mix"),
        ("1 c a s'mores mix", 'us_cup', "a s'mores mix"),
        ('1 c a cafe blend', 'us_cup', 'a cafe blend'),
        ('1 c café de olla', 'us_cup', 'café de olla'),
        ('1 c. a s.r. flour', 'us_cup', 'a s.r. flour'),
        ('1 c S&W beans', 'us_cup', 'S&W beans'),
        ('1 c c flour', 'us_cup', 'c flour'),
        ('1 c the best flour', 'us_cup', 'the best flour'),
        ('1 c a good honey', 'us_cup', 'a good honey'),
        ('1 c du Puy lentils', 'us_cup', 'du Puy lentils'),
        ('1 c cafe mocha mix', 'us_cup', 'cafe mocha mix'),
        ('1 c. soupe mix', 'us_cup', 'soupe mix'),
        ('1 c à la king sauce', 'us_cup', 'à la king sauce'),
        ('1 c crème de cassis', 'us_cup', 'crème de cassis'),
        ('1 c pico de gallo', 'us_cup', 'pico de gallo'),
        ('1 c dulce de leche', 'us_cup', 'dulce de leche'),
        ('1 C DE CECCO PASTA', 'us_cup', 'DE CECCO PASTA'),
        ("1 c D'Artagnan duck fat", 'us_cup', "D'Artagnan duck fat"),
        ('1 c de veined shrimp', 'us_cup', 'de veined shrimp'),
        ('1 lb de Cecco pasta', 'lb', 'de Cecco pasta'),
        ('500 g de Cecco pasta', 'g', 'de Cecco pasta'),
        ("2 d'anjou pears", None, "d'anjou pears"),
        ('1 box de veined shrimp', 'box', 'de veined shrimp'),
        ("2 d'Anjou pears", None, "d'Anjou pears"),
    ],
)
def test_an_english_line_reads_as_before(text, unit, name):
    parsed = parse_ingredient_line(text)
    assert (parsed.unit, parsed.name) == (unit, name)


def test_cc_and_tasse_are_no_unit_of_the_table():
    # "cc" is a cuillère à café, or a cubic centimetre; a tasse is anything from 150 to 250 ml.
    for name in ('cc', 'c.c.', 'c s', 'tasse', 'tasses'):
        with pytest.raises(UnknownUnitError):
            get_unit(name)


@pytest.mark.parametrize('typed', ['1 c. à table', '1 c. á table', '250 c.c.', '1 c. de miel', '1 c/s'])
def test_the_form_offers_no_us_cup_for_what_the_parser_leaves_alone(typed):
    # The same check as the parser's: on a line in ml, a named US cup would be offered as the line's unit.
    assert text_unit_problem(typed, 'ml') is None
    # An English cup is still named.
    for english in ('1 c. s.r. flour', '1 c A&S flour', '1 c. of flour'):
        assert text_unit_problem(english, 'ml').unit.name == 'us_cup'


@pytest.mark.parametrize(
    'text',
    [
        '1 c. à soupe à 2 c. à soupe de miel',
        '1 à 2 c. à soupe de miel',
        '200 g à 250 g de farine',
        '1 c. à 2 c. de farine',
    ],
)
@pytest.mark.parametrize('form', ['NFC', 'NFD'])
def test_a_french_range_is_unparsed_as_an_unreadable_english_one_is(text, form):
    assert parse_ingredient_line(unicodedata.normalize(form, text)).status is ParseStatus.UNPARSED


def test_a_short_abbreviation_is_read_with_an_assumption():
    # "cs" may be a case, and "gr" something else: read, and highlighted.
    for text in ('2 cs miel', '200 gr farine'):
        assert parse_ingredient_line(text).confidence['unit'] == 'medium'


def test_unit_names_ignore_accents():
    assert get_unit('pièces') is get_unit('piece')
    assert get_unit('CUILLÈRES À SOUPE') is get_unit('cuilleres a soupe')


@pytest.mark.parametrize(
    ('line', 'name'),
    [
        ("200 g d'épinards", 'épinards'),
        ("200 g d'e\u0301pinards", 'e\u0301pinards'),
        ('1 c. à soupe d\u2019échalotes', 'échalotes'),
        ("200 g D'ÉPINARDS", 'ÉPINARDS'),
        ('200 g DE ÉPINARDS', 'ÉPINARDS'),
        ('200 g de pollo', 'pollo'),
    ],
)
def test_an_of_before_an_accented_name_is_dropped_too(line, name):
    assert parse_ingredient_line(line).name == name
