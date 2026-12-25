"""An ingredient the page broke over several rows, and came back as several lines (#442). Invented lines."""

import json

import pytest

from recipeasy.domain import local_reading
from recipeasy.domain.wrapped_lines import joined


@pytest.mark.parametrize(
    ('lines', 'whole'),
    [
        (['2 cups rye flour', '(9 oz / 250g)'], ['2 cups rye flour (9 oz / 250g)']),
        (
            ['8 tablespoons salted butter', '(4 oz / 113g), cut into thin slices,', 'softened'],
            ['8 tablespoons salted butter (4 oz / 113g), cut into thin slices, softened'],
        ),
        (['1 cinnamon stick or', '½ teaspoon ground cinnamon'], ['1 cinnamon stick or ½ teaspoon ground cinnamon']),
        (['1 cinnamon stick', 'or ½ teaspoon ground cinnamon'], ['1 cinnamon stick or ½ teaspoon ground cinnamon']),
        (['200 g cheese (feta or', 'goat), crumbled'], ['200 g cheese (feta or goat), crumbled']),
        (['200 g cheese (feta,', 'about 1 cup)'], ['200 g cheese (feta, about 1 cup)']),
        (['3 pears, peeled and cut into', '½-inch cubes'], ['3 pears, peeled and cut into ½-inch cubes']),
        (['50 g butter,', 'melted and cooled'], ['50 g butter, melted and cooled']),
        (['50 g walnuts,', 'lightly toasted'], ['50 g walnuts, lightly toasted']),
        (['2 cups all-', 'purpose flour'], ['2 cups all-purpose flour']),
        (['1 מקל קינמון או', 'חצי כפית קינמון'], ['1 מקל קינמון או חצי כפית קינמון']),
        (['50 גרם דבש', '(3 כפות)'], ['50 גרם דבש (3 כפות)']),
        (['1 Zimtstange oder', '1 TL Zimt'], ['1 Zimtstange oder 1 TL Zimt']),
    ],
)
def test_a_line_that_goes_on_is_joined_to_the_one_before(lines, whole):
    assert [text for text, _ in joined(lines)] == whole


@pytest.mark.parametrize(
    'lines',
    [
        ['flour', 'salt', 'eggs'],  # lower case alone says nothing
        ['1 teaspoon baking', 'powder'],  # as likely an ingredient of its own
        ['2 eggs,', '100 g sugar,', 'salt'],  # a list with commas
        ['2 eggs,', 'red onion,', 'dried figs', 'flaxseed'],
        ['(100 g) flour', '(50 g) sugar'],  # amounts first
        ['2 eggs', '(50 g) sugar'],
        ['1 egg (large', '100 g flour', '(50 g) sugar'],  # a bracket never closed
        ['Butter and sugar for the tins', '1 egg'],
        ['2 ביצים,', 'מלח'],
        ['(optional)'],  # nothing before it
        ['2 eggs', ''],
    ],
)
def test_a_line_that_may_be_its_own_ingredient_stays(lines):
    assert joined(lines) == [(line, False) for line in lines]


def test_a_joined_line_with_two_amounts_or_none_is_doubtful():
    assert joined(['1 cinnamon stick or', '½ teaspoon ground cinnamon'])[0][1]
    assert joined(['Seeds of a pod or', 'some extract'])[0][1]
    assert not joined(['2 cups rye flour', '(9 oz / 250g)'])[0][1]


def test_a_reading_has_its_wrapped_lines_joined_and_the_doubtful_one_marked():
    lines = ['2 cups rye flour', '(9 oz / 250g)', '1 cinnamon stick or', '2 teaspoons ground cinnamon', '3 eggs']
    asked = {
        **{'kind': 'recipe', 'variant_of': None, 'title': 'Invented loaf', 'description': None, 'yield_text': None},
        **{'servings_text': None, 'work_time_min': None, 'total_time_min': None, 'tin_size': None, 'equipment': None},
        **{'ingredient_groups': [{'label': None, 'lines': lines}], 'steps': ['Bake.'], 'notes': None, 'changes': []},
    }
    recipe = local_reading.completed(json.dumps({'recipes': [asked]}), from_image=True)['recipes'][0]
    assert recipe['ingredient_groups'][0]['lines'] == [
        '2 cups rye flour (9 oz / 250g)',
        '1 cinnamon stick or 2 teaspoons ground cinnamon',
        '3 eggs',
    ]
    assert recipe['unsure'] == ['ingredient_groups.0.lines.1']


def test_a_sign_that_is_no_number_before_a_unit_is_marked_in_a_scan():
    """A fraction the model could not read may come back as a letter: "þ cup sugar"."""
    assert local_reading.has_lost_amount('þ cup sugar')
    assert not local_reading.has_lost_amount('a cup of sugar')
    assert not local_reading.has_lost_amount('½ cup sugar')
    assert not local_reading.has_lost_amount('1 cup sugar')
    assert not local_reading.has_lost_amount('ל קמח')
