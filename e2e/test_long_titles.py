"""The longest recipe and variant names stay inside the screen: the phone's shopping list and the shelves' cards.

A native select is as wide as its longest option, which made the shopping list scroll sideways; a shelf's cards all
stretched to its longest title. Text stored before its cap stays until it is changed, then is held to it.
"""

import sqlite3
from contextlib import closing

from playwright.sync_api import Page, expect

from recipe_page import add_to_list, open_list

# As long as a title or a variant's name may be: 50 characters.
LONG = 'Invented three-layer caramelised hazelnut meringue'
VARIANT = 'Smaller, with more smoked and salted praline crumb'

OLDER = 'Smaller, with even more smoked and salted praline crumb on top'  # 62: stored before names had a cap


def make(server, title, **fields):
    body = {'title': title, 'steps': [{'text': 'Mix.'}], 'tags': [{'name': 'Sponge cakes', 'kind': 'type'}], **fields}
    response = server.api.post('/api/recipes', json=body)
    assert response.status_code == 201, response.text
    return response.json()['id']


def test_long_names_do_not_widen_the_shopping_list_or_stretch_the_shelves(page: Page, server):
    long = make(server, LONG)
    make(server, 'Invented sponge')
    assert server.api.post(f'/api/recipes/{long}/variants', json={'name': VARIANT}).status_code == 201

    page.goto(f'{server.url}/recipes/{long}')
    add_to_list(page)
    open_list(page)
    page.get_by_text('Recipes, scales and units').click()
    expect(page.get_by_label('Variant')).to_be_visible()
    expect(page.get_by_label('Add a recipe')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth') == 390  # the phone's width: no sideways scroll

    page.goto(f'{server.url}/')
    card = page.locator('.shelf-card', has_text='Invented three-layer').last
    # Two lines of the name, not eight; all of it on hover.
    title = page.get_by_title(LONG, exact=True).first
    expect(title).to_be_visible()
    lines = 'el => el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight)'
    assert round(title.evaluate(lines)) == 2
    assert card.bounding_box()['height'] < 220  # a photo (~104), two lines of name (~42), two of its base's


def test_a_longer_name_stored_before_the_cap_stays_as_the_variant_is_edited(page: Page, server):
    oats = server.api.post('/api/ingredients', json={'name': 'Test oats'}).json()['id']
    line = {'ingredient_id': oats, 'quantity_text': '200 g', 'unit': 'g'}
    base = make(server, 'Invented oat biscuits', lines=[line])
    path = f'/api/recipes/{base}/variants'
    variant = server.api.post(path, json={'name': VARIANT}).json()['id']
    # No save makes one now, so it is put where an older version left it.
    with closing(sqlite3.connect(next(server.data_dir.glob('*.db')))) as db, db:
        db.execute('UPDATE variant SET name = ?, name_key = ? WHERE id = ?', (OLDER, OLDER.casefold(), variant))

    page.goto(f'{server.url}/recipes/{base}/variants/{variant}/edit')
    name = page.get_by_label('Variant name')
    expect(name).to_have_value(OLDER)
    save = page.get_by_role('button', name='Save variant')
    expect(save).to_have_text('Save variant')  # the name as it was is no change
    page.get_by_role('button', name='Change 200 g Test oats').click()
    page.get_by_role('listitem', name='Ingredient 1').get_by_label('Amount').fill('150 g')
    expect(save).to_have_text('Save variant · 1 change')
    save.click()
    page.wait_for_url(f'**/variants/{variant}')  # its page, once saved
    expect(page.get_by_role('heading', level=1, name=OLDER)).to_be_visible()
    saved = server.api.get(f'{path}/{variant}').json()
    assert (saved['name'], [op['line']['quantity'] for op in saved['operations']]) == (OLDER, [150])

    # Changed, it is held to the cap, beside the field.
    page.goto(f'{server.url}/recipes/{base}/variants/{variant}/edit')
    name.press('End')
    name.press('Backspace')
    save.click()
    expect(page.locator('#variant-name-error')).to_have_text('At most 50 characters, and this is 61: shorten it.')
    name.fill(VARIANT)
    save.click()
    page.wait_for_url(f'**/variants/{variant}')
    expect(page.get_by_role('heading', level=1, name=VARIANT)).to_be_visible()


# A long step, as a recipe from before the caps on free text (#365) may have: 5,000 characters is the most typed now.
WORDS = 'Fold the invented batter over itself, slowly. '  # 46
OLDER_STEP = (WORDS * 110).strip()  # 5,059


def test_a_longer_step_stored_before_the_cap_stays_until_it_is_changed(page: Page, server):
    recipe = make(server, 'Invented pound cake')
    # No save makes one now, so it is put where an older version (or an import of its export) left it.
    with closing(sqlite3.connect(next(server.data_dir.glob('*.db')))) as db, db:
        db.execute('UPDATE step SET text = ? WHERE recipe_id = ?', (OLDER_STEP, recipe))

    page.goto(f'{server.url}/recipes/{recipe}/edit')
    step = page.get_by_role('textbox', name='Step 1')
    expect(step).to_have_value(OLDER_STEP)
    page.get_by_label('Description').fill('Invented, and long-winded.')
    page.get_by_role('button', name='Save').click()
    page.wait_for_url(f'**/recipes/{recipe}')  # its page, once saved
    saved = server.api.get(f'/api/recipes/{recipe}').json()
    assert (saved['description'], saved['steps'][0]['text']) == ('Invented, and long-winded.', OLDER_STEP)

    # Changed, it is held to the cap, beside the step, and nothing is cut.
    page.goto(f'{server.url}/recipes/{recipe}/edit')
    step.fill(OLDER_STEP + ' Rest it.')
    page.get_by_role('button', name='Save').click()
    expect(page.locator(f'#{step.get_attribute("id")}-error')).to_have_text(
        'At most 5,000 characters for a step, and this is 5,068: shorten it.'
    )
    expect(step).to_have_value(OLDER_STEP + ' Rest it.')
    step.fill(OLDER_STEP[:5000])
    page.get_by_role('button', name='Save').click()
    page.wait_for_url(f'**/recipes/{recipe}')  # its page, once saved
    assert server.api.get(f'/api/recipes/{recipe}').json()['steps'][0]['text'] == OLDER_STEP[:5000]
