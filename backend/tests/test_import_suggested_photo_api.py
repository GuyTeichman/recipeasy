"""A photo suggested for an import in review (#220): cut where the model saw the dish, or the page's own photo.

The model is `FakeExtractor` (no network, no real API call); a page and its photo come through the real fetcher over
a mock transport, its address resolver faked. Every image and PDF is generated here; every recipe is invented.
Expected crops are worked by hand from the generated images' colours.
"""

import io
import json
from functools import partial

import httpx
import pytest
import reading
from fastapi.testclient import TestClient
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes
from PIL import Image

from recipeasy import db, photos
from recipeasy.fetcher import FetchLimits, fetch_image, fetch_page
from recipeasy.main import create_app
from recipeasy.repositories import recipe_photos as photos_repo

PUBLIC = '93.184.216.34'
PHOTO_URL = 'https://cdn.example.test/invented-cake.jpg'


def answer(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def card_image(width=400, height=300) -> Image.Image:
    """An invented recipe card: white, with the dish photo in its top right quarter, red, and a blue corner in it."""
    image = Image.new('RGB', (width, height), 'white')
    image.paste((220, 30, 30), (width // 2, 0, width, height // 2))
    image.paste((30, 30, 220), (width - 20, 0, width, 20))
    return image


def colours(data: bytes) -> tuple[tuple[int, int], tuple[int, int, int], tuple[int, int, int]]:
    """A stored photo's size, its middle colour, and its top right corner's colour."""
    with Image.open(io.BytesIO(data)) as image:
        rgb = image.convert('RGB')
        return image.size, rgb.getpixel((image.width // 2, image.height // 2)), rgb.getpixel((image.width - 3, 2))


def reddish(colour) -> bool:
    return colour[0] > 180 and colour[1] < 80 and colour[2] < 80


def bluish(colour) -> bool:
    return colour[2] > 180 and colour[0] < 80 and colour[1] < 80


# The model saw the card at half size (200 x 150) and boxes its top right quarter: x 100..200, y 0..75.
HALF_BOX = {'page': None, 'width': 200, 'height': 150, 'left': 100, 'top': 0, 'right': 200, 'bottom': 75}


@pytest.fixture
def extractor():
    return FakeExtractor()


@pytest.fixture
def client(data_dir, extractor):
    app = create_app(data_dir=data_dir)
    app.state.readers = OnlyReader(extractor)
    with TestClient(app) as test_client:
        yield test_client


def upload(client, data, filename, content_type):
    return answer(client.post('/api/imports/file', files={'file': (filename, data, content_type)}), 201)


def read(client, job_id, **params):
    """Read the import with the model and wait for it (#360): the import as the reading left it."""
    return reading.read(client, f'/api/imports/{job_id}/extract', {'reader': 'anthropic'} | params)


def stored_photos(data_dir) -> list[str]:
    folder = data_dir / 'photos'
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def columns(data_dir, job_id):
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        row = conn.execute('SELECT photo, suggested_photo FROM import_job WHERE id = ?', (job_id,)).fetchone()
        return tuple(row) if row else None
    finally:
        conn.close()


def reply_with(photo) -> str:
    return recipes(CARD | {'photo': photo})


# ---- a photo import ----


def test_the_dish_the_model_saw_is_cut_from_a_photo_and_only_offered(client, extractor, data_dir):
    extractor.replies = [ok(reply_with(HALF_BOX))]
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')

    out = read(client, job['id'])

    # Offered, never applied: the import has no photo of its own.
    assert out['photo_url'] is None
    url = out['suggested_photo_url']
    assert url.startswith(f'/api/imports/{job["id"]}/suggested-photo?v=')
    # The top right quarter of 400 x 300: 200 x 150, red, with the blue corner at its top right.
    size, middle, corner = colours(client.get(url).content)
    assert size == (200, 150)
    assert reddish(middle) and bluish(corner)
    assert out['draft']['title'] == CARD['title']  # the reading itself is stored as ever


def test_accepting_makes_it_the_imports_photo_and_saving_gives_it_to_the_recipe(client, extractor, data_dir):
    extractor.replies = [ok(reply_with(HALF_BOX))]
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')
    suggested = read(client, job['id'])['suggested_photo_url']
    version = suggested.rsplit('v=', 1)[1]

    accepted = answer(client.post(f'/api/imports/{job["id"]}/suggested-photo/accept'))

    assert accepted['photo_url'] == f'/api/imports/{job["id"]}/photo?v={version}'  # the same file
    assert accepted['suggested_photo_url'] is None
    recipe = answer(client.post(f'/api/imports/{job["id"]}/save', json={'title': 'Invented honey cake'}), 201)
    assert recipe['photo_url'] == f'/api/recipes/{recipe["id"]}/photo?v={version}'
    assert reddish(colours(client.get(recipe['photo_url']).content)[1])
    assert len(stored_photos(data_dir)) == 1


def test_accepting_replaces_a_photo_the_cook_had_added_and_deletes_it(client, extractor, data_dir):
    extractor.replies = [ok(reply_with(HALF_BOX))]
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')
    added = answer(
        client.put(
            f'/api/imports/{job["id"]}/photo', files={'file': ('a.jpg', encode(card_image(), 'JPEG'), 'image/jpeg')}
        )
    )['photo_url']
    suggested = read(client, job['id'])['suggested_photo_url']

    answer(client.post(f'/api/imports/{job["id"]}/suggested-photo/accept'))

    assert stored_photos(data_dir) == [suggested.rsplit('v=', 1)[1] + '.png']
    assert added.rsplit('v=', 1)[1] + '.jpg' not in stored_photos(data_dir)  # the photo it replaced is deleted


def test_saving_without_accepting_saves_no_photo_and_deletes_the_offer(client, extractor, data_dir):
    extractor.replies = [ok(reply_with(HALF_BOX))]
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')
    read(client, job['id'])
    assert len(stored_photos(data_dir)) == 1

    recipe = answer(client.post(f'/api/imports/{job["id"]}/save', json={'title': 'Invented honey cake'}), 201)

    assert recipe['photo_url'] is None
    assert stored_photos(data_dir) == []


def test_dismissing_deletes_the_offer_and_discarding_deletes_it_too(client, extractor, data_dir):
    extractor.replies = [ok(reply_with(HALF_BOX)), ok(reply_with(HALF_BOX))]
    first = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')
    read(client, first['id'])
    assert client.delete(f'/api/imports/{first["id"]}/suggested-photo').status_code == 204
    assert answer(client.get(f'/api/imports/{first["id"]}'))['suggested_photo_url'] is None
    assert stored_photos(data_dir) == []
    assert client.post(f'/api/imports/{first["id"]}/suggested-photo/accept').status_code == 404

    second = upload(client, encode(card_image(380, 300), 'PNG'), 'card2.png', 'image/png')
    read(client, second['id'])
    assert len(stored_photos(data_dir)) == 1
    assert client.delete(f'/api/imports/{second["id"]}').status_code == 204
    assert stored_photos(data_dir) == []


def test_reading_again_replaces_the_offer_and_deletes_the_old_one(client, extractor, data_dir):
    extractor.replies = [ok(reply_with(HALF_BOX)), ok(reply_with(None))]
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')
    read(client, job['id'])
    assert len(stored_photos(data_dir)) == 1

    again = read(client, job['id'], replace='true')

    assert again['suggested_photo_url'] is None
    assert stored_photos(data_dir) == []


@pytest.mark.parametrize(
    'photo',
    [
        HALF_BOX | {'right': 201},  # out of range
        HALF_BOX | {'left': -20},  # negative
        HALF_BOX | {'width': 10**12, 'right': 10**11},  # huge
        HALF_BOX | {'left': 100.5},  # not whole pixels
        HALF_BOX | {'page': 3},  # a page of a single image
        HALF_BOX | {'right': 104},  # a speck
    ],
)
def test_a_hostile_box_is_refused_and_the_reading_kept(client, extractor, data_dir, photo):
    extractor.replies = [ok(reply_with(photo))]
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')

    out = read(client, job['id'])

    assert out['suggested_photo_url'] is None and out['photo_url'] is None
    assert out['draft']['title'] == CARD['title']
    assert stored_photos(data_dir) == []


def test_a_nan_in_the_box_is_refused(client, extractor, data_dir):
    extractor.replies = [ok(reply_with(HALF_BOX).replace('"left": 100', '"left": NaN'))]
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')
    out = read(client, job['id'])
    assert out['suggested_photo_url'] is None
    assert out['draft']['title'] == CARD['title']


def test_two_recipes_each_get_their_own_offer(client, extractor, data_dir):
    left = HALF_BOX | {'left': 0, 'right': 100, 'top': 75, 'bottom': 150}  # the white bottom left quarter
    extractor.replies = [ok(recipes(CARD | {'photo': HALF_BOX}, CARD | {'title': 'Invented scones', 'photo': left}))]
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')
    read(client, job['id'])
    listed = {item['title']: item['id'] for item in answer(client.get('/api/imports'))}

    cake = answer(client.get(f'/api/imports/{listed[CARD["title"]]}'))['suggested_photo_url']
    scones = answer(client.get(f'/api/imports/{listed["Invented scones"]}'))['suggested_photo_url']

    assert reddish(colours(client.get(cake).content)[1])
    assert colours(client.get(scones).content)[1] == (255, 255, 255)


# ---- a PDF import ----


def photo_pdf() -> bytes:
    """A one-page PDF as Pillow writes a photo: the card, drawn once over the whole 400 x 300 pt page."""
    out = io.BytesIO()
    card_image().save(out, 'PDF', resolution=72)
    return out.getvalue()


def text_pdf() -> bytes:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=400, height=300)
    stream = DecodedStreamObject()
    stream.set_data(b'BT /F1 12 Tf 72 200 Td (Invented honey cake) Tj ET')
    page[NameObject('/Contents')] = writer._add_object(stream)  # noqa: SLF001
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def two_photo_pdf() -> bytes:
    """One page drawing the card twice, side by side, each over half of it."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    source = PdfReader(io.BytesIO(photo_pdf())).pages[0]['/Resources']['/XObject']
    writer = PdfWriter()
    page = writer.add_blank_page(width=400, height=300)
    image = writer._add_object(source[next(iter(source))].clone(writer))  # noqa: SLF001
    page[NameObject('/Resources')] = DictionaryObject(
        {NameObject('/XObject'): DictionaryObject({NameObject('/A'): image, NameObject('/B'): image})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b'q 200 0 0 300 0 0 cm /A Do Q q 200 0 0 300 200 0 cm /B Do Q')
    page[NameObject('/Contents')] = writer._add_object(stream)  # noqa: SLF001
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


# The model saw page 1 at 800 x 600 (a rasterisation we never learn) and boxes the top right quarter.
PAGE_BOX = {'page': 1, 'width': 800, 'height': 600, 'left': 400, 'top': 0, 'right': 800, 'bottom': 300}


def test_an_image_only_pdf_page_gives_the_dish_cut_from_its_image(client, extractor):
    extractor.replies = [ok(reply_with(PAGE_BOX))]
    job = upload(client, photo_pdf(), 'card.pdf', 'application/pdf')

    out = read(client, job['id'])

    assert out['photo_url'] is None
    size, middle, corner = colours(client.get(out['suggested_photo_url']).content)
    assert size == (200, 150)
    assert reddish(middle) and bluish(corner)


def test_a_pdf_page_of_text_only_gives_no_suggestion(client, extractor, data_dir, caplog):
    extractor.replies = [ok(reply_with(PAGE_BOX))]
    job = upload(client, text_pdf(), 'card.pdf', 'application/pdf')

    with caplog.at_level('INFO', logger='recipeasy.services.model_extraction'):
        out = read(client, job['id'])

    assert out['suggested_photo_url'] is None
    assert out['draft']['title'] == CARD['title']
    assert stored_photos(data_dir) == []
    # Quiet for the cook, but the log says why (#246).
    assert f'import {job["id"]}: recipe 1: no dish photo cut: no image on page 1 holds most of the box' in caplog.text


def test_of_two_photos_on_a_page_the_one_under_the_box_is_cut(client, extractor):
    # The 400 x 300 pt page draws the card twice: A over x 0..200, B over x 200..400, each full height. The box, the
    # frame's top right quarter, is page x 200..400, y 150..300: all on B, its top half. B's pixels are the whole
    # 400 x 300 card, so the cut is its top half, 400 x 150: white on the left, the red photo with the blue corner
    # on the right.
    extractor.replies = [ok(reply_with(PAGE_BOX))]
    job = upload(client, two_photo_pdf(), 'card.pdf', 'application/pdf')

    size, _, corner = colours(client.get(read(client, job['id'])['suggested_photo_url']).content)

    assert size == (400, 150)
    assert bluish(corner)


def test_a_box_across_two_photos_gives_none(client, extractor, data_dir):
    # Frame x 200..600 of 800: page x 100..300, half on A and half on B; neither holds most of it.
    extractor.replies = [ok(reply_with(PAGE_BOX | {'left': 200, 'right': 600}))]
    job = upload(client, two_photo_pdf(), 'card.pdf', 'application/pdf')
    assert read(client, job['id'])['suggested_photo_url'] is None
    assert stored_photos(data_dir) == []


def test_a_pdf_box_with_no_page_or_a_page_past_the_end_gives_none(client, extractor, data_dir):
    extractor.replies = [ok(reply_with(PAGE_BOX | {'page': None})), ok(reply_with(PAGE_BOX | {'page': 2}))]
    job = upload(client, photo_pdf(), 'card.pdf', 'application/pdf')
    assert read(client, job['id'])['suggested_photo_url'] is None
    assert read(client, job['id'], replace='true')['suggested_photo_url'] is None
    assert stored_photos(data_dir) == []


# ---- a page's own photo ----

PAGE = json.dumps(
    {
        '@context': 'https://schema.org',
        '@type': 'Recipe',
        'name': 'Invented almond loaf',
        'image': PHOTO_URL,
        'recipeIngredient': ['200 g flour', '3 large eggs'],
        'recipeInstructions': ['Bake for 40 minutes.'],
    }
).encode()
PAGE_HTML = b'<html><head><script type="application/ld+json">' + PAGE + b'</script></head><body></body></html>'


def site(image_body: bytes, image_type: str = 'image/jpeg'):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith('.jpg'):
            return httpx.Response(200, headers={'content-type': image_type}, stream=httpx.ByteStream(image_body))
        return httpx.Response(
            200, headers={'content-type': 'text/html; charset=utf-8'}, stream=httpx.ByteStream(PAGE_HTML)
        )

    return httpx.MockTransport(handler)


def url_client(data_dir, image_body, *, image_type='image/jpeg', image_address=PUBLIC, max_bytes=None):
    app = create_app(data_dir=data_dir)
    transport = site(image_body, image_type)
    app.state.fetch_page = partial(fetch_page, resolve=lambda host, port: [PUBLIC], transport=transport)
    limits = FetchLimits(max_bytes=max_bytes or photos.MAX_PHOTO_BYTES)
    app.state.fetch_image = partial(
        fetch_image, limits=limits, resolve=lambda host, port: [image_address], transport=transport
    )
    return TestClient(app)


def capture(client):
    return answer(client.post('/api/imports/url', json={'url': 'https://example.com/almond-loaf'}), 201)


def test_the_pages_own_photo_is_offered_stripped_and_never_applied(data_dir):
    from images import exif_with_gps

    phone = encode(card_image(), 'JPEG', exif=exif_with_gps())
    with url_client(data_dir, phone) as client:
        job = capture(client)

        assert job['draft']['image_url'] == PHOTO_URL
        assert job['photo_url'] is None
        assert job['suggested_photo_note'] is None
        offered = client.get(job['suggested_photo_url'])
        assert offered.status_code == 200
        with Image.open(io.BytesIO(offered.content)) as image:
            assert image.size == (400, 300)
            assert dict(image.getexif()) == {}  # no camera, no GPS


@pytest.mark.parametrize('address', ['127.0.0.1', '10.0.0.7', '169.254.169.254', '::1'])
def test_a_photo_at_a_private_or_loopback_address_is_refused_with_a_quiet_note(data_dir, address):
    with url_client(data_dir, encode(card_image(), 'JPEG'), image_address=address) as client:
        job = capture(client)

        assert job['status'] == 'review' and job['draft']['title'] == 'Invented almond loaf'  # never held up
        assert job['suggested_photo_url'] is None
        assert job['suggested_photo_note'].startswith("The page's own photo could not be offered:")
        assert stored_photos(data_dir) == []


@pytest.mark.parametrize(
    ('body', 'image_type', 'max_bytes'),
    [
        (b'<html>not a photo</html>', 'text/html', None),  # not an image at all
        (b'GIF89a' + b'\0' * 64, 'image/jpeg', None),  # says JPEG, is not one
        (b'\xff\xd8\xff' + b'\0' * 4096, 'image/jpeg', 1024),  # over the byte limit
    ],
    ids=['not an image', 'not what it says', 'too large'],
)
def test_a_page_photo_that_is_not_a_photo_or_too_large_is_refused(data_dir, body, image_type, max_bytes):
    with url_client(data_dir, body, image_type=image_type, max_bytes=max_bytes) as client:
        job = capture(client)
        assert job['suggested_photo_url'] is None
        assert job['suggested_photo_note'] is not None
        assert stored_photos(data_dir) == []


def test_a_page_photo_that_cannot_be_stored_leaves_a_note_and_no_file(data_dir, monkeypatch):
    def disk_full(data_dir, photo):
        raise OSError('invented: no space left on device')

    monkeypatch.setattr(photos, 'save', disk_full)
    with url_client(data_dir, encode(card_image(), 'JPEG')) as client:
        job = capture(client)

        assert job['status'] == 'review' and job['draft']['title'] == 'Invented almond loaf'  # never held up
        assert job['suggested_photo_url'] is None
        assert job['suggested_photo_note'] == "The page's own photo could not be offered: it could not be stored."
        assert stored_photos(data_dir) == []


def test_a_page_photo_over_the_pixel_limit_is_refused(data_dir):
    huge = encode(Image.new('L', (8000, 6000)), 'PNG')  # 48 million pixels: over the PNG limit of 40
    with url_client(data_dir, huge, image_type='image/png') as client:
        job = capture(client)
        assert job['suggested_photo_url'] is None
        assert 'pixels' in job['suggested_photo_note']


def test_golden_path_a_url_imports_photo_accepted_is_the_saved_recipes_photo(data_dir):
    with url_client(data_dir, encode(card_image(), 'JPEG')) as client:
        job = capture(client)
        version = job['suggested_photo_url'].rsplit('v=', 1)[1]

        answer(client.post(f'/api/imports/{job["id"]}/suggested-photo/accept'))
        recipe = answer(client.post(f'/api/imports/{job["id"]}/save', json={'title': 'Invented almond loaf'}), 201)

        assert recipe['photo_url'] == f'/api/recipes/{recipe["id"]}/photo?v={version}'
        view = answer(client.get(f'/api/recipes/{recipe["id"]}/view'))
        assert view['photo_url'] == recipe['photo_url']
        assert reddish(colours(client.get(recipe['photo_url']).content)[2]) is False  # its corner is the blue one
        assert bluish(colours(client.get(recipe['photo_url']).content)[2])
        assert columns(data_dir, job['id']) == (None, None)


# ---- the sweep and backups keep it ----


def test_photo_paths_holds_an_offer_and_the_sweep_keeps_it(client, extractor, data_dir):
    extractor.replies = [ok(reply_with(HALF_BOX))]
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')
    read(client, job['id'])
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        assert photos_repo.photo_paths(conn) == {columns(data_dir, job['id'])[1]}
    finally:
        conn.close()
    assert photos.sweep(data_dir, {columns(data_dir, job['id'])[1]}, grace_s=0) == []


def test_the_suggested_photo_endpoints_are_documented(client):
    schema = client.get('/openapi.json').json()
    item = schema['paths']['/api/imports/{job_id}/suggested-photo']
    assert {method: item[method]['operationId'] for method in item} == {
        'get': 'get_import_suggested_photo',
        'delete': 'dismiss_import_suggested_photo',
    }
    accept = schema['paths']['/api/imports/{job_id}/suggested-photo/accept']
    assert accept['post']['operationId'] == 'accept_import_suggested_photo'


def test_taking_or_turning_down_an_offer_leaves_the_drafts_version_alone(client, extractor, data_dir):
    # A model reading meanwhile compares the draft's state, `updated_at` with it: a photo is not a draft edit.
    extractor.replies = [ok(reply_with(HALF_BOX)), ok(reply_with(HALF_BOX))]
    first = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')
    second = upload(client, encode(card_image(380, 300), 'PNG'), 'card2.png', 'image/png')
    states = {}
    for job in (first, second):
        read(client, job['id'])
        states[job['id']] = answer(client.get(f'/api/imports/{job["id"]}'))['updated_at']

    answer(client.post(f'/api/imports/{first["id"]}/suggested-photo/accept'))
    assert client.delete(f'/api/imports/{second["id"]}/suggested-photo').status_code == 204

    for job_id, updated in states.items():
        assert answer(client.get(f'/api/imports/{job_id}'))['updated_at'] == updated


# ---- after review: a frame of the wrong shape, one worker run a page, failures kept to the suggestion ----


def test_a_box_in_a_frame_of_another_shape_gives_none(client, extractor, data_dir):
    # The card is 400 x 300; a 150 x 200 frame is a turned or confused view, so its box is not where it seems.
    extractor.replies = [ok(reply_with(HALF_BOX | {'width': 150, 'height': 200, 'left': 0, 'right': 150}))]
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')
    assert read(client, job['id'])['suggested_photo_url'] is None
    assert stored_photos(data_dir) == []


def test_two_recipes_on_one_pdf_page_read_it_once(client, extractor, monkeypatch):
    from recipeasy import pdf_pages

    runs = []
    real_pages, real_data = pdf_pages.page_images, pdf_pages.image_data
    monkeypatch.setattr(pdf_pages, 'page_images', lambda *a, **k: runs.append(('page', a[1])) or real_pages(*a, **k))
    monkeypatch.setattr(
        pdf_pages, 'image_data', lambda *a, **k: runs.append(('image', a[1], a[2])) or real_data(*a, **k)
    )
    extractor.replies = [
        ok(recipes(CARD | {'photo': PAGE_BOX}, CARD | {'title': 'Invented scones', 'photo': PAGE_BOX}))
    ]
    job = upload(client, photo_pdf(), 'card.pdf', 'application/pdf')
    assert read(client, job['id'])['suggested_photo_url'] is not None
    assert runs == [('page', 1), ('image', 1, 0)]


def test_a_crop_that_cannot_be_stored_leaves_the_reading_stored_and_no_file(client, extractor, data_dir, monkeypatch):
    real = photos.save
    calls = []

    def full_on_the_second(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise OSError('No space left on device')
        return real(*args, **kwargs)

    monkeypatch.setattr(photos, 'save', full_on_the_second)
    extractor.replies = [
        ok(recipes(CARD | {'photo': HALF_BOX}, CARD | {'title': 'Invented scones', 'photo': HALF_BOX}))
    ]
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')

    out = read(client, job['id'])

    assert out['draft']['title'] == CARD['title']  # the reading, paid for, is stored
    listed = {item['title']: item['id'] for item in answer(client.get('/api/imports'))}
    offered = [answer(client.get(f'/api/imports/{job_id}'))['suggested_photo_url'] for job_id in listed.values()]
    assert sorted(url is None for url in offered) == [False, True]  # the first kept its crop, the second has none
    assert len(stored_photos(data_dir)) == 1


def test_a_page_photo_that_cannot_be_stored_never_fails_the_capture(data_dir, monkeypatch):
    def full(*args, **kwargs):
        raise OSError('No space left on device')

    monkeypatch.setattr(photos, 'save', full)
    with url_client(data_dir, encode(card_image(), 'JPEG')) as client:
        job = capture(client)
        assert job['draft']['title'] == 'Invented almond loaf'
        assert job['suggested_photo_url'] is None


def test_a_photo_served_as_image_jpg_is_offered(data_dir):
    with url_client(data_dir, encode(card_image(), 'JPEG'), image_type='image/jpg') as client:
        assert capture(client)['suggested_photo_url'] is not None


# ---- a tall screenshot (#246) ----


def tall_screenshot() -> Image.Image:
    """An invented 976 x 4096 screenshot of a scrolled recipe page: white, with a 300 x 200 thumbnail of the dish at
    (40, 400), red, and text-grey bars below it."""
    image = Image.new('RGB', (976, 4096), 'white')
    image.paste((220, 30, 30), (40, 400, 340, 600))
    for y in range(700, 4000, 60):
        image.paste((90, 90, 90), (40, y, 900, y + 14))
    return image


def test_a_dish_thumbnail_on_a_tall_screenshot_is_offered(client, extractor):
    # Claude shrinks 976 x 4096 to 614 x 2576 (long edge 2576) and boxes the thumbnail in that frame: x 40 and 340
    # x 614/976 = 25.2 and 213.9; y 400 and 600 x 2576/4096 = 251.6 and 377.3. So 25..214 x 252..378: 126 px tall,
    # under 5% of the height (128.8) though plainly no speck. Back on the original: x 25/614 x 976 = 39.7 to
    # 214/614 x 976 = 340.2, y 252/2576 x 4096 = 400.7 to 378/2576 x 4096 = 601.0: the thumbnail, about 300 x 200.
    extractor.replies = [ok(reply_with({'page': None, 'width': 614, 'height': 2576, 'left': 25, 'top': 252,
                                        'right': 214, 'bottom': 378}))]  # fmt: skip
    job = upload(client, encode(tall_screenshot(), 'PNG'), 'scrolled.png', 'image/png')

    size, middle, corner = colours(client.get(read(client, job['id'])['suggested_photo_url']).content)

    assert abs(size[0] - 300) <= 2 and abs(size[1] - 200) <= 2
    assert reddish(middle) and reddish(corner)


def test_a_box_refused_as_read_is_logged_with_why(client, extractor, caplog):
    extractor.replies = [ok(reply_with(HALF_BOX | {'right': 260}))]  # past the 200 px frame
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')

    with caplog.at_level('INFO', logger='recipeasy.services.model_extraction'):
        assert read(client, job['id'])['suggested_photo_url'] is None

    assert (
        f'import {job["id"]}: recipe 1: the dish photo box is refused: '
        'its edges are not whole pixels inside its 200 x 150 frame'
    ) in caplog.text


def test_a_box_in_a_frame_of_another_shape_is_logged_with_why(client, extractor, caplog):
    extractor.replies = [ok(reply_with(HALF_BOX | {'width': 150, 'height': 200, 'left': 0, 'right': 150}))]
    job = upload(client, encode(card_image(), 'PNG'), 'card.png', 'image/png')

    with caplog.at_level('INFO', logger='recipeasy.services.model_extraction'):
        read(client, job['id'])

    assert 'no dish photo cut: the 150 x 200 frame is not the shape of the 400 x 300 image' in caplog.text


def test_cutting_stops_past_its_time_budget_and_keeps_the_reading(client, extractor, data_dir, monkeypatch, caplog):
    # A crafted PDF can make each worker run slow; past the budget no more boxes are cut, the reading is stored.
    from recipeasy.services import model_extraction

    monkeypatch.setattr(model_extraction, 'PHOTO_BUDGET_S', 0.0)
    extractor.replies = [ok(reply_with(PAGE_BOX))]
    job = upload(client, photo_pdf(), 'card.pdf', 'application/pdf')

    with caplog.at_level('INFO', logger='recipeasy.services.model_extraction'):
        out = read(client, job['id'])

    assert out['suggested_photo_url'] is None
    assert out['draft']['title'] == CARD['title']
    assert stored_photos(data_dir) == []
    assert f'import {job["id"]}: no more photos cut: past the 0 s budget' in caplog.text
