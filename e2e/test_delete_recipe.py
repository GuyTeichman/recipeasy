"""Delete a recipe from its edit page (#340), in the browser: refused while another recipe uses it, then for good.

The recipes are made through the API (making them is not the flow under test): a sponge, and a layer cake that uses it,
saved from an import of typed text and given a photo and two step photos.
"""

import io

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
    expect(delete).to_be_enabled()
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
