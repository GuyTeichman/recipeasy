"""Import originals: check a capture, store it under the data dir, serve it safely, and sweep orphans.

An original is the source an import was captured from, kept so the draft can be reviewed beside it: a fetched
page, an uploaded PDF or photo, or typed text. All of it is untrusted.

- **Identified by content.** An upload's type comes from its first bytes, never from its file name or declared
  type. Only PDF, JPEG, PNG and WebP files are accepted; HTML is only ever fetched, never uploaded.
- **Never opened or executed.** A PDF is stored as uploaded and not parsed here (only a long one sent to a paid
  model in parts is opened, by `pdf_pages` in a separate, limited process). A photo is decoded only by
  `photos.prepare`, with its pixel limits, and re-encoded without its metadata (GPS position, camera), at up
  to 4096 px so the print in a cookbook photo stays legible. Its hash is of the bytes as uploaded.
- **Capped.** Pages at the fetcher's 5 MiB, PDFs at 64 MiB, photos at 10 MiB, typed text at 100 000 characters.
  A PDF upload is streamed to disk in chunks (`save_upload`), never held whole; a model reads a long one in page
  ranges (`pdf_pages`), which is why it may be so large.
- **Named by the server.** Files are `imports/<uuid4 hex>.<ext>` (relative to the data dir), the extension from
  the sniffed type, and only names of exactly that shape are ever read back or deleted, so even a tampered
  database value cannot point the server at another file. They are written to a temp file and renamed.
- **Served inertly.** A page goes out as plain text, never as HTML, so it cannot run script on the app's origin.
"""

import hashlib
import logging
import os
import re
import tempfile
import time
import unicodedata
import uuid
from collections.abc import Callable, Collection
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from recipeasy import locks, photos

IMPORTS_DIR = 'imports'
# A scanned cookbook's PDF can be ~50 MB. 64 MiB is all `import_job.size_bytes` allows (migration 0021's CHECK):
# a larger limit needs a migration first.
MAX_PDF_BYTES = 64 * 1024 * 1024
MAX_IMAGE_BYTES = photos.MAX_PHOTO_BYTES
# A photo re-encoded at 4096 px is stored only up to this: a small palette PNG of noise can grow many times over.
MAX_REENCODED_IMAGE_BYTES = 20 * 1024 * 1024
# The largest upload of any kind; an upload is read up to one byte past it, so a larger one is seen as such.
MAX_UPLOAD_BYTES = max(MAX_PDF_BYTES, MAX_IMAGE_BYTES)
MAX_TEXT_CHARS = 100_000
# Enough to tell a PDF ("%PDF-") from anything else before the rest is read; an upload is copied in such chunks.
_SNIFF_BYTES = 16
_CHUNK_BYTES = 1024 * 1024
# Long enough for a photo of a cookbook page to stay readable, where a recipe photo stops at 2048.
IMAGE_MAX_EDGE = 4096
MAX_NAME_CHARS = 255

PAGE_MEDIA_TYPES = ('text/html', 'application/xhtml+xml')
_STORED_NAME = re.compile(rf'{IMPORTS_DIR}/[0-9a-f]{{32}}\.(html|pdf|jpg|png|webp|txt)')
# What `tempfile.mkstemp(prefix='.tmp-', suffix='.part')` in `save` names a file while it is written.
_TEMP_NAME = re.compile(r'\.tmp-[a-z0-9_]+\.part')
# A charset is echoed in a response header, so only a plain token is ever kept (no spaces, quotes or CR/LF).
_CHARSET = re.compile(r'[A-Za-z0-9._:+-]{1,40}')
# Controls (including CR, LF and tab) and the bidi overrides, which could make a name read as another.
_UNWANTED_IN_NAME = re.compile('[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]')
SWEEP_GRACE_S = photos.SWEEP_GRACE_S

log = logging.getLogger(__name__)


class OriginalError(Exception):
    """A capture refused as an import original."""


class UnsupportedOriginalError(OriginalError):
    """The upload is not a PDF, JPEG, PNG or WebP file, or typed text that cannot be stored."""


class OriginalTooLargeError(OriginalError):
    """The capture is over its kind's size limit."""


class EmptyOriginalError(OriginalError):
    """The capture holds nothing."""


@dataclass(frozen=True)
class PreparedOriginal:
    """An original ready to store: its bytes, extension and media type, and the hash of the bytes as received."""

    data: bytes
    extension: str
    media_type: str
    sha256: str
    charset: str | None = None


def prepare_upload(data: bytes) -> PreparedOriginal:
    """Check an uploaded file by its content: a PDF is kept as uploaded, a photo re-encoded without metadata."""
    if not data:
        raise EmptyOriginalError('the file is empty')
    digest = hashlib.sha256(data).hexdigest()
    if data.startswith(b'%PDF-'):
        if len(data) > MAX_PDF_BYTES:
            raise OriginalTooLargeError(f'the file is larger than {MAX_PDF_BYTES // (1024 * 1024)} MiB')
        return PreparedOriginal(data, 'pdf', 'application/pdf', digest)
    if photos.sniff(data) is not None:
        # photos.prepare refuses more than 10 MiB (413) and an unreadable image (415) itself.
        photo = photos.prepare(data, max_edge=IMAGE_MAX_EDGE)
        if len(photo.data) > MAX_REENCODED_IMAGE_BYTES:
            # A small palette PNG of noise can grow many times over once rebuilt as RGB at 4096 px.
            limit = MAX_REENCODED_IMAGE_BYTES // (1024 * 1024)
            raise OriginalTooLargeError(f'the image is larger than {limit} MiB re-encoded')
        return PreparedOriginal(photo.data, photo.extension, photo.media_type, digest)
    if len(data) > MAX_UPLOAD_BYTES:
        raise OriginalTooLargeError(f'the file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MiB')
    raise UnsupportedOriginalError('the file is not a PDF, JPEG, PNG or WebP image')


def prepare_text(text: str) -> PreparedOriginal:
    """Typed text, stored as UTF-8 exactly as typed."""
    if not text.strip():
        raise EmptyOriginalError('the text is empty')
    if len(text) > MAX_TEXT_CHARS:
        raise OriginalTooLargeError(f'the text is longer than {MAX_TEXT_CHARS:,} characters')
    try:
        data = text.encode('utf-8')
    except UnicodeEncodeError as exc:  # a lone surrogate, which JSON can carry but UTF-8 cannot
        raise UnsupportedOriginalError('the text holds a character that cannot be stored') from exc
    return PreparedOriginal(data, 'txt', 'text/plain', hashlib.sha256(data).hexdigest())


def prepare_page(body: bytes, media_type: str, charset: str | None) -> PreparedOriginal:
    """A fetched page, stored as its bytes were fetched; a declared charset is kept only if it is a plain token."""
    if media_type not in PAGE_MEDIA_TYPES:
        raise UnsupportedOriginalError(f'a page must be HTML or XHTML, not {media_type[:100]}')
    if not body:
        raise EmptyOriginalError('the page is empty')
    if len(body) > MAX_PDF_BYTES:  # the fetcher stops at 5 MiB; this only backs the column's CHECK
        raise OriginalTooLargeError('the page is too large')
    kept = charset if charset is not None and _CHARSET.fullmatch(charset) else None
    return PreparedOriginal(body, 'html', media_type, hashlib.sha256(body).hexdigest(), kept)


def display_name(name: str | None) -> str | None:
    """An upload's file name as display text only: controls and bidi overrides removed, at most 255 characters."""
    if name is None:
        return None
    cleaned = unicodedata.normalize('NFC', _UNWANTED_IN_NAME.sub('', name)).strip()[:MAX_NAME_CHARS]
    return cleaned or None


def save(data_dir: Path, original: PreparedOriginal) -> str:
    """Write the original atomically under data_dir/imports with a random name; return its stored path."""
    return _write(data_dir, original.extension, lambda file: file.write(original.data))


@dataclass(frozen=True)
class SavedOriginal:
    """An upload checked and stored: its stored path, media type, size, and the hash of the bytes as received."""

    stored: str
    media_type: str
    size: int
    sha256: str


def save_upload(data_dir: Path, upload: BinaryIO) -> SavedOriginal:
    """Check an uploaded file by its content and store it, as `prepare_upload` then `save` would.

    A PDF is copied to disk in chunks of at most 1 MiB as it is read, hashed on the way, and refused once it
    passes MAX_PDF_BYTES, so at most a chunk of it is ever in memory; the part written is deleted. Anything else
    is read only up to a photo's limit (and one byte past it), then checked as before.
    """
    head = upload.read(_SNIFF_BYTES)
    if not head.startswith(b'%PDF-'):
        original = prepare_upload(head + upload.read(MAX_IMAGE_BYTES + 1 - len(head)))
        stored = save(data_dir, original)
        return SavedOriginal(stored, original.media_type, len(original.data), original.sha256)
    digest, size = hashlib.sha256(head), len(head)

    def copy(file: BinaryIO) -> None:
        nonlocal size
        file.write(head)
        while chunk := upload.read(_CHUNK_BYTES):
            size += len(chunk)
            if size > MAX_PDF_BYTES:
                raise OriginalTooLargeError(f'the file is larger than {MAX_PDF_BYTES // (1024 * 1024)} MiB')
            digest.update(chunk)
            file.write(chunk)

    stored = _write(data_dir, 'pdf', copy)
    return SavedOriginal(stored, 'application/pdf', size, digest.hexdigest())


def _write(data_dir: Path, extension: str, write: Callable[[BinaryIO], object]) -> str:
    """Write a new file under data_dir/imports with `write`, atomically, with a random name; return its path."""
    folder = Path(data_dir) / IMPORTS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    name = f'{uuid.uuid4().hex}.{extension}'
    # Write a temp file in the same folder, then rename: the final name never holds a partial file.
    descriptor, temp = tempfile.mkstemp(dir=folder, prefix='.tmp-', suffix='.part')
    try:
        with os.fdopen(descriptor, 'wb') as file:
            write(file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, folder / name)
    except BaseException:
        with suppress(OSError):
            os.unlink(temp)
        raise
    return f'{IMPORTS_DIR}/{name}'


def is_stored_path(stored: str) -> bool:
    """Whether `stored` is a name `save` would write."""
    return _STORED_NAME.fullmatch(stored) is not None


def locate(data_dir: Path, stored: str) -> Path | None:
    """The file of a stored original, or None if it is not a name `save` would write or the file is gone."""
    if not is_stored_path(stored):
        return None
    path = Path(data_dir) / stored
    return path if path.is_file() else None


def remove(data_dir: Path, stored: str) -> None:
    """Delete a stored original's file; a missing file, or a path `save` would never write, is left alone."""
    if not is_stored_path(stored):
        log.warning('not deleting %r: not a stored import path', stored)
        return
    try:
        # Queued, not done, while a backup copies the files its database copy refers to.
        locks.remove_file(Path(data_dir) / stored)
    except OSError:
        # Called after the database commit, so the request has succeeded; the file is only an orphan, which
        # the next start-up's sweep removes.
        log.warning('could not delete import original %s', stored, exc_info=True)


def served_media_type(media_type: str, charset: str | None) -> str:
    """The Content-Type an original is served with: a page, or typed text, only ever as plain text."""
    if media_type in PAGE_MEDIA_TYPES or media_type == 'text/plain':
        kept = charset if charset is not None and _CHARSET.fullmatch(charset) else 'utf-8'
        return f'text/plain; charset={kept}'
    return media_type


def sweep(data_dir: Path, referenced: Collection[str], *, grace_s: float = SWEEP_GRACE_S) -> list[str]:
    """Delete originals no import job refers to, and temp files left by an interrupted write; return their paths.

    A crash between writing an original and committing its job leaves such a file. Only names `save` writes
    are considered, so nothing else in the folder is touched, and only files older than `grace_s`, so an import
    still committing in another process is not raced.
    """
    folder = Path(data_dir) / IMPORTS_DIR
    if not folder.is_dir():
        return []
    cutoff = time.time() - grace_s
    removed = []
    with locks.hold():  # never while a backup copies the files
        for path in folder.iterdir():
            stored = f'{IMPORTS_DIR}/{path.name}'
            orphan = is_stored_path(stored) and stored not in referenced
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
        log.info('swept %d orphaned import original(s)', len(removed))
    return removed
