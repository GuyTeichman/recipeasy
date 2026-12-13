"""Recipe photos: checking, re-encoding and storing an uploaded image (recipeasy.photos).

Every image is generated here with Pillow; no real photo is ever committed. Expected sizes and pixel
positions are worked out by hand in comments, not read from the code.
"""

import io

import pytest
from images import XMP, encode, exif_with_gps
from PIL import ExifTags, Image

from recipeasy import photos


def assert_no_metadata(prepared: photos.PreparedPhoto) -> None:
    """No EXIF (so no GPS, model or orientation) and no XMP, read back both by Pillow and as raw bytes."""
    with Image.open(io.BytesIO(prepared.data)) as image:
        assert dict(image.getexif()) == {}
        assert 'exif' not in image.info
        assert 'xmp' not in image.info and 'XML:com.adobe.xmp' not in image.info
    assert b'Invented Phone' not in prepared.data
    assert b'invented-xmp' not in prepared.data


# ---- type checked by content ----


def test_a_jpeg_stays_a_jpeg():
    prepared = photos.prepare(encode(Image.new('RGB', (64, 48), 'red'), 'JPEG'))
    assert (prepared.extension, prepared.media_type) == ('jpg', 'image/jpeg')
    with Image.open(io.BytesIO(prepared.data)) as image:
        assert (image.format, image.size) == ('JPEG', (64, 48))


def test_a_png_stays_a_png_and_keeps_its_transparency():
    image = Image.new('RGBA', (30, 20), (0, 128, 0, 255))
    image.putpixel((0, 0), (0, 0, 0, 0))
    prepared = photos.prepare(encode(image, 'PNG'))
    assert (prepared.extension, prepared.media_type) == ('png', 'image/png')
    with Image.open(io.BytesIO(prepared.data)) as out:
        assert (out.format, out.size, out.mode) == ('PNG', (30, 20), 'RGBA')
        assert out.getpixel((0, 0))[3] == 0  # the transparent corner is still transparent
        assert out.getpixel((10, 10)) == (0, 128, 0, 255)  # PNG is lossless: exact colour


def test_a_webp_stays_a_webp():
    prepared = photos.prepare(encode(Image.new('RGB', (40, 40), 'blue'), 'WEBP'))
    assert (prepared.extension, prepared.media_type) == ('webp', 'image/webp')
    with Image.open(io.BytesIO(prepared.data)) as out:
        assert (out.format, out.size) == ('WEBP', (40, 40))


@pytest.mark.parametrize(
    'data',
    [
        pytest.param(b'Two eggs, 100 g sugar, whisk until pale.\n', id='text'),
        pytest.param(
            b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
            b'<script>alert(1)</script><rect width="10" height="10"/></svg>',
            id='svg',
        ),
        pytest.param(b'', id='empty'),
        pytest.param(b'\x89PNG\r\n\x1a\n' + b'\x00' * 40, id='png-signature-then-garbage'),
        pytest.param(b'RIFF\x00\x00\x00\x00WAVEfmt ', id='riff-but-not-webp'),
    ],
)
def test_anything_but_a_readable_jpeg_png_or_webp_is_refused(data):
    with pytest.raises(photos.UnsupportedImageError):
        photos.prepare(data)


def test_a_valid_image_of_another_format_is_refused():
    # GIF and BMP are real images Pillow can read, but they are not on the list.
    for fmt in ('GIF', 'BMP', 'TIFF'):
        with pytest.raises(photos.UnsupportedImageError):
            photos.prepare(encode(Image.new('RGB', (8, 8), 'red'), fmt))


def test_a_truncated_jpeg_is_refused():
    data = encode(Image.effect_noise((256, 256), 64).convert('RGB'), 'JPEG')
    with pytest.raises(photos.UnsupportedImageError):
        photos.prepare(data[: len(data) // 2])


# ---- size and pixel limits ----


def test_more_bytes_than_the_limit_are_refused_before_decoding():
    assert photos.MAX_PHOTO_BYTES == 10 * 1024 * 1024
    with pytest.raises(photos.ImageTooLargeError):
        photos.prepare(b'\xff\xd8\xff' + b'\x00' * photos.MAX_PHOTO_BYTES)


@pytest.mark.filterwarnings('ignore::PIL.Image.DecompressionBombWarning')  # Pillow's own warning, past 89 MP
def test_a_decompression_bomb_is_refused_from_its_header():
    # 10 000 × 10 000 = 100 000 000 pixels, over the 50 000 000 limit; as a 1-bit PNG of one colour it
    # compresses to a few kilobytes, which is the whole point of a bomb.
    assert photos.MAX_PIXELS == 50_000_000
    data = encode(Image.new('1', (10_000, 10_000)), 'PNG')
    assert len(data) < 100_000
    with pytest.raises(photos.ImageTooLargeError):
        photos.prepare(data)


@pytest.mark.filterwarnings('ignore::PIL.Image.DecompressionBombWarning')  # Pillow's own warning, past 89 MP
def test_a_bomb_past_pillows_own_hard_limit_is_refused_the_same_way():
    # 20 000 × 10 000 = 200 000 000 pixels: past Pillow's own error threshold (2 × 89 478 485), which it
    # raises while opening. That must still be our 'too large', not a crash.
    data = encode(Image.new('1', (20_000, 10_000)), 'PNG')
    with pytest.raises(photos.ImageTooLargeError):
        photos.prepare(data)


def test_an_image_at_the_pixel_limit_is_accepted_and_downscaled():
    # 10 000 × 5 000 = exactly 50 000 000 pixels: allowed. Long edge 10 000 → 2048, so the short edge
    # is 5 000 × 2048 / 10 000 = 1024.
    data = encode(Image.new('L', (10_000, 5_000), 200), 'PNG')
    with Image.open(io.BytesIO(photos.prepare(data).data)) as out:
        assert out.size == (2048, 1024)


# ---- re-encoded without metadata ----


def test_gps_and_camera_exif_and_xmp_are_stripped_from_a_jpeg():
    data = encode(Image.new('RGB', (64, 48), 'red'), 'JPEG', exif=exif_with_gps(), xmp=XMP)
    with Image.open(io.BytesIO(data)) as original:  # the input really carries them
        assert original.getexif().get_ifd(ExifTags.IFD.GPSInfo)[ExifTags.GPS.GPSLatitude] == (51.0, 30.0, 0.0)
        assert original.info['xmp'] == XMP
    assert_no_metadata(photos.prepare(data))


def test_exif_is_stripped_from_a_png_and_a_webp():
    for fmt in ('PNG', 'WEBP'):
        data = encode(Image.new('RGB', (32, 32), 'red'), fmt, exif=exif_with_gps())
        with Image.open(io.BytesIO(data)) as original:
            assert original.getexif().get_ifd(ExifTags.IFD.GPSInfo), fmt
        assert_no_metadata(photos.prepare(data))


def test_the_exif_orientation_is_applied_before_it_is_stripped():
    # Stored 40 wide × 20 tall: left half red, right half blue. Orientation 6 means "rotate 90°
    # clockwise to display", so the photo is shown 20 wide × 40 tall, and rotating clockwise turns the
    # stored left edge into the top: red on top, blue below.
    stored = Image.new('RGB', (40, 20), 'blue')
    stored.paste('red', (0, 0, 20, 20))
    data = encode(stored, 'JPEG', exif=exif_with_gps(orientation=6), quality=95)

    prepared = photos.prepare(data)

    with Image.open(io.BytesIO(prepared.data)) as out:
        assert out.size == (20, 40)
        red, green, blue = out.getpixel((10, 5))
        assert red > 200 and blue < 60  # top: red
        red, green, blue = out.getpixel((10, 35))
        assert blue > 200 and red < 60  # bottom: blue
    assert_no_metadata(prepared)  # and no orientation tag left to rotate it a second time


def test_a_large_photo_is_downscaled_to_2048_on_its_long_edge():
    # 4096 × 1024 → long edge 2048, so the short edge halves too: 512.
    prepared = photos.prepare(encode(Image.new('RGB', (4096, 1024), 'red'), 'JPEG'))
    with Image.open(io.BytesIO(prepared.data)) as out:
        assert out.size == (2048, 512)


def test_a_portrait_photo_is_downscaled_by_its_height():
    # 1500 × 3000 → the long edge is the height: 3000 → 2048, width 1500 × 2048 / 3000 = 1024.
    prepared = photos.prepare(encode(Image.new('RGB', (1500, 3000), 'red'), 'WEBP'))
    with Image.open(io.BytesIO(prepared.data)) as out:
        assert out.size == (1024, 2048)


def test_a_small_photo_is_not_upscaled():
    prepared = photos.prepare(encode(Image.new('RGB', (300, 200), 'red'), 'PNG'))
    with Image.open(io.BytesIO(prepared.data)) as out:
        assert out.size == (300, 200)


def test_a_cmyk_jpeg_becomes_rgb():
    # Browsers render CMYK JPEGs badly or not at all.
    prepared = photos.prepare(encode(Image.new('CMYK', (16, 16), (0, 255, 255, 0)), 'JPEG'))
    with Image.open(io.BytesIO(prepared.data)) as out:
        assert out.mode == 'RGB'


# ---- storage ----


def test_save_writes_under_photos_with_a_random_name(tmp_path):
    prepared = photos.prepare(encode(Image.new('RGB', (8, 8), 'red'), 'JPEG'))

    first = photos.save(tmp_path, prepared)
    second = photos.save(tmp_path, prepared)

    assert first != second
    for stored in (first, second):
        folder, name = stored.split('/')
        assert folder == 'photos'
        stem, extension = name.split('.')
        assert extension == 'jpg' and len(stem) == 32 and int(stem, 16) >= 0
        assert (tmp_path / 'photos' / name).read_bytes() == prepared.data
    # Nothing else is left behind: no temp file from the atomic write.
    assert sorted(p.name for p in (tmp_path / 'photos').iterdir()) == sorted([first[7:], second[7:]])


def test_locate_finds_a_saved_photo(tmp_path):
    stored = photos.save(tmp_path, photos.prepare(encode(Image.new('RGB', (8, 8), 'red'), 'PNG')))
    assert photos.locate(tmp_path, stored) == tmp_path / stored
    assert photos.media_type(stored) == 'image/png'


@pytest.mark.parametrize(
    'stored',
    [
        'recipeasy.db',
        '../recipeasy.db',
        'photos/../recipeasy.db',
        'photos/../../secret.jpg',
        '/etc/passwd',
        'C:/Windows/win.ini',
        'photos\\0123456789abcdef0123456789abcdef.jpg',
        'photos/0123456789abcdef0123456789abcdef.svg',
        'photos/0123456789ABCDEF0123456789ABCDEF.jpg',
        'photos/0123456789abcdef0123456789abcdef.jpg/../../recipeasy.db',
        'photos/.tmp-0123456789abcdef0123456789abcdef.jpg',
        '',
    ],
)
def test_locate_refuses_any_path_it_did_not_write(tmp_path, stored):
    # Even a tampered database value never points the server at another file in the data dir.
    (tmp_path / 'recipeasy.db').write_bytes(b'SQLite format 3\x00')
    assert photos.locate(tmp_path, stored) is None


def test_locate_is_none_for_a_well_formed_name_with_no_file(tmp_path):
    assert photos.locate(tmp_path, 'photos/0123456789abcdef0123456789abcdef.jpg') is None


def test_remove_deletes_the_file_and_tolerates_a_missing_one(tmp_path):
    stored = photos.save(tmp_path, photos.prepare(encode(Image.new('RGB', (8, 8), 'red'), 'JPEG')))
    photos.remove(tmp_path, stored)
    assert not (tmp_path / stored).exists()
    photos.remove(tmp_path, stored)  # already gone: no error


def test_remove_never_deletes_a_file_it_did_not_write(tmp_path):
    (tmp_path / 'recipeasy.db').write_bytes(b'SQLite format 3\x00')
    photos.remove(tmp_path, 'photos/../recipeasy.db')
    photos.remove(tmp_path, 'recipeasy.db')
    assert (tmp_path / 'recipeasy.db').exists()
