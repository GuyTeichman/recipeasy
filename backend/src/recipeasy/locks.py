"""The lock that keeps photo and original files in step with a backup's copy of the database (#48).

A backup copies the database, then copies every file that copy refers to. A delete committed in between would
remove a file the copy still refers to, and the snapshot would be incomplete. So a backup holds `files_lock`
(through `hold`) from its database copy to its last file, and every delete of a photo or original file goes
through `remove_file`: while the lock is free it deletes at once; while a backup holds it, the delete is queued
and done the moment the backup lets go, so a delete request never waits on a backup.

The lock is per process: the app's own backups (the nightly one and "Back up now") are covered; `recipeasy-backup`
run by hand beside a running server is not, and fails the run naming the file if that rare race happens, rather
than keeping a bad snapshot.
"""

import logging
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

files_lock = threading.Lock()
_pending: list[Path] = []
_pending_guard = threading.Lock()

log = logging.getLogger(__name__)


@contextmanager
def hold() -> Iterator[None]:
    """Hold the files lock for the block (waiting for it if need be), then do the deletes queued meanwhile."""
    files_lock.acquire()
    try:
        yield
    finally:
        files_lock.release()
        _drain()


def remove_file(path: Path) -> None:
    """Delete a file now, or, while a backup holds the lock, as soon as it lets go. A missing file is fine.

    Raises OSError only for a delete done at once; a queued one that fails is logged.
    """
    with _pending_guard:
        _pending.append(Path(path))
    # Whoever holds the lock drains the queue after letting go, and checks again after it, so a path queued
    # while the lock is held is always deleted: by this call, or by the holder.
    _drain(raise_errors=True)


def _drain(*, raise_errors: bool = False) -> None:
    while True:
        with _pending_guard:
            if not _pending:
                return
        if not files_lock.acquire(blocking=False):
            return  # the holder drains when it lets go
        try:
            with _pending_guard:
                paths = list(_pending)
                _pending.clear()
            failed: OSError | None = None
            for path in paths:
                try:
                    path.unlink(missing_ok=True)
                except OSError as exc:
                    log.warning('could not delete %s', path, exc_info=True)
                    failed = exc
        finally:
            files_lock.release()
        if failed is not None and raise_errors:
            raise failed


class LockHeldError(Exception):
    """Another process (or another holder in this one) holds the lock file."""


@contextmanager
def exclusive_file(path: Path) -> Iterator[None]:
    """Hold an OS lock on the file at `path` for the block, across processes; LockHeldError at once if it is held.

    The OS lets go if the process dies, so a crash never leaves it held.
    """
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            lock_file(descriptor)
        except OSError as exc:
            raise LockHeldError(str(path)) from exc
        try:
            yield
        finally:
            unlock_file(descriptor)
    finally:
        os.close(descriptor)


if os.name == 'nt':
    import msvcrt

    def lock_file(descriptor: int) -> None:
        """Lock the file's first byte, failing at once if it is held."""
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)

    def unlock_file(descriptor: int) -> None:
        """Let go of the lock taken by `lock_file`."""
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def lock_file(descriptor: int) -> None:
        """Lock the whole file, failing at once if it is held."""
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def unlock_file(descriptor: int) -> None:
        """Let go of the lock taken by `lock_file`."""
        fcntl.flock(descriptor, fcntl.LOCK_UN)
