"""Change the kitniyot setting, here or on another device → recipe pages, search and its filter follow (#339, #477).

The recipes are made through the API of ingredients from the seeded catalogue, whose recorded facts give, by hand:
white rice is kitniyot and nothing else that matters at Passover; cake flour is wheat, so chametz; sugar and lemon
juice are neither. An invented millet has every fact recorded as no but kitniyot, which is not recorded: with
kitniyot excluded its porridge's Kosher for Passover is unknown, so the filter leaves it out; allowed, it is yes.
"""

from playwright.sync_api import Page, expect
from recipeasy.domain.derived_tags import FLAG_KEYS

LIBRARY = {
    'Invented rice sweet': ['White rice', 'Granulated sugar'],
    'Invented plain biscuit': ['Cake flour', 'Granulated sugar'],
    'Invented lemon syrup': ['Lemon juice', 'Granulated sugar'],
    'Invented millet porridge': ['Invented millet', 'Granulated sugar'],
}


def library(api) -> None:
    millet = {'name': 'Invented millet', 'flags': {key: False for key in FLAG_KEYS if key != 'kitniyot'}}
    response = api.post('/api/ingredients', json=millet)
    assert response.status_code == 201, response.text
    ingredients = {item['name']: item['id'] for item in api.get('/api/ingredients').json()}
    for title, names in LIBRARY.items():
        lines = [{'ingredient_id': ingredients[name], 'quantity_text': '100 g', 'unit': 'g'} for name in names]
        response = api.post('/api/recipes', json={'title': title, 'lines': lines})
        assert response.status_code == 201, response.text


def test_changing_the_kitniyot_setting_reaches_recipe_pages_and_search(page: Page, server):
    library(server.api)
    results = page.locator('.result-title')
    passover = page.get_by_role('list', name='Diet and allergen tags').get_by_role('listitem')
    passover = passover.filter(has_text='Kosher for Passover')

    def open_passover_search() -> None:
        """Through the app's own links, so what it holds in memory is what must follow."""
        page.get_by_role('link', name='Search', exact=True).click()
        page.get_by_role('searchbox', name='Search recipes').fill('invented')
        page.get_by_role('button', name='Add a filter').click()
        page.get_by_role('menuitem', name='Diet: vegan, gluten free…', exact=True).click()
        page.keyboard.type('passover')
        expect(page.get_by_role('option', name='Kosher for Passover*', exact=True)).to_be_visible()
        page.keyboard.press('Enter')

    def open_recipe(title: str) -> None:
        page.get_by_role('link', name='Recipeasy', exact=True).click()
        page.get_by_role('link', name=title).click()
        expect(page.get_by_role('heading', level=1)).to_have_text(title)
        page.get_by_role('button', name='Details of diet and allergens').click()

    def choose(name: str) -> None:
        page.get_by_role('button', name='Settings', exact=True).click()
        page.get_by_role('menuitem', name='Settings').click()
        heading = page.get_by_role('heading', name='Kitniyot at Passover', level=3)
        section = page.locator('.settings-row').filter(has=heading)
        radio = section.get_by_role('radio', name=name)
        expect(radio).not_to_be_checked()
        radio.click()
        expect(radio).to_be_checked()  # at once, while it saves (#477)
        expect(section.get_by_role('status')).to_be_empty()  # saved, every recipe's tags worked out again
        expect(radio).to_be_enabled()
        expect(section.get_by_role('alert')).to_have_count(0)

    page.goto(server.url)
    page.evaluate('window.notReloaded = true')

    # As installed, kitniyot are excluded: only the syrup can be Kosher for Passover; the porridge is unknown.
    open_passover_search()
    expect(results).to_have_text(['Invented lemon syrup'])
    open_recipe('Invented rice sweet')
    expect(passover).to_contain_text('Kosher for Passover*: no')

    choose('Allow kitniyot')
    open_recipe('Invented rice sweet')
    expect(passover).to_contain_text('Kosher for Passover*: yes')
    # Read now, with Passover reading no kitniyot: this app holds that tag guide from here.
    open_recipe('Invented millet porridge')
    expect(passover).to_contain_text('Kosher for Passover*: yes')
    open_passover_search()
    expect(page.locator('.search-count')).to_have_text('3 results')  # the wheat biscuit is chametz either way
    assert sorted(results.all_inner_texts()) == [
        'Invented lemon syrup',
        'Invented millet porridge',
        'Invented rice sweet',
    ]

    # Another device excludes kitniyot again. Opened in this app, with no reload, the porridge is unknown, and
    # its details name the millet's missing fact: the tag guide is read again, not kept from before (#477).
    response = server.api.put('/api/settings/kitniyot', json={'on': True})
    assert response.status_code == 200, response.text
    open_recipe('Invented millet porridge')
    expect(passover).to_contain_text('Kosher for Passover*: unknown')
    expect(page.locator('.diet-gaps')).to_have_text('Invented millet: kitniyot')
    open_passover_search()
    expect(results).to_have_text(['Invented lemon syrup'])
    open_recipe('Invented rice sweet')
    expect(passover).to_contain_text('Kosher for Passover*: no')

    assert page.evaluate('window.notReloaded') is True
