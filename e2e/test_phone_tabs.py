"""On a phone, the main places are a tab bar at the bottom, and the backup notice can be put off for a week (#382).

The page fixture is a phone, 390 x 844. Backups are not set up on a test server, so the notice says so. The recipe
is made through the API (making it is not the flow under test); the rest is driven as a cook uses the app.
"""

from datetime import UTC, datetime, timedelta

from playwright.sync_api import Page, expect

PHONE_HEIGHT = 844
START = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def box(locator):
    found = locator.bounding_box()
    assert found is not None
    return found


def test_moving_between_places_with_the_tab_bar_and_putting_off_the_backup_notice(page: Page, server):
    ingredients = {item['name']: item['id'] for item in server.api.get('/api/ingredients').json()}
    lines = [
        {'ingredient_id': ingredients[name], 'quantity_text': '100 g', 'unit': 'g'}
        for name in ('Granulated sugar', 'Lemon juice', 'Cake flour', 'Water')
    ]
    response = server.api.post('/api/recipes', json={'title': 'Invented lemon squares', 'lines': lines})
    assert response.status_code == 201, response.text
    recipe = response.json()['id']

    page.clock.install(time=START)
    page.goto(server.url)
    heading = page.get_by_role('heading', level=1)
    expect(heading).to_have_text('Recipes')

    # One row of header: the name and Settings, each a full-size target.
    header = page.locator('.app-header')
    assert box(header)['height'] < 64
    for name in ('Recipeasy', 'Settings'):
        assert box(page.get_by_role('link', name=name, exact=True))['height'] >= 44

    # The places in a bar along the bottom of the screen, the current one marked.
    tabs = page.get_by_role('navigation', name='Main')
    bar = box(tabs)
    assert bar['y'] + bar['height'] == PHONE_HEIGHT
    names = ['Recipes', 'Search', 'Import', 'Shopping']
    expect(tabs.get_by_role('link')).to_have_text(names)
    expect(tabs.get_by_role('link', name='Recipes')).to_have_attribute('aria-current', 'page')

    places = [
        ('Search', 'Search'),
        ('Import', 'Import a recipe'),
        ('Shopping', 'Shopping list'),
        ('Recipes', 'Recipes'),
    ]
    for tab, title in places:
        tabs.get_by_role('link', name=tab).click()
        expect(heading).to_have_text(title)
        expect(tabs.get_by_role('link', name=tab)).to_have_attribute('aria-current', 'page')
        for other in set(names) - {tab}:
            expect(tabs.get_by_role('link', name=other)).not_to_have_attribute('aria-current', 'page')
        # The notice is on the Recipes page only (and Settings), not on every page.
        notice = page.get_by_role('complementary', name='Backups')
        if tab == 'Recipes':
            expect(notice).to_be_visible()
        else:
            expect(notice).to_have_count(0)

    # In a phone's fewer words, then put off for a week: gone, and still gone after a reload and on Settings.
    notice = page.get_by_role('complementary', name='Backups')
    expect(notice).to_contain_text('Your recipes are not being backed up. Set up')
    expect(notice.get_by_text('Backups are not set up.')).to_be_hidden()
    notice.get_by_role('button', name='Hide for a week').click()
    expect(notice).to_have_count(0)
    expect(heading).to_be_focused()
    page.reload()
    expect(heading).to_have_text('Recipes')
    expect(notice).to_have_count(0)
    page.get_by_role('link', name='Settings', exact=True).click()
    expect(heading).to_have_text('Settings')
    expect(notice).to_have_count(0)

    # Six days on it is still put off; seven days on it is back.
    page.clock.set_system_time(START + timedelta(days=6))
    page.goto(server.url)
    expect(heading).to_have_text('Recipes')
    expect(notice).to_have_count(0)
    page.clock.set_system_time(START + timedelta(days=7, minutes=1))
    page.goto(server.url)
    expect(notice).to_be_visible()

    # A form's Save bar sits above the tab bar, and the end of a page scrolls clear of it.
    page.goto(f'{server.url}/recipes/{recipe}/edit')
    save = page.locator('.form-actions')
    expect(save).to_be_visible()
    top_of_bar = box(tabs)['y']
    assert box(save)['y'] + box(save)['height'] <= top_of_bar + 0.5
    page.mouse.wheel(0, 20_000)
    page.wait_for_function('window.scrollY + innerHeight >= document.documentElement.scrollHeight - 1')
    assert box(save)['y'] + box(save)['height'] <= top_of_bar + 0.5

    # Typed in and saved from that bar: the tab bar is not in the way.
    page.get_by_label('Title').fill('Invented lemon bars')
    save.get_by_role('button', name='Save changes').click()
    expect(heading).to_have_text('Invented lemon bars')

    # The shopping list's last line scrolls clear of the bar.
    page.goto(f'{server.url}/shopping-list?r={recipe}')
    expect(heading).to_have_text('Shopping list')
    page.mouse.wheel(0, 20_000)
    page.wait_for_function('window.scrollY + innerHeight >= document.documentElement.scrollHeight - 1')
    last = page.locator('main p').last
    assert box(last)['y'] + box(last)['height'] <= box(tabs)['y']
    assert page.evaluate('document.documentElement.scrollWidth') == 390

    # On paper there is no tab bar: the header's links stay in their row.
    page.emulate_media(media='print')
    assert page.locator('.app-nav').evaluate('nav => getComputedStyle(nav).position') == 'static'


def long_recipe(api) -> str:
    """An invented recipe of 14 seeded ingredients: its shopping list runs well past one screen."""
    seeded = [item['id'] for item in api.get('/api/ingredients').json()][:14]
    lines = [{'ingredient_id': item, 'quantity_text': '50 g', 'unit': 'g'} for item in seeded]
    response = api.post('/api/recipes', json={'title': 'Invented pantry loaf', 'lines': lines})
    assert response.status_code == 201, response.text
    return response.json()['id']


def test_tabbing_down_a_long_list_keeps_the_focus_above_the_tab_bar(page: Page, server):
    recipe = long_recipe(server.api)
    page.goto(f'{server.url}/shopping-list?r={recipe}')
    expect(page.get_by_role('heading', level=1)).to_have_text('Shopping list')
    top_of_bar = box(page.get_by_role('navigation', name='Main'))['y']
    page.locator('main a').first.focus()
    seen = 0
    # Down the page to its end, where the focus leaves the page.
    while page.evaluate('document.activeElement !== document.body'):
        bottom = page.evaluate('document.activeElement.getBoundingClientRect().bottom')
        assert bottom <= top_of_bar, page.evaluate('document.activeElement.outerHTML')
        page.keyboard.press('Tab')
        seen += 1
        assert seen < 200
    assert seen > 20  # well past the first screen


def test_large_text_on_a_small_phone(page: Page, server):
    """At 320 px with the text at twice its size: nothing off the screen, no labels over each other, and the end of a
    page still scrolls clear of the bar, however tall the bar grows."""
    recipe = long_recipe(server.api)
    page.set_viewport_size({'width': 320, 'height': 640})
    page.add_init_script(
        "document.addEventListener('DOMContentLoaded', () => { document.documentElement.style.fontSize = '200%'; })"
    )
    page.goto(f'{server.url}/shopping-list?r={recipe}')
    expect(page.get_by_role('heading', level=1)).to_have_text('Shopping list')
    settings = box(page.get_by_role('link', name='Settings', exact=True))
    assert settings['x'] + settings['width'] <= 320
    # The header and the bar fit the screen (the list's own controls are another matter).
    for frame in ('.app-header', '.app-nav'):
        assert page.locator(frame).evaluate('e => e.scrollWidth <= 320 && e.getBoundingClientRect().right <= 320')

    tabs = page.get_by_role('navigation', name='Main').get_by_role('link')
    boxes = [box(tabs.nth(i)) for i in range(tabs.count())]
    for left, right in zip(boxes, boxes[1:], strict=False):
        assert left['x'] + left['width'] <= right['x'] + 0.5
    for i in range(tabs.count()):
        # Each label fits in its tab, broken over lines if it must.
        assert tabs.nth(i).evaluate('a => a.scrollWidth <= a.clientWidth && a.scrollHeight <= a.clientHeight')

    page.mouse.wheel(0, 50_000)
    page.wait_for_function('window.scrollY + innerHeight >= document.documentElement.scrollHeight - 1')
    last = page.locator('main p').last
    assert box(last)['y'] + box(last)['height'] <= box(page.get_by_role('navigation', name='Main'))['y']
