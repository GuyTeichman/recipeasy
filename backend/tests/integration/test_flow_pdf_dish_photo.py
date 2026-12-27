"""A printed recipe page (PDF, text and a photo of the dish) → model reading → suggested photo → accepted → saved
(#246).

The model is `model_fakes.FakeExtractor` at the provider interface (`app.state.readers`, what `build_extractor`
returns in the app); nothing is sent anywhere. The PDF is generated here: an invented page with a heading, a method and
the dish photo drawn in its top half among them, as a browser prints a recipe page. The real PDF worker reads where
the photo lies; the crop is worked out by hand below. The page is read the same when its content is Flate data whose
checksum is wrong, as some PDF writers emit it (#254).
"""

import io
import zlib

import pytest
import reading
from flows import get, post
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, StreamObject


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.readers = OnlyReader(fake)
    return fake


def dish() -> Image.Image:
    """The invented dish photo: 400 x 300, red, with a blue 20 px square in its top right corner."""
    image = Image.new('RGB', (400, 300), (220, 30, 30))
    image.paste((30, 30, 220), (380, 0, 400, 20))
    return image


CONTENT = (
    b'BT /F1 24 Tf 72 740 Td (Invented honey cake) Tj ET '
    b'q 400 0 0 300 100 400 cm /Dish Do Q '
    b'BT /F1 11 Tf 72 300 Td (Beat the eggs with the honey.) Tj ET 0 0 0 rg 72 280 456 1 re f'
)


def plain_content() -> StreamObject:
    content = DecodedStreamObject()
    content.set_data(CONTENT)
    return content


def content_with_a_wrong_checksum() -> StreamObject:
    """The content as Flate data whose deflate part is whole but whose Adler-32 checksum after it is wrong."""
    compressed = zlib.compress(CONTENT)
    content = StreamObject()
    content._data = compressed[:-4] + bytes(byte ^ 0xFF for byte in compressed[-4:])  # noqa: SLF001
    content[NameObject('/Filter')] = NameObject('/FlateDecode')
    return content


def printed_page(content: StreamObject) -> bytes:
    """A 600 x 800 pt page: a heading, the dish photo drawn 400 x 300 pt at (100, 400), so over x 100..500 and
    y 400..700 (y up), a method below it, and a rule. The photo's pixels are its own, 400 x 300."""
    out = io.BytesIO()
    dish().save(out, 'PDF', resolution=72)
    xobjects = PdfReader(io.BytesIO(out.getvalue())).pages[0]['/Resources']['/XObject']
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=800)
    photo = writer._add_object(xobjects[next(iter(xobjects))].clone(writer))  # noqa: SLF001
    page[NameObject('/Resources')] = DictionaryObject(
        {NameObject('/XObject'): DictionaryObject({NameObject('/Dish'): photo})}
    )
    page[NameObject('/Contents')] = writer._add_object(content)  # noqa: SLF001
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


# The model saw the page as 300 x 400 px (half size; we never learn its rasterisation) and boxes the photo with a
# little of the page around it: x 45..255, y 45..205. In points: x 90..510; from the top, 800 - 2 x 45 = 710 down to
# 800 - 2 x 205 = 390. Its area 420 x 320; on the photo (100..500 x 400..700) 400 x 300: 120000 / 134400 = 0.89, so
# the photo holds it. The crop is the part on the photo: all of it, 400 x 300.
BOX = {'page': 1, 'width': 300, 'height': 400, 'left': 45, 'top': 45, 'right': 255, 'bottom': 205}


@pytest.mark.parametrize('content', [plain_content, content_with_a_wrong_checksum])
def test_the_dish_photo_on_a_printed_page_is_offered_accepted_and_saved_with_the_recipe(client, extractor, content):
    page = printed_page(content())
    response = client.post('/api/imports/file', files={'file': ('honey-cake.pdf', page, 'application/pdf')})
    assert response.status_code == 201, response.text
    job = response.json()
    extractor.replies = [ok(recipes(CARD | {'photo': BOX}))]

    read = reading.read(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')

    assert read['draft']['title'] == 'Invented honey cake'
    assert read['photo_url'] is None  # offered, never applied
    offered = client.get(read['suggested_photo_url'])
    with Image.open(io.BytesIO(offered.content)) as image:
        rgb = image.convert('RGB')
        assert image.size == (400, 300)  # the photo's own pixels, not the page's
        middle, corner = rgb.getpixel((200, 150)), rgb.getpixel((395, 5))
    assert middle[0] > 180 and middle[2] < 80  # red
    assert corner[2] > 180 and corner[0] < 80  # the blue corner, top right: the photo is upright

    accepted = post(client, f'/api/imports/{job["id"]}/suggested-photo/accept', None, status=200)
    assert accepted['suggested_photo_url'] is None
    recipe = post(client, f'/api/imports/{job["id"]}/save', {'title': 'Invented honey cake'})

    saved = get(client, f'/api/recipes/{recipe["id"]}')
    assert saved['photo_url'] == recipe['photo_url'] is not None
    with Image.open(io.BytesIO(client.get(saved['photo_url']).content)) as image:
        assert image.size == (400, 300)
