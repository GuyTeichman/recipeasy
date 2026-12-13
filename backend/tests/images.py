"""Generated test images: no real photo is ever committed, so every test builds its own with Pillow."""

import io

from PIL import ExifTags, Image

# What a phone's XMP packet looks like, reduced to a marker the tests can search for.
XMP = (
    b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description>invented-xmp'
    b'</rdf:Description></rdf:RDF></x:xmpmeta>'
)


def encode(image: Image.Image, fmt: str, **params) -> bytes:
    """Save `image` in `fmt` (JPEG, PNG, WEBP, …) and return the file's bytes."""
    buffer = io.BytesIO()
    image.save(buffer, fmt, **params)
    return buffer.getvalue()


def exif_with_gps(orientation: int | None = None) -> Image.Exif:
    """EXIF as a phone writes it: camera model, GPS position, optionally an orientation."""
    exif = Image.Exif()
    exif[ExifTags.Base.Model] = 'Invented Phone 1'
    if orientation is not None:
        exif[ExifTags.Base.Orientation] = orientation
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    gps[ExifTags.GPS.GPSLatitudeRef] = 'N'
    gps[ExifTags.GPS.GPSLatitude] = (51.0, 30.0, 0.0)
    gps[ExifTags.GPS.GPSLongitudeRef] = 'W'
    gps[ExifTags.GPS.GPSLongitude] = (0.0, 7.0, 0.0)
    return exif


# sRGB's primaries and white point, adapted to D50 as ICC profiles store them (from the sRGB IEC61966-2.1 profile).
_SRGB_RED = (0.4361, 0.2225, 0.0139)
_SRGB_GREEN = (0.3851, 0.7169, 0.0971)
_SRGB_BLUE = (0.1431, 0.0606, 0.7141)
_D50 = (0.9642, 1.0, 0.8249)


def swapped_rgb_profile(marker: bytes = b'') -> bytes:
    """A minimal ICC v2 RGB profile whose red and green primaries are sRGB's swapped.

    So a pixel stored as pure red in this colour space *is* sRGB pure green: converting it to sRGB must
    turn (255, 0, 0) into about (0, 255, 0), while just dropping the profile would leave it red.
    `marker` is put in a private tag, to check the profile's bytes are not copied into the output.
    """

    def s15f16(value: float) -> bytes:
        return round(value * 65536).to_bytes(4, 'big', signed=True)

    def xyz(colour: tuple[float, float, float]) -> bytes:
        return b'XYZ \0\0\0\0' + b''.join(s15f16(c) for c in colour)

    gamma = b'curv\0\0\0\0' + (1).to_bytes(4, 'big') + (563).to_bytes(2, 'big') + b'\0\0'  # γ 2.2 as u8Fixed8
    tags = [
        (b'wtpt', xyz(_D50)),
        (b'rXYZ', xyz(_SRGB_GREEN)),
        (b'gXYZ', xyz(_SRGB_RED)),
        (b'bXYZ', xyz(_SRGB_BLUE)),
        (b'rTRC', gamma),
        (b'gTRC', gamma),
        (b'bTRC', gamma),
        (b'desc', b'desc\0\0\0\0' + (5).to_bytes(4, 'big') + b'test\0' + b'\0' * 79),
        (b'cprt', b'text\0\0\0\0' + b'none\0\0\0\0'),
    ]
    if marker:
        tags.append((b'zzzz', b'data\0\0\0\0' + b'\0\0\0\0' + marker))
    offset = 128 + 4 + 12 * len(tags)
    table, body = b'', b''
    for signature, data in tags:
        padded = data + b'\0' * (-len(data) % 4)
        table += signature + (offset + len(body)).to_bytes(4, 'big') + len(data).to_bytes(4, 'big')
        body += padded
    size = offset + len(body)
    header = (
        size.to_bytes(4, 'big')
        + b'\0\0\0\0'  # preferred CMM
        + bytes([2, 0x10, 0, 0])  # version 2.1
        + b'mntrRGB XYZ '
        + b'\0' * 12  # date
        + b'acsp'
        + b'\0' * 24  # platform, flags, manufacturer, model, attributes
        + b'\0\0\0\0'  # rendering intent: perceptual
        + b''.join(s15f16(c) for c in _D50)
        + b'\0' * 4  # creator
    )
    header += b'\0' * (128 - len(header))
    return header + len(tags).to_bytes(4, 'big') + table + body
