"""The Untagged shelf → ask the model for type tags, in a run on the server → reload mid-run → tick, change, skip and
clear → the recipes on their shelves (#288, #584).

A fresh install has the starter taxonomy. Four invented recipes have no type tag. Claude is the default reader, as on
the author's install, and the model on this PC (`serve_app.InventedModel`) is offered beside it with a button of its
own (#577); it answers with the numbers a call gives: recipes by title, type tags by name, and holds its answer while
the hold file is there, so the test sees the run going on. Driven at phone size; what was stored is read back over the
API and on a recipe's page.
"""

import json

from playwright.sync_api import Page, expect
from recipeasy.domain.names import name_key
from recipeasy.starter_tags import STARTER_TAGS

CURD, MYSTERY, BUN, TOAST = 'Invented lemon curd', 'Invented mystery', 'Invented rye bun', 'Invented toast'
NAMES = sorted((tag.name for tag in STARTER_TAGS), key=name_key)


def number(tag: str) -> int:
    return NAMES.index(tag) + 1


def make(server, title):
    response = server.api.post('/api/recipes', json={'title': title, 'steps': [{'text': 'Mix.'}]})
    assert response.status_code == 201, response.text
    return response.json()['id']


def tags(server, recipe_id):
    return sorted(tag['name'] for tag in server.api.get(f'/api/recipes/{recipe_id}').json()['tags'])


def test_a_run_goes_on_through_a_reload_and_its_suggestions_put_recipes_on_their_shelves(page: Page, start, tmp_path):
    reply, hold = tmp_path / 'reply.json', tmp_path / 'hold'
    suggestions = [
        # By title: the curd's own tag and the one above it, which goes; a tag that does not exist, for the mystery.
        {'recipe': 1, 'tags': [number('Fillings'), number('Curds')]},
        {'recipe': 2, 'tags': [9999]},
        {'recipe': 3, 'tags': [number('Breads')]},
        {'recipe': 4, 'tags': [number('Breads')]},
    ]
    reply.write_text(json.dumps({'suggestions': suggestions}), encoding='utf-8')
    server = start(model_reply=reply, claude_default=True, model_hold=hold)
    curd, mystery, bun, toast = make(server, CURD), make(server, MYSTERY), make(server, BUN), make(server, TOAST)

    page.goto(f'{server.url}/')
    expect(page.locator('section.shelf h2')).to_have_text(['Not sorted yet 4'])
    page.get_by_role('link', name='Suggest tags').click()
    expect(page.get_by_text('4 recipes have no type tag.')).to_be_visible()
    # Each reader has its button, the default first, with nothing to choose before: Claude's says where the recipes
    # go and what it costs, the local one that nothing leaves this PC.
    buttons = page.locator('.reader-row button')
    expect(buttons).to_have_text(['Suggest tags with Claude', 'Suggest tags with the local model'])
    expect(page.get_by_text('to Anthropic for')).to_be_visible()
    expect(page.get_by_text('Nothing leaves this PC')).to_be_visible()

    # 1. Start a run; the model on this PC holds its answer.
    hold.touch()
    page.get_by_role('button', name='Suggest tags with the local model').click()
    asking = page.get_by_text('Asking about 4 recipes… this can take several minutes.')
    expect(asking).to_be_visible()
    expect(page.get_by_role('button', name='Stop now')).to_be_visible()
    expect(page.locator('.reader-row button')).to_have_count(0)  # one run at a time

    # 2. Reload mid-run: the run goes on, on the server, and the page picks it up.
    page.reload()
    expect(asking).to_be_visible()
    expect(page.get_by_role('button', name='Stop now')).to_be_visible()
    assert server.api.get('/api/tag-suggestions/run').json()['state'] == 'running'

    # 3. Let it finish: the page, polling, shows its suggestions.
    hold.unlink()
    rows = page.locator('.suggest-list > li')
    expect(rows).to_have_count(4, timeout=20_000)
    expect(page.get_by_role('status').filter(has_text='Done.')).to_be_visible()
    expect(page.get_by_role('button', name='Stop now')).to_have_count(0)
    expect(rows.nth(0).locator('.chips li')).to_have_count(1)
    expect(rows.nth(0)).to_contain_text('Curds under Fillings')
    expect(rows.nth(1)).to_contain_text('The model suggested no tag for it.')
    # Every card fits a phone's 390 px: none is wider than the screen.
    assert page.evaluate('document.documentElement.scrollWidth') == 390
    assert tags(server, curd) == tags(server, mystery) == tags(server, bun) == tags(server, toast) == []

    # 4. Accept the curd's, choose one for the mystery, skip the bun; add them, then clear the toast's.
    rows.nth(0).get_by_role('checkbox', name='Add to this recipe').check()
    rows.nth(1).get_by_role('combobox').select_option(label='Sauces')
    rows.nth(2).get_by_role('button', name='Skip').click()
    expect(rows).to_have_count(3)
    expect(rows.nth(2).get_by_role('button', name='Skip')).to_be_focused()  # the toast's, next
    page.get_by_role('button', name='Add tags to 2 recipes').click()
    expect(page.get_by_text('Type tags added to 2 recipes.')).to_be_visible()
    expect(rows).to_have_count(1)
    expect(rows.nth(0)).to_contain_text(TOAST)
    page.once('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='Clear all').click()
    expect(rows).to_have_count(0)
    assert server.api.get('/api/tag-suggestions').json()['suggestions'] == []

    # 5. Read the tags back: over the API, on a recipe's page, and on the shelves.
    assert tags(server, curd) == ['Curds']
    assert tags(server, mystery) == ['Sauces']
    assert tags(server, bun) == tags(server, toast) == []
    page.get_by_role('link', name='See the shelves').click()
    expect(page.locator('section.shelf h2')).to_have_text(['Fillings 1', 'Sauces 1', 'Not sorted yet 2'])
    left = page.locator('section.shelf').last.locator('.shelf-card-title')
    expect(left).to_have_count(2)
    assert sorted(left.all_inner_texts()) == [BUN, TOAST]
    page.goto(f'{server.url}/recipes/{curd}')
    expect(page.get_by_role('list', name='Tags')).to_contain_text('Curds')
    # The two let go are asked about again in a new run: the estimate has them back.
    page.goto(f'{server.url}/suggest-tags')
    expect(page.get_by_text('2 recipes have no type tag.')).to_be_visible()
