"""An amount typed with its unit on a line left with no unit (#228, found by this suite for #222).

The cook types "200 g" in Amount and leaves Unit at "No unit". The recipe must never say something other than what
was typed: either the save is refused and says why, or the line is stored in grams. It was stored as a count of 200,
and the page read "200 test spelt flours"; now the save is refused and names g.
"""

from playwright.sync_api import Page, expect


def test_an_amount_typed_with_a_unit_is_never_saved_as_a_bare_count(page: Page, server):
    assert server.api.post('/api/ingredients', json={'name': 'Test spelt flour'}).status_code == 201
    page.goto(f'{server.url}/recipes/new')
    page.get_by_label('Title').fill('Invented spelt porridge')
    page.get_by_role('button', name='Add ingredient').click()
    line = page.get_by_role('listitem', name='Ingredient 1')
    line.get_by_label('Amount').fill('200 g')
    line.get_by_placeholder('Search ingredients').fill('Test spelt flour')
    page.get_by_role('list', name='Matches for line 1').get_by_role('button', name='Test spelt flour').click()
    page.get_by_role('button', name='Create recipe').click()

    # Either the form stays, saying why, or the recipe holds 200 grams.
    page.wait_for_load_state('networkidle')
    recipes = server.api.get('/api/recipes').json()
    if not recipes:
        # Refused: the amount's own error says why, naming the unit, and offers to set it.
        expect(line.get_by_text("'200 g' is in g, but the line has no unit: set the unit to g")).to_be_visible()
        line.get_by_role('button', name='Use g as the unit').click()
        page.get_by_role('button', name='Create recipe').click()
        page.wait_for_url('**/recipes/*')
        page.wait_for_load_state('networkidle')
        recipes = server.api.get('/api/recipes').json()
    [summary] = recipes
    stored = server.api.get(f'/api/recipes/{summary["id"]}').json()
    [saved] = stored['lines']
    assert (saved['quantity'], saved['unit']) == (200, 'g')
