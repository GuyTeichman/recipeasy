"""A scanned page with step photos → model reading → photos offered on their steps → accepted → saved on the recipe's
steps (#310); the same for a variant, which can keep none, for a page read again, and for a web page whose article
shows them.

The model is `model_fakes.FakeExtractor` at the provider interface, and web pages come from the real fetcher over a mock
transport; nothing is sent anywhere. Pages are drawn or written here, each photo one plain colour, so a crop's
expected pixels are known from the drawing alone.
"""

import io
from functools import partial

import httpx
import pytest
from flows import PUBLIC, get, post, put, review_body, serve_page
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes, step_photo
from PIL import Image

from recipeasy.fetcher import FetchLimits, fetch_image

RED, GREEN, BLUE, YELLOW = (220, 30, 30), (30, 180, 30), (30, 30, 220), (230, 220, 30)
WHITE = (255, 255, 255)
# Where each photo lies on the 400 x 600 page, in its own pixels: (left, top, right, bottom). Red is the dish.
PLACES = {RED: (0, 0, 400, 200), GREEN: (20, 300, 140, 400), BLUE: (160, 300, 240, 400), YELLOW: (260, 300, 380, 440)}


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.readers = OnlyReader(fake)
    return fake


def page() -> bytes:
    """A white page with the four photos drawn on it, as PNG."""
    image = Image.new('RGB', (400, 600), WHITE)
    for colour, place in PLACES.items():
        image.paste(colour, place)
    return encode(image, 'PNG')


def box(colour, **fields) -> dict:
    """The photo's box as the model gives it, having seen the page at half size, 200 x 300."""
    left, top, right, bottom = (edge // 2 for edge in PLACES[colour])
    return {'page': 1, 'width': 200, 'height': 300, 'left': left, 'top': top, 'right': right, 'bottom': bottom} | fields


# Step 0 cites two photos; step 1 has one the model paired by its look alone.
READING = CARD | {
    'photo': box(RED),
    'step_photos': [
        step_photo(box(BLUE), 0),
        step_photo(box(GREEN), 0),
        step_photo(box(YELLOW), 1, best_guess=True),
    ],
}


def upload(client) -> dict:
    response = client.post('/api/imports/file', files={'file': ('page.png', page(), 'image/png')})
    assert response.status_code == 201, response.text
    return response.json()


def look(client, url) -> tuple[tuple[int, int], tuple[int, int, int]]:
    """A served photo's size and its one colour; a crop holding a second colour fails here."""
    response = client.get(url)
    assert response.status_code == 200, response.text
    with Image.open(io.BytesIO(response.content)) as image:
        [(_, colour)] = image.convert('RGB').getcolors()
        return image.size, colour


def on_steps(job) -> list[list[dict]]:
    """The import's step photos as its draft places them."""
    by_id = {photo['id']: photo for photo in job['step_photos']}
    return [[by_id[photo_id] for photo_id in step['photos']] for step in job['draft']['steps']]


def files(data_dir) -> set[str]:
    folder = data_dir / 'photos'
    return {path.name for path in folder.iterdir()} if folder.exists() else set()


def file_of(url) -> str:
    return url.rsplit('v=', 1)[1] + '.png'


def body_of(job) -> dict:
    """The save body the review builds, each step naming the photos on it."""
    body = review_body(job['draft'], [])
    for step, drafted in zip(body['steps'], job['draft']['steps'], strict=True):
        step['photos'] = drafted['photos']
    return body


def test_photos_offered_accepted_moved_and_saved_are_the_recipes_step_photos(client, extractor, data_dir):
    extractor.replies = [ok(recipes(READING))]
    job = post(client, f'/api/imports/{upload(client)["id"]}/extract?reader=anthropic', None, status=200)

    first, second = on_steps(job)
    # Each cut is exactly the photo as drawn: blue is 80 x 100, green 120 x 100, yellow 120 x 140.
    assert [look(client, photo['url']) for photo in first] == [((80, 100), BLUE), ((120, 100), GREEN)]
    assert [look(client, photo['url']) for photo in second] == [((120, 140), YELLOW)]
    assert [(p['best_guess'], p['accepted']) for p in first + second] == [(False, False), (False, False), (True, False)]
    assert look(client, job['suggested_photo_url']) == ((400, 200), RED)  # the dish, offered apart
    blue, green, yellow = (file_of(photo['url']) for photo in first + second)
    assert files(data_dir) == {blue, green, yellow, file_of(job['suggested_photo_url'])}

    # The cook uses blue and yellow, and moves blue to the second step, after yellow.
    base = f'/api/imports/{job["id"]}'
    post(client, f'{base}/step-photos/{first[0]["id"]}/accept', None, status=200)
    job = post(client, f'{base}/step-photos/{second[0]["id"]}/accept', None, status=200)
    draft = job['draft']
    draft['steps'][0]['photos'] = [first[1]['id']]
    draft['steps'][1]['photos'] = [second[0]['id'], first[0]['id']]
    job = put(client, f'{base}/draft', draft)
    assert [[p['accepted'] for p in photos] for photos in on_steps(job)] == [[False], [True, True]]

    recipe = post(client, f'{base}/save', body_of(job))

    saved = get(client, f'/api/recipes/{recipe["id"]}')
    assert saved['steps'][0]['photos'] == []  # green was never accepted
    assert [look(client, photo['url']) for photo in saved['steps'][1]['photos']] == [
        ((120, 140), YELLOW),
        ((80, 100), BLUE),
    ]
    assert [photo['caption'] for photo in saved['steps'][1]['photos']] == [None, None]
    assert saved['revision'] == 1  # made with them, not edited since
    assert files(data_dir) == {yellow, blue}  # green and the dish, never accepted, are gone
    assert get(client, base)['step_photos'] == []


def test_a_base_keeps_its_step_photos_and_its_variant_none(client, extractor, data_dir):
    plain = READING | {'ingredient_groups': [], 'servings_text': None, 'photo': None, 'unsure': []}
    variant = plain | {
        'kind': 'variant',
        'variant_of': 0,
        'title': 'Invented lemon cake',
        'steps': ['Grate the lemon zest.'],
        'step_photos': [step_photo(box(GREEN), 0)],
    }
    extractor.replies = [ok(recipes(plain, variant))]
    base_job = post(client, f'/api/imports/{upload(client)["id"]}/extract?reader=anthropic', None, status=200)
    [variant_id] = [item['id'] for item in get(client, '/api/imports') if item['id'] != base_job['id']]
    blue, _, yellow = [photo['url'] for photos in on_steps(base_job) for photo in photos]
    [first, _], [last] = on_steps(base_job)
    for photo in (first, last):
        post(client, f'/api/imports/{base_job["id"]}/step-photos/{photo["id"]}/accept', None, status=200)
    # The variant's own photo is accepted too: nothing but the review's warning says it is not kept.
    [own] = get(client, f'/api/imports/{variant_id}')['step_photos']
    variant_job = post(client, f'/api/imports/{variant_id}/step-photos/accept', {'photo_ids': [own['id']]}, status=200)
    assert [photo['accepted'] for photo in variant_job['step_photos']] == [True]
    assert len(files(data_dir)) == 4

    proposal = post(client, f'/api/imports/{variant_id}/variant-proposal', {}, status=200)
    saved = post(
        client,
        f'/api/imports/{variant_id}/save-with-base',
        {
            'base_import_id': base_job['id'],
            'operations': proposal['operations'],
            'base_updated_at': proposal['base']['import_updated_at'],
        },
    )

    recipe = get(client, f'/api/recipes/{saved["recipe"]["id"]}')
    assert [[look(client, p['url']) for p in step['photos']] for step in recipe['steps']] == [
        [((80, 100), BLUE)],
        [((120, 140), YELLOW)],
    ]
    assert files(data_dir) == {file_of(blue), file_of(yellow)}


def test_a_variants_step_photo_made_its_photo_is_the_variants_own_once_saved(client, extractor, data_dir):
    plain = READING | {'ingredient_groups': [], 'servings_text': None, 'photo': None, 'step_photos': [], 'unsure': []}
    variant = plain | {
        'kind': 'variant',
        'variant_of': 0,
        'title': 'Invented lemon cake',
        'steps': ['Grate the lemon zest.', 'Bake until golden.'],
        'step_photos': [step_photo(box(BLUE), 0), step_photo(box(GREEN), 1)],
    }
    extractor.replies = [ok(recipes(plain, variant))]
    base_job = post(client, f'/api/imports/{upload(client)["id"]}/extract?reader=anthropic', None, status=200)
    [variant_id] = [item['id'] for item in get(client, '/api/imports') if item['id'] != base_job['id']]
    [[_], [dish]] = on_steps(get(client, f'/api/imports/{variant_id}'))

    path = f'/api/imports/{variant_id}/step-photos/{dish["id"]}/make-import-photo'
    made = post(client, path, None, status=200)

    assert look(client, made['photo_url']) == ((120, 100), GREEN)
    assert [len(photos) for photos in on_steps(made)] == [1, 0]
    assert get(client, f'/api/imports/{base_job["id"]}') == base_job  # the base's import is not touched

    proposal = post(client, f'/api/imports/{variant_id}/variant-proposal', {}, status=200)
    saved = post(
        client,
        f'/api/imports/{variant_id}/save-with-base',
        {
            'base_import_id': base_job['id'],
            'operations': proposal['operations'],
            'base_updated_at': proposal['base']['import_updated_at'],
        },
    )

    recipe_id = saved['recipe']['id']
    [own] = get(client, f'/api/recipes/{recipe_id}/variants')
    assert own['name'] == 'Invented lemon cake'
    assert look(client, own['photo_url']) == ((120, 100), GREEN)
    assert get(client, f'/api/recipes/{recipe_id}')['photo_url'] is None  # its own, not the base's
    assert files(data_dir) == {file_of(dish['url'])}  # blue, which a variant can't hold, is gone


def test_reading_the_page_again_replaces_the_photos_and_leaves_no_file(client, extractor, data_dir):
    again = CARD | {
        'steps': ['Whisk it all together.'],
        'step_photos': [step_photo(box(YELLOW), 0)],
    }
    extractor.replies = [ok(recipes(READING)), ok(recipes(again)), ok(recipes(CARD))]
    base = f'/api/imports/{upload(client)["id"]}'
    offered = post(client, f'{base}/extract?reader=anthropic', None, status=200)['step_photos']
    before = files(data_dir)
    post(client, f'{base}/step-photos/accept', {'photo_ids': [photo['id'] for photo in offered]}, status=200)

    job = post(client, f'{base}/extract?reader=anthropic&replace=true', None, status=200)

    # The draft is replaced whole, and with it the photos on its steps, accepted ones too: the new ones are offered.
    [[photo]] = on_steps(job)
    assert (len(job['step_photos']), photo['accepted']) == (1, False)
    assert look(client, photo['url']) == ((120, 140), YELLOW)
    assert files(data_dir) == {file_of(photo['url'])}
    assert not files(data_dir) & before

    assert post(client, f'{base}/extract?reader=anthropic&replace=true', None, status=200)['step_photos'] == []
    assert files(data_dir) == set()


# An invented recipe page in French: the article tells the three steps again, a photo above each, below the dish's.
ARTICLE_PAGE = """<html><head><script type="application/ld+json">{"@context": "https://schema.org", "@type": "Recipe",
"name": "Gâteau inventé", "recipeIngredient": ["200 g de farine", "3 oeufs"], "recipeInstructions": [
"Fouetter les oeufs avec le sucre roux.", "Incorporer la farine et la levure.", "Verser dans un moule et enfourner."
]}</script></head><body><h1>Gâteau inventé</h1><img src="/red.png"><p>Un gâteau tout simple.</p>
<h2>Les étapes, method</h2>
<div><img src="/green.png"><p>On commence par fouetter les oeufs et le sucre roux.</p></div>
<div><img src="/blue.png"><p>Puis on ajoute la farine et la levure, sans trop mélanger.</p></div>
<div><img src="/yellow.png"><p>Il reste à verser la pâte dans le moule beurré, puis enfourner.</p></div>
</body></html>"""


def test_a_web_pages_article_photos_are_offered_kept_through_translation_and_saved(app, client, extractor, data_dir):
    colours = {'/red.png': RED, '/green.png': GREEN, '/blue.png': BLUE, '/yellow.png': YELLOW}
    asked = []

    def image(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        body = encode(Image.new('RGB', (90, 60), colours[request.url.path]), 'PNG')
        return httpx.Response(200, headers={'content-type': 'image/png'}, stream=httpx.ByteStream(body))

    app.state.fetch_page = serve_page(ARTICLE_PAGE.encode())
    app.state.fetch_image = partial(
        fetch_image,
        limits=FetchLimits(),
        resolve=lambda host, port: [PUBLIC],
        transport=httpx.MockTransport(image),
    )

    job = post(client, '/api/imports/url', {'url': 'https://example.com/gateau'})

    # The recipe data names no photo, so the first the article shows is offered as the dish's (#433), and for no step.
    assert sorted(asked) == ['/blue.png', '/green.png', '/red.png', '/yellow.png']
    dish = job['suggested_photo_url']
    assert look(client, dish) == ((90, 60), RED)
    assert [[look(client, p['url'])[1] for p in photos] for photos in on_steps(job)] == [[GREEN], [BLUE], [YELLOW]]
    assert [(p['accepted'], p['best_guess']) for p in job['step_photos']] == [(False, False)] * 3

    # The model reads the page into English, in as many steps: the photos stay with theirs.
    steps = ['Whisk the eggs with the brown sugar.', 'Fold in the flour.', 'Pour into a tin and bake.']
    english = CARD | {'steps': steps}
    extractor.replies = [ok(recipes(english))]
    base = f'/api/imports/{job["id"]}'
    job = post(client, f'{base}/extract?reader=anthropic&replace=true', None, status=200)
    assert [step['text'] for step in job['draft']['steps']] == english['steps']
    assert job['suggested_photo_url'] == dish
    [green], [blue], [yellow] = on_steps(job)
    assert [look(client, p['url'])[1] for p in (green, blue, yellow)] == [GREEN, BLUE, YELLOW]

    # One used, one dismissed, one used and moved to the first step.
    post(client, f'{base}/step-photos/{green["id"]}/accept', None, status=200)
    assert client.delete(f'{base}/step-photos/{blue["id"]}').status_code == 204
    job = post(client, f'{base}/step-photos/{yellow["id"]}/accept', None, status=200)
    body = body_of(job)
    body['steps'][0]['photos'], body['steps'][2]['photos'] = [green['id'], yellow['id']], []
    recipe = post(client, f'{base}/save', body)

    saved = get(client, f'/api/recipes/{recipe["id"]}')
    assert [[look(client, p['url']) for p in step['photos']] for step in saved['steps']] == [
        [((90, 60), GREEN), ((90, 60), YELLOW)],
        [],
        [],
    ]
    assert files(data_dir) == {file_of(green['url']), file_of(yellow['url'])}
