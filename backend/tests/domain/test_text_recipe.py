"""Reading a recipe out of plain text (#173): typed text, or a page's readable text when it has no schema.org data.

Every text here is invented. Expected parts are worked out by hand from the line parser's rules (an Israeli cup
is `il_cup`, "חצי" is ½) and the headings each text has.
"""

import time

import pytest

from recipeasy.domain import draft as draft_schema
from recipeasy.domain.html_text import page_heading
from recipeasy.domain.text_recipe import MAX_INPUT_CHARS, MAX_UNHEADED_STEPS, NO_INGREDIENTS, text_draft

ENGLISH = """Lemon Drizzle Loaf

A bright loaf for an afternoon.

Ingredients
225 g butter, softened
225 g caster sugar
4 eggs
zest of 1 lemon
225 g self-raising flour

For the drizzle:
85 g caster sugar
2 tbsp lemon juice

Method
1. Heat the oven to 180C and line a loaf tin.
2. Beat the butter and sugar until pale,
then add the eggs one at a time.
3. Fold in the flour and zest, spoon into the tin and bake for 45 minutes.
4. Mix the drizzle and pour it over the warm loaf.
Thanks for reading!
"""

HEBREW = """עוגת שכבות לימון

לבסיס:
2 כוסות קמח
חצי כוס סוכר
200 גרם חמאה
2 ביצים

לקרם:
1 כוס שמנת מתוקה
רבע כוס אבקת סוכר
1 כפית תמצית וניל (לא חובה)

אופן ההכנה
מחממים תנור ל-180 מעלות ומשמנים תבנית.
מערבבים את הקמח, הסוכר והחמאה עד לקבלת פירורים, מוסיפים את הביצים ולשים לבצק.
אופים כ-25 דקות ומצננים.
מקציפים את השמנת עם אבקת הסוכר והווניל ומורחים על הבסיס.
"""

NOISY_PAGE = """Home
Recipes
About
Chocolate Chip Cookies
18.12.2026
11.4K views
Ingredients:
250 g flour
1 tsp baking soda
200 g butter
2 eggs
300 g chocolate chips
Instructions:
Cream the butter with the sugar until light.
Beat in the eggs, then fold in the flour and chips.
Bake at 180°C for 12 minutes.
Share this:
Facebook
12 comments
Lovely recipe, I made these twice!
5 stars from me
"""


def parts(line):
    return (line['group_label'], line['quantity_text'], line['quantity'], line['unit'], line['name'])


def test_an_english_recipe_with_headings():
    found = text_draft(ENGLISH)
    assert found.problem is None
    draft = draft_schema.validate_draft(found.draft)
    assert draft['title'] == 'Lemon Drizzle Loaf'  # the line before the ingredients that reads as a title
    assert [parts(line) for line in draft['lines']] == [
        (None, '225 g', 225.0, 'g', 'butter'),
        (None, '225 g', 225.0, 'g', 'caster sugar'),
        (None, '4', 4.0, None, 'eggs'),
        (None, None, None, None, 'zest of 1 lemon'),  # no amount, kept between two lines that have one
        (None, '225 g', 225.0, 'g', 'self-raising flour'),
        ('For the drizzle', '85 g', 85.0, 'g', 'caster sugar'),
        ('For the drizzle', '2 tbsp', 2.0, 'us_tbsp', 'lemon juice'),
    ]
    assert draft['lines'][0]['prep_note'] == 'softened'
    # Numbered steps, a line between two joining the one before; nothing after the last is read.
    assert [step['text'] for step in draft['steps']] == [
        'Heat the oven to 180C and line a loaf tin.',
        'Beat the butter and sugar until pale, then add the eggs one at a time.',
        'Fold in the flour and zest, spoon into the tin and bake for 45 minutes.',
        'Mix the drizzle and pour it over the warm loaf.',
    ]


def test_a_hebrew_recipe_with_two_sub_recipe_blocks_and_a_paragraph_method():
    found = text_draft(HEBREW)
    draft = draft_schema.validate_draft(found.draft)
    assert draft['title'] == 'עוגת שכבות לימון'
    # Hebrew's ל ("for") is dropped from each heading: the group is the part it names.
    assert [parts(line) for line in draft['lines']] == [
        ('בסיס', '2 כוסות', 2.0, 'il_cup', 'קמח'),
        ('בסיס', 'חצי כוס', 0.5, 'il_cup', 'סוכר'),
        ('בסיס', '200 גרם', 200.0, 'g', 'חמאה'),
        ('בסיס', '2', 2.0, None, 'ביצים'),
        ('קרם', '1 כוס', 1.0, 'il_cup', 'שמנת מתוקה'),
        ('קרם', 'רבע כוס', 0.25, 'il_cup', 'אבקת סוכר'),
        ('קרם', '1 כפית', 1.0, 'il_tsp', 'תמצית וניל'),
    ]
    assert draft['lines'][-1]['optional'] is True
    assert [step['text'] for step in draft['steps']] == HEBREW.strip().split('\n')[-4:]


def test_without_a_method_heading_the_sentences_after_the_ingredients_are_the_method():
    text = HEBREW.replace('אופן ההכנה\n', '') + 'שתפו את המתכון\n'
    draft = text_draft(text).draft
    # The four sentences; "share the recipe" has no stop and too few words, so it ends the method.
    assert [step['text'] for step in draft['steps']] == HEBREW.strip().split('\n')[-4:]


def test_without_a_heading_the_method_is_read_conservatively():
    steps = '\n'.join(f'Stir the pot for minute number {n} and keep going.' for n in range(1, 41))
    draft = text_draft('Soup\nIngredients\n1 l water\n2 carrots\n' + steps).draft
    assert len(draft['steps']) == MAX_UNHEADED_STEPS


def test_noise_around_a_recipe_is_not_read_as_ingredients_or_steps():
    draft = text_draft(NOISY_PAGE, page=True).draft
    assert draft['title'] == 'Chocolate Chip Cookies'  # the date and the view count are passed over
    assert [line['name'] for line in draft['lines']] == ['flour', 'baking soda', 'butter', 'eggs', 'chocolate chips']
    assert [step['text'] for step in draft['steps']] == [
        'Cream the butter with the sugar until light.',
        'Beat in the eggs, then fold in the flour and chips.',
        'Bake at 180°C for 12 minutes.',
    ]
    assert not any('views' in line['text'] or 'comments' in line['text'] for line in draft['lines'])


def test_a_page_title_given_by_the_caller_is_the_title():
    draft = text_draft(NOISY_PAGE, title='  Chewy cookies | A sample blog ', source='https://example.com/c').draft
    assert draft['title'] == 'Chewy cookies | A sample blog'
    assert draft['source'] == 'https://example.com/c'


@pytest.mark.parametrize(
    'text',
    [
        'Just some notes about my day.\nNothing to cook here.',
        'Ingredients\nflour\nsugar\nbutter',  # a heading, but no line with an amount
        'Home\n11.4K views\n18.12.2026\n3 comments',  # amounts, but no block
        'For the icing:\nbeat it well',
    ],
)
def test_text_with_no_ingredient_block_gives_no_draft_and_says_why(text):
    found = text_draft(text)
    assert (found.draft, found.problem) == (None, NO_INGREDIENTS)


def test_every_field_read_from_text_is_marked_unsure():
    draft = text_draft(ENGLISH).draft
    assert draft['confidence']['title'] == 'medium'
    for line in draft['lines']:
        filled = {part for part in ('unit', 'item_size', 'name', 'prep_note') if line[part]}
        filled |= {'quantity'} if line['quantity_text'] else set()
        filled |= {'optional'} if line['optional'] else set()
        for part in filled:
            assert line['confidence'][part] in ('medium', 'low'), (line['text'], part)
        # An empty note, size or optional mark claims nothing, so it is not flagged.
        for part in {'item_size', 'prep_note', 'optional'} - filled:
            assert part not in line['confidence'], (line['text'], part)
    assert draft['lines'][0]['confidence']['prep_note'] == 'medium'  # "softened" was read, so it is flagged
    assert all(step['confidence']['text'] == 'medium' for step in draft['steps'])


def test_the_region_is_inferred_from_the_lines_and_marked():
    # Grams, °C in a step, caster sugar and self-raising flour: all EU/UK.
    draft = text_draft(ENGLISH).draft
    assert (draft['region'], draft['region_inferred'], draft['confidence']['region']) == ('eu', True, 'medium')


def test_a_page_heading_is_its_h1_else_its_title():
    assert page_heading('<title>Blog | Cake</title><h1> Sample <b>cake</b></h1><h1>Other</h1>') == 'Sample cake'
    assert page_heading('<head><title>Sample cake</title></head><body><p>x</p></body>') == 'Sample cake'
    assert page_heading('<p>no heading</p><script><h1>not this</h1></script>') is None
    assert page_heading('<template><h1></h1></template><h1>Real</h1>') == 'Real'
    assert page_heading('<svg><title>Icon</title></svg><title>Page</title>') == 'Page'


@pytest.mark.parametrize(
    'text',
    [
        'Ingredients\n' + '2 cups flour\n' * 20_000,
        ':\n1 x\n' * 30_000,
        ('1 ' + '(' * 190 + '\n') * 1_000,
        ('Ingredients\n1 cup sugar\n' + 'For the ' + 'a' * 150 + ':\n') * 2_000,
        'x' * (MAX_INPUT_CHARS * 3),
        'Ingredients\n1 cup sugar\nMethod\n' + '1. ' + 'stir ' * 50_000,
    ],
)
def test_long_or_hostile_text_is_read_in_bounded_time(text):
    started = time.perf_counter()
    found = text_draft(text)
    assert time.perf_counter() - started < 3
    if found.draft is not None:
        draft_schema.validate_draft(found.draft)


def test_under_a_method_heading_part_sub_headings_are_passed_over_and_notes_end_it():
    text = """Ingredients
For the base:
200 g flour
For the cream:
250 ml cream
Method:
For the base:
Rub the flour into the butter.
Bake for 20 minutes.
For the cream:
Whip the cream until soft.
Notes and tips:
It keeps for three days in the fridge.
"""
    assert [step['text'] for step in text_draft(text).draft['steps']] == [
        'Rub the flour into the butter.',
        'Bake for 20 minutes.',
        'Whip the cream until soft.',
    ]


def test_counts_of_time_money_or_readers_are_no_ingredient_block():
    text = """Sponge
Ingredients
4 eggs
120 g sugar
Estimated cost:
22 dollars
Working time:
24 minutes
"""
    draft = text_draft(text).draft
    assert [line['text'] for line in draft['lines']] == ['4 eggs', '120 g sugar']
    assert text_draft('Stats:\n11 views\n3 comments\n').problem == NO_INGREDIENTS


@pytest.mark.parametrize(
    ('heading', 'label'),
    [
        ('לקרם:', 'קרם'),
        ('לבסיס:', 'בסיס'),
        ('לפבלובה:', 'פבלובה'),
        ('לימון:', 'לימון'),  # a word that starts with ל keeps it
        ('לחם:', 'לחם'),
        ('לביבות:', 'לביבות'),
        ('For the icing:', 'For the icing'),
    ],
)
def test_a_hebrew_for_is_dropped_only_before_a_part_of_a_dish(heading, label):
    draft = text_draft(f'{heading}\n1 cup sugar\n2 eggs\n').draft
    assert {line['group_label'] for line in draft['lines']} == {label}


@pytest.mark.parametrize(
    'text', ['Ingredients\n2 cups flour\n11.4K views\n1 egg', 'Ingredients\n2 cups flour\n30 minutes\n1 egg']
)
def test_a_count_line_between_two_ingredients_is_not_kept(text):
    assert [line['text'] for line in text_draft(text).draft['lines']] == ['2 cups flour', '1 egg']
    # A page's list ends there: what follows a view count is as likely the page's own.
    assert [line['text'] for line in text_draft(text, page=True).draft['lines']] == ['2 cups flour']


def test_each_part_may_have_its_own_method_after_its_ingredients():
    text = """Cake
For the base:
2 cups flour
1 egg
Method
Mix the base well and bake it.
For the cream:
200 g cream
2 tbsp sugar
Method
Whip the cream until stiff peaks.
"""
    draft = text_draft(text).draft
    assert [step['text'] for step in draft['steps']] == [
        'Mix the base well and bake it.',
        'Whip the cream until stiff peaks.',
    ]
    assert [line['group_label'] for line in draft['lines']] == ['For the base'] * 2 + ['For the cream'] * 2


def test_numbered_steps_under_part_sub_headings_lose_their_numbers_and_may_restart():
    text = """Ingredients
2 cups flour
1 egg
Method
For the base:
1. Mix the flour and egg.
2. Bake for twenty minutes.
For the cream:
1. Whip the cream well.
2. Spread on the base.
Notes:
3. Not a step.
"""
    assert [step['text'] for step in text_draft(text).draft['steps']] == [
        'Mix the flour and egg.',
        'Bake for twenty minutes.',
        'Whip the cream well.',
        'Spread on the base.',
    ]


# ---- name-first lines ("Heavy Cream 2 cups (475ml)"), as some blogs print them ----

NAME_FIRST = """Pecan Pie Bars
Invented for a test.
Ingredients
Heavy Cream 2 cups (475ml)
Sugar 1/2c (100g)
Egg Yolks 2 Large (36g)
For the topping:
Lightly Toasted Pecan Pieces 1 cup (110g)
Salt 1/2 tsp (3g)
Instructions
Heat the oven and line a tin.
Whisk the cream, sugar and yolks, pour into the tin and bake.
"""


def test_a_block_of_name_first_lines_is_read():
    found = text_draft(NAME_FIRST)
    assert found.problem is None
    draft = draft_schema.validate_draft(found.draft)
    # By hand: the metric bracket is kept where it is an amount after a measure; after a count it is a note.
    assert [parts(line) for line in draft['lines']] == [
        (None, '2 cups (475ml)', 475.0, 'ml', 'Heavy Cream'),
        (None, '1/2c (100g)', 100.0, 'g', 'Sugar'),
        (None, '2', 2.0, None, 'Egg Yolks'),
        ('For the topping', '1 cup (110g)', 110.0, 'g', 'Lightly Toasted Pecan Pieces'),
        ('For the topping', '1/2 tsp (3g)', 3.0, 'g', 'Salt'),
    ]
    assert draft['lines'][2]['item_size'] == 'l'
    assert draft['lines'][2]['prep_note'] == '36g'
    assert all(line['confidence']['name'] == 'medium' for line in draft['lines'])
    assert draft['title'] == 'Pecan Pie Bars'
    assert [step['text'] for step in draft['steps']] == [
        'Heat the oven and line a tin.',
        'Whisk the cream, sugar and yolks, pour into the tin and bake.',
    ]


def test_a_run_of_amount_lines_with_no_heading_is_a_block():
    text = """Fudge
Evaporated milk 6 fl oz
Sugar 1/2c (100g)
Semi Sweet Baking Chocolate 1lb (454g)
Butter 1 stick (112g)
Stir everything in a pan over a low heat until smooth.
Pour into a lined tin and chill until set.
"""
    draft = draft_schema.validate_draft(text_draft(text).draft)
    assert [parts(line) for line in draft['lines']] == [
        (None, '6 fl oz', 6.0, 'us_fl_oz', 'Evaporated milk'),
        (None, '1/2c (100g)', 100.0, 'g', 'Sugar'),
        (None, '1lb (454g)', 454.0, 'g', 'Semi Sweet Baking Chocolate'),
        (None, '1 stick (112g)', 112.0, 'g', 'Butter'),
    ]
    assert draft['title'] == 'Fudge'
    assert len(draft['steps']) == 2


@pytest.mark.parametrize(
    'text',
    [
        'Notes\nSugar 1 cup\nButter 1 stick\nThat is all.',  # two amount lines with no heading: too few to tell
        'Prep 10 min\nCook 20 min\nTotal 30 min\nServes 4',  # times and counts, never a block
        'Yield 2 cups\nMakes 3 cups\nYields 1 cup',  # a yield read name first is no ingredient
    ],
)
def test_a_short_or_noisy_run_with_no_heading_is_no_block(text):
    assert text_draft(text).problem == NO_INGREDIENTS


def test_a_nutrition_panel_ends_an_ingredient_block():
    text = (
        'Ingredients\n200 g dark chocolate\n150 g butter\n3 eggs\nNutrition per serving\nFat 12 g\nSugar 20 g\n'
        'Instructions\nMelt the chocolate with the butter and beat in the eggs.'
    )
    lines = text_draft(text).draft['lines']
    assert [line['text'] for line in lines] == ['200 g dark chocolate', '150 g butter', '3 eggs']


@pytest.mark.parametrize(
    'text',
    [
        '10 Best Cookies\n5 Easy Dinners\n3 Ways to Bake Bread',  # a sidebar: counts with no unit
        'Fat 12 g\nSugar 20 g\nSodium 300 mg\nProtein 4 g',  # a nutrition panel with no heading
        'Nutrition\nCalories 250 kcal\nCarbohydrates 30 g\nSugar 20 g\nFiber 2 g',
    ],
)
def test_runs_that_only_look_like_ingredients_are_no_block_without_a_heading(text):
    assert text_draft(text).problem == NO_INGREDIENTS


# ---- no ingredient line goes missing (typed text is the cook's own list) ----


def line_texts(text, **options):
    return [line['text'] for line in text_draft(text, **options).draft['lines']]


def test_an_amount_that_cannot_be_read_does_not_end_a_block():
    text = 'Ingredients\n1 cup plus 2 tbsp flour\n2 eggs\n1 cup + 1 tbsp milk'
    assert line_texts(text) == ['1 cup plus 2 tbsp flour', '2 eggs', '1 cup + 1 tbsp milk']
    assert line_texts(text, page=True) == ['1 cup plus 2 tbsp flour', '2 eggs', '1 cup + 1 tbsp milk']


def test_an_unread_amount_counts_toward_a_list_with_no_heading():
    text = '200 g sugar\n1 cup plus 2 tbsp flour\n1 tsp salt'
    assert line_texts(text) == ['200 g sugar', '1 cup plus 2 tbsp flour', '1 tsp salt']


@pytest.mark.parametrize('page', [False, True])
def test_lines_with_no_amount_run_up_to_the_next_amount_or_the_method(page):
    text = (
        'Ingredients\n2 cups flour\nsalt\npepper\nthyme\n2 tbsp oil\nparsley\nchives\nMethod\nMix it all together well.'
    )
    expected = ['2 cups flour', 'salt', 'pepper', 'thyme', '2 tbsp oil', 'parsley', 'chives']
    assert line_texts(text, page=page) == expected


def test_a_count_of_time_before_the_method_is_passed_over_not_the_end():
    text = 'Ingredients\n4 servings\n2 cups flour\n30 minutes\n1 egg\nMethod\nMix it all together well.'
    assert line_texts(text) == ['2 cups flour', '1 egg']


def test_a_group_of_lines_with_no_amount_is_kept_with_its_label():
    text = 'Ingredients\n2 cups flour\nFor serving:\nparsley\nlemon wedges\nMethod\nMix it all together well.'
    draft = text_draft(text).draft
    assert [(line['text'], line['group_label']) for line in draft['lines']] == [
        ('2 cups flour', None),
        ('parsley', 'For serving'),
        ('lemon wedges', 'For serving'),
    ]


def test_a_typed_group_may_open_with_a_line_with_no_amount():
    text = 'Salad\nFor the dressing:\njuice of half a lemon\n2 tbsp oil\nFor the salad:\n1 cucumber'
    draft = text_draft(text).draft
    assert [(line['text'], line['group_label']) for line in draft['lines']] == [
        ('juice of half a lemon', 'For the dressing'),
        ('2 tbsp oil', 'For the dressing'),
        ('1 cucumber', 'For the salad'),
    ]


def test_typed_lines_after_a_blank_line_are_not_the_list():
    text = 'Ingredients\n2 cups flour\nsalt\n\nMix it\nBake it'
    assert line_texts(text) == ['2 cups flour', 'salt']


def test_a_page_with_no_method_heading_does_not_take_its_footer_for_ingredients():
    text = 'Ingredients\n2 cups flour\n1 egg\nShare this recipe\nFacebook\nAbout me\n12 comments'
    assert line_texts(text, page=True) == ['2 cups flour', '1 egg']


@pytest.mark.parametrize('page', [False, True])
def test_a_line_between_two_amounts_is_kept_even_if_it_ends_in_a_stop(page):
    text = 'Ingredients\n2 cups flour\nJuice of half a lemon.\n2 eggs'
    assert line_texts(text, page=page) == ['2 cups flour', 'Juice of half a lemon.', '2 eggs']


# ---- a page's own lines are not its recipe's ----


@pytest.mark.parametrize(
    ('after', 'kept'),
    [
        (['Share this recipe', 'Facebook', 'Pinterest', 'About me', 'You may also like', '10 best cookies'], []),
        (['Our story', 'Contact', 'Press', '10 best cookies', '5 quick soups'], []),  # a count proves no list
        (['salt', 'Print', 'Save recipe', '4.8 from 25 votes', 'This is the best cake I ever made.'], []),
        (['salt', 'Per serving', 'Calories 200', 'Fat 12 g', 'Sodium 3 mg'], ['salt']),
        (['Calories 200', 'Fat 12 g', 'Sodium 3 mg'], []),
        (['Fat 12 g', 'Sodium 3 mg'], []),
        (['Print', 'Pinterest', 'How to make it', 'Watch the video', 'Method', 'Mix it all together well.'], []),
        (['One', 'Two', 'Three', 'Four', '200 g sugar'], []),  # too many in a row to trust
        (['salt', 'pepper', '200 g sugar'], ['salt', 'pepper', '200 g sugar']),
    ],
)
def test_a_pages_furniture_and_nutrition_are_no_ingredients(after, kept):
    text = '\n'.join(['Ingredients', '2 cups flour', '1 egg', *after])
    assert line_texts(text, page=True) == ['2 cups flour', '1 egg', *kept]


def test_a_count_of_servings_right_under_the_heading_does_not_cost_the_list():
    text = 'Ingredients\n4 servings\n2 cups flour\n1 egg'
    assert line_texts(text) == ['2 cups flour', '1 egg']
    assert line_texts(text, page=True) == ['2 cups flour', '1 egg']


# ---- typed text: kept, or named as not used ----


def test_a_paragraph_of_names_before_the_method_is_kept_with_the_method_read():
    draft = text_draft('Ingredients\n500 g flour\n1 egg\n\nsalt\npepper\n\nMix it all and bake it well.').draft
    assert [line['text'] for line in draft['lines']] == ['500 g flour', '1 egg', 'salt', 'pepper']
    assert [step['text'] for step in draft['steps']] == ['Mix it all and bake it well.']
    text = 'Ingredients\n2 cups flour\n1 egg\n\nTo decorate\nwalnuts\nedible flowers\n\nBeat it all until smooth.'
    found = text_draft(text)
    assert [line['text'] for line in found.draft['lines']][2:] == ['To decorate', 'walnuts', 'edible flowers']
    assert [step['text'] for step in found.draft['steps']] == ['Beat it all until smooth.']
    assert found.unused == ()


def test_a_count_of_time_between_typed_ingredients_does_not_end_the_list():
    found = text_draft('Ingredients\n1 kg beef\n2 minutes\n2 onions\n3 carrots')
    assert [line['text'] for line in found.draft['lines']] == ['1 kg beef', '2 onions', '3 carrots']
    assert found.unused == ('2 minutes',)


def test_typed_steps_with_no_stops_are_steps_not_ingredients():
    steps = ['Rinse the lentils well', 'Simmer everything for 40 minutes', 'Blend until smooth', 'Serve with bread']
    draft = text_draft('\n'.join(['Ingredients', '200 g lentils', 'salt', *steps])).draft
    assert [line['text'] for line in draft['lines']] == ['200 g lentils', 'salt']
    assert [step['text'] for step in draft['steps']] == steps


@pytest.mark.parametrize('name', ['Rice', 'Stir fry vegetables and noodles', 'Blend of herbs and spices', 'Bread mix'])
def test_an_ingredient_that_only_looks_like_a_step_is_kept(name):
    assert line_texts(f'Ingredients\n200 g lentils\n{name}') == ['200 g lentils', name]


def test_numbered_step_labels_end_the_list_and_are_no_steps():
    draft = text_draft('Ingredients\n200 g flour\nsalt\nStep 1\nMix flour and water\nStep 2\nBake').draft
    assert [line['text'] for line in draft['lines']] == ['200 g flour', 'salt']
    assert [step['text'] for step in draft['steps']] == ['Mix flour and water', 'Bake']


def test_a_bare_notes_heading_ends_the_list_and_its_lines_are_named_unused():
    found = text_draft('Ingredients\n200 g flour\nsalt\nNotes\nKeeps three days\nFreezes well')
    assert [line['text'] for line in found.draft['lines']] == ['200 g flour', 'salt']
    assert found.unused == ('Notes', 'Keeps three days', 'Freezes well')


def test_a_name_that_mentions_tips_is_no_notes_heading():
    assert line_texts('Ingredients\n200 g pasta\nasparagus tips') == ['200 g pasta', 'asparagus tips']


def test_every_typed_line_not_used_is_named_and_a_pages_are_not():
    text = 'Soup\nServes 6\nIngredients\n1 l stock\n2 onions\n\nMix it\nBake it'
    found = text_draft(text)
    assert found.unused == ('Serves 6', 'Mix it', 'Bake it')
    assert text_draft(text, page=True).unused == ()
    assert text_draft(ENGLISH).unused == ('A bright loaf for an afternoon.', 'Thanks for reading!')


# ---- second review: a page's list up to its method, instructions inside a list, typed steps in any words ----

COOK = ['Instructions', 'Cook it all together until done.']


@pytest.mark.parametrize(
    'listed',
    [
        ['500 g chicken', 'salt', 'pepper', 'parsley', 'lemon wedges'],
        ['1 tbsp oil', '2 carrots', 'salt', 'pepper', '2 onions', '3 celery sticks'],
        ['2 cups flour', '1 egg', 'salt', 'pepper', 'olive oil', 'lemon wedges', '1 cup milk', '2 tbsp oil'],
        ['2 cups flour', 'Share-size chocolate bar', '1 cup milk'],
        ['2 cups flour', 'Pin bones removed from 2 salmon fillets', 'salt', '1 cup milk'],
        ['2 cups flour', 'Save the pasta water', 'salt', '1 cup milk'],
    ],
)
def test_a_pages_list_runs_to_its_method_heading(listed):
    found = text_draft('\n'.join(['Ingredients', *listed, *COOK]), page=True)
    assert [line['text'] for line in found.draft['lines']] == listed
    assert found.unused == ()


def test_a_pages_group_of_names_before_the_method_is_kept():
    group = ['chives', 'parsley', 'sour cream', 'lime wedges']
    draft = text_draft('\n'.join(['Ingredients', '1 egg', 'To serve:', *group, *COOK]), page=True).draft
    labelled = [(line['text'], line['group_label']) for line in draft['lines']]
    assert labelled == [('1 egg', None), *((name, 'To serve') for name in group)]


def test_what_a_pages_list_leaves_out_before_the_method_is_named():
    left = ['Print', '30 minutes', 'My grandmother made this every single week.', 'Calories 200', 'Fat 12 g']
    text = '\n'.join(['Home', 'Ingredients', '1 egg', *left[:3], 'salt', *left[3:], *COOK, 'Share this recipe'])
    found = text_draft(text, page=True)
    assert [line['text'] for line in found.draft['lines']] == ['1 egg', 'salt']
    assert found.unused == tuple(left)  # neither the menu above the list nor the footer


def test_a_pages_menu_naming_ingredients_and_method_is_no_list():
    text = '\n'.join(['Ingredients', 'Equipment', 'Instructions', 'Notes', 'Ingredients', '1 egg', *COOK])
    assert line_texts(text, page=True) == ['1 egg']


@pytest.mark.parametrize(
    'line',
    [
        'Cook and serve pudding',
        'Serve with rice',
        'Rinse well and drain',
        'Beat eggs for the glaze',
        'Mix the nuts well.',
    ],
)
def test_an_instruction_among_typed_ingredients_does_not_end_them(line):
    listed = ['2 cups flour', '1 egg', line, 'chopped nuts', '1 tsp oil', '200 g sugar']
    found = text_draft('\n'.join(['Ingredients', *listed, '', 'Mix it all and bake it well.']))
    assert [read['text'] for read in found.draft['lines']] == listed
    assert [step['text'] for step in found.draft['steps']] == ['Mix it all and bake it well.']
    assert found.unused == ()


def test_a_step_with_an_amount_of_its_own_does_not_make_the_steps_before_it_ingredients():
    steps = ['Boil the pasta until it is soft.', '2 minutes before it is done, add the salt.']
    draft = text_draft('\n'.join(['Ingredients', '200 g pasta', 'salt', *steps])).draft
    assert [line['text'] for line in draft['lines']] == ['200 g pasta', 'salt']
    assert [step['text'] for step in draft['steps']] == steps


def test_furniture_under_a_step_label_is_no_step():
    text = 'Ingredients\n1 egg\nMethod\nStep 1\nBoil it well.\nStep 2\nAdvertisement\nBake it for ten minutes.'
    steps = [step['text'] for step in text_draft(text, page=True).draft['steps']]
    assert steps == ['Boil it well.', 'Bake it for ten minutes.']


@pytest.mark.parametrize(
    ('heading', 'steps'),
    [
        ('אופן ההכנה:', ['מערבבים הכל', 'אופים 30 דקות']),
        ('Method', ['Whip egg whites', 'Fold', 'Bake', 'Enjoy']),
    ],
)
def test_every_line_under_a_typed_method_heading_is_a_step(heading, steps):
    found = text_draft('\n'.join(['Ingredients', '3 eggs', heading, *steps, 'Notes', 'Freezes well']))
    assert [step['text'] for step in found.draft['steps']] == steps
    assert found.unused == ('Notes', 'Freezes well')
