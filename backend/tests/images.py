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
