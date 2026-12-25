"""Put recipes on the shopping list from their own pages (#390), staying there, and open the list from the header.

The recipes are made through the API (making them is not the flow under test). Expected amounts, by hand: the scones
need 200 g of flour and are added at 2x, 400 g; the crackers need 150 g and are added as they are; the buns need 90 g
and are added and undone. So the list is the scones and the crackers: 400 + 150 = 550 g.
"""

import pytest
from playwright.sync_api import Page, expect

from recipe_page import add_to_list, open_list, set_scale


@pytest.fixture
def recipes(server) -> list[str]:
    """The paths of the scones', the crackers' and the buns' pages."""
    flour = server.api.post('/api/ingredients', json={'name': 'Test flour'}).json()['id']
    paths = []
    for title, grams in [('Invented scones', 200), ('Invented crackers', 150), ('Invented buns', 90)]:
        line = {'ingredient_id': flour, 'quantity_text': str(grams), 'unit': 'g'}
        response = server.api.post('/api/recipes', json={'title': title, 'lines': [line]})
        assert response.status_code == 201, response.text
        paths.append(f'/recipes/{response.json()["id"]}')
    return paths


def shopping(page: Page):
    """The header's link to the list."""
    return page.get_by_role('navigation', name='Main').get_by_role('link', name='Shopping')


def test_two_recipes_are_added_and_a_third_undone_without_leaving_their_pages(page: Page, server, recipes):
    scones, crackers, buns = recipes
    page.goto(server.url + scones)
    expect(shopping(page)).to_have_accessible_name('Shopping')
    set_scale(page, '2×')
    expect(page.locator('li.line .amount')).to_have_text('400 g')
    button = page.get_by_role('button', name='Add to list')
    before = button.bounding_box()
    button.dblclick()  # a double tap adds one
    expect(page.get_by_role('status').filter(has_text='shopping list')).to_have_text(
        'Added to the shopping list, scaled 2×.'
    )
    assert page.get_by_role('button', name='Added', exact=True).bounding_box() == before  # nothing moved under it
    expect(page).to_have_url(f'{server.url}{scones}?factor=2')
    expect(shopping(page)).to_have_accessible_name('Shopping, 1 recipe on the list')

    for path, count in [(crackers, 2), (buns, 3)]:
        page.goto(server.url + path)
        add_to_list(page)
        expect(page).to_have_url(server.url + path)
        expect(shopping(page)).to_have_accessible_name(f'Shopping, {count} recipes on the list')
    page.get_by_role('button', name='Undo').click()
    expect(page.get_by_text('Taken off the shopping list again.')).to_be_visible()
    expect(page.get_by_role('button', name='Add to list')).to_be_focused()
    expect(shopping(page)).to_have_accessible_name('Shopping, 2 recipes on the list')

    open_list(page)
    expect(page.get_by_text('For 2 recipes · 1 left to buy')).to_be_visible()
    expect(page.locator('.shopping-row label', has_text='Test flour')).to_contain_text('550 g')
    page.get_by_role('button', name='For 2 recipes: Test flour').click()
    expect(page.locator('.row-details:visible li')).to_have_text(['Invented scones: 400 g', 'Invented crackers: 150 g'])


def test_back_to_the_list_and_a_list_open_in_another_tab_have_what_was_added_since(page: Page, server, recipes):
    scones, crackers, buns = recipes
    flour = page.locator('.shopping-row label', has_text='Test flour')
    page.goto(server.url + scones)
    add_to_list(page)
    open_list(page)
    expect(flour).to_contain_text('200 g')
    page.get_by_text('Recipes, scales and units').click()
    page.get_by_role('link', name='Invented scones').click()
    set_scale(page, '2×')
    add_to_list(page)
    expect(page.get_by_text('It was on the list already, and both are added up.')).to_be_visible()
    page.go_back()  # the scale took the recipe's place in the history, so this is the list as it was: 200 g
    expect(flour).to_contain_text('600 g')  # 200 + 400

    other = page.context.new_page()
    other.goto(server.url + crackers)
    add_to_list(other)
    expect(flour).to_contain_text('750 g')  # and 150
    expect(shopping(page)).to_have_accessible_name('Shopping, 3 recipes on the list')
    other.close()


def test_the_header_keeps_its_sections_on_one_row_on_a_phone(page: Page, server, recipes):
    """With as many recipes as a list takes. (With Drafts too it fits in a phone's own font, not in every font.)"""
    page.goto(server.url)
    entries = [recipes[0].removeprefix('/recipes/')] * 30
    page.evaluate('entries => localStorage.setItem("recipeasy.shopping", JSON.stringify(entries))', entries)
    page.goto(server.url + recipes[0])
    expect(shopping(page)).to_have_accessible_name('Shopping, 30 recipes on the list')
    links = page.get_by_role('navigation', name='Main').get_by_role('link')
    expect(links).to_have_text(['Recipes', 'Search', 'Import', 'Shopping30'])
    assert len({round(link.bounding_box()['y']) for link in links.all()}) == 1
    assert page.evaluate('document.documentElement.scrollWidth') == 390
