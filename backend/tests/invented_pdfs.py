"""Invented PDFs for a PDF's Original shown page by page (#344): a page of text, a scanned page, a blank page.

Each is built here, from nothing: no real recipe, no file from outside. A scanned page is a picture as Pillow writes
one, a page exactly the picture's size drawing it once over all of it, as a scanner's PDF does.
"""

import io

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def _written(writer: PdfWriter) -> bytes:
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def text_page(*lines: str) -> bytes:
    """A 300 x 400 pt page writing `lines` one under another in plain Helvetica (ASCII only)."""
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
    shown = b' 0 -16 Td '.join(
        b'(' + line.encode('ascii').replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)') + b') Tj'
        for line in lines
    )
    content = DecodedStreamObject()
    content.set_data(b'BT /F1 11 Tf 20 370 Td ' + shown + b' ET')
    page[NameObject('/Contents')] = writer._add_object(content)  # noqa: SLF001
    return _written(writer)


def scanned_page(size: tuple[int, int] = (300, 400), mode: str = 'RGB') -> bytes:
    """A scanned page: a picture of `size` pixels, cream with a brown band where a heading would be."""
    image = Image.new(mode, size, 'white' if mode == 'L' else (239, 230, 216))
    if mode == 'RGB':
        image.paste((120, 90, 60), (size[0] // 10, size[1] // 10, size[0] * 9 // 10, size[1] // 5))
    out = io.BytesIO()
    image.save(out, 'PDF', resolution=72)
    return out.getvalue()


def blank_page() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=400)
    return _written(writer)


def joined(*parts: bytes) -> bytes:
    """The pages of each PDF in turn, as one PDF."""
    writer = PdfWriter()
    for part in parts:
        writer.append(io.BytesIO(part))
    return _written(writer)


def with_picture_bytes(data: bytes, stored: bytes) -> bytes:
    """The PDF with its (first page's) JPEG picture's stored bytes replaced by `stored`: what a crafted file can put
    where a scan's picture should be, which the worker hands back as it is stored."""
    writer = PdfWriter()
    writer.append(io.BytesIO(data))
    for ref in writer.pages[0]['/Resources']['/XObject'].values():
        ref.get_object()._data = stored  # noqa: SLF001
    return _written(writer)
