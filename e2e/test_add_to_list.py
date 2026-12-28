"""Put recipes on my shopping list from their own pages (#390), staying there, and open it from the header; and a
list from a link, kept apart from mine until it is added to mine or made mine (#472).

The recipes are made through the API (making them is not the flow under test). Expected amounts, by hand: the scones
need 200 g of flour and are added at 2x, 400 g; the crackers need 150 g and are added as they are; the buns need 90 g
and are added and undone. So the list is the scones and the crackers: 400 + 150 = 550 g.
"""

import re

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
    expect(page.get_by_role('status').filter(has_text='your list')).to_have_text(
        'Added to your list, scaled 2×, which now has 1 recipe.'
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
    expect(page.get_by_text('Taken off your list again.')).to_be_visible()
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


def id_of(path: str) -> str:
    return path.removeprefix('/recipes/')


@pytest.mark.parametrize('how', ['by the header and Back twice', 'with a reload before Back'])
def test_an_older_address_in_the_history_never_beats_the_list_as_it_is(page: Page, server, recipes, how):
    """The scones on the list, then added again at 2x from their page: 200 + 400 = 600 g, by any way back."""
    flour = page.locator('.shopping-row label', has_text='Test flour')
    page.goto(server.url + recipes[0])
    add_to_list(page)
    open_list(page)
    expect(flour).to_contain_text('200 g')
    page.get_by_text('Recipes, scales and units').click()
    page.get_by_role('link', name='Invented scones').click()
    set_scale(page, '2×')
    add_to_list(page)
    if how.startswith('with'):
        page.reload()
        expect(shopping(page)).to_have_accessible_name('Shopping, 2 recipes on the list')
    else:
        open_list(page)
        expect(flour).to_contain_text('600 g')
        page.go_back()
        expect(page.get_by_role('heading', name='Invented scones')).to_be_visible()
    page.go_back()
    expect(flour).to_contain_text('600 g')
    expect(shopping(page)).to_have_accessible_name('Shopping, 2 recipes on the list')
    page.reload()
    expect(flour).to_contain_text('600 g')
    page.go_back()  # one step, to the page before the list
    expect(page.get_by_role('heading', name='Invented scones')).to_be_visible()


def test_a_tab_reloaded_at_its_old_address_shows_what_was_added_meanwhile(page: Page, server, recipes):
    """As a phone does with a tab it dropped: here the tab is on another site while the crackers are added."""
    scones, crackers, _ = recipes
    flour = page.locator('.shopping-row label', has_text='Test flour')
    page.goto(server.url + scones)
    add_to_list(page)
    open_list(page)
    expect(flour).to_contain_text('200 g')
    page.goto('about:blank')
    other = page.context.new_page()
    other.goto(server.url + crackers)
    add_to_list(other)
    page.go_back()
    expect(flour).to_contain_text('350 g')  # 200 + 150
    expect(shopping(other)).to_have_accessible_name('Shopping, 2 recipes on the list')


def test_a_list_from_a_link_is_kept_apart_until_it_is_added_to_mine_or_made_mine(page: Page, server, recipes):
    """My list is the scones (200 g of flour); the link's, opened in a second tab, the crackers and the buns (150 + 90 =
    240 g). Added to mine: 200 + 240 = 440 g, and undone, 200 g again. Made mine: 240 g. Then, with a link to the scones
    open in the second tab, the scones are added from their page in the first: 240 + 200 = 440 g on my list."""
    scones, crackers, buns = recipes
    page.goto(server.url + scones)
    add_to_list(page)
    link = f'{server.url}/shopping-list?r={id_of(crackers)}&r={id_of(buns)}'
    other = page.context.new_page()
    other.goto(link)
    banner = other.get_by_role('region', name='A list from a link')
    flour = other.locator('.shopping-row label', has_text='Test flour')
    tick = other.get_by_role('checkbox', name=re.compile('^Test flour'))
    expect(flour).to_contain_text('240 g')
    expect(banner).to_contain_text('This is a list from a link. Your own list (1 recipe) is kept as it is.')
    expect(tick).to_be_disabled()
    expect(other.get_by_text('Make it your list to tick things off.')).to_be_visible()
    expect(shopping(other)).to_have_accessible_name('Shopping, 1 recipe on the list')
    banner.get_by_role('link', name='Open my list').click()
    expect(flour).to_contain_text('200 g')
    expect(banner).not_to_be_visible()
    other.go_back()  # the link's list again, still not mine
    expect(banner).to_be_visible()
    expect(flour).to_contain_text('240 g')

    banner.get_by_role('button', name='Add to my list').click()
    expect(other.get_by_text('Added 2 recipes. Your list has 3.')).to_be_visible()
    expect(other.get_by_role('button', name='Undo')).to_be_focused()
    expect(flour).to_contain_text('440 g')
    expect(banner).not_to_be_visible()
    expect(shopping(page)).to_have_accessible_name('Shopping, 3 recipes on the list')  # the first tab has heard of it
    other.get_by_role('button', name='Undo').click()
    expect(banner).to_be_visible()
    expect(other).to_have_url(link)
    expect(flour).to_contain_text('240 g')
    expect(shopping(page)).to_have_accessible_name('Shopping, 1 recipe on the list')

    banner.get_by_role('button', name='Make it my list').click()
    expect(other.get_by_text('This is your list now.')).to_be_visible()
    expect(other.get_by_role('button', name='Undo')).to_be_focused()
    expect(banner).not_to_be_visible()
    expect(shopping(other)).to_have_accessible_name('Shopping, 2 recipes on the list')
    tick.click()
    expect(tick).to_be_checked()
    other.reload()
    expect(tick).to_be_checked()
    expect(flour).to_contain_text('240 g')

    # A link's list open in one tab, "Add to list" in the other: it goes to my list, and says so.
    other.goto(f'{server.url}/shopping-list?r={id_of(scones)}')
    expect(banner).to_contain_text('Your own list (2 recipes)')
    page.goto(server.url + scones)
    add_to_list(page)
    expect(page.get_by_role('status').filter(has_text='your list')).to_have_text(
        'Added to your list, which now has 3 recipes.'
    )
    expect(banner).to_contain_text('Your own list (3 recipes)')
    expect(flour).to_contain_text('200 g')  # the link's list as it was
    page.get_by_role('link', name='Open your list').click()
    expect(page.locator('.shopping-row label', has_text='Test flour')).to_contain_text('440 g')
    expect(page.get_by_role('region', name='A list from a link')).to_have_count(0)


def test_a_second_recipe_removed_straight_after_the_first_stays_off(page: Page, server, recipes):
    """The page remembers a removal, and marks its history entry with it, just after showing it; a second Remove
    pressed in between used to be undone by that, its recipe back on the list. The keyboard is on the next Remove as
    soon as the first is shown (#530), so a quick second press lands there; here it lands at once, every time."""
    scones, crackers, buns = recipes
    for path in recipes:
        page.goto(server.url + path)
        add_to_list(page)
    open_list(page)
    page.get_by_text('Recipes, scales and units').click()
    rows = page.locator('.chosen-recipe')
    expect(rows).to_have_count(3)
    page.get_by_role('button', name='Remove Invented scones').focus()
    # Press the next Remove the moment the keyboard is put on it: before anything else the page has to do.
    page.evaluate("""() => document.addEventListener('focusin', ({ target }) => {
        if (target.matches('.chosen-remove')) queueMicrotask(() => target.click());
    }, { once: true })""")
    page.keyboard.press('Enter')
    expect(rows).to_have_count(1)
    expect(rows.get_by_role('link')).to_have_text('Invented buns')
    page.wait_for_load_state('networkidle')
    expect(page).to_have_url(f'{server.url}/shopping-list?r={buns.removeprefix("/recipes/")}')
    expect(shopping(page)).to_have_accessible_name('Shopping, 1 recipe on the list')
    page.reload()
    page.get_by_text('Recipes, scales and units').click()
    expect(rows).to_have_count(1)
    expect(rows.get_by_role('link')).to_have_text('Invented buns')


@pytest.mark.parametrize('width', [390, 375, 360])
def test_the_header_keeps_its_sections_on_one_row_on_a_phone(page: Page, server, recipes, width):
    """With as many recipes as a list takes. (With Drafts too it fits in a phone's own font, not in every font.)"""
    page.set_viewport_size({'width': width, 'height': 800})
    page.goto(server.url)
    entries = [recipes[0].removeprefix('/recipes/')] * 30
    page.evaluate('entries => localStorage.setItem("recipeasy.shopping", JSON.stringify(entries))', entries)
    page.goto(server.url + recipes[0])
    expect(shopping(page)).to_have_accessible_name('Shopping, 30 recipes on the list')
    links = page.get_by_role('navigation', name='Main').get_by_role('link')
    expect(links).to_have_text(['Recipes', 'Search', 'Import', 'Shopping30'])
    assert len({round(link.bounding_box()['y']) for link in links.all()}) == 1
    assert page.evaluate('document.documentElement.scrollWidth') == width
