"""A cook types "1 lb 2 oz" and leaves the unit empty: the form offers lb, and the whole amount is saved and shown."""

from playwright.sync_api import Page, expect


def test_an_amount_in_two_units_is_typed_saved_and_shown_whole(page: Page, server):
    assert server.api.post('/api/ingredients', json={'name': 'Test beef'}).status_code == 201
    page.goto(f'{server.url}/recipes/new')
    title = page.get_by_label('Title')
    title.press_sequentially('Invented stew ' * 4)  # typing stops at 50 characters
    assert len(title.input_value()) == 50
    title.fill('Invented barley stew')
    page.get_by_role('button', name='Add ingredient').click()
    line = page.get_by_role('listitem', name='Ingredient 1')
    line.get_by_label('Amount').fill('1 lb 2 oz')
    line.get_by_placeholder('Search ingredients').fill('Test beef')
    page.get_by_role('list', name='Matches for line 1').get_by_role('button', name='Test beef').click()
    line.get_by_role('button', name='Use lb as the unit').click()
    page.get_by_role('button', name='Create recipe').click()

    expect(page.get_by_role('heading', level=1, name='Invented barley stew')).to_be_visible()
    expect(page.get_by_text('510 g')).to_be_visible()  # 18 oz x 28.35 g
    page.get_by_label('As entered').check()
    expect(page.get_by_text('1 lb 2 oz')).to_be_visible()
    [summary] = server.api.get('/api/recipes').json()
    [saved] = server.api.get(f'/api/recipes/{summary["id"]}').json()['lines']
    assert (saved['quantity_text'], saved['quantity'], saved['unit']) == ('1 lb 2 oz', 1.125, 'lb')
