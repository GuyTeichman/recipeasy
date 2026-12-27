"""Ingredients are entered by keyboard on two-row cards, saved, and read back on the recipe's page (#375).

New recipe → each line's amount with its unit, its ingredient from the matches with the arrow keys and Enter, a prep
note, one optional, a group heading → a line moved into a group and one removed behind their "⋯" → saved → the page
shows it. Then the same in the editor of the stored recipe.
"""

import re

from playwright.sync_api import Locator, Page, expect

from recipe_page import choose, set_units

RECIPE_PAGE = re.compile(r'/recipes/[0-9a-f-]{36}(\?.*)?$')


def card(page: Page, number: int) -> Locator:
    return page.get_by_role('listitem', name=f'Ingredient {number}', exact=True)


def matches(page: Page, number: int) -> Locator:
    return page.get_by_role('listbox', name=f'Matches for line {number}').get_by_role('option')


def shown(page: Page) -> list[str]:
    """The ingredients of the recipe's page in order, group headings among them."""
    texts = page.locator('section.ingredients').locator('h3, li.line .line-main').all_text_contents()
    return [' '.join(text.split()) for text in texts]


def test_a_recipe_is_entered_by_keyboard_and_read_back(page: Page, server):
    for name, aliases in (
        ('Test milk chocolate', []),
        ('Test whole milk', ['Test milk']),
        ('Test spelt flour', []),
        ('Test spelt flakes', []),
        ('Test sugar', []),
        ('Test salt', []),
    ):
        assert server.api.post('/api/ingredients', json={'name': name, 'aliases': aliases}).status_code == 201
    keys = page.keyboard
    page.goto(f'{server.url}/recipes/new')
    page.get_by_label('Title').fill('Invented spelt bake')

    # The new line has the focus; "250 g" sets its unit. Tab goes on: unit, ingredient.
    page.get_by_role('button', name='Add ingredient').press('Enter')
    expect(card(page, 1).get_by_label('Amount')).to_be_focused()
    keys.type('250 g')
    expect(card(page, 1).get_by_label('Unit')).to_have_value('g')
    keys.press('Tab')
    # Left, the amount is the number alone: its unit is beside it.
    expect(card(page, 1).get_by_label('Amount')).to_have_value('250')
    keys.press('Tab')
    keys.type('test spelt')
    expect(matches(page, 1)).to_have_text(
        ['Test spelt flakes', 'Test spelt flour', 'Create “test spelt” as a new ingredient']
    )
    keys.press('ArrowDown')
    expect(matches(page, 1).nth(1)).to_have_attribute('aria-selected', 'true')
    keys.press('Enter')
    # Picked, not submitted; Tab goes on to the prep note, then Optional.
    expect(card(page, 1).get_by_role('group', name='Ingredient')).to_have_text('Test spelt flour')
    keys.press('Tab')
    keys.type('sifted')
    expect(card(page, 1).get_by_text('= 250 g')).to_have_count(0)

    # An ingredient whose other name is what was typed comes first, and says so; Enter takes it.
    page.get_by_role('button', name='Add ingredient').press('Enter')
    keys.type('1 1/2 cups')
    expect(card(page, 2).get_by_label('Unit')).to_have_value('us_cup')
    keys.press('Tab')
    keys.press('Tab')
    keys.type('test milk')
    expect(matches(page, 2)).to_have_text(['Test whole milk · also Test milk', 'Test milk chocolate'])
    assert matches(page, 2).first.inner_text() == 'Test whole milk · also Test milk'
    keys.press('Enter')

    # A heading, and under it two lines: one optional, one with a unit no table has.
    page.get_by_role('button', name='Add group heading').press('Enter')
    expect(page.get_by_role('textbox', name='Group heading above line 3')).to_be_focused()
    keys.type('Topping')
    keys.press('Enter')
    expect(card(page, 3).get_by_label('Amount')).to_be_focused()
    keys.type('2 tbsp')
    keys.press('Tab')
    keys.press('Tab')
    keys.type('test sugar')
    expect(matches(page, 3)).to_have_text(['Test sugar'])
    keys.press('Enter')
    keys.press('Tab')
    keys.press('Tab')
    keys.press('Space')
    expect(card(page, 3).get_by_label('Optional')).to_be_checked()
    page.get_by_role('button', name='Add ingredient').press('Enter')
    keys.type('1')
    card(page, 4).get_by_label('Unit').select_option('Other (type it)…')
    expect(card(page, 4).get_by_label('Unit of line 4, typed')).to_be_focused()
    keys.type('flick')
    card(page, 4).get_by_label('Ingredient', exact=True).focus()
    keys.type('test salt')
    expect(matches(page, 4)).to_have_text(['Test salt'])
    keys.press('Enter')

    # Behind ⋯: the milk moves past the heading into Topping, then down past the sugar.
    more = card(page, 2).get_by_role('button', name='More for line 2')
    more.press('Enter')
    card(page, 2).get_by_role('button', name='Move line 2 down').press('Enter')
    expect(page.get_by_role('textbox', name='Group heading above line 2')).to_have_value('Topping')
    card(page, 2).get_by_role('button', name='Move line 2 down').press('Enter')
    expect(card(page, 3).get_by_role('button', name='Move line 3 down')).to_be_focused()
    page.get_by_role('button', name='Create recipe').click()
    page.wait_for_url(RECIPE_PAGE)

    set_units(page, 'As entered')
    assert shown(page) == [
        '250 g test spelt flour, sifted',
        'Topping',
        '2 tbsp test sugar (optional)',
        '1½ cups test whole milk',
        '1 flick test salt',
    ]
    recipe = f'/api/recipes/{page.url.split("?")[0].rsplit("/", 1)[1]}'
    fields = ('quantity_text', 'quantity', 'unit', 'prep_note', 'optional', 'group_label')
    assert [tuple(line[field] for field in fields) for line in server.api.get(recipe).json()['lines']] == [
        ('250', 250, 'g', 'sifted', False, None),
        ('2', 2, 'us_tbsp', None, True, 'Topping'),
        ('1 1/2', 1.5, 'us_cup', None, False, 'Topping'),
        ('1', 1, 'flick', None, False, 'Topping'),
    ]

    # Edited: the heading renamed, a line's size set and a line removed behind their ⋯.
    choose(page, 'Edit')
    page.get_by_role('textbox', name='Group heading above line 2').fill('To finish')
    card(page, 2).get_by_role('button', name='More for line 2').click()
    card(page, 2).get_by_label('Size').select_option('small')
    card(page, 4).get_by_role('button', name='More for line 4').click()
    card(page, 4).get_by_role('button', name='Remove line 4').click()
    expect(card(page, 4)).to_have_count(0)
    page.get_by_role('button', name='Save changes').click()
    page.wait_for_url(RECIPE_PAGE)
    expect(page.locator('section.ingredients h3')).to_have_text('To finish')
    assert [(line['group_label'], line['item_size']) for line in server.api.get(recipe).json()['lines']] == [
        (None, None),
        ('To finish', 's'),
        ('To finish', None),
    ]


def test_headings_and_matches_left_by_mouse_end_as_they_are_saved(page: Page, server):
    names = ('Test plain flour', 'Test butter', 'Test icing sugar')
    ids = [server.api.post('/api/ingredients', json={'name': name}).json()['id'] for name in names]
    lines = [
        {'quantity_text': '100', 'unit': 'g', 'ingredient_id': id, 'group_label': group}
        for id, group in zip(ids, ('Base', 'Base', 'Topping'), strict=True)
    ]
    recipe = server.api.post('/api/recipes', json={'title': 'Invented bars', 'lines': lines}).json()['id']
    page.goto(f'{server.url}/recipes/{recipe}/edit')
    headings = page.get_by_role('textbox', name=re.compile('^Group heading'))
    lists = page.locator('.line-groups').get_by_role('list')
    expect(headings).to_have_count(2)
    expect(lists.nth(0).get_by_role('listitem')).to_have_count(2)

    # Named as the group above: one group as soon as the cook clicks on, and the click still lands.
    headings.nth(1).fill('Base')
    card(page, 3).get_by_label('Optional').click()
    expect(headings).to_have_count(1)
    expect(card(page, 3).get_by_label('Optional')).to_be_checked()
    expect(page.locator('.group-gone')).to_have_text('Two headings in a row were Base: they are one now.')

    # A new heading left without a name goes, and the button pressed meanwhile adds its line.
    page.get_by_role('button', name='Add group heading').click()
    expect(headings).to_have_count(2)
    page.get_by_role('button', name='Add ingredient').click()
    expect(headings).to_have_count(1)
    expect(card(page, 5).get_by_label('Amount')).to_be_focused()

    # The matches close when something else is clicked, under them too, and that click lands.
    card(page, 5).get_by_label('Ingredient', exact=True).fill('test')
    expect(matches(page, 5)).to_have_count(4)
    page.get_by_role('button', name='Add ingredient').click()
    expect(page.get_by_role('listbox')).to_have_count(0)
    expect(card(page, 6).get_by_label('Amount')).to_be_focused()

    for number in (6, 5, 4):
        card(page, number).get_by_role('button', name=f'More for line {number}').click()
        card(page, number).get_by_role('button', name=f'Remove line {number}').click()
    page.get_by_role('button', name='Save changes').click()
    page.wait_for_url(RECIPE_PAGE)
    saved = server.api.get(f'/api/recipes/{recipe}').json()['lines']
    assert [(line['group_label'], line['optional']) for line in saved] == [
        ('Base', False),
        ('Base', False),
        ('Base', True),
    ]
    assert page.locator('section.ingredients h3').all_text_contents() == ['Base']


def test_about_five_lines_fit_a_phones_screen_with_controls_large_enough_to_tap(page: Page, server):
    names = ('Test plain flour', 'Test salt', 'Test butter', 'Test sugar', 'Test cocoa')
    ids = [server.api.post('/api/ingredients', json={'name': name}).json()['id'] for name in names]
    lines = [{'quantity_text': '250', 'unit': 'g', 'ingredient_id': id} for id in ids]
    recipe = server.api.post('/api/recipes', json={'title': 'Invented bake', 'lines': lines}).json()['id']
    page.goto(f'{server.url}/recipes/{recipe}/edit')
    top, last = card(page, 1).bounding_box(), card(page, 5).bounding_box()
    assert last['y'] + last['height'] - top['y'] <= 640
    first = card(page, 1)
    controls = first.locator('input:not([type=checkbox]), select, button, label.check').all()
    assert len(controls) == 6
    for control in controls:
        box = control.bounding_box()
        assert box['height'] >= 44
        assert box['width'] >= 44
    # Nothing makes the page wider than the phone.
    assert page.evaluate('document.documentElement.scrollWidth') == 390


def test_pasted_lines_are_checked_then_added_fixed_and_saved(page: Page, server):
    # #426: a list with bullets, numbers, a Hebrew line, a two-unit amount and a heading pasted → what was read, ticked
    # → one unticked → added as cards, the heading's in its group → the unmatched one created from its proposed name
    # → saved → read back on the recipe's page and from the API.
    for name in ('Test egg', 'Test moon sugar', 'Test butter', 'Test milk', 'סוכר בדיקה'):
        assert server.api.post('/api/ingredients', json={'name': name}).status_code == 201
    page.goto(f'{server.url}/recipes/new')
    page.get_by_label('Title').fill('Invented moon sponge')

    page.get_by_role('button', name='Paste lines').click()
    box = page.get_by_role('textbox', name='Paste lines')
    expect(box).to_be_focused()
    pasted = (
        '• 3 test eggs, beaten\n- 120 g test moon sugar\n* 2 cups (480 ml) test milk\n100 גרם סוכר בדיקה\n-\n\n'
        'For the test glaze:\n1) 50 g test butter\n2) 1 tsp test glimmer extract'
    )
    box.fill(pasted)
    page.get_by_role('button', name='Read lines').click()

    read = page.get_by_role('list', name='Read from what you pasted')
    ticks = read.get_by_role('checkbox')
    # The bracketed metric amount is shown in place of the cups, as the import review shows it.
    expect(ticks).to_have_count(6)
    assert [tick.get_attribute('aria-label') for tick in ticks.all()] == [
        '3 Test egg',
        '120 g Test moon sugar',
        '480 ml Test milk',
        '100 גרם סוכר בדיקה',
        '50 g Test butter',
        '1 tsp test glimmer extract',
    ]
    for tick in ticks.all():
        expect(tick).to_be_checked()
    expect(read.get_by_text('Not in the catalogue: you’ll choose or create it after adding')).to_have_count(1)
    expect(read.get_by_text('note: beaten')).to_be_visible()
    expect(read.get_by_role('heading')).to_have_text('For the test glaze')
    # Nothing has joined the recipe yet.
    expect(page.get_by_text('No ingredients yet.')).to_be_visible()

    # Back to the text keeps it; read again, then the butter is left out.
    page.get_by_role('button', name='Back to the text').click()
    expect(box).to_have_value(pasted)
    page.get_by_role('button', name='Read lines').click()
    read.get_by_role('checkbox', name='50 g Test butter').uncheck()
    page.get_by_role('button', name='Add these 5 lines').click()

    expect(card(page, 5)).to_be_visible()
    expect(card(page, 6)).to_have_count(0)
    expect(card(page, 1).get_by_role('group', name='Ingredient')).to_have_text('Test egg')
    expect(card(page, 3).get_by_role('group', name='Ingredient')).to_have_text('Test milk')
    expect(card(page, 4).get_by_role('group', name='Ingredient')).to_have_text('סוכר בדיקה')
    expect(page.get_by_role('textbox', name='Group heading above line 5')).to_have_value('For the test glaze')
    expect(page.get_by_role('status').filter(has_text='Added 5 lines.')).to_have_text(
        'Added 5 lines. Line 5 is not in the catalogue yet: choose or create “test glimmer extract”.'
    )

    # The unmatched line has the focus on its ingredient, which holds the proposed name, to create it there.
    picker = card(page, 5).get_by_label('Ingredient', exact=True)
    expect(picker).to_be_focused()
    expect(picker).to_have_value('Test glimmer extract')
    expect(matches(page, 5).last).to_have_text('Create “Test glimmer extract” as a new ingredient')
    matches(page, 5).last.click()
    expect(card(page, 5).get_by_role('group', name='Ingredient')).to_have_text('Test glimmer extract')

    page.get_by_role('button', name='Create recipe').click()
    page.wait_for_url(RECIPE_PAGE)
    set_units(page, 'As entered')
    assert shown(page) == [
        '3 test eggs, beaten',
        '120 g test moon sugar',
        '480 ml test milk',
        '100 g סוכר בדיקה',
        'For the test glaze',
        '1 tsp test glimmer extract',
    ]
    recipe = f'/api/recipes/{page.url.split("?")[0].rsplit("/", 1)[1]}'
    fields = ('quantity', 'unit', 'prep_note', 'group_label')
    assert [tuple(line[field] for field in fields) for line in server.api.get(recipe).json()['lines']] == [
        (3, None, 'beaten', None),
        (120, 'g', None, None),
        (480, 'ml', None, None),
        (100, 'g', None, None),
        (1, 'us_tsp', None, 'For the test glaze'),
    ]
