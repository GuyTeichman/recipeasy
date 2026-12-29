"""The Untagged shelf → ask the model for type tags → tick, change and skip → the recipes on their shelves (#288).

A fresh install has the starter taxonomy. Three invented recipes have no type tag. Claude is the default reader, as on
the author's install, and the model on this PC (`serve_app.InventedModel`) is offered beside it with a button of its
own (#577); it answers with the numbers a call gives: recipes by title, type tags by name. Driven at phone size; what
was stored is read back over the API.
"""

import json

from playwright.sync_api import Page, expect
from recipeasy.domain.names import name_key
from recipeasy.starter_tags import STARTER_TAGS

CURD, MYSTERY, TOAST = 'Invented lemon curd', 'Invented mystery', 'Invented toast'
NAMES = sorted((tag.name for tag in STARTER_TAGS), key=name_key)


def number(tag: str) -> int:
    return NAMES.index(tag) + 1


def make(server, title):
    response = server.api.post('/api/recipes', json={'title': title, 'steps': [{'text': 'Mix.'}]})
    assert response.status_code == 201, response.text
    return response.json()['id']


def tags(server, recipe_id):
    return sorted(tag['name'] for tag in server.api.get(f'/api/recipes/{recipe_id}').json()['tags'])


def test_suggested_tags_are_reviewed_and_put_recipes_on_their_shelves(page: Page, start, tmp_path):
    reply = tmp_path / 'reply.json'
    suggestions = [
        # The curd's own tag and the one above it, which goes; a tag that does not exist, for the mystery.
        {'recipe': 1, 'tags': [number('Fillings'), number('Curds')]},
        {'recipe': 2, 'tags': [9999]},
        {'recipe': 3, 'tags': [number('Breads')]},
    ]
    reply.write_text(json.dumps({'suggestions': suggestions}), encoding='utf-8')
    server = start(model_reply=reply, claude_default=True)
    curd, mystery, toast = make(server, CURD), make(server, MYSTERY), make(server, TOAST)

    page.goto(f'{server.url}/')
    expect(page.locator('section.shelf h2')).to_have_text(['Not sorted yet 3'])
    page.get_by_role('link', name='Suggest tags').click()
    expect(page.get_by_text('3 recipes have no type tag.')).to_be_visible()
    # Each reader has its button, the default first, with nothing to choose before: Claude's says where the recipes
    # go and what it costs, the local one that nothing leaves this PC.
    buttons = page.locator('.reader-row button')
    expect(buttons).to_have_text(['Suggest tags with Claude', 'Suggest tags with the local model'])
    expect(page.get_by_text('to Anthropic for')).to_be_visible()
    expect(page.get_by_text('Nothing leaves this PC')).to_be_visible()
    page.get_by_role('button', name='Suggest tags with the local model').click()

    rows = page.locator('.suggest-list > li')
    expect(rows).to_have_count(3)
    # The button pressed is gone: the focus is on what came of it, not lost at the top of the page.
    expect(page.get_by_role('heading', name='To review (3)')).to_be_focused()
    expect(rows.nth(0).locator('.chips li')).to_have_count(1)
    expect(rows.nth(0)).to_contain_text('Curds under Fillings')
    expect(rows.nth(1)).to_contain_text('The model suggested no tag for it.')
    # Every card fits a phone's 390 px: none is wider than the screen.
    assert page.evaluate('document.documentElement.scrollWidth') == 390
    assert tags(server, curd) == tags(server, mystery) == tags(server, toast) == []

    # Accept the curd's, choose one for the mystery, skip the toast.
    rows.nth(0).get_by_role('checkbox', name='Add to this recipe').check()
    rows.nth(1).get_by_role('combobox').select_option(label='Sauces')
    rows.nth(2).get_by_role('button', name='Skip').click()
    expect(rows.nth(1).get_by_role('button', name='Skip')).to_be_focused()
    page.get_by_role('button', name='Add tags to 2 recipes').click()
    expect(page.get_by_text('Type tags added to 2 recipes.')).to_be_visible()
    expect(page.get_by_role('heading', name='Suggest type tags')).to_be_focused()
    assert tags(server, curd) == ['Curds']
    assert tags(server, mystery) == ['Sauces']
    assert tags(server, toast) == []

    page.get_by_role('link', name='See the shelves').click()
    expect(page.locator('section.shelf h2')).to_have_text(['Fillings 1', 'Sauces 1', 'Not sorted yet 1'])
    expect(page.locator('section.shelf').last.locator('.shelf-card-title')).to_have_text([TOAST])
