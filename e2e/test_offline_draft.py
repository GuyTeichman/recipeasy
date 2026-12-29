"""A recipe started offline as a draft on the device, then uploaded when the server answers (#222).

The draft lives in the browser (IndexedDB) and goes to the server through web/src/drafts/upload.ts, whose tests mock
`fetch`. Here the upload meets the real server: the browser is taken offline with Playwright, the recipe typed, the
browser brought back, and the draft uploaded from the Drafts page.
"""

import io
import re

from PIL import Image
from playwright.sync_api import Page, expect
from recipeasy.api.recipe_requests import RecipeReplace

from recipe_page import set_units


def wait_until_answered_offline(page: Page, path: str, seconds: float = 15) -> None:
    """Wait until `path` would be answered offline: the app has saved it, and its service worker answers this page.

    Both, in either order: the page fills the copy itself while the worker is still installing, and until the worker
    controls the page a request made offline just fails, however full the copy (#238). A page the worker missed as it
    took over asks to be claimed (web/src/offline/claim.ts), so this needs no second load.
    Looked for in the page every 20 ms (a saved response says nothing when it is written), in one call rather than one
    round trip a look. If it never comes, the failure says which part is missing and what the copy held then (#490).
    A load of the page while it waits ends the call with an error: the app reloading by itself would be a bug.
    """
    missing = page.evaluate(
        """async ([path, ms]) => {
            const workers = navigator.serviceWorker;
            const until = performance.now() + ms;
            const copy = () => caches.open('recipeasy-offline-v2');
            const saved = async () => Boolean(await (await copy()).match(path, {ignoreVary: true}));
            while (performance.now() < until) {
                if (workers.controller !== null && await saved()) return null;
                await new Promise((resolve) => setTimeout(resolve, 20));
            }
            const registration = await workers.getRegistration();
            return {
                controlled: workers.controller !== null,
                saved: await saved(),
                worker: ['installing', 'waiting', 'active'].map((which) => registration?.[which]?.state ?? null),
                copy: (await (await copy()).keys()).map((request) => new URL(request.url).pathname),
            };
        }""",
        [path, seconds * 1000],
    )
    assert missing is None, f'{path} is not answered offline yet: {missing}'


def test_an_offline_copy_of_another_version_is_dropped(page: Page, server):
    """An update that changes what the copy holds names it anew, and the old one goes (#363)."""
    # On a page of the same origin with no app on it, so the old copy is there before the worker is.
    page.goto(f'{server.url}/api/health')
    page.evaluate("""async () => {
        await (await caches.open('recipeasy-offline-v1')).put('/api/recipes', new Response('{"another": "shape"}'));
        await caches.open('not-the-offline-copy');
    }""")
    page.goto(server.url)
    wait_until_answered_offline(page, '/api/recipes')
    names = page.evaluate('() => caches.keys()')
    assert 'recipeasy-offline-v1' not in names
    assert {'recipeasy-offline-v2', 'not-the-offline-copy'} <= set(names)


def test_a_page_the_worker_missed_is_answered_offline_without_another_load(page: Page, server):
    """The worker claims the open pages once, as it takes over, and a page can miss that: one opened at that moment
    loads without a worker, and stayed without one. Here a forced reload makes such a page every time."""
    page.goto(server.url)
    wait_until_answered_offline(page, '/api/recipes')
    page.add_init_script("""
        window.startedWithoutWorker = navigator.serviceWorker.controller === null;
        sessionStorage.setItem('loads', 1 + Number(sessionStorage.getItem('loads') ?? 0));
    """)
    with page.expect_event('load'):
        page.context.new_cdp_session(page).send('Page.reload', {'ignoreCache': True})
    assert page.evaluate('() => window.startedWithoutWorker')
    wait_until_answered_offline(page, '/api/recipes')
    page.context.set_offline(True)
    assert page.evaluate("async () => (await fetch('/api/recipes')).headers.get('X-Recipeasy-Offline')")
    # Being claimed is not a new version of the app: the page did not reload for it.
    assert page.evaluate("() => sessionStorage.getItem('loads')") == '1'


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
    drafts_link = page.get_by_role('link', name=re.compile(r'^Drafts'))
    # Offline, a new recipe is a draft on this device; opened and left, it keeps nothing (#392).
    page.get_by_role('link', name='New recipe').click()
    expect(page.get_by_text('On this device only: not saved to the server.')).to_be_visible()
    page.get_by_role('link', name='Recipes', exact=True).click()
    expect(page.get_by_role('heading', name='Recipes')).to_be_visible()
    expect(drafts_link).to_have_count(0)
    # Typed in, it is kept: listed with the drafts, at its own address.
    page.get_by_role('link', name='New recipe').click()
    page.get_by_label('Title').fill('Invented rye crackers')
    page.wait_for_url(re.compile(r'/drafts/[^/]+$'))
    expect(page.get_by_role('link', name='Drafts (1)')).to_be_visible()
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


def png(color: tuple[int, int, int]) -> bytes:
    """A generated picture, never a real photo."""
    buffer = io.BytesIO()
    Image.new('RGB', (64, 48), color).save(buffer, 'PNG')
    return buffer.getvalue()


def test_a_drafts_photo_reaches_a_recipe_saved_elsewhere_meanwhile(page: Page, server):
    """The recipe is uploaded and its photo is not; the recipe then moves on before the photo is sent again (#404)."""
    page.goto(server.url)
    wait_until_answered_offline(page, '/api/units')
    page.context.set_offline(True)
    page.get_by_role('link', name='New recipe').click()
    page.get_by_label('Title').fill('Invented seed loaf')
    page.wait_for_url(re.compile(r'/drafts/[^/]+$'))
    page.get_by_label('Add a photo').set_input_files(
        {'name': 'mine.png', 'mimeType': 'image/png', 'buffer': png((200, 90, 40))}
    )
    expect(page.get_by_label('Replace photo')).to_be_attached()
    page.get_by_role('button', name='Done').click()
    page.wait_for_url(re.compile(r'/drafts$'))

    # The recipe gets through and the photo does not.
    page.context.set_offline(False)
    page.context.route('**/api/recipes/*/photo*', lambda route: route.abort())
    page.get_by_role('button', name='Upload Invented seed loaf').click()
    send = page.get_by_role('button', name='Upload the photos of Invented seed loaf')
    expect(send).to_be_visible()
    page.context.unroute('**/api/recipes/*/photo*')
    page.reload()  # the app took the lost photo for a lost server: opened again, it finds it

    def stored():
        [summary] = server.api.get('/api/recipes').json()
        return server.api.get(f'/api/recipes/{summary["id"]}').json()

    # Elsewhere, the recipe is given notes and another photo.
    recipe = stored()
    assert recipe['photo_url'] is None
    body = {name: value for name, value in recipe.items() if name in RecipeReplace.model_fields}
    put = server.api.put(f'/api/recipes/{recipe["id"]}', json=body | {'notes': 'Typed elsewhere.'})
    assert put.status_code == 200, put.text
    files = {'file': ('theirs.png', png((30, 120, 200)), 'image/png')}
    theirs = server.api.put(f'/api/recipes/{recipe["id"]}/photo', files=files).json()['photo_url']

    # That photo is not replaced unasked: the cook is told, and it is still there.
    send.click()
    expect(page.get_by_text('The recipe has another photo now')).to_be_visible()
    assert stored()['photo_url'] == theirs
    # Taken away again, elsewhere: nothing is in the way of the draft's photo, whatever the revision is by now.
    assert server.api.delete(f'/api/recipes/{recipe["id"]}/photo').status_code in (200, 204)
    page.get_by_role('button', name='Try the refused photos of Invented seed loaf again').click()
    expect(page.locator('p', has_text='Uploaded:').get_by_role('link', name='Invented seed loaf')).to_be_visible()
    recipe = stored()
    assert recipe['photo_url'] not in (None, theirs)
    assert recipe['notes'] == 'Typed elsewhere.'
