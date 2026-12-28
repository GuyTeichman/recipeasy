"""A mixed PDF (a page of text, a scanned page, a blank page) → model reading → review beside its Original, page by
page → save → the recipe and its Original read back (#344).

The model is `model_fakes.FakeExtractor` at the provider interface (`app.state.readers`, what `build_extractor` returns
in the app); nothing is sent anywhere. The PDF is invented and built here. The real PDF worker reads each page for the
Original: the text page as its text, in which the review finds the line it is on; the scan as its picture, re-encoded.
"""

import io

import pytest
import reading
from flows import get, post
from invented_pdfs import blank_page, joined, scanned_page, text_page
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes
from PIL import Image

LINES = ('Invented sesame shortbread', '200 g plain flour', '60 g sweet rice flour', '70 g caster sugar')
SHORTBREAD = CARD | {
    'title': 'Invented sesame shortbread',
    'servings_text': None,
    'ingredient_groups': [{'label': None, 'lines': list(LINES[1:])}],
    'steps': ['Rub everything together and bake for 30 minutes.'],
    'unsure': [],
}


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.readers = OnlyReader(fake)
    return fake


def test_a_mixed_pdf_is_reviewed_beside_its_pages_and_saved(client, extractor):
    original = joined(text_page(*LINES), scanned_page((300, 400)), blank_page())
    response = client.post('/api/imports/file', files={'file': ('shortbread.pdf', original, 'application/pdf')})
    assert response.status_code == 201, response.text
    job = response.json()
    extractor.replies = [ok(recipes(SHORTBREAD))]
    read = reading.read(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    assert [line['text'] for line in read['draft']['lines']] == list(LINES[1:])

    # The review's Original: page 1 its text, in which the line on screen is found as written; page 2 a picture.
    pages = get(client, f'/api/imports/{job["id"]}/pages')
    assert pages['problem'] is None
    assert [(page['number'], page['kind']) for page in pages['pages']] == [(1, 'text'), (2, 'scan'), (3, 'blank')]
    assert pages['pages'][0]['text'] == '\n'.join(LINES)
    assert read['draft']['lines'][1]['text'] in pages['pages'][0]['text']
    picture = client.get(pages['pages'][1]['picture_url'])
    assert (picture.status_code, picture.headers['content-type']) == (200, 'image/jpeg')
    with Image.open(io.BytesIO(picture.content)) as image:
        assert image.size == (300, 400)
        # The brown heading band of the invented scan, at the middle of its top fifth: (120, 90, 60) as drawn.
        red, green, blue = image.convert('RGB').getpixel((150, 60))
    assert abs(red - 120) < 12 and abs(green - 90) < 12 and abs(blue - 60) < 12
    # "Download the PDF": the original as uploaded, byte for byte.
    assert client.get(job['original_url']).content == original

    recipe = post(client, f'/api/imports/{job["id"]}/save', {'title': 'Invented sesame shortbread'})
    assert get(client, f'/api/recipes/{recipe["id"]}')['title'] == 'Invented sesame shortbread'
    # The import stays with its recipe, and so does its Original, page by page.
    again = get(client, f'/api/imports/{job["id"]}/pages')
    assert [page['kind'] for page in again['pages']] == ['text', 'scan', 'blank']
    assert client.get(pages['pages'][1]['picture_url']).status_code == 200
