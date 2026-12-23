"""Shop with a list for two recipes (#380): what to buy, ticks kept across a reload, aisles, and what is at home.

The recipes are made through the API (making them is not the flow under test); the list is driven as a cook uses it, on
a phone. Expected amounts, by hand:

- Olive oil orange cake: butter 100 g, 1½ lemons, flour 200 g, water 120 ml. Fudgy brownies: butter 70 g, salt a pinch.
- Both once: butter 170 g; 1½ lemons, so 2 to buy; flour 200 g; water and salt are staples, so at home: 3 left to buy.
- The brownies twice: butter 100 + 2 x 70 = 240 g, more than the 170 g ticked. The flour and lemons do not change.
"""

import re

import pytest
from playwright.sync_api import Page, expect


def made(response):
    assert response.status_code in (200, 201), response.text
    return response.json()['id']


@pytest.fixture
def recipes(server):
    """The two recipes' ids, their butter, flour and lemon invented, their water and salt the seeded ones."""
    api = server.api

    def ingredient(name, category):
        category_id = made(api.post('/api/ingredient-categories', json={'name': category}))
        return made(api.post('/api/ingredients', json={'name': name, 'category_id': category_id}))

    def seeded(name):
        return made(api.get('/api/ingredients/lookup', params={'name': name}))

    butter, flour = ingredient('Test butter', 'Test dairy'), ingredient('Test flour', 'Test baking')
    lemon = ingredient('Test lemon', 'Test fruit')
    cake = [(butter, '100', 'g'), (lemon, '1½', None), (flour, '200', 'g'), (seeded('Water'), '120', 'ml')]
    brownies = [(butter, '70', 'g'), (seeded('Salt'), 'a pinch', None)]
    return [
        made(
            api.post(
                '/api/recipes',
                json={
                    'title': title,
                    'lines': [{'ingredient_id': i, 'quantity_text': text, 'unit': unit} for i, text, unit in lines],
                },
            )
        )
        for title, lines in [('Olive oil orange cake', cake), ('Fudgy brownies', brownies)]
    ]


def test_ticking_a_list_across_a_reload_aisles_and_a_scale_change(page: Page, server, recipes):
    def tick(name):
        return page.get_by_role('checkbox', name=re.compile(f'^{name}'))

    def row(name):
        return page.locator('.shopping-row label', has_text=name)

    left = page.get_by_text(re.compile('left to buy'))
    for recipe in recipes:
        page.goto(f'{server.url}/recipes/{recipe}')
        page.get_by_role('link', name='Add to shopping list').click()
        expect(left).to_be_visible()  # on the list, and remembered
    expect(left).to_have_text('For 2 recipes · 3 left to buy')
    expect(row('Test lemon').locator('.amount')).to_have_text('2')
    expect(row('Test lemon')).to_contain_text('needs 1½')
    expect(row('Test butter')).to_contain_text('170 g')
    page.get_by_role('button', name='For 2 recipes: Test butter').click()
    details = page.locator('.row-details:visible li')
    expect(details).to_have_text(['Olive oil orange cake: 100 g', 'Fudgy brownies: 70 g'])
    # Water and salt start at home, by name, folded.
    home = page.get_by_role('region', name='Probably at home')
    expect(home.locator('p')).to_have_text('Salt, Water')

    row('Test butter').get_by_text('170 g').click()  # the whole row is the label
    tick('Test lemon').click()
    expect(left).to_have_text('For 2 recipes · 1 left to buy')
    # A thumb's reach: rows of 48 px or more, boxes of 22 or more, nothing sideways.
    assert row('Test flour').bounding_box()['height'] >= 48
    assert tick('Test flour').bounding_box()['width'] >= 22
    assert page.evaluate('document.documentElement.scrollWidth') == 390

    page.reload()
    basket = page.get_by_role('region', name='In the basket')
    expect(basket.get_by_role('checkbox', checked=True)).to_have_count(2)
    expect(left).to_have_text('For 2 recipes · 1 left to buy')

    page.get_by_role('radio', name='By aisle').click()
    expect(page.get_by_role('button', name='Test dairy')).to_contain_text('0 left')
    expect(page.get_by_role('button', name='Test baking')).to_contain_text('1 left')
    expect(tick('Test butter')).to_be_checked()  # in its aisle still
    page.get_by_role('button', name='For 1 recipe: Test flour').click()
    page.get_by_role('button', name='I have this at home').click()
    expect(left).to_have_text('For 2 recipes · 0 left to buy')
    expect(home.locator('p')).to_have_text('Salt, Test flour, Water')

    page.get_by_text('Recipes, scales and units').click()
    page.get_by_text('Scale: 1×').nth(1).click()
    page.locator('.chosen-recipe').nth(1).get_by_role('button', name='2×').click()
    expect(row('Test butter')).to_contain_text('240 g')
    expect(row('Test butter')).to_contain_text('more needed')
    expect(tick('Test butter')).not_to_be_checked()
    expect(tick('Test lemon')).to_be_checked()
    expect(left).to_have_text('For 2 recipes · 1 left to buy')

    # The aisles, the ticks and what is at home are all as they were left, on the next visit too.
    page.goto(f'{server.url}/')
    page.get_by_role('link', name='Shopping').click()
    expect(page.get_by_role('radio', name='By aisle')).to_be_checked()
    expect(tick('Test lemon')).to_be_checked()
    expect(home.locator('p')).to_have_text('Salt, Test flour, Water')
    assert page.evaluate('document.documentElement.scrollWidth') == 390
