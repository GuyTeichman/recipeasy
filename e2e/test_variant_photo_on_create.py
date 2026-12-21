"""Create a variant with a photo picked in its form → land on its page → its own photo shows (#277).

The photo is picked before the variant exists, so the web app holds it, creates the variant, then uploads it to the
variant's photo endpoint. A mistake in that order, or a photo sent to the base, shows here as the base's photo (or
none) on the variant's page.
"""

import io
import re

from PIL import Image
from playwright.sync_api import Page, expect

ID = '[0-9a-f-]{36}'
VARIANT_PAGE = re.compile(rf'/recipes/{ID}/variants/{ID}(\?.*)?$')


def png(color: tuple[int, int, int]) -> bytes:
    """A generated picture, never a real photo."""
    buffer = io.BytesIO()
    Image.new('RGB', (64, 48), color).save(buffer, 'PNG')
    return buffer.getvalue()


def test_a_variant_created_with_a_photo_shows_its_own_photo(page: Page, server):
    created = server.api.post('/api/recipes', json={'title': 'Invented lemon loaf', 'lines': [], 'steps': []})
    assert created.status_code == 201, created.text
    base = created.json()
    put = server.api.put(
        f'/api/recipes/{base["id"]}/photo', files={'file': ('base.png', png((240, 220, 90)), 'image/png')}
    )
    assert put.status_code == 200, put.text

    page.goto(f'{server.url}/recipes/{base["id"]}/variants/new')
    page.get_by_label('Variant name').fill('Glazed')
    page.get_by_label('Add a photo').set_input_files(
        files=[{'name': 'glazed.png', 'mimeType': 'image/png', 'buffer': png((120, 60, 30))}]
    )
    # The picked photo is shown in the form before anything is sent.
    expect(page.get_by_role('img', name='Photo of Invented lemon loaf · Glazed')).to_be_visible()
    page.get_by_role('button', name='Create variant').click()

    page.wait_for_url(VARIANT_PAGE)
    variant_id = page.url.split('?')[0].rsplit('/', 1)[1]
    photo = page.get_by_role('img', name='Photo of Invented lemon loaf · Glazed')
    expect(photo).to_be_visible()
    expect(photo).to_have_attribute('src', re.compile(rf'/api/recipes/{base["id"]}/variants/{variant_id}/photo'))
    expect(page.get_by_text('Photo of the base recipe')).to_have_count(0)
    expect(page.get_by_role('alert')).to_have_count(0)

    # The server holds it as the variant's own photo, and the base keeps its own.
    variant = server.api.get(f'/api/recipes/{base["id"]}/variants/{variant_id}').json()
    assert variant['photo_url'] is not None
    assert server.api.get(variant['photo_url']).status_code == 200
    assert server.api.get(f'/api/recipes/{base["id"]}').json()['photo_url'] != variant['photo_url']


def test_a_variant_whose_photo_upload_fails_is_kept_and_its_page_retries_the_photo(page: Page, server):
    created = server.api.post('/api/recipes', json={'title': 'Invented ginger loaf', 'lines': [], 'steps': []})
    assert created.status_code == 201, created.text
    base = created.json()

    # The first upload is refused before it reaches the server; any later one goes through.
    refused: list[str] = []

    def refuse_once(route):
        if route.request.method == 'PUT' and not refused:
            refused.append(route.request.url)
            route.fulfill(status=500, body='Internal Server Error')
        else:
            route.continue_()

    page.route('**/api/recipes/*/variants/*/photo', refuse_once)
    page.goto(f'{server.url}/recipes/{base["id"]}/variants/new')
    page.get_by_label('Variant name').fill('Sticky')
    page.get_by_label('Add a photo').set_input_files(
        files=[{'name': 'sticky.png', 'mimeType': 'image/png', 'buffer': png((90, 50, 20))}]
    )
    page.get_by_role('button', name='Create variant').click()

    # The variant is created, and its page (reached through the browser's own history, which carries the photo) says
    # the photo was not saved.
    page.wait_for_url(VARIANT_PAGE)
    variant_id = page.url.split('?')[0].rsplit('/', 1)[1]
    assert server.api.get(f'/api/recipes/{base["id"]}/variants/{variant_id}').json()['photo_url'] is None
    notice = page.get_by_role('alert').filter(has_text='its photo was not saved')
    expect(notice).to_be_visible()
    assert len(refused) == 1

    notice.get_by_role('button', name='Try again').click()

    photo = page.get_by_role('img', name='Photo of Invented ginger loaf · Sticky')
    expect(photo).to_be_visible()
    expect(photo).to_have_attribute('src', re.compile(rf'/api/recipes/{base["id"]}/variants/{variant_id}/photo'))
    expect(notice).to_have_count(0)
    assert server.api.get(f'/api/recipes/{base["id"]}/variants/{variant_id}').json()['photo_url'] is not None
