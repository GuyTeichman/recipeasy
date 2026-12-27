"""Tests for the normalised quantity of an ingredient line: grams or millilitres, or nothing.

Every expected value is worked out by hand in a comment next to it, not taken from the code.
Sample ingredients are invented.
"""

import math
from dataclasses import replace

import pytest

from recipeasy.domain.catalogue import Ingredient, ItemSize, ItemWeight
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.recipe import (
    IngredientLine,
    Recipe,
    Step,
    is_multiple_unit,
    normalise_line,
    normalise_multiple,
    quantity_given_by_text,
    validate_recipe,
)

EGG = Ingredient(
    id='i-egg',
    name='Duck egg',
    default_item_size=ItemSize.M,
    item_weights={ItemSize.M: ItemWeight(70.0), ItemSize.L: ItemWeight(80.0)},
)
GARLIC = Ingredient(id='i-garlic', name='Black garlic')  # no weight per item recorded
SYRUP = Ingredient(id='i-syrup', name='Date syrup', density_g_per_ml=1.4)
OIL = Ingredient(id='i-oil', name='Pistachio oil')  # no density recorded


def line(quantity, unit, *, ingredient_id=None, sub_recipe_id=None, item_size=None):
    return IngredientLine(
        id='l1',
        position=0,
        quantity=quantity,
        unit=unit,
        ingredient_id=ingredient_id,
        sub_recipe_id=sub_recipe_id,
        item_size=item_size,
    )


def normalised(line_, ingredient):
    quantity = normalise_line(line_, ingredient)
    return None if quantity is None else (quantity.amount, quantity.unit.name)


def test_mass_normalises_to_grams():
    # 1.5 kg = 1500 g
    assert normalised(line(1.5, 'kg', ingredient_id=SYRUP.id), SYRUP) == (pytest.approx(1500.0), 'g')


def test_volume_normalises_to_millilitres_without_needing_density():
    # 2 US cups = 2 * 8 * 29.5735295625 ml = 473.176473 ml; normalising volume never crosses to weight.
    assert normalised(line(2, 'cups', ingredient_id=OIL.id), OIL) == (pytest.approx(473.176473), 'ml')


def test_counted_unit_uses_the_lines_item_size():
    # 2 large eggs * 80 g = 160 g
    assert normalised(line(2, 'eggs', ingredient_id=EGG.id, item_size='l'), EGG) == (pytest.approx(160.0), 'g')


def test_bare_count_uses_the_ingredients_default_size():
    # "3 duck eggs", no unit, no size: the default size is m, 3 * 70 g = 210 g
    assert normalised(line(3, None, ingredient_id=EGG.id), EGG) == (pytest.approx(210.0), 'g')


@pytest.mark.parametrize(
    ('line_', 'ingredient'),
    [
        (line(2, 'cloves', ingredient_id=GARLIC.id), GARLIC),  # no weight per item: never guessed
        (line(1, 'xl', ingredient_id=EGG.id, item_size='xl'), EGG),  # 'xl' is no unit
        (line(1, 'eggs', ingredient_id=EGG.id, item_size='s'), EGG),  # no weight for size s
        (line(1, 'cans', ingredient_id=SYRUP.id), SYRUP),  # free-text unit
        (line(None, 'g', ingredient_id=SYRUP.id), SYRUP),  # "to taste": no quantity
        (line(2, 'x', sub_recipe_id='r-sponge'), None),  # a multiple of a sub-recipe's yield
        (line(1, 'piece', sub_recipe_id='r-sponge'), None),  # a sub-recipe has no weight per item
    ],
)
def test_impossible_conversion_gives_no_normalised_quantity(line_, ingredient):
    assert normalise_line(line_, ingredient) is None


def test_sub_recipe_line_in_grams_normalises():
    # 400 g of a sub-recipe = 400 g
    assert normalised(line(400, 'g', sub_recipe_id='r-cream'), None) == (pytest.approx(400.0), 'g')


# ---- validation: a sub-recipe line is one multiple ----


@pytest.mark.parametrize('text', ['1-2', '1 to 2', 'about 1-2'])
def test_a_sub_recipe_line_whose_text_is_a_range_is_refused(text):
    sub = IngredientLine(id='l1', position=0, quantity_text=text, quantity=2, unit='x', sub_recipe_id='r-curd')
    with pytest.raises(InvalidFieldError) as error:
        validate_recipe(Recipe(id='r1', title='Tart', lines=(sub,)))
    assert error.value.loc == ('lines', 0, 'quantity_text')
    assert error.value.message == 'a sub-recipe line takes a single amount or multiple, not a range'


def test_a_sub_recipe_line_with_one_number_or_no_text_is_valid():
    lines = (
        IngredientLine(id='l1', position=0, quantity_text='1-1/2', quantity=1.5, unit='x', sub_recipe_id='r-a'),
        IngredientLine(id='l2', position=1, quantity_text=None, quantity=2, unit='x', sub_recipe_id='r-b'),
    )
    validate_recipe(Recipe(id='r1', title='Tart', lines=lines))  # no error


def test_only_a_sub_recipe_line_can_name_a_variant():
    lines = (
        IngredientLine(id='l1', position=0, quantity=2, unit='x', sub_recipe_id='r-a', sub_recipe_variant_id='v-a'),
        IngredientLine(id='l2', position=1, quantity=100, unit='g', ingredient_id='i-a', sub_recipe_variant_id='v-b'),
    )
    with pytest.raises(InvalidFieldError) as error:
        validate_recipe(Recipe(id='r1', title='Tart', lines=lines))
    assert error.value.loc == ('lines', 1, 'sub_recipe_variant_id')
    validate_recipe(Recipe(id='r1', title='Tart', lines=lines[:1]))  # the sub-recipe line alone is fine


def test_a_lines_sub_recipe_yield_is_not_part_of_its_equality():
    # Read with a stored line but never sent by a client: a stored line and the same line as a
    # request must compare equal (diffing a variant against its base relies on it).
    request = line(400, 'g', sub_recipe_id='r-cream')
    stored = IngredientLine(**{**request.__dict__, 'sub_recipe_yield_quantity': 1, 'sub_recipe_yield_unit': 'kg'})
    assert stored == request
    assert hash(stored) == hash(request)


# ---- a sub-recipe multiple, however it is spelled ----


@pytest.mark.parametrize('unit', ['x', 'X', ' x ', '×', 'times', 'recipe', 'Recipes', 'batch', 'BATCHES'])
def test_every_spelling_of_a_multiple_is_one(unit):
    assert is_multiple_unit(unit)


@pytest.mark.parametrize('unit', [None, '', 'g', 'cookies', 'batchs', 'xx'])
def test_other_units_are_not_a_multiple(unit):
    assert not is_multiple_unit(unit)


@pytest.mark.parametrize(
    ('quantity', 'unit'),
    [(0.5, '×'), (0.5, 'recipe'), (1, 'Batch'), (0.5, None), (0.5, '  '), (2, 'x')],
)
def test_a_sub_recipe_multiple_is_stored_as_x_keeping_its_text(quantity, unit):
    typed = replace(line(quantity, unit, sub_recipe_id='r-ganache'), quantity_text='as typed')
    stored = normalise_multiple(typed)
    assert stored == replace(typed, unit='x')  # only the unit changes: quantity and text are kept


@pytest.mark.parametrize(
    'typed',
    [
        line(400, 'g', sub_recipe_id='r-ganache'),  # an amount, not a multiple
        line(None, None, sub_recipe_id='r-ganache'),  # "as needed": no number for a bare unit to describe
        line(2, None, ingredient_id=EGG.id),  # a bare count of an ingredient stays a count
        line(2, 'batch', ingredient_id=EGG.id),  # only a sub-recipe has multiples
    ],
)
def test_other_lines_keep_their_unit(typed):
    assert normalise_multiple(typed) == typed


def test_a_multiple_word_that_is_the_sub_recipes_yield_unit_is_kept():
    typed = replace(line(1, 'batch', sub_recipe_id='r-stock'), sub_recipe_yield_unit='batches')
    assert normalise_multiple(typed) == typed  # 1 of its 2 batches: an amount of its yield, not 1x
    assert normalise_multiple(typed).unit == 'batch'


@pytest.mark.parametrize(('text', 'plain'), [('1/2', True), ('\u00bd batch', True), ('3 pieces', False), (None, True)])
def test_a_bare_sub_recipe_number_is_a_multiple_only_when_its_text_names_no_unit(text, plain):
    typed = replace(line(0.5, None, sub_recipe_id='r-ganache'), quantity_text=text)
    assert (normalise_multiple(typed).unit == 'x') is plain


# ---- servings and measured weight (#75) ----


@pytest.mark.parametrize(
    'fields',
    [
        {'servings_low': 8},
        {'servings_low': 8, 'servings_high': 10},
        {'servings_low': 4, 'servings_high': 4},
        {'measured_weight_g': 1200.0},
        {'measured_weight_g': 0.5, 'servings_low': 1},
    ],
)
def test_servings_and_a_measured_weight_are_valid(fields):
    validate_recipe(Recipe(id='r1', title='Fig loaf', **fields))  # no error


@pytest.mark.parametrize(
    ('fields', 'field'),
    [
        ({'servings_low': 0}, 'servings_low'),
        ({'servings_low': -1}, 'servings_low'),
        ({'servings_low': 2.5}, 'servings_low'),  # a stored count of servings is whole
        ({'servings_high': 10}, 'servings_high'),  # a high end needs a low one
        ({'servings_low': 10, 'servings_high': 8}, 'servings_high'),
        ({'servings_low': 8, 'servings_high': 9.5}, 'servings_high'),
        ({'measured_weight_g': 0.0}, 'measured_weight_g'),
        ({'measured_weight_g': -3.0}, 'measured_weight_g'),
        ({'measured_weight_g': math.inf}, 'measured_weight_g'),
        ({'measured_weight_g': math.nan}, 'measured_weight_g'),
    ],
)
def test_bad_servings_or_measured_weight_are_refused_naming_the_field(fields, field):
    with pytest.raises(InvalidFieldError) as error:
        validate_recipe(Recipe(id='r1', title='Fig loaf', **fields))
    assert error.value.loc == (field,)


# ---- the numbers the API's bodies bound, whoever the caller is ----

YEAR = 31_622_400  # 366 days in seconds, the longest time


def sized(**fields) -> Recipe:
    """A recipe with one line and one step, given the fields named `line_...` and `step_...`."""
    of = {
        part: {k.removeprefix(part): v for k, v in fields.items() if k.startswith(part)} for part in ('line_', 'step_')
    }
    own = {k: v for k, v in fields.items() if not k.startswith(('line_', 'step_'))}
    line = IngredientLine(id='l1', position=0, ingredient_id='i1', unit='g', **of['line_'])
    step = Step(id='s1', position=0, text='Bake.', **of['step_'])
    return Recipe(id='r1', title='Fig loaf', lines=(line,), steps=(step,), **own)


@pytest.mark.parametrize(
    'fields',
    [
        {'complexity': 1},
        {'complexity': 10},
        {'work_time_s': 0, 'total_time_s': YEAR},
        {'servings_low': 1, 'servings_high': 10_000},
        {'yield_quantity': 0.001, 'yield_unit': 'kg'},
        {'yield_quantity': 1e308, 'yield_unit': 'kg'},  # no kitchen's, but finite, and always accepted (#327)
        {'line_quantity': 0.001},
        {'step_duration_s': 0},
        {'step_duration_s': YEAR},
        {'step_temperature': -18.0, 'step_temperature_unit': 'C'},
    ],
)
def test_values_at_the_bounds_are_valid(fields):
    validate_recipe(sized(**fields))  # no error


@pytest.mark.parametrize(
    ('fields', 'loc'),
    [
        ({'complexity': 0}, ('complexity',)),
        ({'complexity': 99}, ('complexity',)),
        ({'work_time_s': -5}, ('work_time_s',)),
        ({'work_time_s': YEAR + 1}, ('work_time_s',)),
        ({'total_time_s': -1}, ('total_time_s',)),
        ({'total_time_s': 2**70}, ('total_time_s',)),  # past SQLite's INTEGER
        ({'servings_low': 10_001}, ('servings_low',)),
        ({'servings_low': 1, 'servings_high': 10_001}, ('servings_high',)),
        ({'yield_quantity': 0, 'yield_unit': 'kg'}, ('yield_quantity',)),
        ({'yield_quantity': math.inf, 'yield_unit': 'kg'}, ('yield_quantity',)),
        ({'yield_quantity': math.nan, 'yield_unit': 'kg'}, ('yield_quantity',)),
        ({'line_quantity': 0}, ('lines', 0, 'quantity')),
        ({'line_quantity': -1}, ('lines', 0, 'quantity')),
        ({'line_quantity': math.inf}, ('lines', 0, 'quantity')),
        ({'step_duration_s': -1}, ('steps', 0, 'duration_s')),
        ({'step_duration_s': YEAR + 1}, ('steps', 0, 'duration_s')),
        ({'step_temperature': math.inf, 'step_temperature_unit': 'C'}, ('steps', 0, 'temperature')),
    ],
)
@pytest.mark.parametrize('stored', [False, True])
def test_values_past_the_bounds_are_refused_naming_the_field(fields, loc, stored):
    with pytest.raises(InvalidFieldError) as error:
        validate_recipe(sized(**fields), stored=stored)
    assert error.value.loc == loc


@pytest.mark.parametrize('title', ['a' * 50, '  ' + 'a' * 50 + ' ', 'ע' * 50])
def test_a_title_of_50_characters_is_valid(title):
    validate_recipe(Recipe(id='r1', title=title))  # no error


def test_a_longer_title_is_refused_unless_it_was_stored_and_is_unchanged():
    long = Recipe(id='r1', title='a' * 51)
    for before in (None, Recipe(id='r1', title='Fig loaf'), Recipe(id='r1', title='b' * 51)):
        with pytest.raises(InvalidFieldError, match='at most 50 characters, and this is 51') as error:
            validate_recipe(long, before=before)
        assert error.value.loc == ('title',)
    validate_recipe(long, before=long)
    validate_recipe(long, before=Recipe(id='r1', title=' ' + 'a' * 51 + ' '))  # the form trims
    validate_recipe(long, stored=True)


# ---- the length of a recipe's other free text (#365) ----

INGREDIENT_LINE = IngredientLine(id='l1', position=0, ingredient_id='i-egg', quantity_text='2', quantity=2.0)
STEP = Step(id='s1', position=0, text='Whisk the eggs.')

# Each free-text field, the recipe with it at `length` characters, where the error points, and its cap and name.
TEXT_FIELDS = [
    (lambda n: Recipe(id='r1', title='Fig loaf', description='d' * n), ('description',), 5000, 'the description'),
    (
        lambda n: Recipe(id='r1', title='Fig loaf', yield_quantity=1.0, yield_unit='u' * n),
        ('yield_unit',),
        200,
        'the yield unit',
    ),
    (lambda n: Recipe(id='r1', title='Fig loaf', yield_label='y' * n), ('yield_label',), 200, 'the yield label'),
    (lambda n: Recipe(id='r1', title='Fig loaf', tin_size='t' * n), ('tin_size',), 200, 'the tin size'),
    (lambda n: Recipe(id='r1', title='Fig loaf', source='s' * n), ('source',), 2048, 'the source'),
    (lambda n: Recipe(id='r1', title='Fig loaf', notes='n' * n), ('notes',), 10000, 'the notes'),
    (
        lambda n: Recipe(id='r1', title='Fig loaf', lines=(replace(INGREDIENT_LINE, group_label='g' * n),)),
        ('lines', 0, 'group_label'),
        200,
        "a group's name",
    ),
    (
        lambda n: Recipe(id='r1', title='Fig loaf', lines=(replace(INGREDIENT_LINE, prep_note='p' * n),)),
        ('lines', 0, 'prep_note'),
        500,
        'a prep note',
    ),
    (
        lambda n: Recipe(id='r1', title='Fig loaf', lines=(replace(INGREDIENT_LINE, unit='u' * n),)),
        ('lines', 0, 'unit'),
        200,
        "a line's unit",
    ),
    (
        lambda n: Recipe(id='r1', title='Fig loaf', steps=(replace(STEP, text='w' * n),)),
        ('steps', 0, 'text'),
        5000,
        'a step',
    ),
]


@pytest.mark.parametrize(('make', 'loc', 'cap', 'name'), TEXT_FIELDS, ids=[str(field[1]) for field in TEXT_FIELDS])
def test_free_text_is_refused_past_its_cap_naming_the_field_and_the_cap(make, loc, cap, name):
    validate_recipe(make(cap))  # at the cap: no error
    with pytest.raises(InvalidFieldError) as error:
        validate_recipe(make(cap + 1))
    assert error.value.loc == loc
    assert str(error.value) == f'at most {cap:,} characters for {name}, and this is {cap + 1:,}: shorten it'


@pytest.mark.parametrize(('make', 'loc', 'cap', 'name'), TEXT_FIELDS, ids=[str(field[1]) for field in TEXT_FIELDS])
def test_longer_free_text_stored_before_the_cap_is_kept_until_it_is_changed(make, loc, cap, name):
    long = make(cap + 1)
    validate_recipe(long, stored=True)  # an export's or a backup's
    validate_recipe(long, before=long)  # an edit leaving it as it was
    with pytest.raises(InvalidFieldError) as error:
        validate_recipe(make(cap + 2), before=long)  # changed, and still too long: shorten it to save
    assert error.value.loc == loc
    validate_recipe(make(cap), before=long)  # shortened


def test_the_spaces_around_a_step_do_not_count_and_letters_are_counted_one_each():
    validate_recipe(Recipe(id='r1', title='Fig loaf', steps=(replace(STEP, text='\n ' + 'ע' * 5000 + ' \n'),)))


def test_a_long_text_stored_with_spaces_around_it_is_as_stored_once_the_form_trims_them():
    before = Recipe(
        id='r1', title='Fig loaf', notes='n' * 10_001 + '\n', steps=(replace(STEP, text='w' * 5001 + '\n'),)
    )
    validate_recipe(replace(before, notes='n' * 10_001, steps=(replace(STEP, text=' ' + 'w' * 5001),)), before=before)


def test_a_long_step_moved_to_another_place_is_still_as_stored():
    long = replace(STEP, text='w' * 5001)
    before = Recipe(id='r1', title='Fig loaf', steps=(long,))
    first = replace(STEP, id='s0', text='Grease the tin.')
    validate_recipe(replace(before, steps=(first, replace(long, position=1))), before=before)


# ---- the quantity a line saved with text alone stores (#17), unit-aware ----


@pytest.mark.parametrize(
    ('text', 'unit', 'quantity'),
    [
        ('1/2 tsp (3g)', 'g', 3),  # the lone bracketed 3 g is in the line's unit: 3 g, not half a gram
        ('1/2 tsp (3g)', 'us_tsp', 0.5),  # in teaspoons the leading 1/2 is the amount
        ('1/2c (100g)', 'g', 100),
        ('6 fl oz', 'us_fl_oz', 6),
        ('2', 'g', 2),
        ('1 1/2 cups', 'us_cup', 1.5),  # 1 + 1/2
        ('2-3', 'g', 3),  # a range stores its high end, as before
        ('2-3 cups', 'us_cup', 3),
        ('a pinch', 'g', None),
    ],
)
def test_quantity_given_by_text_reads_the_number_in_the_line_unit(text, unit, quantity):
    assert quantity_given_by_text(text, unit, sub_recipe=False, loc=('lines', 0)) == quantity


@pytest.mark.parametrize('text', ['1/2 cup', '1/2 tsp', '1/2 tsp (about 3g)', '1-2 cups'])
def test_quantity_given_by_text_refuses_text_in_another_unit(text):
    # Read alone each is 0.5 or 2 of something else; stored in g it would be a number no one wrote.
    with pytest.raises(InvalidFieldError) as error:
        quantity_given_by_text(text, 'g', sub_recipe=False, loc=('lines', 0))
    assert error.value.loc == ('lines', 0, 'quantity_text')
    assert "but the line's unit is g" in str(error.value)


def test_quantity_given_by_text_can_leave_the_unit_unchecked():
    # An export or stored patch read back is read exactly as before: its number, whatever unit the text names.
    assert quantity_given_by_text('1/2 cup', 'g', sub_recipe=False, loc=(), check_unit=False) == 0.5


def test_quantity_given_by_text_refuses_a_unit_on_an_ingredient_line_with_none():
    # "200 g" with no unit would store 200 (pieces), the g silently lost (#228). Count words are counts.
    with pytest.raises(InvalidFieldError) as error:
        quantity_given_by_text('200 g', None, sub_recipe=False, loc=('lines', 0))
    assert str(error.value) == "'200 g' is in g, but the line has no unit: set the unit to g"
    assert quantity_given_by_text('2 eggs', None, sub_recipe=False, loc=()) == 2
    assert quantity_given_by_text('1 can', None, sub_recipe=False, loc=()) == 1
    # A sub-recipe line with no unit is a multiple; its own rule refuses "400 g" there, with its own words.
    assert quantity_given_by_text('400 g', None, sub_recipe=True, loc=()) == 400
