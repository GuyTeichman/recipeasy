"""A scanned page with step photos → model reading → photos offered on their steps → accepted → saved on the recipe's
steps (#310); the same for a variant, which can keep none, and for a page read again.

The model is `model_fakes.FakeExtractor` at the provider interface; nothing is sent anywhere. The page is drawn here,
each photo one plain colour, so a crop's expected pixels are known from the drawing alone.
"""

import io

import pytest
from flows import get, post, put, review_body
from images import encode
from model_fakes import CARD, FakeExtractor, ok, recipes
from PIL import Image

RED, GREEN, BLUE, YELLOW = (220, 30, 30), (30, 180, 30), (30, 30, 220), (230, 220, 30)
WHITE = (255, 255, 255)
# Where each photo lies on the 400 x 600 page, in its own pixels: (left, top, right, bottom). Red is the dish.
PLACES = {RED: (0, 0, 400, 200), GREEN: (20, 300, 140, 400), BLUE: (160, 300, 240, 400), YELLOW: (260, 300, 380, 440)}


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.extractor = fake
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
        box(BLUE, step=0, best_guess=False),
        box(GREEN, step=0, best_guess=False),
        box(YELLOW, step=1, best_guess=True),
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
    job = post(client, f'/api/imports/{upload(client)["id"]}/extract', None, status=200)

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
        'step_photos': [box(GREEN, step=0, best_guess=False)],
    }
    extractor.replies = [ok(recipes(plain, variant))]
    base_job = post(client, f'/api/imports/{upload(client)["id"]}/extract', None, status=200)
    [variant_id] = [item['id'] for item in get(client, '/api/imports') if item['id'] != base_job['id']]
    blue, _, yellow = [photo['url'] for photos in on_steps(base_job) for photo in photos]
    [first, _], [last] = on_steps(base_job)
    for photo in (first, last):
        post(client, f'/api/imports/{base_job["id"]}/step-photos/{photo["id"]}/accept', None, status=200)
    # The variant's own photo is accepted too: nothing but the review's warning says it is not kept.
    variant_job = post(client, f'/api/imports/{variant_id}/step-photos/accept', None, status=200)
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


def test_reading_the_page_again_replaces_the_photos_and_leaves_no_file(client, extractor, data_dir):
    again = CARD | {
        'steps': ['Whisk it all together.'],
        'step_photos': [box(YELLOW, step=0, best_guess=False)],
    }
    extractor.replies = [ok(recipes(READING)), ok(recipes(again)), ok(recipes(CARD))]
    base = f'/api/imports/{upload(client)["id"]}'
    post(client, f'{base}/extract', None, status=200)
    before = files(data_dir)
    post(client, f'{base}/step-photos/accept', None, status=200)

    job = post(client, f'{base}/extract?replace=true', None, status=200)

    # The draft is replaced whole, and with it the photos on its steps, accepted ones too: the new ones are offered.
    [[photo]] = on_steps(job)
    assert (len(job['step_photos']), photo['accepted']) == (1, False)
    assert look(client, photo['url']) == ((120, 140), YELLOW)
    assert files(data_dir) == {file_of(photo['url'])}
    assert not files(data_dir) & before

    assert post(client, f'{base}/extract?replace=true', None, status=200)['step_photos'] == []
    assert files(data_dir) == set()
