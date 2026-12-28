"""Export and import beyond the round trip (#49): unreadable patches, the seed catch-up, a missing photo, the
exports folder, the command-line tools, and the check an exported photo passes.

State is built through the API with invented recipes; only what no endpoint can do (a patch from a newer
Recipeasy, a photo file gone from disk) is written directly.
"""

import io
import json
import os
import sqlite3
import time
import zipfile

import pytest
from export_library import build_library, png
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy import db, instance_lock, photos
from recipeasy.library_cli import export_main, import_main
from recipeasy.main import create_app
from recipeasy.services import export, library_import


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as test_client:
        yield test_client


def export_of(client) -> bytes:
    response = client.get('/api/export')
    assert response.status_code == 200, response.text
    return response.content


def import_into(data_dir, data: bytes):
    with TestClient(create_app(data_dir=data_dir)) as client:
        response = client.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})
        return client, response


def with_document(data: bytes, change) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {info.filename: archive.read(info) for info in archive.infolist()}
    doc = json.loads(files['recipeasy.json'])
    change(doc)
    files['recipeasy.json'] = json.dumps(doc).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return buffer.getvalue()


# ---- what the import works out again ----


def test_a_patch_this_version_cannot_read_is_kept_as_stored_and_needs_review(client, tmp_path):
    lib = build_library(client)
    newer = [{'op': 'paint_it', 'colour': 'gold'}]

    def from_the_future(doc):
        doc['variants'][0] |= {'format_version': 9, 'operations': newer, 'status': 'ok'}

    data = with_document(export_of(client), from_the_future)
    target, response = import_into(tmp_path / 'target', data)
    assert response.status_code == 201, response.text
    conn = sqlite3.connect(tmp_path / 'target' / db.DATABASE_FILENAME)
    try:
        row = conn.execute(
            'SELECT format_version, operations, status FROM variant WHERE id = ?', (lib['hazelnut']['id'],)
        ).fetchone()
    finally:
        conn.close()
    # Kept for a newer Recipeasy to read; its status is worked out, not read from the file.
    assert (row[0], json.loads(row[1]), row[2]) == (9, newer, 'needs_review')


def test_a_variant_status_in_the_file_is_not_trusted(client, tmp_path):
    lib = build_library(client)

    def claim_review(doc):
        doc['variants'][0]['status'] = 'needs_review'

    with TestClient(create_app(data_dir=tmp_path / 'target')) as target:
        data = with_document(export_of(client), claim_review)
        response = target.post('/api/export/import', files={'file': ('e.zip', data, 'application/zip')})
        assert response.status_code == 201, response.text
        variant = target.get(f'/api/recipes/{lib["cream"]["id"]}/variants/{lib["hazelnut"]["id"]}').json()
    assert variant['status'] == 'ok'


def test_the_seed_catch_up_runs_for_an_export_from_before_its_migration(client, tmp_path, monkeypatch):
    build_library(client)
    data = export_of(client)
    # The export's schema is the current one; a seed step at it is already in the export, later ones are not.
    now = db.load_migrations()[-1].version
    ran: list[int] = []

    def seed(version):
        def run(conn):
            ran.append(version)
            conn.execute('INSERT INTO setting (key, value) VALUES (?, ?)', (f'seeded_by_{version}', 'yes'))

        return run

    steps = tuple((version, seed(version)) for version in (now, now + 1, now + 2))
    monkeypatch.setattr(library_import, 'SEED_CATCH_UP', steps)
    _, response = import_into(tmp_path / 'target', data)
    assert response.status_code == 201, response.text
    assert ran == [now + 1, now + 2]
    conn = sqlite3.connect(tmp_path / 'target' / db.DATABASE_FILENAME)
    try:
        rows = conn.execute("SELECT key FROM setting WHERE key LIKE 'seeded_by_%' ORDER BY key").fetchall()
        assert rows == sorted([(f'seeded_by_{now + 1}',), (f'seeded_by_{now + 2}',)])
    finally:
        conn.close()


# ---- export failures and the exports folder ----


def test_a_missing_photo_fails_the_export_naming_it(client, tmp_path):
    lib = build_library(client)
    conn = sqlite3.connect(tmp_path / 'source' / db.DATABASE_FILENAME)
    try:
        stored = conn.execute('SELECT photo FROM recipe WHERE id = ?', (lib['layer']['id'],)).fetchone()[0]
    finally:
        conn.close()
    (tmp_path / 'source' / stored).unlink()
    response = client.get('/api/export')
    assert response.status_code == 500
    assert response.json() == {
        'detail': 'A photo is missing from the data folder, and an export without it could not be imported:\n'
        '- "Layer cake": the photo\n'
        'Copy it back from a backup, upload the photo again, or remove it, then export again.'
    }
    assert list((tmp_path / 'source' / 'exports').iterdir()) == []  # no partial export left behind


def test_the_sweep_deletes_only_old_exports_and_temp_files(tmp_path):
    folder = tmp_path / 'exports'
    folder.mkdir()
    old = time.time() - export.SWEEP_GRACE_S - 60
    names = {
        'stale': 'recipeasy-export-2026-01-01-' + 'a' * 32 + '.zip',
        'fresh': 'recipeasy-export-2026-01-01-' + 'b' * 32 + '.zip',
        'temp': '.tmp-abc123.part',
        'other': 'notes.txt',
    }
    for key, name in names.items():
        (folder / name).write_bytes(b'x')
        if key != 'fresh':
            os.utime(folder / name, (old, old))
    assert sorted(export.sweep(tmp_path)) == sorted([names['stale'], names['temp']])
    assert sorted(p.name for p in folder.iterdir()) == sorted([names['fresh'], names['other']])


# ---- the command-line tools ----


def test_the_command_line_tools_export_and_restore(client, tmp_path, capsys):
    lib = build_library(client)
    out = tmp_path / 'backups' / 'library.zip'
    assert export_main([str(out), '--data-dir', str(tmp_path / 'source')]) == 0
    assert 'Exported 3 recipes, 1 variants and 2 photos' in capsys.readouterr().out

    fresh = tmp_path / 'fresh'  # not there yet: a fresh install
    assert import_main([str(out), '--data-dir', str(fresh)]) == 0
    # The 221 a fresh install's catalogue holds (#233), and the library's own 2; its 2 tags and the 53 + 37 starter tags
    # (#272, #497).
    assert 'Imported 3 recipes, 1 variants, 223 ingredients, 92 tags and 2 photos' in capsys.readouterr().out
    with TestClient(create_app(data_dir=fresh)) as restored:
        assert restored.get(f'/api/recipes/{lib["layer"]["id"]}').json()['title'] == 'Layer cake'

    # Again into the same library, now holding recipes: refused, and it says why.
    assert import_main([str(out), '--data-dir', str(fresh)]) == 1
    assert 'the library already holds 3 recipe(s)' in capsys.readouterr().err


def test_the_import_tool_refuses_a_data_dir_a_server_holds(client, tmp_path, monkeypatch, capsys):
    # #368: from a shell beside a running server it would fill the library under it; the in-app import is the way.
    monkeypatch.setattr(instance_lock, 'WAIT_S', 0)
    build_library(client)
    out = tmp_path / 'library.zip'
    assert export_main([str(out), '--data-dir', str(tmp_path / 'source')]) == 0
    fresh = tmp_path / 'fresh'

    with instance_lock.hold(fresh):  # as a running server does
        code = import_main([str(out), '--data-dir', str(fresh)])

    assert code == 1
    assert f'Recipeasy is running on {fresh.resolve()}' in capsys.readouterr().err
    assert not (fresh / 'recipeasy.db').exists()


def test_the_command_line_tools_refuse_clearly(tmp_path, capsys):
    assert export_main([str(tmp_path / 'out.zip'), '--data-dir', str(tmp_path / 'nothing')]) == 1
    assert 'no Recipeasy database' in capsys.readouterr().err
    assert not (tmp_path / 'nothing').exists()
    (tmp_path / 'junk.zip').write_bytes(b'not a zip')
    assert import_main([str(tmp_path / 'junk.zip'), '--data-dir', str(tmp_path / 'fresh')]) == 1
    assert 'the export is invalid: the file is not a zip archive' in capsys.readouterr().err


# ---- an exported photo's check ----


def test_an_exported_photo_is_kept_byte_for_byte():
    data = png('olive')
    checked = photos.check(data)
    assert (checked.data, checked.extension, checked.media_type) == (data, 'png', 'image/png')
    jpeg = encode(Image.new('RGB', (8, 8), 'red'), 'JPEG')
    assert photos.check(jpeg).extension == 'jpg'


def test_an_exported_photo_is_checked_as_an_upload_is():
    with pytest.raises(photos.UnsupportedImageError):
        photos.check(b'%PDF-1.7 invented')
    with pytest.raises(photos.UnsupportedImageError):
        photos.check(b'\x89PNG\r\n\x1a\n' + b'\0' * 20)  # a PNG signature and no image
    with pytest.raises(photos.ImageTooLargeError):
        photos.check(png('olive'), max_bytes=10)
    # 8000 x 6000 = 48 MP, past PNG's 40 MP limit: refused from the header alone, never decoded.
    with pytest.raises(photos.ImageTooLargeError):
        photos.check(encode(Image.new('1', (8000, 6000)), 'PNG'))


def test_an_export_clears_abandoned_exports_first(client, tmp_path):
    folder = tmp_path / 'source' / 'exports'
    folder.mkdir(parents=True)
    stale = folder / ('recipeasy-export-2026-01-01-' + 'c' * 32 + '.zip')
    stale.write_bytes(b'x')
    old = time.time() - export.SWEEP_GRACE_S - 60
    os.utime(stale, (old, old))
    assert client.get('/api/export').status_code == 200
    assert list(folder.iterdir()) == []  # the stale one swept, the new one deleted once sent
