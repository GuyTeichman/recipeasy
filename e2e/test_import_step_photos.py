"""Import a page whose article shows its steps → each photo is offered on its step → use one, turn one down, move one →
save → the recipe page shows them on their steps (#310).

The page is `pages/seeded-honey-bread.html`; each photo is a disc `serve_app.py` draws in the colour its address names,
so the one on the recipe page is known by its middle.
"""

import io
import re

from PIL import Image
from playwright.sync_api import Page, expect

ID = '[0-9a-f-]{36}'
RED, BLUE = (0xC0, 0x39, 0x2B), (0x29, 0x80, 0xB9)


def test_step_photos_used_and_moved_in_review_are_on_the_recipe_page(page: Page, server):
    page.goto(f'{server.url}/imports')
    page.get_by_label('Address of the page').fill('https://recipes.example/seeded-honey-bread')
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    for step in (1, 2, 3, 4):
        expect(page.get_by_role('img', name=f'Suggested photo 1 of step {step}')).to_be_visible()

    # An edit not yet saved, to stand through what follows.
    page.get_by_role('textbox', name='Step 1').fill('Rub the butter into the flour until it looks like crumbs.')
    page.get_by_role('button', name='Use photo 1 of step 1').click()
    expect(page.get_by_role('button', name='Remove photo 1 of step 1')).to_be_visible()
    page.get_by_role('button', name='No thanks to photo 1 of step 2').click()
    expect(page.get_by_role('img', name='Suggested photo 1 of step 2')).to_have_count(0)
    # The third step's goes to the fourth, after the one there, and is used; that one is left as offered.
    page.get_by_label('Where to move photo 1 of step 3').select_option(label='Step 4')
    page.get_by_role('button', name='Move photo 1 of step 3').click()
    page.get_by_role('button', name='Use photo 2 of step 4').click()
    expect(page.get_by_role('button', name='Remove photo 2 of step 4')).to_be_visible()

    page.get_by_role('button', name='Save recipe').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    expect(page.get_by_text('until it looks like crumbs')).to_be_visible()
    expect(page.get_by_role('list', name=re.compile('^Photos for step'))).to_have_count(2)
    for step, colour in ((1, RED), (4, BLUE)):
        photos = page.get_by_role('list', name=f'Photos for step {step}').get_by_role('listitem')
        expect(photos).to_have_count(1)
        address = photos.locator('img').get_attribute('src')
        with Image.open(io.BytesIO(server.api.get(address).content)) as image:
            assert image.convert('RGB').getpixel((image.width // 2, image.height // 2)) == colour
