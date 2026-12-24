"""A cook types "1 lb 2 oz" and leaves the unit empty: the form offers lb, and the whole amount is saved and shown.

A line saved when only its first number was read says so in the form, and is read again at a tap.
"""

import sqlite3
from contextlib import closing

from playwright.sync_api import Page, expect

from recipe_page import set_units


def test_an_amount_in_two_units_is_typed_saved_and_shown_whole(page: Page, server):
    assert server.api.post('/api/ingredients', json={'name': 'Test beef'}).status_code == 201
    page.goto(f'{server.url}/recipes/new')
    title = page.get_by_label('Title')
    title.fill('Invented barley stew')
    page.get_by_role('button', name='Add ingredient').click()
    line = page.get_by_role('listitem', name='Ingredient 1')
    line.get_by_label('Amount').fill('1 lb 2 oz')
    line.get_by_placeholder('Search ingredients').fill('Test beef')
    page.get_by_role('listbox', name='Matches for line 1').get_by_role('option', name='Test beef').click()
    expect(line.get_by_label('Unit')).to_have_value('lb')  # as typed: the first unit is the amount's
    page.get_by_role('button', name='Create recipe').click()

    expect(page.get_by_role('heading', level=1, name='Invented barley stew')).to_be_visible()
    expect(page.get_by_text('510 g')).to_be_visible()  # 18 oz x 28.35 g
    set_units(page, 'As entered')
    expect(page.get_by_text('1 lb 2 oz')).to_be_visible()
    [summary] = server.api.get('/api/recipes').json()
    [saved] = server.api.get(f'/api/recipes/{summary["id"]}').json()['lines']
    assert (saved['quantity_text'], saved['quantity'], saved['unit']) == ('1 lb 2 oz', 1.125, 'lb')


def test_an_amount_saved_as_its_first_number_is_read_again_when_the_cook_asks(page: Page, server):
    beef = server.api.post('/api/ingredients', json={'name': 'Test beef'}).json()['id']
    line = {'ingredient_id': beef, 'quantity_text': '1 lb 2 oz', 'unit': 'lb'}
    recipe = server.api.post('/api/recipes', json={'title': 'Invented stew', 'lines': [line]}).json()['id']
    # No save makes one now, so it is put where an older version left it.
    with closing(sqlite3.connect(next(server.data_dir.glob('*.db')))) as db, db:
        db.execute('UPDATE ingredient_line SET quantity = 1, normalised_quantity = 453.59237')

    def stored(path: str = '') -> list:
        return server.api.get(f'/api/recipes/{recipe}{path}').json()

    # A new variant that changes only the line's note keeps the amount as it is stored.
    page.goto(f'{server.url}/recipes/{recipe}/variants/new')
    page.get_by_label('Variant name').fill('Diced')
    page.get_by_role('button', name='Change 1 lb 2 oz').click()
    row = page.get_by_role('listitem', name='Ingredient 1')
    expect(row.get_by_text('Read as 1 lb when it was saved.')).to_be_visible()
    row.get_by_label('Prep note').fill('diced')
    page.get_by_role('button', name='Save variant').click()
    page.wait_for_url(lambda url: 'variants/' in url and not url.endswith('/new'))
    [variant] = stored('/variants')
    [operation] = stored(f'/variants/{variant["id"]}')['operations']
    assert (operation['line']['quantity'], operation['line']['prep_note']) == (1, 'diced')

    # Its amount typed again in the variant, the same text: the whole of it.
    page.goto(f'{server.url}/recipes/{recipe}/variants/{variant["id"]}/edit')
    row.get_by_label('Amount').fill('1 lb 2 o')
    row.get_by_label('Amount').fill('1 lb 2 oz')
    page.get_by_role('button', name='Save variant').click()
    page.wait_for_url(f'**/variants/{variant["id"]}')
    [operation] = stored(f'/variants/{variant["id"]}')['operations']
    assert operation['line']['quantity'] == 1.125

    # On the recipe itself, at a tap.
    page.goto(f'{server.url}/recipes/{recipe}/edit')
    row.get_by_role('button', name='Read as 1 lb 2 oz (1.125 lb)').click()
    expect(row.get_by_text('= 1.125 lb')).to_be_visible()
    page.get_by_role('button', name='Save').first.click()
    page.wait_for_url(f'**/recipes/{recipe}')
    assert stored()['lines'][0]['quantity'] == 1.125


def test_a_variant_whose_amount_is_typed_back_to_the_bases_changes_nothing(page: Page, server):
    beef = server.api.post('/api/ingredients', json={'name': 'Test beef'}).json()['id']
    line = {'ingredient_id': beef, 'quantity_text': '1 lb 2 oz', 'unit': 'lb'}
    recipe = server.api.post('/api/recipes', json={'title': 'Invented stew', 'lines': [line]}).json()['id']

    page.goto(f'{server.url}/recipes/{recipe}/variants/new')
    page.get_by_label('Variant name').fill('Same')
    page.get_by_role('button', name='Change 1 lb 2 oz').click()
    amount = page.get_by_role('listitem', name='Ingredient 1').get_by_label('Amount')
    save = page.get_by_role('button', name='Save variant')
    amount.fill('1 lb 3 oz')
    expect(save).to_have_text('Save variant · 1 change')
    amount.fill('1 lb 2 oz')
    expect(save).to_have_text('Save variant')
    save.click()
    page.wait_for_url(lambda url: 'variants/' in url and not url.endswith('/new'))
    [variant] = server.api.get(f'/api/recipes/{recipe}/variants').json()
    assert server.api.get(f'/api/recipes/{recipe}/variants/{variant["id"]}').json()['operations'] == []
