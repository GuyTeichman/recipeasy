"""Invented PDFs for a PDF's Original shown page by page (#344): a page of text, a scanned page, a blank page.

Each is built here, from nothing: no real recipe, no file from outside. A scanned page is a picture as Pillow writes
one, a page exactly the picture's size drawing it once over all of it, as a scanner's PDF does.
"""

import io

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, RectangleObject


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


def screenshot_pages(*heights: int) -> bytes:
    """A long screenshot as a browser saves it to PDF: cut into US-letter pages (612 x 792 pt), each drawing its piece,
    576 pt wide and `heights` tall (one pixel a point), from the top margin down, and nothing else. A last short height
    is the screenshot's tail: 576 x 150 covers 0.178 of the page, where a scan covers 0.85 or more."""
    writer = PdfWriter()
    for shade, height in enumerate(heights):
        piece = Image.new('RGB', (576, height), (239, 230 - 20 * shade, 216))
        out = io.BytesIO()
        piece.save(out, 'PDF', resolution=72)
        writer.append(io.BytesIO(out.getvalue()))
        page = writer.pages[-1]
        [name] = list(page['/Resources']['/XObject'])
        page.mediabox = RectangleObject((0, 0, 612, 792))
        page.cropbox = RectangleObject((0, 0, 612, 792))
        content = DecodedStreamObject()
        content.set_data(f'q 576 0 0 {height} 18 {792 - 24 - height} cm {name} Do Q'.encode())
        page[NameObject('/Contents')] = writer._add_object(content)  # noqa: SLF001
    return _written(writer)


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


def hebrew_text_page(*lines: str) -> bytes:
    """A page writing Hebrew `lines` as a PDF lays right-to-left text out: glyphs left to right, so each line's words
    in reverse and each Hebrew word mirrored (numbers as they are). A simple font whose ToUnicode maps byte codes to
    the Hebrew letters lets the text be read back."""
    letters = sorted({char for line in lines for char in line if '\u0590' <= char <= '\u05ff'})
    codes = {char: 0xA0 + n for n, char in enumerate(letters)}
    cmap = (
        '/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /Invented def '
        f'1 begincodespacerange <00> <FF> endcodespacerange {len(codes)} beginbfchar '
        + ' '.join(f'<{code:02X}> <{ord(char):04X}>' for char, code in codes.items())
        + ' endbfchar endcmap CMapName currentdict /CMap defineresource pop end end'
    )
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=400)
    to_unicode = DecodedStreamObject()
    to_unicode.set_data(cmap.encode())
    font = DictionaryObject(
        {
            NameObject('/Type'): NameObject('/Font'),
            NameObject('/Subtype'): NameObject('/Type1'),
            NameObject('/BaseFont'): NameObject('/Helvetica'),
            NameObject('/ToUnicode'): writer._add_object(to_unicode),  # noqa: SLF001
        }
    )
    page[NameObject('/Resources')] = DictionaryObject(
        {NameObject('/Font'): DictionaryObject({NameObject('/F1'): font})}
    )

    def drawn(line: str) -> bytes:
        visual = ' '.join(word if word.isdigit() else word[::-1] for word in reversed(line.split(' ')))
        return bytes(codes.get(char, ord(char)) for char in visual)

    shown = b' 0 -16 Td '.join(b'<' + drawn(line).hex().encode() + b'> Tj' for line in lines)
    content = DecodedStreamObject()
    content.set_data(b'BT /F1 11 Tf 20 370 Td ' + shown + b' ET')
    page[NameObject('/Contents')] = writer._add_object(content)  # noqa: SLF001
    return _written(writer)
