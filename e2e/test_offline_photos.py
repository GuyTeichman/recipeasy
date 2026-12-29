"""Every photo of the library kept on the device, for a recipe never opened (#412).

With the setting off, the offline copy keeps photos only for the 10 pages opened last. Turned on, the photo store
(web/src/offline/photos.ts) downloads every dish and step photo the server lists into its own cache, and the service
worker answers them from it. The Settings row that turns it on comes in the next part of #412, so the test turns it on
the way that row will: the device's stored setting, set before the app starts.
"""

import io

from PIL import Image
from playwright.sync_api import Page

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


def wait_until_photos_kept(page: Page, urls: list[str], seconds: float = 20) -> None:
    """Wait until the worker controls the page and the photo store holds every URL; else say what it held."""
    missing = page.evaluate(
        """async ([cacheName, urls, ms]) => {
            const until = performance.now() + ms;
            const kept = async () => {
                if (!(await caches.has(cacheName))) return [];
                const keys = await (await caches.open(cacheName)).keys();
                return keys.map((request) => { const url = new URL(request.url); return url.pathname + url.search; });
            };
            while (performance.now() < until) {
                const now = await kept();
                if (navigator.serviceWorker.controller !== null && urls.every((url) => now.includes(url))) return null;
                await new Promise((resolve) => setTimeout(resolve, 50));
            }
            return { controlled: navigator.serviceWorker.controller !== null, kept: await kept() };
        }""",
        [PHOTO_CACHE, urls, seconds * 1000],
    )
    assert missing is None, f'the photo store does not hold every photo yet: {missing}'


def wait_until_shown(page: Page, url: str) -> None:
    """The image at `url` is on the page and decoded (a photo that fails to load is taken off the page)."""
    page.locator(f'img[src="{url}"]').first.scroll_into_view_if_needed()
    page.wait_for_function(
        """(url) => [...document.querySelectorAll('img')].some(
            (img) => img.getAttribute('src') === url && img.complete && img.naturalWidth > 0)""",
        arg=url,
    )


def test_every_photo_is_kept_and_a_recipe_never_opened_shows_them_offline(page: Page, server):
    # Invented recipes: a tart with a dish photo and a step photo, and buns with a dish photo.
    tart = server.api.post(
        '/api/recipes', json={'title': 'Test plum tart', 'steps': [{'text': 'Bake the case.'}]}
    ).json()
    buns = server.api.post('/api/recipes', json={'title': 'Test saffron buns'}).json()
    upload(server, 'PUT', f'/api/recipes/{tart["id"]}/photo', 'purple')
    upload(server, 'POST', f'/api/recipes/{tart["id"]}/steps/{tart["steps"][0]["id"]}/photos', 'white')
    upload(server, 'PUT', f'/api/recipes/{buns["id"]}/photo', 'orange')
    tart_page = server.api.get(f'/api/recipes/{tart["id"]}').json()
    dish_url = tart_page['photo_url']
    step_url = tart_page['steps'][0]['photos'][0]['url']
    listed = [entry['url'] for entry in server.api.get('/api/photos').json()['photos']]
    assert set(listed) >= {dish_url, step_url} and len(listed) == 3

    # This device keeps every photo: stored before the app starts, on a page of the same origin with no app on it.
    page.goto(f'{server.url}/api/health')
    page.evaluate("() => localStorage.setItem('recipeasy.offlinePhotos', JSON.stringify({format: 1, on: true}))")
    # The ingredient list: a page that shows no photo, so none reaches the browser's own HTTP cache on the way.
    page.goto(f'{server.url}/ingredients')
    wait_until_photos_kept(page, listed)
    # The photos come after the copy, so the tart's view is in by now; the worker answers this page.
    wait_until_answered_offline(page, '/api/recipes')

    # Offline, the tart, never opened, shows its dish photo and its step photo from the device.
    page.context.set_offline(True)
    page.goto(f'{server.url}/recipes/{tart["id"]}')
    wait_until_shown(page, dish_url)
    wait_until_shown(page, step_url)
