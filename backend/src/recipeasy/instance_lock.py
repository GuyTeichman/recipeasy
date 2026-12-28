"""One Recipeasy at a time on a data dir (#368): the lock the server, `recipeasy-restore` and `recipeasy-import` hold.

Two servers on one data dir would each run their own backups, readings and start-up sweeps over the other's files,
and a restore or an import beside a running server would change the library under it. So each of the three holds an
OS lock on `<data dir>.lock` for as long as it runs, and refuses to go on while another holds it. The OS lets go when
the process ends, a crash included, so a lock file left behind never blocks anything.

The lock file is beside the data dir, never in it: a restore wants an empty dir, and on Windows a folder holding an
open file cannot be moved aside. It stays there once let go (deleting it could let two in at once) and holds nothing.

The other tools (`recipeasy-user`, `-rebuild`, `-ingredients`, ...) take no lock: SQLite's own locking keeps them
safe beside a running server, and `recipeasy-user add` beside it is the first-run step. The in-app import runs in
the server that holds the lock.
"""

import errno
import logging
import os
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from recipeasy import locks

log = logging.getLogger(__name__)

# How long a lock still held is waited for before giving up: the update scripts start the new server right after
# stopping the old one, which may not quite have let go yet.
WAIT_S = 5.0
_POLL_S = 0.1


class DataDirInUse(Exception):
    """Another Recipeasy holds the data dir's lock."""

    def __init__(self, data_dir: Path):
        super().__init__(str(data_dir))
        self.data_dir = data_dir


# What a lock already held fails with: EACCES from msvcrt.locking, EWOULDBLOCK (EAGAIN) from flock. Anything else
# (ENOLCK on a network share, say) means the lock cannot be had there at all, not that someone holds it.
_HELD_ERRNOS = frozenset({errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK})


def lock_path(data_dir: Path | str) -> Path:
    """The lock file of `data_dir`: `<data dir>.lock`, beside it (the dir resolved, so any name for it agrees)."""
    resolved = Path(data_dir).resolve()
    # A whole drive has no name to put beside it (a restore refuses one anyway).
    return resolved.parent / f'{resolved.name or ".recipeasy"}.lock'


@contextmanager
def hold(data_dir: Path | str, *, warn: Callable[[str], None] | None = None) -> Iterator[None]:
    """Hold `data_dir`'s lock for the block, waiting up to WAIT_S for another holder to let go; DataDirInUse if it
    does not. Where the lock cannot be had at all, the block runs unguarded, as before the lock, once `warn` (the
    log's warning when not given) has said so."""
    resolved = Path(data_dir).resolve()
    path = lock_path(resolved)
    try:
        descriptor = _open(path)
    except OSError as exc:
        # The data dir's parent may not be the server's to write to (a root-owned mount point): refusing to start
        # there would stop a library that ran fine before the lock.
        descriptor, problem = None, exc
    if descriptor is not None:
        try:
            failure = _take(descriptor, resolved)
        except BaseException:
            os.close(descriptor)
            raise
        if failure is None:
            try:
                yield
            finally:
                locks.unlock_file(descriptor)
                os.close(descriptor)
            return
        os.close(descriptor)
        problem = failure
    # Where the folder is the cause (#562), say what puts it right; a share without locks has no such way out.
    fix = (
        f' Make {path.parent} yours to write to, and {path.name} in it yours to read if it is there, or keep the data '
        'dir in a folder of its own that you own (docs/deploy.md).'
        if isinstance(problem, PermissionError)
        else ''
    )
    (warn or log.warning)(
        f'The lock file {path} cannot be used ({problem}): {resolved} is not guarded against another Recipeasy on it.'
        + fix
    )
    yield


def _open(path: Path) -> int:
    """The lock file, made if need be. One made by another user (a restore run as an administrator) may be ours to
    read only, which locks just as well."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        return os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    except PermissionError:
        return os.open(path, os.O_RDONLY)


def _take(descriptor: int, data_dir: Path) -> OSError | None:
    """Lock the open lock file, waiting up to WAIT_S; DataDirInUse if still held. The error, returned, when the
    lock cannot be had there at all."""
    deadline = time.monotonic() + WAIT_S
    while True:
        try:
            locks.lock_file(descriptor)
            return None
        except OSError as exc:
            if exc.errno not in _HELD_ERRNOS:
                return exc
            if time.monotonic() >= deadline:
                raise DataDirInUse(data_dir) from None
            time.sleep(_POLL_S)


def to_stderr(prog: str) -> Callable[[str], None]:
    """A `warn` for a command-line tool, which sets up no logging: the line on stderr, after the tool's name."""
    return lambda message: print(f'{prog}: {message}', file=sys.stderr)
