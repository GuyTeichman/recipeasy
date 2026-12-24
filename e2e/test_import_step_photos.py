"""Import a page whose article shows its steps → each photo is offered on its step → use one, turn one down, move one →
save → the recipe page shows them on their steps (#310). Or make one, of the finished dish, the recipe's own (#437).

The page is `pages/seeded-honey-bread.html`; each photo is a disc `serve_app.py` draws in the colour its address names,
so the one on the recipe page is known by its middle.
"""

import io
import re

from PIL import Image
from playwright.sync_api import Locator, Page, expect

ID = '[0-9a-f-]{36}'
RED, BLUE, YELLOW = (0xC0, 0x39, 0x2B), (0x29, 0x80, 0xB9), (0xF1, 0xC4, 0x0F)


def import_the_page(page: Page, server) -> None:
    page.goto(f'{server.url}/imports')
    page.get_by_label('Address of the page').fill('https://recipes.example/seeded-honey-bread')
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    for step in (1, 2, 3, 4):
        expect(page.get_by_role('img', name=f'Suggested photo 1 of step {step}')).to_be_visible()


def save(page: Page) -> None:
    page.get_by_role('button', name='Save recipe').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))


def middle(server, image: Locator) -> tuple[int, int, int]:
    """The colour in the middle of the photo shown, as the server gives it."""
    with Image.open(io.BytesIO(server.api.get(image.get_attribute('src')).content)) as photo:
        return photo.convert('RGB').getpixel((photo.width // 2, photo.height // 2))


def test_step_photos_used_and_moved_in_review_are_on_the_recipe_page(page: Page, server):
    import_the_page(page, server)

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

    save(page)
    expect(page.get_by_text('until it looks like crumbs')).to_be_visible()
    expect(page.get_by_role('list', name=re.compile('^Photos for step'))).to_have_count(2)
    for step, colour in ((1, RED), (4, BLUE)):
        photos = page.get_by_role('list', name=f'Photos for step {step}').get_by_role('listitem')
        expect(photos).to_have_count(1)
        assert middle(server, photos.locator('img')) == colour


def test_a_step_photo_of_the_finished_dish_becomes_the_recipes_photo(page: Page, server):
    import_the_page(page, server)
    page.get_by_role('textbox', name='Step 4').fill('Shape a round loaf and bake it until it sounds hollow.')
    page.get_by_role('button', name='Use photo 1 of step 4').click()
    expect(page.get_by_role('button', name='Remove photo 1 of step 4')).to_be_visible()

    page.get_by_label('Where to move photo 1 of step 4').select_option(label='Use as the recipe’s photo')
    # The page's own photo is still only suggested (#433): it goes, so the cook is asked first.
    asked = []
    page.once('dialog', lambda dialog: (asked.append(dialog.message), dialog.accept()))
    page.get_by_role('button', name='Move photo 1 of step 4', exact=True).click()

    own = page.get_by_role('img', name='Photo of Invented seeded honey bread', exact=True)
    expect(own).to_be_visible()
    assert asked == ['Use this as the recipe’s photo? The one suggested for it is deleted, not kept anywhere.']
    expect(page.get_by_role('img', name='Suggested photo 1 of step 4')).to_have_count(0)
    expect(page.get_by_role('group', name='Photos for step 4')).to_be_focused()
    expect(page.get_by_role('textbox', name='Step 4')).to_have_value(re.compile('sounds hollow'))
    # Stored at once: there after a reload, with nothing kept for later.
    page.once('dialog', lambda dialog: dialog.accept())  # the text typed is not stored, and leaving asks
    page.reload()
    expect(own).to_be_visible()
    expect(page.get_by_role('img', name='Suggested photo 1 of step 3')).to_be_visible()
    expect(page.get_by_role('img', name='Suggested photo 1 of step 4')).to_have_count(0)

    save(page)
    expect(own).to_be_visible()
    assert middle(server, own) == YELLOW
    expect(page.get_by_role('list', name=re.compile('^Photos for step'))).to_have_count(0)
    assert len(list((server.data_dir / 'photos').iterdir())) == 1  # those never used are gone
