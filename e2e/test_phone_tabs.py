"""On a phone, the main places are a tab bar at the bottom, and the backup notice can be put off for a week (#382).

The page fixture is a phone, 390 x 844. Backups are not set up on a test server, so the notice says so. The recipe
is made through the API (making it is not the flow under test); the rest is driven as a cook uses the app.
"""

import json
import re
from datetime import UTC, datetime, timedelta

from playwright.sync_api import Page, expect

from import_review import edit_line
from recipe_page import add_to_list, open_list
from test_import_questions import SLUMP, TEXT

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

    # One row of header: the name and the Settings gear (#388), each a full-size target.
    header = page.locator('.app-header')
    assert box(header)['height'] < 64
    assert box(page.get_by_role('link', name='Recipeasy', exact=True))['height'] >= 44
    gear = page.get_by_role('button', name='Settings', exact=True)
    assert box(gear)['height'] >= 44
    # Its menu opens on the screen, under it, each line a full-size target too.
    gear.click()
    menu = page.get_by_role('menu', name='Settings')
    opened = box(menu)
    assert opened['x'] >= 0 and opened['x'] + opened['width'] <= 390
    for item in menu.get_by_role('menuitem').all():
        assert box(item)['height'] >= 44
    page.keyboard.press('Escape')
    expect(menu).to_have_count(0)
    expect(gear).to_be_focused()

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
    page.get_by_role('button', name='Settings', exact=True).click()
    page.get_by_role('menuitem', name='Settings').click()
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
    wait_for_the_whole_list(page)
    page.mouse.wheel(0, 20_000)
    page.wait_for_function('window.scrollY + innerHeight >= document.documentElement.scrollHeight - 1')
    last = page.locator('main p').last
    assert box(last)['y'] + box(last)['height'] <= box(tabs)['y']
    assert page.evaluate('document.documentElement.scrollWidth') == 390

    # On paper there is no tab bar: the header's links stay in their row.
    page.emulate_media(media='print')
    assert page.locator('.app-nav').evaluate('nav => getComputedStyle(nav).position') == 'static'


def wait_for_the_whole_list(page: Page) -> None:
    """Wait until the long shopping list is drawn: on a slow runner the page can still be filling in after its heading
    shows, and a scroll, a measurement or a focus then lands on a page that is about to change."""
    page.wait_for_function(
        "document.querySelectorAll('main a[href], main button:not([disabled]), main input:not([disabled])').length > 20"
    )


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
    # Before focusing: a re-render while the list fills in drops the focus to the body, ending the walk early.
    wait_for_the_whole_list(page)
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


def test_the_keyboard_keeps_its_place_while_the_shopping_list_loads_and_changes(page: Page, server):
    """A cook who tabs before the list has come keeps their place when it comes, again when they choose a variant and
    the list is asked for anew, and when they remove a recipe (#530): the variant's select, and the rows after a
    removed one, used to be drawn anew, and the focus fell to the page."""
    recipe = long_recipe(server.api)
    other = server.api.post('/api/recipes', json={'title': 'Invented oat bars'})
    assert other.status_code == 201, other.text
    variant = server.api.post(f'/api/recipes/{recipe}/variants', json={'name': 'Invented seeded loaf'}).json()['id']
    # Put on my list from their pages: a list from a link would have its banner's buttons first (#472).
    for path in (recipe, other.json()['id']):
        page.goto(f'{server.url}/recipes/{path}')
        add_to_list(page)
    held = []
    # The service worker may send it, so the context's route, not the page's.
    page.context.route('**/api/shopping-list', held.append)
    open_list(page)
    expect(page.get_by_text('Loading shopping list…')).to_be_visible()
    page.get_by_role('link', name='All recipes').focus()
    page.keyboard.press('Tab')
    expect(page.get_by_text('Recipes, scales and units')).to_be_focused()
    page.keyboard.press('Enter')  # the settings open
    select = page.get_by_label('Variant of Invented pantry loaf')
    expect(select).to_be_visible()
    select.focus()
    # The very element: one drawn in its place would be focusable too, but the cook's place would be lost.
    focused = select.element_handle()
    has_the_focus = 'e => e.isConnected && document.activeElement === e'

    held[0].continue_()
    page.context.unroute('**/api/shopping-list')
    wait_for_the_whole_list(page)
    assert page.evaluate(has_the_focus, focused)

    select.select_option(variant)
    page.wait_for_load_state('networkidle')
    expect(page.locator('.chosen-recipe').first.get_by_role('link')).to_contain_text('Invented seeded loaf')
    assert page.evaluate(has_the_focus, focused)
    page.keyboard.press('Tab')  # on from the select, not from the top of the page
    expect(page.get_by_text(re.compile(r'^Scale: ')).first).to_be_focused()

    # Removing the loaf leaves the keyboard on the bars' Remove, in the bars' own row; removing them, on adding one.
    bars = page.locator('.chosen-recipe').nth(1).element_handle()
    page.locator('.chosen-recipe').first.get_by_role('button', name=re.compile(r'^Remove ')).focus()
    page.keyboard.press('Enter')
    expect(page.locator('.chosen-recipe')).to_have_count(1)
    assert page.evaluate('e => e.isConnected', bars)
    expect(page.get_by_role('button', name='Remove Invented oat bars')).to_be_focused()
    page.keyboard.press('Enter')
    expect(page.locator('.chosen-recipe')).to_have_count(0)
    expect(page.get_by_label('Add a recipe')).to_be_focused()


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
    wait_for_the_whole_list(page)
    settings = box(page.get_by_role('button', name='Settings', exact=True))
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


# The element sticking out furthest past the right of the screen, for the message when a page is too wide.
WIDEST = """() => {
  let worst = null;
  for (const el of document.querySelectorAll('main *')) {
    const right = el.getBoundingClientRect().right;
    if (right > innerWidth && (worst === null || right > worst.right)) {
      worst = { right, tag: el.tagName, cls: el.className, name: el.getAttribute('name') || el.id };
    }
  }
  return worst;
}"""

# Any two of an ingredient line's inputs that lie over each other, as squeezed into too narrow a row.
OVERLAPPING = """() => {
  const found = [];
  for (const row of document.querySelectorAll('.line-main')) {
    const boxes = [...row.querySelectorAll('input, select')].map(e => e.getBoundingClientRect()).filter(r => r.width);
    boxes.forEach((a, i) => boxes.slice(i + 1).forEach(b => {
      if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) {
        found.push([Math.round(a.left), Math.round(a.right), Math.round(b.left), Math.round(b.right)]);
      }
    }));
  }
  return found;
}"""


def apart(a, b) -> bool:
    """Whether two boxes do not intersect."""
    return not (
        a['x'] < b['x'] + b['width'] - 1
        and b['x'] < a['x'] + a['width'] - 1
        and a['y'] < b['y'] + b['height'] - 1
        and b['y'] < a['y'] + a['height'] - 1
    )


def test_forms_do_not_scroll_sideways_with_large_text_on_a_small_phone(page: Page, server):
    """At twice the text size, the pages with forms fit a 320 px and a 390 px phone (#496): the import review, the
    recipe form, the variant editor, Settings and Categories and tags. A text input's built-in width of about 20
    characters, doubled, used to set the narrowest the import review could be. Nor does an ingredient line's row
    squeeze its inputs over each other to fit, nor the review's header put its two links on top of each other."""
    ingredients = {item['name']: item['id'] for item in server.api.get('/api/ingredients').json()}
    line = {'ingredient_id': ingredients['Granulated sugar'], 'quantity_text': '100 g', 'unit': 'g'}
    tag = {'name': 'Invented bars', 'kind': 'type'}
    response = server.api.post('/api/recipes', json={'title': 'Invented lemon squares', 'lines': [line], 'tags': [tag]})
    assert response.status_code == 201, response.text
    recipe = response.json()['id']
    variant = server.api.post(f'/api/recipes/{recipe}/variants', json={'name': 'Less sugar'}).json()['id']
    tag_id = next(t['id'] for t in server.api.get('/api/tags').json() if t['name'] == 'Invented bars')
    category = server.api.get('/api/ingredient-categories').json()[0]['id']

    large_text(page)
    page.goto(f'{server.url}/imports')
    page.get_by_label('Address of the page').fill('https://recipes.example/almond-shortcake')
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(r'/imports/[0-9a-f-]{36}$'))
    review = page.url

    pages = {
        review: 'Save recipe',
        f'{server.url}/recipes/new': 'Title',
        f'{server.url}/recipes/{recipe}/edit': 'Title',
        f'{server.url}/recipes/{recipe}/variants/new': 'Variant name',
        f'{server.url}/recipes/{recipe}/variants/{variant}/edit': 'Variant name',
        f'{server.url}/settings': 'Settings',
        f'{server.url}/categories-and-tags/tags/{tag_id}': 'Invented bars',
        f'{server.url}/categories-and-tags/categories/{category}': None,
    }
    too_wide = []
    for width in (320, 390):
        page.set_viewport_size({'width': width, 'height': 640})
        for url, shown in pages.items():
            page.goto(url)
            if shown is not None:
                expect(page.get_by_text(shown, exact=True).first).to_be_attached()
            page.wait_for_load_state('networkidle')
            if url == review:
                # The way back and Discard share a row only while they fit (#496).
                back = box(page.get_by_role('link', name='All imports'))
                discard = box(page.get_by_role('button', name='Discard import'))
                if not apart(back, discard):
                    too_wide.append((width, 'review header', 'All imports over Discard import', back, discard))
                edit_line(page, 1)  # its inputs open, wider than its line read
            if url.endswith(f'/variants/{variant}/edit'):
                page.get_by_role('button', name='Change 100 g Granulated sugar').click()  # a line change open
                expect(page.get_by_label('Amount')).to_be_visible()
            too_wide += misfits(page, width, url.removeprefix(server.url))
    assert not too_wide, '\n'.join(map(str, too_wide))


def large_text(page: Page) -> None:
    """The text at twice its size on every page loaded from now on."""
    page.add_init_script(
        "document.addEventListener('DOMContentLoaded', () => { document.documentElement.style.fontSize = '200%'; })"
    )


def misfits(page: Page, width: int, where: str) -> list:
    """What does not fit the page as it stands: a sideways scroll, a line's inputs over each other."""
    found = []
    if not page.evaluate('document.documentElement.scrollWidth <= innerWidth'):
        found.append((width, where, page.evaluate(WIDEST)))
    if overlapping := page.evaluate(OVERLAPPING):
        found.append((width, where, 'inputs over each other', overlapping))
    return found


def test_a_line_with_a_question_opened_to_edit_fits_with_large_text(page: Page, start, tmp_path):
    """A line the review asks about, opened with its own inputs, fits a 320 px and a 390 px phone at twice the text
    size (#496): it is not a line's card, and was not stacked like one. The model is mocked (`serve_app`)."""
    reply = tmp_path / 'reply.json'
    reply.write_text(json.dumps({'recipes': [SLUMP], 'source_language': None}), encoding='utf-8')
    server = start(model_reply=reply)
    page.goto(f'{server.url}/imports')
    page.get_by_label('Typed text').check()
    page.get_by_label('The recipe').fill(TEXT)
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(r'/imports/[0-9a-f-]{36}$'))
    page.once('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='Read again with the local model').click()
    expect(page.get_by_role('region', name='What needs you').get_by_role('status')).to_have_text(
        '3 things need you', timeout=20_000
    )
    review = page.url

    large_text(page)
    too_wide = []
    for width in (320, 390):
        page.set_viewport_size({'width': width, 'height': 640})
        page.goto(review)
        berries = edit_line(page, 1)
        expect(berries.get_by_role('group', name='The original')).to_contain_text('zorbleberries')
        expect(berries.get_by_label('Amount')).to_be_visible()
        too_wide += misfits(page, width, 'zorbleberries, asked and open')
    assert not too_wide, '\n'.join(map(str, too_wide))


def test_the_skip_link_is_the_first_tab_and_jumps_into_the_page(page: Page, server):
    """Tab once from a page just opened reaches "Skip to content", shown on the screen; Enter puts the focus in the
    page, so the next Tab is the page's first link and not the header's (#391). On a phone and at desktop width."""
    for width, height in ((390, 844), (1280, 800)):
        page.set_viewport_size({'width': width, 'height': height})
        page.goto(f'{server.url}/no/such/page')
        expect(page.get_by_role('heading', level=1)).to_have_text('Page not found')
        skip = page.get_by_role('link', name='Skip to content')
        expect(skip).not_to_be_in_viewport()

        page.keyboard.press('Tab')
        expect(skip).to_be_focused()
        expect(skip).to_be_in_viewport(ratio=1)

        page.keyboard.press('Enter')
        expect(page.get_by_role('main')).to_be_focused()
        assert page.url == f'{server.url}/no/such/page'  # no #main left in the address
        expect(skip).not_to_be_in_viewport()
        page.keyboard.press('Tab')
        expect(page.get_by_role('main').get_by_role('link', name='All recipes')).to_be_focused()

        # The not-found page's other way on (#391).
        page.get_by_role('main').get_by_role('link', name='Search').click()
        expect(page.get_by_role('heading', level=1)).to_have_text('Search')
