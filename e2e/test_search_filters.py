"""Add search filters one by one → the results narrow → take one away → reload → open a result (#379).

The library is set up through the API, of ingredients from the seeded catalogue, whose recorded facts the diet filter
reads. What each filter leaves is worked out by hand from the lines below.
"""

import re

from playwright.sync_api import Page, expect

# title: tag, ingredients. Butter is dairy, almond flour is filed under Nuts and is the only tree nut here.
LIBRARY = {
    'Invented olive oil cake': ('Invented cakes', ['Cake flour', 'Olive oil', 'Lemon juice']),
    'Invented butter cake': ('Invented cakes', ['Cake flour', 'Butter', 'Lemon juice']),
    'Invented almond torte': ('Invented cakes', ['Almond flour', 'Olive oil', 'Lemon juice']),
    'Invented lemon soup': ('Invented soups', ['Lemon juice', 'Olive oil']),
}


def library(api) -> None:
    ingredients = {item['name']: item['id'] for item in api.get('/api/ingredients').json()}
    for title, (tag, names) in LIBRARY.items():
        lines = [{'ingredient_id': ingredients[name], 'quantity_text': '100 g', 'unit': 'g'} for name in names]
        body = {'title': title, 'tags': [{'name': tag, 'kind': 'type'}], 'lines': lines}
        response = api.post('/api/recipes', json=body)
        assert response.status_code == 201, response.text


def add_filter(page: Page, kind: str, typed: str, option: str) -> None:
    page.get_by_role('button', name='Add a filter').click()
    page.get_by_role('menuitem', name=kind, exact=True).click()
    # Typed at once, with no click: choosing the kind puts focus in the box.
    expect(page.get_by_role('combobox')).to_be_focused()
    page.keyboard.type(typed)
    expect(page.get_by_role('option', name=option, exact=True)).to_be_visible()
    page.keyboard.press('Enter')


def test_filters_added_one_by_one_narrow_the_results_and_outlive_a_reload(page: Page, server):
    library(server.api)
    page.goto(f'{server.url}/search?q=invented')
    results = page.locator('.result-title')
    filters = page.get_by_role('list', name='Filters').locator('.filter-text')
    count = page.locator('.search-count')
    expect(count).to_have_text('4 recipes')

    add_filter(page, 'Tagged…', 'invented cakes', 'Invented cakes')  # not the soup
    expect(count).to_have_text('3 recipes')
    add_filter(page, 'Diet: vegan, gluten free…', 'dairy', 'Dairy free')  # not the butter cake
    expect(count).to_have_text('2 recipes')
    add_filter(page, 'Without a kind of ingredient…', 'nuts', 'Nuts')  # not the almond torte
    expect(count).to_have_text('1 recipe')
    expect(results).to_have_text(['Invented olive oil cake'])
    expect(filters).to_have_text(['Is Dairy free', 'Tagged Invented cakes', 'Without any Nuts'])
    # Cake flour is wheat: gluten, by a recorded fact. Nothing else in it is an allergen, and all of it is recorded.
    expect(page.locator('.result-contains')).to_have_text('Contains: gluten')
    expect(page.get_by_text('Best case, with suitable products')).to_be_visible()

    page.get_by_role('button', name='Remove filter: Is Dairy free').click()
    expect(count).to_have_text('2 recipes')
    expect(page.get_by_role('button', name='Remove filter: Tagged Invented cakes')).to_be_focused()
    assert sorted(results.all_inner_texts()) == ['Invented butter cake', 'Invented olive oil cake']

    page.reload()
    expect(filters).to_have_text(['Tagged Invented cakes', 'Without any Nuts'])
    expect(count).to_have_text('2 recipes')
    expect(page.get_by_role('searchbox', name='Search recipes')).to_have_value('invented')

    page.get_by_role('link', name='Invented butter cake').click()
    page.wait_for_url(re.compile(r'/recipes/[0-9a-f-]{36}(\?.*)?$'))
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented butter cake')
    # And back to the same search.
    page.go_back()
    expect(filters).to_have_text(['Tagged Invented cakes', 'Without any Nuts'])
