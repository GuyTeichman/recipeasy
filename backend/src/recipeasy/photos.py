"""Recipe photos: check an upload, re-encode it without metadata, and store it under the data dir.

An upload is untrusted. It is identified by its content, never by its file name or declared type, and
only JPEG, PNG and WebP are accepted. The pixel count is checked from the header before anything is
decoded, so a decompression bomb is refused cheaply. The image is then rebuilt from its pixels alone,
so EXIF (GPS position, camera), XMP and comments are dropped; only the colour profile is kept.

Files are named by the server (`photos/<uuid4 hex>.<ext>`, relative to the data dir), never by the
client, and only names of exactly that shape are ever read back or deleted, so even a tampered
database value cannot point the server at another file.
"""

import io
import logging
import os
import re
import tempfile
import uuid
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

PHOTOS_DIR = 'photos'
MAX_PHOTO_BYTES = 10 * 1024 * 1024
# 50 megapixels covers a phone's full-resolution photo; decoding one takes about 150 MB as RGB.
MAX_PIXELS = 50_000_000
MAX_EDGE = 2048
QUALITY = 85

# Pillow format name -> (file extension, media type).
_FORMATS = {'JPEG': ('jpg', 'image/jpeg'), 'PNG': ('png', 'image/png'), 'WEBP': ('webp', 'image/webp')}
MEDIA_TYPES = {extension: media_type for extension, media_type in _FORMATS.values()}
_STORED_NAME = re.compile(rf'{PHOTOS_DIR}/[0-9a-f]{{32}}\.(jpg|png|webp)')
_SAVE_OPTIONS = {'JPEG': {'quality': QUALITY, 'optimize': True}, 'PNG': {}, 'WEBP': {'quality': QUALITY}}

log = logging.getLogger(__name__)


class PhotoError(Exception):
    """An upload refused as a photo."""


class UnsupportedImageError(PhotoError):
    """The upload is not a readable JPEG, PNG or WebP image."""


class ImageTooLargeError(PhotoError):
    """The upload has too many bytes or too many pixels."""


@dataclass(frozen=True)
class PreparedPhoto:
    """A re-encoded photo, ready to store."""

    data: bytes
    extension: str
    media_type: str


def prepare(data: bytes) -> PreparedPhoto:
    """Check an uploaded image and re-encode it upright, at most MAX_EDGE px, with its metadata stripped."""
    if len(data) > MAX_PHOTO_BYTES:
        raise ImageTooLargeError(f'the file is larger than {MAX_PHOTO_BYTES // (1024 * 1024)} MiB')
    fmt = _sniff(data)
    if fmt is None:
        raise UnsupportedImageError('the file is not a JPEG, PNG or WebP image')
    try:
        # formats=[fmt]: Pillow parses it only as the format its first bytes claim, never guesses another.
        with Image.open(io.BytesIO(data), formats=[fmt]) as image:
            width, height = image.size
            if width * height > MAX_PIXELS:
                raise ImageTooLargeError(
                    f'the image is {width} × {height} = {width * height:,} pixels; the limit is {MAX_PIXELS:,}'
                )
            clean, icc_profile = _upright_and_clean(image, keep_alpha=fmt != 'JPEG')
    except Image.DecompressionBombError as exc:  # Pillow's own, far higher limit, hit while opening
        raise ImageTooLargeError(f'the image has more than {MAX_PIXELS:,} pixels') from exc
    except (PhotoError, MemoryError):
        raise
    except Exception as exc:
        # Decoding untrusted bytes can fail in many ways (OSError, SyntaxError, ValueError, …); all mean
        # the same thing to the uploader.
        raise UnsupportedImageError('the file is not a readable JPEG, PNG or WebP image') from exc
    buffer = io.BytesIO()
    options = _SAVE_OPTIONS[fmt] | ({'icc_profile': icc_profile} if icc_profile else {})
    clean.save(buffer, fmt, **options)
    extension, media_type = _FORMATS[fmt]
    return PreparedPhoto(buffer.getvalue(), extension, media_type)


def _sniff(data: bytes) -> str | None:
    """The format the file's signature names, or None."""
    if data.startswith(b'\xff\xd8\xff'):
        return 'JPEG'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'PNG'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'WEBP'
    return None


def _upright_and_clean(image: Image.Image, *, keep_alpha: bool) -> tuple[Image.Image, bytes | None]:
    """Decode, apply the EXIF orientation, downscale, and copy the pixels into an image with no metadata."""
    if image.format == 'JPEG':
        # Let libjpeg decode at 1/2, 1/4 or 1/8 scale when that still covers MAX_EDGE: far less memory.
        image.draft('RGB', (MAX_EDGE, MAX_EDGE))
    image.load()
    # Orientation first: once EXIF is dropped, a phone photo stored sideways would stay sideways.
    upright = ImageOps.exif_transpose(image)
    mode = 'RGBA' if keep_alpha and upright.has_transparency_data else 'RGB'
    # The profile describes RGB data; a grey or CMYK one would be wrong once converted.
    icc_profile = upright.info.get('icc_profile') if upright.mode in ('RGB', 'RGBA') else None
    converted = upright.convert(mode)
    converted.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)  # only ever shrinks
    # A fresh image from the raw pixels carries no `info`, so no EXIF, XMP or text chunk can reach the
    # encoder, whatever a Pillow version would otherwise copy across by default.
    return Image.frombytes(mode, converted.size, converted.tobytes()), icc_profile


def save(data_dir: Path, photo: PreparedPhoto) -> str:
    """Write the photo atomically under data_dir/photos with a random name; return its stored path."""
    folder = Path(data_dir) / PHOTOS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    name = f'{uuid.uuid4().hex}.{photo.extension}'
    # Write a temp file in the same folder, then rename: the final name never holds a partial file.
    descriptor, temp = tempfile.mkstemp(dir=folder, prefix='.tmp-', suffix='.part')
    try:
        with os.fdopen(descriptor, 'wb') as file:
            file.write(photo.data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, folder / name)
    except BaseException:
        with suppress(OSError):
            os.unlink(temp)
        raise
    return f'{PHOTOS_DIR}/{name}'


def locate(data_dir: Path, stored: str) -> Path | None:
    """The file of a stored photo path, or None if it is not one `save` would write or the file is gone."""
    if not _STORED_NAME.fullmatch(stored):
        return None
    path = Path(data_dir) / stored
    return path if path.is_file() else None


def remove(data_dir: Path, stored: str) -> None:
    """Delete a stored photo's file; a missing file, or a path `save` would never write, is left alone."""
    if not _STORED_NAME.fullmatch(stored):
        log.warning('not deleting %r: not a stored photo path', stored)
        return
    try:
        (Path(data_dir) / stored).unlink(missing_ok=True)
    except OSError:
        # Called after the database commit, so the request has succeeded; an undeletable file (open
        # elsewhere on Windows, say) is only an orphan on disk, not a reason to report failure.
        log.warning('could not delete photo %s', stored, exc_info=True)


def media_type(stored: str) -> str:
    """The media type of a stored photo path, from the extension `save` gave it."""
    return MEDIA_TYPES[stored.rsplit('.', 1)[-1]]
