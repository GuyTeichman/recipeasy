"""One Recipeasy at a time on a data dir (#368): the lock a server, `recipeasy-restore` and `recipeasy-import` take.

The lock is an OS lock on `<data dir>.lock`, beside the data dir. A holder in another process is a real subprocess,
so the OS's own release on a crash is what is checked; a holder in this process is a second open of the same file,
which the OS refuses the same way.
"""

import errno
import subprocess
import sys
import threading
import time

import pytest
import uvicorn

from recipeasy import instance_lock, library_cli, locks, main
from recipeasy.instance_lock import DataDirInUse

HOLDER = """
import sys, time
from recipeasy import instance_lock
with instance_lock.hold(sys.argv[1]):
    print('held', flush=True)
    time.sleep(60)
"""


@pytest.fixture
def no_wait(monkeypatch):
    """No retrying: a held lock is refused at once."""
    monkeypatch.setattr(instance_lock, 'WAIT_S', 0)


def release_after(seconds: float, held) -> threading.Thread:
    """Let go of `held` (an entered `hold`) after `seconds`, from another thread."""

    def later():
        time.sleep(seconds)
        held.__exit__(None, None, None)

    thread = threading.Thread(target=later)
    thread.start()
    return thread


def test_the_lock_file_is_beside_the_data_dir_not_in_it(tmp_path, monkeypatch):
    assert instance_lock.lock_path(tmp_path / 'data') == tmp_path.resolve() / 'data.lock'
    # The same dir named relatively is the same lock.
    monkeypatch.chdir(tmp_path)
    assert instance_lock.lock_path('data') == tmp_path.resolve() / 'data.lock'


def test_holding_it_leaves_the_data_dir_untouched(tmp_path):
    data_dir = tmp_path / 'data'
    data_dir.mkdir()
    with instance_lock.hold(data_dir):
        assert list(data_dir.iterdir()) == []
        assert (tmp_path / 'data.lock').is_file()


def test_a_second_holder_is_refused_naming_the_dir(tmp_path, no_wait):
    with instance_lock.hold(tmp_path / 'data'):
        with pytest.raises(DataDirInUse) as refused:
            with instance_lock.hold(tmp_path / 'data'):
                pytest.fail('held twice')
    assert str((tmp_path / 'data').resolve()) in str(refused.value)
    # Let go, it can be taken again.
    with instance_lock.hold(tmp_path / 'data'):
        pass


def test_another_data_dir_has_a_lock_of_its_own(tmp_path, no_wait):
    with instance_lock.hold(tmp_path / 'one'), instance_lock.hold(tmp_path / 'two'):
        pass


def test_a_holder_that_lets_go_within_the_wait_is_waited_for(tmp_path, monkeypatch):
    monkeypatch.setattr(instance_lock, 'WAIT_S', 5)
    held = instance_lock.hold(tmp_path / 'data')
    held.__enter__()
    thread = release_after(0.3, held)
    started = time.monotonic()
    with instance_lock.hold(tmp_path / 'data'):
        waited = time.monotonic() - started
    thread.join()
    assert 0.25 <= waited < 5


def test_a_holder_still_there_after_the_wait_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(instance_lock, 'WAIT_S', 0.3)
    with instance_lock.hold(tmp_path / 'data'):
        started = time.monotonic()
        with pytest.raises(DataDirInUse):
            with instance_lock.hold(tmp_path / 'data'):
                pass
        assert time.monotonic() - started >= 0.25


def test_the_os_lets_go_when_the_holding_process_dies(tmp_path, monkeypatch, no_wait):
    data_dir = tmp_path / 'data'
    holder = subprocess.Popen(
        [sys.executable, '-c', HOLDER, str(data_dir)], stdout=subprocess.PIPE, text=True, cwd=tmp_path
    )
    try:
        assert holder.stdout.readline().strip() == 'held'
        with pytest.raises(DataDirInUse):
            with instance_lock.hold(data_dir):
                pass
    finally:
        holder.kill()  # a crash: no clean exit, no unlock of its own
        holder.wait(timeout=10)
        holder.stdout.close()
    # Windows lets go of a killed process's lock a moment after it is reaped, so the take waits as the server does.
    monkeypatch.setattr(instance_lock, 'WAIT_S', 5)
    started = time.monotonic()
    with instance_lock.hold(data_dir):
        pass
    assert time.monotonic() - started < 2


def test_a_lock_file_that_cannot_be_written_is_still_a_lock(tmp_path, no_wait):
    # Made by another user (a restore run as an administrator, say): opened for reading, it locks all the same.
    (tmp_path / 'data.lock').write_bytes(b'')
    (tmp_path / 'data.lock').chmod(0o444)
    try:
        with instance_lock.hold(tmp_path / 'data'):
            with pytest.raises(DataDirInUse):
                with instance_lock.hold(tmp_path / 'data'):
                    pass
    finally:
        (tmp_path / 'data.lock').chmod(0o644)


def test_a_lock_file_that_cannot_be_made_is_warned_of_and_not_in_the_way(tmp_path, caplog):
    # A data dir whose parent the server may not write to (a root-owned mount point): the server still starts, as it
    # did before there was a lock, and says the dir is not guarded.
    (tmp_path / 'data.lock').mkdir()
    ran = False
    with instance_lock.hold(tmp_path / 'data'):
        ran = True
    assert ran
    assert 'is not guarded against another Recipeasy on it' in caplog.text
    assert str(tmp_path / 'data.lock') in caplog.text


def test_a_folder_that_is_not_yours_is_named_with_the_way_out(tmp_path, monkeypatch, caplog):
    # #562: the root-owned /mnt/ssd of an older Pi setup. The warning says what to do, not only what is wrong.
    def refused(path):
        raise PermissionError(13, 'Permission denied', str(path))

    monkeypatch.setattr(instance_lock, '_open', refused)
    with instance_lock.hold(tmp_path / 'data'):
        pass
    assert 'is not guarded against another Recipeasy on it' in caplog.text
    assert f'Make {tmp_path.resolve()} yours to write to, and data.lock in it yours to read' in caplog.text


def test_a_filesystem_that_cannot_lock_is_warned_of_not_taken_for_a_running_server(tmp_path, monkeypatch, caplog):
    # A network share without locks (ENOLCK): nobody holds it, so the run goes on, unguarded and saying so, at once.
    def no_locks(descriptor):
        raise OSError(errno.ENOLCK, 'No locks available')

    monkeypatch.setattr(locks, 'lock_file', no_locks)
    monkeypatch.setattr(instance_lock, 'WAIT_S', 5)
    started = time.monotonic()
    with instance_lock.hold(tmp_path / 'data'):
        ran = True
    assert ran
    assert time.monotonic() - started < 1
    assert 'No locks available' in caplog.text
    assert 'is not guarded against another Recipeasy on it' in caplog.text
    assert 'yours to write to' not in caplog.text  # nothing the cook can change about the folder


def test_a_command_line_tool_shows_the_warning_on_stderr(tmp_path, capsys):
    # The tools set up no logging, so a warning logged would be lost; recipeasy-import, here, says it itself.
    (tmp_path / 'fresh.lock').mkdir()
    (tmp_path / 'junk.zip').write_bytes(b'not a zip')
    assert library_cli.import_main([str(tmp_path / 'junk.zip'), '--data-dir', str(tmp_path / 'fresh')]) == 1
    err = capsys.readouterr().err
    assert 'recipeasy-import: The lock file' in err
    assert 'is not guarded against another Recipeasy on it' in err


# ---- the server ----


def test_a_second_server_on_a_held_data_dir_says_so_and_exits_1(tmp_path, monkeypatch, no_wait):
    monkeypatch.setattr(main, '_serve', lambda settings: pytest.fail('served beside another server'))
    with instance_lock.hold(tmp_path / 'data'):
        with pytest.raises(SystemExit) as stopped:
            main.run()
    assert stopped.value.code == 1
    text = (tmp_path / 'data' / 'logs' / 'recipeasy.log').read_text(encoding='utf-8')
    assert f'another Recipeasy is running on {(tmp_path / "data").resolve()}' in text


def test_a_server_started_as_the_old_one_lets_go_waits_for_it(tmp_path, monkeypatch):
    # The update scripts start the new server right after stopping the old one.
    monkeypatch.setattr(instance_lock, 'WAIT_S', 5)
    monkeypatch.setenv('RECIPEASY_REQUIRE_LOGIN', '0')
    served = []
    monkeypatch.setattr(uvicorn, 'run', lambda app, **options: served.append(app))
    held = instance_lock.hold(tmp_path / 'data')
    held.__enter__()
    thread = release_after(0.3, held)
    main.run()
    thread.join()
    assert len(served) == 1


def test_the_server_holds_the_lock_while_it_serves(tmp_path, monkeypatch, no_wait):
    monkeypatch.setenv('RECIPEASY_REQUIRE_LOGIN', '0')
    refused = []

    def serve(app, **options):
        try:
            with instance_lock.hold(tmp_path / 'data'):
                pass
        except DataDirInUse:
            refused.append(True)

    monkeypatch.setattr(uvicorn, 'run', serve)
    main.run()
    assert refused == [True]
    # Stopped, it let go.
    with instance_lock.hold(tmp_path / 'data'):
        pass
