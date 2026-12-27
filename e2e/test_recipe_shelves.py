"""Tag recipes → see them on the Recipes page's shelves → hide shelves → 🎲 never picks from them (#285).

A fresh install has the starter taxonomy, where Ganache sits under Frostings, Fillings and Glazes & syrups, Curds
under Fillings, and Sponge cakes under Cakes. Recipes are saved over the API with those tags, but for the ganache,
tagged in the form from a suggestion (#316); the shelves, the arranging and the lucky draw are driven in the browser.
Hiding and moving, done on the shelves themselves from the toolbar's Arrange (#388), are saved on the server, so they
hold after a reload; the toolbar's Filter narrows the shelves from a sheet. A recipe reached only through hidden shelves
is never drawn, while one on a visible shelf too still is.
"""

import re

from playwright.sync_api import Page, expect

SPONGE = 'Invented vanilla sponge'
GANACHE = 'Invented dark ganache'
CURD = 'Invented lemon curd'
CARAMEL = 'Invented caramel sauce'


def make(server, title, *tags):
    body = {'title': title, 'steps': [{'text': 'Mix.'}], 'tags': [{'name': tag, 'kind': 'type'} for tag in tags]}
    response = server.api.post('/api/recipes', json=body)
    assert response.status_code == 201, response.text
    return response.json()['id']


def tag_in_the_form(page: Page, server, recipe_id):
    """Tag a recipe Ganache by typing part of the name and pressing Enter, or a phone's Go."""
    stored = server.api.get('/api/tags').json()
    page.goto(f'{server.url}/recipes/{recipe_id}/edit')
    page.get_by_role('button', name='Add tag').click()
    box = page.get_by_role('textbox', name='Tag 1')
    box.click()
    suggestions = page.get_by_role('list', name='Tags offered for tag 1').get_by_role('button')
    expect(suggestions).to_have_count(len(stored))
    # A plural of its own would be a new tag, made only on request, with the real one still in sight.
    box.fill('ganaches')
    offered = ['Ganache under Fillings, Frostings, Glazes & syrups', 'Create tag “ganaches”']
    expect(suggestions).to_have_text(offered)
    # Left in the box, it is no tag: saving points at the box and stores nothing (#383).
    page.get_by_role('button', name='Save changes').click()
    expect(box).to_be_focused()
    expect(box).to_have_accessible_description('Pick a tag from the list or create it, or remove this one.')
    expect(box).to_have_value('ganaches')
    assert server.api.get('/api/tags').json() == stored
    # Created on request, it is marked new; typed over, it is text again.
    page.get_by_role('button', name='Create tag “ganaches”').click()
    expect(page.get_by_text('New tag')).to_be_visible()
    # Enter never saves the form while tags are suggested: with several to choose from, it does nothing.
    box.fill('butter')
    expect(suggestions).not_to_have_count(2)  # one tag, and Create
    box.press('Enter')
    expect(box).to_have_value('butter')
    box.fill('gan')
    box.press('Enter')
    expect(box).to_have_value('Ganache')
    expect(suggestions).to_have_count(0)
    # Still in the form, nothing saved.
    expect(page.get_by_role('button', name='Save changes')).to_be_enabled()
    assert server.api.get(f'/api/recipes/{recipe_id}').json()['tags'] == []
    page.get_by_role('button', name='Save changes').click()
    page.wait_for_url(f'{server.url}/recipes/{recipe_id}')
    # The stored tag itself, not a new one beside it.
    assert server.api.get('/api/tags').json() == stored


def shelves(page: Page) -> list[tuple[str, list[str]]]:
    """Each shelf on the page, top to bottom: its title and its cards' titles."""
    found = []
    for section in page.locator('section.shelf').all():
        name = section.locator('h2').inner_text().rsplit(' ', 1)[0]  # without its count
        found.append((name, section.locator('.shelf-card-title').all_inner_texts()))
    return found


def test_recipes_land_on_their_shelves_and_the_dice_skip_hidden_ones(page: Page, server):
    # Saved one after another, so each is newer than the last: a shelf shows the newest first.
    sponge = make(server, SPONGE, 'Sponge cakes')
    make(server, CURD, 'Curds')
    ganache = make(server, GANACHE)
    tag_in_the_form(page, server, ganache)
    make(server, CARAMEL, 'Sauces')

    page.goto(f'{server.url}/')
    expect(page.locator('section.shelf')).to_have_count(5)
    # The default order; Ganache on each of its parents' shelves, though no recipe carries those tags.
    assert shelves(page) == [
        ('Cakes', [SPONGE]),
        ('Frostings', [GANACHE]),
        ('Fillings', [GANACHE, CURD]),
        ('Glazes & syrups', [GANACHE]),
        ('Sauces', [CARAMEL]),
    ]

    # Hide Fillings and Sauces. The curd and the caramel are on no other shelf; the ganache still is.
    # A click, not uncheck(): the box follows the stored layout, a render after the click.
    hidden = {tag['id'] for tag in server.api.get('/api/tags').json() if tag['name'] in ('Fillings', 'Sauces')}

    def saves_both(response) -> bool:
        """The save of the layout with both hidden: the last tap's (one made meanwhile is skipped for it)."""
        request = response.request
        return (
            request.method == 'PUT'
            and response.url.endswith('/api/settings/shelves')
            and set(request.post_data_json['hidden']) == hidden
        )

    # Arranged on the shelves themselves (#388), from the toolbar's Arrange; a hidden shelf stays in sight meanwhile.
    page.get_by_role('button', name='Arrange', exact=True).click()
    with page.expect_response(saves_both) as saved:
        for name in ('Fillings', 'Sauces'):
            box = page.get_by_role('checkbox', name=f'Show {name}')
            box.click()
            expect(box).not_to_be_checked()
            expect(page.get_by_role('region', name=re.compile(rf'^{name} \d+ hidden$'))).to_be_visible()
    assert saved.value.ok
    # Moved by keyboard, one place a press, past the empty shelves (Pastries … Meringues) that every top tag has, to
    # the top: the button keeps the focus, so each press moves it on; at the top, the focus goes to its Move down.
    move = page.get_by_role('button', name='Move Frostings up')
    move.focus()
    for press in range(7):
        with page.expect_response(
            lambda r: r.request.method == 'PUT' and r.url.endswith('/api/settings/shelves')
        ) as moved:
            page.keyboard.press('Enter')
        assert moved.value.ok
        if press < 6:
            expect(move).to_be_focused()
    expect(move).to_be_disabled()
    expect(page.get_by_role('button', name='Move Frostings down')).to_be_focused()
    expect(page.locator('section.shelf').first).to_have_accessible_name('Frostings 1')
    page.get_by_role('button', name='Done arranging').click()
    expect(page.locator('section.shelf')).to_have_count(3)
    expect(page.get_by_role('checkbox', name='Show Cakes')).to_have_count(0)
    # Saved on the server, so it holds after a reload, and on any other device.
    assert set(server.api.get('/api/settings/shelves').json()['hidden']) == hidden
    page.reload()
    expect(page.locator('section.shelf')).to_have_count(3)
    assert shelves(page) == [('Frostings', [GANACHE]), ('Cakes', [SPONGE]), ('Glazes & syrups', [GANACHE])]

    # Filter by tag (#388): a sheet from the same toolbar; the chosen tag stays in sight once it is closed.
    page.get_by_role('button', name='Filter', exact=True).click()
    sheet = page.get_by_role('dialog', name='Filter by tag')
    sheet.get_by_role('checkbox', name='Sponge cakes', exact=True).click()
    expect(page.locator('section.shelf')).to_have_count(1)
    sheet.get_by_role('button', name='Done').click()
    expect(sheet).to_have_count(0)
    expect(page.get_by_role('button', name='Filter, 1 tag chosen')).to_be_focused()
    assert shelves(page) == [('Cakes', [SPONGE])]
    page.get_by_role('button', name='Remove Sponge cakes from the filter').click()
    expect(page.locator('section.shelf')).to_have_count(3)

    # The dice draw from the visible shelves only: the sponge and the ganache, never the curd or the caramel.
    page.get_by_role('button', name="I'm feeling lucky").click()
    pick = page.get_by_role('region', name='Lucky pick')
    picked = set()
    for _ in range(12):
        card = pick.locator('.shelf-card')
        expect(card).to_have_count(1)
        title = card.locator('.shelf-card-title').inner_text()
        assert title in (SPONGE, GANACHE), title
        picked.add(card.get_attribute('href'))
        pick.get_by_role('button', name='Try another').click()
    # With two to draw from and the last pick avoided, Try another alternates: both come up.
    assert picked == {f'/recipes/{sponge}', f'/recipes/{ganache}'}

    # A shelf of one recipe has no dice of its own: there is nothing to pick between (#388).
    expect(page.locator('section.shelf .lucky-button')).to_have_count(0)

    # The pick opens its recipe.
    card = pick.locator('.shelf-card')
    title = card.locator('.shelf-card-title').inner_text()
    href = card.get_attribute('href')
    card.click()
    page.wait_for_url(f'{server.url}{href}')
    expect(page.get_by_role('heading', level=1)).to_have_text(title)

    # A shelf's title opens its tag's page, with a sub-shelf per tag under it.
    page.go_back()
    page.get_by_role('link', name='Frostings', exact=True).click()
    expect(page.get_by_role('heading', level=1)).to_have_text('Frostings')
    assert shelves(page) == [('Ganache', [GANACHE])]
