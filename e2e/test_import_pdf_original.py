"""Import an invented mixed PDF → review → its Original, page by page (#344): page 1's text with the line being
reviewed marked, page 2's scan as its picture, and "Download the PDF" giving the file back.

The PDF is built here, from nothing: a page of text in plain Helvetica, then a scanned page (a picture drawn over the
whole page, as Pillow writes one). The draft is stored through the API, as a reading would leave it: no model on this
PC reads a PDF of both kinds, and the review is what is under test. The real PDF worker reads the pages.
"""

import io
import re

from PIL import Image
from playwright.sync_api import Page, expect
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from import_review import line

ID = '[0-9a-f-]{36}'
LINES = ('Invented sesame shortbread', '200 g plain flour', '60 g sweet rice flour', '70 g caster sugar')


def text_page() -> PdfWriter:
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=400)
    font = DictionaryObject(
        {
            NameObject('/Type'): NameObject('/Font'),
            NameObject('/Subtype'): NameObject('/Type1'),
            NameObject('/BaseFont'): NameObject('/Helvetica'),
        }
    )
    page[NameObject('/Resources')] = DictionaryObject(
        {NameObject('/Font'): DictionaryObject({NameObject('/F1'): font})}
    )
    content = DecodedStreamObject()
    content.set_data(
        b'BT /F1 11 Tf 20 370 Td ' + b' 0 -16 Td '.join(f'({text}) Tj'.encode() for text in LINES) + b' ET'
    )
    page[NameObject('/Contents')] = writer._add_object(content)  # noqa: SLF001
    return writer


def mixed_pdf() -> bytes:
    """Page 1 the shortbread's text; page 2 a scan: cream, with a brown band where a heading would be."""
    scan = Image.new('RGB', (300, 400), (239, 230, 216))
    scan.paste((120, 90, 60), (30, 40, 270, 80))
    scanned = io.BytesIO()
    scan.save(scanned, 'PDF', resolution=72)
    writer = text_page()
    writer.append(io.BytesIO(scanned.getvalue()))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_a_mixed_pdf_shows_page_by_page_beside_its_review(page: Page, server, tmp_path):
    original = tmp_path / 'shortbread-booklet.pdf'
    original.write_bytes(mixed_pdf())
    page.goto(f'{server.url}/imports')
    page.get_by_role('radio', name='PDF or photo').check()
    page.locator('#import-file').set_input_files(original)
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    job_id = page.url.rsplit('/', 1)[-1]

    # The draft as a reading leaves it: the lines as the PDF writes them.
    lines = [
        {'text': text, 'quantity_text': text.split(' g ')[0] + ' g', 'name': text.split(' g ')[1]} for text in LINES[1:]
    ]
    stored = server.api.put(
        f'/api/imports/{job_id}/draft', json={'title': LINES[0], 'lines': lines, 'steps': [{'text': 'Bake it.'}]}
    )
    assert stored.status_code == 200, stored.text
    page.reload()
    expect(page.get_by_label('Title')).to_have_value('Invented sesame shortbread')

    # On a phone, the Original is a sheet, opened at the line being worked on: its page's text, the line marked.
    line(page, 2).get_by_role('button', name=re.compile('^Edit line 2')).click()
    page.get_by_role('button', name='More actions').click()
    page.get_by_role('menuitem', name='Show source').click()
    sheet = page.get_by_role('dialog', name='Original')
    expect(sheet.locator('mark')).to_have_text('60 g sweet rice flour')
    expect(sheet.locator('.page-mark')).to_have_text('Page 1')
    expect(sheet.get_by_label('The original’s text')).to_contain_text('200 g plain flour')
    expect(sheet.get_by_text('Page 1 of 2')).to_be_visible()

    # The next page is a scan: its picture, re-encoded by the server, loaded and drawn at its own shape.
    sheet.get_by_role('button', name='Page 2, next page').click()
    picture = sheet.get_by_role('img', name='Page 2, a scanned page')
    expect(picture).to_be_visible()
    expect(sheet.get_by_label('The original’s text')).to_have_count(0)
    page.wait_for_function(
        'image => image.complete && image.naturalWidth === 300 && image.naturalHeight === 400',
        arg=picture.element_handle(),
    )
    served = server.api.get(picture.get_attribute('src'))
    assert (served.status_code, served.headers['content-type']) == (200, 'image/jpeg')
    assert served.headers['x-content-type-options'] == 'nosniff'
    expect(sheet.get_by_text('Page 2 of 2')).to_be_visible()
    expect(sheet.get_by_role('button', name='Next page')).to_be_disabled()

    # "Download the PDF" stays, and gives the file back as it was imported.
    with page.expect_download() as download:
        sheet.get_by_role('link', name='Download the PDF').click()
    assert download.value.path().read_bytes() == original.read_bytes()

    # Back on page 1, the line is marked again.
    sheet.get_by_role('button', name='Page 1, previous page').click()
    expect(sheet.locator('mark')).to_have_text('60 g sweet rice flour')
