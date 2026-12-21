"""Give a recipe another name in the form, see it on the recipe page, and find the recipe by it, in the browser (#268).

The cake and a buttercream are set up through the API (setting them up is not the flow under test). Every recipe is
invented.
"""

from playwright.sync_api import Page, expect


def test_another_name_is_added_in_the_form_shown_and_searched(page: Page, server):
    response = server.api.post('/api/recipes', json={'title': 'Invented vegan chocolate cake'})
    assert response.status_code == 201, response.text
    cake = response.json()
    other = server.api.post('/api/recipes', json={'title': 'Invented buttercream', 'aliases': ['SMBC']})
    assert other.status_code == 201, other.text

    page.goto(f'{server.url}/recipes/{cake["id"]}/edit')
    names = page.get_by_label('Also known as')
    # Another recipe's name is refused as it is added, saying whose it is.
    names.fill('smbc')
    page.get_by_role('button', name='Add name').click()
    expect(page.get_by_text('Already another name of “Invented buttercream”.')).to_be_visible()
    # Enter adds a name without saving the form.
    names.fill('Wacky cake')
    names.press('Enter')
    names.fill('Depression cake')
    page.get_by_role('button', name='Add name').click()
    expect(page.get_by_role('list', name='Other names').get_by_role('listitem')).to_have_text(
        ['Wacky cake✕', 'Depression cake✕']
    )
    page.get_by_role('button', name='Save changes').click()

    expect(page.get_by_role('heading', name='Invented vegan chocolate cake')).to_be_visible()
    expect(page.get_by_text('Also known as: Wacky cake, Depression cake')).to_be_visible()

    page.goto(f'{server.url}/search?q=wacky')
    card = page.locator('article.result-card')
    expect(card).to_have_count(1)
    expect(card.get_by_role('heading')).to_have_text('Invented vegan chocolate cake')
    expect(card.get_by_text('Also known as Wacky cake')).to_be_visible()
