"""The off-site copy with restic (#48), run against a fake restic that records its commands.

CI has neither restic nor a cloud drive, so `Offsite` runs restic behind a command interface and these tests
pass a fake: it checks the commands, their order, their environment, failure handling and the status. Nothing
here contacts any network. The last test runs the real restic against a local repository in a temp dir, and
is skipped unless restic is on PATH.
"""

import json
import logging
import os
import re
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy import backup, offsite
from recipeasy.backup import BackupService
from recipeasy.main import create_app
from recipeasy.offsite import CommandResult, Offsite, OffsiteError

NOW = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)
REPO = 'rclone:gdrive:recipeasy'
PASSWORD = 'invented-test-password-7f3a'
FORGET = [
    'forget',
    '--tag',
    'recipeasy',
    '--group-by',
    'tags',
    '--keep-daily',
    '7',
    '--keep-weekly',
    '4',
    '--keep-monthly',
    '12',
    '--prune',
]


class Clock:
    def __init__(self, now: datetime = NOW):
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += timedelta(**delta)


class FakeRestic:
    """Answers each restic command by its name; records the arguments and environment of every call."""

    def __init__(self, **failures: str):
        self.failures = failures  # command name -> stderr of a failure
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, args, *, env, timeout):
        self.calls.append((list(args), dict(env)))
        stderr = self.failures.get(args[0])
        return CommandResult(1, '', stderr) if stderr is not None else CommandResult(0, 'ok\n', '')

    @property
    def commands(self) -> list[list[str]]:
        return [args for args, _ in self.calls]


@pytest.fixture
def data_dir(tmp_path):
    path = tmp_path / 'data'
    create_app(data_dir=path)  # a migrated, empty database
    return path


@pytest.fixture
def backup_dir(tmp_path):
    path = tmp_path / 'backups'
    path.mkdir()
    return path


@pytest.fixture
def password_file(tmp_path):
    path = tmp_path / 'secrets' / 'restic-password.txt'
    path.parent.mkdir()
    path.write_text(PASSWORD + '\n', encoding='utf-8')
    return path


def service(data_dir, backup_dir, remote, clock=None) -> BackupService:
    return BackupService(data_dir, backup_dir, allow_same_device=True, clock=clock or Clock(), offsite=remote)


def remote_for(password_file, restic, *, repo=REPO, environ=None) -> Offsite:
    return Offsite(repo, password_file, runner=restic, environ=lambda: dict(environ or {'PATH': '/usr/bin'}))


# ---- the commands ----


def test_after_a_local_backup_the_snapshot_is_uploaded_pruned_and_checked(data_dir, backup_dir, password_file):
    restic = FakeRestic()
    backups = service(data_dir, backup_dir, remote_for(password_file, restic))

    assert backups.run() is True

    snapshot = backup_dir / '2026-12-18T030000Z'
    assert restic.commands == [
        ['backup', '--tag', 'recipeasy', str(snapshot)],
        FORGET,
        ['check'],  # never checked before
    ]
    status = backups.status()
    assert status['state'] == 'ok'
    assert status['offsite'] == {
        'state': 'ok',
        'last_attempt_at': '2026-12-18T03:00:00Z',
        'last_success_at': '2026-12-18T03:00:00Z',
        'failing_since': None,
        'last_error': None,
        'last_check_at': '2026-12-18T03:00:00Z',
        'last_snapshot': '2026-12-18T030000Z',
    }


def test_restic_gets_the_repository_and_password_file_by_environment_only(data_dir, backup_dir, password_file):
    restic = FakeRestic()
    environ = {'PATH': '/usr/bin', 'RESTIC_PASSWORD': 'not-this-one', 'RESTIC_PASSWORD_COMMAND': 'echo no'}
    assert service(data_dir, backup_dir, remote_for(password_file, restic, environ=environ)).run() is True

    for args, env in restic.calls:
        assert env['RESTIC_REPOSITORY'] == REPO
        assert env['RESTIC_PASSWORD_FILE'] == str(password_file)
        assert 'RESTIC_PASSWORD' not in env and 'RESTIC_PASSWORD_COMMAND' not in env
        assert env['PATH'] == '/usr/bin'  # the rest of the environment passes through, so rclone is found
        assert REPO not in args and str(password_file) not in args


def test_the_password_never_reaches_a_command_a_log_or_the_status(data_dir, backup_dir, password_file, caplog):
    caplog.set_level(logging.DEBUG)
    restic = FakeRestic(backup='Fatal: wrong password or no key found\n')
    assert service(data_dir, backup_dir, remote_for(password_file, restic)).run() is True

    assert all(PASSWORD not in ' '.join(args) and PASSWORD not in env.values() for args, env in restic.calls)
    assert PASSWORD not in caplog.text
    assert PASSWORD not in (data_dir / 'backup-status.json').read_text(encoding='utf-8')


def test_the_check_runs_weekly(data_dir, backup_dir, password_file):
    restic = FakeRestic()
    clock = Clock()
    backups = service(data_dir, backup_dir, remote_for(password_file, restic), clock)
    assert backups.run() is True
    restic.calls.clear()

    for _ in range(6):  # the next six nights: no check
        clock.advance(days=1)
        assert backups.run() is True
    assert ['check'] not in restic.commands
    assert len(restic.commands) == 12

    clock.advance(days=1)  # 7 days after the last check
    assert backups.run() is True
    assert restic.commands[-1] == ['check']
    assert backups.status()['offsite']['last_check_at'] == '2026-12-25T03:00:00Z'


# ---- failures ----


def test_a_failed_upload_still_counts_the_local_backup_and_shows_the_off_site_failure(
    data_dir, backup_dir, password_file
):
    restic = FakeRestic(backup='Fatal: wrong password or no key found\n')
    backups = service(data_dir, backup_dir, remote_for(password_file, restic))

    assert backups.run() is True  # the local snapshot is fine

    assert restic.commands == [['backup', '--tag', 'recipeasy', str(backup_dir / '2026-12-18T030000Z')]]
    status = backups.status()
    assert (status['state'], status['last_error']) == ('ok', None)
    assert status['offsite']['state'] == 'failing'
    assert status['offsite']['last_error'] == (
        'The off-site upload failed: restic could not open the repository with the password in the password file.'
    )
    assert status['offsite']['failing_since'] == '2026-12-18T03:00:00Z'
    assert status['offsite']['last_success_at'] is None
    assert status['offsite']['last_check_at'] is None


def test_a_failed_clean_up_is_a_failure_and_skips_the_check(data_dir, backup_dir, password_file):
    restic = FakeRestic(forget='Fatal: unable to create lock in backend: repository is already locked\n')
    backups = service(data_dir, backup_dir, remote_for(password_file, restic))
    assert backups.run() is True
    assert [args[0] for args in restic.commands] == ['backup', 'forget']
    assert backups.status()['offsite']['last_error'] == (
        'The off-site clean-up of old copies failed: '
        'Fatal: unable to create lock in backend: repository is already locked'
    )


def test_old_off_site_copies_are_not_pruned_while_a_photo_is_missing(data_dir, backup_dir, password_file):
    # A copy that lacks the photo would push out, day by day, the ones that still hold it.
    restic, clock = FakeRestic(), Clock()
    backups = service(data_dir, backup_dir, remote_for(password_file, restic), clock)
    client = TestClient(create_app(data_dir=data_dir))
    recipe = client.post('/api/recipes', json={'title': 'Invented flapjacks'}).json()
    photo = encode(Image.new('RGB', (64, 48), 'red'), 'JPEG')
    url = f'/api/recipes/{recipe["id"]}/photo'
    assert client.put(url, files={'file': ('a.jpg', photo, 'image/jpeg')}).status_code == 200
    (stored,) = (data_dir / 'photos').iterdir()
    kept = stored.read_bytes()
    stored.unlink()

    assert backups.run() is True
    assert [args[0] for args in restic.commands] == ['backup', 'check']
    status = backups.status()
    assert status['offsite']['state'] == 'ok'
    assert status['warning'].endswith(' Until then, old off-site copies are not cleaned up.')

    stored.write_bytes(kept)
    clock.advance(days=1)
    assert backups.run() is True
    assert [args[0] for args in restic.commands] == ['backup', 'check', 'backup', 'forget']


def test_an_off_site_success_clears_the_failure(data_dir, backup_dir, password_file):
    restic = FakeRestic(backup='Fatal: something\n')
    clock = Clock()
    backups = service(data_dir, backup_dir, remote_for(password_file, restic), clock)
    assert backups.run() is True
    restic.failures.clear()
    clock.advance(days=1)
    assert backups.run() is True
    offsite_status = backups.status()['offsite']
    assert (offsite_status['state'], offsite_status['last_error'], offsite_status['failing_since']) == (
        'ok',
        None,
        None,
    )
    assert offsite_status['last_success_at'] == '2026-12-19T03:00:00Z'


def test_a_missing_password_file_fails_without_running_restic(data_dir, backup_dir, tmp_path, caplog):
    restic = FakeRestic()
    missing = tmp_path / 'nowhere' / 'password.txt'
    backups = service(data_dir, backup_dir, remote_for(missing, restic))
    assert backups.run() is True
    assert restic.calls == []
    # Plain words for Settings and the banner; the setting's name in the log only.
    assert backups.status()['offsite']['last_error'] == "The off-site password file isn't there."
    assert "The off-site password file set in RECIPEASY_OFFSITE_PASSWORD_FILE isn't there." in caplog.text


def test_a_relative_password_file_is_refused(data_dir, backup_dir, caplog):
    restic = FakeRestic()
    backups = service(data_dir, backup_dir, remote_for(Path('restic-password.txt'), restic))
    assert backups.run() is True
    assert restic.calls == []
    assert backups.status()['offsite']['last_error'] == (
        'The off-site password file must be set as an absolute path, outside the Recipeasy code folder.'
    )
    assert 'RECIPEASY_OFFSITE_PASSWORD_FILE must be an absolute path' in caplog.text


def test_a_password_file_inside_the_code_folder_is_refused(data_dir, backup_dir, tmp_path, monkeypatch):
    repo = tmp_path / 'checkout'
    repo.mkdir()
    (repo / 'password.txt').write_text('x', encoding='utf-8')
    monkeypatch.setattr(offsite, 'REPO_ROOT', repo.resolve())
    restic = FakeRestic()
    backups = service(data_dir, backup_dir, remote_for(repo / 'password.txt', restic))
    assert backups.run() is True
    assert restic.calls == []
    assert backups.status()['offsite']['last_error'] == (
        'The off-site password file is inside the Recipeasy code folder. Keep it elsewhere, and a copy in a '
        'password manager.'
    )


def test_only_one_of_the_two_settings_is_a_failure(data_dir, backup_dir, caplog):
    restic = FakeRestic()
    backups = service(data_dir, backup_dir, Offsite(REPO, None, runner=restic))
    assert backups.run() is True
    assert restic.calls == []
    assert backups.status()['offsite']['last_error'] == (
        'The off-site copy is half set up: it needs both a repository and a password file.'
    )
    assert 'The off-site copy needs both RECIPEASY_OFFSITE_REPO and RECIPEASY_OFFSITE_PASSWORD_FILE.' in caplog.text


def test_a_failed_local_backup_uploads_nothing(tmp_path, data_dir, password_file):
    restic = FakeRestic()
    backups = service(data_dir, tmp_path / 'unplugged', remote_for(password_file, restic))
    assert backups.run() is False
    assert restic.calls == []
    assert backups.status()['offsite']['last_attempt_at'] is None


def test_without_the_settings_the_off_site_step_is_off(data_dir, backup_dir):
    backups = service(data_dir, backup_dir, None)
    assert backups.run() is True
    assert backups.status()['offsite'] is None


def test_an_upload_not_made_in_48_hours_is_stale(data_dir, backup_dir, password_file):
    clock = Clock()
    backups = service(data_dir, backup_dir, remote_for(password_file, FakeRestic()), clock)
    assert backups.run() is True
    clock.advance(hours=49)
    assert backups.status()['offsite']['state'] == 'stale'


def test_an_off_site_copy_never_made_is_stale(data_dir, backup_dir, password_file):
    backups = service(data_dir, backup_dir, remote_for(password_file, FakeRestic()))
    assert backups.status()['offsite']['state'] == 'stale'


@pytest.mark.parametrize(
    ('stderr', 'reason'),
    [
        (
            'Fatal: unable to open config file: Stat: file does not exist\nIs there a repository at the following '
            'location?\nrclone:gdrive:recipeasy\n',
            "there's no restic repository there yet; whoever runs the server creates it once.",
        ),
        (
            'Fatal: wrong password or no key found\n',
            'restic could not open the repository with the password in the password file.',
        ),
        ('\n\nsome line\nFatal: the last line\n\n', 'Fatal: the last line'),
        ('', 'restic gave no reason'),
        ('x' * 1000, 'x' * 300),
    ],
)
def test_restic_complaints_read_as_one_line_for_the_cook(stderr, reason):
    assert offsite._reason(stderr) == reason


def test_without_restic_installed_the_reason_says_so(monkeypatch):
    monkeypatch.setattr(shutil, 'which', lambda name: None)
    with pytest.raises(OffsiteError) as raised:
        offsite.run_restic(['version'], env={}, timeout=10)
    assert str(raised.value) == "restic isn't installed on the server (not found on PATH)."
    assert raised.value.for_server == "restic isn't installed (not found on PATH). See docs/backup.md."


def test_a_missing_repository_is_said_plainly_and_with_the_command_in_the_log(
    data_dir, backup_dir, password_file, caplog
):
    restic = FakeRestic(backup='Fatal: unable to open config file\nIs there a repository at the following')
    backups = service(data_dir, backup_dir, remote_for(password_file, restic))
    assert backups.run() is True
    assert backups.status()['offsite']['last_error'] == (
        "The off-site upload failed: there's no restic repository there yet; whoever runs the server creates it once."
    )
    assert 'create it once with `restic init` (see docs/backup.md)' in caplog.text


def test_a_failed_weekly_check_still_records_the_upload(data_dir, backup_dir, password_file):
    restic = FakeRestic(check='Fatal: repository contains errors\n')
    backups = service(data_dir, backup_dir, remote_for(password_file, restic))
    assert backups.run() is True
    remote = backups.status()['offsite']
    assert remote['state'] == 'failing'
    assert remote['last_error'] == 'The off-site weekly check failed: Fatal: repository contains errors'
    # The snapshot did reach the repository: the next status must not read as if nothing was uploaded.
    assert (remote['last_success_at'], remote['last_snapshot']) == ('2026-12-18T03:00:00Z', '2026-12-18T030000Z')
    assert remote['last_check_at'] is None  # so the check runs again the next night


def test_the_repository_and_password_file_never_reach_the_status_or_the_log(
    data_dir, backup_dir, password_file, caplog
):
    caplog.set_level(logging.DEBUG)
    repo = 'rest:https://cook:hunter2@backup.example/recipeasy'
    restic = FakeRestic(backup=f'Fatal: unable to open repository at {repo}: reading {password_file} failed\n')
    assert service(data_dir, backup_dir, remote_for(password_file, restic, repo=repo)).run() is True
    error = json.loads((data_dir / 'backup-status.json').read_text(encoding='utf-8'))['offsite']['last_error']
    assert error == (
        'The off-site upload failed: Fatal: unable to open repository at <the off-site repository>: '
        'reading <the password file> failed'
    )
    for text in (error, caplog.text):
        assert 'hunter2' not in text and str(password_file) not in text


def test_restic_never_waits_for_a_keyboard(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(command, 0, '', '')

    monkeypatch.setattr(shutil, 'which', lambda name: '/usr/bin/restic')
    monkeypatch.setattr(subprocess, 'run', fake_run)
    offsite.run_restic(['version'], env={}, timeout=10)
    assert seen['stdin'] is subprocess.DEVNULL


def test_the_command_line_backup_uploads_too(tmp_path, monkeypatch, data_dir, backup_dir, password_file):
    restic = FakeRestic()
    monkeypatch.setattr(offsite, 'run_restic', restic)
    monkeypatch.setenv('RECIPEASY_OFFSITE_REPO', REPO)
    monkeypatch.setenv('RECIPEASY_OFFSITE_PASSWORD_FILE', str(password_file))
    monkeypatch.setenv('RECIPEASY_BACKUP_ALLOW_SAME_DEVICE', '1')
    assert backup.backup_main(['--data-dir', str(data_dir), '--backup-dir', str(backup_dir)]) == 0
    assert [args[0] for args in restic.commands] == ['backup', 'forget', 'check']


# ---- in the app ----


def test_the_app_reads_the_off_site_settings_from_the_environment(tmp_path, monkeypatch, password_file):
    monkeypatch.setenv('RECIPEASY_BACKUP_DIR', str(tmp_path / 'backups'))
    monkeypatch.setenv('RECIPEASY_OFFSITE_REPO', REPO)
    monkeypatch.setenv('RECIPEASY_OFFSITE_PASSWORD_FILE', str(password_file))
    app = create_app(data_dir=tmp_path / 'data', schedule_backups=False)
    remote = app.state.backup.offsite
    assert (remote.repo, remote.password_file) == (REPO, password_file)
    body = TestClient(app).get('/api/backup/status').json()
    assert body['offsite']['state'] == 'stale'
    assert set(body['offsite']) == {
        'state',
        'last_attempt_at',
        'last_success_at',
        'failing_since',
        'last_error',
        'last_check_at',
        'last_snapshot',
    }  # never the repository or the password file


def test_tests_never_see_a_developers_off_site_settings(tmp_path):
    app = create_app(data_dir=tmp_path / 'data')
    assert app.state.backup.offsite is None
    assert TestClient(app).get('/api/backup/status').json()['offsite'] is None


# ---- the real restic, against a local repository ----


@pytest.mark.skipif(shutil.which('restic') is None, reason='restic is not installed')
def test_a_real_restic_upload_restores_into_a_working_data_dir(data_dir, backup_dir, password_file, tmp_path):
    repository = tmp_path / 'restic-repo'  # a local path: nothing leaves this machine
    env = dict(os.environ) | {'RESTIC_REPOSITORY': str(repository), 'RESTIC_PASSWORD_FILE': str(password_file)}
    subprocess.run([shutil.which('restic'), 'init'], env=env, check=True, capture_output=True)
    backups = service(data_dir, backup_dir, Offsite(str(repository), password_file))

    assert backups.run() is True
    assert backups.status()['offsite']['state'] == 'ok', backups.status()['offsite']

    # Only the snapshot's own folder, not the full path above it: restored on Windows, a folder of that path such as
    # C:\Users comes back with its permissions, which forbid setting its timestamp, and restic then exits with an
    # error. pytest's temp dir is under C:\Users unless TMP says otherwise, so the test failed run alone there (#490).
    listed = subprocess.run(
        [shutil.which('restic'), 'snapshots', 'latest', '--json'], env=env, check=True, capture_output=True, text=True
    )
    [snapshot] = json.loads(listed.stdout)
    [uploaded] = snapshot['paths']
    assert Path(uploaded).parent == backup_dir
    # restic names a Windows path C:\a\b as /C/a/b.
    folder = re.sub(r'^([A-Za-z]):', r'/\1', uploaded).replace('\\', '/')
    target = tmp_path / 'from-restic'
    subprocess.run(
        [shutil.which('restic'), 'restore', f'latest:{folder}', '--target', str(target)],
        env=env,
        check=True,
        capture_output=True,
    )
    manifest = target / 'MANIFEST.json'
    result = backup.restore(target, tmp_path / 'restored')
    assert result.counts == json.loads(manifest.read_text(encoding='utf-8'))['counts']
