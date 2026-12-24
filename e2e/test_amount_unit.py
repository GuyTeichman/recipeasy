"""An amount typed with its unit on a line left with no unit (#228, found by this suite for #222).

The cook types "200 g" in Amount. The recipe must never say something other than what was typed: it was stored as a
count of 200, and the page read "200 test spelt flours". Typing it sets the unit (#375); set back to "No unit", the save
is refused, naming g, and one tap sets the unit.
"""

from playwright.sync_api import Page, expect


def test_an_amount_typed_with_a_unit_is_never_saved_as_a_bare_count(page: Page, server):
    assert server.api.post('/api/ingredients', json={'name': 'Test spelt flour'}).status_code == 201
    page.goto(f'{server.url}/recipes/new')
    page.get_by_label('Title').fill('Invented spelt porridge')
    page.get_by_role('button', name='Add ingredient').click()
    line = page.get_by_role('listitem', name='Ingredient 1')
    line.get_by_label('Amount').fill('200 g')
    expect(line.get_by_label('Unit')).to_have_value('g')
    line.get_by_label('Unit').select_option('No unit')
    line.get_by_placeholder('Search ingredients').fill('Test spelt flour')
    page.get_by_role('listbox', name='Matches for line 1').get_by_role('option', name='Test spelt flour').click()
    page.get_by_role('button', name='Create recipe').click()

    # Refused: the amount's own error says why, naming the unit, and nothing is saved.
    expect(line.get_by_text("'200 g' is in g, but the line has no unit: set the unit to g")).to_be_visible()
    assert server.api.get('/api/recipes').json() == []

    # One tap sets the unit; saved again, the recipe page opens and the line holds 200 grams.
    line.get_by_role('button', name='Use g as the unit').click()
    expect(line.get_by_label('Unit')).to_have_value('g')
    page.get_by_role('button', name='Create recipe').click()
    expect(page.get_by_role('heading', level=1, name='Invented spelt porridge')).to_be_visible()
    [summary] = server.api.get('/api/recipes').json()
    [saved] = server.api.get(f'/api/recipes/{summary["id"]}').json()['lines']
    assert (saved['quantity'], saved['unit']) == (200, 'g')
