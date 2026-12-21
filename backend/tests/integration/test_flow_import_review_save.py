"""Import → review → edit → save → read back (#222, inventory #1): the flow an edited amount once slipped through.

The server's draft becomes the save body here by the review form's own rule (web/src/recipe-form/draft.ts
`toRequest`): a line keeps the import's number only while its amount text is the one the import read; once the cook
edits the text, only the text is sent, for the server to read. The saved recipe is then read back the ways a cook
reads it: the stored recipe, its view, its scaled view, and search.
"""

import pytest
from flows import EGG, FLOUR, get, post, put, serve_page, texts

# An invented loaf with schema.org data: two lines, one step.
LOAF_PAGE = (
    b'<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"Recipe",'
    b'"name":"Invented almond loaf","recipeIngredient":["200 g flour","3 large eggs"],'
    b'"recipeInstructions":["Bake at 180\xc2\xb0C for 40 minutes."]}</script></head><body></body></html>'
)


@pytest.fixture
def job(app, client):
    """The loaf imported from its URL, in review."""
    app.state.fetch_page = serve_page(LOAF_PAGE)
    return post(client, '/api/imports/url', {'url': 'https://example.com/almond-loaf'})


def review_body(draft, lines):
    """The save body the review form builds from the draft: every field it carries, with the cook's lines."""
    return {
        'title': draft['title'],
        'source': draft['source'],
        'region': draft['region'],
        'region_inferred': draft['region_inferred'],
        'lines': lines,
        'steps': [{'text': step['text']} for step in draft['steps']],
    }


def form_line(draft_line, *, ingredient_id, quantity_text=None, unit='keep'):
    """One line as the form sends it: the import's number goes along only while the cook left its text alone."""
    text = draft_line['quantity_text'] if quantity_text is None else quantity_text
    line = {
        'quantity_text': text,
        'unit': draft_line['unit'] if unit == 'keep' else unit,
        'item_size': draft_line['item_size'],
        'ingredient_id': ingredient_id,
    }
    if text == draft_line['quantity_text'] and draft_line['quantity'] is not None:
        line['quantity'] = draft_line['quantity']
    return line


def test_the_draft_reads_the_pages_amounts(job):
    # What the cook reviews: 200 g of flour (only offered, never guessed) and 3 large eggs (matched).
    assert job['status'] == 'review'
    flour, eggs = job['draft']['lines']
    assert (flour['quantity_text'], flour['quantity'], flour['unit']) == ('200 g', 200, 'g')
    assert flour['ingredient_id'] is None
    assert flour['candidates'][0]['ingredient_id'] == FLOUR
    assert (eggs['quantity_text'], eggs['quantity'], eggs['unit'], eggs['item_size']) == ('3', 3, None, 'l')
    assert eggs['ingredient_id'] == EGG


def test_an_amount_edited_in_review_is_the_amount_saved_viewed_scaled_and_found(client, job):
    draft = job['draft']
    flour, eggs = draft['lines']
    # The cook picks the offered flour and changes 200 g to 250 g; the eggs are left as read.
    body = review_body(
        draft,
        [
            form_line(flour, ingredient_id=FLOUR, quantity_text='250 g'),
            form_line(eggs, ingredient_id=EGG),
        ],
    )
    assert 'quantity' not in body['lines'][0] and body['lines'][1]['quantity'] == 3

    recipe = post(client, f'/api/imports/{job["id"]}/save', body)

    # Stored: the typed text and the number read from it, not the import's 200.
    stored = get(client, f'/api/recipes/{recipe["id"]}')
    assert [(line['quantity_text'], line['quantity'], line['unit']) for line in stored['lines']] == [
        ('250 g', 250, 'g'),
        ('3', 3, None),
    ]
    assert [line['ingredient_id'] for line in stored['lines']] == [FLOUR, EGG]
    assert stored['title'] == 'Invented almond loaf'
    assert stored['source'] == 'https://example.com/almond-loaf'
    assert [step['text'] for step in stored['steps']] == ['Bake at 180°C for 40 minutes.']
    # The view as entered: 250 g, and a bare count of 3 eggs.
    view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered')
    assert [line['text'] for line in view['lines']] == ['250 g', '3']
    # Doubled: 250 g x 2 = 500 g; 3 eggs x 2 = 6.
    doubled = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered', factor=2)
    assert [line['text'] for line in doubled['lines']] == ['500 g', '6']
    scaled = get(client, f'/api/recipes/{recipe["id"]}/scaled', factor=2)
    assert [line['quantity'] for line in scaled['recipe']['lines']] == [500, 6]
    # Found by its title, and the import has left the review list but is kept, saved, with no draft.
    assert [hit['recipe_id'] for hit in get(client, '/api/search', q='almond')] == [recipe['id']]
    assert get(client, '/api/imports') == []
    saved = get(client, f'/api/imports/{job["id"]}')
    assert (saved['status'], saved['recipe_id'], saved['draft']) == ('saved', recipe['id'], None)


def test_a_bracketed_amount_typed_in_review_is_saved_in_its_unit(client, job):
    draft = job['draft']
    flour, eggs = draft['lines']
    # The cook rewrites the flour as a dual unit: "1½ cups (180 g)" in grams is stored as 180 g.
    body = review_body(
        draft,
        [
            form_line(flour, ingredient_id=FLOUR, quantity_text='1½ cups (180 g)'),
            form_line(eggs, ingredient_id=EGG),
        ],
    )
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)
    assert [(line['quantity'], line['unit']) for line in recipe['lines']] == [(180, 'g'), (3, None)]
    # 180 g x 1.5 = 270 g.
    view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered', factor=1.5)
    assert view['lines'][0]['text'] == '270 g'


def test_the_imports_old_number_beside_edited_text_is_refused_never_saved(client, job):
    # A client that kept the import's 200 beside the cook's "250 g" (the bug class behind #222): the server must
    # refuse the pair, not store either number silently.
    draft = job['draft']
    flour, eggs = draft['lines']
    stale = form_line(flour, ingredient_id=FLOUR, quantity_text='250 g') | {'quantity': 200}
    response = client.post(
        f'/api/imports/{job["id"]}/save', json=review_body(draft, [stale, form_line(eggs, ingredient_id=EGG)])
    )
    assert response.status_code == 422, response.text
    assert response.json()['detail'][0]['loc'][:4] == ['body', 'lines', 0, 'quantity_text']
    # Nothing saved; the import is still in review with its draft as read.
    assert get(client, '/api/recipes') == []
    still = get(client, f'/api/imports/{job["id"]}')
    assert still['status'] == 'review'
    assert still['draft']['lines'][0]['quantity_text'] == '200 g'


def test_review_progress_kept_on_the_server_reopens_with_the_cooks_edits(client, job):
    # The cook's edits put back as the draft (PUT /draft), then the import reopened: what they typed comes back.
    draft = job['draft']
    edited = draft | {'title': 'Almond loaf, less flour'}
    edited['lines'] = [draft['lines'][0] | {'quantity_text': '250 g', 'quantity': 250, 'ingredient_id': FLOUR}]
    edited['lines'] += draft['lines'][1:]
    put(client, f'/api/imports/{job["id"]}/draft', edited)

    reopened = get(client, f'/api/imports/{job["id"]}')['draft']
    assert reopened['title'] == 'Almond loaf, less flour'
    first = reopened['lines'][0]
    assert (first['quantity_text'], first['quantity'], first['ingredient_id']) == ('250 g', 250, FLOUR)
    # Saved from the reopened draft, text unchanged since: the number goes along and agrees.
    body = review_body(
        reopened,
        [form_line(first, ingredient_id=FLOUR), form_line(reopened['lines'][1], ingredient_id=EGG)],
    )
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)
    assert recipe['title'] == 'Almond loaf, less flour'
    assert [line['quantity'] for line in recipe['lines']] == [250, 3]


def test_typed_text_with_a_range_is_saved_and_scales_as_a_range(client):
    # Typed text, read by the server, reviewed unchanged: "2-3 tbsp" is a range ending at 3.
    text = 'Invented honey glaze\n\nIngredients\n2-3 tbsp honey\n100 g butter\n\nMethod\nMelt together.\n'
    job = post(client, '/api/imports/text', {'text': text})
    honey, butter = job['draft']['lines']
    # No region named in the text: a tablespoon reads as the US one.
    assert (honey['quantity'], honey['unit']) == (3, 'us_tbsp')
    assert (butter['quantity'], butter['unit']) == (100, 'g')
    honey_id = post(client, '/api/ingredients', {'name': 'Invented clover honey'})['id']
    butter_id = post(client, '/api/ingredients', {'name': 'Invented cultured butter'})['id']
    body = review_body(
        job['draft'],
        [form_line(honey, ingredient_id=honey_id), form_line(butter, ingredient_id=butter_id)],
    )
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)
    # Stored as typed and read: the range's end, 3 tbsp.
    assert [(line['quantity_text'], line['quantity']) for line in recipe['lines']] == [
        (honey['quantity_text'], 3),
        ('100 g', 100),
    ]
    # Doubled as entered: 2-3 tbsp x 2 = 4–6 tbsp; 100 g x 2 = 200 g.
    view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered', factor=2)
    assert texts(view) == [('Invented clover honey', '4–6 tbsp'), ('Invented cultured butter', '200 g')]
    assert [hit['recipe_id'] for hit in get(client, '/api/search', q='glaze')] == [recipe['id']]
