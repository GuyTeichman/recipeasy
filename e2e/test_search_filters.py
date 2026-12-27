"""Add search filters one by one → the results narrow → take one away → reload → open a result (#379); and what
search offers before anything is typed and for a typo (#392).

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
    expect(count).to_have_text('4 results')

    add_filter(page, 'Tagged…', 'invented cakes', 'Invented cakes')  # not the soup
    expect(count).to_have_text('3 results')
    add_filter(page, 'Diet: vegan, gluten free…', 'dairy', 'Dairy free')  # not the butter cake
    expect(count).to_have_text('2 results')
    add_filter(page, 'Without a kind of ingredient…', 'nuts', 'Nuts')  # not the almond torte
    expect(count).to_have_text('1 result')
    expect(results).to_have_text(['Invented olive oil cake'])
    expect(filters).to_have_text(['Can be Dairy free', 'Tagged Invented cakes', 'Without any Nuts'])
    # Cake flour is wheat: gluten, by a recorded fact. Nothing else in it is an allergen, and all of it is recorded.
    expect(page.locator('.result-contains')).to_have_text('Contains: gluten')
    expect(page.get_by_text('Best case, with suitable products')).to_be_visible()

    # No result at all: what the filter means is still said.
    box = page.get_by_role('searchbox', name='Search recipes')
    box.fill('invented zzz')
    expect(page.get_by_text('No recipe matches.')).to_be_visible()
    expect(page.get_by_text('Best case, with suitable products')).to_be_visible()
    box.fill('invented')
    expect(count).to_have_text('1 result')

    page.get_by_role('button', name='Remove filter: Can be Dairy free').click()
    expect(count).to_have_text('2 results')
    expect(page.get_by_role('button', name='Remove filter: Tagged Invented cakes')).to_be_focused()
    assert sorted(results.all_inner_texts()) == ['Invented butter cake', 'Invented olive oil cake']

    page.reload()
    expect(filters).to_have_text(['Tagged Invented cakes', 'Without any Nuts'])
    expect(count).to_have_text('2 results')
    expect(page.get_by_role('searchbox', name='Search recipes')).to_have_value('invented')

    page.get_by_role('link', name='Invented butter cake').click()
    page.wait_for_url(re.compile(r'/recipes/[0-9a-f-]{36}(\?.*)?$'))
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented butter cake')
    # And back to the same search.
    page.go_back()
    expect(filters).to_have_text(['Tagged Invented cakes', 'Without any Nuts'])


def test_a_variant_that_needs_review_does_not_read_as_clean(page: Page, server):
    """Its tags are hidden, so its card says so; the soup beside it, known to contain no allergen, has no line."""
    library(server.api)
    recipes = {recipe['title']: recipe['id'] for recipe in server.api.get('/api/recipes').json()}
    path = f'/api/recipes/{recipes["Invented butter cake"]}'
    base = server.api.get(path).json()
    [_, butter, _] = base['lines']
    operations = [{'op': 'remove_line', 'line_id': butter['id']}]
    response = server.api.post(f'{path}/variants', json={'name': 'Invented lean cake', 'operations': operations})
    assert response.status_code == 201, response.text
    # The cook then takes the butter out of the recipe itself, so the variant's patch no longer fits.
    page.goto(f'{server.url}/recipes/{base["id"]}/edit')
    page.get_by_role('button', name='More for line 2').click()
    page.get_by_role('button', name='Remove line 2').click()
    page.get_by_role('button', name='Save changes').click()
    page.wait_for_url(re.compile(r'/recipes/[0-9a-f-]{36}(\?.*)?$'))

    page.goto(f'{server.url}/search?q=invented')
    # Four recipes and one variant.
    expect(page.locator('.search-count')).to_have_text('5 results')

    def contains(name: str):
        card = page.get_by_role('article').filter(has=page.get_by_role('heading', name=name, exact=True))
        expect(card).to_have_count(1)
        return card.locator('.result-contains')

    # The base is now flour and lemon juice, all recorded: once its line is here, the tags have loaded.
    expect(contains('Invented butter cake')).to_have_text('Contains: gluten')
    expect(contains('Invented lean cake')).to_have_text('Contains: not known')
    expect(contains('Invented lemon soup')).to_have_count(0)


def test_grouped_search_shows_the_matching_variant_then_the_others_on_request(page: Page, server):
    """A loaf with three variants, one named for poppy seeds: the search finds only that one (#341)."""
    library(server.api)
    recipes = {recipe['title']: recipe['id'] for recipe in server.api.get('/api/recipes').json()}
    loaf = recipes['Invented butter cake']
    for name in ['Invented poppy seed', 'Two small loaves', 'Dairy-free with oil']:
        response = server.api.post(f'/api/recipes/{loaf}/variants', json={'name': name, 'operations': []})
        assert response.status_code == 201, response.text

    page.goto(f'{server.url}/search?q=poppy')
    # Ungrouped, as before: the one variant, counted as one result.
    expect(page.locator('.search-count')).to_have_text('1 result')
    expect(page.get_by_role('button', name=re.compile('more variant'))).to_have_count(0)

    group = page.get_by_role('checkbox', name='Group variants under their recipe')
    group.click()  # checked once the address says so, so not check(), which looks at once
    expect(group).to_be_checked()
    expect(page.locator('.search-count')).to_have_text('1 recipe')
    expect(page.get_by_text('(the recipe itself doesn’t match)')).to_be_visible()
    matches = page.get_by_role('list', name='Matching variants of Invented butter cake')
    expect(matches.get_by_role('heading')).to_have_text(['Invented poppy seed'])
    # Three variants, one matched: two more, which open from the keyboard.
    more = page.get_by_role('button', name='Invented butter cake: 2 more variants that don’t match')
    more.focus()
    page.keyboard.press('Enter')
    others = page.get_by_role('list', name='Other variants of Invented butter cake')
    # By name, as the variant list orders them.
    expect(others.get_by_role('link')).to_have_text(['Dairy-free with oil', 'Two small loaves'])
    expect(page.get_by_role('button', name='Invented butter cake: Hide the other variants')).to_be_focused()

    others.get_by_role('link', name='Two small loaves').click()
    page.wait_for_url(re.compile(r'/recipes/[0-9a-f-]{36}/variants/[0-9a-f-]{36}(\?.*)?$'))
    expect(page.get_by_role('heading', level=1)).to_have_text('Two small loaves')


def test_an_empty_search_shows_recent_recipes_and_a_typo_is_offered_the_library_words(page: Page, server):
    """Open a recipe → search shows it as recently opened, beside what changed last → a typo finds nothing, and the
    words offered find the recipe (#392)."""
    library(server.api)
    recipes = {recipe['title']: recipe['id'] for recipe in server.api.get('/api/recipes').json()}
    page.goto(f'{server.url}/recipes/{recipes["Invented almond torte"]}')
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented almond torte')

    page.goto(f'{server.url}/search')
    opened = page.get_by_role('region', name='Recently opened')
    expect(opened.get_by_role('link')).to_have_text(['Invented almond torte'])
    changed = page.get_by_role('region', name='Recently changed').get_by_role('link')
    expect(changed).to_have_count(4)
    assert sorted(changed.all_inner_texts()) == sorted(LIBRARY)
    expect(page.locator('.search-count')).to_have_count(0)  # nothing searched yet

    page.get_by_role('searchbox', name='Search recipes').fill('invented almnd')
    expect(page.get_by_text('No recipe matches.')).to_be_visible()
    offer = page.get_by_role('button', name='invented almond', exact=True)
    expect(page.locator('.did-you-mean')).to_have_text('Did you mean invented almond?')
    offer.click()
    expect(page.get_by_role('searchbox', name='Search recipes')).to_have_value('invented almond')
    expect(page.locator('.search-count')).to_have_text('1 result')
    expect(page.locator('.result-title')).to_have_text(['Invented almond torte'])
    opened_link = page.get_by_role('link', name='Invented almond torte')
    opened_link.click()
    page.wait_for_url(re.compile(r'/recipes/[0-9a-f-]{36}(\?.*)?$'))
