"""The server's messages that Settings and the banner show are plain words (#389, #477).

Settings keeps setting names, commands and docs paths in its "Details for whoever runs the server" fold. These
messages reach the page's main text ("Not usable now: …", "Last error", the banner), so none may name one; the version
for whoever runs the server is each error's `for_server`, for the log and the terminal.
"""

import shutil
from pathlib import Path

import pytest

from recipeasy import backup, offsite
from recipeasy.backup import BackupError
from recipeasy.offsite import CommandResult, Offsite, OffsiteError
from recipeasy.providers import anthropic
from recipeasy.services import readers

SERVER_WORDS = ('RECIPEASY_', '`', 'docs/', '.env', 'ant auth', 'ollama pull')


def assert_plain(message: str) -> None:
    """No setting, command or docs path in a message the page shows."""
    assert [word for word in SERVER_WORDS if word in message] == [], message


class Restic:
    """restic answering every command with one complaint."""

    def __init__(self, stderr: str):
        self.stderr = stderr

    def __call__(self, args, *, env, timeout):
        return CommandResult(1, '', self.stderr)


def offsite_failures(tmp_path: Path, monkeypatch) -> list[OffsiteError]:
    """Every off-site failure Offsite.upload says in its own words, each made the way it happens."""
    password = tmp_path / 'password.txt'
    password.write_text('invented', encoding='utf-8')
    checkout = tmp_path / 'checkout'
    checkout.mkdir()
    (checkout / 'password.txt').write_text('invented', encoding='utf-8')
    snapshot = tmp_path / 'snapshot'
    snapshot.mkdir()
    cases = [
        Offsite('rclone:gdrive:recipeasy', None),  # half set up
        Offsite('rclone:gdrive:recipeasy', Path('relative.txt')),
        Offsite('rclone:gdrive:recipeasy', checkout / 'password.txt'),
        Offsite('rclone:gdrive:recipeasy', tmp_path / 'missing.txt'),
        Offsite('rclone:gdrive:recipeasy', password, runner=Restic('Fatal: unable to open config file\n')),
        Offsite('rclone:gdrive:recipeasy', password, runner=Restic('Fatal: wrong password or no key found\n')),
        Offsite('rclone:gdrive:recipeasy', password, runner=Restic('rclone: executable file not found\n')),
    ]
    monkeypatch.setattr(offsite, 'REPO_ROOT', checkout.resolve())
    failures = []
    for remote in cases:
        with pytest.raises(OffsiteError) as raised:
            remote.upload(snapshot, check=False)
        failures.append(raised.value)
    monkeypatch.setattr(shutil, 'which', lambda name: None)
    with pytest.raises(OffsiteError) as raised:
        offsite.run_restic(['version'], env={}, timeout=10)
    failures.append(raised.value)
    return failures


def test_every_off_site_failure_is_plain_and_names_its_setting_for_the_server(tmp_path, monkeypatch):
    failures = offsite_failures(tmp_path, monkeypatch)
    assert len(failures) == 8
    for failure in failures:
        assert_plain(str(failure))
    for_server = ' '.join(failure.for_server for failure in failures)
    for word in ('RECIPEASY_OFFSITE_REPO', 'RECIPEASY_OFFSITE_PASSWORD_FILE', '`restic init`', 'docs/backup.md'):
        assert word in for_server


def test_a_backup_folder_on_the_data_drive_is_refused_plainly(tmp_path):
    data_dir, backup_dir = tmp_path / 'data', tmp_path / 'backups'
    data_dir.mkdir()
    backup_dir.mkdir()
    with pytest.raises(BackupError) as raised:
        backup._check_target(data_dir, backup_dir, allow_same_device=False)
    assert_plain(str(raised.value))
    assert 'RECIPEASY_BACKUP_ALLOW_SAME_DEVICE=1' in raised.value.for_server


def test_claude_s_credential_messages_are_plain_with_the_steps_for_the_server():
    for plain, for_server in (
        (anthropic.NO_CREDENTIALS, anthropic.NO_CREDENTIALS_FOR_SERVER),
        (anthropic.REFUSED_CREDENTIALS, anthropic.REFUSED_CREDENTIALS_FOR_SERVER),
    ):
        assert_plain(plain)
        assert 'ant auth login' in for_server and 'RECIPEASY_ANTHROPIC_API_KEY' in for_server


@pytest.mark.parametrize(
    ('installed', 'field'),
    [
        (['gemma'], 'picture_problem'),  # the text model only
        (['invented'], 'problem'),  # neither
    ],
)
def test_a_model_missing_on_this_pc_is_said_plainly(installed, field):
    reader = readers.local_problems(image='llava', text='gemma', installed={name: None for name in installed})
    assert getattr(reader, field) is not None
    assert_plain(getattr(reader, field))


def test_one_model_for_both_missing_on_this_pc_is_said_plainly():
    reader = readers.local_problems(image='llava', text='llava', installed={'invented': None})
    assert reader.problem == (
        'The model llava is not on this PC: choose another in Settings, or whoever runs the server can install it'
    )
