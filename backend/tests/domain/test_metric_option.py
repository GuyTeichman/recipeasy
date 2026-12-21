"""A recipe plugin's metric option preferred over its default amounts (WP Recipe Maker's unit conversion).

Every page here is a small invented one, shaped like a WP Recipe Maker (WPRM) page: schema.org JSON-LD whose
`recipeIngredient` gives only the site's default system, unit-system buttons (`data-system`, an `aria-label`), and an
inline `window.wprm_recipes = {...}` script whose ingredients carry each one's amount in the other system under
`converted`. It is not a copy of any site, and the recipe is invented.

Expected lines are worked out by hand from the site's own metric numbers (8 oz -> 250 g is the site's rounding, not
ours) and the line parser's rules: metric units are read as written at high confidence; ounces are read at medium.
"""

import json
import time

import pytest

from recipeasy.domain.draft import validate_draft
from recipeasy.domain.schema_org import page_draft

URL = 'https://example.com/recipes/pandan-dumplings'
METRIC_NOTE = "Metric amounts were taken from the site's metric option"
FALLBACK_NOTE = 'The site offers a metric option, but its amounts could not be read with certainty'

# The site's default (US) lines, as its JSON-LD gives them.
US_LINES = [
    '8 oz all-purpose flour',
    '200 ml coconut milk',
    '3½ oz grated coconut',
    '1 pinch salt',
    '5½ oz palm sugar (finely chopped)',
]


def ingredient(amount, unit, name, *, metric=None, notes=''):
    """One WPRM ingredient in the default system 1, with its system 2 amount when the site has one."""
    entry = {'uid': 0, 'amount': amount, 'unit': unit, 'name': name, 'notes': notes, 'type': 'ingredient'}
    if metric is not None:
        entry['converted'] = {'2': {'amount': metric[0], 'unit': metric[1], 'unit_id': 1}}
    return entry


def us_ingredients():
    return [
        ingredient('8', 'oz', 'all-purpose flour', metric=('250', 'g')),
        ingredient('200', 'ml', 'coconut milk', metric=('200', 'ml')),
        ingredient('3½', 'oz', 'grated coconut', metric=('100', 'g')),
        ingredient('1', 'pinch', 'salt'),  # no conversion: a pinch is a pinch
        ingredient('5½', 'oz', 'palm sugar', metric=('150', 'g'), notes='finely chopped'),
    ]


BUTTONS = (
    '<div class="wprm-unit-conversion-container">'
    '<button class="wprm-unit-conversion wprmpuc-active" data-system="1" data-recipe="9001" '
    'aria-label="Change unit system to US Customary">US Customary</button>'
    '<button class="wprm-unit-conversion" data-system="2" data-recipe="9001" '
    'aria-label="Change unit system to Metric">Metric</button></div>'
)


def wprm_script(recipes, *, original_system=1):
    """The inline script WPRM writes: `window.wprm_recipes = {...}` (a dict of recipes, or raw text as given)."""
    if isinstance(recipes, str):
        body = recipes
    else:
        body = json.dumps(
            {
                key: {
                    'type': 'food',
                    'name': name,
                    'ingredients': ingredients,
                    'originalSystem': original_system,
                    'currentSystem': original_system,
                    'unitSystems': [1, 2],
                }  # fmt: skip
                for key, (name, ingredients) in recipes.items()
            }
        ).replace('/', '\\/')
    # WPRM's own pages load it lazily, under a script type no browser runs: it is read the same either way.
    return f'<script type="rocketlazyloadscript">window.wprm_recipes = {body}</script>'


def wprm_page(lines=None, ingredients=None, *, buttons=BUTTONS, script=None, original_system=1, extra=''):
    """An invented WPRM page: JSON-LD lines, the unit buttons, and the recipe data script."""
    ld = {
        '@context': 'https://schema.org',
        '@type': 'Recipe',
        'name': 'Invented pandan dumplings',
        'author': {'@type': 'Person', 'name': 'A. Cook'},
        'recipeIngredient': US_LINES if lines is None else lines,
        'recipeInstructions': [{'@type': 'HowToStep', 'text': 'Knead, fill and boil.'}],
    }
    if script is None:
        data = us_ingredients() if ingredients is None else ingredients
        script = wprm_script({'recipe-9001': ('Invented pandan dumplings', data)}, original_system=original_system)
    return (
        '<!doctype html><html><head><title>Invented</title>'
        f'<script type="application/ld+json">{json.dumps(ld)}</script></head>'
        f'<body>{buttons}<ul class="wprm-recipe-ingredients"></ul>{extra}{script}</body></html>'
    )


def draft_of(html):
    return page_draft(html.encode('utf-8'), 'utf-8', URL)


def parts(draft):
    """Each line as (text as written, amount text, quantity, unit, name, prep note)."""
    return [
        (line['text'], line['quantity_text'], line['quantity'], line['unit'], line['name'], line['prep_note'])
        for line in draft['lines']
    ]


# As the page writes them by default: what any fallback must give, line for line.
AS_WRITTEN = [
    ('8 oz all-purpose flour', '8 oz', 8, 'oz', 'all-purpose flour', None),
    ('200 ml coconut milk', '200 ml', 200, 'ml', 'coconut milk', None),
    ('3½ oz grated coconut', '3½ oz', 3.5, 'oz', 'grated coconut', None),
    ('1 pinch salt', '1 pinch', 1, 'pinch', 'salt', None),
    ('5½ oz palm sugar (finely chopped)', '5½ oz', 5.5, 'oz', 'palm sugar', 'finely chopped'),
]


def assert_fallback(draft):
    """The whole recipe as the page writes it by default, never part converted, and a note saying why."""
    assert parts(draft) == AS_WRITTEN
    assert METRIC_NOTE not in draft['notes']
    assert FALLBACK_NOTE in draft['notes']


# ---- metric as the second system: the lines are drafted in it ----


def test_metric_as_system_2_drafts_the_lines_in_its_amounts_keeping_the_text_as_written():
    draft = draft_of(wprm_page())
    # The site's metric numbers, the text as the page wrote it by default: 8 oz -> 250 g, 3½ oz -> 100 g,
    # 5½ oz -> 150 g; 200 ml is 200 ml in both; a pinch has no conversion and stays as written.
    assert parts(draft) == [
        ('8 oz all-purpose flour', '250 g', 250, 'g', 'all-purpose flour', None),
        ('200 ml coconut milk', '200 ml', 200, 'ml', 'coconut milk', None),
        ('3½ oz grated coconut', '100 g', 100, 'g', 'grated coconut', None),
        ('1 pinch salt', '1 pinch', 1, 'pinch', 'salt', None),
        ('5½ oz palm sugar (finely chopped)', '150 g', 150, 'g', 'palm sugar', 'finely chopped'),
    ]
    # Metric units are read as written: nothing left unsure (ounces were medium).
    assert [line['confidence'] for line in draft['lines']] == [{}, {}, {}, {}, {}]
    assert [line['status'] for line in draft['lines']] == ['parsed'] * 5
    # The author's line first, then the note saying where the amounts came from.
    assert draft['notes'].split('\n')[0] == 'By A. Cook'
    assert METRIC_NOTE in draft['notes'].split('\n')[1]
    # Everything else is the page's, as before.
    assert draft['title'] == 'Invented pandan dumplings'
    assert [step['text'] for step in draft['steps']] == ['Knead, fill and boil.']
    validate_draft(draft)


def test_the_region_is_inferred_from_the_lines_as_the_page_writes_them():
    # Read from the page's own lines, the clues are its millilitres and the flour's name; the site's grams would
    # add "grams", which the page itself never writes.
    draft = draft_of(wprm_page())
    clues = ['millilitres', 'all-purpose flour']
    assert (draft['region'], draft['region_inferred'], draft['region_clues']) == (None, False, clues)


def test_a_line_without_a_conversion_keeps_its_text_and_amount():
    draft = draft_of(wprm_page())
    salt = draft['lines'][3]
    assert (salt['text'], salt['quantity_text'], salt['quantity'], salt['unit']) == (
        '1 pinch salt',
        '1 pinch',
        1,
        'pinch',
    )


def test_a_conversion_with_an_empty_amount_is_no_conversion():
    data = us_ingredients()
    data[3] = ingredient('1', 'pinch', 'salt', metric=('', ''))
    assert parts(draft_of(wprm_page(ingredients=data)))[3] == AS_WRITTEN[3]


def test_the_metric_system_is_found_by_its_units_when_the_page_has_no_buttons():
    draft = draft_of(wprm_page(buttons=''))
    assert parts(draft)[0] == ('8 oz all-purpose flour', '250 g', 250, 'g', 'all-purpose flour', None)
    assert METRIC_NOTE in draft['notes']


def test_buttons_without_a_metric_label_leave_it_to_the_units():
    # The site names its systems "US" and "Weights": no label says metric, so system 2's grams decide.
    buttons = BUTTONS.replace('Change unit system to Metric', 'Weights').replace('>Metric<', '>Weights<')
    assert parts(draft_of(wprm_page(buttons=buttons)))[0][1] == '250 g'


def test_a_metric_label_on_a_system_the_data_does_not_have_is_no_answer():
    # The buttons call system 3 metric, but no ingredient has a system 3 amount: the units decide (system 2).
    buttons = BUTTONS.replace('data-system="2"', 'data-system="3"')
    assert parts(draft_of(wprm_page(buttons=buttons)))[0][1] == '250 g'


# ---- metric as the first system: the page's JSON-LD is metric already ----


def metric_first_page(buttons=None):
    lines = ['250 g all-purpose flour', '200 ml coconut milk', '100 g grated coconut', '1 pinch salt']
    data = [
        ingredient('250', 'g', 'all-purpose flour', metric=('8¾', 'oz')),
        ingredient('200', 'ml', 'coconut milk', metric=('¾', 'cup')),
        ingredient('100', 'g', 'grated coconut', metric=('3½', 'oz')),
        ingredient('1', 'pinch', 'salt'),
    ]
    if buttons is None:
        buttons = (
            '<button class="wprm-unit-conversion" data-system="1" aria-label="Change unit system to Metric">'
            'Metric</button><button class="wprm-unit-conversion" data-system="2" '
            'aria-label="Change unit system to US Customary">US Customary</button>'
        )
    return wprm_page(lines, data, buttons=buttons)


@pytest.mark.parametrize('buttons', [None, ''], ids=['by its button', 'by its units'])
def test_metric_as_system_1_leaves_the_draft_as_the_page_writes_it(buttons):
    draft = draft_of(metric_first_page(buttons))
    assert parts(draft) == [
        ('250 g all-purpose flour', '250 g', 250, 'g', 'all-purpose flour', None),
        ('200 ml coconut milk', '200 ml', 200, 'ml', 'coconut milk', None),
        ('100 g grated coconut', '100 g', 100, 'g', 'grated coconut', None),
        ('1 pinch salt', '1 pinch', 1, 'pinch', 'salt', None),
    ]
    # Nothing was taken from the site's other option, so there is nothing to say.
    assert draft['notes'] == 'By A. Cook'


# ---- no unit conversion: the draft is exactly as before ----


def test_a_wprm_page_without_unit_conversion_is_drafted_as_before_with_no_note():
    data = [ingredient(*line[1].split(' ', 1), line[4]) for line in AS_WRITTEN]  # no `converted` anywhere
    draft = draft_of(wprm_page(ingredients=data, buttons=''))
    assert parts(draft) == AS_WRITTEN
    assert draft['notes'] == 'By A. Cook'


def test_a_page_with_no_wprm_data_is_drafted_as_before():
    draft = draft_of(wprm_page(buttons='', script=''))
    assert parts(draft) == AS_WRITTEN
    assert draft['notes'] == 'By A. Cook'


# ---- anything uncertain: the whole recipe as the page writes it, and a note ----


def test_one_ingredient_fewer_in_the_plugins_data_falls_back_for_the_whole_recipe():
    assert_fallback(draft_of(wprm_page(ingredients=us_ingredients()[:-1])))


def test_a_name_that_does_not_match_its_line_falls_back_for_the_whole_recipe():
    data = us_ingredients()
    data[2] = ingredient('3½', 'oz', 'desiccated coconut', metric=('100', 'g'))
    assert_fallback(draft_of(wprm_page(ingredients=data)))


def test_lines_in_another_order_fall_back_for_the_whole_recipe():
    data = us_ingredients()
    data[0], data[2] = data[2], data[0]
    assert_fallback(draft_of(wprm_page(ingredients=data)))


def test_an_amount_the_line_does_not_start_with_falls_back_for_the_whole_recipe():
    data = us_ingredients()
    data[0] = ingredient('9', 'oz', 'all-purpose flour', metric=('250', 'g'))
    assert_fallback(draft_of(wprm_page(ingredients=data)))


@pytest.mark.parametrize(
    'metric',
    [
        ('two hundred', 'g'),
        ('250', '<img src=x onerror=alert(1)>'),
        ('250', 'g' * 100),
        ('9' * 40, 'g'),
        ('1e309', 'g'),
    ],
    ids=['words', 'markup unit', 'long unit', 'long amount', 'overflowing amount'],
)
def test_an_unreadable_conversion_falls_back_for_the_whole_recipe(metric):
    data = us_ingredients()
    data[2] = ingredient('3½', 'oz', 'grated coconut', metric=metric)
    assert_fallback(draft_of(wprm_page(ingredients=data)))


@pytest.mark.parametrize(
    'converted',
    [['250', 'g'], {'2': '250 g'}, {'2': {'amount': 250, 'unit': 'g'}}, {'2': {'amount': '250', 'unit': None}}],
    ids=['a list', 'text', 'a number', 'no unit'],
)
def test_a_conversion_of_the_wrong_shape_falls_back_for_the_whole_recipe(converted):
    data = us_ingredients()
    data[0]['converted'] = converted
    assert_fallback(draft_of(wprm_page(ingredients=data)))


@pytest.mark.parametrize(
    'script',
    [
        '<script>window.wprm_recipes = {"recipe-9001": {"ingredients": [{"converted": {"2": </script>',
        '<script>window.wprm_recipes = {"recipe-9001": {"ingredients": "not a list", "converted": {"2": {}}}}</script>',
        '<script>window.wprm_recipes = ["recipe-9001"]</script>',
        '<script>window.wprm_recipes = {}</script>',
        '<script>window.wprm_recipes = loadRecipes({"converted": {"2": {}}})</script>',
    ],
    ids=['cut off', 'ingredients not a list', 'not an object', 'no recipes', 'a call, not data'],
)
def test_malformed_plugin_data_beside_the_metric_buttons_falls_back(script):
    assert_fallback(draft_of(wprm_page(script=script)))


def test_conversion_buttons_with_no_plugin_data_fall_back_with_a_note():
    assert_fallback(draft_of(wprm_page(script='')))


def test_no_original_system_falls_back():
    page = wprm_page().replace('"originalSystem": 1', '"originalSystem": "one"')
    assert_fallback(draft_of(page))


def test_a_page_whose_metric_system_cannot_be_told_falls_back():
    # No buttons, and system 2 is in cups: neither system is metric by its units.
    data = us_ingredients()
    for entry in data:
        if 'converted' in entry:
            entry['converted']['2'] |= {'amount': '1', 'unit': 'cup'}
    assert_fallback(draft_of(wprm_page(ingredients=data, buttons='')))


def test_two_recipes_on_the_page_use_the_one_named_as_the_draft():
    other = [ingredient('1', 'lb', 'butter', metric=('450', 'g'))]
    script = wprm_script(
        {'recipe-1': ('Invented butter cake', other), 'recipe-9001': ('Invented pandan dumplings', us_ingredients())}
    )
    assert parts(draft_of(wprm_page(script=script)))[0][1] == '250 g'


def test_two_recipes_neither_named_as_the_draft_fall_back():
    script = wprm_script({'recipe-1': ('Invented cake', us_ingredients()), 'recipe-2': ('Invented pie', [])})
    assert_fallback(draft_of(wprm_page(script=script)))


def test_the_script_is_read_as_data_never_run():
    # A page that puts code where WPRM puts data: nothing is evaluated, and the draft falls back.
    script = '<script>window.wprm_recipes = (function(){ return {"converted": {"2": {}}}; })()</script>'
    assert_fallback(draft_of(wprm_page(script=script)))


# ---- hostile sizes: cheap, and the whole recipe as written ----


def test_plugin_data_past_its_size_limit_is_not_read():
    padding = {'padding': 'x' * 3_000_000}
    script = wprm_script({'recipe-9001': ('Invented pandan dumplings', us_ingredients())}).replace(
        '{"recipe-9001"', json.dumps(padding)[:-1] + ', "recipe-9001"'
    )
    start = time.perf_counter()
    draft = draft_of(wprm_page(script=script))
    assert time.perf_counter() - start < 5
    assert_fallback(draft)


def test_deeply_nested_plugin_data_falls_back_without_an_error():
    nested = '{"converted": ' * 50_000 + '{}' + '}' * 50_000
    assert_fallback(draft_of(wprm_page(script=f'<script>window.wprm_recipes = {nested}</script>')))


def test_too_many_ingredients_fall_back():
    data = us_ingredients() * 400  # 2000 entries, past any recipe
    assert_fallback(draft_of(wprm_page(ingredients=data)))


def test_too_many_recipes_fall_back():
    recipes = {f'recipe-{i}': ('Invented pandan dumplings', us_ingredients()) for i in range(200)}
    assert_fallback(draft_of(wprm_page(script=wprm_script(recipes))))


def test_many_unit_buttons_cost_little():
    buttons = BUTTONS + '<button class="wprm-unit-conversion" data-system="3">Metric</button>' * 5_000
    start = time.perf_counter()
    draft = draft_of(wprm_page(buttons=buttons))
    assert time.perf_counter() - start < 5
    # System 3 is not one the data has: the label is ambiguous, so the units decide (system 2: grams).
    assert parts(draft)[0][1] == '250 g'


# ---- a metric amount must read as plainly as an amount and a unit (review of #236) ----


@pytest.mark.parametrize(
    'metric',
    [('250', ''), ('250', 'large'), ('1,000', 'g')],
    ids=['no unit: a weight would become a count', 'a size, not a unit', 'a thousands separator'],
)
def test_a_metric_amount_that_does_not_read_as_an_amount_and_unit_falls_back(metric):
    # "8 oz all-purpose flour" as "250 all-purpose flour" would be 250 flours, at high confidence; "1,000 g" reads
    # as no number. Either way the whole recipe keeps the page's amounts.
    data = us_ingredients()
    data[0] = ingredient('8', 'oz', 'all-purpose flour', metric=metric)
    assert_fallback(draft_of(wprm_page(ingredients=data)))


@pytest.mark.parametrize('label', ['Imperial (non-metric)', 'Non metric', 'Nonmetric'])
def test_a_label_saying_not_metric_is_not_read_as_metric(label):
    # The page is metric by default; its other system is in ounces and cups, labelled as not metric. Read by its
    # units, system 1 is metric: nothing changes.
    buttons = f'<button class="wprm-unit-conversion" data-system="2" aria-label="{label}">{label}</button>'
    draft = draft_of(metric_first_page(buttons))
    assert parts(draft)[0] == ('250 g all-purpose flour', '250 g', 250, 'g', 'all-purpose flour', None)
    assert draft['notes'] == 'By A. Cook'


def test_a_metric_label_on_a_system_in_imperial_units_is_not_believed():
    # A mislabelled button calls the ounces system metric: its units say otherwise, so they decide (system 1).
    buttons = '<button class="wprm-unit-conversion" data-system="2" aria-label="Metric">Metric</button>'
    draft = draft_of(metric_first_page(buttons))
    assert parts(draft)[0][1] == '250 g'
    assert draft['notes'] == 'By A. Cook'


@pytest.mark.parametrize(
    'before',
    [
        '<script>if (window.wprm_recipes === undefined) { }</script>',
        '<script>window.wprm_recipes = window.wprm_recipes || {};</script>',
    ],
    ids=['a comparison', 'a default first'],
)
def test_the_data_is_found_past_an_earlier_mention_that_is_not_it(before):
    assert parts(draft_of(wprm_page(extra=before)))[0][1] == '250 g'


def test_an_unexpected_failure_in_the_metric_step_keeps_the_pages_own_draft(monkeypatch):
    from recipeasy.domain import metric_option

    def broken(*args):
        raise TypeError('an unforeseen shape')

    monkeypatch.setattr(metric_option, 'prefer_metric', broken)
    draft = draft_of(wprm_page())
    assert parts(draft) == AS_WRITTEN
    assert draft['notes'] == 'By A. Cook'
