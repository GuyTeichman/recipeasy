"""Inferring a recipe's region from its text (#67, PR 3): `infer_region(lines, steps, names)`.

The plan's §6 cases and decision B, worked out by hand from the rules, not read from the code:

- Strong clues are the units a line is written in and oven temperatures. US: cups, quarts,
  gallons, °F. EU/UK: metric weights and volumes, UK (imperial) units, °C, gas mark. Neutral: tsp and
  tbsp (metric recipes use them too), oz, lb, pint and fl oz (older UK recipes use them as well), counts,
  sticks included ("2 sticks celery" is a count, not only US butter).
- A line's unit is the one it was typed in: "1 cup (125 g)" is a cup line, whatever it is stored as.
- Strong clues decide when they all point one way and no clue points the other.
- Weak clues are ingredient names ("all-purpose flour", "caster sugar"). They decide only when there are
  no strong clues, at least two different ones agree, and none disagree (decision B).
- Otherwise the region is unknown (None): never a default (rule 7).

Recipes are invented.
"""

import pytest

from recipeasy.domain.recipe import IngredientLine, Step
from recipeasy.domain.regions import RegionClue, RegionInference, infer_region


def line(quantity_text: str | None, unit: str | None, quantity: float | None = 1.0) -> IngredientLine:
    return IngredientLine(
        id=f'line-{quantity_text}-{unit}', position=0, quantity_text=quantity_text, quantity=quantity, unit=unit
    )


def step(text: str, temperature: float | None = None, temperature_unit: str | None = None) -> Step:
    return Step(id=f'step-{text}', position=0, text=text, temperature=temperature, temperature_unit=temperature_unit)


def us(text: str, *, weak: bool = False) -> RegionClue:
    return RegionClue('us', text, weak=weak)


def eu(text: str, *, weak: bool = False) -> RegionClue:
    return RegionClue('eu', text, weak=weak)


# --- The plan's cases ---


def test_cups_a_stick_and_fahrenheit_are_us():
    # "2 cups flour, 1 stick butter, bake at 350 °F": cups and °F, nothing against them. A stick is any
    # count ("2 sticks celery"), so it says nothing on its own.
    found = infer_region(
        [line('2 cups', 'cup', 2), line('1 stick', 'stick')], [step('Bake at 350 °F until golden.')], ()
    )
    assert found == RegionInference('us', (us('cups'), us('°F')))


def test_grams_and_celsius_are_eu():
    # "250 g flour, 180 °C", the temperature given in the step's own field this time.
    found = infer_region([line('250 g', 'g', 250)], [step('Bake until golden.', 180, 'C')], ())
    assert found == RegionInference('eu', (eu('grams'), eu('°C')))


@pytest.mark.parametrize(
    ('quantity', 'unit'),
    [(125, 'g'), (1, 'cup')],
    ids=['stored as its bracketed grams', 'stored as the cup'],
)
def test_a_cup_with_grams_in_brackets_and_celsius_is_mixed(quantity, unit):
    # "1 cup (125 g) flour … 180 °C": the cup is what was typed first, the bracketed grams don't count,
    # so the clues are a cup (US) and °C (EU): mixed, unknown, and every clue is given to say why.
    found = infer_region([line('1 cup (125 g)', unit, quantity)], [step('Bake at 180 °C.')], ())
    assert found == RegionInference(None, (us('cups'), eu('°C')))


def test_eggs_and_teaspoons_say_nothing():
    # "3 eggs, 2 tsp vanilla": a count and teaspoons are used everywhere.
    found = infer_region([line('3', None, 3), line('2 tsp', 'tsp', 2)], [step('Whisk.')], ())
    assert found == RegionInference(None, ())


# --- Strong clues ---


@pytest.mark.parametrize(
    ('quantity_text', 'unit', 'clue'),
    [
        ('2 cups', 'cup', us('cups')),
        ('1 c.', 'c', us('cups')),
        ('1 quart', 'quart', us('quarts')),
        ('1 gallon', 'gallon', us('gallons')),
        ('250 g', 'g', eu('grams')),
        ('1 kg', 'kg', eu('kilograms')),
        ('5 mg', 'mg', eu('milligrams')),
        ('250-300 ml', 'ml', eu('millilitres')),
        ('1 l', 'l', eu('litres')),
        ('2 dl', 'dl', eu('decilitres')),
        ('4 cl', 'cl', eu('centilitres')),
        ('1 UK pint', 'uk pint', eu('UK pints')),
        ('1 imperial cup', 'uk cup', eu('UK cups')),
        ('5 UK fl oz', 'uk fl oz', eu('UK fl oz')),
        ('1 UK quart', 'uk quart', eu('UK quarts')),
        ('1 UK gallon', 'uk gallon', eu('UK gallons')),
    ],
)
def test_a_line_unit_is_a_strong_clue(quantity_text, unit, clue):
    assert infer_region([line(quantity_text, unit)], [], ()) == RegionInference(clue.region, (clue,))


@pytest.mark.parametrize(
    ('quantity_text', 'unit'),
    [
        ('2 tsp', 'tsp'),
        ('1 tbsp', 'tbsp'),
        ('8 oz', 'oz'),
        ('1 lb', 'lb'),
        ('1 pint', 'pint'),
        ('4 fl oz', 'fl oz'),
        ('3', None),
        ('2 cloves', 'clove'),
        ('2 sticks', 'stick'),  # celery, cinnamon: a count, not only US butter
        ('2 sprigs', 'sprigs'),  # free text
        ('2', 'x'),  # a sub-recipe multiple
        ('a pinch', None),
    ],
)
def test_neutral_units_are_no_clue(quantity_text, unit):
    assert infer_region([line(quantity_text, unit)], [], ()) == RegionInference(None, ())


def test_the_stored_unit_counts_when_the_typed_text_names_none():
    # "2" typed with the unit picked separately: the stored unit is what the cook chose.
    assert infer_region([line('2', 'cup', 2)], [], ()) == RegionInference('us', (us('cups'),))


def test_a_line_saved_without_typed_text_counts_by_its_unit():
    assert infer_region([line(None, 'g', 200)], [], ()) == RegionInference('eu', (eu('grams'),))


def test_a_count_typed_with_grams_in_brackets_is_no_clue():
    # "1 stick (113 g)" is stored as 113 g (a dual unit); the cook wrote a stick, and the grams don't count.
    assert infer_region([line('1 stick (113 g)', 'g', 113)], [], ()) == RegionInference(None, ())


@pytest.mark.parametrize(
    ('text', 'clue'),
    [
        ('Preheat to 350°F (175°C).', us('°F')),  # the bracketed figure is a conversion for other readers
        ('Bake at 180 °C (350 °F).', eu('°C')),
        ('Heat the oven to 180C (160C fan).', eu('°C')),
    ],
)
def test_a_temperature_in_brackets_does_not_count(text, clue):
    assert infer_region([], [step(text)], ()) == RegionInference(clue.region, (clue,))


def test_a_count_with_a_bracketed_weight_and_no_unit_outside_is_no_clue():
    # "2 large eggs (100 g)" is stored as 100 g when the line's unit is g (a dual unit), as 2 when it is
    # eggs (quantity_from_text reads 100.0 and 2.0). Either way the cook wrote eggs: the grams don't count.
    for quantity, unit in [(100, 'g'), (2, 'egg'), (2, None)]:
        found = infer_region([line('2 large eggs (100 g)', unit, quantity)], [], ())
        assert found == RegionInference(None, ()), unit


def test_cups_with_eggs_baked_at_180c_are_mixed_so_the_eggs_get_no_us_grams():
    # "2 cups flour, 2 large eggs, bake at 180c": cups (US) and °C (EU) disagree: unknown, never US (rule 7).
    found = infer_region([line('2 cups', 'cup', 2), line('2 large', 'egg', 2)], [step('Bake at 180c until risen.')], ())
    assert found == RegionInference(None, (us('cups'), eu('°C')))


def test_each_clue_is_given_once_in_the_order_found():
    lines = [line('2 cups', 'cup'), line('1 quart', 'quart'), line('1 cup', 'cup')]
    found = infer_region(lines, [step('Heat to 350°F.'), step('Bake at 350 °F.', 350, 'F')], ())
    assert found == RegionInference('us', (us('cups'), us('quarts'), us('°F')))


def test_us_and_eu_units_together_are_mixed():
    found = infer_region([line('2 cups', 'cup'), line('100 g', 'g')], [], ())
    assert found == RegionInference(None, (us('cups'), eu('grams')))


def test_a_temperature_against_the_units_is_mixed():
    found = infer_region([line('200 g', 'g')], [step('Bake.', 350, 'F')], ())
    assert found == RegionInference(None, (eu('grams'), us('°F')))


@pytest.mark.parametrize(
    ('text', 'clue'),
    [
        ('Bake at 350°F.', us('°F')),
        ('Bake at 350 ° F.', us('°F')),
        ('Bake at 350 °f.', us('°F')),
        ('Bake at 160°c fan.', eu('°C')),
        ('Bake at 180c.', eu('°C')),
        ('Bake at 350f.', us('°F')),
        ('Bake at 350 degrees f.', us('°F')),
        ('Bake at 180 Degrees c.', eu('°C')),
        ('Bake at gas 4.', eu('gas mark')),
        ('Bake at gas mark ½ overnight.', eu('gas mark')),
        ('Bake at GAS MARK 4.', eu('gas mark')),
        ('Bake at 350 degrees F.', us('°F')),
        ('Bake at 350 degrees Fahrenheit.', us('°F')),
        ('Heat the oven to 350F.', us('°F')),
        ('Heat the oven to 350 F.', us('°F')),
        ('Bake at 350℉.', us('°F')),
        ('Bake at 180°C.', eu('°C')),
        ('Bake at 180 degrees C.', eu('°C')),
        ('Bake at 180 degrees Celsius.', eu('°C')),
        ('Bake at 180 degrees centigrade.', eu('°C')),
        ('Heat the oven to 180C (160C fan).', eu('°C')),
        ('Bake at 180℃.', eu('°C')),
        ('Bake at gas mark 4.', eu('gas mark')),
        ('Bake at Gas Mark 6 for 20 minutes.', eu('gas mark')),
    ],
)
def test_a_temperature_in_a_step_is_a_strong_clue(text, clue):
    assert infer_region([], [step(text)], ()) == RegionInference(clue.region, (clue,))


@pytest.mark.parametrize(
    'text',
    [
        'Stir in 2 C of the milk.',  # "C" for cups, not Celsius: no oven is at 2 degrees
        'Add 1 F of something.',
        'Fold in the flour.',
        'Chill for 30 minutes at 4 degrees.',  # no scale named
        'Heat to 350 for 20 minutes.',
        'Add vitamin C powder.',
        'Stir in 2 c of the milk.',
        'Turn off the gas and rest.',
    ],
)
def test_text_that_names_no_temperature_scale_is_no_clue(text):
    assert infer_region([], [step(text)], ()) == RegionInference(None, ())


# --- Weak clues (decision B) ---


def test_two_weak_clues_that_agree_decide_when_there_is_no_strong_one():
    found = infer_region([line('3', None, 3)], [], ['All-purpose flour', 'Baking soda'])
    assert found == RegionInference('us', (us('all-purpose flour', weak=True), us('baking soda', weak=True)))


def test_two_weak_eu_clues_decide():
    found = infer_region([], [], ['Caster sugar', 'Double cream, whipped'])
    assert found == RegionInference('eu', (eu('caster sugar', weak=True), eu('double cream', weak=True)))


def test_one_weak_clue_is_not_enough():
    found = infer_region([], [], ['Heavy cream', 'Eggs'])
    assert found == RegionInference(None, (us('heavy cream', weak=True),))


def test_the_same_weak_clue_twice_is_one_clue():
    found = infer_region([], [], ['Baking soda', 'baking soda'])
    assert found == RegionInference(None, (us('baking soda', weak=True),))


def test_weak_clues_that_disagree_decide_nothing():
    found = infer_region([], [], ['Plain flour', 'Caster sugar', 'Baking soda'])
    assert found == RegionInference(
        None, (eu('plain flour', weak=True), eu('caster sugar', weak=True), us('baking soda', weak=True))
    )


def test_weak_clues_do_not_decide_against_strong_ones():
    # Two US names cannot outvote grams: the clues are mixed.
    found = infer_region([line('200 g', 'g')], [], ['Heavy cream', 'All-purpose flour'])
    assert found == RegionInference(
        None, (eu('grams'), us('heavy cream', weak=True), us('all-purpose flour', weak=True))
    )


def test_a_weak_clue_against_unanimous_strong_ones_makes_them_mixed():
    # Cups and °F say US, but "caster sugar" is a UK name: a wrong region weighs eggs wrongly, so unknown.
    found = infer_region([line('2 cups', 'cup')], [step('Bake.', 350, 'F')], ['Caster sugar'])
    assert found == RegionInference(None, (us('cups'), us('°F'), eu('caster sugar', weak=True)))


def test_weak_clues_that_agree_with_strong_ones_are_not_listed_as_used():
    found = infer_region([line('2 cups', 'cup')], [], ['Baking soda'])
    assert found == RegionInference('us', (us('cups'),))


@pytest.mark.parametrize(
    ('name', 'clue'),
    [
        ('all purpose flour', us('all-purpose flour', weak=True)),
        ('ALL-PURPOSE FLOUR', us('all-purpose flour', weak=True)),
        ('Unbleached all-purpose flour', us('all-purpose flour', weak=True)),
        ('Confectioners’ sugar', us('confectioners’ sugar', weak=True)),
        ("confectioners' sugar", us('confectioners’ sugar', weak=True)),
        ('Powdered sugar', us('powdered sugar', weak=True)),
        ('Cornstarch', us('cornstarch', weak=True)),
        ('Self-rising flour', us('self-rising flour', weak=True)),
        ('Self-raising flour', eu('self-raising flour', weak=True)),
        ('Bicarbonate of soda', eu('bicarbonate of soda', weak=True)),
        ('Icing sugar', eu('icing sugar', weak=True)),
    ],
)
def test_weak_names_are_matched_by_their_words(name, clue):
    assert infer_region([], [], [name]) == RegionInference(None, (clue,))


@pytest.mark.parametrize('name', ['Flour', 'Sugar', 'Cream', 'Plainflour', 'Soda water', 'Cornflour'])
def test_other_names_are_no_clue(name):
    assert infer_region([], [], [name]) == RegionInference(None, ())
