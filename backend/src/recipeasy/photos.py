"""Recipe photos: check an upload, re-encode it without metadata, and store it under the data dir.

An upload is untrusted. It is identified by its content, never by its file name or declared type, and
only JPEG, PNG and WebP are accepted. The pixel count is checked from the header before anything is
decoded, so a decompression bomb is refused cheaply. The image is then rebuilt from its pixels alone,
so EXIF (GPS position, camera), XMP, comments and the colour profile are all dropped; pixels tagged
with a profile are first converted to sRGB, which is what an untagged image is taken to be.

Files are named by the server (`photos/<uuid4 hex>.<ext>`, relative to the data dir), never by the
client, and only names of exactly that shape are ever read back or deleted, so even a tampered
database value cannot point the server at another file.
"""

import io
import logging
import os
import re
import tempfile
import time
import uuid
from collections.abc import Collection
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from recipeasy import locks

try:
    from PIL import ImageCms
except ImportError:  # Pillow built without LittleCMS: profiles are dropped and pixels kept as they are
    ImageCms = None

PHOTOS_DIR = 'photos'
MAX_PHOTO_BYTES = 10 * 1024 * 1024
# Per format, because a JPEG is decoded at 1/2, 1/4 or 1/8 scale when that still covers MAX_EDGE (libjpeg's
# draft mode), while PNG and WebP are always decoded in full, at up to 4 bytes a pixel (RGBA). Measured
# peak memory growth for one upload at the limit (noise images, Pillow 13, Windows, peak working set):
# a 120 MP JPEG about 60 MB; a 40 MP RGBA PNG about 355 MB (the decoded image, then a premultiplied copy
# while resizing); a 40 MP alpha WebP about 620 MB (libwebp's buffer and Pillow's copy of it). 120 MP
# stays below Pillow's own hard limit (2 × 89.5 MP), which would otherwise refuse the JPEG first.
MAX_PIXELS = {'JPEG': 120_000_000, 'PNG': 40_000_000, 'WEBP': 40_000_000}
MAX_EDGE = 2048
QUALITY = 85

# Pillow format name -> (file extension, media type).
_FORMATS = {'JPEG': ('jpg', 'image/jpeg'), 'PNG': ('png', 'image/png'), 'WEBP': ('webp', 'image/webp')}
MEDIA_TYPES = {extension: media_type for extension, media_type in _FORMATS.values()}
_STORED_NAME = re.compile(rf'{PHOTOS_DIR}/[0-9a-f]{{32}}\.(jpg|png|webp)')
# What `tempfile.mkstemp(prefix='.tmp-', suffix='.part')` in `save` names a file while it is written.
_TEMP_NAME = re.compile(r'\.tmp-[a-z0-9_]+\.part')
# A file younger than this may belong to an upload still in progress, so the sweep leaves it alone.
SWEEP_GRACE_S = 60 * 60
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


def prepare(
    data: bytes, *, max_edge: int = MAX_EDGE, crop: tuple[float, float, float, float] | None = None
) -> PreparedPhoto:
    """Check an uploaded image and re-encode it upright, at most `max_edge` px, with its metadata stripped.

    `crop` keeps only that part of the image: (left, top, right, bottom) as fractions of its pixels as stored, from
    the top left (#220, a dish photo cut from an original). Every check is made on the whole image first.
    """
    if len(data) > MAX_PHOTO_BYTES:
        raise ImageTooLargeError(f'the file is larger than {MAX_PHOTO_BYTES // (1024 * 1024)} MiB')
    fmt = sniff(data)
    if fmt is None:
        raise UnsupportedImageError('the file is not a JPEG, PNG or WebP image')
    try:
        # formats=[fmt]: Pillow parses it only as the format its first bytes claim, never guesses another.
        with Image.open(io.BytesIO(data), formats=[fmt]) as image:
            width, height = image.size
            limit = MAX_PIXELS[fmt]
            if width * height > limit:
                raise ImageTooLargeError(
                    f'the image is {width} × {height} = {width * height:,} pixels; the limit is {limit:,}'
                )
            clean = _rebuild(image, keep_alpha=fmt != 'JPEG', max_edge=max_edge, crop=crop)
    except Image.DecompressionBombError as exc:  # Pillow's own, far higher limit, hit while opening
        raise ImageTooLargeError(f'the image has more than {MAX_PIXELS[fmt]:,} pixels') from exc
    except (PhotoError, MemoryError):
        raise
    except Exception as exc:
        # Decoding untrusted bytes can fail in many ways (OSError, SyntaxError, ValueError, …); all mean
        # the same thing to the uploader.
        raise UnsupportedImageError('the file is not a readable JPEG, PNG or WebP image') from exc
    buffer = io.BytesIO()
    clean.save(buffer, fmt, **_SAVE_OPTIONS[fmt])
    extension, media_type = _FORMATS[fmt]
    return PreparedPhoto(buffer.getvalue(), extension, media_type)


def check(data: bytes, *, max_bytes: int = MAX_PHOTO_BYTES) -> PreparedPhoto:
    """Check a photo read back from an export and return it to store as it is, its bytes unchanged.

    The same signature and size checks an upload passes, its pixel count read from the header; it is not
    re-encoded, because it was stored by `prepare` (an export holds photos as the app wrote them). `max_bytes`
    bounds the file: re-encoding can leave a stored photo larger than its upload was. Raises as `prepare` does.
    """
    if len(data) > max_bytes:
        raise ImageTooLargeError(f'the file is larger than {max_bytes // (1024 * 1024)} MiB')
    fmt = sniff(data)
    if fmt is None:
        raise UnsupportedImageError('the file is not a JPEG, PNG or WebP image')
    try:
        with Image.open(io.BytesIO(data), formats=[fmt]) as image:
            width, height = image.size
            if width * height <= MAX_PIXELS[fmt]:
                image.load()  # the whole image decodes: a damaged or truncated body is refused, not stored
    except Image.DecompressionBombError as exc:
        raise ImageTooLargeError(f'the image has more than {MAX_PIXELS[fmt]:,} pixels') from exc
    except Exception as exc:  # untrusted bytes: any failure to read the header means the same
        raise UnsupportedImageError('the file is not a readable JPEG, PNG or WebP image') from exc
    if width * height > MAX_PIXELS[fmt]:
        raise ImageTooLargeError(
            f'the image is {width} × {height} = {width * height:,} pixels; the limit is {MAX_PIXELS[fmt]:,}'
        )
    extension, media_type = _FORMATS[fmt]
    return PreparedPhoto(data, extension, media_type)


def sniff(data: bytes) -> str | None:
    """The format the file's signature names, or None."""
    if data.startswith(b'\xff\xd8\xff'):
        return 'JPEG'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'PNG'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'WEBP'
    return None


def _rebuild(
    image: Image.Image, *, keep_alpha: bool, max_edge: int, crop: tuple[float, float, float, float] | None = None
) -> Image.Image:
    """Decode, shrink, turn upright, convert to 8-bit sRGB, and copy the pixels into an image with no metadata.

    Shrinking comes first, so every step after decoding works on at most `max_edge` × `max_edge` pixels.
    """
    width, height = image.size
    if image.format == 'JPEG' and max(width, height) > max_edge:
        # Ask libjpeg for the smallest 1/2, 1/4 or 1/8 scale that still covers the final size.
        scale = max_edge / max(width, height)
        image.draft('RGB', (max(1, int(width * scale)), max(1, int(height * scale))))
    image.load()
    icc_profile = image.info.get('icc_profile')
    if crop is not None:
        image = _cropped(image, crop)
    if image.mode in ('1', 'P'):
        # Resizing these is nearest-neighbour only; give the filter real tones to work with.
        image = image.convert(
            'RGBA' if keep_alpha and image.has_transparency_data else 'L' if image.mode == '1' else 'RGB'
        )
    image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)  # only ever shrinks
    # Before EXIF is dropped, or a phone photo stored sideways would stay sideways. A crop is not turned: it is cut
    # from the pixels as stored, as a PDF draws them and as a model was shown them.
    if crop is None:
        ImageOps.exif_transpose(image, in_place=True)
    if image.mode in ('I', 'I;16', 'I;16L', 'I;16B', 'I;16N'):
        # 16-bit grey: scale 0–65535 down to 0–255; a plain convert would clip everything above 255 to white.
        image = image.convert('I').point(lambda value: value * (1 / 256)).convert('L')
    mode = 'RGBA' if keep_alpha and image.has_transparency_data else 'RGB'
    image = _to_srgb(image, icc_profile, mode)
    # A fresh image from the raw pixels carries no `info`, so no EXIF, XMP, text chunk or profile can reach
    # the encoder, whatever a Pillow version would otherwise copy across by default.
    return Image.frombytes(mode, image.size, image.tobytes())


MIN_CROP = 16  # pixels a side: anything smaller is no photo


def _cropped(image: Image.Image, crop: tuple[float, float, float, float]) -> Image.Image:
    """The part of `image` the fractions name, before anything turns it: the stored pixels, as a model saw them."""
    width, height = image.size  # a JPEG may already be decoded at a smaller scale: fractions hold either way
    left, top, right, bottom = (min(1.0, max(0.0, value)) for value in crop)
    box = (round(left * width), round(top * height), round(right * width), round(bottom * height))
    if box[2] - box[0] < MIN_CROP or box[3] - box[1] < MIN_CROP:
        raise UnsupportedImageError('the part of the image to keep is too small')
    cropped = image.crop(box)
    cropped.info = image.info  # the colour profile still applies
    return cropped


def _to_srgb(image: Image.Image, icc_profile: bytes | None, mode: str) -> Image.Image:
    """The image in `mode`, its colours converted from its embedded profile to sRGB when that is possible."""
    if icc_profile and ImageCms is not None:
        try:
            source = ImageCms.ImageCmsProfile(io.BytesIO(icc_profile))
            return ImageCms.profileToProfile(image, source, ImageCms.createProfile('sRGB'), outputMode=mode)
        except (ImageCms.PyCMSError, OSError, ValueError, TypeError):
            # An unreadable profile, or one that does not fit the pixels: keep the pixels as they are.
            log.info('dropping an unusable colour profile', exc_info=True)
    return image if image.mode == mode else image.convert(mode)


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


def is_stored_path(stored: str) -> bool:
    """Whether `stored` is a name `save` would write."""
    return _STORED_NAME.fullmatch(stored) is not None


def locate(data_dir: Path, stored: str) -> Path | None:
    """The file of a stored photo path, or None if it is not one `save` would write or the file is gone."""
    if not is_stored_path(stored):
        return None
    path = Path(data_dir) / stored
    return path if path.is_file() else None


def remove(data_dir: Path, stored: str) -> None:
    """Delete a stored photo's file; a missing file, or a path `save` would never write, is left alone."""
    if not _STORED_NAME.fullmatch(stored):
        log.warning('not deleting %r: not a stored photo path', stored)
        return
    try:
        # Queued, not done, while a backup copies the files its database copy refers to.
        locks.remove_file(Path(data_dir) / stored)
    except OSError:
        # Called after the database commit, so the request has succeeded; an undeletable file (open
        # elsewhere on Windows, say) is only an orphan on disk, not a reason to report failure.
        log.warning('could not delete photo %s', stored, exc_info=True)


def media_type(stored: str) -> str:
    """The media type of a stored photo path, from the extension `save` gave it."""
    return MEDIA_TYPES[stored.rsplit('.', 1)[-1]]


def sweep(data_dir: Path, referenced: Collection[str], *, grace_s: float = SWEEP_GRACE_S) -> list[str]:
    """Delete photo files no recipe refers to, and temp files left by an interrupted write; return their paths.

    A crash between writing a photo and committing it, or between a commit and deleting the old photo,
    leaves such files. Only names `save` writes are considered, so nothing else in the folder is touched,
    and only files older than `grace_s`, so an upload still committing in another process is not raced.
    """
    folder = Path(data_dir) / PHOTOS_DIR
    if not folder.is_dir():
        return []
    cutoff = time.time() - grace_s
    removed = []
    with locks.hold():  # never while a backup copies the files
        for path in folder.iterdir():
            stored = f'{PHOTOS_DIR}/{path.name}'
            orphan = _STORED_NAME.fullmatch(stored) is not None and stored not in referenced
            if not (orphan or _TEMP_NAME.fullmatch(path.name)):
                continue
            try:
                if not path.is_file() or path.stat().st_mtime > cutoff:
                    continue
                path.unlink()
            except OSError:
                log.warning('could not sweep %s', stored, exc_info=True)
                continue
            removed.append(stored)
    if removed:
        log.info('swept %d orphaned photo file(s)', len(removed))
    return removed
