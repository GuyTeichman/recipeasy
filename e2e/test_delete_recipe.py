"""Delete a recipe from its edit page (#340), in the browser: refused while another recipe uses it, then for good.

The recipes are made through the API (making them is not the flow under test): a sponge, and a layer cake that uses it,
saved from an import of typed text and given a photo and two step photos.
"""

import io
import re

import pytest
from PIL import Image
from playwright.sync_api import Page, expect

from recipe_page import choose
from test_offline_draft import wait_until_answered_offline


def made(response):
    assert response.status_code in (200, 201), response.text
    return response.json()


def photo() -> dict:
    out = io.BytesIO()
    Image.new('RGB', (480, 360), '#c98f5a').save(out, 'JPEG')
    return {'file': ('photo.jpg', out.getvalue(), 'image/jpeg')}


def stored_files(server) -> list[str]:
    """Every photo and import original the server keeps."""
    return [path.name for folder in ('photos', 'imports') for path in (server.data_dir / folder).glob('*')]


@pytest.fixture
def sponge(server):
    steps = [{'text': 'Whisk and bake.'}]
    return made(server.api.post('/api/recipes', json={'title': 'Invented plain sponge', 'steps': steps}))


@pytest.fixture
def cake(server, sponge):
    job = made(server.api.post('/api/imports/text', json={'text': 'Invented layer cake\n\n2 sponges\n\nStack them.'}))
    body = {
        'title': 'Invented layer cake',
        'lines': [{'sub_recipe_id': sponge['id'], 'quantity': 2, 'unit': 'x'}],
        'steps': [{'text': 'Stack them.'}],
    }
    recipe = made(server.api.post(f'/api/imports/{job["id"]}/save', json=body))
    path = f'/api/recipes/{recipe["id"]}'
    made(server.api.put(f'{path}/photo', files=photo()))
    for _ in range(2):
        made(server.api.post(f'{path}/steps/{recipe["steps"][0]["id"]}/photos', files=photo()))
    return recipe


def test_a_recipe_is_deleted_with_what_it_owns_and_a_refusal_leaves_everything(page: Page, server, sponge, cake):
    questions = []

    def answer(yes: bool) -> None:
        page.once(
            'dialog', lambda dialog: (questions.append(dialog.message), dialog.accept() if yes else dialog.dismiss())
        )

    delete = page.get_by_role('button', name='Delete recipe')
    assert len(stored_files(server)) == 4  # the cake's photo, its 2 step photos and its import's original

    # The cake uses the sponge: off, saying so, and nothing is touched.
    page.goto(f'{server.url}/recipes/{sponge["id"]}/edit')
    expect(delete).to_be_disabled()
    expect(delete).to_have_accessible_description(
        "It can’t be deleted now: recipe 'Invented plain sponge' is a sub-recipe of 'Invented layer cake'; "
        'remove it from that recipe first.'
    )
    assert server.api.get(f'/api/recipes/{sponge["id"]}').json() == sponge

    # The cake: said no first, then yes.
    page.goto(f'{server.url}/recipes/{cake["id"]}')
    choose(page, 'Edit')
    answer(False)
    delete.click()
    expect(delete).to_have_text('Delete recipe')
    expect(delete).to_be_focused()  # the keyboard stays where it was
    assert len(stored_files(server)) == 4
    assert server.api.get(f'/api/recipes/{cake["id"]}').status_code == 200
    wait_until_answered_offline(page, '/api/recipes')  # the device's own copy lists it so far
    answer(True)
    delete.click()
    expect(page.get_by_text('Deleted Invented layer cake.')).to_be_visible()
    assert (
        questions
        == [
            'Delete “Invented layer cake”? This cannot be undone.\n\nDeleted with it:\n'
            '• its photo\n• 2 step photos\n• its import (typed text)\n• the import’s stored original'
        ]
        * 2
    )

    # Back goes to the page the edit was opened from, which has gone: neither the form nor the recipe as last shown.
    page.go_back()
    expect(page.get_by_role('heading', name='Recipe not found')).to_be_visible()
    expect(page.get_by_text('Check that the server is running')).to_have_count(0)
    expect(page.get_by_role('heading', name='Edit Invented layer cake')).to_have_count(0)
    page.go_forward()
    expect(page.get_by_role('heading', name='Recipes', exact=True)).to_be_visible()
    expect(page.get_by_text('Deleted Invented layer cake.')).to_have_count(0)

    # Gone from the shelves, the list, search, its own page and the server; the sponge is not.
    main = page.get_by_role('main')
    entries = main.get_by_role('link', name='Invented')
    expect(entries.filter(has_text='Invented plain sponge')).to_have_count(1)
    expect(entries.filter(has_text='Invented layer cake')).to_have_count(0)
    page.goto(f'{server.url}/?view=list')
    expect(entries).to_have_count(1)
    expect(page.get_by_text('Deleted Invented layer cake.')).to_have_count(0)
    page.goto(f'{server.url}/search?q=invented')
    expect(entries).to_have_count(1)
    expect(entries).to_contain_text('Invented plain sponge')
    page.goto(f'{server.url}/recipes/{cake["id"]}')
    expect(page.get_by_role('heading', name='Recipe not found')).to_be_visible()
    assert stored_files(server) == []

    # Nor does the copy kept for offline use list it.
    page.context.set_offline(True)
    page.goto(f'{server.url}/?view=list')
    expect(page.get_by_text('Offline.', exact=True)).to_be_visible()
    expect(entries).to_have_count(1)
    expect(entries).to_contain_text('Invented plain sponge')
    page.context.set_offline(False)

    # Nothing uses the sponge now, so it can go too, and has nothing else to name.
    page.goto(f'{server.url}/recipes/{sponge["id"]}/edit')
    answer(True)
    delete.click()
    expect(page.get_by_text('No recipes yet.')).to_be_visible()
    assert questions[-1] == 'Delete “Invented plain sponge”? This cannot be undone.'
    assert server.api.get('/api/recipes').json() == []


def test_a_recipe_saved_elsewhere_since_the_page_opened_is_shown_again_before_it_can_be_deleted(
    page: Page, server, sponge
):
    path = f'/api/recipes/{sponge["id"]}'
    delete = page.get_by_role('button', name='Delete recipe')
    questions = []
    page.on('dialog', lambda dialog: (questions.append(dialog.message), dialog.accept()))
    page.goto(f'{server.url}/recipes/{sponge["id"]}/edit')
    expect(delete).to_be_enabled()
    other = page.context.new_page()  # another tab, where it is renamed
    other.goto(f'{server.url}/recipes/{sponge["id"]}/edit')
    other.get_by_label('Title', exact=True).fill('Family sponge')
    other.get_by_role('button', name='Save').click()
    expect(other.get_by_role('heading', name='Family sponge')).to_be_visible()
    other.close()
    page.bring_to_front()

    delete.click()
    expect(page.get_by_text('Not deleted: this recipe has changed since you opened it.')).to_be_focused()
    expect(page.get_by_label('Title', exact=True)).to_have_value('Family sponge')
    assert (questions, server.api.get(path).status_code) == ([], 200)

    delete.click()
    expect(page.get_by_text('Deleted Family sponge.')).to_be_visible()
    assert questions == ['Delete “Family sponge”? This cannot be undone.']
    assert server.api.get(path).status_code == 404


def test_cancel_while_what_goes_with_it_is_read_asks_nothing(page: Page, server, sponge):
    questions, held = [], []
    page.on('dialog', lambda dialog: (questions.append(dialog.message), dialog.accept()))
    page.goto(f'{server.url}/recipes/{sponge["id"]}/edit')
    delete = page.get_by_role('button', name='Delete recipe')
    expect(delete).to_be_enabled()
    page.wait_for_load_state('networkidle')
    page.context.route('**/deletion', held.append)  # the service worker sends it, so not `page.route`
    delete.click()
    expect(page.get_by_role('button', name='Checking…')).to_be_visible()
    page.get_by_role('link', name='Cancel').click()
    expect(page.get_by_role('heading', name='Invented plain sponge')).to_be_visible()

    with page.context.expect_event('response', lambda response: response.url.endswith('/deletion')):
        held[0].continue_()
    # On purpose a fixed wait: what is checked is that nothing happens (no question, no delete) once the answer is in,
    # and nothing gives a sign of that. Half a second is many times what the page takes to act on an answer.
    page.wait_for_timeout(500)

    assert questions == []
    assert server.api.get(f'/api/recipes/{sponge["id"]}').status_code == 200


def test_two_slow_deletes_are_both_told_of_over_a_scrolled_form_without_covering_it(page: Page, server, sponge):
    """The sponge's delete is refused in the end and the tart's is done, with the cook far down a new recipe (#457)."""
    tart = made(server.api.post('/api/recipes', json={'title': 'Invented tart', 'steps': [{'text': 'Bake.'}]}))
    held = []
    page.on('dialog', lambda dialog: dialog.accept())
    page.context.route(
        re.compile(r'/api/recipes/[^/]+$|/api/recipes/[^/?]+\?'),
        lambda route: held.append(route) if route.request.method == 'DELETE' else route.fallback(),
    )
    for count, recipe in enumerate([sponge, tart], start=1):
        page.goto(server.url) if count == 1 else page.get_by_role('link', name='Recipes', exact=True).click()
        page.get_by_role('main').get_by_role('link', name=recipe['title']).first.click()
        choose(page, 'Edit')
        page.get_by_role('button', name='Delete recipe').click()
        expect(page.get_by_role('button', name='Deleting…')).to_be_visible()
    page.get_by_role('link', name='Recipes', exact=True).click()
    page.get_by_role('link', name='New recipe').first.click()
    for _ in range(6):
        page.get_by_role('button', name='Add step').click()
    step = page.get_by_role('textbox', name='Step 3', exact=True)
    step.fill('Fold in the')
    step.evaluate('el => window.scrollBy(0, el.getBoundingClientRect().top - 4)')  # at the very top of the screen
    assert step.bounding_box()['y'] < 10

    held[0].fulfill(status=409, json={'detail': 'something uses it'})
    lines = page.locator('.late-notices')
    expect(lines.get_by_role('alert')).to_have_text([re.compile('^Invented plain sponge: .*something uses it')])
    held[1].continue_()
    expect(lines.get_by_role('alert')).to_have_text(
        [re.compile('^Invented plain sponge: .*something uses it'), 'Deleted Invented tart.']
    )

    def clear_of_the_lines() -> None:
        box, field = lines.bounding_box(), step.bounding_box()
        assert 0 <= box['y'] < 1  # at the top of the screen
        assert field['y'] >= box['y'] + box['height']
        assert field['y'] + field['height'] < 844

    clear_of_the_lines()
    expect(step).to_be_focused()
    page.keyboard.type(' flour.')
    expect(step).to_have_value('Fold in the flour.')
    clear_of_the_lines()
    assert page.evaluate('document.documentElement.scrollWidth') == 390

    # Shift+Tab to a field above scrolls it clear of the lines too.
    for _ in range(12):
        page.keyboard.press('Shift+Tab')
        box = lines.bounding_box()
        focused = page.evaluate('document.activeElement.getBoundingClientRect().top')
        assert focused >= box['y'] + box['height']
    step.focus()

    lines.get_by_role('button', name='Dismiss: Deleted Invented tart.').click()
    expect(lines.get_by_role('alert')).to_have_count(1)
    expect(step).to_be_focused()
    page.get_by_role('link', name='Search').click()
    expect(lines).to_have_count(0)
