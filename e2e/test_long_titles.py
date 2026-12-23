"""Very long recipe and variant names stay inside the screen: the phone's shopping list and the shelves' cards.

A native select is as wide as its longest option, which made the shopping list scroll sideways; a shelf's cards all
stretched to its longest title.
"""

from playwright.sync_api import Page, expect

LONG = (
    'Invented three-layer caramelised hazelnut and burnt-honey celebration gateau with smoked salt praline '
    'and orange-blossom cream'
)
VARIANT = 'Smaller, with even more invented smoked salt praline crumble scattered on top'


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
    page.get_by_role('link', name='Add to shopping list').click()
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
