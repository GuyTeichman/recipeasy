"""Splitting a PDF into page ranges (#45), in a separate process with limits: the PDF is untrusted."""

import io
import random
import zlib

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    FloatObject,
    IndirectObject,
    NameObject,
    NumberObject,
    PdfObject,
    StreamObject,
)

from recipeasy import pdf_pages


def pdf(pages: int, *, password: str | None = None) -> bytes:
    """An invented PDF of blank pages, page n being 100 + n points wide, so a part shows which pages it holds."""
    writer = PdfWriter()
    for n in range(1, pages + 1):
        writer.add_blank_page(width=100 + n, height=200)
    if password is not None:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def widths(data: bytes) -> list[int]:
    return [int(page.mediabox.width) for page in PdfReader(io.BytesIO(data)).pages]


def test_counts_the_pages(tmp_path):
    assert pdf_pages.count(pdf(3), tmp_path) == 3


def test_splits_into_the_ranges_asked_for_which_may_overlap(tmp_path):
    parts = pdf_pages.split(pdf(5), [(1, 3), (3, 5)], tmp_path)
    assert [widths(part) for part in parts] == [[101, 102, 103], [103, 104, 105]]


def test_leaves_nothing_behind(tmp_path):
    pdf_pages.split(pdf(2), [(1, 1), (2, 2)], tmp_path)
    pdf_pages.count(pdf(2), tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('data', [b'not a pdf', b'%PDF-1.7\n' + b'\x00' * 100])
def test_an_unreadable_pdf_is_refused(tmp_path, data):
    with pytest.raises(pdf_pages.PdfPagesError, match='could not be read'):
        pdf_pages.count(data, tmp_path)


def test_an_encrypted_pdf_is_refused(tmp_path):
    with pytest.raises(pdf_pages.PdfPagesError, match='encrypted'):
        pdf_pages.count(pdf(2, password='invented'), tmp_path)


def test_a_pdf_over_the_page_limit_is_refused(tmp_path):
    with pytest.raises(pdf_pages.PdfPagesError, match='over 3 pages'):
        pdf_pages.count(pdf(4), tmp_path, max_pages=3)


def test_a_range_outside_the_pdf_is_refused(tmp_path):
    with pytest.raises(ValueError):
        pdf_pages.split(pdf(2), [(2, 3)], tmp_path)


def test_a_pdf_that_takes_too_long_is_given_up(tmp_path):
    with pytest.raises(pdf_pages.PdfPagesError, match='took too long'):
        pdf_pages.count(pdf(2), tmp_path, timeout_s=0.001)
    assert list(tmp_path.iterdir()) == []


def test_a_pdf_with_no_pages_is_refused(tmp_path):
    with pytest.raises(pdf_pages.PdfPagesError, match='could not be read'):
        pdf_pages.count(pdf(0), tmp_path)


def test_splitting_stops_past_its_output_limit(tmp_path):
    with pytest.raises(pdf_pages.PdfPagesError, match='could not be read'):
        pdf_pages.split(pdf(3), [(1, 3)] * 4, tmp_path, max_output_bytes=100)
    assert list(tmp_path.iterdir()) == []


def test_work_left_by_a_crash_is_swept(tmp_path):
    left = tmp_path / '.pdf-abc123'
    left.mkdir()
    (left / 'in.pdf').write_bytes(b'%PDF-1.7 private')
    keep = tmp_path / 'imports'
    keep.mkdir()
    assert pdf_pages.sweep(tmp_path) == 1
    assert list(tmp_path.iterdir()) == [keep]


# ---- a part carries only the images its own pages draw ----
# A browser-printed PDF can give every page one shared resources dictionary listing every page's image, though each
# page draws only its own; copied as it is, every part would carry them all and splitting would never shrink it.

IMAGE_BYTES = 20_000  # each invented image: random bytes, so no filter shrinks them and a part's size counts them


def image(writer: PdfWriter, n: int) -> IndirectObject:
    """An invented grey image, 10 + n pixels wide, so the image a page draws shows which one it is."""
    width = 10 + n
    stream = DecodedStreamObject()
    stream.set_data(random.Random(n).randbytes(width * (IMAGE_BYTES // width)))
    stream.update(
        {
            NameObject('/Type'): NameObject('/XObject'),
            NameObject('/Subtype'): NameObject('/Image'),
            NameObject('/Width'): NumberObject(width),
            NameObject('/Height'): NumberObject(IMAGE_BYTES // width),
            NameObject('/ColorSpace'): NameObject('/DeviceGray'),
            NameObject('/BitsPerComponent'): NumberObject(8),
        }
    )
    return writer._add_object(stream)


def form(writer: PdfWriter, draws: str) -> IndirectObject:
    """An invented form XObject that itself draws `draws`, which is found in the page's own resources."""
    stream = DecodedStreamObject()
    stream.set_data(f'q {draws} Do Q'.encode())
    stream.update(
        {
            NameObject('/Type'): NameObject('/XObject'),
            NameObject('/Subtype'): NameObject('/Form'),
            NameObject('/BBox'): ArrayObject([NumberObject(0), NumberObject(0), NumberObject(10), NumberObject(10)]),
        }
    )
    return writer._add_object(stream)


def flate(data: bytes) -> StreamObject:
    stream = StreamObject()
    stream._data = data
    stream[NameObject('/Filter')] = NameObject('/FlateDecode')
    return stream


def shared_pdf(
    contents: list[bytes | list[StreamObject]],
    *,
    images: int,
    forms: dict[str, str] | None = None,
    more: dict[str, PdfObject] | None = None,
    annots: list[DictionaryObject] | None = None,
) -> bytes:
    """An invented PDF whose pages all share one resources dictionary listing `images` images (/I0…), `forms` and
    any `more` resources; page n's content is contents[n], plain bytes or a list of streams. `annots` go on page 1."""
    writer = PdfWriter()
    xobjects = DictionaryObject({NameObject(f'/I{n}'): image(writer, n) for n in range(images)})
    for name, draws in (forms or {}).items():
        xobjects[NameObject(name)] = form(writer, draws)
    resources = DictionaryObject({NameObject('/XObject'): xobjects})
    resources.update({NameObject(key): value for key, value in (more or {}).items()})
    resources = writer._add_object(resources)
    for n, content in enumerate(contents):
        page = writer.add_blank_page(width=100, height=100)
        if isinstance(content, bytes):
            stream = DecodedStreamObject()
            stream.set_data(content)
            page[NameObject('/Contents')] = writer._add_object(stream)
        else:
            page[NameObject('/Contents')] = ArrayObject([writer._add_object(stream) for stream in content])
        page[NameObject('/Resources')] = resources
        if n == 0 and annots:
            page[NameObject('/Annots')] = ArrayObject([writer._add_object(annot) for annot in annots])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def drawn(n: int) -> bytes:
    return f'q 10 0 0 10 0 0 cm /I{n} Do Q'.encode()


def xobjects(data: bytes) -> list[dict[str, int | str]]:
    """Per page of a part: each XObject name it keeps, with its image's width (or its subtype, if not an image)."""
    result = []
    for page in PdfReader(io.BytesIO(data)).pages:
        found = page['/Resources'].get_object().get('/XObject', {})
        found = found.get_object() if found else {}
        kept = {}
        for name, ref in found.items():
            obj = ref.get_object()
            kept[name] = int(obj['/Width']) if obj['/Subtype'] == '/Image' else obj['/Subtype']
        result.append(kept)
    return result


def test_a_part_keeps_only_the_images_its_pages_draw(tmp_path):
    data = shared_pdf([drawn(n) for n in range(8)], images=8)
    assert len(data) > 8 * IMAGE_BYTES  # the original carries all eight once
    one, four = pdf_pages.split(data, [(3, 3), (5, 8)], tmp_path)
    assert len(one) < 2 * IMAGE_BYTES
    assert 4 * IMAGE_BYTES < len(four) < 5 * IMAGE_BYTES
    assert xobjects(one) == [{'/I2': 12}]
    assert xobjects(four) == [{'/I4': 14}, {'/I5': 15}, {'/I6': 16}, {'/I7': 17}]


def test_a_page_drawing_several_images_keeps_each(tmp_path):
    data = shared_pdf([drawn(0) + b'\n' + drawn(3), drawn(1)], images=4)
    (part,) = pdf_pages.split(data, [(1, 1)], tmp_path)
    assert xobjects(part) == [{'/I0': 10, '/I3': 13}]


def test_a_page_drawing_a_form_keeps_its_resources_whole(tmp_path):
    # the form draws /I1 from the page's resources, which the page's own content never names
    data = shared_pdf([b'q /F0 Do Q', drawn(2)], images=3, forms={'/F0': '/I1'})
    first, second = pdf_pages.split(data, [(1, 1), (2, 2)], tmp_path)
    assert xobjects(first) == [{'/I0': 10, '/I1': 11, '/I2': 12, '/F0': '/Form'}]
    assert xobjects(second) == [{'/I2': 12}]


def test_a_page_whose_content_cannot_be_read_keeps_its_resources_whole(tmp_path):
    data = shared_pdf([[flate(b'not flate at all')], drawn(1)], images=3)
    first, second = pdf_pages.split(data, [(1, 1), (2, 2)], tmp_path)
    assert xobjects(first) == [{'/I0': 10, '/I1': 11, '/I2': 12}]
    assert xobjects(second) == [{'/I1': 11}]


@pytest.mark.parametrize(
    'content',
    [
        b'q /I0 % a comment\n Do Q',  # a Do the reading cannot pair with its name
        b'q /I#30 Do Q',  # a name written with an escape, which is /I0 but not spelled so
        b'q /I9 Do Q',  # a name the page's own XObject list does not hold
        b'BT ET',  # a page that draws no XObject at all (or whose content read as nothing)
    ],
)
def test_a_page_whose_drawing_is_not_plain_keeps_its_resources_whole(tmp_path, content):
    data = shared_pdf([content], images=2)
    (part,) = pdf_pages.split(data, [(1, 1)], tmp_path)
    assert xobjects(part) == [{'/I0': 10, '/I1': 11}]


def test_a_content_stream_cut_short_keeps_the_resources_whole(tmp_path):
    # a Flate stream cut off before its end decodes, without complaint, to only its first part: /I1 is in the rest
    whole = zlib.compress(drawn(0) + b'\n' + random.Random(0).randbytes(4000).hex().encode() + b'\n' + drawn(1))
    data = shared_pdf([[flate(whole[: len(whole) // 2])]], images=2)
    (part,) = pdf_pages.split(data, [(1, 1)], tmp_path)
    assert xobjects(part) == [{'/I0': 10, '/I1': 11}]


def test_a_page_of_several_content_streams_keeps_the_images_of_each(tmp_path):
    data = shared_pdf([[flate(zlib.compress(drawn(0))), flate(zlib.compress(drawn(2)))]], images=3)
    (part,) = pdf_pages.split(data, [(1, 1)], tmp_path)
    assert xobjects(part) == [{'/I0': 10, '/I2': 12}]


def soft_mask() -> DictionaryObject:
    return DictionaryObject({NameObject('/SMask'): DictionaryObject({NameObject('/S'): NameObject('/Luminosity')})})


def type3_font() -> DictionaryObject:
    return DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type3')})


def plain_font() -> DictionaryObject:
    return DictionaryObject(
        {
            NameObject('/Type'): NameObject('/Font'),
            NameObject('/Subtype'): NameObject('/Type1'),
            NameObject('/BaseFont'): NameObject('/Helvetica'),
        }
    )


def no_resources_appearance() -> DictionaryObject:
    stream = DecodedStreamObject()
    stream.set_data(b'/I1 Do')
    stream[NameObject('/Subtype')] = NameObject('/Form')
    return DictionaryObject(
        {
            NameObject('/Type'): NameObject('/Annot'),
            NameObject('/Subtype'): NameObject('/Stamp'),
            NameObject('/Rect'): ArrayObject([FloatObject(0)] * 4),
            NameObject('/AP'): DictionaryObject({NameObject('/N'): stream}),
        }
    )


@pytest.mark.parametrize(
    ('more', 'annots'),
    [
        # each of these can draw from the page's resources what its content stream never names
        ({'/Pattern': DictionaryObject({NameObject('/P0'): DictionaryObject()})}, None),
        ({'/ExtGState': DictionaryObject({NameObject('/G0'): soft_mask()})}, None),
        ({'/Font': DictionaryObject({NameObject('/T3'): type3_font()})}, None),
        ({}, [no_resources_appearance()]),
    ],
    ids=['pattern', 'soft mask', 'type3 font', 'appearance without resources'],
)
def test_a_page_whose_other_resources_can_draw_keeps_them_whole(tmp_path, more, annots):
    data = shared_pdf([drawn(0)], images=2, more=more, annots=annots)
    (part,) = pdf_pages.split(data, [(1, 1)], tmp_path)
    assert xobjects(part) == [{'/I0': 10, '/I1': 11}]


def test_plain_fonts_and_states_do_not_stop_the_pruning(tmp_path):
    plain_state = DictionaryObject({NameObject('/CA'): FloatObject(0.5), NameObject('/SMask'): NameObject('/None')})
    more = {
        '/Font': DictionaryObject({NameObject('/F1'): plain_font()}),
        '/ExtGState': DictionaryObject({NameObject('/G0'): plain_state}),
    }
    data = shared_pdf([drawn(0)], images=2, more=more)
    (part,) = pdf_pages.split(data, [(1, 1)], tmp_path)
    assert xobjects(part) == [{'/I0': 10}]
    page = PdfReader(io.BytesIO(part)).pages[0]
    assert set(page['/Resources']) == {'/XObject', '/Font', '/ExtGState'}  # every other resource kept


# ---- the one image an image-only page draws (#220) ----


def photo_pdf(size=(300, 400), color='red') -> bytes:
    """A PDF as Pillow writes a photo: one page, exactly the image's size at 72 dpi, drawing it once over all of it."""
    out = io.BytesIO()
    image = Image.new('RGB', size, color)
    image.paste((0, 0, 255), (size[0] // 2, 0, size[0], size[1] // 2))  # top right quarter blue
    image.save(out, 'PDF', resolution=72)
    return out.getvalue()


def drawing(content: bytes, *, width=300, height=400, copies=1) -> bytes:
    """A page of `width` x `height` points whose content is `content`, its resources naming /Im0../Im{copies-1}, each
    the image of `photo_pdf()`."""
    source = PdfReader(io.BytesIO(photo_pdf()))
    image_ref = source.pages[0]['/Resources']['/XObject'].raw_get(next(iter(source.pages[0]['/Resources']['/XObject'])))
    writer = PdfWriter()
    page = writer.add_blank_page(width=width, height=height)
    image = writer._add_object(image_ref.get_object().clone(writer))  # noqa: SLF001
    xobjects = DictionaryObject({NameObject(f'/Im{n}'): image for n in range(copies)})
    page[NameObject('/Resources')] = DictionaryObject({NameObject('/XObject'): xobjects})
    stream = DecodedStreamObject()
    stream.set_data(content)
    page[NameObject('/Contents')] = writer._add_object(stream)  # noqa: SLF001
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_an_image_only_page_gives_its_image_and_where_it_lies(tmp_path):
    drawn = pdf_pages.page_image(photo_pdf(), 1, tmp_path)
    assert drawn is not None
    assert drawn.page == (0.0, 0.0, 300.0, 400.0)
    assert drawn.image == (0.0, 0.0, 300.0, 400.0)
    with Image.open(io.BytesIO(drawn.data)) as image:
        assert image.size == (300, 400)
        assert image.convert('RGB').getpixel((290, 10))[2] > 200  # top right: blue, so the image is upright
    assert list(tmp_path.iterdir()) == []


def test_an_image_drawn_by_a_nested_matrix_over_the_page_counts(tmp_path):
    # 1.5 x 2 inside 200 x 200 at (-1, -1): the image lies from (-1, -1) to (299, 399), covering the 300 x 400 page.
    data = drawing(b'q 1.5 0 0 2 -1 -1 cm q 200 0 0 200 0 0 cm /Im0 Do Q Q')
    drawn = pdf_pages.page_image(data, 1, tmp_path)
    assert drawn is not None
    assert drawn.image == pytest.approx((-1.0, -1.0, 299.0, 399.0))


@pytest.mark.parametrize(
    ('content', 'copies'),
    [
        (b'BT /F1 12 Tf 72 700 Td (Invented scones) Tj ET', 1),  # text, no image
        (b'q 300 0 0 400 0 0 cm /Im0 Do Q BT /F1 12 Tf (Serves 8) Tj ET', 1),  # an image and text
        (b'q 300 0 0 200 0 0 cm /Im0 Do Q q 300 0 0 200 0 200 cm /Im1 Do Q', 2),  # two images
        (b'q 300 0 0 400 0 0 cm /Im0 Do Q q 300 0 0 400 0 0 cm /Im0 Do Q', 1),  # one image drawn twice
        (b'q 150 0 0 200 0 0 cm /Im0 Do Q', 1),  # one image over a quarter of the page
        (b'q 0 400 -300 0 300 0 cm /Im0 Do Q', 1),  # turned a quarter
        (b'q -300 0 0 400 300 0 cm /Im0 Do Q', 1),  # mirrored
        (b'q 300 0 0 400 0 0 cm 0 0 1 rg /Im0 Do Q', 1),  # anything else in the content
        (b'q 300 0 0 400 0 0 cm /Missing Do Q', 1),  # an image the page does not have
        (b'', 1),  # nothing drawn
    ],
)
def test_any_page_but_one_image_over_all_of_it_gives_none(tmp_path, content, copies):
    assert pdf_pages.page_image(drawing(content, copies=copies), 1, tmp_path) is None


def test_a_page_outside_the_pdf_or_an_unreadable_pdf_gives_none(tmp_path):
    assert pdf_pages.page_image(photo_pdf(), 2, tmp_path) is None
    assert pdf_pages.page_image(b'not a pdf', 1, tmp_path) is None
