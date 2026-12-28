"""Import → review → edit → save → read back (#222, inventory #1): the flow an edited amount once slipped through.

The server's draft becomes the save body here by the review form's own rule (web/src/recipe-form/draft.ts
`toRequest`): a line keeps the import's number only while its amount text is the one the import read; once the cook
edits the text, only the text is sent, for the server to read. The saved recipe is then read back the ways a cook
reads it: the stored recipe, its view, its scaled view, and search.
"""

import io
import re
from functools import partial

import pytest
import reading
from flows import EGG, FLOUR, form_line, get, post, put, review_body, serve_image, serve_page, shown_amount, texts
from images import encode
from model_fakes import FakeExtractor, OnlyReader, card, ok
from PIL import Image

from recipeasy.fetcher import FetchError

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


def test_the_draft_reads_the_pages_amounts(job):
    # What the cook reviews: 200 g of flour (only offered, never guessed) and 3 large eggs (matched).
    assert job['status'] == 'review'
    flour, eggs = job['draft']['lines']
    assert (flour['quantity_text'], flour['quantity'], flour['unit']) == ('200 g', 200, 'g')
    assert flour['ingredient_id'] is None
    assert flour['candidates'][0]['ingredient_id'] == FLOUR
    assert (eggs['quantity_text'], eggs['quantity'], eggs['unit'], eggs['item_size']) == ('3', 3, None, 'l')
    assert eggs['ingredient_id'] == EGG


def test_the_review_opens_a_page_with_no_readable_text(client, job):
    # #241: the loaf page has no title and an empty body, so the review's original is an empty text, typed as text
    # (the web client once read the empty body as `{}` and the review failed to render).
    review = get(client, f'/api/imports/{job["id"]}')
    assert review['status'] == 'review' and review['draft']['title'] == 'Invented almond loaf'
    original = client.get(f'/api/imports/{job["id"]}/text')
    assert original.status_code == 200
    assert original.headers['content-type'] == 'text/plain; charset=utf-8'
    assert original.text == ''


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


def progress_line(draft_line, *, ingredient_id, quantity_text, checked):
    """A line of the draft the review's "save progress" puts back (web/src/import-review/review.ts `progressDraft`).

    Its amount and pick are what `toRequest` would send: an edited amount goes without a number. `checked` names
    the parts the cook confirmed or changed.
    """
    sent = form_line(draft_line, ingredient_id=ingredient_id, quantity_text=quantity_text)
    return draft_line | {
        'quantity_text': sent['quantity_text'],
        'quantity': sent.get('quantity'),
        'ingredient_id': ingredient_id,
        'checked': checked,
    }


def test_review_progress_kept_on_the_server_reopens_with_the_cooks_edits_and_saves_them(client, job, data_dir):
    # The cook adds a photo of the loaf (#220), saved with the import at once.
    loaf = encode(Image.new('RGB', (80, 60), (190, 140, 80)), 'JPEG')
    added = client.put(f'/api/imports/{job["id"]}/photo', files={'file': ('loaf.jpg', loaf, 'image/jpeg')})
    assert added.status_code == 200, added.text
    photo_url = added.json()['photo_url']
    # The cook retitles the loaf, picks the flour and types 250 g, then saves progress (PUT /draft) and leaves.
    draft = job['draft']
    flour, eggs = draft['lines']
    edited = draft | {'title': 'Almond loaf, less flour', 'checked': ['title']}
    # Changing the amount checks its quantity; picking the flour checks its name and ingredient.
    edited['lines'] = [
        progress_line(flour, ingredient_id=FLOUR, quantity_text='250 g', checked=['quantity', 'name', 'ingredient']),
        eggs,
    ]
    put(client, f'/api/imports/{job["id"]}/draft', edited)

    back = get(client, f'/api/imports/{job["id"]}')
    assert back['photo_url'] == photo_url  # saving progress kept the photo
    reopened = back['draft']
    assert (reopened['title'], reopened['checked']) == ('Almond loaf, less flour', ['title'])
    first = reopened['lines'][0]
    # The typed text, no number beside it (the server reads it at save), the pick and the cook's checks.
    assert (first['quantity_text'], first['quantity'], first['ingredient_id']) == ('250 g', None, FLOUR)
    assert first['checked'] == ['quantity', 'name', 'ingredient']
    assert reopened['lines'][1]['quantity'] == 3  # the untouched eggs keep the import's number

    # Saved from the reopened draft: the flour has no number to send, so only "250 g" goes, read as 250.
    body = review_body(
        reopened, [form_line(first, ingredient_id=FLOUR), form_line(reopened['lines'][1], ingredient_id=EGG)]
    )
    assert 'quantity' not in body['lines'][0]
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)
    assert recipe['title'] == 'Almond loaf, less flour'
    assert [(line['quantity_text'], line['quantity']) for line in recipe['lines']] == [('250 g', 250), ('3', 3)]
    view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered')
    assert [line['text'] for line in view['lines']] == ['250 g', '3']
    # The photo is the recipe's now: the same file, under the recipe's URL, and the import holds none.
    version = photo_url.rsplit('v=', 1)[1]
    assert recipe['photo_url'] == f'/api/recipes/{recipe["id"]}/photo?v={version}'
    assert view['photo_url'] == recipe['photo_url']
    assert client.get(recipe['photo_url']).status_code == 200
    assert [p.stem for p in (data_dir / 'photos').iterdir()] == [version]
    assert get(client, f'/api/imports/{job["id"]}')['photo_url'] is None


def test_the_pages_own_photo_is_offered_and_once_accepted_saved_with_the_recipe(app, client, data_dir):
    # The page names its photo (schema.org "image"); capture fetches it through the same fetcher's rules (#220).
    page = LOAF_PAGE.replace(b'"name":', b'"image":"https://cdn.example.com/loaf.jpg","name":')
    app.state.fetch_page = serve_page(page)
    app.state.fetch_image = serve_image(encode(Image.new('RGB', (90, 60), (200, 150, 90)), 'JPEG'))
    job = post(client, '/api/imports/url', {'url': 'https://example.com/almond-loaf'})
    # Offered, never applied: the import has no photo until the cook says so.
    assert job['draft']['image_url'] == 'https://cdn.example.com/loaf.jpg'
    assert job['photo_url'] is None and job['suggested_photo_note'] is None
    offered = job['suggested_photo_url']
    assert client.get(offered).status_code == 200
    version = offered.rsplit('v=', 1)[1]

    # "Use this photo": it becomes the import's photo, the same file.
    accepted = post(client, f'/api/imports/{job["id"]}/suggested-photo/accept', None, status=200)
    assert accepted['photo_url'] == f'/api/imports/{job["id"]}/photo?v={version}'
    assert accepted['suggested_photo_url'] is None

    flour, eggs = job['draft']['lines']
    body = review_body(job['draft'], [form_line(flour, ingredient_id=FLOUR), form_line(eggs, ingredient_id=EGG)])
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)
    assert recipe['photo_url'] == f'/api/recipes/{recipe["id"]}/photo?v={version}'
    assert get(client, f'/api/recipes/{recipe["id"]}/view')['photo_url'] == recipe['photo_url']
    with Image.open(io.BytesIO(client.get(recipe['photo_url']).content)) as saved:
        assert saved.size == (90, 60)
    assert [p.stem for p in (data_dir / 'photos').iterdir()] == [version]


# Two invented pages with no recipe data, in the shapes real ones have (#433). A blog's: its photo in og:image, and in
# its article's data by reference.
BLOG_PAGE = """<html><head><meta property="og:image" content="https://cdn.example.com/honey-slice.jpg" />
<script type="application/ld+json">{"@context": "https://schema.org", "@graph": [
{"@type": "Article", "headline": "Invented honey slice", "image": {"@id": "https://example.com/slice#primaryimage"}},
{"@type": "ImageObject", "@id": "https://example.com/slice#primaryimage", "url": "https://cdn.example.com/graph.jpg"}
]}</script></head><body><h1>Invented honey slice</h1><img src="/lead.jpg"><h2>Ingredients</h2>
<ul><li>200 g flour</li><li>3 eggs</li><li>100 g honey</li></ul>
<h2>Method</h2><ol><li>Whisk the eggs and honey.</li><li>Fold in the flour and bake.</li></ol></body></html>"""
# A news site's, in Hebrew: og:image without an address, none in its data, its photos only in the article. The rules
# find no recipe in it, so only a model drafts it.
NEWS_PAGE = """<html><head><meta property="og:image" data-next-head=""/><meta name="twitter:image" data-next-head=""/>
<script type="application/ld+json">{"@context": "https://schema.org", "@type": "NewsArticle",
"headline": "עוגת דבש מומצאת"}</script></head><body><img src="/masthead.png"><h1>עוגת דבש מומצאת</h1>
<p>עוגה פשוטה שהמצאנו לבדיקה.</p><img src="/icon.png" width="24" height="24"><img src="/images/cake.jpg">
<p>מערבבים הכול ואופים.</p><img src="/images/slice.jpg"></body></html>"""


def photo_fetcher(asked, fail=False):
    """`serve_image`, noting each address asked for in `asked`; with `fail`, a site that has no photo."""
    serve = serve_image(encode(Image.new('RGB', (90, 60), (200, 150, 90)), 'JPEG'))

    def fetch(url):
        asked.append(url)
        if fail:
            raise FetchError('the site answered with status 404')
        return serve(url)

    return fetch


@pytest.mark.parametrize(
    ('page', 'photo', 'drafted'),
    [
        (BLOG_PAGE, 'https://cdn.example.com/honey-slice.jpg', True),
        (NEWS_PAGE, 'https://example.com/images/cake.jpg', False),
    ],
    ids=['blog', 'news'],
)
def test_a_page_without_recipe_data_offers_its_photo_and_a_model_reading_keeps_it(
    app, client, data_dir, page, photo, drafted
):
    asked = []
    app.state.fetch_page = serve_page(page.encode())
    app.state.fetch_image = photo_fetcher(asked)
    app.state.readers = OnlyReader(FakeExtractor(replies=[ok(card())]))

    job = post(client, '/api/imports/url', {'url': 'https://example.com/slice'})

    assert asked == [photo]
    assert (job['draft'] is not None) == drafted
    assert job['photo_url'] is None and job['suggested_photo_note'] is None
    offered = job['suggested_photo_url']
    with Image.open(io.BytesIO(client.get(offered).content)) as shown:
        assert shown.size == (90, 60)

    # Read with a model (which translates it): the draft is replaced, the photo is still offered, and saved once used.
    read = reading.read(client, f'/api/imports/{job["id"]}/extract?reader=anthropic&replace=true')
    assert read['draft']['title'] == 'Invented honey cake'
    assert (read['suggested_photo_url'], read['suggested_photo_note']) == (offered, None)
    assert asked == [photo]  # not fetched again
    post(client, f'/api/imports/{job["id"]}/suggested-photo/accept', None, status=200)
    flour, eggs, _ = read['draft']['lines']
    body = review_body(read['draft'], [form_line(flour, ingredient_id=FLOUR), form_line(eggs, ingredient_id=EGG)])
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)
    version = offered.rsplit('v=', 1)[1]
    assert get(client, f'/api/recipes/{recipe["id"]}/view')['photo_url'].endswith(f'v={version}')
    assert [p.stem for p in (data_dir / 'photos').iterdir()] == [version]


def test_a_page_without_any_photo_offers_none_and_says_nothing(app, client):
    asked = []
    app.state.fetch_page = serve_page(re.sub('<img[^>]*>', '', NEWS_PAGE).encode())
    app.state.fetch_image = photo_fetcher(asked)
    job = post(client, '/api/imports/url', {'url': 'https://example.com/slice'})
    assert asked == [] and job['status'] == 'review'
    assert (job['suggested_photo_url'], job['suggested_photo_note']) == (None, None)


def test_a_photo_a_page_without_recipe_data_fails_to_give_leaves_a_note(app, client):
    app.state.fetch_page = serve_page(BLOG_PAGE.encode())
    app.state.fetch_image = photo_fetcher([], fail=True)
    job = post(client, '/api/imports/url', {'url': 'https://example.com/slice'})
    assert job['status'] == 'review' and job['draft']['title'] == 'Invented honey slice'
    assert job['suggested_photo_url'] is None
    assert job['suggested_photo_note'] == (
        "The page's own photo could not be offered: the site answered with status 404."
    )


def test_a_draft_holding_a_stale_number_beside_edited_text_still_cannot_save_it(client, job):
    # PUT /draft keeps what it is given, even "250 g" beside the import's 200 (no client writes that today). The
    # guard is the save: the form would send that pair, and the server refuses it, so 200 is never stored.
    draft = job['draft']
    flour, eggs = draft['lines']
    stale = draft | {'lines': [flour | {'quantity_text': '250 g', 'ingredient_id': FLOUR}, eggs]}
    put(client, f'/api/imports/{job["id"]}/draft', stale)
    first = get(client, f'/api/imports/{job["id"]}')['draft']['lines'][0]
    assert (first['quantity_text'], first['quantity']) == ('250 g', 200)

    body = review_body(draft, [form_line(first, ingredient_id=FLOUR), form_line(eggs, ingredient_id=EGG)])
    assert body['lines'][0]['quantity'] == 200  # text unchanged since the draft was loaded: the number goes along
    response = client.post(f'/api/imports/{job["id"]}/save', json=body)
    assert response.status_code == 422, response.text
    assert get(client, '/api/recipes') == []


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
        ('2-3 tbsp', 3),
        ('100 g', 100),
    ]
    # Doubled as entered: 2-3 tbsp x 2 = 4–6 tbsp; 100 g x 2 = 200 g.
    view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered', factor=2)
    assert texts(view) == [('Invented clover honey', '4–6 tbsp'), ('Invented cultured butter', '200 g')]
    assert [hit['recipe_id'] for hit in get(client, '/api/search', q='glaze')] == [recipe['id']]


# ---- a dual-unit amount, "Salt 1/2 tsp (3g)": the precise 3 g is kept through review and save ----

SALT_BREAD = 'Invented salt bread\n\nIngredients\nSalt 1/2 tsp (3g)\nStrong flour 500 g\n\nMethod\nMix and bake.\n'


@pytest.fixture
def salt_bread(client):
    """The bread typed in and imported, its salt line as the parser drafts it, and a salt to pick for it."""
    job = post(client, '/api/imports/text', {'text': SALT_BREAD})
    salt = job['draft']['lines'][0]
    # The parser keeps the bracketed 3 g in g, where the text's leading number is 1/2: the precise measure.
    assert (salt['quantity_text'], salt['quantity'], salt['unit'], salt['amount_in_brackets']) == (
        '1/2 tsp (3g)',
        3,
        'g',
        True,
    )
    salt_id = post(client, '/api/ingredients', {'name': 'Invented flaky salt'})['id']
    return job, salt_id


def save_salt(client, salt_bread, quantity_text=None):
    job, salt_id = salt_bread
    salt, flour = job['draft']['lines']
    body = review_body(
        job['draft'],
        [form_line(salt, ingredient_id=salt_id, quantity_text=quantity_text), form_line(flour, ingredient_id=FLOUR)],
    )
    return client.post(f'/api/imports/{job["id"]}/save', json=body)


def test_a_dual_unit_amount_left_as_shown_saves_its_precise_measure(client, salt_bread):
    # The review shows the salt as 3 (g), the original text as a note; saved untouched, it is 3 g.
    assert shown_amount(salt_bread[0]['draft']['lines'][0]) == '3'
    response = save_salt(client, salt_bread)
    assert response.status_code == 201, response.text
    recipe = response.json()
    assert [(line['quantity_text'], line['quantity'], line['unit']) for line in recipe['lines']] == [
        ('3', 3, 'g'),
        ('500 g', 500, 'g'),
    ]
    # Doubled: 3 g x 2 = 6 g, never 1 g from half a gram doubled.
    view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered', factor=2)
    assert texts(view)[0] == ('Invented flaky salt', '6 g')


def test_a_dual_unit_amount_retyped_with_its_bracket_saves_the_bracketed_grams(client, salt_bread):
    # The cook types the original back with a space: only the text goes, read in g as the bracketed 3, not the 1/2.
    response = save_salt(client, salt_bread, '1/2 tsp (3 g)')
    assert response.status_code == 201, response.text
    assert [(line['quantity_text'], line['quantity'], line['unit']) for line in response.json()['lines']] == [
        ('1/2 tsp (3 g)', 3, 'g'),
        ('500 g', 500, 'g'),
    ]


def test_a_dual_unit_amount_edited_to_another_unit_is_refused_never_half_a_gram(client, salt_bread):
    # "1/2 tsp" alone in g would be 0.5 g: the save refuses it on the amount, and nothing is stored.
    response = save_salt(client, salt_bread, '1/2 tsp')
    assert response.status_code == 422, response.text
    assert response.json()['detail'][0]['loc'] == ['body', 'lines', 0, 'quantity_text']
    assert get(client, '/api/recipes') == []
    assert get(client, f'/api/imports/{salt_bread[0]["id"]}')['status'] == 'review'


def test_french_spoons_are_saved_and_shown_as_spoons_never_cups(client):
    # #296: "c. à soupe" was read as a US cup, 16 times too much.
    text = (
        'Invented honey biscuits\n\nIngredients\n200 g de farine\n4 c. à soupe de miel\n1 tasse de lait\n\n'
        'Method\nMix and bake.\n'
    )
    job = post(client, '/api/imports/text', {'text': text})
    flour, honey, milk = job['draft']['lines']
    # A cuillère à soupe is 15 ml; a tasse has no single size, so it stays the cook's word.
    assert (honey['quantity_text'], honey['quantity'], honey['name']) == ('4 c. à soupe', 4, 'miel')
    assert (milk['quantity_text'], milk['quantity'], milk['unit'], milk['name']) == ('1 tasse', 1, 'tasse', 'lait')

    # The honey weighs 1.5 g/ml, by its label.
    honey_id = post(client, '/api/ingredients', {'name': 'Invented miel', 'density_g_per_ml': 1.5})['id']
    milk_id = post(client, '/api/ingredients', {'name': 'Invented lait'})['id']
    body = review_body(
        job['draft'],
        [
            form_line(flour, ingredient_id=FLOUR),
            form_line(honey, ingredient_id=honey_id),
            form_line(milk, ingredient_id=milk_id),
        ],
    )
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)
    assert recipe['region'] == 'eu'  # the grams say so; the spoons are no US clue against it

    # The review sends the number beside its unit menu, so the page reads "4 tbsp", a cook's word for 15 ml.
    # 4 x 15 ml = 60 ml, and 60 ml x 1.5 g/ml = 90 g.
    view = partial(get, client, f'/api/recipes/{recipe["id"]}/view')
    assert [line['text'] for line in view(units='as_entered')['lines']] == ['200 g', '4 tbsp', '1 tasse']
    assert [line['text'] for line in view(units='metric_volume')['lines']][1] == '60 ml'
    assert [line['text'] for line in view(units='metric_weight')['lines']][1] == '90 g'
    assert [line['text'] for line in view(units='as_entered', factor=2)['lines']][1] == '8 tbsp'


# ---- the article's introduction (#311) ----

# An invented article above its recipe data: a byline and a newsletter prompt between the two paragraphs, which the
# introduction leaves out, and recipe data with only a short summary of its own.
INTRO_FIRST = 'We made this cake for a picnic that was rained off, and ate it under the kitchen table instead.'
INTRO_SECOND = 'The almonds keep it moist for days, if it lasts that long.'
CAKE_PAGE = (
    '<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"Recipe",'
    '"name":"Invented picnic cake","description":"An easy almond cake.","recipeIngredient":["200 g flour",'
    '"3 large eggs"],"recipeInstructions":["Bake at 180°C for 40 minutes."]}</script></head><body><article>'
    '<h1>Invented picnic cake</h1><p>By Test Baker</p>'
    f'<p>{INTRO_FIRST}</p><p>Join our newsletter for a new cake every week.</p><p>{INTRO_SECOND}</p>'
    '<h2>Ingredients</h2><ul><li>200 g flour</li><li>3 large eggs</li></ul></article></body></html>'
).encode()


def test_the_article_introduction_used_in_review_is_the_description_saved_and_found(app, client):
    app.state.fetch_page = serve_page(CAKE_PAGE)
    job = post(client, '/api/imports/url', {'url': 'https://example.com/picnic-cake'})
    draft = job['draft']
    # The review starts from the recipe data's own description, as sure as ever, with the introduction offered.
    assert draft['description'] == 'An easy almond cake.'
    assert 'description' not in draft['confidence']
    offered = get(client, f'/api/imports/{job["id"]}/introduction')
    assert offered == {'introduction': f'{INTRO_FIRST}\n\n{INTRO_SECOND}', 'description': 'An easy almond cake.'}
    offered = offered['introduction']

    # The cook takes it and saves the draft; reopened, the data's own description is still there to go back to.
    put(client, f'/api/imports/{job["id"]}/draft', draft | {'description': offered})
    assert get(client, f'/api/imports/{job["id"]}')['draft']['description'] == offered
    assert get(client, f'/api/imports/{job["id"]}/introduction')['description'] == 'An easy almond cake.'

    # The cook picks the flour, and saves.
    flour, eggs = draft['lines']
    body = review_body(
        draft, [form_line(flour, ingredient_id=FLOUR), form_line(eggs, ingredient_id=EGG)], description=offered
    )
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)

    # The recipe page shows the introduction, paragraphs and all, and search finds a word only it has.
    stored = get(client, f'/api/recipes/{recipe["id"]}')
    assert stored['description'] == f'{INTRO_FIRST}\n\n{INTRO_SECOND}'
    assert get(client, f'/api/recipes/{recipe["id"]}/view')['description'] == stored['description']
    assert [hit['recipe_id'] for hit in get(client, '/api/search', q='picnic')] == [recipe['id']]
    assert [hit['recipe_id'] for hit in get(client, '/api/search', q='moist')] == [recipe['id']]


def test_with_no_description_in_the_data_the_introduction_is_filled_in_and_saved_as_checked(app, client):
    app.state.fetch_page = serve_page(CAKE_PAGE.replace(b'"description":"An easy almond cake.",', b''))
    job = post(client, '/api/imports/url', {'url': 'https://example.com/picnic-cake'})
    draft = job['draft']
    # Filled in, marked unsure for the cook to check: medium, so it never stands in the way of saving.
    assert (draft['description'], draft['confidence']['description']) == (f'{INTRO_FIRST}\n\n{INTRO_SECOND}', 'medium')
    flour, eggs = draft['lines']
    body = review_body(draft, [form_line(flour, ingredient_id=FLOUR), form_line(eggs, ingredient_id=EGG)])
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)
    assert get(client, f'/api/recipes/{recipe["id"]}')['description'] == f'{INTRO_FIRST}\n\n{INTRO_SECOND}'
