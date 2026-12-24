"""An amount written in brackets, "cream (200 ml)", and the bare and geresh spellings of Hebrew units (#438).

Every line is invented. Expected values are worked out by hand: a US cup is 236.6 ml and an Israeli one 240 ml, so a
bracketed 200 ml is more than 10 % from either (they disagree), where 240 ml is not.
"""

import pytest
from cpu_time import cpu_time_under

from recipeasy.domain.ingredient_parser import (
    MAX_LINE_LENGTH,
    Confidence,
    ParsedAmount,
    ParseStatus,
    assumed_parts,
    parse_ingredient_line,
)
from recipeasy.domain.ranges import quantity_from_text, quantity_text_problem, text_unit_problem


def read(text):
    """What a line saves: its amount as written, the number and unit, the name and the note."""
    parsed = parse_ingredient_line(text)
    return parsed.quantity_text, parsed.quantity, parsed.unit, parsed.name, parsed.prep_note


def assert_saved_as_read(text):
    parsed = parse_ingredient_line(text)
    assert quantity_text_problem(parsed.quantity_text, parsed.quantity, parsed.unit) is None
    assert text_unit_problem(parsed.quantity_text, parsed.unit) is None
    assert quantity_from_text(parsed.quantity_text, unit=parsed.unit) == parsed.quantity


def assert_asked_and_saved_as_read(text):
    parsed = parse_ingredient_line(text)
    assert (parsed.confidence['quantity'], parsed.confidence['unit']) == (Confidence.MEDIUM, Confidence.MEDIUM)
    assert {'quantity', 'unit'} <= set(assumed_parts(text))
    assert_saved_as_read(text)


# ---- the line's only amount is in a bracket ----


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('שמנת מתוקה (200 מ"ל)', ('200 מ"ל', 200, 'ml', 'שמנת מתוקה', None)),
        ('(200 מ"ל) שמנת מתוקה', ('200 מ"ל', 200, 'ml', 'שמנת מתוקה', None)),
        ('שמנת חמוצה (200 מל)', ('200 מל', 200, 'ml', 'שמנת חמוצה', None)),
        ('cream (200 ml)', ('200 ml', 200, 'ml', 'cream', None)),
        ('double cream (200ml)', ('200ml', 200, 'ml', 'double cream', None)),
        ('cream ( 200 ml )', ('200 ml', 200, 'ml', 'cream', None)),
        ('(200 ml) of cream', ('200 ml', 200, 'ml', 'cream', None)),
        ('cream - (200 ml)', ('200 ml', 200, 'ml', 'cream', None)),
        # Wherever the bracket sits, and beside a note.
        ('cream (200 ml), whipped', ('200 ml', 200, 'ml', 'cream', 'whipped')),
        ('cream, whipped (200 ml)', ('200 ml', 200, 'ml', 'cream', 'whipped')),
        ('cream (200 ml) (cold)', ('200 ml', 200, 'ml', 'cream', 'cold')),
        ('sour (200 ml) cream', ('200 ml', 200, 'ml', 'sour cream', None)),
        # Fractions and number words, as outside a bracket.
        ('flour (1 1/2 kg)', ('1 1/2 kg', 1.5, 'kg', 'flour', None)),
        ('flour (½ cup)', ('½ cup', 0.5, 'us_cup', 'flour', None)),
        ('סוכר (חצי כוס)', ('חצי כוס', 0.5, 'il_cup', 'סוכר', None)),
        ('garlic (2 cloves)', ('2 cloves', 2, 'clove', 'garlic', None)),
        ('yeast (2 gr)', ('2 gr', 2, 'g', 'yeast', None)),  # few grams, and never "gr yeast" as in "2 gr. onions"
        ('saffron (1 gr)', ('1 gr', 1, 'g', 'saffron', None)),
    ],
)
def test_a_bracket_holding_only_an_amount_is_the_lines_amount(text, expected):
    assert read(text) == expected
    assert_asked_and_saved_as_read(text)


def test_a_range_in_the_bracket_keeps_its_low_end():
    parsed = parse_ingredient_line('cream (150-200 ml)')
    assert (parsed.quantity_text, parsed.range_low, parsed.quantity, parsed.unit) == ('150-200 ml', 150, 200, 'ml')
    assert_asked_and_saved_as_read('cream (150-200 ml)')


def test_an_optional_line_with_its_amount_in_a_bracket():
    parsed = parse_ingredient_line('cream (200 ml) (optional)')
    assert (parsed.quantity, parsed.unit, parsed.name, parsed.optional) == (200, 'ml', 'cream', True)


def test_a_number_that_reads_two_ways_is_no_more_guessed_in_a_bracket():
    parsed = parse_ingredient_line('cream (1,000 ml)')
    assert (parsed.quantity, parsed.confidence['quantity']) == (None, Confidence.LOW)


@pytest.mark.parametrize(
    ('text', 'name', 'note'),
    [
        # More than an amount in the bracket.
        ('cream (200 ml, cold)', 'cream', '200 ml, cold'),
        ('cream (about 200 ml each)', 'cream', 'about 200 ml each'),
        ('cream (2 x 200 ml)', 'cream', '2 x 200 ml'),
        ('cream (200)', 'cream', '200'),
        # Another amount on the line, in digits or in words.
        ('juice of half a lemon (30 ml)', 'juice of half a lemon', '30 ml'),
        ('zest of 2 lemons (10 g)', 'zest of 2 lemons', '10 g'),
        ('some cream (200 ml)', 'some cream', '200 ml'),
        ('chocolate 70% (100 g)', 'chocolate 70%', '100 g'),
        ('ביצים ארבע (200 גרם)', 'ביצים ארבע', '200 גרם'),
        # A step, or an oven's temperature.
        ('Pour over the cream (200 ml)', 'Pour over the cream', '200 ml'),
        ('Add cream (200 ml)', 'Add cream', '200 ml'),
        ('מוסיפים את השמנת (200 מ"ל)', 'מוסיפים את השמנת', '200 מ"ל'),
        ('hot oven (180 C)', 'hot oven', '180 C'),
        ('oven (180 c)', 'oven', '180 c'),
        ('oven (350 F)', 'oven', '350 F'),
        ('oven (350 f)', 'oven', '350 f'),
        ('ואת הסוכר (100 גרם)', 'ואת הסוכר', '100 גרם'),
    ],
)
def test_any_other_bracket_stays_a_note(text, name, note):
    assert read(text) == (None, None, None, name, note)


def test_an_amount_to_taste_keeps_its_bracket_as_a_note():
    assert read('salt (5 g), to taste') == ('to taste', None, None, 'salt', '5 g')


def test_a_heading_with_a_bracket_is_still_no_ingredient():
    assert parse_ingredient_line('For the cream (200 ml):').status is ParseStatus.UNPARSED


# ---- one amount said in two units in the bracket: the metric one is read ----


@pytest.mark.parametrize(
    ('text', 'expected', 'alternate'),
    [
        # 14.6 oz is 413.9 g, about 2 % from 423: one amount, rounded.
        (
            '3 ⅓ cups all-purpose flour (14.6 oz / 423g)',
            ('3 ⅓ cups (423g)', 423, 'g', 'all-purpose flour', None),
            ('3 ⅓ cups', pytest.approx(10 / 3), 'us_cup'),
        ),
        (
            '⅓ cups all-purpose flour (14.6 oz / 423g)',
            ('⅓ cups (423g)', 423, 'g', 'all-purpose flour', None),
            ('⅓ cups', pytest.approx(1 / 3), 'us_cup'),
        ),
        ('3 cups (423 g / 14.6 oz) flour', ('3 cups (423 g)', 423, 'g', 'flour', None), ('3 cups', 3, 'us_cup')),
        ('3 cups flour (1 lb or 450 g)', ('3 cups (450 g)', 450, 'g', 'flour', None), ('3 cups', 3, 'us_cup')),
        ('3 cups flour (1 lb, 450 g)', ('3 cups (450 g)', 450, 'g', 'flour', None), ('3 cups', 3, 'us_cup')),
        ('1 cup flour (1/2 lb = 225 g)', ('1 cup (225 g)', 225, 'g', 'flour', None), ('1 cup', 1, 'us_cup')),
        ('1 cup milk (8 fl oz/240 ml)', ('1 cup (240 ml)', 240, 'ml', 'milk', None), ('1 cup', 1, 'us_cup')),
        ('3 כוסות קמח (1 lb או 450 גרם)', ('3 כוסות (450 גרם)', 450, 'g', 'קמח', None), ('3 כוסות', 3, 'il_cup')),
    ],
)
def test_a_bracket_saying_one_amount_twice_gives_its_metric_one(text, expected, alternate):
    assert read(text) == expected
    other = parse_ingredient_line(text).alternate
    assert (other.text, other.quantity, other.unit) == alternate
    assert_saved_as_read(text)


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('flour (14.6 oz / 423g)', ('423g', 423, 'g', 'flour', None)),
        ('1 cup cream (7 fl oz / 200 ml)', ('1 cup (200 ml)', 200, 'ml', 'cream', None)),
        ('1 tub cream (7 fl oz / 200 ml)', ('1 tub (200 ml)', 200, 'ml', 'cream', None)),
    ],
)
def test_a_bracket_saying_one_amount_twice_follows_the_other_rules_too(text, expected):
    assert read(text) == expected
    assert_asked_and_saved_as_read(text)


@pytest.mark.parametrize(
    'bracket',
    [
        '200 g / 1 cup',  # a weight and a volume
        '7 oz / 400 ml',  # neither a weight and a volume, nor 7 fl oz (207 ml)
        '14 oz / 1 lb',  # neither is metric
        '100 g or 150 g',  # a choice, not one amount said twice
        '1 kg, 200 g',  # a sum
        '1 kg, 1000 g',  # two metric amounts, even equal ones
        '1 lb, 50 g',  # 454 g and 50 g: they disagree
        '1 lb or 1 kg',
        '8 oz / 2 kg',
        '100 g / 1 kg',
        '8 oz / 240-250 g',  # a range cannot be compared
        '14.6 oz / 423 g each',
        '14.6 oz / 423',
        '14.6 oz 423 g',
        '14.6 oz /',
    ],
)
def test_a_bracket_that_is_not_one_amount_said_twice_stays_a_note(bracket):
    assert read(f'3 cups flour ({bracket})') == ('3 cups', 3, 'us_cup', 'flour', bracket)


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('200 g pasta (7 oz / 198 g)', ('200 g', 200, 'g', 'pasta', '7 oz / 198 g')),
        ('1 lb beef (7 oz / 200 g)', ('1 lb', 1, 'lb', 'beef', '7 oz / 200 g')),  # 454 g and 200 g
        ('1 lb beef (16 oz / 300 g)', ('1 lb', 1, 'lb', 'beef', '16 oz / 300 g')),
        ('1-2 cups milk (7 fl oz / 200 ml)', ('1-2 cups', 2, 'us_cup', 'milk', '7 fl oz / 200 ml')),
    ],
)
def test_a_bracket_said_twice_never_costs_a_line_its_amount(text, expected):
    assert read(text) == expected


def test_a_counts_bracket_said_twice_is_kept_whole_in_the_note():
    assert read('2 eggs (3.5 oz / 100 g)') == ('2', 2, None, 'eggs', '3.5 oz / 100 g')


# ---- a cup or spoon that a bracketed metric amount contradicts: the bracket is the more precise ----


@pytest.mark.parametrize(
    ('text', 'expected', 'alternate'),
    [
        ('כוס שמנת (200 מ"ל)', ('כוס (200 מ"ל)', 200, 'ml', 'שמנת', None), ('כוס', 1, 'il_cup')),
        ('כוס (200 מ"ל) שמנת', ('כוס (200 מ"ל)', 200, 'ml', 'שמנת', None), ('כוס', 1, 'il_cup')),
        ('1 cup cream (200 ml)', ('1 cup (200 ml)', 200, 'ml', 'cream', None), ('1 cup', 1, 'us_cup')),
        ('1 cup (200 ml) cream', ('1 cup (200 ml)', 200, 'ml', 'cream', None), ('1 cup', 1, 'us_cup')),
        ('2 tbsp oil (50 ml)', ('2 tbsp (50 ml)', 50, 'ml', 'oil', None), ('2 tbsp', 2, 'us_tbsp')),
        ('Cream 1 cup (200 ml)', ('1 cup (200 ml)', 200, 'ml', 'Cream', None), ('1 cup', 1, 'us_cup')),
    ],
)
def test_a_bracketed_metric_amount_wins_over_a_cup_it_contradicts(text, expected, alternate):
    assert read(text) == expected
    assert parse_ingredient_line(text).alternate == ParsedAmount(*alternate)
    assert_asked_and_saved_as_read(text)


@pytest.mark.parametrize('text', ['כוס שמנת (240 מ"ל)', '1 cup cream (240 ml)'])
def test_a_cup_its_bracket_agrees_with_is_not_asked_about(text):
    parsed = parse_ingredient_line(text)
    assert (parsed.quantity, parsed.unit) == (240, 'ml')
    assert (parsed.confidence['quantity'], parsed.confidence['unit']) == (Confidence.HIGH, Confidence.HIGH)


@pytest.mark.parametrize(
    'text',
    [
        '500 ml cream (200 ml)',  # both metric
        '1 l milk (200 ml)',
        '500 g beef (1 kg)',
        '1 lb beef (300 g)',  # a pound is as precise as grams: one of the two is a misprint
        '1 cup cream (2 cups)',  # no metric amount
        '1-2 cups cream (200 ml)',  # a range never takes its amount from a bracket
        '1 cup/200 ml cream',  # no bracket
    ],
)
def test_other_amounts_that_contradict_each_other_are_not_chosen_between(text):
    parsed = parse_ingredient_line(text)
    assert (parsed.quantity, parsed.unit) == (None, None)
    assert (parsed.confidence['quantity'], parsed.confidence['unit']) == (Confidence.LOW, Confidence.LOW)


# ---- one can, tub or other container with a metric amount: that amount ----


@pytest.mark.parametrize(
    ('text', 'expected', 'alternate'),
    [
        ('1 can tomatoes (400 g)', ('1 can (400 g)', 400, 'g', 'tomatoes', None), ('1 can', 1, 'can')),
        ('1 can (400 g) tomatoes', ('1 can (400 g)', 400, 'g', 'tomatoes', None), ('1 can', 1, 'can')),
        ('1 (400 g) can tomatoes', ('1 can (400 g)', 400, 'g', 'tomatoes', None), ('1 can', 1, 'can')),
        ('1 can of tomatoes (400 g), drained', ('1 can (400 g)', 400, 'g', 'tomatoes', 'drained'), ('1 can', 1, 'can')),
        ('1 can (14 oz / 400 g) tomatoes', ('1 can (400 g)', 400, 'g', 'tomatoes', None), ('1 can', 1, 'can')),
        ('a can of tomatoes (400 g)', ('a can (400 g)', 400, 'g', 'tomatoes', None), ('a can', 1, 'can')),
        ('Tomatoes 1 can (400 g)', ('1 can (400 g)', 400, 'g', 'Tomatoes', None), ('1 can', 1, 'can')),
        ('1 packet yeast (7 g)', ('1 packet (7 g)', 7, 'g', 'yeast', None), ('1 packet', 1, 'packet')),
        ('1 tub cream (200 ml)', ('1 tub (200 ml)', 200, 'ml', 'cream', None), ('1 tub', 1, 'tub')),
        ('1 (200 ml) tub cream', ('1 tub (200 ml)', 200, 'ml', 'cream', None), ('1 tub', 1, 'tub')),
        (
            '1 container of yogurt (150 g)',
            ('1 container (150 g)', 150, 'g', 'yogurt', None),
            ('1 container', 1, 'container'),
        ),
        ('1 large tub yogurt (500 g)', ('1 large tub (500 g)', 500, 'g', 'yogurt', None), ('1 large tub', 1, 'tub')),
        ('1 פחית קרם קוקוס (400 מ"ל)', ('1 פחית (400 מ"ל)', 400, 'ml', 'קרם קוקוס', None), ('1 פחית', 1, 'פחית')),
        ('1 מיכל שמנת (200 מ"ל)', ('1 מיכל (200 מ"ל)', 200, 'ml', 'שמנת', None), ('1 מיכל', 1, 'מיכל')),
        ('1 מיכל (200 מ"ל) שמנת', ('1 מיכל (200 מ"ל)', 200, 'ml', 'שמנת', None), ('1 מיכל', 1, 'מיכל')),
        # The size beside the count, with no bracket.
        ('1 x 400 g can tomatoes', ('1 can (400 g)', 400, 'g', 'tomatoes', None), ('1 can', 1, 'can')),
        ('1 x 400g tin chopped tomatoes', ('1 tin (400g)', 400, 'g', 'chopped tomatoes', None), ('1 tin', 1, 'tin')),
        ('1 400 g can tomatoes', ('1 can (400 g)', 400, 'g', 'tomatoes', None), ('1 can', 1, 'can')),
        ('a 400 g can of tomatoes', ('a can (400 g)', 400, 'g', 'tomatoes', None), ('a can', 1, 'can')),
        ('1 x 400g/14oz tin tomatoes', ('1 tin (400g)', 400, 'g', 'tomatoes', None), ('1 tin', 1, 'tin')),
        ('1 400g/14oz can tomatoes', ('1 can (400g)', 400, 'g', 'tomatoes', None), ('1 can', 1, 'can')),
        # An "oz" beside millilitres is a fluid ounce where that agrees: 13.5 x 29.57 = 399 ml.
        (
            '1 can coconut milk (13.5 oz / 400 ml)',
            ('1 can (400 ml)', 400, 'ml', 'coconut milk', None),
            ('1 can', 1, 'can'),
        ),
        ('1 can tomatoes (400 g).', ('1 can (400 g)', 400, 'g', 'tomatoes', None), ('1 can', 1, 'can')),
        # Name first, with a note in a bracket of its own.
        (
            'Coconut milk 1 can (400 ml) (full fat)',
            ('1 can (400 ml)', 400, 'ml', 'Coconut milk', 'full fat'),
            ('1 can', 1, 'can'),
        ),
        ('Butter 1 pack (250 g) (softened)', ('1 pack (250 g)', 250, 'g', 'Butter', 'softened'), ('1 pack', 1, 'pack')),
        ('Beans 1 can (drained) (400 g)', ('1 can (400 g)', 400, 'g', 'Beans', 'drained'), ('1 can', 1, 'can')),
        (
            'עגבניות 1 פחית (400 גרם) (קצוצות)',
            ('1 פחית (400 גרם)', 400, 'g', 'עגבניות', 'קצוצות'),
            ('1 פחית', 1, 'פחית'),
        ),
        # With no number the name is to check too.
        ('can of tomatoes (400 g)', ('can (400 g)', 400, 'g', 'tomatoes', None), ('can', 1, 'can')),
        ('פחית קרם קוקוס (400 מ"ל)', ('פחית (400 מ"ל)', 400, 'ml', 'קרם קוקוס', None), ('פחית', 1, 'פחית')),
        ('מיכל שמנת (200 מ"ל)', ('מיכל (200 מ"ל)', 200, 'ml', 'שמנת', None), ('מיכל', 1, 'מיכל')),
        ('גביע (150 גרם) יוגורט', ('גביע (150 גרם)', 150, 'g', 'יוגורט', None), ('גביע', 1, 'גביע')),
        ('מיכל קטן שמנת (250 מ"ל)', ('מיכל קטן (250 מ"ל)', 250, 'ml', 'שמנת', None), ('מיכל קטן', 1, 'מיכל')),
    ],
)
def test_one_container_with_its_metric_amount_is_that_much(text, expected, alternate):
    assert read(text) == expected
    parsed = parse_ingredient_line(text)
    assert (parsed.alternate, parsed.item_size) == (ParsedAmount(*alternate), None)
    assert_asked_and_saved_as_read(text)
    if not text.startswith(('1', 'a ')):
        assert parsed.confidence['name'] is Confidence.MEDIUM


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('Pack choi (200 g)', ('200 g', 200, 'g', 'Pack choi', None)),
        ('bottle gourd (200 g)', ('200 g', 200, 'g', 'bottle gourd', None)),
        ('can tomatoes (400 g)', ('400 g', 400, 'g', 'can tomatoes', None)),
        ('Large tub yogurt (500 g)', ('500 g', 500, 'g', 'Large tub yogurt', None)),
        ('tub cream 200 ml', ('200 ml', 200, 'ml', 'tub cream', None)),
        ('cans tomatoes (400 g)', ('400 g', 400, 'g', 'cans tomatoes', None)),
        ('גביעים יוגורט (150 גרם)', ('150 גרם', 150, 'g', 'גביעים יוגורט', None)),
    ],
)
def test_a_container_word_with_no_count_stays_in_the_name_to_check(text, expected):
    # "Pack choi" is a cabbage: only a count or an "of" says the word is a container.
    assert read(text) == expected
    assert parse_ingredient_line(text).confidence['name'] is Confidence.MEDIUM
    assert_asked_and_saved_as_read(text)


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('מיכל שמנת מתוקה 250 מ"ל', ('מיכל (250 מ"ל)', 250, 'ml', 'שמנת מתוקה', None)),
        ('גביע שמנת חמוצה 200 מ"ל', ('גביע (200 מ"ל)', 200, 'ml', 'שמנת חמוצה', None)),
        ('גביע יוגורט 150 גרם', ('גביע (150 גרם)', 150, 'g', 'יוגורט', None)),
        ('מיכל שמנת מתוקה - 250 מ"ל', ('מיכל (250 מ"ל)', 250, 'ml', 'שמנת מתוקה', None)),
        ("גביע קוטג' 250 גרם", ('גביע (250 גרם)', 250, 'g', "קוטג'", None)),
        ('חבילה חמאה 200 גרם', ('חבילה (200 גרם)', 200, 'g', 'חמאה', None)),
        ('1 pack butter, 50 g', ('1 pack (50 g)', 50, 'g', 'butter', None)),
        ('1 can tomatoes 400 g (chopped)', ('1 can (400 g)', 400, 'g', 'tomatoes', 'chopped')),
        # A tub and a half: the whole text before the amount stays the name, to check.
        ('מיכל וחצי שמנת 250 מ"ל', ('250 מ"ל', 250, 'ml', 'מיכל וחצי שמנת', None)),
    ],
)
def test_a_container_with_its_amount_after_the_name_keeps_the_amount(text, expected):
    assert read(text) == expected
    assert parse_ingredient_line(text).confidence['name'] is Confidence.MEDIUM
    assert_asked_and_saved_as_read(text)


@pytest.mark.parametrize(
    ('text', 'expected', 'confidence'),
    [
        # Several containers, and plain counts, are counted: a bracket may be each one's or all of theirs.
        ('2 cans tomatoes (400 g)', ('2 cans', 2, 'cans', 'tomatoes', '400 g'), set()),
        ('2 (400 g) cans tomatoes', ('2 (400 g) cans', 2, 'cans', 'tomatoes', None), set()),
        ('2 eggs (100 g)', ('2', 2, None, 'eggs', '100 g'), {'unit', 'name'}),
        ('3 בננות (300 גרם)', ('3', 3, None, 'בננות', '300 גרם'), {'unit', 'name'}),
        ('2 מיכלים שמנת (200 מ"ל)', ('2', 2, None, 'מיכלים שמנת', '200 מ"ל'), {'unit', 'name'}),
        # No single metric amount in the bracket.
        ('1 can beans (14 oz)', ('1 can', 1, 'can', 'beans', '14 oz'), set()),
        ('1 can beans (400-425 g)', ('1 can', 1, 'can', 'beans', '400-425 g'), set()),
        ('1 can beans (400 g) (240 g)', ('1 can', 1, 'can', 'beans (400 g)', '240 g'), {'name'}),
        ('1 can beans plus 2 tbsp oil (400 g)', ('1 can', 1, 'can', 'beans plus 2 tbsp oil', '400 g'), {'name'}),
        ('2 x 400 g cans tomatoes', ('2 x 400 g cans', 2, 'cans', 'tomatoes', None), set()),
        ('1 x 14 oz can tomatoes', ('1 x 14 oz can', 1, 'can', 'tomatoes', None), set()),
        ('1 x 400 g can beans (240 g)', ('1 x 400 g can', 1, 'can', 'beans', '240 g'), set()),  # which of the two?
        # An amount further on is not the container's.
        ('1 bag potatoes, cut into 50 g', ('1 bag', 1, 'bag', 'potatoes', 'cut into 50 g'), set()),
        ('1 can beans in 100 ml', ('1 can', 1, 'can', 'beans in 100 ml', None), {'name'}),
        # A tub with no amount beside it is no unit: its word may be the food's, or no ingredient at all.
        ('3 גביעי גלידה', ('3', 3, None, 'גביעי גלידה', None), {'unit', 'name'}),
        ('גביע קינוח', (None, None, None, 'גביע קינוח', None), {'quantity'}),
        ('מיכל לאחסון', (None, None, None, 'מיכל לאחסון', None), {'quantity'}),
        ('גביע אחד יוגורט', (None, None, None, 'גביע אחד יוגורט', None), {'quantity'}),
    ],
)
def test_other_containers_and_counts_read_as_before(text, expected, confidence):
    assert read(text) == expected
    levels = parse_ingredient_line(text).confidence
    assert {part for part, level in levels.items() if level is Confidence.MEDIUM} == confidence
    assert Confidence.LOW not in levels.values()


@pytest.mark.parametrize('container', ['bag', 'pack', 'jar', 'tub'])
@pytest.mark.parametrize(('unit', 'stored'), [('kg', 'kg'), ('g', 'g'), ('l', 'l'), ('dl', 'dl'), ('ml', 'ml')])
@pytest.mark.parametrize(
    ('number', 'quantity'),
    [
        *(('1 1/2', 1.5), ('1 3/4', 1.75), ('1 1\u20442', 1.5), ('1-1/2', 1.5), ('1½', 1.5), ('1 ½', 1.5)),
        *(('1 1/4', 1.25), ('1.5', 1.5), ('1,5', 1.5), ('1/2', 0.5), ('11', 11), ('2 1/2', 2.5)),
    ],
)
def test_a_mixed_number_is_never_one_container_and_a_fraction(number, quantity, unit, stored, container):
    # "1 1/2 kg bag flour" is a kilo and a half, never one bag of half a kilo.
    parsed = parse_ingredient_line(f'{number} {unit} {container} flour')
    assert (parsed.quantity, parsed.unit, parsed.name) == (quantity, stored, f'{container} flour')


# ---- Hebrew units without their gershayim ----


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('200 מל שמנת מתוקה', ('200 מל', 200, 'ml', 'שמנת מתוקה', None)),
        ('200מל שמנת מתוקה', ('200מל', 200, 'ml', 'שמנת מתוקה', None)),
        ("200 מ'ל שמנת מתוקה", ("200 מ'ל", 200, 'ml', 'שמנת מתוקה', None)),
        ('200 מ׳ל שמנת מתוקה', ('200 מ׳ל', 200, 'ml', 'שמנת מתוקה', None)),
        ('200 מ’ל שמנת מתוקה', ('200 מ’ל', 200, 'ml', 'שמנת מתוקה', None)),
        ('שמנת מתוקה 200 מל', ('200 מל', 200, 'ml', 'שמנת מתוקה', None)),
        ('100 גר חמאה', ('100 גר', 100, 'g', 'חמאה', None)),
        ('2 קג קמח', ('2 קג', 2, 'kg', 'קמח', None)),
        ("2 ק'ג קמח", ("2 ק'ג", 2, 'kg', 'קמח', None)),
        ("1 ל' חלב", ("1 ל'", 1, 'l', 'חלב', None)),
        ('1 ל׳ חלב', ('1 ל׳', 1, 'l', 'חלב', None)),
    ],
)
def test_hebrew_units_are_read_however_they_are_abbreviated(text, expected):
    assert read(text) == expected


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        ('מלח', (None, None, None, 'מלח', None)),
        ('מלפפון', (None, None, None, 'מלפפון', None)),
        ('2 מלפפונים', ('2', 2, None, 'מלפפונים', None)),
        ('5 מלח', ('5', 5, None, 'מלח', None)),
        ('3 גרגרי הל', ('3', 3, None, 'גרגרי הל', None)),
        ("2 קג'ון", ('2', 2, None, "קג'ון", None)),
        ('2 לימונים', ('2', 2, None, 'לימונים', None)),
        ('3 ג חמאה', ('3', 3, None, 'ג חמאה', None)),  # one bare letter: no unit
    ],
)
def test_a_word_that_starts_like_an_abbreviation_is_a_name(text, expected):
    assert read(text) == expected


@pytest.mark.parametrize('unit', ['(1 g)', '(1 g', '()', 'tub (1 g) ', 'can ', '(1 g/1 oz)', '1 g/'])
def test_a_line_full_of_brackets_is_parsed_in_bounded_time(unit):
    for start in ('a ', '1 tub (', '1 cup a ('):
        with cpu_time_under(0.5):
            parse_ingredient_line(start + unit * ((MAX_LINE_LENGTH - len(start) - 1) // len(unit)) + ')')
