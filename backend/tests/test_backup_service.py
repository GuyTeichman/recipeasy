"""Backup status, staleness, the nightly scheduler, the delete lock and the endpoints (#48).

Times come from an injected clock, so staleness and the nightly cadence are checked at exact hours. Status
files are written by hand where a test needs a past state, as the service itself writes them.
"""

import json
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from recipeasy import backup, imports, locks, photos
from recipeasy.backup import BackupScheduler, BackupService, backup_state
from recipeasy.main import create_app

NOW = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)


def iso(moment: datetime) -> str:
    return moment.strftime('%Y-%m-%dT%H:%M:%SZ')


class Clock:
    def __init__(self, now: datetime = NOW):
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def write_status(data_dir, **fields):
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / 'backup-status.json').write_text(json.dumps(fields), encoding='utf-8')


# ---- state ----


def test_with_no_backup_dir_the_state_is_not_configured():
    assert backup_state({}, configured=False, now=NOW) == 'not_configured'
    assert backup_state({'last_error': 'x'}, configured=False, now=NOW) == 'not_configured'


def test_a_backup_never_made_is_stale():
    assert backup_state({}, configured=True, now=NOW) == 'stale'


def test_a_success_47_hours_ago_is_ok_and_49_hours_ago_is_stale():
    last = {'last_success_at': iso(NOW - timedelta(hours=47)), 'last_error': None}
    assert backup_state(last, configured=True, now=NOW) == 'ok'
    last = {'last_success_at': iso(NOW - timedelta(hours=49)), 'last_error': None}
    assert backup_state(last, configured=True, now=NOW) == 'stale'


def test_a_failed_last_attempt_is_failing_even_after_a_recent_success():
    last = {'last_success_at': iso(NOW - timedelta(hours=1)), 'last_error': 'The backup drive is full.'}
    assert backup_state(last, configured=True, now=NOW) == 'failing'


def test_the_service_reads_stale_49_hours_after_its_last_success(tmp_path):
    data_dir = tmp_path / 'data'
    write_status(data_dir, last_attempt_at=iso(NOW), last_success_at=iso(NOW), last_error=None)
    clock = Clock(NOW + timedelta(hours=49))
    status = BackupService(data_dir, tmp_path / 'b', clock=clock).status()
    assert status['state'] == 'stale'
    assert status['last_success_at'] == iso(NOW)


def test_an_unreadable_status_file_reads_as_never_backed_up(tmp_path):
    data_dir = tmp_path / 'data'
    data_dir.mkdir()
    (data_dir / 'backup-status.json').write_text('{not json', encoding='utf-8')
    status = BackupService(data_dir, tmp_path / 'b', clock=Clock()).status()
    assert status['state'] == 'stale'
    assert status['last_success_at'] is None


# ---- the nightly cadence ----


@pytest.mark.parametrize(
    ('since_success', 'due'),
    [(None, True), (timedelta(hours=23, minutes=59), False), (timedelta(hours=24), True), (timedelta(days=3), True)],
)
def test_a_backup_is_due_once_the_last_success_is_24_hours_old(tmp_path, since_success, due):
    data_dir = tmp_path / 'data'
    success = None if since_success is None else iso(NOW - since_success)
    write_status(data_dir, last_success_at=success, last_error=None)
    assert BackupService(data_dir, tmp_path / 'b', clock=Clock()).due() is due


def test_a_failing_backup_is_retried_at_the_next_check(tmp_path):
    data_dir = tmp_path / 'data'
    write_status(data_dir, last_success_at=iso(NOW - timedelta(hours=30)), last_error='drive missing')
    assert BackupService(data_dir, tmp_path / 'b', clock=Clock()).due() is True


def test_nothing_is_due_without_a_backup_dir(tmp_path):
    assert BackupService(tmp_path / 'data', None, clock=Clock()).due() is False


class FakeService:
    def __init__(self, due: bool):
        self._due = due
        self.runs = 0
        self.ran = threading.Semaphore(0)  # one release per run, for a test to wait on

    def due(self) -> bool:
        return self._due

    def run(self) -> bool:
        self.runs += 1
        self.ran.release()
        return True


def test_a_tick_runs_a_backup_only_when_one_is_due():
    due, not_due = FakeService(True), FakeService(False)
    BackupScheduler(due).tick()
    BackupScheduler(not_due).tick()
    assert (due.runs, not_due.runs) == (1, 0)


def test_the_scheduler_checks_at_start_and_every_interval_and_stops():
    service = FakeService(True)
    scheduler = BackupScheduler(service, interval_s=0.05)
    scheduler.start()
    for _ in range(3):
        assert service.ran.acquire(timeout=30)
    scheduler.stop()
    assert not scheduler.alive  # its thread has ended, so nothing can run after this


def test_a_tick_that_raises_does_not_stop_the_scheduler():
    class Broken(FakeService):
        def run(self):
            super().run()
            raise RuntimeError('unexpected')

    service = Broken(True)
    scheduler = BackupScheduler(service, interval_s=0.05)
    scheduler.start()
    for _ in range(2):
        assert service.ran.acquire(timeout=30)
    scheduler.stop()


# ---- in the app ----


def test_without_a_backup_dir_the_app_schedules_nothing(tmp_path):
    app = create_app(data_dir=tmp_path / 'data')
    assert app.state.backup_scheduler is None
    with TestClient(app) as client:
        status = client.get('/api/backup/status').json()
    assert status['state'] == 'not_configured'
    assert status['target'] is None


def test_back_up_now_without_a_backup_dir_is_409(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path / 'data'))
    response = client.post('/api/backup')
    assert response.status_code == 409
    assert 'RECIPEASY_BACKUP_DIR' in response.json()['detail']


def test_with_a_backup_dir_the_app_backs_up_on_start_and_stops_the_scheduler_on_shutdown(tmp_path, monkeypatch):
    backup_dir = tmp_path / 'backups'
    backup_dir.mkdir()
    monkeypatch.setenv('RECIPEASY_BACKUP_DIR', str(backup_dir))
    monkeypatch.setenv('RECIPEASY_BACKUP_ALLOW_SAME_DEVICE', 'true')
    app = create_app(data_dir=tmp_path / 'data')
    scheduler = app.state.backup_scheduler

    with TestClient(app) as client:
        assert scheduler.alive
        deadline = time.monotonic() + 30
        while client.get('/api/backup/status').json()['state'] != 'ok':
            assert time.monotonic() < deadline, client.get('/api/backup/status').json()
            time.sleep(0.05)

    assert not scheduler.alive
    assert (backup_dir / 'latest.txt').is_file()


def test_the_app_can_be_built_with_its_scheduler_off(tmp_path, monkeypatch):
    monkeypatch.setenv('RECIPEASY_BACKUP_DIR', str(tmp_path / 'backups'))
    app = create_app(data_dir=tmp_path / 'data', schedule_backups=False)
    assert app.state.backup_scheduler is None
    assert app.state.backup.configured


def test_back_up_now_while_a_backup_runs_starts_no_second(tmp_path, monkeypatch):
    backup_dir = tmp_path / 'backups'
    backup_dir.mkdir()
    monkeypatch.setenv('RECIPEASY_BACKUP_DIR', str(backup_dir))
    monkeypatch.setenv('RECIPEASY_BACKUP_ALLOW_SAME_DEVICE', '1')
    app = create_app(data_dir=tmp_path / 'data')
    release = threading.Event()
    runs = []

    def slow_backup(*args, **kwargs):
        runs.append(1)
        release.wait(10)
        raise backup.BackupError('stopped by the test')

    monkeypatch.setattr(backup, 'make_snapshot', slow_backup)
    client = TestClient(app)
    first = client.post('/api/backup')
    second = client.post('/api/backup')
    release.set()
    assert app.state.backup.wait(timeout=10)

    assert (first.status_code, second.status_code) == (202, 202)
    assert first.json()['running'] is True and second.json()['running'] is True
    assert runs == [1]


# ---- deletes wait for a backup's copy, without blocking ----


def test_a_photo_delete_during_a_backup_returns_at_once_and_happens_after_it(tmp_path):
    data_dir = tmp_path / 'data'
    stored = photos.save(data_dir, photos.PreparedPhoto(b'invented', 'jpg', 'image/jpeg'))
    path = data_dir / stored

    with locks.hold():
        deleter = threading.Thread(target=photos.remove, args=(data_dir, stored))
        deleter.start()
        deleter.join(5)
        assert not deleter.is_alive()  # the request is not held up
        assert path.exists()  # but the file stays until the backup's copy is done
    assert not path.exists()


def test_an_original_delete_during_a_backup_happens_after_it(tmp_path):
    data_dir = tmp_path / 'data'
    stored = imports.save(data_dir, imports.prepare_text('invented'))
    path = data_dir / stored

    with locks.hold():
        imports.remove(data_dir, stored)
        assert path.exists()
    assert not path.exists()


def test_a_delete_with_no_backup_running_is_immediate(tmp_path):
    data_dir = tmp_path / 'data'
    stored = photos.save(data_dir, photos.PreparedPhoto(b'invented', 'jpg', 'image/jpeg'))
    photos.remove(data_dir, stored)
    assert not (data_dir / stored).exists()


def test_deletes_queued_from_many_threads_are_all_done(tmp_path):
    data_dir = tmp_path / 'data'
    stored = [photos.save(data_dir, photos.PreparedPhoto(b'x', 'jpg', 'image/jpeg')) for _ in range(20)]
    with locks.hold():
        threads = [threading.Thread(target=photos.remove, args=(data_dir, name)) for name in stored]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
    assert list((data_dir / 'photos').iterdir()) == []


def test_the_sweeps_wait_for_the_files_lock(tmp_path):
    data_dir = tmp_path / 'data'
    (data_dir / 'photos').mkdir(parents=True)
    with locks.hold():
        sweeper = threading.Thread(target=photos.sweep, args=(data_dir, set()))
        sweeper.start()
        sweeper.join(0.2)
        assert sweeper.is_alive()
    sweeper.join(5)
    assert not sweeper.is_alive()


def test_a_backup_holds_the_files_lock_from_the_database_copy_to_the_last_file(tmp_path, monkeypatch):
    data_dir = tmp_path / 'data'
    create_app(data_dir=data_dir)
    photos.save(data_dir, photos.PreparedPhoto(b'invented', 'jpg', 'image/jpeg'))
    backup_dir = tmp_path / 'backups'
    backup_dir.mkdir()
    held = []
    real_database, real_file = backup._snapshot_database, backup._place_file

    def database(*args, **kwargs):
        held.append(('database', locks.files_lock.locked()))
        return real_database(*args, **kwargs)

    def place(*args, **kwargs):
        held.append(('file', locks.files_lock.locked()))
        return real_file(*args, **kwargs)

    monkeypatch.setattr(backup, '_snapshot_database', database)
    monkeypatch.setattr(backup, '_place_file', place)
    assert BackupService(data_dir, backup_dir, allow_same_device=True, clock=Clock()).run() is True
    assert held == [('database', True), ('file', True)]
    assert not locks.files_lock.locked()


# ---- the status file, hand-damaged ----


def test_a_status_field_of_the_wrong_type_reads_as_unknown(tmp_path):
    data_dir = tmp_path / 'data'
    write_status(
        data_dir,
        last_success_at='yesterday',
        files='x',
        bytes=-1,
        snapshots=True,
        last_error=42,
        last_snapshot='2026-12-18T030000Z',
    )
    app = create_app(data_dir=data_dir)
    status = TestClient(app).get('/api/backup/status')
    assert status.status_code == 200
    body = status.json()
    assert (body['last_success_at'], body['files'], body['bytes'], body['snapshots'], body['last_error']) == (
        None,
        None,
        None,
        None,
        None,
    )
    assert body['last_snapshot'] == '2026-12-18T030000Z'
