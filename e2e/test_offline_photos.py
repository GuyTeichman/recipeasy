"""Every photo of the library kept on the device, for a recipe never opened (#412).

With the setting off, the offline copy keeps photos only for the 10 pages opened last, and a recipe page offline says
its photo is not on this device. Turned on in Settings' *This device* group, the photo store (web/src/offline/photos.ts)
downloads every dish and step photo the server lists into its own cache, and the service worker answers them from it.
A replaced photo leaves the store at the next fill; turning the setting off deletes the store.
"""

import io

from PIL import Image
from playwright.sync_api import Locator, Page, expect

from test_offline_draft import wait_until_answered_offline

PHOTO_CACHE = 'recipeasy-photos-v1'


def jpeg(color: str) -> bytes:
    """A generated picture, never a real photo."""
    buffer = io.BytesIO()
    Image.new('RGB', (64, 48), color).save(buffer, 'JPEG')
    return buffer.getvalue()


def upload(server, method: str, path: str, color: str) -> dict:
    response = server.api.request(method, path, files={'file': ('p.jpg', jpeg(color), 'image/jpeg')})
    assert response.status_code in (200, 201), response.text
    return response.json()


def short_size(count: int) -> str:
    """A byte count as Settings writes it (decimal units, one decimal place): 1.9 kB."""
    value, unit = float(count), 0
    units = ['bytes', 'kB', 'MB', 'GB']
    while value >= 1000 and unit < len(units) - 1:
        value /= 1000
        unit += 1
    shown = f'{count}' if unit == 0 else f'{round(value, 1):g}'
    return f'{shown} {units[unit]}'


def wait_until_photos_kept(page: Page, urls: list[str], gone: tuple[str, ...] = (), seconds: float = 20) -> None:
    """Wait until the worker controls the page and the photo store holds every URL and none of `gone`."""
    missing = page.evaluate(
        """async ([cacheName, urls, gone, ms]) => {
            const until = performance.now() + ms;
            const kept = async () => {
                if (!(await caches.has(cacheName))) return [];
                const keys = await (await caches.open(cacheName)).keys();
                return keys.map((request) => { const url = new URL(request.url); return url.pathname + url.search; });
            };
            while (performance.now() < until) {
                const now = await kept();
                if (navigator.serviceWorker.controller !== null && urls.every((url) => now.includes(url))
                    && !gone.some((url) => now.includes(url))) return null;
                await new Promise((resolve) => setTimeout(resolve, 50));
            }
            return { controlled: navigator.serviceWorker.controller !== null, kept: await kept() };
        }""",
        [PHOTO_CACHE, urls, list(gone), seconds * 1000],
    )
    assert missing is None, f'the photo store does not hold what it should yet: {missing}'


def wait_until_shown(page: Page, url: str) -> None:
    """The image at `url` is on the page and decoded (a photo that fails to load is taken off the page)."""
    page.locator(f'img[src="{url}"]').first.scroll_into_view_if_needed()
    page.wait_for_function(
        """(url) => [...document.querySelectorAll('img')].some(
            (img) => img.getAttribute('src') === url && img.complete && img.naturalWidth > 0)""",
        arg=url,
    )


def photos_row(page: Page) -> Locator:
    """Settings' Photos offline row: a heading and its text, not a landmark of its own."""
    heading = page.get_by_role('heading', name='Photos offline', level=3, exact=True)
    return page.locator('.settings-row').filter(has=heading)


def make_library(server) -> tuple[dict, list[str]]:
    """Invented recipes: a tart with a dish photo and a step photo, and buns with a dish photo. Returns the tart, and
    every photo URL the server lists."""
    tart = server.api.post(
        '/api/recipes', json={'title': 'Test plum tart', 'steps': [{'text': 'Bake the case.'}]}
    ).json()
    buns = server.api.post('/api/recipes', json={'title': 'Test saffron buns'}).json()
    upload(server, 'PUT', f'/api/recipes/{tart["id"]}/photo', 'purple')
    upload(server, 'POST', f'/api/recipes/{tart["id"]}/steps/{tart["steps"][0]["id"]}/photos', 'white')
    upload(server, 'PUT', f'/api/recipes/{buns["id"]}/photo', 'orange')
    return tart, [entry['url'] for entry in server.api.get('/api/photos').json()['photos']]


def test_every_photo_is_kept_from_settings_and_a_recipe_never_opened_shows_them_offline(page: Page, server):
    tart, listed = make_library(server)
    tart_page = server.api.get(f'/api/recipes/{tart["id"]}').json()
    dish_url = tart_page['photo_url']
    step_url = tart_page['steps'][0]['photos'][0]['url']
    assert set(listed) >= {dish_url, step_url} and len(listed) == 3
    total = server.api.get('/api/photos').json()['total_bytes']

    # Settings shows no photo itself, so none reaches the browser's own HTTP cache on the way. Off, the row says how
    # many photos there are and what they weigh, before anything downloads.
    page.goto(f'{server.url}/settings')
    row = photos_row(page)
    expect(row).to_contain_text(f'3 photos (2 dish, 1 step), {short_size(total)}')
    keep = row.get_by_role('checkbox', name='Keep every photo on this device')
    expect(keep).not_to_be_checked()

    # Turned on: every photo downloads, and the row says so.
    keep.check()
    status = row.get_by_role('status').first
    expect(status).to_have_text(f'All 3 photos are on this device ({short_size(total)}).')
    wait_until_photos_kept(page, listed)
    # The photos come after the copy, so the tart's view is in by now; the worker answers this page.
    wait_until_answered_offline(page, '/api/recipes')

    # Offline, the tart, never opened, shows its dish photo and its step photo from the device.
    page.context.set_offline(True)
    page.goto(f'{server.url}/recipes/{tart["id"]}')
    wait_until_shown(page, dish_url)
    wait_until_shown(page, step_url)

    # Online again, the tart's photo is replaced: the next fill (here, on the app's next start) keeps the new URL and
    # deletes the old one.
    page.context.set_offline(False)
    new_dish_url = upload(server, 'PUT', f'/api/recipes/{tart["id"]}/photo', 'green')['photo_url']
    assert new_dish_url != dish_url
    page.goto(f'{server.url}/settings')
    wait_until_photos_kept(page, [new_dish_url, step_url], gone=(dish_url,))
    expect(status).to_contain_text('All 3 photos are on this device')

    # Turned off: the whole store is deleted, and the row says what that freed.
    keep.uncheck()
    expect(status).to_contain_text('Turned off: deleted the photos, freeing')
    expect(keep).not_to_be_checked()
    page.wait_for_function('(name) => caches.has(name).then((has) => !has)', arg=PHOTO_CACHE)


def test_offline_a_photo_not_kept_says_it_is_not_on_this_device(page: Page, server):
    tart, _ = make_library(server)
    # The setting is off: the copy keeps every recipe, but photos only for pages opened (none here).
    page.goto(f'{server.url}/ingredients')
    # The units are the last thing the copy keeps, so every recipe's view is in by then.
    wait_until_answered_offline(page, '/api/units')

    page.context.set_offline(True)
    page.goto(f'{server.url}/recipes/{tart["id"]}')
    expect(page.get_by_role('heading', name='Test plum tart', level=1)).to_be_visible()
    expect(page.locator('.recipe-photo-missing')).to_have_text('Photo not on this device')
    expect(page.get_by_role('button', name='Enlarge: Photo of Test plum tart')).to_have_count(0)
