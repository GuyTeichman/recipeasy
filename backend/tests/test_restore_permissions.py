"""Who may open a restored data dir (#357): the server must, and nobody who could not open the one it replaces.

On Windows the server's task runs without administrator rights, while a restore is often run with them, so a folder only
its maker and administrators can open is one the server cannot read. The access lists are read with `icacls`, not with
the code under test. Expected values come from folders the test makes itself. CI runs this file on Windows too.
"""

import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from recipeasy import backup, db

NOW = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)
WINDOWS = sys.platform == 'win32'


def access(path: Path) -> list[str]:
    """Who may do what with `path`: its access list on Windows, its mode elsewhere."""
    if not WINDOWS:
        return [oct(path.stat().st_mode & 0o7777)]
    said = subprocess.run(['icacls', path.name], cwd=path.parent, capture_output=True, check=True).stdout
    # One entry a line, the first after the name, then a summary in the system's language.
    # "(I)", for an inherited entry, is left out: Windows notes it only for some, and it says nothing about who may.
    entries = said.decode('oem').removeprefix(path.name).replace('(I)', '').splitlines()
    return sorted(line.strip() for line in entries if ':(' in line)


def narrow(path: Path) -> None:
    """Leave `path` to the current user alone, as a careful owner would."""
    if WINDOWS:
        me = f'{os.environ["USERDOMAIN"]}\\{os.environ["USERNAME"]}'
        command = ['icacls', path, '/inheritance:r', '/grant', f'{me}:(OI)(CI)F']
        subprocess.run(command, capture_output=True, check=True)
    else:
        path.chmod(0o700)


@pytest.fixture
def home(tmp_path):
    """A folder with nothing private about it: pytest's own is for one user, and on Linux says so in its mode."""
    home = tmp_path / 'a home'
    home.mkdir()
    if WINDOWS:
        users = '*S-1-5-32-545'
        subprocess.run(['icacls', home, '/grant', f'{users}:(OI)(CI)RX'], capture_output=True, check=True)
    else:
        home.chmod(0o755)
    return home


@pytest.fixture
def snapshot(home):
    """A backup of an empty library with one photo in it, made the ordinary way."""
    source = home / 'source'
    db.open_database(source).close()
    (source / 'photos').mkdir()
    (home / 'backups').mkdir()
    service = backup.BackupService(source, home / 'backups', allow_same_device=True, clock=lambda: NOW)
    assert service.run()
    return home / 'backups' / '2026-12-18T030000Z'


def made_normally(folder: Path) -> tuple[list[str], list[str]]:
    """The access of a folder and a file in it that were made in the ordinary way."""
    folder.mkdir(exist_ok=True)
    (folder / 'file').write_text('')
    found = access(folder), access(folder / 'file')
    (folder / 'file').unlink()
    return found


def test_a_restored_folder_is_as_open_as_one_made_there(home, snapshot):
    folder, file = made_normally(home / 'ordinary')
    backup.restore(snapshot, home / 'restored', now=lambda: NOW)
    assert access(home / 'restored') == folder
    assert access(home / 'restored' / 'recipeasy.db') == file
    assert sorted(path.name for path in home.iterdir() if path.name.startswith('.')) == []


def test_an_empty_folder_that_was_there_keeps_its_access_and_passes_it_on(home, snapshot):
    (home / 'restored').mkdir()
    narrow(home / 'restored')
    folder, file = made_normally(home / 'restored')
    backup.restore(snapshot, home / 'restored', now=lambda: NOW)
    assert access(home / 'restored') == folder
    assert access(home / 'restored' / 'recipeasy.db') == file


@pytest.mark.parametrize('private', [False, True])
def test_a_folder_that_replaces_another_is_open_to_the_same_people(home, snapshot, private):
    data = home / 'data dir'
    data.mkdir()
    if private:
        narrow(data)
    folder, file = made_normally(data)
    (data / 'old').write_text('old')
    moved = backup.restore(snapshot, data, replace=True, now=lambda: NOW).moved_aside
    assert access(data) == folder
    assert access(data / 'recipeasy.db') == file
    assert access(moved) == folder


def link(path: Path, target: Path) -> None:
    """A junction, which needs no administrator, or elsewhere a symbolic link."""
    if WINDOWS:
        subprocess.run(['cmd', '/c', 'mklink', '/J', path, target], capture_output=True, check=True)
    else:
        path.symlink_to(target)


@pytest.mark.parametrize('state', ['full', 'empty', 'gone'])
def test_a_data_dir_that_is_a_link_is_restored_where_it_leads(home, snapshot, state):
    (home / 'other drive').mkdir()
    target = home / 'other drive' / 'private'
    target.mkdir()
    link(home / 'data', target)
    narrow(target)
    folder, file = made_normally(target)
    if state == 'full':
        (target / 'old').write_text('old')
    if state == 'gone':
        target.rmdir()
        folder, file = made_normally(home / 'other drive' / 'ordinary')
        (home / 'other drive' / 'ordinary').rmdir()
    moved = backup.restore(snapshot, home / 'data', replace=True, now=lambda: NOW).moved_aside
    assert (home / 'data').resolve() == target
    assert access(target) == folder  # not the link's own, which lets others in
    assert access(target / 'recipeasy.db') == file
    if state == 'full':
        assert moved == home / 'other drive' / 'private.before-restore-2026-12-18T030000Z'
        assert (moved / 'old').read_text() == 'old'
        assert access(moved) == folder
    expected = {'private'} | ({moved.name} if moved else set())
    assert {path.name for path in target.parent.iterdir()} == expected


def test_nobody_else_can_open_it_while_the_restore_runs(home, snapshot, monkeypatch):
    seen = []
    check = backup._check_integrity

    def look(conn, what):
        seen.extend(access(path) for path in home.glob('.restored.restoring-*'))
        check(conn, what)

    monkeypatch.setattr(backup, '_check_integrity', look)
    ordinary, _ = made_normally(home / 'ordinary')
    backup.restore(snapshot, home / 'restored', now=lambda: NOW)
    assert len(seen) == 1
    if WINDOWS:  # the system, administrators and the one who runs it, and nothing from the folder above
        assert len(seen[0]) == 3
        assert seen[0] != ordinary
    else:
        assert seen[0] == ['0o700']
