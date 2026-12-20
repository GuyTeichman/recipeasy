"""Stored originals: identified by content, capped in size, named by the server, swept when orphaned."""

import hashlib
import io
import os
import re
import time

import pytest
from images import encode, exif_with_gps
from PIL import Image

from recipeasy import imports, photos

ABC_SHA256 = 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'  # FIPS 180-2's test vector for "abc"
STORED = re.compile(r'imports/[0-9a-f]{32}\.(html|pdf|jpg|png|webp|txt)')
PNG = encode(Image.new('RGB', (40, 30), (200, 120, 40)), 'PNG')
PDF = b'%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n'


def test_typed_text_is_stored_as_utf8_with_its_hash(tmp_path):
    prepared = imports.prepare_text('abc')
    assert (prepared.data, prepared.extension, prepared.media_type) == (b'abc', 'txt', 'text/plain')
    assert prepared.sha256 == ABC_SHA256
    stored = imports.save(tmp_path, prepared)
    assert STORED.fullmatch(stored) and stored.endswith('.txt')
    assert (tmp_path / stored).read_bytes() == b'abc'
    assert imports.locate(tmp_path, stored) == tmp_path / stored


def test_typed_text_keeps_every_character_as_written():
    # 'é' is two bytes in UTF-8, so 'crème' is 6 bytes: c r è(2) m e.
    assert imports.prepare_text('crème').data == b'cr\xc3\xa8me'


@pytest.mark.parametrize('text', ['', '   \n\t '])
def test_blank_typed_text_is_refused(text):
    with pytest.raises(imports.EmptyOriginalError):
        imports.prepare_text(text)


def test_typed_text_over_100_000_characters_is_refused():
    assert imports.prepare_text('x' * 100_000).data == b'x' * 100_000
    with pytest.raises(imports.OriginalTooLargeError):
        imports.prepare_text('x' * 100_001)


def test_text_that_cannot_be_encoded_is_refused():
    with pytest.raises(imports.UnsupportedOriginalError):
        imports.prepare_text('half a surrogate \ud800')


def test_an_upload_is_identified_by_its_content_not_its_name():
    # The name is never passed in at all: only the bytes decide.
    png = imports.prepare_upload(PNG)
    assert (png.extension, png.media_type) == ('png', 'image/png')
    pdf = imports.prepare_upload(PDF)
    assert (pdf.extension, pdf.media_type, pdf.data) == ('pdf', 'application/pdf', PDF)
    assert pdf.sha256 == hashlib.sha256(PDF).hexdigest()


@pytest.mark.parametrize(
    'data',
    [
        b'<html><script>alert(1)</script></html>',
        b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"/>',
        b'MZ\x90\x00 an executable',
        b'PK\x03\x04 a zip',
        b' %PDF-1.7 not at the start',
    ],
)
def test_anything_but_a_pdf_or_an_image_is_refused(data):
    with pytest.raises(imports.UnsupportedOriginalError, match='not a PDF, JPEG, PNG or WebP image'):
        imports.prepare_upload(data)


def test_an_empty_upload_is_refused():
    with pytest.raises(imports.EmptyOriginalError):
        imports.prepare_upload(b'')


def test_a_pdf_over_64_mib_is_refused_and_one_at_the_limit_is_kept():
    # A scanned cookbook's PDF can be ~50 MB; a model reads it in page ranges (#214), so it is taken whole.
    limit = 64 * 1024 * 1024
    assert imports.prepare_upload(b'%PDF-' + b'x' * (limit - 5)).media_type == 'application/pdf'
    with pytest.raises(imports.OriginalTooLargeError, match='larger than 64 MiB'):
        imports.prepare_upload(b'%PDF-' + b'x' * (limit - 4))


def test_the_pdf_limit_is_what_the_size_column_allows():
    # import_job.size_bytes is CHECKed BETWEEN 1 AND 67108864 (migration 0021): a larger limit needs a migration.
    assert imports.MAX_PDF_BYTES == 67_108_864
    assert imports.MAX_IMAGE_BYTES == 10 * 1024 * 1024  # photos are unchanged


class _Reader(io.RawIOBase):
    """A stream of `size` bytes starting with `head`, recording every read's requested size."""

    def __init__(self, head, size):
        self.head, self.size, self.pos, self.asked = head, size, 0, []

    def readable(self):
        return True

    def read(self, n=-1):
        self.asked.append(n)
        n = self.size - self.pos if n is None or n < 0 else min(n, self.size - self.pos)
        prefix = self.head[self.pos : self.pos + n]
        chunk = prefix + b'x' * (n - len(prefix))
        self.pos += n
        return chunk


def test_an_uploaded_pdf_is_streamed_to_disk_never_read_whole(tmp_path):
    size = 3 * 1024 * 1024 + 7
    reader = _Reader(b'%PDF-1.7\n', size)
    saved = imports.save_upload(tmp_path, reader)
    assert STORED.fullmatch(saved.stored) and saved.stored.endswith('.pdf')
    assert (saved.media_type, saved.size) == ('application/pdf', size)
    expected = b'%PDF-1.7\n' + b'x' * (size - 9)
    assert (tmp_path / saved.stored).read_bytes() == expected
    assert saved.sha256 == hashlib.sha256(expected).hexdigest()
    assert all(0 < n <= 1024 * 1024 for n in reader.asked)  # in chunks of at most 1 MiB


def test_an_uploaded_pdf_over_the_limit_is_refused_and_leaves_no_file(tmp_path):
    reader = _Reader(b'%PDF-1.7\n', imports.MAX_PDF_BYTES + 1)
    with pytest.raises(imports.OriginalTooLargeError, match='larger than 64 MiB'):
        imports.save_upload(tmp_path, reader)
    assert list((tmp_path / 'imports').iterdir()) == []  # the part-written temp file is gone


def test_an_uploaded_photo_is_read_only_up_to_its_own_limit(tmp_path):
    saved = imports.save_upload(tmp_path, io.BytesIO(PNG))
    assert (saved.media_type, saved.sha256) == ('image/png', hashlib.sha256(PNG).hexdigest())
    reader = _Reader(b'\x89PNG\r\n\x1a\n', 30 * 1024 * 1024)
    with pytest.raises(photos.ImageTooLargeError):
        imports.save_upload(tmp_path, reader)
    assert reader.pos <= imports.MAX_IMAGE_BYTES + 1  # never the PDF limit's 64 MiB


def test_an_empty_or_unknown_upload_is_refused_when_streamed(tmp_path):
    with pytest.raises(imports.EmptyOriginalError):
        imports.save_upload(tmp_path, io.BytesIO(b''))
    with pytest.raises(imports.UnsupportedOriginalError):
        imports.save_upload(tmp_path, io.BytesIO(b'<html></html>'))


def test_an_image_over_10_mib_is_refused():
    with pytest.raises(photos.ImageTooLargeError):
        imports.prepare_upload(b'\x89PNG\r\n\x1a\n' + b'\0' * (10 * 1024 * 1024))


def test_a_photo_is_re_encoded_at_most_4096_px_without_its_metadata_and_hashed_as_uploaded():
    uploaded = encode(Image.new('RGB', (6000, 4000), (230, 200, 120)), 'JPEG', exif=exif_with_gps())
    prepared = imports.prepare_upload(uploaded)
    assert prepared.sha256 == hashlib.sha256(uploaded).hexdigest()
    assert prepared.media_type == 'image/jpeg'
    with Image.open(io.BytesIO(prepared.data)) as stored:
        # 6000 × 4000 scaled to a long edge of 4096: 4000 × 4096 / 6000 = 2730.67, rounded to 2731.
        assert stored.size == (4096, 2731)
        assert not stored.getexif()
        assert 'exif' not in stored.info
    assert b'Invented Phone 1' not in prepared.data


def test_a_fetched_page_is_kept_as_fetched_with_a_safe_charset():
    body = b'<html><body>Lemon drizzle</body></html>'
    page = imports.prepare_page(body, 'text/html', 'utf-8')
    assert (page.data, page.extension, page.media_type, page.charset) == (body, 'html', 'text/html', 'utf-8')
    assert imports.prepare_page(body, 'application/xhtml+xml', None).extension == 'html'


@pytest.mark.parametrize('charset', ['utf-8\r\nSet-Cookie: a=b', 'x' * 41, 'utf 8', 'é'])
def test_a_charset_that_is_not_a_plain_token_is_dropped(charset):
    assert imports.prepare_page(b'<p>x</p>', 'text/html', charset).charset is None


def test_an_empty_page_is_refused():
    with pytest.raises(imports.EmptyOriginalError):
        imports.prepare_page(b'', 'text/html', None)


@pytest.mark.parametrize(
    'stored',
    [
        'imports/../recipeasy.db',
        'photos/0123456789abcdef0123456789abcdef.jpg',
        'imports/0123456789ABCDEF0123456789abcdef.txt',
        'imports/0123456789abcdef0123456789abcdef.exe',
        'imports/0123456789abcdef0123456789abcdef.txt/../../recipeasy.db',
        '/etc/passwd',
        'imports\\0123456789abcdef0123456789abcdef.txt',
    ],
)
def test_locate_and_remove_touch_only_names_save_writes(tmp_path, stored):
    victim = tmp_path / 'recipeasy.db'
    victim.write_bytes(b'precious')
    assert imports.locate(tmp_path, stored) is None
    imports.remove(tmp_path, stored)
    assert victim.read_bytes() == b'precious'


def test_remove_deletes_a_stored_original(tmp_path):
    stored = imports.save(tmp_path, imports.prepare_text('abc'))
    imports.remove(tmp_path, stored)
    assert not (tmp_path / stored).exists()
    imports.remove(tmp_path, stored)  # already gone: no error


def _aged(path, seconds):
    then = time.time() - seconds
    os.utime(path, (then, then))


def test_the_sweep_deletes_only_old_unreferenced_originals_and_temp_files(tmp_path):
    folder = tmp_path / 'imports'
    folder.mkdir()
    old_orphan = folder / ('a' * 32 + '.pdf')
    young_orphan = folder / ('b' * 32 + '.pdf')
    referenced = folder / ('c' * 32 + '.txt')
    temp = folder / '.tmp-abc123.part'
    notes = folder / 'notes.txt'
    for path in (old_orphan, young_orphan, referenced, temp, notes):
        path.write_bytes(b'x')
    for path in (old_orphan, referenced, temp, notes):
        _aged(path, 2 * 60 * 60)
    _aged(young_orphan, 10 * 60)

    removed = imports.sweep(tmp_path, {f'imports/{referenced.name}'})

    assert sorted(removed) == sorted([f'imports/{old_orphan.name}', f'imports/{temp.name}'])
    assert sorted(p.name for p in folder.iterdir()) == sorted([young_orphan.name, referenced.name, notes.name])


def test_the_sweep_of_a_missing_folder_does_nothing(tmp_path):
    assert imports.sweep(tmp_path, set()) == []


@pytest.mark.parametrize(
    ('name', 'shown'),
    [
        ('Lemon drizzle.pdf', 'Lemon drizzle.pdf'),
        ('evil\r\nname\x00.pdf', 'evilname.pdf'),
        ('\u202efdp.exe', 'fdp.exe'),
        ('  ', None),
        (None, None),
        ('x' * 300, 'x' * 255),
    ],
)
def test_an_upload_name_is_kept_only_as_clean_display_text(name, shown):
    assert imports.display_name(name) == shown


@pytest.mark.parametrize(
    ('media_type', 'charset', 'served'),
    [
        ('text/html', 'iso-8859-1', 'text/plain; charset=iso-8859-1'),
        ('application/xhtml+xml', None, 'text/plain; charset=utf-8'),
        ('text/html', 'bad charset\r\n', 'text/plain; charset=utf-8'),
        ('text/plain', None, 'text/plain; charset=utf-8'),
        ('application/pdf', None, 'application/pdf'),
        ('image/webp', None, 'image/webp'),
    ],
)
def test_a_page_is_only_ever_served_as_plain_text(media_type, charset, served):
    assert imports.served_media_type(media_type, charset) == served


def test_a_photo_that_re_encodes_past_20_mib_is_refused(monkeypatch):
    # A palette PNG of noise can be small uploaded and huge once rebuilt as RGB; the stored size is capped too.
    big = photos.PreparedPhoto(b'\x89PNG' + b'\0' * (20 * 1024 * 1024), 'png', 'image/png')
    monkeypatch.setattr(photos, 'prepare', lambda data, max_edge: big)
    with pytest.raises(imports.OriginalTooLargeError, match='re-encoded'):
        imports.prepare_upload(PNG)
