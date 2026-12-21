"""Import a page that gives the recipe other names → the review suggests them → the cook taps one → saved with that
one alone → search finds the recipe by it, in the browser (#270).

The page is `pages/wacky-cake.html` (its schema.org `alternateName`), served by `serve_app.py` in place of the
internet; "Invented crazy cake" is set up through the API as another recipe's title. Every recipe is invented.
"""

import re

from playwright.sync_api import Page, expect

ID = '[0-9a-f-]{36}'


def test_a_suggested_name_is_added_with_a_tap_and_only_it_is_saved(page: Page, server):
    other = server.api.post('/api/recipes', json={'title': 'Invented crazy cake'})
    assert other.status_code == 201, other.text

    page.goto(f'{server.url}/imports')
    page.get_by_label('Address of the page').fill('https://recipes.example/wacky-cake')
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))

    suggested = page.get_by_role('list', name='Suggested by the import')
    expect(suggested.get_by_role('button')).to_have_text(['+ Wacky cake', '+ Depression cake'])
    # The name another recipe has says why it cannot be added, and offers no button.
    expect(suggested.get_by_text('Invented crazy cake: Already the title of “Invented crazy cake”.')).to_be_visible()
    expect(page.get_by_role('list', name='Other names')).to_have_count(0)  # nothing added on its own

    suggested.get_by_role('button', name='Add Wacky cake').click()
    expect(page.get_by_role('list', name='Other names').get_by_role('listitem')).to_have_text(['Wacky cake✕'])
    expect(suggested.get_by_role('button')).to_have_text(['+ Depression cake'])
    page.get_by_role('button', name='Save recipe').click()

    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented eggless chocolate cake')
    expect(page.get_by_text('Also known as: Wacky cake')).to_be_visible()
    recipe_id = page.url.rsplit('/', 1)[-1].split('?')[0]
    assert server.api.get(f'/api/recipes/{recipe_id}').json()['aliases'] == ['Wacky cake']

    page.goto(f'{server.url}/search?q=wacky')
    card = page.locator('article.result-card')
    expect(card).to_have_count(1)
    expect(card.get_by_text('Also known as Wacky cake')).to_be_visible()
