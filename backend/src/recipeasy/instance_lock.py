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

import logging
import os
import time
from collections.abc import Iterator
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


def lock_path(data_dir: Path | str) -> Path:
    """The lock file of `data_dir`: `<data dir>.lock`, beside it (the dir resolved, so any name for it agrees)."""
    resolved = Path(data_dir).resolve()
    # A whole drive has no name to put beside it (a restore refuses one anyway).
    return resolved.parent / f'{resolved.name or ".recipeasy"}.lock'


@contextmanager
def hold(data_dir: Path | str) -> Iterator[None]:
    """Hold `data_dir`'s lock for the block, waiting up to WAIT_S for another holder to let go; DataDirInUse if it
    does not. A lock file that cannot be opened at all is logged and the block runs unguarded, as before the lock."""
    resolved = Path(data_dir).resolve()
    path = lock_path(resolved)
    try:
        descriptor = _open(path)
    except OSError as exc:
        # The data dir's parent may not be the server's to write to (a root-owned mount point): refusing to start
        # there would stop a library that ran fine before the lock.
        log.warning(
            'The lock file %s cannot be opened (%s): %s is not guarded against a second Recipeasy or a restore.',
            path,
            exc,
            resolved,
        )
        descriptor = None
    if descriptor is None:
        yield
        return
    try:
        _take(descriptor, resolved)
        try:
            yield
        finally:
            locks.unlock_file(descriptor)
    finally:
        os.close(descriptor)


def _open(path: Path) -> int:
    """The lock file, made if need be. One made by another user (a restore run as an administrator) may be ours to
    read only, which locks just as well."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        return os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    except PermissionError:
        return os.open(path, os.O_RDONLY)


def _take(descriptor: int, data_dir: Path) -> None:
    deadline = time.monotonic() + WAIT_S
    while True:
        try:
            locks.lock_file(descriptor)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise DataDirInUse(data_dir) from None
            time.sleep(_POLL_S)
