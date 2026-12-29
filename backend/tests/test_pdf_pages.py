"""Splitting a PDF into page ranges (#45), in a separate process with limits: the PDF is untrusted."""

import io
import random
import zlib

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    BooleanObject,
    DecodedStreamObject,
    DictionaryObject,
    FloatObject,
    IndirectObject,
    NameObject,
    NumberObject,
    PdfObject,
    StreamObject,
    TextStringObject,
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


def bad_checksum(data: bytes) -> bytes:
    """Flate data whose deflate part is whole, but whose 4-byte Adler-32 checksum after it is wrong, as some PDF
    writers emit it (#254)."""
    compressed = zlib.compress(data)
    return compressed[:-4] + bytes(byte ^ 0xFF for byte in compressed[-4:])


def test_a_content_stream_with_a_wrong_checksum_is_read_and_pruned(tmp_path):
    data = shared_pdf([[flate(bad_checksum(drawn(1)))]], images=3)
    (part,) = pdf_pages.split(data, [(1, 1)], tmp_path)
    assert xobjects(part) == [{'/I1': 11}]


TEXT = b'q 572 0 0 751.94 20 20 cm /I0 Do Q\n' * 50  # 1750 bytes, by hand: 35 a line


@pytest.mark.parametrize('limit', [len(TEXT), 10_000])
def test_inflating_reads_a_whole_stream_up_to_its_limit(limit):
    assert pdf_pages._inflated(zlib.compress(TEXT), limit) == TEXT


def test_inflating_accepts_a_whole_stream_whose_checksum_is_wrong():
    with pytest.raises(zlib.error):
        zlib.decompress(bad_checksum(TEXT))  # what strict reading made of it
    assert pdf_pages._inflated(bad_checksum(TEXT), 10_000) == TEXT


def test_inflating_accepts_a_whole_stream_whose_checksum_is_missing():
    # the checksum is never read, so one cut off, wholly or in part, is no different from a wrong one
    assert pdf_pages._inflated(zlib.compress(TEXT)[:-4], 10_000) == TEXT
    assert pdf_pages._inflated(zlib.compress(TEXT)[:-1], 10_000) == TEXT


@pytest.mark.parametrize(
    'raw',
    [
        zlib.compress(TEXT)[:-6],  # cut off before the deflate data ends
        zlib.compress(TEXT)[:2],  # only the header
        b'',
        b'\x78',
        b'\x78\x9c' + b'\xff' * 20,  # deflate data that is not deflate (an invalid block type)
        b'\x78\x9d' + zlib.compress(TEXT)[2:],  # a header failing its own check (0x789d is not a multiple of 31)
        b'\x79\x18' + zlib.compress(TEXT)[2:],  # a method other than deflate (9, not 8); its check bits right
        b'\x88\x1c' + zlib.compress(TEXT)[2:],  # a window past 32 KiB (8, past 7); its check bits right
        b'\x78\xbb' + zlib.compress(TEXT)[2:],  # a header asking for a preset dictionary
        b'not flate at all',
    ],
)
def test_inflating_refuses_a_stream_cut_short_corrupt_or_with_a_bad_header(raw):
    assert pdf_pages._inflated(raw, 10_000) is None


def test_inflating_refuses_a_stream_past_its_limit():
    assert pdf_pages._inflated(zlib.compress(TEXT), len(TEXT) - 1) is None
    assert pdf_pages._inflated(bad_checksum(TEXT), len(TEXT) - 1) is None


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


def image_size(data: bytes | None) -> tuple[int, int]:
    assert data is not None
    with Image.open(io.BytesIO(data)) as image:
        return image.size


def test_an_image_only_page_gives_its_image_and_where_it_lies(tmp_path):
    found = pdf_pages.page_images(photo_pdf(), 1, tmp_path)
    assert found == pdf_pages.PageImages(
        page=(0.0, 0.0, 300.0, 400.0), images=((0.0, 0.0, 300.0, 400.0),), plain=(True,)
    )
    data = pdf_pages.image_data(photo_pdf(), 1, 0, tmp_path)
    with Image.open(io.BytesIO(data)) as image:
        assert image.size == (300, 400)
        assert image.convert('RGB').getpixel((290, 10))[2] > 200  # top right: blue, so the image is upright
    assert list(tmp_path.iterdir()) == []


def test_an_image_drawn_by_a_nested_matrix_lies_where_the_matrices_put_it(tmp_path):
    # 200 x 200 inside 1.5 x 2 at (-1, -1): x -1 + 1.5 x 0..200 = -1..299, y -1 + 2 x 0..200 = -1..399.
    data = drawing(b'q 1.5 0 0 2 -1 -1 cm q 200 0 0 200 0 0 cm /Im0 Do Q Q')
    found = pdf_pages.page_images(data, 1, tmp_path)
    assert len(found.images) == 1 and found.images[0] == pytest.approx((-1.0, -1.0, 299.0, 399.0))


# A printed web page (#246): a heading, the dish photo in the top half, the method below it. 600 x 800 pt.
TEXT = b'BT /F1 24 Tf 72 740 Td (Invented lemon loaf) Tj ET BT /F1 11 Tf 72 300 Td (Beat the eggs.) Tj ET '
PHOTO_AND_TEXT = TEXT + b'q 400 0 0 300 100 400 cm /Im0 Do Q 0 0 1 rg 72 200 400 2 re f'


def test_a_page_of_text_and_a_photo_gives_the_photo_and_where_it_lies(tmp_path):
    data = drawing(PHOTO_AND_TEXT, width=600, height=800)
    found = pdf_pages.page_images(data, 1, tmp_path)
    # 400 x 300 at (100, 400): 100..500 x 400..700.
    assert found == pdf_pages.PageImages(
        page=(0.0, 0.0, 600.0, 800.0), images=((100.0, 400.0, 500.0, 700.0),), plain=(True,)
    )
    assert image_size(pdf_pages.image_data(data, 1, 0, tmp_path)) == (300, 400)  # the image's own pixels


def test_a_page_of_two_photos_gives_each_in_drawing_order(tmp_path):
    content = TEXT + b'q 200 0 0 150 50 500 cm /Im0 Do Q q 1 0 0 1 300 0 cm q 250 0 0 200 0 100 cm /Im1 Do Q Q'
    found = pdf_pages.page_images(drawing(content, width=600, height=800, copies=2), 1, tmp_path)
    # 50..250 x 500..650; then 300 + 0..250 = 300..550 x 100..300.
    assert found.images == ((50.0, 500.0, 250.0, 650.0), (300.0, 100.0, 550.0, 300.0))


@pytest.mark.parametrize(
    'content',
    [
        b'q 0 400 -300 0 300 0 cm /Im0 Do Q',  # turned a quarter
        b'q -300 0 0 400 300 0 cm /Im0 Do Q',  # mirrored
        b'q 300 0 0 -400 0 400 cm /Im0 Do Q',  # upside down
        b'q 300 0 100 400 0 0 cm /Im0 Do Q',  # skewed
    ],
)
def test_an_image_drawn_turned_mirrored_or_skewed_is_not_offered(tmp_path, content):
    # Kept in the list, so a box over it is not taken for an image under it, but it is never cut.
    found = pdf_pages.page_images(drawing(content), 1, tmp_path)
    assert len(found.images) == 1 and found.plain == (False,)
    assert pdf_pages.image_data(drawing(content), 1, 0, tmp_path) is None


def test_a_y_flipped_page_drawing_its_image_flipped_back_is_plain(tmp_path):
    # As a browser prints: the page flipped (y down from the top), each image flipped back. Net: 300 x 400 at 0, 0.
    found = pdf_pages.page_images(drawing(b'1 0 0 -1 0 400 cm q 300 0 0 -400 0 400 cm /Im0 Do Q'), 1, tmp_path)
    assert found.images == ((0.0, 0.0, 300.0, 400.0),) and found.plain == (True,)


def test_an_image_wholly_off_the_page_or_missing_is_left_out(tmp_path):
    content = b'q 100 0 0 100 1000 1000 cm /Im0 Do Q q 100 0 0 100 0 0 cm /Missing Do Q'
    found = pdf_pages.page_images(drawing(content), 1, tmp_path)
    assert found.images == ()


def image_form(writer: PdfWriter, image_ref, content: bytes, *, matrix=None, resources=True) -> IndirectObject:
    """An invented form XObject drawing `content`, with /Im0 in its own resources (unless not `resources`)."""
    stream = DecodedStreamObject()
    stream.set_data(content)
    stream.update(
        {
            NameObject('/Type'): NameObject('/XObject'),
            NameObject('/Subtype'): NameObject('/Form'),
            NameObject('/BBox'): ArrayObject([NumberObject(0), NumberObject(0), NumberObject(500), NumberObject(500)]),
        }
    )
    if matrix is not None:
        stream[NameObject('/Matrix')] = ArrayObject([FloatObject(value) for value in matrix])
    if resources:
        stream[NameObject('/Resources')] = DictionaryObject(
            {NameObject('/XObject'): DictionaryObject({NameObject('/Im0'): image_ref})}
        )
    return writer._add_object(stream)  # noqa: SLF001


def form_page(content: bytes, forms) -> bytes:
    """A 300 x 400 pt page whose content is `content`; `forms(writer, image_ref)` gives its /F0, /F1, ..."""
    source = PdfReader(io.BytesIO(photo_pdf()))
    xobjects = source.pages[0]['/Resources']['/XObject']
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=400)
    image_ref = writer._add_object(xobjects[next(iter(xobjects))].clone(writer))  # noqa: SLF001
    named = DictionaryObject({NameObject(f'/F{n}'): ref for n, ref in enumerate(forms(writer, image_ref))})
    page[NameObject('/Resources')] = DictionaryObject({NameObject('/XObject'): named})
    stream = DecodedStreamObject()
    stream.set_data(content)
    page[NameObject('/Contents')] = writer._add_object(stream)  # noqa: SLF001
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_an_image_drawn_in_a_form_with_its_own_resources_lies_where_the_form_puts_it(tmp_path):
    # Image 100 x 50 at the form's origin; the form's matrix moves it by (10, 10); the page's scales it 2x from (50,
    # 50). Image within the form: x 10..110, y 10..60; on the page: 50 + 2 x that = 70..270, 70..170.
    def forms(writer, image_ref):
        return [image_form(writer, image_ref, b'q 100 0 0 50 0 0 cm /Im0 Do Q', matrix=(1, 0, 0, 1, 10, 10))]

    data = form_page(b'q 2 0 0 2 50 50 cm /F0 Do Q', forms)
    found = pdf_pages.page_images(data, 1, tmp_path)
    assert len(found.images) == 1 and found.images[0] == pytest.approx((70.0, 70.0, 270.0, 170.0))
    assert image_size(pdf_pages.image_data(data, 1, 0, tmp_path)) == (300, 400)


def test_a_form_whose_content_checksum_is_wrong_is_followed(tmp_path):
    # Image 100 x 50 at (10, 20) in the form; the page draws the form as it is: so on the page too, 10..110, 20..70
    def forms(writer, image_ref):
        ref = image_form(writer, image_ref, b'')
        ref.get_object()._data = bad_checksum(b'q 100 0 0 50 10 20 cm /Im0 Do Q')
        ref.get_object()[NameObject('/Filter')] = NameObject('/FlateDecode')
        return [ref]

    data = form_page(b'/F0 Do', forms)
    assert pdf_pages.page_images(data, 1, tmp_path).images == ((10.0, 20.0, 110.0, 70.0),)


def test_a_form_that_would_draw_from_the_pages_resources_gives_nothing(tmp_path):
    def forms(writer, image_ref):
        return [image_form(writer, image_ref, b'q 100 0 0 50 0 0 cm /Im0 Do Q', resources=False)]

    assert pdf_pages.page_images(form_page(b'/F0 Do', forms), 1, tmp_path) is None


def test_a_form_without_resources_that_draws_no_image_is_harmless(tmp_path):
    def forms(writer, image_ref):
        return [
            image_form(writer, image_ref, b'0 0 1 rg 0 0 10 10 re f', resources=False),
            image_form(writer, image_ref, b'q 300 0 0 400 0 0 cm /Im0 Do Q'),
        ]

    found = pdf_pages.page_images(form_page(b'/F0 Do /F1 Do', forms), 1, tmp_path)
    assert found.images == ((0.0, 0.0, 300.0, 400.0),)


def test_forms_nested_past_the_limit_give_nothing(tmp_path):
    # /F0 draws itself: followed only so deep, then the page is given up rather than guessed at.
    def forms(writer, image_ref):
        stream = DecodedStreamObject()
        stream.set_data(b'/F0 Do')
        stream.update(
            {
                NameObject('/Type'): NameObject('/XObject'),
                NameObject('/Subtype'): NameObject('/Form'),
                NameObject('/BBox'): ArrayObject([NumberObject(0)] * 4),
            }
        )
        ref = writer._add_object(stream)  # noqa: SLF001
        stream[NameObject('/Resources')] = DictionaryObject(
            {NameObject('/XObject'): DictionaryObject({NameObject('/F0'): ref})}
        )
        return [ref]

    assert pdf_pages.page_images(form_page(b'/F0 Do', forms), 1, tmp_path) is None


@pytest.mark.parametrize(
    'content',
    [
        b'Q q 300 0 0 400 0 0 cm /Im0 Do Q',  # a restore with nothing saved
        b'q 300 0 0 cm /Im0 Do Q',  # a matrix of four numbers
        b'q 300 0 0 400 0 0 cm Do Q',  # a Do with no name
    ],
)
def test_a_page_whose_drawing_cannot_be_followed_gives_nothing(tmp_path, content):
    assert pdf_pages.page_images(drawing(content), 1, tmp_path) is None


def test_a_page_drawing_too_many_images_gives_nothing(tmp_path):
    content = b'q 3 0 0 4 0 0 cm /Im0 Do Q ' * (pdf_pages.MAX_PLACED + 1)
    assert pdf_pages.page_images(drawing(content), 1, tmp_path) is None


def test_a_turned_page_gives_nothing(tmp_path):
    reader = PdfReader(io.BytesIO(photo_pdf()))
    writer = PdfWriter(clone_from=reader)
    writer.pages[0][NameObject('/Rotate')] = NumberObject(90)
    out = io.BytesIO()
    writer.write(out)
    assert pdf_pages.page_images(out.getvalue(), 1, tmp_path) is None


def odd_image_pdf(stored: bytes | None = None, **entries: PdfObject) -> bytes:
    """A page drawing one invented 4 x 4 grey image over all of it, with `entries` changed in its dictionary; its
    data `stored` as given, if given."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=400)
    if stored is None:
        stream = DecodedStreamObject()
        stream.set_data(bytes(range(16)))
    else:
        stream = StreamObject()
        stream._data = stored
    stream.update(
        {
            NameObject('/Type'): NameObject('/XObject'),
            NameObject('/Subtype'): NameObject('/Image'),
            NameObject('/Width'): NumberObject(4),
            NameObject('/Height'): NumberObject(4),
            NameObject('/ColorSpace'): NameObject('/DeviceGray'),
            NameObject('/BitsPerComponent'): NumberObject(8),
        }
    )
    stream.update({NameObject(key): value for key, value in entries.items()})
    page[NameObject('/Resources')] = DictionaryObject(
        {NameObject('/XObject'): DictionaryObject({NameObject('/Im0'): writer._add_object(stream)})}  # noqa: SLF001
    )
    content = DecodedStreamObject()
    content.set_data(b'q 300 0 0 400 0 0 cm /Im0 Do Q')
    page[NameObject('/Contents')] = writer._add_object(content)  # noqa: SLF001
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


@pytest.mark.parametrize(
    'entries',
    [
        {},
        {'/ImageMask': BooleanObject(False)},  # written out on every image by some generators: not a stencil
        {'/Decode': ArrayObject([NumberObject(0), NumberObject(1)])},  # the identity: values as stored
        {'/ColorSpace': ArrayObject([NameObject('/CalGray'), DictionaryObject()])},  # calibrated, as scanners write
    ],
)
def test_a_plain_grey_image_is_decoded(tmp_path, entries):
    assert image_size(pdf_pages.image_data(odd_image_pdf(**entries), 1, 0, tmp_path)) == (4, 4)


@pytest.mark.parametrize(
    'entries',
    [
        {'/Filter': NameObject('/JBIG2Decode')},  # a filter pypdf cannot decode
        {'/ColorSpace': NameObject('/Invented')},  # a colour space it does not know
        {'/ImageMask': BooleanObject(True)},  # a stencil, not a picture
        {'/Decode': ArrayObject([NumberObject(1), NumberObject(0)])},  # inverted: read as stored it would be wrong
        {'/Width': NumberObject(10_000), '/Height': NumberObject(10_000)},  # past the pixel limit
    ],
)
def test_an_image_that_cannot_be_read_plainly_gives_no_data_and_no_crash(tmp_path, entries):
    assert pdf_pages.image_data(odd_image_pdf(**entries), 1, 0, tmp_path) is None


def test_a_flate_image_whose_checksum_is_wrong_is_decoded(tmp_path):
    # pypdf reads such image data itself, by its own recovery: the image keeps every value as stored
    stored = bad_checksum(bytes(range(0, 160, 10)))
    data = pdf_pages.image_data(odd_image_pdf(stored, **{'/Filter': NameObject('/FlateDecode')}), 1, 0, tmp_path)
    with Image.open(io.BytesIO(data)) as image:
        assert image.size == (4, 4)
        assert image.tobytes() == bytes(range(0, 160, 10))


def browser_printed_pdf(content: bytes) -> bytes:
    """A US Letter page (612 x 792 pt) as a browser prints it, its Flate content `content` (stored as given) drawing
    /I0, the JPEG of `photo_pdf()`."""
    source = PdfReader(io.BytesIO(photo_pdf()))
    listed = source.pages[0]['/Resources']['/XObject']
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    photo = writer._add_object(listed.raw_get(next(iter(listed))).get_object().clone(writer))  # noqa: SLF001
    page[NameObject('/Resources')] = DictionaryObject(
        {NameObject('/XObject'): DictionaryObject({NameObject('/I0'): photo})}
    )
    page[NameObject('/Contents')] = writer._add_object(flate(content))  # noqa: SLF001
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_a_page_whose_content_checksum_is_wrong_gives_its_image_and_where_it_lies(tmp_path):
    data = browser_printed_pdf(bad_checksum(b'q 572 0 0 751.94 20 20 cm /I0 Do Q'))
    # by hand: x 20..20 + 572, y 20..20 + 751.94
    assert pdf_pages.page_images(data, 1, tmp_path) == pdf_pages.PageImages(
        page=(0.0, 0.0, 612.0, 792.0), images=((20.0, 20.0, 592.0, 771.94),), plain=(True,)
    )
    assert image_size(pdf_pages.image_data(data, 1, 0, tmp_path)) == (300, 400)


def test_a_page_whose_content_is_cut_short_still_gives_nothing(tmp_path):
    data = browser_printed_pdf(zlib.compress(b'q 572 0 0 751.94 20 20 cm /I0 Do Q')[:-6])
    assert pdf_pages.page_images(data, 1, tmp_path) is None


def test_a_page_outside_the_pdf_an_index_past_its_images_or_an_unreadable_pdf_gives_none(tmp_path):
    assert pdf_pages.page_images(photo_pdf(), 2, tmp_path) is None
    assert pdf_pages.image_data(photo_pdf(), 1, 1, tmp_path) is None
    assert pdf_pages.page_images(b'not a pdf', 1, tmp_path) is None
    assert pdf_pages.image_data(b'not a pdf', 1, 0, tmp_path) is None


# ---- each page as its text or the picture it is, for a model that takes no PDF (#442) ----


def joined(*parts: bytes) -> bytes:
    writer = PdfWriter()
    for part in parts:
        writer.append(io.BytesIO(part))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def with_font(data: bytes) -> bytes:
    """The PDF with /F1 a plain Helvetica on each page, so its text can be read."""
    writer = PdfWriter()
    writer.append(io.BytesIO(data))
    for page in writer.pages:
        page['/Resources'][NameObject('/Font')] = DictionaryObject({NameObject('/F1'): plain_font()})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


WHOLE = b'q 300 0 0 400 0 0 cm /Im0 Do Q '
WORDS = b'BT /F1 11 Tf 20 200 Td (200 g invented flour) Tj ET '
HIDDEN = b'q BT 3 Tr /F1 11 Tf 20 200 Td (2OO g flovr) Tj ET Q '


def read(data: bytes, tmp_path, max_scans=10) -> list[pdf_pages.ReadPage]:
    pages = pdf_pages.read_pages(data, tmp_path, max_scans=max_scans)
    assert list(tmp_path.iterdir()) == []
    return pages


def test_a_scanned_page_is_its_picture_and_a_blank_one_is_blank(tmp_path):
    scan, blank = read(joined(photo_pdf(), pdf(1)), tmp_path)
    assert image_size(scan.scan) == (300, 400)
    assert (scan.text, scan.blank) == ('', False)
    assert blank == pdf_pages.ReadPage(text='', odd=False, scan=None, blank=True, pictures=False, dropped=False)


@pytest.mark.parametrize('content', [HIDDEN + WHOLE, WHOLE + HIDDEN, WORDS + WHOLE])
def test_a_scan_with_the_text_a_scanner_recognised_unseen_is_still_a_scan(tmp_path, content):
    # Hidden by its render mode wherever it is drawn, or lying under the picture.
    [page] = read(with_font(drawing(content)), tmp_path)
    assert image_size(page.scan) == (300, 400)


@pytest.mark.parametrize(
    'content',
    [
        WHOLE + WORDS,  # words over the picture, which alone would lack them
        WHOLE + b'1 1 1 rg 0 0 300 100 re f',  # part of it painted over
        WORDS + b'q 300 0 0 200 0 200 cm /Im0 Do Q',  # half the page, beside words
        b'q 0 400 -300 0 300 0 cm /Im0 Do Q',  # turned on its side
        b'q 300 0 0 200 0 200 cm /Im0 Do Q q 300 0 0 200 0 0 cm /Im1 Do Q',  # in two strips
    ],
)
def test_a_page_that_is_more_than_one_upright_picture_is_no_scan(tmp_path, content):
    [page] = read(with_font(drawing(content, copies=2)), tmp_path)
    assert page.scan is None and page.pictures and not page.blank


LONG = b'BT /F1 5 Tf 20 200 Td (' + b'Mix the invented flour and bake it. ' * 8 + b') Tj ET '


def test_a_word_not_seen_on_a_page_of_text_is_left_out_and_the_rest_kept(tmp_path):
    [page] = read(with_font(drawing(b'q BT 3 Tr /F1 5 Tf 20 300 Td (Unseen) Tj ET Q ' + LONG)), tmp_path)
    assert page.text.startswith('Mix the invented flour') and 'Unseen' not in page.text


@pytest.mark.parametrize('show', [b'[(2OO g) -10 (flovr)] TJ', b"(2OO g flovr) '", b'1 1 (2OO g flovr) "'])
def test_however_it_is_drawn_unseen_text_is_not_the_page_s(tmp_path, show):
    [page] = read(with_font(drawing(LONG + b'BT 3 Tr /F1 5 Tf 20 300 Td ' + show + b' ET')), tmp_path)
    assert page.text.startswith('Mix the invented flour') and 'OO' not in page.text


def test_a_page_mostly_of_text_not_seen_has_none(tmp_path):
    [page] = read(with_font(drawing(WORDS + LONG.replace(b'BT ', b'BT 3 Tr '))), tmp_path)
    assert (page.text, page.scan, page.blank) == ('', None, False)


def test_text_of_no_opacity_is_not_seen(tmp_path):
    writer = PdfWriter()
    writer.append(io.BytesIO(with_font(drawing(WHOLE + b'q /Gs0 gs ' + LONG + b'Q ' + STAMP))))
    state = DictionaryObject({NameObject('/ca'): NumberObject(0)})
    writer.pages[0]['/Resources'][NameObject('/ExtGState')] = DictionaryObject({NameObject('/Gs0'): state})
    out = io.BytesIO()
    writer.write(out)
    [page] = read(out.getvalue(), tmp_path)
    assert (page.text, page.scan) == ('', None)


def turned(data: bytes) -> bytes:
    writer = PdfWriter()
    writer.append(io.BytesIO(data))
    writer.pages[0].rotate(90)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_a_turned_page_is_no_scan(tmp_path):
    [page] = read(turned(photo_pdf()), tmp_path)
    assert page.scan is None and not page.blank


def test_a_page_of_text_gives_its_text_and_says_if_it_has_pictures(tmp_path):
    plain, illustrated = read(
        joined(with_font(drawing(WORDS)), with_font(drawing(WORDS + b'q 150 0 0 200 0 200 cm /Im0 Do Q'))), tmp_path
    )
    assert (plain.text, plain.scan, plain.pictures) == ('200 g invented flour', None, False)
    assert (illustrated.text, illustrated.scan, illustrated.pictures) == ('200 g invented flour', None, True)


def test_even_a_tiny_picture_is_said_since_it_may_be_a_fraction(tmp_path):
    [page] = read(with_font(drawing(WORDS + b'q 8 0 0 8 30 200 cm /Im0 Do Q')), tmp_path)
    assert (page.text, page.pictures) == ('200 g invented flour', True)
    [page] = read(with_font(drawing(WORDS + b'BI /W 1 /H 1 /CS /G /BPC 8 ID \x00 EI')), tmp_path)
    assert (page.text, page.pictures) == ('200 g invented flour', True)


STAMP = b'BT /F1 11 Tf 150 10 Td (Page 7) Tj ET '
LOW = b'BT /F1 5 Tf 20 100 Td (' + b'200 g flovr. ' * 20 + b') Tj ET '  # where the second strip goes
STRIPS = b'q 300 0 0 200 0 200 cm /Im0 Do Q q 300 0 0 200 0 0 cm /Im1 Do Q '


@pytest.mark.parametrize(
    'content',
    [
        WHOLE + HIDDEN + STAMP,
        STRIPS + HIDDEN,
        HIDDEN + STRIPS,
        WORDS + STRIPS,
        WHOLE + STAMP,
        STRIPS[:35] + LOW + STRIPS[35:],
    ],
)
def test_what_a_scanner_recognised_is_never_the_page_s_text(tmp_path, content):
    [page] = read(with_font(drawing(content, copies=2)), tmp_path)
    assert (page.text, page.odd, page.scan, page.blank) == ('', False, None, False)


def test_nor_is_it_on_a_turned_scan(tmp_path):
    [page] = read(turned(with_font(drawing(WHOLE + HIDDEN))), tmp_path)
    assert (page.text, page.scan, page.blank) == ('', None, False)
    [page] = read(turned(with_font(drawing(WORDS + WHOLE))), tmp_path)
    assert (page.text, page.scan) == ('', None)


def test_words_beside_and_over_pictures_that_show_are_the_page_s_text(tmp_path):
    long = b'BT /F1 5 Tf 20 200 Td (' + b'Mix the invented flour and bake it. ' * 8 + b') Tj ET '
    [page] = read(with_font(drawing(WHOLE + long)), tmp_path)  # over a picture of the whole page: its background
    assert page.text.startswith('Mix the invented flour') and page.scan is None


def test_a_scan_that_says_it_is_no_stencil_is_a_scan(tmp_path):
    writer = PdfWriter()
    writer.append(io.BytesIO(photo_pdf()))
    for ref in writer.pages[0]['/Resources']['/XObject'].values():
        ref.get_object()[NameObject('/ImageMask')] = BooleanObject(False)
    out = io.BytesIO()
    writer.write(out)
    [page] = read(out.getvalue(), tmp_path)
    assert image_size(page.scan) == (300, 400)


def masked(data: bytes) -> bytes:
    """The PDF with a transparency mask on each image."""
    writer = PdfWriter()
    writer.append(io.BytesIO(data))
    for page in writer.pages:
        for ref in page['/Resources']['/XObject'].values():
            ref.get_object()[NameObject('/SMask')] = image(writer, 9)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


# A long screenshot a browser saved as a PDF (letter pages, 612 x 792 pt): cut into pages that each draw a piece of it
# with a margin, 576 x 745 pt of 612 x 792 (0.885 of the page), and a last page drawing only its tail, 576 x 150 pt
# (0.178). Nothing else is drawn on any page.
PIECE = b'q 576 0 0 745 18 24 cm /Im0 Do Q'
TAIL = b'q 576 0 0 150 18 618 cm /Im0 Do Q'


def letter(content: bytes) -> bytes:
    return drawing(content, width=612, height=792)


def test_a_page_that_is_one_picture_and_nothing_else_is_a_scan_however_little_of_it_it_covers(tmp_path):
    data = joined(*[letter(PIECE)] * 5, letter(TAIL))
    pages = read(data, tmp_path)
    assert [(page.scanned, page.text, page.blank) for page in pages] == [(True, '', False)] * 6
    assert [image_size(page.scan) for page in pages] == [(300, 400)] * 6
    # The Original (#344) says the same of the tail, and shows its picture.
    assert image_size(pdf_pages.page_scan(data, 6, tmp_path)) == (300, 400)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    'content',
    [
        b'q 300 0 0 200 0 200 cm /Im0 Do Q',  # half the page
        b'q 40 0 0 30 20 350 cm /Im0 Do Q',  # a logo on a page of nothing else: what there is to read, it holds
    ],
)
def test_a_small_picture_alone_on_its_page_is_a_scan(tmp_path, content):
    [page] = read(with_font(drawing(content)), tmp_path)
    assert (page.scanned, image_size(page.scan), page.text) == (True, (300, 400), '')


def faded(data: bytes) -> bytes:
    """The PDF with a graphics state on its first page that draws at 10% opacity, as a watermark is drawn."""
    writer = PdfWriter()
    writer.append(io.BytesIO(data))
    state = DictionaryObject({NameObject('/ca'): FloatObject(0.1)})
    writer.pages[0]['/Resources'][NameObject('/ExtGState')] = DictionaryObject({NameObject('/Gs1'): state})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def noted(data: bytes, subtype: str = '/FreeText', *, appearance: bool = False) -> bytes:
    """The PDF with an annotation on its first page: by default a note (FreeText, which draws its own words); with
    `appearance`, one that draws words of its own in an appearance stream."""
    writer = PdfWriter()
    writer.append(io.BytesIO(data))
    note = DictionaryObject(
        {
            NameObject('/Type'): NameObject('/Annot'),
            NameObject('/Subtype'): NameObject(subtype),
            NameObject('/Rect'): ArrayObject([NumberObject(n) for n in (20, 20, 280, 120)]),
            NameObject('/Contents'): TextStringObject('200 g invented flour'),
        }
    )
    if appearance:
        drawn = DecodedStreamObject()
        drawn.set_data(b'BT /F1 11 Tf 2 50 Td (200 g invented flour) Tj ET')
        drawn.update(
            {
                NameObject('/Type'): NameObject('/XObject'),
                NameObject('/Subtype'): NameObject('/Form'),
                NameObject('/BBox'): ArrayObject([NumberObject(n) for n in (0, 0, 260, 100)]),
                NameObject('/Resources'): DictionaryObject(
                    {NameObject('/Font'): DictionaryObject({NameObject('/F1'): plain_font()})}
                ),
            }
        )
        note[NameObject('/AP')] = DictionaryObject({NameObject('/N'): writer._add_object(drawn)})  # noqa: SLF001
    writer.pages[0][NameObject('/Annots')] = ArrayObject([writer._add_object(note)])  # noqa: SLF001
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


HALF = b'q 300 0 0 200 0 200 cm /Im0 Do Q '


@pytest.mark.parametrize(
    'data',
    [
        with_font(drawing(HALF + HIDDEN)),  # what a scanner recognised hidden on it: the 85% rule decides
        with_font(drawing(HIDDEN + HALF)),
        drawing(HALF + b'0 0 1 rg 20 20 200 100 re f'),  # a drawing beside it
        faded(drawing(b'q /Gs1 gs ' + HALF + b'Q')),  # faded, as a watermark is
        masked(drawing(HALF)),  # what lies under it may show
        turned(drawing(HALF)),
        drawing(b'q 0 200 -300 0 300 200 cm /Im0 Do Q'),  # on its side
        drawing(HALF + b'q 100 0 0 100 0 0 cm /Im1 Do Q', copies=2),  # two pictures
        noted(drawing(HALF)),  # a note's words beside it
        noted(drawing(HALF), '/Link', appearance=True),  # a link that draws words of its own
        drawing(b'q 300 0 0 400 0 380 cm /Im0 Do Q'),  # mostly off the page: 5% of the picture shows
        drawing(b'q 0 390 300 10 re W n ' + HALF + b'Q'),  # clipped to a sliver
        drawing(b'q 0 390 300 10 re W* n ' + HALF + b'Q'),
    ],
)
def test_a_small_picture_with_anything_else_on_its_page_is_no_scan(tmp_path, data):
    [page] = read(data, tmp_path)
    assert (page.scanned, page.scan) == (False, None)


def test_a_small_picture_alone_but_for_a_plain_link_is_a_scan(tmp_path):
    # A link only marks where to click; a browser's PDF may keep one where the screenshot was.
    [page] = read(noted(drawing(HALF), '/Link'), tmp_path)
    assert (page.scanned, image_size(page.scan)) == (True, (300, 400))


def test_a_text_page_under_a_picture_that_lets_it_show_keeps_its_text(tmp_path):
    [page] = read(masked(with_font(drawing(WORDS + WHOLE))), tmp_path)
    assert (page.text, page.scan) == ('200 g invented flour', None)


def test_a_text_page_under_a_faded_picture_keeps_its_text(tmp_path):
    writer = PdfWriter()
    writer.append(io.BytesIO(with_font(drawing(WORDS + b'q /Gs1 gs ' + WHOLE + b'Q'))))
    state = DictionaryObject({NameObject('/ca'): FloatObject(0.1)})
    writer.pages[0]['/Resources'][NameObject('/ExtGState')] = DictionaryObject({NameObject('/Gs1'): state})
    out = io.BytesIO()
    writer.write(out)
    [page] = read(out.getvalue(), tmp_path)
    assert (page.text, page.scan) == ('200 g invented flour', None)


def test_one_character_with_no_meaning_leaves_the_page_s_text_out(tmp_path):
    # As ½ comes out of a font that does not say what it is: "1½ cups" would read "1 cups".
    text = b'BT /F1 11 Tf 20 200 Td (1\\001 cups invented flour' + b', well sifted' * 20 + b') Tj ET'
    [page] = read(with_font(drawing(text)), tmp_path)
    assert (page.text, page.odd, page.blank) == ('', True, False)


@pytest.mark.parametrize(
    ('text', 'kept', 'odd'),
    [
        ('\uf0b7 200 g flour\n \uf0a7 2 eggs', '200 g flour\n  2 eggs', False),  # Word's bullets
        ('\ue0bd cup sugar', '', True),
        ('1\ufffd cups', '', True),
        ('\ue0bd cups sugar', '', True),
        ('flour \ue001\n1 cup \ue0bd', '', True),
        ('add half \ue0bd', '', True),
        ('1\n\ue0bd\ncups sugar', '', True),  # a fraction drawn on a line of its own, among its parts
        ('\ue001 Prep\nMix the flour. \ue002\n\ue003\nBake', 'Prep\nMix the flour. \n\nBake', False),  # icons
        ('\ue001\ue002\ue003 abc', '', True),  # hardly a word of it is known
        ('add 1 \uf0b7 cup', '', True),  # a bullet's code, but in no bullet's place
        ('/g189 cup sugar', '', True),
        ('1½ cups', '1½ cups', False),
        ('* * *', '', False),
    ],
)
def test_which_characters_are_odd(text, kept, odd):
    assert pdf_pages._legible(text)[:2] == (kept, odd)  # noqa: SLF001


@pytest.mark.parametrize(
    ('text', 'kept'),
    [
        ('\ue001 Prep 20 minutes\nMix the flour well.', 'Prep 20 minutes\nMix the flour well.'),
        ('\ue001 Serves 4 \nMix the flour well.', 'Serves 4 \nMix the flour well.'),
        ('\ue001 Cooking time: 1 hour\nMix the flour.', 'Cooking time: 1 hour\nMix the flour.'),
        ('Makes \ue0bd cup\nMix the flour well.', ''),  # not at the start: the amount
        ('\ue0bd onion (100 g)\nMix the flour well.', ''),  # not a label
        ('\ue0bd baking apple, 100 g\nMix the flour well.', ''),
        ('\ue001 Prep \ue0bd hour\nMix the flour well.', ''),
    ],
)
def test_an_icon_before_a_label_is_no_amount(text, kept):
    assert pdf_pages._legible(text) == (kept, not kept, False)  # noqa: SLF001


@pytest.mark.parametrize(
    ('text', 'dropped'),
    [
        ('\ue0bd onion, chopped\nMix it well.', True),
        ('Stir in \ue0bd onion\nMix it well.', True),
        ('Onion \ue0bd\nMix it well.', True),
        ('Lemon juice of \ue0bd\nMix it well.', True),
        ('\ue0bd\nonion\nMix it well.', True),  # on a row of its own
        ('Mix it well. \ue001\n\ue002\nBake.', True),  # icons, as far as anyone can see
        ('\uf0b7 onion, chopped\nMix it well.', False),  # a bullet
        ('\ue001 Prep\nMix it well.', False),
    ],
)
def test_a_dropped_character_is_told_of(text, dropped):
    """It may have been the ½ of "½ onion"."""
    assert pdf_pages._legible(text)[1:] == (False, dropped)  # noqa: SLF001


def test_text_in_a_font_whose_characters_cannot_be_told_is_no_text(tmp_path):
    [page] = read(with_font(drawing(b'BT /F1 11 Tf 20 200 Td <0102030405060708> Tj ET')), tmp_path)
    assert (page.text, page.odd, page.blank) == ('', True, False)


def test_only_so_many_scans_are_read_out(tmp_path):
    pages = read(joined(photo_pdf(), photo_pdf(), photo_pdf()), tmp_path, max_scans=2)
    assert [page.scan is not None for page in pages] == [True, True, False]


def test_reading_the_pages_refuses_what_splitting_refuses(tmp_path):
    for data in (b'%PDF-1.7 broken', pdf(1, password='x')):
        with pytest.raises(pdf_pages.PdfPagesError):
            read(data, tmp_path)
    with pytest.raises(pdf_pages.PdfPagesError):
        pdf_pages.read_pages(pdf(3), tmp_path, max_pages=2, max_scans=1)


# ---- a PDF's Original, page by page (#344): which pages are scans, and the picture of one ----


def test_a_scan_is_said_to_be_one_even_when_its_picture_is_not_read_out(tmp_path):
    pages = read(joined(photo_pdf(), with_font(drawing(WORDS)), pdf(1)), tmp_path, max_scans=0)
    assert [(page.scanned, page.scan) for page in pages] == [(True, None), (False, None), (False, None)]


def test_only_a_page_that_is_a_scan_is_said_to_be_one(tmp_path):
    pages = read(joined(photo_pdf(), turned(photo_pdf()), with_font(drawing(WHOLE + WORDS))), tmp_path)
    assert [page.scanned for page in pages] == [True, False, False]


def test_the_picture_of_one_scanned_page_is_read_out(tmp_path):
    data = joined(with_font(drawing(WORDS)), photo_pdf(size=(200, 260)))
    assert image_size(pdf_pages.page_scan(data, 2, tmp_path)) == (200, 260)
    assert list(tmp_path.iterdir()) == []


def test_a_page_that_is_no_scan_outside_the_pdf_or_unreadable_has_no_picture(tmp_path):
    data = joined(with_font(drawing(WORDS)), photo_pdf(), pdf(1), turned(photo_pdf()))
    assert [pdf_pages.page_scan(data, number, tmp_path) for number in (1, 3, 4, 5, 0)] == [None] * 5
    assert pdf_pages.page_scan(b'%PDF-1.7 broken', 1, tmp_path) is None
    assert pdf_pages.page_scan(pdf(1, password='x'), 1, tmp_path) is None
    assert list(tmp_path.iterdir()) == []
