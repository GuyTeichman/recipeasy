"""Stands in for Task Scheduler and systemd in test_update.py: `fake_service.py <action> <name>`.

What a service is, is files in the folder FAKE_SERVICE_DIR: `off` exists while it is disabled, `pid` holds its server's
process, `calls` lists what the update script asked for, and `notes` the stand-in's own remarks, kept out of what the
script says. FAKE_SERVICE_FAIL names actions that fail: "start" every time, "start:1" the first time only. It knows only
the test's own service, and has no way to reach a real one.
"""

import ctypes
import os
import signal
import subprocess
import sys
from pathlib import Path

STATE = Path(os.environ['FAKE_SERVICE_DIR'])
REPO = Path(os.environ['FAKE_SERVICE_REPO'])
WINDOWS = sys.platform == 'win32'


def fails(action: str) -> bool:
    """Whether this call of `action` is one the test wants to fail."""
    calls = (STATE / 'calls').read_text().split()
    for wanted in os.environ.get('FAKE_SERVICE_FAIL', '').split():
        name, _, first = wanted.partition(':')
        if name == action and (not first or calls.count(action) <= int(first)):
            return True
    return False


def began(process: int) -> str:
    """When an open Windows process was started, which tells it from a later one with the same number."""
    times = [ctypes.c_uint64() for _ in range(4)]
    if not ctypes.WinDLL('kernel32').GetProcessTimes(ctypes.c_void_p(process), *(ctypes.byref(time) for time in times)):
        raise ctypes.WinError()
    return str(times[0].value)


def note(message: str) -> None:
    """Keep a remark of the stand-in's own in its folder, for a failed test to show: never in what the update script
    says, which the tests read (a real Stop-ScheduledTask says nothing)."""
    with (STATE / 'notes').open('a', encoding='utf-8') as notes:
        notes.write(f'fake service: {message}\n')


def end_on_windows(pid: str, start: str) -> None:
    """End the server and its children, if it still runs: one that failed is gone, and its number soon another's."""
    kernel = ctypes.WinDLL('kernel32')
    kernel.OpenProcess.restype = ctypes.c_void_p
    process = kernel.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return
    try:  # while it is open, its number is not given away
        if began(process) == start:
            done = subprocess.run(
                ['taskkill', '/F', '/T', '/PID', pid], capture_output=True, text=True, errors='replace'
            )
            # Any failure is noted, never printed: taskkill also fails on a child that ended as the tree was walked
            # ("There is no running instance of the task", #490), and what it says must not land in the script's
            # output, which the tests read. A server left running shows in the test itself (its port still answers).
            if done.returncode:
                note(f'taskkill says {done.stdout}{done.stderr}')
        else:
            note(f'{pid} is another program now')
    finally:
        kernel.CloseHandle(ctypes.c_void_p(process))


def start() -> None:
    """Start the installed version's server, as the task and the unit do: one at a time."""
    if WINDOWS and (STATE / 'off').exists():
        sys.exit('fake service: the task is disabled')  # as Start-ScheduledTask; systemd starts a disabled unit
    if (STATE / 'pid').exists():
        return
    python = REPO / 'backend' / '.venv' / ('Scripts/python.exe' if WINDOWS else 'bin/python')
    # On Windows a console of its own that has no window, as the task's is out of sight: not DETACHED_PROCESS, under
    # which the venv's python.exe, a launcher, starts the real one with no console to share, so Windows makes it one,
    # and where Windows Terminal is the default terminal that is a window that stays open after a killed server (#490).
    detached = (
        {'creationflags': subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
        if WINDOWS
        else {'start_new_session': True}
    )
    server = subprocess.Popen(
        [python, '-m', 'recipeasy'],
        cwd=REPO,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **detached,
    )
    (STATE / 'pid').write_text(f'{server.pid} {began(int(server._handle))}' if WINDOWS else str(server.pid))


def stop() -> None:
    """End the server and what it started (on Windows the venv's python.exe is a launcher of the real one)."""
    pid = STATE / 'pid'
    if not pid.exists():
        return
    if WINDOWS:
        end_on_windows(*pid.read_text().split())
    else:
        try:
            os.killpg(int(pid.read_text()), signal.SIGKILL)
        except ProcessLookupError:
            pass
    pid.unlink()


def main() -> None:
    """Do one action, or fail as the test asked."""
    words = [word for word in sys.argv[1:] if not word.startswith('--')]
    action, name = words
    if name != os.environ['FAKE_SERVICE_NAME']:
        sys.exit(f'fake service: {name} is not the service of this test')
    if action == 'is-enabled':
        sys.exit((STATE / 'off').exists())
    if action == 'is-active':
        sys.exit(not (STATE / 'pid').exists())
    now = '--now' in sys.argv  # with `disable`, stops it too
    with (STATE / 'calls').open('a') as calls:
        calls.write(f'{action}\n')
    if fails(action) or (now and action == 'disable' and fails('stop')):
        sys.exit(f'fake service: {action} fails, as this test wants')
    if action == 'enable':
        (STATE / 'off').unlink(missing_ok=True)
    elif action == 'disable':
        (STATE / 'off').touch()
    if action == 'start' or (action == 'enable' and now):
        start()
    elif action == 'stop' or (action == 'disable' and now):
        stop()


if __name__ == '__main__':
    main()
