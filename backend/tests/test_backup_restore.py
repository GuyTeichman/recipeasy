"""Backups and their restore (#48), end to end over a real app with invented data.

The starting state is built through the API: two recipes, one with a variant, a recipe photo and a step photo,
and one import in review with a typed-text original. That is 3 files besides the database. Backups go to a temp
dir with the same-device check turned off (a temp dir is on the same drive as the data). Expected values are
worked out by hand.
"""

import hashlib
import json
import os
import shlex
import shutil
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from helpers import post
from images import encode
from PIL import Image

from recipeasy import backup, db, instance_lock
from recipeasy.backup import BackupError, BackupService
from recipeasy.config import Settings
from recipeasy.main import create_app
from recipeasy.missing_files import MissingFile

NOW = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)
ORIGINAL_TEXT = 'Invented shortbread: 200 g flour, 100 g sugar.'


class Clock:
    """A clock the test moves by hand."""

    def __init__(self, now: datetime = NOW):
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


def jpeg(color: str) -> bytes:
    return encode(Image.new('RGB', (64, 48), color), 'JPEG')


@pytest.fixture
def backup_dir(tmp_path):
    target = tmp_path / 'backups'
    target.mkdir()
    return target


@pytest.fixture
def library(data_dir):
    """The starting state, built through the API; returns what the checks after a restore compare against."""
    with TestClient(create_app(data_dir=data_dir)) as client:
        flour = post(client, '/api/ingredients', {'name': 'Invented flour', 'density_g_per_ml': 0.5})
        shortbread = post(
            client,
            '/api/recipes',
            {
                'title': 'Invented shortbread',
                'lines': [{'ingredient_id': flour['id'], 'quantity': 1, 'unit': 'cup'}],
                'steps': [{'text': 'Rub in the butter.'}],
            },
        )
        post(client, '/api/recipes', {'title': 'Invented flapjacks'})
        variant = post(
            client,
            f'/api/recipes/{shortbread["id"]}/variants',
            {'name': 'Lavender', 'operations': [{'op': 'set_meta', 'total_time_s': 2700}]},
        )
        photo = client.put(
            f'/api/recipes/{shortbread["id"]}/photo', files={'file': ('a.jpg', jpeg('red'), 'image/jpeg')}
        )
        assert photo.status_code == 200, photo.text
        step_url = f'/api/recipes/{shortbread["id"]}/steps/{shortbread["steps"][0]["id"]}/photos'
        step = client.post(step_url, files={'file': ('b.jpg', jpeg('blue'), 'image/jpeg')})
        assert step.status_code == 201, step.text
        step_photo = step.json()['steps'][0]['photos'][0]
        job = post(client, '/api/imports/text', {'text': ORIGINAL_TEXT})
        recipe_photo_bytes = client.get(f'/api/recipes/{shortbread["id"]}/photo').content
        step_photo_url = f'{step_url}/{step_photo["id"]}'
        step_photo_bytes = client.get(step_photo_url).content
    return {
        'recipe_id': shortbread['id'],
        'variant_id': variant['id'],
        'job_id': job['id'],
        'step_photo_url': step_photo_url,
        'recipe_photo_sha': hashlib.sha256(recipe_photo_bytes).hexdigest(),
        'step_photo_sha': hashlib.sha256(step_photo_bytes).hexdigest(),
    }


def service(data_dir, backup_dir, clock=None, **options) -> BackupService:
    return BackupService(data_dir, backup_dir, allow_same_device=True, clock=clock or Clock(), **options)


def snapshot_dirs(backup_dir: Path) -> list[str]:
    return sorted(path.name for path in backup_dir.iterdir() if path.is_dir())


def latest(backup_dir: Path) -> str:
    return (backup_dir / 'latest.txt').read_text(encoding='utf-8').strip()


def photo_files(data_dir: Path) -> list[Path]:
    return sorted((data_dir / 'photos').iterdir())


# ---- backing up ----


def test_a_backup_over_the_api_reads_ok_with_three_files(library, data_dir, backup_dir):
    app = create_app(data_dir=data_dir, settings=Settings(backup_dir=backup_dir, backup_allow_same_device=True))
    client = TestClient(app)

    response = client.post('/api/backup')
    assert response.status_code == 202, response.text
    assert response.json()['running'] is True
    assert app.state.backup.wait(timeout=60)

    status = client.get('/api/backup/status').json()
    assert status['state'] == 'ok'
    assert status['running'] is False
    assert status['files'] == 3  # the recipe photo, the step photo and the typed-text original
    assert status['snapshots'] == 1
    assert status['last_error'] is None
    assert status['failing_since'] is None
    assert status['target'] == str(backup_dir)
    assert status['last_snapshot'] == latest(backup_dir)
    assert status['last_success_at'] == status['last_attempt_at']
    # The database and the three files, as the manifest lists them.
    manifest = json.loads((backup_dir / latest(backup_dir) / 'MANIFEST.json').read_text(encoding='utf-8'))
    assert status['bytes'] == sum(entry['size'] for entry in manifest['files'])


def test_a_snapshot_holds_the_database_the_files_and_a_manifest(library, data_dir, backup_dir):
    assert service(data_dir, backup_dir).run() is True

    name = '2026-12-18T030000Z'
    assert snapshot_dirs(backup_dir) == [name]
    assert latest(backup_dir) == name
    snapshot = backup_dir / name
    manifest = json.loads((snapshot / 'MANIFEST.json').read_text(encoding='utf-8'))
    assert manifest['format'] == 1
    assert manifest['created_at'] == '2026-12-18T03:00:00Z'
    assert manifest['schema_version'] == db.schema_version(db.connect(data_dir / db.DATABASE_FILENAME))
    assert manifest['app_version']
    # 2 recipes; 1 variant; the recipe photo and the step photo; 1 original.
    assert manifest['counts'] == {'recipes': 2, 'variants': 1, 'photos': 2, 'originals': 1}
    paths = [entry['path'] for entry in manifest['files']]
    assert paths[0] == 'recipeasy.db'
    assert sorted(paths[1:]) == sorted(
        [f'photos/{path.name}' for path in photo_files(data_dir)]
        + [f'imports/{path.name}' for path in (data_dir / 'imports').iterdir()]
    )
    for entry in manifest['files']:
        data = (snapshot / entry['path']).read_bytes()
        assert entry['size'] == len(data)
        assert entry['sha256'] == hashlib.sha256(data).hexdigest()
    # A self-contained database file: no -wal or -shm beside it, and it opens cleanly.
    assert sorted(path.name for path in snapshot.iterdir()) == ['MANIFEST.json', 'imports', 'photos', 'recipeasy.db']
    check = sqlite3.connect(snapshot / 'recipeasy.db')
    assert check.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    check.close()
    # Nothing is left behind from the run: no temp or verify dirs.
    assert sorted(path.name for path in backup_dir.iterdir()) == ['.recipeasy-backup.lock', name, 'latest.txt']


def test_temp_files_of_an_upload_in_progress_are_not_backed_up(library, data_dir, backup_dir):
    (data_dir / 'photos' / '.tmp-abc123.part').write_bytes(b'half an upload')
    assert service(data_dir, backup_dir).run() is True
    assert not (backup_dir / latest(backup_dir) / 'photos' / '.tmp-abc123.part').exists()


def test_a_second_backup_with_no_change_hard_links_the_files(library, data_dir, backup_dir):
    clock = Clock()
    backups = service(data_dir, backup_dir, clock)
    assert backups.run() is True
    first = latest(backup_dir)
    clock.advance(days=1)
    assert backups.run() is True
    second = latest(backup_dir)
    assert (first, second) == ('2026-12-18T030000Z', '2026-12-19T030000Z')

    for path in photo_files(data_dir):
        old = backup_dir / first / 'photos' / path.name
        new = backup_dir / second / 'photos' / path.name
        if not os.path.samefile(old, new):
            pytest.skip('this filesystem does not hard-link')  # the copy fallback is tested below
        assert os.stat(new).st_nlink >= 2
    # The database always changes on disk, so it is a copy of its own.
    assert not os.path.samefile(backup_dir / first / 'recipeasy.db', backup_dir / second / 'recipeasy.db')
    # The live files are never linked into a backup, only copied.
    for path in photo_files(data_dir):
        assert os.stat(path).st_nlink == 1


def test_where_hard_links_fail_the_files_are_copied(library, data_dir, backup_dir, monkeypatch):
    clock = Clock()
    backups = service(data_dir, backup_dir, clock)
    assert backups.run() is True

    def no_links(*args, **kwargs):
        raise OSError('hard links not supported')

    monkeypatch.setattr(os, 'link', no_links)
    clock.advance(days=1)
    assert backups.run() is True
    first, second = snapshot_dirs(backup_dir)
    for path in photo_files(data_dir):
        assert not os.path.samefile(
            backup_dir / first / 'photos' / path.name, backup_dir / second / 'photos' / path.name
        )
        assert (backup_dir / second / 'photos' / path.name).read_bytes() == path.read_bytes()


def test_a_corrupt_file_in_the_last_snapshot_is_copied_afresh_not_linked(library, data_dir, backup_dir):
    clock = Clock()
    backups = service(data_dir, backup_dir, clock)
    assert backups.run() is True
    first = latest(backup_dir)
    photo = photo_files(data_dir)[0]
    damaged = backup_dir / first / 'photos' / photo.name
    damaged.write_bytes(b'X' + damaged.read_bytes()[1:])

    clock.advance(days=1)
    assert backups.run() is True
    second = latest(backup_dir)
    assert (backup_dir / second / 'photos' / photo.name).read_bytes() == photo.read_bytes()


def test_the_test_restore_checks_the_files_in_place_copying_only_the_database(
    library, data_dir, backup_dir, monkeypatch
):
    # #358: copying every photo out again to check it doubled the disk use and time of a backup as the library grew.
    copied = []
    real_copy = backup._copy
    monkeypatch.setattr(
        backup, '_copy', lambda source, target: copied.append(Path(target)) or real_copy(source, target)
    )
    assert service(data_dir, backup_dir).run() is True
    verify = backup_dir / '.tmp-2026-12-18T030000Z.verify'
    # The 3 files are copied once, into the snapshot; the check copies the database alone, to open it.
    assert sorted(path.name for path in copied if verify in path.parents) == ['recipeasy.db']
    assert len([path for path in copied if verify not in path.parents]) == 3


@pytest.mark.parametrize(
    ('harm', 'problem'),
    [('damage', 'in the backup is damaged: it does not match the manifest'), ('delete', 'is missing from the backup')],
)
def test_a_photo_harmed_after_it_is_copied_fails_the_test_restore(
    library, data_dir, backup_dir, monkeypatch, harm, problem
):
    # The check reads each file where it lies, against the hash the manifest recorded while copying it.
    photo = photo_files(data_dir)[0]
    real_write = backup._write_json

    def write_then_harm(path, value):
        real_write(path, value)
        if path.name == 'MANIFEST.json':
            copy = path.parent / 'photos' / photo.name
            if harm == 'damage':
                copy.write_bytes(b'X' + copy.read_bytes()[1:])
            else:
                copy.unlink()

    monkeypatch.setattr(backup, '_write_json', write_then_harm)
    backups = service(data_dir, backup_dir)
    assert backups.run() is False
    status = backups.status()
    assert status['state'] == 'failing'
    assert status['last_error'] == f'The test restore of the new backup failed: photos/{photo.name} {problem}.'
    assert sorted(path.name for path in backup_dir.iterdir()) == ['.recipeasy-backup.lock']  # nothing kept


def test_the_snapshot_database_is_read_only_where_a_backup_names_its_files(library, data_dir, backup_dir):
    # _referenced and _name_missing read the copy that the manifest hashes, so they must not be able to write it.
    gone = stored_photo(data_dir, library['recipe_id'])
    assert service(data_dir, backup_dir).run() is True
    copy = backup_dir / latest(backup_dir) / db.DATABASE_FILENAME
    before = hashlib.sha256(copy.read_bytes()).hexdigest()

    assert gone in backup._referenced(copy)
    (named,) = backup._name_missing(copy, [gone])
    assert (named.what, named.id, named.title) == ('the photo of recipe', library['recipe_id'], 'Invented shortbread')
    conn = backup._read_only(copy)
    try:
        with pytest.raises(sqlite3.OperationalError, match='readonly'):
            conn.execute("INSERT INTO setting (key, value) VALUES ('invented', 'x')")
    finally:
        conn.close()
    assert hashlib.sha256(copy.read_bytes()).hexdigest() == before


# ---- restoring ----


def test_a_restore_brings_back_the_recipes_photos_original_and_search(library, data_dir, backup_dir, tmp_path, capsys):
    assert service(data_dir, backup_dir).run() is True
    shutil.rmtree(data_dir)
    restored = tmp_path / 'restored'

    code = backup.restore_main([str(backup_dir / latest(backup_dir)), '--data-dir', str(restored)])

    assert code == 0
    out = capsys.readouterr().out
    assert 'recipes: 2, variants: 1, photos: 2, originals: 1' in out
    with TestClient(create_app(data_dir=restored)) as client:
        view = client.get(f'/api/recipes/{library["recipe_id"]}/view', params={'units': 'metric_weight'}).json()
        assert view['title'] == 'Invented shortbread'
        # 1 US cup = 236.588 ml x 0.5 g/ml = 118.29 g -> 118 g.
        assert [line['text'] for line in view['lines']] == ['118 g']
        photo = client.get(f'/api/recipes/{library["recipe_id"]}/photo')
        assert hashlib.sha256(photo.content).hexdigest() == library['recipe_photo_sha']
        step_photo = client.get(library['step_photo_url'])
        assert hashlib.sha256(step_photo.content).hexdigest() == library['step_photo_sha']
        original = client.get(f'/api/imports/{library["job_id"]}/original')
        assert original.status_code == 200
        assert original.text == ORIGINAL_TEXT
        hits = client.get('/api/search', params={'q': 'invented shortbread'}).json()
        assert [(hit['title'], hit['variant_name']) for hit in hits] == [
            ('Invented shortbread', None),
            ('Invented shortbread', 'Lavender'),
        ]
        assert hits[1]['variant_id'] == library['variant_id']


def test_a_restore_into_a_dir_that_is_not_empty_is_refused(library, data_dir, backup_dir, tmp_path, capsys):
    assert service(data_dir, backup_dir).run() is True
    target = tmp_path / 'occupied'
    target.mkdir()
    (target / 'keep.txt').write_text('mine')

    code = backup.restore_main([str(backup_dir / latest(backup_dir)), '--data-dir', str(target)])

    assert code == 1
    assert 'is not empty' in capsys.readouterr().err
    assert sorted(path.name for path in target.iterdir()) == ['keep.txt']
    assert sorted(path.name for path in tmp_path.iterdir()) == ['backups', 'data', 'occupied', 'occupied.lock']


def test_a_restore_into_a_data_dir_a_server_holds_is_refused(library, data_dir, backup_dir, monkeypatch, capsys):
    # #368: the server would go on with the library changed (or moved aside) under it.
    monkeypatch.setattr(instance_lock, 'WAIT_S', 0)
    assert service(data_dir, backup_dir).run() is True
    before = sorted(path.name for path in data_dir.iterdir())

    with instance_lock.hold(data_dir):  # as a running server does
        code = backup.restore_main([str(backup_dir / latest(backup_dir)), '--data-dir', str(data_dir), '--replace'])

    assert code == 1
    assert f'Recipeasy is running on {data_dir.resolve()}' in capsys.readouterr().err
    assert sorted(path.name for path in data_dir.iterdir()) == before
    assert not list(data_dir.parent.glob('*.before-restore-*'))


def where_the_pi_keeps_it(tmp_path: Path) -> tuple[Path, Path]:
    """The Pi as deploy.md set it up before #562: the cook's data dir, in a mount point that is not theirs."""
    ssd = tmp_path / 'ssd'
    target = ssd / 'recipeasy-data'
    target.mkdir(parents=True)
    return ssd, target


def assert_refused_for_the_folder(code: int, err: str, ssd: Path, target: Path) -> None:
    """Refused before anything changed, naming the folder and what to do about it; no lock warning first."""
    assert code == 1
    assert f'{ssd.resolve()} is not yours to write to' in err
    assert 'Nothing was changed' in err
    assert 'lock file' not in err
    assert list(target.iterdir()) == []
    assert [path.name for path in ssd.iterdir()] == ['recipeasy-data']


@pytest.mark.skipif(os.name == 'nt', reason='a read-only flag does not stop making folders in one on Windows')
@pytest.mark.skipif(os.name != 'nt' and os.geteuid() == 0, reason='root writes in any folder')
def test_a_restore_into_a_folder_that_is_not_yours_is_refused_saying_how_to_fix_it(
    library, data_dir, backup_dir, tmp_path, capsys
):
    # #562: a restore stages its copy beside the data dir, which a root-owned /mnt/ssd does not allow.
    assert service(data_dir, backup_dir).run() is True
    ssd, target = where_the_pi_keeps_it(tmp_path)
    ssd.chmod(0o555)
    try:
        code = backup.restore_main([str(backup_dir / latest(backup_dir)), '--data-dir', str(target), '--replace'])
    finally:
        ssd.chmod(0o755)

    err = capsys.readouterr().err
    assert_refused_for_the_folder(code, err, ssd, target)
    assert f'sudo chown $USER {shlex.quote(str(ssd.resolve()))}' in err


def test_a_folder_that_refuses_the_restores_copy_is_found_before_anything_changes(
    library, data_dir, backup_dir, tmp_path, monkeypatch, capsys
):
    # The same as above on any OS: the folder refuses the staging folder as a root-owned one would.
    assert service(data_dir, backup_dir).run() is True
    ssd, target = where_the_pi_keeps_it(tmp_path)
    real_mkdtemp = backup.tempfile.mkdtemp

    def refusing(*args, dir=None, **kwargs):
        if dir is not None and Path(dir).resolve() == ssd.resolve():
            raise PermissionError(13, 'Permission denied', str(dir))
        return real_mkdtemp(*args, dir=dir, **kwargs)

    monkeypatch.setattr(backup.tempfile, 'mkdtemp', refusing)
    code = backup.restore_main([str(backup_dir / latest(backup_dir)), '--data-dir', str(target), '--replace'])

    assert_refused_for_the_folder(code, capsys.readouterr().err, ssd, target)


def test_a_restore_into_a_folder_not_made_yet_makes_it(library, data_dir, backup_dir, tmp_path):
    # The check looks at the nearest folder there is: one to be made is no reason to refuse.
    assert service(data_dir, backup_dir).run() is True
    target = tmp_path / 'new' / 'deeper' / 'data'

    assert backup.restore_main([str(backup_dir / latest(backup_dir)), '--data-dir', str(target)]) == 0

    assert (target / 'recipeasy.db').is_file()
    assert sorted(path.name for path in (tmp_path / 'new' / 'deeper').iterdir()) == ['data', 'data.lock']


def test_a_restore_into_an_empty_dir_fills_it(library, data_dir, backup_dir, tmp_path):
    assert service(data_dir, backup_dir).run() is True
    target = tmp_path / 'empty'
    target.mkdir()

    assert backup.restore_main([str(backup_dir / latest(backup_dir)), '--data-dir', str(target)]) == 0

    assert (target / 'recipeasy.db').is_file()
    assert len(list((target / 'photos').iterdir())) == 2


def test_a_variant_photo_is_backed_up_counted_and_restored(library, data_dir, backup_dir, tmp_path):
    # #176: a variant's own photo is a file the library refers to, as a recipe's is.
    variant_url = f'/api/recipes/{library["recipe_id"]}/variants/{library["variant_id"]}'
    with TestClient(create_app(data_dir=data_dir)) as client:
        put = client.put(f'{variant_url}/photo', files={'file': ('v.jpg', jpeg('green'), 'image/jpeg')})
        assert put.status_code == 200, put.text
        variant_photo = hashlib.sha256(client.get(put.json()['photo_url']).content).hexdigest()
    assert service(data_dir, backup_dir).run() is True
    snapshot = backup_dir / latest(backup_dir)
    manifest = json.loads((snapshot / 'MANIFEST.json').read_text(encoding='utf-8'))
    # The recipe photo, the step photo and the variant photo.
    assert manifest['counts'] == {'recipes': 2, 'variants': 1, 'photos': 3, 'originals': 1}
    target = tmp_path / 'restored'

    assert backup.restore_main([str(snapshot), '--data-dir', str(target)]) == 0

    with TestClient(create_app(data_dir=target)) as client:
        view = client.get(f'{variant_url}/view').json()
        assert view['photo_is_base'] is False
        assert hashlib.sha256(client.get(view['photo_url']).content).hexdigest() == variant_photo
    assert len(list((target / 'photos').iterdir())) == 3


def test_replace_moves_the_current_data_dir_aside_and_never_deletes_it(library, data_dir, backup_dir, tmp_path):
    assert service(data_dir, backup_dir).run() is True
    snapshot = backup_dir / latest(backup_dir)
    with TestClient(create_app(data_dir=data_dir)) as client:  # a change made after the backup
        post(client, '/api/recipes', {'title': 'Made after the backup'})

    code = backup.restore_main([str(snapshot), '--data-dir', str(data_dir), '--replace'], now=lambda: NOW)

    assert code == 0
    aside = tmp_path / 'data.before-restore-2026-12-18T030000Z'
    assert aside.is_dir()
    kept = sqlite3.connect(aside / 'recipeasy.db')
    assert kept.execute("SELECT count(*) FROM recipe WHERE title = 'Made after the backup'").fetchone()[0] == 1
    kept.close()
    restored = sqlite3.connect(data_dir / 'recipeasy.db')
    assert restored.execute('SELECT count(*) FROM recipe').fetchone()[0] == 2
    restored.close()


def test_a_corrupted_byte_in_a_snapshot_photo_is_refused_naming_the_file(
    library, data_dir, backup_dir, tmp_path, capsys
):
    assert service(data_dir, backup_dir).run() is True
    snapshot = backup_dir / latest(backup_dir)
    photo = next((snapshot / 'photos').iterdir())
    data = bytearray(photo.read_bytes())
    data[100] ^= 0xFF
    photo.write_bytes(bytes(data))
    target = tmp_path / 'restored'

    code = backup.restore_main([str(snapshot), '--data-dir', str(target)])

    assert code == 1
    assert f'photos/{photo.name}' in capsys.readouterr().err
    assert not target.exists()
    # No staging dir left; the lock file beside the target (#368) stays, holding nothing.
    assert sorted(path.name for path in tmp_path.iterdir()) == ['backups', 'data', 'restored.lock']


def test_a_snapshot_from_a_newer_recipeasy_is_refused(library, data_dir, backup_dir, tmp_path):
    assert service(data_dir, backup_dir).run() is True
    snapshot = backup_dir / latest(backup_dir)
    newer = sqlite3.connect(snapshot / 'recipeasy.db')
    newer.execute("INSERT INTO schema_version (version, name, applied_at) VALUES (999, '0999_future', '2030-01-01')")
    newer.commit()
    newer.close()
    rewrite_manifest_entry(snapshot, 'recipeasy.db')

    with pytest.raises(BackupError, match='upgrade Recipeasy'):
        backup.restore(snapshot, tmp_path / 'restored')
    assert not (tmp_path / 'restored').exists()


def test_a_manifest_path_outside_the_snapshot_is_refused(library, data_dir, backup_dir, tmp_path):
    assert service(data_dir, backup_dir).run() is True
    snapshot = backup_dir / latest(backup_dir)
    manifest_path = snapshot / 'MANIFEST.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest['files'].append({'path': 'photos/../../escape.txt', 'size': 1, 'sha256': '0' * 64})
    manifest_path.write_text(json.dumps(manifest), encoding='utf-8')

    with pytest.raises(BackupError, match='escape'):
        backup.restore(snapshot, tmp_path / 'restored')
    assert not (tmp_path / 'restored').exists()


def test_a_dir_with_no_manifest_is_not_a_backup(tmp_path):
    with pytest.raises(BackupError, match='not a Recipeasy backup'):
        backup.restore(tmp_path, tmp_path / 'restored')


def rewrite_manifest_entry(snapshot: Path, relative: str) -> None:
    """Make the manifest match a file the test changed on purpose."""
    manifest_path = snapshot / 'MANIFEST.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    data = (snapshot / relative).read_bytes()
    for entry in manifest['files']:
        if entry['path'] == relative:
            entry['size'] = len(data)
            entry['sha256'] = hashlib.sha256(data).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding='utf-8')


# ---- failures ----


def test_a_missing_backup_dir_fails_readably(library, data_dir, tmp_path):
    missing = tmp_path / 'unplugged'
    backups = service(data_dir, missing)

    assert backups.run() is False

    status = backups.status()
    assert status['state'] == 'failing'
    assert status['last_error'] == (
        f"The backup folder isn't there ({missing} not found). Is the backup drive connected?"
    )
    assert status['failing_since'] == '2026-12-18T03:00:00Z'
    assert status['last_success_at'] is None
    assert not missing.exists()  # never created: on an unplugged drive's mount point that would fill the wrong disk


def stored_photo(data_dir: Path, recipe_id: str) -> str:
    conn = sqlite3.connect(data_dir / db.DATABASE_FILENAME)
    try:
        return conn.execute('SELECT photo FROM recipe WHERE id = ?', (recipe_id,)).fetchone()[0]
    finally:
        conn.close()


def test_a_photo_missing_on_disk_is_reported_and_everything_else_is_backed_up(
    library, data_dir, backup_dir, tmp_path, caplog
):
    clock = Clock()
    backups = service(data_dir, backup_dir, clock)
    assert backups.run() is True
    first = latest(backup_dir)
    first_manifest = (backup_dir / first / 'MANIFEST.json').read_bytes()
    gone = stored_photo(data_dir, library['recipe_id'])
    (data_dir / gone).unlink()

    clock.advance(days=1)
    assert backups.run() is True

    status = backups.status()
    assert status['state'] == 'incomplete'
    assert status['warning'] == (
        f'The backup was made, but without a file that is missing from the data folder: {gone}, the photo of recipe '
        f'"Invented shortbread" ({library["recipe_id"]}). Copy it back from an older backup, or, for a photo, '
        'upload it again or remove it.'
    )
    assert status['warning_summary'] == 'The last backup is missing 1 photo: Invented shortbread.'
    assert status['last_error'] is None and status['failing_since'] is None
    assert status['last_success_at'] == '2026-12-19T03:00:00Z'
    assert status['last_snapshot'] == latest(backup_dir) == '2026-12-19T030000Z'
    assert status['files'] == 2  # the step photo and the typed-text original
    assert backups.due() is False
    # The log says which, by id: a title is the recipe's text.
    assert f'{gone} is missing' in caplog.text and library['recipe_id'] in caplog.text
    assert 'Invented shortbread' not in caplog.text
    # The older backup, which still holds the photo, is untouched.
    assert (backup_dir / first / 'MANIFEST.json').read_bytes() == first_manifest
    assert (backup_dir / first / gone).is_file()

    # It restores: every recipe, the variant, the import and the other photo; the missing one is named.
    target = tmp_path / 'restored'
    result = backup.restore(backup_dir / '2026-12-19T030000Z', target)
    assert result.counts == {'recipes': 2, 'variants': 1, 'photos': 2, 'originals': 1}
    assert result.missing == (gone,)
    with TestClient(create_app(data_dir=target)) as client:
        assert client.get(f'/api/recipes/{library["recipe_id"]}').json()['title'] == 'Invented shortbread'
        assert client.get(f'/api/recipes/{library["recipe_id"]}/variants').json()[0]['id'] == library['variant_id']
        assert client.get(f'/api/recipes/{library["recipe_id"]}/photo').status_code == 404
        step = client.get(library['step_photo_url'])
        assert hashlib.sha256(step.content).hexdigest() == library['step_photo_sha']
        assert client.get(f'/api/imports/{library["job_id"]}').status_code == 200

    # The photo copied back from the older backup: the next one is whole, and the warning goes.
    shutil.copyfile(backup_dir / first / gone, data_dir / gone)
    clock.advance(days=1)
    assert backups.run() is True
    status = backups.status()
    assert (status['state'], status['warning'], status['warning_summary'], status['files']) == ('ok', None, None, 3)


def test_the_newest_backup_holding_a_missing_photo_is_kept_until_it_is_back(library, data_dir, backup_dir):
    # A photo added on Monday 7 December, backed up that night and the next, and lost before Wednesday's backup.
    clock = Clock(datetime(2026, 12, 7, 3, 0, tzinfo=UTC))
    backups = service(data_dir, backup_dir, clock)
    gone = stored_photo(data_dir, library['recipe_id'])
    assert backups.run() is True
    clock.advance(days=1)
    assert backups.run() is True
    (data_dir / gone).unlink()
    for _ in range(35):  # Wednesday 9 December to Tuesday 12 January
        clock.advance(days=1)
        assert backups.run() is True
    assert latest(backup_dir) == '2027-01-12T030000Z'
    assert backups.status()['state'] == 'incomplete'
    # Daily: 6-12 January. Weekly (to Sunday): 12, 10 and 3 January, 27 December. Monthly: 12 January, 31 December.
    usual = {f'2027-01-{day:02}T030000Z' for day in (3, 6, 7, 8, 9, 10, 11, 12)} | {
        '2026-12-27T030000Z',
        '2026-12-31T030000Z',
    }
    assert set(snapshot_dirs(backup_dir)) == usual | {'2026-12-08T030000Z'}
    held = backup_dir / '2026-12-08T030000Z' / gone
    assert hashlib.sha256(held.read_bytes()).hexdigest() == library['recipe_photo_sha']

    # Put back from it, the next backup is whole and the old one goes as any other would.
    shutil.copyfile(held, data_dir / gone)
    clock.advance(days=1)
    assert backups.run() is True
    assert backups.status()['state'] == 'ok'
    assert '2026-12-08T030000Z' not in snapshot_dirs(backup_dir)
    assert (backup_dir / '2027-01-13T030000Z' / gone).is_file()


def test_each_missing_file_keeps_the_newest_backup_that_has_it(tmp_path):
    def snapshot(name: str, *paths: str) -> None:
        (tmp_path / name).mkdir()
        files = [{'path': path, 'size': 1, 'sha256': '0' * 64} for path in ('recipeasy.db', *paths)]
        manifest = {'format': 1, 'app_version': '1', 'schema_version': 1, 'files': files}
        manifest['counts'] = {'recipes': 0, 'variants': 0, 'photos': 0, 'originals': 0}
        (tmp_path / name / 'MANIFEST.json').write_text(json.dumps(manifest), encoding='utf-8')

    # All but the last are far too close together for the usual rules to keep them.
    snapshot('2026-12-01T010000Z', 'photos/a.jpg', 'imports/b.txt')
    snapshot('2026-12-01T020000Z', 'photos/a.jpg', 'imports/b.txt')
    snapshot('2026-12-01T030000Z', 'photos/a.jpg')
    snapshot('2026-12-01T040000Z')
    snapshot('2026-12-01T050000Z')
    missing = ['photos/a.jpg', 'imports/b.txt', 'photos/never-backed-up.jpg']
    assert backup.apply_retention(tmp_path, protect='2026-12-01T050000Z', missing=missing) == 3
    assert snapshot_dirs(tmp_path) == ['2026-12-01T020000Z', '2026-12-01T030000Z', '2026-12-01T050000Z']
    # Nothing missing: only the day's newest is left.
    assert backup.apply_retention(tmp_path, protect='2026-12-01T050000Z') == 1


def test_a_backup_that_cannot_be_read_is_kept_while_a_file_is_not_found(tmp_path):
    for name in ('2026-12-01T010000Z', '2026-12-01T050000Z'):
        (tmp_path / name).mkdir()
        (tmp_path / name / 'MANIFEST.json').write_text('{damaged', encoding='utf-8')
    assert backup.apply_retention(tmp_path, protect='2026-12-01T050000Z', missing=['photos/a.jpg']) == 2


def test_several_missing_files_are_named_and_the_rest_counted(library, data_dir, backup_dir):
    for path in [*photo_files(data_dir), *(data_dir / 'imports').iterdir()]:
        path.unlink()
    assert service(data_dir, backup_dir).run() is True
    warning = service(data_dir, backup_dir).status()['warning']
    assert warning.startswith('The backup was made, but without 3 files that are missing from the data folder: ')
    assert 'the photo of recipe "Invented shortbread"' in warning
    assert 'a step photo of recipe "Invented shortbread"' in warning
    assert f'the original of import {library["job_id"]}' in warning
    # Two photos of one recipe, and an import still in review, which has no title of its own.
    summary = service(data_dir, backup_dir).status()['warning_summary']
    assert summary == 'The last backup is missing 3 files: Invented shortbread.'


def test_the_summary_names_two_recipes_and_counts_the_rest():
    def photo(title: str | None) -> MissingFile:
        return MissingFile('photos/a.jpg', 'the photo of recipe', 'r', title)

    def original(title: str | None) -> MissingFile:
        return MissingFile('imports/a.pdf', 'the original of import', 'j', title)

    assert backup._missing_summary((original('Plum jam'),)) == 'The last backup is missing 1 import original: Plum jam.'
    assert backup._missing_summary((original(None), original(None))) == 'The last backup is missing 2 import originals.'
    four = tuple(photo(title) for title in ('Plum jam', 'Rye rolls', 'Oat bars', 'Pea soup'))
    assert backup._missing_summary(four) == 'The last backup is missing 4 photos: Plum jam, Rye rolls and 2 more.'
    assert backup._missing_summary(()) is None


def test_the_backup_command_warns_of_a_missing_file_and_exits_0(library, data_dir, backup_dir, monkeypatch, capsys):
    # The update scripts stop on a failure: a photo gone long ago must not block every update.
    monkeypatch.setenv('RECIPEASY_BACKUP_ALLOW_SAME_DEVICE', '1')
    gone = stored_photo(data_dir, library['recipe_id'])
    (data_dir / gone).unlink()
    assert backup.backup_main(['--data-dir', str(data_dir), '--backup-dir', str(backup_dir)]) == 0
    assert f'{gone}, the photo of recipe "Invented shortbread"' in capsys.readouterr().err

    target = data_dir.parent / 'restored'
    assert backup.restore_main([str(backup_dir / latest(backup_dir)), '--data-dir', str(target)]) == 0
    assert gone in capsys.readouterr().err


def test_a_file_that_goes_missing_while_it_is_copied_still_fails_the_backup(library, data_dir, backup_dir, monkeypatch):
    # Only a file already missing when the backup began is let through: one the copy lost is a failed backup.
    lost = photo_files(data_dir)[0]
    listed = backup._data_files
    monkeypatch.setattr(backup, '_data_files', lambda d: [p for p in listed(d) if p != f'photos/{lost.name}'])
    assert service(data_dir, backup_dir).run() is False
    status = service(data_dir, backup_dir).status()
    assert status['state'] == 'failing'
    assert f'photos/{lost.name}' in status['last_error']
    assert snapshot_dirs(backup_dir) == []


def test_failing_since_is_the_first_failure_and_a_success_clears_it(library, data_dir, backup_dir, tmp_path):
    clock = Clock()
    missing = tmp_path / 'unplugged'
    backups = service(data_dir, missing, clock)
    assert backups.run() is False
    clock.advance(hours=1)
    assert backups.run() is False
    assert backups.status()['failing_since'] == '2026-12-18T03:00:00Z'
    assert backups.status()['last_attempt_at'] == '2026-12-18T04:00:00Z'

    missing.mkdir()  # the drive is back
    clock.advance(hours=1)
    assert backups.run() is True
    status = backups.status()
    assert (status['state'], status['last_error'], status['failing_since']) == ('ok', None, None)
    assert status['last_success_at'] == '2026-12-18T05:00:00Z'


def test_a_backup_dir_on_the_same_drive_as_the_data_is_refused(library, data_dir, backup_dir, caplog):
    backups = BackupService(data_dir, backup_dir, clock=Clock())

    assert backups.run() is False

    # Plain words for Settings and the banner; the setting that allows it only in the log (and a command's stderr).
    assert backups.status()['last_error'] == (
        f'The backup folder is on the same drive (volume) as the data ({backup_dir}), so a failing drive would '
        'take both. Choose a folder on a second drive.'
    )
    assert 'set RECIPEASY_BACKUP_ALLOW_SAME_DEVICE=1 to allow it' in caplog.text
    assert snapshot_dirs(backup_dir) == []


def test_a_backup_dir_inside_the_data_dir_is_refused_even_when_same_drive_is_allowed(library, data_dir):
    inside = data_dir / 'backups'
    inside.mkdir()
    backups = service(data_dir, inside)

    assert backups.run() is False

    assert 'inside the data folder' in backups.status()['last_error']


def test_leftovers_of_an_interrupted_run_are_removed_by_the_next(library, data_dir, backup_dir):
    leftover = backup_dir / '.tmp-2026-12-17T030000Z'
    (leftover / 'photos').mkdir(parents=True)
    (leftover / 'photos' / 'x.jpg').write_bytes(b'partial')

    assert service(data_dir, backup_dir).run() is True

    assert not leftover.exists()
    assert snapshot_dirs(backup_dir) == ['2026-12-18T030000Z']


def test_two_runs_in_the_same_second_get_distinct_names(library, data_dir, backup_dir):
    backups = service(data_dir, backup_dir)
    assert backups.run() is True
    assert backups.run() is True
    # The second is the newer of the day, so retention keeps it alone.
    assert latest(backup_dir) == '2026-12-18T030000Z-2'
    assert snapshot_dirs(backup_dir) == ['2026-12-18T030000Z-2']


def test_retention_runs_after_each_backup_and_keeps_the_newest(library, data_dir, backup_dir):
    clock = Clock(datetime(2026, 11, 1, 3, tzinfo=UTC))
    backups = service(data_dir, backup_dir, clock)
    for _ in range(40):
        assert backups.run() is True
        clock.advance(days=1)

    # The same hand-listed ten as in test_backup_retention.py.
    assert snapshot_dirs(backup_dir) == [
        '2026-11-22T030000Z',
        '2026-11-29T030000Z',
        '2026-11-30T030000Z',
        '2026-12-04T030000Z',
        '2026-12-05T030000Z',
        '2026-12-06T030000Z',
        '2026-12-07T030000Z',
        '2026-12-08T030000Z',
        '2026-12-09T030000Z',
        '2026-12-10T030000Z',
    ]
    assert latest(backup_dir) == '2026-12-10T030000Z'
    assert backups.status()['snapshots'] == 10


def test_a_backup_after_an_update_keeps_the_one_from_before_it(library, data_dir, backup_dir, monkeypatch):
    clock = Clock(datetime(2026, 12, 10, 9, tzinfo=UTC))
    backups = service(data_dir, backup_dir, clock)
    for version, hour in (('0.4.0', 9), ('0.4.0', 10), ('0.5.0', 11), ('0.5.0', 12)):
        monkeypatch.setattr(backup, '_app_version', lambda version=version: version)
        assert backups.run() is True, hour
        clock.advance(hours=1)

    # The newest by each version: 10:00 is the last before the update, 12:00 the newest of the day.
    assert snapshot_dirs(backup_dir) == ['2026-12-10T100000Z', '2026-12-10T120000Z']
    assert latest(backup_dir) == '2026-12-10T120000Z'
    assert backups.status()['snapshots'] == 2
    manifest = json.loads((backup_dir / '2026-12-10T100000Z' / 'MANIFEST.json').read_text(encoding='utf-8'))
    assert manifest['app_version'] == '0.4.0'


def test_retention_still_works_beside_a_snapshot_with_a_damaged_manifest(library, data_dir, backup_dir):
    clock = Clock(datetime(2026, 12, 10, 9, tzinfo=UTC))
    backups = service(data_dir, backup_dir, clock)
    assert backups.run() is True
    (backup_dir / '2026-12-10T090000Z' / 'MANIFEST.json').write_text('{', encoding='utf-8')
    clock.advance(days=1)
    assert backups.run() is True
    assert snapshot_dirs(backup_dir) == ['2026-12-10T090000Z', '2026-12-11T090000Z']


def test_retention_leaves_folders_it_did_not_make_alone(library, data_dir, backup_dir):
    (backup_dir / 'my-notes').mkdir()
    (backup_dir / '2020-01-01T000000Z').mkdir()  # named like a snapshot, but holds no manifest
    clock = Clock()
    backups = service(data_dir, backup_dir, clock)
    for _ in range(10):
        assert backups.run() is True
        clock.advance(days=1)
    assert 'my-notes' in snapshot_dirs(backup_dir)
    assert '2020-01-01T000000Z' in snapshot_dirs(backup_dir)


def test_a_snapshot_from_an_older_recipeasy_is_upgraded_on_restore(tmp_path):
    # A snapshot whose database stopped at migration 13, before import jobs existed, with a manifest as a
    # backup of that version wrote it.
    older = tmp_path / 'migrations-0001-0013'
    older.mkdir()
    for migration in sorted(db.MIGRATIONS_DIR.glob('*.sql'))[:13]:
        shutil.copy(migration, older / migration.name)
    snapshot = tmp_path / '2026-01-01T030000Z'
    snapshot.mkdir()
    conn = db.connect(snapshot / 'recipeasy.db')
    db.migrate(conn, older)
    conn.execute('PRAGMA journal_mode = DELETE')
    conn.close()
    data = (snapshot / 'recipeasy.db').read_bytes()
    manifest = {
        'format': 1,
        'created_at': '2026-01-01T03:00:00Z',
        'app_version': '0.0.1',
        'schema_version': 13,
        'counts': {'recipes': 0, 'variants': 0, 'photos': 0, 'originals': 0},
        'files': [{'path': 'recipeasy.db', 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}],
    }
    (snapshot / 'MANIFEST.json').write_text(json.dumps(manifest), encoding='utf-8')

    result = backup.restore(snapshot, tmp_path / 'restored')

    assert result.counts == {'recipes': 0, 'variants': 0, 'photos': 0, 'originals': 0}
    restored = db.connect(tmp_path / 'restored' / 'recipeasy.db')
    assert db.schema_version(restored) == len(db.load_migrations())
    # Every migration's checksum is recorded (#371), the 13 the snapshot had run included, from the files as they are.
    checksums = dict(restored.execute('SELECT version, checksum FROM schema_version').fetchall())
    files = {int(path.name[:4]): path.read_bytes().replace(b'\r\n', b'\n') for path in db.MIGRATIONS_DIR.glob('*.sql')}
    assert checksums == {version: hashlib.sha256(text).hexdigest() for version, text in files.items()}
    restored.close()


def test_a_manifest_from_a_newer_recipeasy_is_refused(tmp_path):
    (tmp_path / 'MANIFEST.json').write_text(json.dumps({'format': 2, 'files': []}), encoding='utf-8')
    with pytest.raises(BackupError, match='newer Recipeasy'):
        backup.restore(tmp_path, tmp_path / 'restored')


# ---- recipeasy-backup ----


def test_the_backup_command_backs_up_and_says_where(library, data_dir, backup_dir, monkeypatch, capsys):
    monkeypatch.setenv('RECIPEASY_BACKUP_ALLOW_SAME_DEVICE', '1')

    code = backup.backup_main(['--data-dir', str(data_dir), '--backup-dir', str(backup_dir)])

    assert code == 0
    out = capsys.readouterr().out
    assert str(backup_dir / latest(backup_dir)) in out
    assert '3 photo and original files' in out
    status = json.loads((data_dir / 'backup-status.json').read_text(encoding='utf-8'))
    assert status['last_snapshot'] == latest(backup_dir)
    assert status['last_error'] is None


def test_the_backup_command_fails_with_exit_code_1_and_the_reason(library, data_dir, tmp_path, capsys):
    code = backup.backup_main(['--data-dir', str(data_dir), '--backup-dir', str(tmp_path / 'unplugged')])
    assert code == 1
    assert "The backup folder isn't there" in capsys.readouterr().err


def test_the_backup_command_needs_a_backup_dir(library, data_dir, capsys):
    assert backup.backup_main(['--data-dir', str(data_dir)]) == 2
    assert 'RECIPEASY_BACKUP_DIR' in capsys.readouterr().err


def test_a_data_dir_with_no_database_is_refused(tmp_path, backup_dir):
    empty = tmp_path / 'empty'
    empty.mkdir()
    with pytest.raises(BackupError, match='no Recipeasy database'):
        backup.make_snapshot(empty, backup_dir, now=NOW, allow_same_device=True)


def test_a_backup_dir_on_another_drive_is_accepted_without_the_override(library, data_dir, tmp_path, monkeypatch):
    # The usual Windows setup: the data on C:, the backups on a second hard drive, E:. Each volume has its own
    # serial number, which is what st_dev holds on Windows; the ids here stand in for C: and E:.
    second_drive = tmp_path / 'E' / 'recipeasy-backups'
    second_drive.mkdir(parents=True)
    devices = {data_dir.resolve(): 0xC0C0, second_drive.resolve(): 0xE0E0}
    monkeypatch.setattr(backup, 'device_of', lambda path: devices[Path(path).resolve()])

    backups = BackupService(data_dir, second_drive, clock=Clock())

    assert backups.run() is True
    assert backups.status()['state'] == 'ok'
    assert latest(second_drive) == '2026-12-18T030000Z'


def test_two_folders_with_the_same_device_id_are_the_same_drive(library, data_dir, tmp_path, monkeypatch):
    other_folder = tmp_path / 'C' / 'recipeasy-backups'
    other_folder.mkdir(parents=True)
    monkeypatch.setattr(backup, 'device_of', lambda path: 0xC0C0)

    backups = BackupService(data_dir, other_folder, clock=Clock())

    assert backups.run() is False
    assert backups.status()['last_error'].startswith('The backup folder is on the same drive (volume) as the data')


def test_the_device_of_a_path_is_its_st_dev(tmp_path):
    assert backup.device_of(tmp_path) == os.stat(tmp_path).st_dev


def test_a_second_run_into_the_same_folder_is_refused_while_one_runs(library, data_dir, backup_dir):
    # As if `recipeasy-backup` ran by hand while the server's own backup is in progress.
    with backup._exclusive(backup_dir):
        backups = service(data_dir, backup_dir)
        assert backups.run() is False
    assert backups.status()['last_error'].startswith(f'Another backup into {backup_dir} is running')
    assert snapshot_dirs(backup_dir) == []
    assert backups.run() is True  # free again once the other finishes


def test_a_backup_dir_inside_the_code_folder_is_refused(library, data_dir, monkeypatch, tmp_path):
    repo = tmp_path / 'checkout'
    (repo / 'backups').mkdir(parents=True)
    monkeypatch.setattr(backup, 'REPO_ROOT', repo.resolve())
    backups = service(data_dir, repo / 'backups')
    assert backups.run() is False
    assert 'inside the Recipeasy code folder' in backups.status()['last_error']


@pytest.mark.parametrize('name', ['photos/nul.jpg', 'imports/CON', 'photos/com1.txt', 'photos/a:b'])
def test_a_manifest_naming_a_device_or_a_stream_is_refused(library, data_dir, backup_dir, tmp_path, name):
    assert service(data_dir, backup_dir).run() is True
    snapshot = backup_dir / latest(backup_dir)
    manifest_path = snapshot / 'MANIFEST.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    manifest['files'].append({'path': name, 'size': 1, 'sha256': '0' * 64})
    manifest_path.write_text(json.dumps(manifest), encoding='utf-8')

    with pytest.raises(BackupError, match='not a file a backup holds'):
        backup.restore(snapshot, tmp_path / 'restored')


def test_retention_stops_listing_a_snapshot_it_could_not_fully_delete(library, data_dir, backup_dir, monkeypatch):
    clock = Clock()
    backups = service(data_dir, backup_dir, clock)
    assert backups.run() is True
    old = latest(backup_dir)
    real_remove = backup._remove_tree

    def stuck(path):  # as if a file in the old snapshot were held open on Windows
        return False if path.name == old else real_remove(path)

    monkeypatch.setattr(backup, '_remove_tree', stuck)
    clock.advance(hours=1)  # the same day: retention drops the older of the two

    assert backups.run() is True

    assert (backup_dir / old).is_dir()  # left behind
    assert not (backup_dir / old / 'MANIFEST.json').exists()  # but no longer a snapshot
    assert backup.list_snapshots(backup_dir) == [latest(backup_dir)]
