"""Import a French page → read it with the model, translating (on by default) → the review says what it was
translated from, linking to the original → save → the recipe reads in English, with no trace of the note (#294).

The page is `pages/gateau-card.html`, an invented French card; the model is mocked at the `Extractor`
(`serve_app.InventedModel`), answering as a translating model is told to: English words, the card's own numbers and
units, and the language it read. Every recipe is invented, and nothing is sent anywhere.
"""

import json
import re

from playwright.sync_api import Page, expect

from recipe_page import set_units

ID = '[0-9a-f-]{36}'

# In the shape `model_draft.TRANSLATING_OUTPUT_SCHEMA` asks for.
HONEY_CAKE = {
    'kind': 'recipe',
    'variant_of': None,
    'title': 'Invented butter cake',
    'description': None,
    'yield_text': None,
    'servings_text': None,
    'work_time_min': None,
    'total_time_min': None,
    'tin_size': None,
    'ingredient_groups': [{'label': None, 'lines': ['200 g all-purpose flour', '3 eggs', '100 g butter']}],
    'steps': ['Preheat the oven.', 'Mix everything and bake for 40 minutes.'],
    'notes': None,
    'changes': [],
    'starts_before_document': False,
    'continues_after_document': False,
    'unsure': [],
    'step_uses': [],
}


def test_a_french_page_read_by_the_model_is_reviewed_and_saved_in_english(page: Page, start, tmp_path):
    reply = tmp_path / 'reply.json'
    reply.write_text(json.dumps({'recipes': [HONEY_CAKE], 'source_language': 'French'}), encoding='utf-8')
    server = start(model_reply=reply)
    assert server.api.get('/api/settings/translate-imports').json() == {'on': True}  # the default

    page.goto(f'{server.url}/imports')
    page.get_by_label('Address of the page').fill('https://recipes.example/gateau-card')
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    import_id = page.url.rsplit('/', 1)[1]
    # Drafted from the page's recipe data by our own code: in French, and the page says only the model translates.
    expect(page.get_by_label('Title', exact=True)).to_have_value('Gâteau inventé au beurre')
    expect(page.get_by_text('Drafted without the model, so it is not translated into English.')).to_be_visible()
    expect(page.get_by_text(re.compile('Translated from'))).to_have_count(0)

    page.once('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='Read again with the local model').click()
    expect(page.get_by_label('Title', exact=True)).to_have_value('Invented butter cake', timeout=20_000)

    note = page.get_by_text(re.compile('^Translated from French'))
    expect(note).to_have_text('Translated from French — check names and amounts against the original.')
    original = note.get_by_role('link', name='the original')
    expect(original).to_have_attribute('href', f'/api/imports/{import_id}/original')
    expect(page.get_by_text('Drafted without the model')).to_have_count(0)

    # Every line matched the seeded catalogue (flour, eggs, butter): the cook saves it as read.
    page.get_by_role('button', name='Save recipe').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'), timeout=20_000)
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented butter cake')
    set_units(page, 'As entered')
    lines = page.locator('section.ingredients li.line')
    expect(lines).to_have_count(3)
    expect(lines.nth(0)).to_contain_text('200 g')
    expect(lines.nth(2)).to_contain_text('100 g')
    expect(page.get_by_text('Preheat the oven.')).to_be_visible()
    expect(page.get_by_text(re.compile('French'))).to_have_count(0)

    # And the server holds what the page shows: the English recipe, the note nowhere in it.
    [listed] = server.api.get('/api/recipes').json()
    recipe = server.api.get(f'/api/recipes/{listed["id"]}').json()
    assert recipe['title'] == 'Invented butter cake'
    assert 'French' not in json.dumps(recipe)
    assert server.api.get('/api/imports').json() == []
