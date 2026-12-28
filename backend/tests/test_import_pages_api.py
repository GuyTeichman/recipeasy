"""A PDF import's Original, page by page (#344): each page's text, or the picture a scanned page is.

Read on demand by the PDF worker from the stored original; nothing is stored. Only a plain, re-encoded image reaches
the browser, never the PDF. Every PDF here is invented and built by the test.
"""

import io

import pytest
from invented_pdfs import blank_page, joined, scanned_page, text_page, with_picture_bytes
from PIL import Image

from recipeasy.api import import_pages

SHORTBREAD = ('Invented sesame shortbread', '200 g plain flour', '60 g sweet rice flour')
METHOD = ('Heat the oven to 160 C.', 'Beat the butter and sugar.')


def upload(client, data: bytes, filename='shortbread-booklet.pdf', content_type='application/pdf') -> dict:
    response = client.post('/api/imports/file', files={'file': (filename, data, content_type)})
    assert response.status_code == 201, response.text
    return response.json()


def mixed() -> bytes:
    """Page 1 text, page 2 a scan, page 3 blank, page 4 text."""
    return joined(text_page(*SHORTBREAD), scanned_page((300, 400)), blank_page(), text_page(*METHOD))


def test_each_page_of_a_mixed_pdf_is_its_text_or_its_picture(client):
    job = upload(client, mixed())
    response = client.get(f'/api/imports/{job["id"]}/pages')
    assert response.status_code == 200, response.text
    picture = f'/api/imports/{job["id"]}/pages/2/picture'
    assert response.json() == {
        'problem': None,
        'pages': [
            {'number': 1, 'kind': 'text', 'text': '\n'.join(SHORTBREAD), 'picture_url': None},
            {'number': 2, 'kind': 'scan', 'text': '', 'picture_url': picture},
            {'number': 3, 'kind': 'blank', 'text': '', 'picture_url': None},
            {'number': 4, 'kind': 'text', 'text': '\n'.join(METHOD), 'picture_url': None},
        ],
    }


def test_a_scanned_page_s_picture_is_a_plain_image_re_encoded(client, tmp_path):
    job = upload(client, mixed())
    response = client.get(f'/api/imports/{job["id"]}/pages/2/picture')
    assert response.status_code == 200, response.text
    assert response.headers['content-type'] == 'image/jpeg'  # Pillow writes an RGB page's picture as a JPEG
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert response.headers['content-security-policy'] == "default-src 'none'; sandbox"
    assert response.headers['cache-control'] == 'private, max-age=86400'
    with Image.open(io.BytesIO(response.content), formats=['JPEG']) as image:
        assert image.size == (300, 400)
        assert image.getexif() == {}
    # Read for the request, never kept: only the original and the database are in the data dir.
    assert [path.name for path in tmp_path.iterdir() if path.name.startswith('.pdf-')] == []


def test_a_huge_page_picture_is_sent_at_most_the_photo_size(client):
    # 3000 x 4000 = 12 000 000 pixels, under the worker's 40 000 000; scaled to a longest edge of 2048: 1536 x 2048.
    job = upload(client, scanned_page((3000, 4000)))
    response = client.get(f'/api/imports/{job["id"]}/pages/1/picture')
    assert response.status_code == 200, response.text
    with Image.open(io.BytesIO(response.content)) as image:
        assert image.size == (1536, 2048)


def test_a_page_picture_over_the_pixel_limit_is_refused(client):
    # 7000 x 6000 = 42 000 000 pixels: past the worker's 40 000 000, so nothing comes back to send.
    job = upload(client, scanned_page((7000, 6000), mode='L'))
    # Still a scan, by how it is drawn: only its picture cannot be sent.
    assert client.get(f'/api/imports/{job["id"]}/pages').json()['pages'][0]['kind'] == 'scan'
    response = client.get(f'/api/imports/{job["id"]}/pages/1/picture')
    assert response.status_code == 404
    assert response.headers['content-type'].startswith('application/json')


@pytest.mark.parametrize(
    'stored', [b'<html><script>alert(1)</script></html>', b'%PDF-1.7 not a picture', b'\xff\xd8\xff not really']
)
def test_a_picture_that_is_not_an_image_is_never_sent(client, stored):
    # A crafted file can store anything where a scan's JPEG should be; the worker hands it back as stored.
    job = upload(client, with_picture_bytes(scanned_page(), stored))
    response = client.get(f'/api/imports/{job["id"]}/pages/1/picture')
    assert response.status_code == 404
    assert stored not in response.content


@pytest.mark.parametrize('number', [1, 3, 4, 5, 0, 2001])
def test_a_page_that_is_no_scan_or_not_in_the_pdf_has_no_picture(client, number):
    job = upload(client, mixed())
    assert client.get(f'/api/imports/{job["id"]}/pages/{number}/picture').status_code == 404


def test_a_pdf_that_cannot_be_read_says_why_and_has_no_pages(client):
    job = upload(client, b'%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n')
    response = client.get(f'/api/imports/{job["id"]}/pages')
    assert response.status_code == 200, response.text
    assert response.json() == {'problem': 'the PDF could not be read', 'pages': []}
    assert client.get(f'/api/imports/{job["id"]}/pages/1/picture').status_code == 404


def test_only_a_pdf_has_pages(client):
    photo = io.BytesIO()
    Image.new('RGB', (40, 30), 'red').save(photo, 'PNG')
    job = upload(client, photo.getvalue(), filename='card.png', content_type='image/png')
    assert client.get(f'/api/imports/{job["id"]}/pages').status_code == 404
    assert client.get(f'/api/imports/{job["id"]}/pages/1/picture').status_code == 404
    text = client.post('/api/imports/text', json={'text': 'Invented toast\n2 slices bread'}).json()
    assert client.get(f'/api/imports/{text["id"]}/pages').status_code == 404


def test_an_unknown_import_or_a_missing_original_has_no_pages(client, tmp_path):
    assert client.get('/api/imports/nope/pages').status_code == 404
    job = upload(client, mixed())
    for path in (tmp_path / 'imports').rglob('*'):
        if path.is_file():
            path.unlink()
    assert client.get(f'/api/imports/{job["id"]}/pages').status_code == 404
    assert client.get(f'/api/imports/{job["id"]}/pages/2/picture').status_code == 404


def test_a_pdf_of_many_pages_lists_each(client):
    pages = [text_page(f'Invented step {n}') for n in range(1, 61)]
    job = upload(client, joined(*pages))
    listed = client.get(f'/api/imports/{job["id"]}/pages').json()['pages']
    assert [(page['number'], page['text']) for page in listed] == [(n, f'Invented step {n}') for n in range(1, 61)]


def test_text_is_cleaned_like_a_draft_s(monkeypatch, client):
    # No control character or bidi override reaches the review, whatever the PDF's text holds.
    job = upload(client, mixed())
    real = import_pages.pdf_pages.read_pages

    def with_controls(*args, **kwargs):
        pages = real(*args, **kwargs)
        return [pages[0].__class__(**{**pages[0].__dict__, 'text': 'flour\u202e\x07 sugar'}), *pages[1:]]

    monkeypatch.setattr(import_pages.pdf_pages, 'read_pages', with_controls)
    assert client.get(f'/api/imports/{job["id"]}/pages').json()['pages'][0]['text'] == 'flour sugar'
