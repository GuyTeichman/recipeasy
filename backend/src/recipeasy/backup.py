"""Backups (#48): a nightly snapshot of the data dir on a second drive, proven by a test restore.

A **snapshot** is a plain folder, `<backup dir>/<UTC time>/`, holding a consistent copy of the database
(SQLite's online backup, safe under WAL), every file in `photos/` and `imports/`, and `MANIFEST.json` with the
size and sha256 of each file. It restores with a file copy and needs no tool. Photos and originals are
written once and never changed, so a file the last snapshot already holds, unchanged, is hard-linked from it:
each snapshot is complete on its own but costs only its new files. Where a filesystem cannot hard-link (FAT,
exFAT, many network shares) the file is copied instead. The live data is only ever read and copied, never
linked, so nothing in a backup shares a file with the data dir.

One run:
1. Copy the database into `.tmp-<name>/`, switch the copy out of WAL into a single file, check its integrity.
2. Copy or link every file in `photos/` and `imports/`. A file the copy refers to that is already gone is
   reported (`incomplete`), and does not stop the rest from being backed up. Steps 1-2
   hold `locks.files_lock`; a photo or original deleted meanwhile is deleted only once they are done, so no
   file the copy refers to can go before it is copied.
3. Write the manifest, then **test-restore the snapshot** with the checks `recipeasy-restore` makes, and fail
   unless every file matches its hash, the database passes its integrity check, opens with the migration
   runner, and holds the same counts. The files are hashed where they lie in the snapshot (#358): copying
   every photo out again would double the time and disk a backup needs as the library grows. Only the
   database is copied to a temp folder, since opening it may migrate it and the snapshot must stay as made.
4. Rename `.tmp-<name>` to `<name>`, point `latest.txt` at it, apply retention.

The whole run holds a lock file in the backup folder (`.recipeasy-backup.lock`, an OS lock released if the
process dies), so two runs into one folder (the server's and `recipeasy-backup` by hand) never meet.

A failure at any step leaves the earlier snapshots as they were; its temp folders are removed straight away,
or by the next run if the process died. The backup folder itself is never created, so an unplugged drive
cannot turn into a folder on the wrong disk.

Retention keeps the newest snapshot of each of the last 7 days, 4 ISO weeks and 12 months that have one (UTC),
as restic's `forget` counts them, and the newest snapshot made by each of the last 3 app versions and at each
of the last 3 schema versions (#282): the last one before an update is the only way back from it, as the older
version cannot open a migrated database, so a later backup the same day must not replace it. While the newest
snapshot lacks files that are gone from the data dir, the newest snapshot holding each is kept as well, and the
off-site copies are not pruned: otherwise the incomplete ones would push the last good copy out. The newest
snapshot is never deleted. Only folders named and filled as snapshots are ever deleted.

Status lives in `<data dir>/backup-status.json`, a file rather than a table so it can be read when the
database cannot. `BackupService` runs backups and reads the status; `BackupScheduler` checks every hour and
runs one when the last success is 24 h old.
"""

import argparse
import contextlib
import errno
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import sqlite3
import sys
import tempfile
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from importlib import metadata
from pathlib import Path
from typing import Any

from recipeasy import cli, db, imports, instance_lock, locks, logs, photos
from recipeasy.config import REPO_ROOT, Settings
from recipeasy.missing_files import MissingFile, name_files, used_by
from recipeasy.offsite import Offsite, OffsiteError, check_due
from recipeasy.permissions import copy_permissions
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories import recipe_photos as photos_repo
from recipeasy.repositories import resolved

MANIFEST = 'MANIFEST.json'
MANIFEST_FORMAT = 1
LATEST = 'latest.txt'
LOCK_FILENAME = '.recipeasy-backup.lock'
STATUS_FILENAME = 'backup-status.json'
# A run is due once the last success is this old; the scheduler looks every CHECK_INTERVAL_S.
DUE_AFTER = timedelta(hours=24)
CHECK_INTERVAL_S = 60 * 60
# The status turns stale when the last success is older than this: two nights missed.
STALE_AFTER = timedelta(hours=48)
KEEP_DAILY, KEEP_WEEKLY, KEEP_MONTHLY = 7, 4, 12
KEEP_VERSIONS = 3
_UNKNOWN_VERSION = 'unknown'
# How long shutting down waits for a backup in progress before leaving it to die with the process; main.STOP_WAITS_S
# lines it up with the other waits of a stop, under the service's TimeoutStopSec.
STOP_TIMEOUT_S = 60

_FILE_DIRS = (photos.PHOTOS_DIR, imports.IMPORTS_DIR)
_TIME_FORMAT = '%Y-%m-%dT%H%M%SZ'
_SNAPSHOT_NAME = re.compile(r'(\d{4}-\d{2}-\d{2}T\d{6}Z)(?:-(\d+))?')
# What a run leaves behind if the process dies mid-way: its work folder and its verify folder.
_LEFTOVER = re.compile(r'\.tmp-\d{4}-\d{2}-\d{2}T\d{6}Z(?:-\d+)?(?:\.verify)?')
# A file name a snapshot may hold under photos/ or imports/: no separators, nothing Windows refuses.
_PLAIN_NAME = re.compile(r'[^/\\:*?"<>|\x00-\x1f]+')
_SHA256 = re.compile(r'[0-9a-f]{64}')
# Names Windows opens as a device, not a file, with any extension: a manifest naming one is refused.
_WINDOWS_DEVICE = re.compile(r'(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\..*)?', re.IGNORECASE)
_COUNTS = ('recipes', 'variants', 'photos', 'originals')
_CHUNK = 1024 * 1024
# The off-site part of the status file (under `offsite`), and its types.
OFFSITE_FIELDS: dict[str, type] = {
    'last_attempt_at': datetime,
    'last_success_at': datetime,
    'failing_since': datetime,
    'last_error': str,
    'last_check_at': datetime,
    'last_snapshot': str,
}
# The status file's fields and their types; times are ISO strings.
STATUS_FIELDS: dict[str, type] = {
    'last_attempt_at': datetime,
    'last_success_at': datetime,
    'failing_since': datetime,
    'last_snapshot': str,
    'last_error': str,
    'warning': str,
    'warning_summary': str,
    'files': int,
    'bytes': int,
    'snapshots': int,
}

Clock = Callable[[], datetime]

log = logging.getLogger(__name__)


class BackupError(Exception):
    """A backup or restore refused or failed; the message is written for the cook, not as a traceback.

    `for_server` is the same with the exact setting, for whoever runs the server: logged, never in the status.
    """

    def __init__(self, message: str, *, for_server: str | None = None):
        super().__init__(message)
        self.for_server = for_server or message


@dataclass(frozen=True)
class MadeBy:
    """The app version that made a snapshot and its database's schema version, each None if not known."""

    app_version: str | None
    schema_version: int | None


@dataclass(frozen=True)
class SnapshotResult:
    """A verified snapshot: its name, how many photo and original files it holds, its bytes, snapshots kept, and
    the files the library uses that were already gone, so it lacks them too."""

    name: str
    files: int
    bytes: int
    snapshots: int
    missing: tuple[MissingFile, ...] = ()


@dataclass(frozen=True)
class RestoreResult:
    """What a restore brought back, where the data dir it replaced was moved (None if there was none), and the files
    the library uses that were already gone when it was backed up."""

    counts: dict[str, int]
    moved_aside: Path | None
    missing: tuple[str, ...] = ()


def utc_now() -> datetime:
    """The current time in UTC."""
    return datetime.now(UTC)


def iso(moment: datetime) -> str:
    """A time as the status file and the manifest write it: UTC, to the second, with a Z."""
    return moment.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')


def _typed(value: object, kind: type) -> object:
    """`value` if it is of the field's type (a time: an ISO string), else None."""
    if kind is datetime:
        return value if _parse_iso(value) is not None else None
    if kind is int:
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
    return value if isinstance(value, kind) else None


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


# ---- names and retention ----


def snapshot_name(moment: datetime) -> str:
    """The folder name of a snapshot taken at `moment`: its UTC time, e.g. 2026-12-18T030000Z."""
    return moment.astimezone(UTC).strftime(_TIME_FORMAT)


def _snapshot_key(name: str) -> tuple[datetime, int] | None:
    """When a snapshot was taken, and its same-second suffix, or None if `name` is not a snapshot's."""
    match = _SNAPSHOT_NAME.fullmatch(name)
    if match is None:
        return None
    try:
        moment = datetime.strptime(match.group(1), _TIME_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None
    return moment, int(match.group(2) or 1)


def snapshots_to_keep(names: Iterable[str], made_by: Mapping[str, MadeBy] | None = None) -> set[str]:
    """The snapshots retention keeps: the newest of each of the last 7 days, 4 ISO weeks, 12 months with one.

    Also, from `made_by`, the newest by each of the last 3 app versions and at each of the last 3 schema versions:
    the last backup before an update, and the last an older version can still open however many fixes followed.

    Buckets are counted only where a snapshot exists, as restic's `forget` does, so a month with no backups
    (the drive was away) does not age the older ones out.
    """
    dated = sorted(((key, name) for name in names if (key := _snapshot_key(name))), reverse=True)

    def day(moment: datetime) -> date:
        return moment.date()

    def week(moment: datetime) -> tuple[int, int]:
        return moment.isocalendar()[:2]

    def month(moment: datetime) -> tuple[int, int]:
        return moment.year, moment.month

    kept: set[str] = set()
    for bucket_of, count in ((day, KEEP_DAILY), (week, KEEP_WEEKLY), (month, KEEP_MONTHLY)):
        seen: list[object] = []
        for (moment, _), name in dated:  # newest first: the first of each bucket is its newest
            bucket = bucket_of(moment)
            if bucket in seen:
                continue
            if len(seen) == count:
                break
            seen.append(bucket)
            kept.add(name)
    made = made_by or {}
    for version_of in (lambda by: by.app_version, lambda by: by.schema_version):
        newest: dict[object, str] = {}
        for _, name in dated:
            version = version_of(made[name]) if name in made else None
            if version is not None and len(newest) < KEEP_VERSIONS:
                newest.setdefault(version, name)
        kept.update(newest.values())
    return kept


def _made_by(backup_dir: Path, names: Iterable[str]) -> dict[str, MadeBy]:
    """What made each snapshot, by its manifest; one whose manifest cannot be read is left out."""
    made = {}
    for name in names:
        try:
            manifest = read_manifest(backup_dir / name)
        except BackupError:
            log.warning('backup retention: the manifest of %s cannot be read, so its version is not known', name)
            continue
        app, schema = manifest.get('app_version'), manifest.get('schema_version')
        made[name] = MadeBy(
            app if isinstance(app, str) and app and app != _UNKNOWN_VERSION else None,
            schema if isinstance(schema, int) else None,
        )
    return made


def list_snapshots(backup_dir: Path) -> list[str]:
    """The finished snapshots in a backup folder, oldest first: folders named as one that hold a manifest."""
    try:
        entries = list(Path(backup_dir).iterdir())
    except OSError:
        return []
    keyed = [
        (key, entry.name)
        for entry in entries
        if (key := _snapshot_key(entry.name)) is not None and entry.is_dir() and (entry / MANIFEST).is_file()
    ]
    return [name for _, name in sorted(keyed, key=lambda pair: pair[0])]


def _holders(backup_dir: Path, names: Iterable[str], missing: Iterable[str]) -> set[str]:
    """The newest snapshot that holds each of the `missing` files, by its manifest. One whose manifest cannot be read
    is among them while a file is still being looked for: it may be the only one that has it."""
    wanted, holders = set(missing), set()
    for name in reversed(list(names)):  # oldest first, as list_snapshots gives them
        if not wanted:
            break
        try:
            held = wanted & {entry['path'] for entry in read_manifest(backup_dir / name)['files']}
        except BackupError:
            holders.add(name)
            continue
        if held:
            holders.add(name)
            wanted -= held
    return holders


def apply_retention(backup_dir: Path, *, protect: str, missing: Iterable[str] = ()) -> int:
    """Delete the snapshots retention does not keep (never `protect`, nor the newest that holds a file the data dir
    is `missing`); return how many are left."""
    names = list_snapshots(backup_dir)
    keep = snapshots_to_keep(names, _made_by(Path(backup_dir), names)) | {protect}
    keep |= _holders(Path(backup_dir), names, missing)
    left = len(names)
    for name in names:
        if name in keep:
            continue
        snapshot = Path(backup_dir) / name
        try:
            # First, so a folder that cannot be fully removed (a file held open on Windows) is no longer a snapshot.
            (snapshot / MANIFEST).unlink()
        except OSError:
            log.warning('backup retention: could not remove the manifest of %s; keeping it', name, exc_info=True)
            continue
        if _remove_tree(snapshot):
            left -= 1
            log.info('backup retention: removed snapshot %s', name)
    return left


# ---- making a snapshot ----


def make_snapshot(
    data_dir: Path, backup_dir: Path, *, now: datetime, allow_same_device: bool = False
) -> SnapshotResult:
    """Take, verify and keep one snapshot of `data_dir` in `backup_dir`; BackupError says why one failed."""
    data_dir, backup_dir = Path(data_dir), Path(backup_dir)
    database = data_dir / db.DATABASE_FILENAME
    if not database.is_file():
        raise BackupError(f'There is no Recipeasy database in {data_dir}.')
    _check_target(data_dir, backup_dir, allow_same_device=allow_same_device)
    with _exclusive(backup_dir):
        return _make_snapshot(data_dir, backup_dir, database, now=now)


def _make_snapshot(data_dir: Path, backup_dir: Path, database: Path, *, now: datetime) -> SnapshotResult:
    _remove_leftovers(backup_dir)
    name = _free_name(backup_dir, snapshot_name(now))
    work = backup_dir / f'.tmp-{name}'
    verify = backup_dir / f'.tmp-{name}.verify'
    previous = _previous_files(backup_dir)
    try:
        work.mkdir()
        with locks.hold():
            _snapshot_database(database, work / db.DATABASE_FILENAME)
            referenced = _referenced(work / db.DATABASE_FILENAME)
            missing = sorted(path for path in referenced if not (data_dir / path).is_file())
            entries = []
            for relative in _data_files(data_dir):
                link_from, link_sha = previous.get(relative, (None, None))
                entries.append(_place_file(data_dir / relative, work / relative, relative, link_from, link_sha))
        entries.insert(0, _entry(work / db.DATABASE_FILENAME, db.DATABASE_FILENAME))
        manifest = _manifest(work / db.DATABASE_FILENAME, entries, now)
        _write_json(work / MANIFEST, manifest)
        try:
            absent = check_snapshot(work, verify)
            # Only what was gone before the copy began: a file lost on the way is a failed backup.
            if lost := sorted(set(absent) - set(missing)):
                raise BackupError(f'{lost[0]} is used by a recipe or import but is not in the backup.')
            gone = _name_missing(work / db.DATABASE_FILENAME, missing)
        except BackupError as exc:
            raise BackupError(f'The test restore of the new backup failed: {exc}') from exc
        os.rename(work, backup_dir / name)
    finally:
        _remove_tree(verify)
        _remove_tree(work)
    _write_text_atomic(backup_dir / LATEST, name + '\n')
    snapshots = apply_retention(backup_dir, protect=name, missing=missing)
    files = len(entries) - 1
    total = sum(entry['size'] for entry in entries)
    log.info('backup %s: %d files, %d bytes, %d snapshots kept', name, files, total, snapshots)
    for file in gone:
        log.warning('backup %s: %s is missing from the data folder (%s %s)', name, file.path, file.what, file.id)
    return SnapshotResult(name, files, total, snapshots, gone)


def _name_missing(database: Path, missing: list[str]) -> tuple[MissingFile, ...]:
    """What uses each missing file, read from the backup's copy of the database."""
    conn = _read_only(database)
    try:
        return tuple(used_by(conn, path) for path in missing)
    finally:
        conn.close()


def _missing_summary(missing: tuple[MissingFile, ...]) -> str | None:
    """The banner's one sentence: how many files the backup lacks, and of which recipes, by title only."""
    if not missing:
        return None
    photo = [file.path.startswith(f'{photos.PHOTOS_DIR}/') for file in missing]
    kind = 'photo' if all(photo) else 'file' if any(photo) else 'import original'
    what = f'{len(missing)} {kind}' + ('' if len(missing) == 1 else 's')
    titles = list(dict.fromkeys(file.title for file in missing if file.title is not None))
    if not titles:
        return f'The last backup is missing {what}.'
    more = f' and {len(titles) - 2} more' if len(titles) > 2 else ''
    return f'The last backup is missing {what}: {", ".join(titles[:2])}{more}.'


def _missing_warning(missing: tuple[MissingFile, ...], *, offsite: bool) -> str | None:
    """What to tell the cook about files a backup could not copy because they are gone, and what is on hold."""
    if not missing:
        return None
    what = 'a file that is' if len(missing) == 1 else f'{len(missing)} files that are'
    return (
        f'The backup was made, but without {what} missing from the data folder: {name_files(missing)}. Copy '
        f'{"it" if len(missing) == 1 else "them"} back from an older backup, or, for a photo, upload it again or '
        'remove it.' + (' Until then, old off-site copies are not cleaned up.' if offsite else '')
    )


@contextlib.contextmanager
def _exclusive(backup_dir: Path) -> Iterator[None]:
    """Hold the backup folder's lock file for the block; BackupError at once if another run holds it."""
    descriptor = os.open(backup_dir / LOCK_FILENAME, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            locks.lock_file(descriptor)
        except OSError as exc:
            raise BackupError(
                f'Another backup into {backup_dir} is running; this one was not started. Try again once it finishes.'
            ) from exc
        try:
            yield
        finally:
            locks.unlock_file(descriptor)
    finally:
        os.close(descriptor)


def _check_target(data_dir: Path, backup_dir: Path, *, allow_same_device: bool) -> None:
    """Refuse a backup folder that is missing, inside the data dir or the repo, or (unless allowed) on its drive."""
    if not backup_dir.is_dir():
        raise BackupError(f"The backup folder isn't there ({backup_dir} not found). Is the backup drive connected?")
    data_real, target_real = data_dir.resolve(), backup_dir.resolve()
    if target_real == data_real or target_real.is_relative_to(data_real):
        raise BackupError(
            f'The backup folder ({backup_dir}) is inside the data folder ({data_dir}). '
            'Choose a folder on a second drive.'
        )
    if target_real == REPO_ROOT or target_real.is_relative_to(REPO_ROOT):
        # The code folder is a public git repository: a backup there is one `git add` away from publishing it.
        raise BackupError(
            f'The backup folder ({backup_dir}) is inside the Recipeasy code folder. Choose a folder on a second drive.'
        )
    if not allow_same_device and device_of(data_dir) == device_of(backup_dir):
        plain = (
            f'The backup folder is on the same drive (volume) as the data ({backup_dir}), so a failing drive would '
            'take both. Choose a folder on a second drive.'
        )
        raise BackupError(plain, for_server=f'{plain[:-1]}, or set RECIPEASY_BACKUP_ALLOW_SAME_DEVICE=1 to allow it.')


def device_of(path: Path) -> int:
    """The id of the drive a path is on: on Linux the device number, on Windows the volume serial number.

    So a second hard drive on the same Windows PC (another drive letter, e.g. E:) counts as a second device, and
    a USB drive mounted under /mnt on a Pi does too.
    """
    return os.stat(path).st_dev


def _remove_leftovers(backup_dir: Path) -> None:
    """Remove the work folders of a run that died mid-way; nothing else in the backup folder is touched."""
    for entry in backup_dir.iterdir():
        if _LEFTOVER.fullmatch(entry.name) and entry.is_dir():
            log.info('backup: removing %s, left by an interrupted run', entry.name)
            _remove_tree(entry)


def _free_name(backup_dir: Path, base: str) -> str:
    """`base`, or `base-2`, `base-3`, … when a snapshot already took that second."""
    name, suffix = base, 1
    while (backup_dir / name).exists() or (backup_dir / f'.tmp-{name}').exists():
        suffix += 1
        name = f'{base}-{suffix}'
    return name


def _previous_files(backup_dir: Path) -> dict[str, tuple[Path, str]]:
    """The newest snapshot's files, by relative path, with their manifest hash: candidates to hard-link."""
    names = list_snapshots(backup_dir)
    if not names:
        return {}
    newest = backup_dir / names[-1]
    try:
        manifest = read_manifest(newest)
    except BackupError:
        log.warning('backup: the manifest of %s cannot be read; copying every file afresh', names[-1])
        return {}
    return {entry['path']: (newest / entry['path'], entry['sha256']) for entry in manifest['files']}


def _snapshot_database(source: Path, target: Path) -> None:
    """Copy the live database with SQLite's online backup, into one self-contained file that passes its check."""
    live = db.connect(source)
    try:
        copy = sqlite3.connect(target, autocommit=True)
        try:
            live.backup(copy)
            # Out of WAL: the copy is then a single file, with no -wal or -shm beside it to lose.
            copy.execute('PRAGMA journal_mode = DELETE')
            _check_integrity(copy, 'The copy of the database')
        finally:
            copy.close()
    finally:
        live.close()


def _check_integrity(conn: sqlite3.Connection, what: str) -> None:
    rows = [row[0] for row in conn.execute('PRAGMA integrity_check')]
    if rows != ['ok']:
        raise BackupError(f"{what} failed SQLite's integrity check: {'; '.join(rows)[:300]}")


def _referenced(database: Path) -> set[str]:
    """The photo and original files a database copy refers to, of the shape the app writes."""
    conn = _read_only(database)
    try:
        return _referenced_paths(conn)
    finally:
        conn.close()


def _read_only(database: Path) -> sqlite3.Connection:
    """Open a snapshot's database copy read-only: nothing done through it can change the hash it is listed with."""
    return sqlite3.connect(f'{Path(database).resolve().as_uri()}?mode=ro', uri=True)


def _referenced_paths(conn: sqlite3.Connection) -> set[str]:
    paths = photos_repo.photo_paths(conn) | imports_repo.original_paths(conn)
    # A path the app could never have written cannot be served or deleted either; it is not a file to require.
    return {path for path in paths if photos.is_stored_path(path) or imports.is_stored_path(path)}


def _data_files(data_dir: Path) -> list[str]:
    """Every file to back up from photos/ and imports/, as relative paths; temp files of a write in progress skipped."""
    found = []
    for folder in _FILE_DIRS:
        try:
            entries = list(os.scandir(data_dir / folder))
        except FileNotFoundError:
            continue
        for entry in entries:
            if entry.name.startswith('.tmp-') or not entry.is_file(follow_symlinks=False):
                continue
            if not _is_backup_path(f'{folder}/{entry.name}'):
                log.warning('backup: skipping %s/%r, a name a backup cannot hold', folder, entry.name)
                continue
            found.append(f'{folder}/{entry.name}')
    return sorted(found)


def _place_file(source: Path, target: Path, relative: str, link_from: Path | None, link_sha: str | None) -> dict:
    """Put one data file into the snapshot: hard-linked from the last snapshot if unchanged there, else copied."""
    target.parent.mkdir(exist_ok=True)
    if link_from is not None and link_sha is not None:
        try:
            # Both sides are read: a link to a copy that has rotted on the backup drive would carry the damage on.
            digest = _sha256(source)
            if digest == link_sha and _sha256(link_from) == digest:
                os.link(link_from, target)
                return {'path': relative, 'size': target.stat().st_size, 'sha256': digest}
        except OSError as exc:
            log.debug('backup: copying %s instead of linking it: %s', relative, exc)
    size, digest = _copy(source, target)
    return {'path': relative, 'size': size, 'sha256': digest}


def _entry(path: Path, relative: str) -> dict:
    return {'path': relative, 'size': path.stat().st_size, 'sha256': _sha256(path)}


def _manifest(database: Path, entries: list[dict], now: datetime) -> dict:
    conn = sqlite3.connect(database)
    try:
        schema = db.schema_version(conn)
        counts = _counts(conn)
    finally:
        conn.close()
    return {
        'format': MANIFEST_FORMAT,
        'created_at': iso(now),
        'app_version': _app_version(),
        'schema_version': schema,
        'counts': counts,
        'files': entries,
    }


def _counts(conn: sqlite3.Connection) -> dict[str, int]:
    """What a cook would compare after a restore: recipes, variants, photos and originals in use."""
    return {
        'recipes': conn.execute('SELECT count(*) FROM recipe').fetchone()[0],
        'variants': conn.execute('SELECT count(*) FROM variant').fetchone()[0],
        'photos': len(photos_repo.photo_paths(conn)),
        'originals': len(imports_repo.original_paths(conn)),
    }


def _app_version() -> str:
    try:
        return metadata.version('recipeasy')
    except metadata.PackageNotFoundError:
        return _UNKNOWN_VERSION


# ---- restoring ----


def read_manifest(snapshot_dir: Path) -> dict[str, Any]:
    """A snapshot's manifest, checked: every path one a backup writes, every size and hash well formed."""
    path = Path(snapshot_dir) / MANIFEST
    if not path.is_file():
        raise BackupError(f'{snapshot_dir} is not a Recipeasy backup (it has no {MANIFEST}).')
    try:
        manifest = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise BackupError(f'{path} cannot be read: {exc}') from exc
    if not isinstance(manifest, dict) or not isinstance(manifest.get('format'), int):
        raise BackupError(f'{path} is not a Recipeasy backup manifest.')
    if manifest['format'] > MANIFEST_FORMAT:
        raise BackupError(
            f'This backup was made by a newer Recipeasy (manifest format {manifest["format"]}); '
            'upgrade Recipeasy to restore it.'
        )
    files = manifest.get('files')
    counts = manifest.get('counts')
    if not isinstance(files, list) or not isinstance(counts, dict) or sorted(counts) != sorted(_COUNTS):
        raise BackupError(f'{path} is not a Recipeasy backup manifest.')
    seen = set()
    for entry in files:
        relative = entry.get('path') if isinstance(entry, dict) else None
        if not isinstance(relative, str) or not _is_backup_path(relative) or relative in seen:
            raise BackupError(f'{MANIFEST} lists {relative!r}, which is not a file a backup holds.')
        size, digest = entry.get('size'), entry.get('sha256')
        if not isinstance(size, int) or size < 0 or not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise BackupError(f'{MANIFEST} has no valid size and hash for {relative}.')
        seen.add(relative)
    if db.DATABASE_FILENAME not in seen:
        raise BackupError(f'{MANIFEST} lists no {db.DATABASE_FILENAME}.')
    return manifest


def _is_backup_path(relative: str) -> bool:
    """Whether a manifest path is one a backup writes: the database, or a plain name under photos/ or imports/."""
    if relative == db.DATABASE_FILENAME:
        return True
    folder, _, name = relative.partition('/')
    return (
        folder in _FILE_DIRS
        and name not in ('', '.', '..')
        and _PLAIN_NAME.fullmatch(name) is not None
        and _WINDOWS_DEVICE.fullmatch(name) is None
    )


def restore(snapshot_dir: Path, data_dir: Path, *, replace: bool = False, now: Clock = utc_now) -> RestoreResult:
    """Restore a snapshot into `data_dir`, which must be new or empty unless `replace` moves it aside first.

    Everything is checked in a staging folder beside `data_dir` before anything there changes: each file
    against the manifest, the database's integrity, its schema (an older one is migrated, a newer one refused),
    its resolved recipes, and the counts. Only then is the staging folder put in place. A replaced data dir is
    moved to `<dir>.before-restore-<time>`, never deleted.

    Only the user who runs it (and administrators) can open the staging folder. In place, it is open to whoever the
    folder it replaces is, or a new folder there would be: the server may run as less than the one who restores.
    """
    snapshot_dir, data_dir = Path(snapshot_dir), Path(data_dir)
    if data_dir.is_symlink() or data_dir.is_junction():
        # Where it leads is the data dir. The link would else be replaced by a folder on its own drive, as open as the
        # link, which says nothing of who may open the data.
        data_dir = data_dir.resolve()
        if not data_dir.name:
            raise BackupError(f'{data_dir} is a whole drive, which cannot be moved aside. Restore into a folder on it.')
    manifest = read_manifest(snapshot_dir)
    stamp = snapshot_name(now())
    occupied = False
    if data_dir.exists():
        if not data_dir.is_dir():
            raise BackupError(f'{data_dir} is a file, not a folder.')
        occupied = any(data_dir.iterdir())
        if occupied and not replace:
            raise BackupError(
                f'{data_dir} is not empty. Restore into a new folder, or pass --replace to move it aside first.'
            )
    data_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=data_dir.parent, prefix=f'.{data_dir.name}.restoring-'))
    try:
        for entry in manifest['files']:
            relative = entry['path']
            target = staging / relative
            target.parent.mkdir(exist_ok=True)
            _check_entry(entry, _copy(_in_backup(snapshot_dir, relative), target))
        counts, absent = _check_database(staging, manifest)
        _open_as_data_dir(staging, data_dir)
        moved_aside = _put_in_place(staging, data_dir, occupied=occupied, stamp=stamp)
    except BaseException:
        _remove_tree(staging)
        raise
    return RestoreResult(counts, moved_aside, absent)


def check_room_beside(data_dir: Path) -> None:
    """Refuse, saying how to fix it, a data dir whose folder will not take the restore's staging folder (#562).

    A restore stages its copy beside the data dir, so that putting it in place is a rename on one drive. A data dir in
    a folder that is not the cook's (a root-owned mount point) would else fail on a bare PermissionError. A folder is
    made there and taken away again, which answers for Windows' permissions as well as for a mode; the nearest folder
    there is stands in for one a restore would make.
    """
    resolved = Path(data_dir).resolve()
    folder = resolved.parent
    while not folder.exists() and folder.parent != folder:
        folder = folder.parent
    probe = None
    try:
        probe = tempfile.mkdtemp(dir=folder, prefix=f'.{resolved.name}.restoring-')
    except PermissionError:
        if os.name == 'nt':
            fix = f'Give your account the right to make folders in {folder}'
        else:
            fix = f'Make it yours (sudo chown $USER {shlex.quote(str(folder))})'
        raise BackupError(
            f'{folder} is not yours to write to, and a restore puts its copy there, beside {resolved.name}, before '
            f'moving it into place. Nothing was changed. {fix}, or keep the data dir in a folder of its own that you '
            'own (docs/deploy.md).'
        ) from None
    finally:
        if probe is not None:
            os.rmdir(probe)


def check_snapshot(snapshot_dir: Path, scratch: Path) -> tuple[str, ...]:
    """Make a restore's checks on a snapshot without restoring it; return the files in use it lacks, as restore would.

    Each file is hashed where it lies, against the manifest. Only the database is copied, into `scratch` (a new
    folder, which the caller removes), because opening it may migrate it.
    """
    snapshot_dir = Path(snapshot_dir)
    manifest = read_manifest(snapshot_dir)
    scratch.mkdir()
    for entry in manifest['files']:
        relative = entry['path']
        source = _in_backup(snapshot_dir, relative)
        if relative == db.DATABASE_FILENAME:
            _check_entry(entry, _copy(source, scratch / relative))
        else:
            _check_entry(entry, _size_and_sha256(source))
    return _check_database(scratch, manifest)[1]


def _in_backup(snapshot_dir: Path, relative: str) -> Path:
    source = snapshot_dir / relative
    if not source.is_file():
        raise BackupError(f'{relative} is missing from the backup.')
    return source


def _check_entry(entry: dict, found: tuple[int, str]) -> None:
    if found != (entry['size'], entry['sha256']):
        raise BackupError(f'{entry["path"]} in the backup is damaged: it does not match the manifest.')


def _check_database(folder: Path, manifest: dict[str, Any]) -> tuple[dict[str, int], tuple[str, ...]]:
    """Check the backup's database in `folder` as a data dir: integrity, migrations, resolved recipes and counts.

    Return the counts and the files in use that the manifest does not list.
    """
    check = sqlite3.connect(folder / db.DATABASE_FILENAME, autocommit=True)
    try:
        _check_integrity(check, 'The database in the backup')
    finally:
        check.close()
    try:
        conn = db.open_database(folder)  # an older snapshot is migrated; one from a newer Recipeasy refused
    except db.MigrationError as exc:  # SchemaTooNewError included: its message says to upgrade
        raise BackupError(str(exc)) from exc
    try:
        listed = {entry['path'] for entry in manifest['files']}
        # Gone before the backup was made (one the backup lost is caught when it is made): not a reason to refuse
        # everything else.
        absent = tuple(sorted(_referenced_paths(conn) - listed))
        resolved.ensure_current(conn)
        counts = _counts(conn)
    finally:
        conn.close()
    if counts != manifest['counts']:
        raise BackupError(f'The restored data holds {counts}, but the backup recorded {manifest["counts"]}.')
    return counts, absent


def _open_as_data_dir(staging: Path, data_dir: Path) -> None:
    """Give the checked staging folder the permissions of `data_dir`, or of a new folder there if there is none."""
    ordinary = staging.with_name(f'{staging.name}-new')
    like = data_dir if data_dir.exists() else ordinary
    try:
        if like is ordinary:
            ordinary.mkdir()
        copy_permissions(like, staging)
    except OSError as exc:  # a drive that keeps none, say: the data is restored either way
        log.warning('restore: %s may open to you only: its permissions could not be set (%s)', data_dir, exc)
    finally:
        if ordinary.exists():
            ordinary.rmdir()


def _put_in_place(staging: Path, data_dir: Path, *, occupied: bool, stamp: str) -> Path | None:
    """Make the staging folder the data dir, moving an occupied one aside first; return where it went."""
    if not data_dir.exists():
        os.rename(staging, data_dir)
        return None
    if not occupied:  # an existing empty folder (a mount point, say) is filled rather than replaced
        for child in staging.iterdir():
            os.rename(child, data_dir / child.name)
        staging.rmdir()
        return None
    aside = data_dir.with_name(f'{data_dir.name}.before-restore-{stamp}')
    if aside.exists():
        raise BackupError(f'{aside} already exists; move it away and try again.')
    try:
        os.rename(data_dir, aside)
    except OSError as exc:
        raise BackupError(f'{data_dir} could not be moved aside ({exc.strerror}). Is Recipeasy still running?') from exc
    try:
        os.rename(staging, data_dir)
    except BaseException:
        os.rename(aside, data_dir)  # put the cook's data back where it was
        raise
    return aside


# ---- files ----


def _sha256(path: Path) -> str:
    return _size_and_sha256(path)[1]


def _size_and_sha256(path: Path) -> tuple[int, str]:
    """The size and sha256 of the bytes read from a file, as `_copy` counts them."""
    digest, size = hashlib.sha256(), 0
    with open(path, 'rb') as file:
        while chunk := file.read(_CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def _copy(source: Path, target: Path) -> tuple[int, str]:
    """Copy a file to a new path, flushed to disk; return the size and sha256 of the bytes written."""
    digest, size = hashlib.sha256(), 0
    with open(source, 'rb') as reader, open(target, 'xb') as writer:
        while chunk := reader.read(_CHUNK):
            digest.update(chunk)
            size += len(chunk)
            writer.write(chunk)
        writer.flush()
        os.fsync(writer.fileno())
    return size, digest.hexdigest()


def _write_json(path: Path, value: Any) -> None:
    _write_text_atomic(path, json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def _write_text_atomic(path: Path, text: str) -> None:
    """Write a whole file or nothing: a temp file in the same folder, renamed over the old one."""
    descriptor, temp = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}-', suffix='.tmp')
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def _remove_tree(path: Path) -> bool:
    """Delete a folder of the backup's own making; False (and logged) if it could not be."""
    if not path.exists():
        return True
    try:
        shutil.rmtree(path)
    except OSError:
        log.warning('backup: could not remove %s', path, exc_info=True)
        return False
    return True


# ---- status ----


def read_status(data_dir: Path) -> dict[str, Any]:
    """The last run's status; empty when there has been none, or the file cannot be read."""
    path = Path(data_dir) / STATUS_FILENAME
    try:
        status = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warning('backup: %s cannot be read; treating it as no backup yet', path, exc_info=True)
        return {}
    return status if isinstance(status, dict) else {}


def write_status(data_dir: Path, status: dict[str, Any]) -> None:
    """Replace the status file in one step."""
    _write_json(Path(data_dir) / STATUS_FILENAME, status)


def backup_state(status: dict[str, Any], *, configured: bool, now: datetime) -> str:
    """`not_configured`, `failing` (the last attempt failed), `stale` (no success for 48 h, or ever), `incomplete`
    (it was made, but a file the library uses was already gone) or `ok`."""
    if not configured:
        return 'not_configured'
    if status.get('last_error'):
        return 'failing'
    last = _parse_iso(status.get('last_success_at'))
    if last is None or now - last > STALE_AFTER:
        return 'stale'
    return 'incomplete' if status.get('warning') else 'ok'


def describe_error(exc: BaseException) -> str:
    """An unexpected failure as one line for the cook; the log keeps the traceback."""
    if isinstance(exc, OSError):
        where = f' ({exc.filename})' if exc.filename else ''
        if exc.errno == errno.ENOSPC:
            return f'The backup drive is full{where}.'
        if isinstance(exc, PermissionError):
            return f"Recipeasy isn't allowed to read or write a file of the backup{where}."
        return f'A file of the backup could not be read or written{where}: {exc.strerror or exc}.'
    if isinstance(exc, sqlite3.Error):
        return f'The database could not be copied: {exc}.'
    return f'The backup failed unexpectedly ({type(exc).__name__}); the server log has the details.'


class BackupService:
    """Runs backups of one data dir, one at a time, and reports their status."""

    def __init__(
        self,
        data_dir: Path,
        backup_dir: Path | None,
        *,
        allow_same_device: bool = False,
        clock: Clock = utc_now,
        offsite: Offsite | None = None,
    ):
        self.data_dir = Path(data_dir)
        # The off-site copy, or None when it is off (neither of its settings set).
        self.offsite = offsite if offsite is not None and offsite.configured else None
        self.backup_dir = Path(backup_dir) if backup_dir is not None else None
        self.allow_same_device = allow_same_device
        self.clock = clock
        self._run_lock = threading.Lock()
        self._worker: threading.Thread | None = None

    @property
    def configured(self) -> bool:
        """Whether a backup folder is set."""
        return self.backup_dir is not None

    @property
    def running(self) -> bool:
        """Whether a backup is in progress."""
        return self._run_lock.locked()

    def status(self) -> dict[str, Any]:
        """The status file's fields, with the state, the target and whether a backup is running."""
        stored = read_status(self.data_dir)
        # A field of the wrong type (a hand edit, a half-restored data dir) reads as unknown, never as a 500.
        status = {field: _typed(stored.get(field), kind) for field, kind in STATUS_FIELDS.items()}
        status['state'] = backup_state(stored, configured=self.configured, now=self.clock())
        status['offsite'] = self._offsite_status(stored.get('offsite'))
        status['target'] = str(self.backup_dir) if self.backup_dir is not None else None
        status['running'] = self.running
        return status

    def due(self) -> bool:
        """Whether the nightly backup is due: a backup folder is set and the last success is 24 h old, or none."""
        if not self.configured:
            return False
        last = _parse_iso(read_status(self.data_dir).get('last_success_at'))
        return last is None or self.clock() - last >= DUE_AFTER

    def run(self) -> bool:
        """Back up now, in this thread; False if it failed or another backup was already running."""
        if not self._run_lock.acquire(blocking=False):
            return False
        try:
            return self._run()
        finally:
            self._run_lock.release()

    def start(self) -> bool:
        """Start a backup in a background thread; False if one is already running."""
        if not self._run_lock.acquire(blocking=False):
            return False

        def work() -> None:
            try:
                self._run()
            finally:
                self._run_lock.release()

        self._worker = threading.Thread(target=work, name='recipeasy-backup-now', daemon=True)
        self._worker.start()
        return True

    def wait(self, timeout: float | None = None) -> bool:
        """Wait for a backup `start` began; True once none is running."""
        worker = self._worker
        if worker is not None:
            worker.join(timeout)
            return not worker.is_alive()
        return True

    def _run(self) -> bool:
        if self.backup_dir is None:
            raise RuntimeError('no backup folder is set')
        started = self.clock()
        result, error = None, None
        try:
            result = make_snapshot(
                self.data_dir, self.backup_dir, now=started, allow_same_device=self.allow_same_device
            )
        except BackupError as exc:
            error = str(exc)
            log.warning('backup failed: %s', exc.for_server)  # with the setting, for whoever runs the server
        except Exception as exc:  # noqa: BLE001 - any failure must reach the status, not kill the scheduler
            error = describe_error(exc)
            log.exception('backup failed')
        status = read_status(self.data_dir)
        status['last_attempt_at'] = iso(started)
        if result is not None:
            status.update(
                last_success_at=iso(started),
                last_snapshot=result.name,
                last_error=None,
                failing_since=None,
                warning=_missing_warning(result.missing, offsite=self.offsite is not None),
                warning_summary=_missing_summary(result.missing),
                files=result.files,
                bytes=result.bytes,
                snapshots=result.snapshots,
            )
        else:
            status['last_error'] = error
            status['failing_since'] = status.get('failing_since') or iso(started)
        write_status(self.data_dir, status)
        if result is not None and self.offsite is not None:
            # The local snapshot already counts; an upload that fails shows as the off-site copy failing.
            self._upload(self.backup_dir / result.name, result.name, prune=not result.missing)
        return result is not None

    def _upload(self, snapshot: Path, name: str, *, prune: bool) -> None:
        assert self.offsite is not None  # called only when an offsite copy is configured
        started = self.clock()
        stored = read_status(self.data_dir).get('offsite')
        remote = dict(stored) if isinstance(stored, dict) else {}
        check = check_due(_parse_iso(remote.get('last_check_at')), started)
        uploaded = False
        try:
            outcome = self.offsite.upload(snapshot, check=check, prune=prune)
        except OffsiteError as exc:
            outcome, error, uploaded = None, str(exc), exc.uploaded
            log.warning('off-site copy failed: %s', exc.for_server)
        except Exception as exc:  # noqa: BLE001 - reported in the status like any other failure
            outcome, error = None, f'The off-site copy failed unexpectedly ({type(exc).__name__}); see the server log.'
            log.exception('off-site copy failed')
        remote['last_attempt_at'] = iso(started)
        if outcome is not None:
            remote.update(last_success_at=iso(started), last_snapshot=name, last_error=None, failing_since=None)
            if outcome.checked:
                remote['last_check_at'] = iso(started)
        else:
            if uploaded:  # the snapshot is in the repository; only the clean-up or the check failed
                remote.update(last_success_at=iso(started), last_snapshot=name)
            remote['last_error'] = error
            remote['failing_since'] = remote.get('failing_since') or iso(started)
        status = read_status(self.data_dir)
        status['offsite'] = remote
        write_status(self.data_dir, status)

    def _offsite_status(self, stored: object) -> dict[str, Any] | None:
        """The off-site part of the status with its state, or None when the off-site copy is off."""
        if self.offsite is None:
            return None
        stored = stored if isinstance(stored, dict) else {}
        remote = {field: _typed(stored.get(field), kind) for field, kind in OFFSITE_FIELDS.items()}
        return {'state': backup_state(remote, configured=True, now=self.clock()), **remote}


class BackupScheduler:
    """Checks every `interval_s` (and once at start) whether the nightly backup is due, and runs it."""

    def __init__(self, service: BackupService, *, interval_s: float = CHECK_INTERVAL_S):
        self.service = service
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def alive(self) -> bool:
        """Whether the scheduler's thread is running."""
        return self._thread is not None and self._thread.is_alive()

    def tick(self) -> None:
        """Run a backup if one is due."""
        if self.service.due():
            self.service.run()

    def start(self) -> None:
        """Start checking, in a daemon thread."""
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name='recipeasy-backup-scheduler', daemon=True)
        self._thread.start()

    def stop(self, timeout: float | None = STOP_TIMEOUT_S) -> None:
        """Stop checking; waits up to `timeout` for a backup in progress to finish."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():
                log.warning('backup: still running at shutdown; its temp folder is removed by the next run')

    def _loop(self) -> None:
        while True:
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - the next check tries again
                log.exception('backup: the scheduled check failed')
            if self._stop.wait(self.interval_s):
                return


# ---- commands ----


def backup_main(argv: list[str] | None = None) -> int:
    """`recipeasy-backup`: back up now; exit code 1 if it failed, 2 if no backup folder is set."""
    parser = argparse.ArgumentParser(prog='recipeasy-backup', description='Back up the data dir now.')
    parser.add_argument('--data-dir', type=Path, help='The data dir; defaults to RECIPEASY_DATA_DIR.')
    parser.add_argument('--backup-dir', type=Path, help='Where backups go; defaults to RECIPEASY_BACKUP_DIR.')
    args = parser.parse_args(argv)
    settings = Settings()
    data_dir = cli.data_dir_of(args.data_dir, settings)
    backup_dir = args.backup_dir if args.backup_dir is not None else settings.backup_dir
    if backup_dir is None:
        print('recipeasy-backup: no backup folder: set RECIPEASY_BACKUP_DIR or pass --backup-dir', file=sys.stderr)
        return 2
    service = BackupService(
        data_dir,
        backup_dir,
        allow_same_device=settings.backup_allow_same_device,
        offsite=Offsite(settings.offsite_repo, settings.offsite_password_file),
    )
    with logs.logging_a_command(data_dir):
        ok = service.run()
    status = service.status()
    if not ok:
        print(f'recipeasy-backup: {status["last_error"]}', file=sys.stderr)
        return 1
    print(
        f'Backed up to {Path(backup_dir) / status["last_snapshot"]}: {status["files"]} photo and original files, '
        f'{status["bytes"]:,} bytes; {status["snapshots"]} snapshots kept.'
    )
    if status['warning'] is not None:
        print(f'recipeasy-backup: {status["warning"]}', file=sys.stderr)
    return 0


def restore_main(argv: list[str] | None = None, *, now: Clock = utc_now) -> int:
    """`recipeasy-restore <snapshot> --data-dir <dir> [--replace]`: restore a snapshot; exit code 1 if refused."""
    parser = argparse.ArgumentParser(
        prog='recipeasy-restore', description='Restore a backup snapshot into a data dir. Stop Recipeasy first.'
    )
    parser.add_argument('snapshot', type=Path, help='The snapshot folder, the one holding MANIFEST.json.')
    parser.add_argument('--data-dir', type=Path, required=True, help='Where to restore; must be new or empty.')
    parser.add_argument(
        '--replace', action='store_true', help='Move a data dir that is not empty aside first (never deleted).'
    )
    args = parser.parse_args(argv)
    try:
        # First, so that a folder that is not the cook's is not first reported as an unguarded lock (#562).
        check_room_beside(args.data_dir)
        # A server on the data dir would go on with its library changed or moved aside under it (#368).
        with instance_lock.hold(args.data_dir, warn=instance_lock.to_stderr('recipeasy-restore')):
            result = restore(args.snapshot, args.data_dir, replace=args.replace, now=now)
    except instance_lock.DataDirInUse as exc:
        print(f'recipeasy-restore: Recipeasy is running on {exc.data_dir}; stop it first.', file=sys.stderr)
        return 1
    except (BackupError, OSError) as exc:
        print(f'recipeasy-restore: {exc}', file=sys.stderr)
        return 1
    counts = result.counts
    print(f'Restored {args.snapshot} into {args.data_dir}')
    print(
        f'recipes: {counts["recipes"]}, variants: {counts["variants"]}, '
        f'photos: {counts["photos"]}, originals: {counts["originals"]}'
    )
    if result.missing:
        print(
            f'recipeasy-restore: already missing when the backup was made: {", ".join(result.missing)}. '
            'An older backup may still hold them.',
            file=sys.stderr,
        )
    if result.moved_aside is not None:
        print(f'The data dir it replaced is now {result.moved_aside}; delete it once the restore looks right.')
    return 0
