"""A recipe started offline as a draft on the device, then uploaded when the server answers (#222).

The draft lives in the browser (IndexedDB) and goes to the server through web/src/drafts/upload.ts, whose tests mock
`fetch`. Here the upload meets the real server: the browser is taken offline with Playwright, the recipe typed, the
browser brought back, and the draft uploaded from the Drafts page.
"""

import re
import time

from playwright.sync_api import Page, expect

from recipe_page import set_units


def wait_until_answered_offline(page: Page, path: str) -> None:
    """Wait until `path` would be answered offline: the app has saved it, and its service worker answers this page.

    Both, in either order: the page fills the copy itself while the worker is still installing, and until the worker
    controls the page a request made offline just fails, however full the copy (#238).
    Polled from here: `wait_for_function` takes the promise of an async predicate for a true answer, and never waits.
    """
    ready = """async (path) => navigator.serviceWorker.controller !== null
        && Boolean(await (await caches.open('recipeasy-offline-v1')).match(path, {ignoreVary: true}))"""
    deadline = time.monotonic() + 15
    while not page.evaluate(ready, path):
        assert time.monotonic() < deadline, f'{path} is not answered offline yet'
        page.wait_for_timeout(50)


def test_an_offline_copy_of_another_version_is_dropped(page: Page, server):
    """An update that changes what the copy holds names it anew, and the old one goes (#363)."""
    # On a page of the same origin with no app on it, so the old copy is there before the worker is.
    page.goto(f'{server.url}/api/health')
    page.evaluate("""async () => {
        await (await caches.open('recipeasy-offline-v0')).put('/api/recipes', new Response('{"another": "shape"}'));
        await caches.open('not-the-offline-copy');
    }""")
    page.goto(server.url)
    wait_until_answered_offline(page, '/api/recipes')
    names = page.evaluate('() => caches.keys()')
    assert 'recipeasy-offline-v0' not in names
    assert {'recipeasy-offline-v1', 'not-the-offline-copy'} <= set(names)


def test_a_recipe_typed_offline_is_kept_on_the_device_and_uploaded_when_back(page: Page, server):
    assert server.api.post('/api/ingredients', json={'name': 'Test rye flour'}).status_code == 201
    # The catalogue loaded online, so the form's ingredient picker has it in memory once the browser is offline (the
    # app's queries stay fresh for 30 s; this test takes a few).
    page.goto(f'{server.url}/ingredients')
    expect(page.get_by_text('Test rye flour')).to_be_visible()
    page.get_by_role('link', name='Recipes', exact=True).click()

    # The form's units come from the copy the app keeps for offline use, saved in the background, units last,
    # and answered by its service worker.
    wait_until_answered_offline(page, '/api/units')
    page.context.set_offline(True)
    page.get_by_role('link', name='New recipe').click()
    # Offline, a new recipe starts as a draft on this device.
    page.wait_for_url(re.compile(r'/drafts/[^/]+$'))
    expect(page.get_by_text('On this device only: not saved to the server.')).to_be_visible()
    page.get_by_label('Title').fill('Invented rye crackers')
    page.get_by_label('Work time (min)').fill('abt 20')
    page.get_by_role('button', name='Add ingredient').click()
    line = page.get_by_role('listitem', name='Ingredient 1')
    line.get_by_label('Amount').fill('180')
    line.get_by_label('Unit').select_option('g')
    line.get_by_placeholder('Search ingredients').fill('Test rye flour')
    page.get_by_role('listbox', name='Matches for line 1').get_by_role('option', name='Test rye flour').click()
    # Done keeps the draft as typed and lists it with the device's drafts.
    page.get_by_role('button', name='Done').click()
    page.wait_for_url(re.compile(r'/drafts$'))
    assert server.api.get('/api/recipes').json() == []  # nothing reached the server

    page.context.set_offline(False)
    upload = page.get_by_role('button', name='Upload Invented rye crackers')
    upload.click()
    # A number the form cannot read is never sent as none: the draft stays, and says what to fix once opened.
    expect(page.get_by_text('Not uploaded: open it to see what to fix')).to_be_visible()
    assert server.api.get('/api/recipes').json() == []
    page.get_by_role('link', name='Open Invented rye crackers').click()
    work_time = page.get_by_label('Work time (min)')
    expect(work_time).to_have_value('abt 20')
    expect(work_time).to_have_accessible_description('Enter minutes, 0 or more.')
    work_time.fill('20')
    page.get_by_role('button', name='Done').click()
    upload.click()
    # "Uploaded: Invented rye crackers", linking to the recipe it became.
    uploaded = page.locator('p', has_text='Uploaded:').get_by_role('link', name='Invented rye crackers')
    expect(uploaded).to_be_visible()

    # On the server now, as typed: 180 g of rye flour; and the device's draft is gone.
    [summary] = server.api.get('/api/recipes').json()
    stored = server.api.get(f'/api/recipes/{summary["id"]}').json()
    assert stored['title'] == 'Invented rye crackers'
    assert stored['work_time_s'] == 1200  # 20 minutes
    assert [
        (line['quantity_text'], line['quantity'], line['unit'], line['ingredient_name']) for line in stored['lines']
    ] == [('180', 180, 'g', 'Test rye flour')]
    uploaded.click()
    set_units(page, 'As entered')
    expect(page.locator('section.ingredients li.line')).to_have_text(['180 g test rye flour'])
    expect(page.get_by_role('link', name=re.compile(r'^Drafts'))).to_have_count(0)
