"""An imported "1/2 tsp (3g)" is shown as 3 g with the original's words beside it, also after "Save progress".

Saving progress wrote the shown number over the original's text, so the note came back as "From the original: 3".
"""

from playwright.sync_api import Page, expect

TEXT = 'Invented salt bread\n\nIngredients\nSalt 1/2 tsp (3g)\n\nMethod\nMix and bake.\n'


def test_the_originals_amount_stays_beside_the_line_through_saved_progress(page: Page, server):
    page.goto(f'{server.url}/imports')
    page.get_by_label('Typed text').check()
    page.get_by_label('The recipe').fill(TEXT)
    page.get_by_role('button', name='Import', exact=True).click()
    line = page.get_by_role('listitem', name='Ingredient 1')
    expect(line.get_by_role('textbox', name='Amount')).to_have_value('3')
    expect(line.get_by_text('From the original: 1/2 tsp (3g)')).to_be_visible()

    page.get_by_label('Description').fill('Plain.')
    page.get_by_role('button', name='Save progress').click()
    expect(page.get_by_text('Progress saved')).to_be_visible()
    page.reload()
    expect(line.get_by_role('textbox', name='Amount')).to_have_value('3')
    expect(line.get_by_text('From the original: 1/2 tsp (3g)')).to_be_visible()

    page.get_by_role('button', name='Save recipe').click()
    expect(page.get_by_role('heading', level=1, name='Invented salt bread')).to_be_visible()
    [summary] = server.api.get('/api/recipes').json()
    [saved] = server.api.get(f'/api/recipes/{summary["id"]}').json()['lines']
    assert (saved['quantity'], saved['unit']) == (3, 'g')
