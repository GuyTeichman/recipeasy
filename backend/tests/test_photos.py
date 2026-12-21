"""Recipe photos: checking, re-encoding and storing an uploaded image (recipeasy.photos).

Every image is generated here with Pillow; no real photo is ever committed. Expected sizes and pixel
positions are worked out by hand in comments, not read from the code.
"""

import io
import os

import pytest
from images import XMP, encode, exif_with_gps, swapped_rgb_profile
from PIL import ExifTags, Image, ImageCms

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


def jpeg_claiming_size(width: int, height: int) -> bytes:
    """A small real JPEG whose frame header (SOF0) is rewritten to claim another size."""
    data = bytearray(encode(Image.new('L', (8, 8)), 'JPEG'))
    sof = data.index(b'\xff\xc0')
    # SOF0: marker (2 bytes), segment length (2), sample precision (1), height (2), width (2).
    data[sof + 5 : sof + 9] = height.to_bytes(2, 'big') + width.to_bytes(2, 'big')
    return bytes(data)


def test_the_pixel_limit_depends_on_the_format():
    # A JPEG is decoded at 1/2, 1/4 or 1/8 scale (libjpeg's draft mode), so it can be far larger than a
    # PNG or WebP, which are always decoded in full.
    assert photos.MAX_PIXELS == {'JPEG': 120_000_000, 'PNG': 40_000_000, 'WEBP': 40_000_000}


@pytest.mark.filterwarnings('ignore::PIL.Image.DecompressionBombWarning')  # Pillow's own warning, past 89 MP
def test_a_decompression_bomb_is_refused_from_its_header():
    # 10 000 × 10 000 = 100 000 000 pixels, over the PNG limit of 40 000 000; as a 1-bit PNG of one colour
    # it compresses to a few kilobytes, which is the whole point of a bomb.
    data = encode(Image.new('1', (10_000, 10_000)), 'PNG')
    assert len(data) < 100_000
    with pytest.raises(photos.ImageTooLargeError, match='pixels'):
        photos.prepare(data)


def test_a_png_one_pixel_over_the_limit_is_refused():
    # 8 000 × 5 001 = 40 008 000 pixels: just over 40 000 000.
    with pytest.raises(photos.ImageTooLargeError):
        photos.prepare(encode(Image.new('1', (8_000, 5_001)), 'PNG'))


def test_a_png_at_the_pixel_limit_is_accepted_and_downscaled():
    # 8 000 × 5 000 = exactly 40 000 000 pixels: allowed. Long edge 8 000 → 2048, so the short edge is
    # 5 000 × 2048 / 8 000 = 1280.
    data = encode(Image.new('L', (8_000, 5_000), 200), 'PNG')
    with Image.open(io.BytesIO(photos.prepare(data).data)) as out:
        assert out.size == (2048, 1280)


def test_a_jpeg_beyond_the_png_limit_is_accepted():
    # 10 000 × 6 000 = 60 000 000 pixels: over the PNG limit, under the JPEG one. Long edge → 2048,
    # short edge 6 000 × 2048 / 10 000 = 1228.8, which Pillow rounds to 1229.
    data = encode(Image.new('L', (10_000, 6_000), 120), 'JPEG')
    with Image.open(io.BytesIO(photos.prepare(data).data)) as out:
        assert out.size == (2048, 1229)


@pytest.mark.filterwarnings('ignore::PIL.Image.DecompressionBombWarning')  # Pillow's own warning, past 89 MP
def test_a_jpeg_over_its_limit_is_refused_from_its_header():
    # 11 000 × 11 000 = 121 000 000 pixels, over 120 000 000. Refused before decoding, so the file being
    # only 8 × 8 pixels of data does not matter.
    with pytest.raises(photos.ImageTooLargeError, match='121,000,000'):
        photos.prepare(jpeg_claiming_size(11_000, 11_000))


@pytest.mark.filterwarnings('ignore::PIL.Image.DecompressionBombWarning')  # Pillow's own warning, past 89 MP
def test_a_bomb_past_pillows_own_hard_limit_is_refused_the_same_way():
    # 20 000 × 10 000 = 200 000 000 pixels: past Pillow's own error threshold (2 × 89 478 485), which it
    # raises while opening. That must still be our 'too large', not a crash.
    data = encode(Image.new('1', (20_000, 10_000)), 'PNG')
    with pytest.raises(photos.ImageTooLargeError):
        photos.prepare(data)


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


def test_a_16_bit_greyscale_png_keeps_its_tones():
    # 16-bit values scale to 8 bits by dividing by 256: 0 → 0, 16 384 → 64, 32 768 → 128, 65 535 → 255.99,
    # so 255. A plain convert('RGB') would clip everything above 255 to white.
    image = Image.new('I;16', (4, 1))
    for x, value in enumerate([0, 16_384, 32_768, 65_535]):
        image.putpixel((x, 0), value)
    with Image.open(io.BytesIO(photos.prepare(encode(image, 'PNG')).data)) as out:
        assert out.mode == 'RGB'
        greys = [out.getpixel((x, 0)) for x in range(4)]
    for (red, green, blue), expected in zip(greys, [0, 64, 128, 255], strict=True):
        assert red == green == blue
        assert abs(red - expected) <= 1


def test_a_palette_png_with_transparency_keeps_it():
    image = Image.new('P', (10, 10), 1)
    image.putpalette([0, 0, 0, 200, 30, 30])
    image.putpixel((0, 0), 0)
    data = encode(image, 'PNG', transparency=0)
    with Image.open(io.BytesIO(photos.prepare(data).data)) as out:
        assert out.mode == 'RGBA'
        assert out.getpixel((0, 0))[3] == 0
        assert out.getpixel((5, 5)) == (200, 30, 30, 255)


def test_a_large_sideways_photo_is_downscaled_and_turned_upright():
    # Stored 4000 × 2000, left half red; orientation 6 → shown 2000 × 4000, red on top. Downscaled to 2048
    # on the long edge: 1024 × 2048.
    stored = Image.new('RGB', (4000, 2000), 'blue')
    stored.paste('red', (0, 0, 2000, 2000))
    data = encode(stored, 'JPEG', exif=exif_with_gps(orientation=6), quality=90)
    with Image.open(io.BytesIO(photos.prepare(data).data)) as out:
        assert out.size == (1024, 2048)
        assert out.getpixel((512, 100))[0] > 200  # top: red
        assert out.getpixel((512, 1900))[2] > 200  # bottom: blue


def srgb_profile(marker: bytes = b'') -> bytes:
    """A real sRGB ICC profile, with `marker` appended after its declared end."""
    return ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes() + marker


@pytest.mark.parametrize('fmt', ['JPEG', 'PNG', 'WEBP'])
def test_the_icc_profile_is_not_copied(fmt):
    # A profile is arbitrary bytes from the uploader; it may identify the device or carry anything else.
    # The pixels are converted to sRGB and the profile dropped, so the planted marker cannot survive.
    data = encode(Image.new('RGB', (16, 16), (200, 30, 30)), fmt, icc_profile=srgb_profile(b'invented-icc-marker'))
    with Image.open(io.BytesIO(data)) as original:
        assert b'invented-icc-marker' in original.info['icc_profile']

    prepared = photos.prepare(data)

    assert b'invented-icc-marker' not in prepared.data
    with Image.open(io.BytesIO(prepared.data)) as out:
        assert 'icc_profile' not in out.info
        red, green, blue = out.getpixel((8, 8))[:3]
        # sRGB to sRGB changes nothing beyond the lossy encoders' error.
        assert abs(red - 200) <= 8 and abs(green - 30) <= 8 and abs(blue - 30) <= 8


@pytest.mark.parametrize('fmt', ['JPEG', 'PNG', 'WEBP'])
def test_a_profile_from_another_colour_space_is_converted_to_srgb(fmt):
    # In this profile's colour space red and green primaries are sRGB's swapped, so stored pure red is
    # sRGB pure green. Dropping the profile without converting would leave it red.
    profile = swapped_rgb_profile(b'invented-icc-marker')
    data = encode(Image.new('RGB', (16, 16), (255, 0, 0)), fmt, icc_profile=profile, quality=95)

    prepared = photos.prepare(data)

    assert b'invented-icc-marker' not in prepared.data
    with Image.open(io.BytesIO(prepared.data)) as out:
        assert 'icc_profile' not in out.info
        red, green, blue = out.getpixel((8, 8))[:3]
        assert red < 20 and green > 235 and blue < 20


def test_an_rgba_png_with_a_profile_keeps_its_transparency():
    image = Image.new('RGBA', (8, 8), (255, 0, 0, 255))
    image.putpixel((0, 0), (255, 0, 0, 0))
    data = encode(image, 'PNG', icc_profile=swapped_rgb_profile())
    with Image.open(io.BytesIO(photos.prepare(data).data)) as out:
        assert out.mode == 'RGBA'
        assert out.getpixel((0, 0))[3] == 0
        assert out.getpixel((4, 4)) == (0, 255, 0, 255)


def test_an_unreadable_profile_is_dropped_and_the_pixels_kept():
    data = encode(Image.new('RGB', (8, 8), (100, 150, 200)), 'PNG', icc_profile=b'not-an-icc-profile-marker')
    prepared = photos.prepare(data)
    assert b'not-an-icc-profile-marker' not in prepared.data
    with Image.open(io.BytesIO(prepared.data)) as out:
        assert 'icc_profile' not in out.info
        assert out.getpixel((4, 4)) == (100, 150, 200)


def test_without_imagecms_the_profile_is_dropped_and_the_pixels_kept(monkeypatch):
    monkeypatch.setattr(photos, 'ImageCms', None)
    data = encode(Image.new('RGB', (8, 8), (100, 150, 200)), 'PNG', icc_profile=srgb_profile(b'invented-icc-marker'))
    prepared = photos.prepare(data)
    assert b'invented-icc-marker' not in prepared.data
    with Image.open(io.BytesIO(prepared.data)) as out:
        assert out.getpixel((4, 4)) == (100, 150, 200)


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


# ---- sweeping orphans ----

HOUR = 3600


def age(path, seconds):
    """Backdate a file's modification time by `seconds`."""
    stat = path.stat()
    os.utime(path, (stat.st_atime - seconds, stat.st_mtime - seconds))


def test_sweep_removes_old_unreferenced_photos_and_temp_files_only(tmp_path):
    jpeg = photos.prepare(encode(Image.new('RGB', (8, 8), 'red'), 'JPEG'))
    kept = photos.save(tmp_path, jpeg)  # referenced by a recipe
    orphan = photos.save(tmp_path, jpeg)  # referenced by nothing: a crash between write and commit
    fresh_orphan = photos.save(tmp_path, jpeg)  # unreferenced, but may be an upload still committing
    folder = tmp_path / 'photos'
    stale_temp = folder / '.tmp-abc123_x.part'
    fresh_temp = folder / '.tmp-def456_y.part'
    strangers = [
        folder / 'notes.txt',
        folder / 'holiday.jpg',
        folder / '0123456789ABCDEF0123456789ABCDEF.jpg',  # uppercase: not a name save() writes
        folder / '0123456789abcdef0123456789abcdef.gif',
        folder / '.tmp-abc.partial',
    ]
    for path in (stale_temp, fresh_temp, *strangers):
        path.write_bytes(b'x')
    (folder / '0123456789abcdef0123456789abcdef.png').mkdir()  # a directory with a photo's name
    for path in (tmp_path / kept, tmp_path / orphan, stale_temp, *strangers):
        age(path, 2 * HOUR)

    removed = photos.sweep(tmp_path, {kept, 'photos/ffffffffffffffffffffffffffffffff.jpg'})

    assert sorted(removed) == sorted([orphan, 'photos/.tmp-abc123_x.part'])
    remaining = sorted(p.name for p in folder.iterdir())
    expected = [kept[7:], fresh_orphan[7:], fresh_temp.name, *(p.name for p in strangers)]
    assert remaining == sorted([*expected, '0123456789abcdef0123456789abcdef.png'])


def test_sweep_without_a_photos_folder_does_nothing(tmp_path):
    assert photos.sweep(tmp_path, set()) == []
    assert not (tmp_path / 'photos').exists()


def test_sweep_ignores_a_referenced_path_it_would_never_write(tmp_path):
    # A tampered database value is not a reason to keep or delete anything else.
    (tmp_path / 'photos').mkdir()
    (tmp_path / 'recipeasy.db').write_bytes(b'SQLite format 3\x00')
    assert photos.sweep(tmp_path, {'../recipeasy.db'}) == []
    assert (tmp_path / 'recipeasy.db').exists()


# ---- a crop (#220): a dish photo cut from an original ----


def quadrants(width=400, height=300) -> Image.Image:
    """An invented card: red top left, green top right, blue bottom left, white bottom right."""
    image = Image.new('RGB', (width, height), 'white')
    image.paste((255, 0, 0), (0, 0, width // 2, height // 2))
    image.paste((0, 255, 0), (width // 2, 0, width, height // 2))
    image.paste((0, 0, 255), (0, height // 2, width // 2, height))
    return image


def test_a_crop_keeps_only_the_part_asked_for():
    # The top right quarter of 400 x 300: x 200..400, y 0..150, all green.
    prepared = photos.prepare(encode(quadrants(), 'PNG'), crop=(0.5, 0.0, 1.0, 0.5))
    with Image.open(io.BytesIO(prepared.data)) as out:
        assert out.size == (200, 150)
        assert out.convert('RGB').getpixel((10, 10)) == (0, 255, 0)
        assert out.convert('RGB').getpixel((190, 140)) == (0, 255, 0)
    assert_no_metadata(prepared)


def test_a_crop_of_a_jpeg_with_metadata_is_stripped_and_not_turned():
    # Orientation 6 would turn the whole photo; a crop is cut from the pixels as stored and stays as cut.
    data = encode(quadrants(), 'JPEG', exif=exif_with_gps(orientation=6), quality=95)
    prepared = photos.prepare(data, crop=(0.0, 0.5, 0.5, 1.0))  # bottom left: blue, 200 x 150
    with Image.open(io.BytesIO(prepared.data)) as out:
        assert out.size == (200, 150)
        red, green, blue = out.convert('RGB').getpixel((100, 75))
        assert blue > 200 and red < 40 and green < 40
    assert_no_metadata(prepared)


def test_a_crop_is_checked_against_the_whole_images_limits():
    data = encode(Image.new('L', (8000, 6000)), 'PNG')  # 48 million pixels: over the PNG limit of 40
    with pytest.raises(photos.ImageTooLargeError):
        photos.prepare(data, crop=(0.0, 0.0, 0.01, 0.01))


def test_a_crop_too_small_to_be_a_photo_is_refused():
    with pytest.raises(photos.UnsupportedImageError):
        photos.prepare(encode(quadrants(), 'PNG'), crop=(0.0, 0.0, 0.02, 0.5))  # 8 px wide
