"""The off-site copy (#48): each verified local snapshot is uploaded with restic, encrypted, to a cloud drive.

restic stores everything encrypted and deduplicated, so the cloud drive (Google Drive through restic's rclone
backend, `rclone:gdrive:recipeasy`) never sees a recipe or a photo, and each night uploads only what changed.
After the upload, `restic forget --prune` keeps the same 7 daily, 4 weekly and 12 monthly snapshots as the local
copies, and `restic check` runs once a week.

Settings come from the environment or `.env` only: `RECIPEASY_OFFSITE_REPO` and `RECIPEASY_OFFSITE_PASSWORD_FILE`.
With neither set, the step is off. The password never passes through Recipeasy: restic reads it from the file
(`RESTIC_PASSWORD_FILE`), and the repository goes in `RESTIC_REPOSITORY`, so neither appears on a command line,
in a log or in a status. Any RESTIC_PASSWORD or RESTIC_PASSWORD_COMMAND in the environment is dropped, so the
file is the only password restic sees.

restic runs behind `Runner`, a small command interface: the real one starts the `restic` program; tests pass a
fake that records the commands and answers them.
"""

import logging
import os
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from recipeasy.config import REPO_ROOT

TAG = 'recipeasy'
CHECK_EVERY = timedelta(days=7)
# Long enough for a first upload of a large photo library over a home connection.
# The first upload sends the whole photo library over a home connection; later ones send only changes.
UPLOAD_TIMEOUT_S = 6 * 60 * 60
# forget --prune and check only read and rewrite restic's own index, packs and metadata.
FORGET_TIMEOUT_S = 60 * 60
CHECK_TIMEOUT_S = 60 * 60
_DROPPED_ENV = (
    'RESTIC_PASSWORD',
    'RESTIC_PASSWORD_COMMAND',
    'RESTIC_PASSWORD_FILE',
    'RESTIC_REPOSITORY',
    'RESTIC_REPOSITORY_FILE',
)
_MAX_REASON = 300

log = logging.getLogger(__name__)


class OffsiteError(Exception):
    """The off-site copy failed; the message is written for the cook.

    `uploaded` is True when the snapshot did reach the repository and a later step (clean-up, check) failed.
    `for_server` is the same with the exact setting, for whoever runs the server: logged, never in the status.
    """

    def __init__(self, message: str, *, uploaded: bool = False, for_server: str | None = None):
        super().__init__(message)
        self.uploaded = uploaded
        self.for_server = for_server or message


@dataclass(frozen=True)
class CommandResult:
    """What one restic command printed and how it exited."""

    returncode: int
    stdout: str
    stderr: str


class Runner(Protocol):
    """Runs `restic <args>` with `env` as its whole environment."""

    def __call__(self, args: Sequence[str], *, env: Mapping[str, str], timeout: float) -> CommandResult: ...


def run_restic(args: Sequence[str], *, env: Mapping[str, str], timeout: float) -> CommandResult:
    """Run the installed restic; OffsiteError if it is not installed or does not finish in time."""
    program = shutil.which('restic')
    if program is None:
        raise OffsiteError(
            "restic isn't installed on the server (not found on PATH).",
            for_server="restic isn't installed (not found on PATH). See docs/backup.md.",
        )
    try:
        done = subprocess.run(
            [program, *args],
            env=dict(env),
            # Nothing may wait for a keyboard (an rclone prompt, say) in a nightly job: it would hang until timeout.
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise OffsiteError(f'restic {args[0]} did not finish within {timeout / 3600:g} h.') from exc
    except OSError as exc:
        raise OffsiteError(f'restic could not be started: {exc.strerror or exc}.') from exc
    return CommandResult(done.returncode, done.stdout, done.stderr)


@dataclass(frozen=True)
class OffsiteResult:
    """An upload that succeeded, and whether `restic check` ran with it."""

    checked: bool


class Offsite:
    """Uploads snapshots to one restic repository and keeps its retention."""

    def __init__(
        self,
        repo: str | None,
        password_file: Path | None,
        *,
        runner: Runner | None = None,
        environ: Callable[[], Mapping[str, str]] = lambda: os.environ,
    ):
        self.repo = repo
        self.password_file = Path(password_file) if password_file is not None else None
        self.runner = runner  # None: the installed restic
        self.environ = environ

    @property
    def configured(self) -> bool:
        """Whether the off-site copy is on: either setting is set (both are needed for it to work)."""
        return bool(self.repo) or self.password_file is not None

    def upload(self, snapshot_dir: Path, *, check: bool, prune: bool = True) -> OffsiteResult:
        """Back up one snapshot folder, apply retention, and `restic check` if asked; OffsiteError says why not.

        `prune` is False for a snapshot that lacks files: thinning by date would drop the copies that have them.
        """
        if not self.repo or self.password_file is None:
            raise OffsiteError(
                'The off-site copy is half set up: it needs both a repository and a password file.',
                for_server='The off-site copy needs both RECIPEASY_OFFSITE_REPO and RECIPEASY_OFFSITE_PASSWORD_FILE.',
            )
        # These messages reach the status and the banner, so they name neither the path nor the setting (#389):
        # `for_server`, for the log and a command, names the setting.
        if not self.password_file.is_absolute():
            raise OffsiteError(
                'The off-site password file must be set as an absolute path, outside the Recipeasy code folder.',
                for_server='The off-site password file set in RECIPEASY_OFFSITE_PASSWORD_FILE must be an absolute '
                'path, outside the Recipeasy code folder.',
            )
        if self.password_file.resolve().is_relative_to(REPO_ROOT):
            # The code folder is a public git repository: the password is one `git add` away from published.
            raise OffsiteError(
                'The off-site password file is inside the Recipeasy code folder. Keep it elsewhere, and a copy in a '
                'password manager.',
                for_server='The off-site password file set in RECIPEASY_OFFSITE_PASSWORD_FILE is inside the '
                'Recipeasy code folder. Keep it elsewhere, and a copy in a password manager.',
            )
        if not self.password_file.is_file():
            raise OffsiteError(
                "The off-site password file isn't there.",
                for_server="The off-site password file set in RECIPEASY_OFFSITE_PASSWORD_FILE isn't there.",
            )
        env = self._env()
        self._run(['backup', '--tag', TAG, str(snapshot_dir)], env, UPLOAD_TIMEOUT_S, 'upload')
        if prune:
            self._run(
                [
                    'forget',
                    '--tag',
                    TAG,
                    '--group-by',
                    'tags',  # each snapshot has its own path, so grouping by paths would keep them all
                    '--keep-daily',
                    '7',
                    '--keep-weekly',
                    '4',
                    '--keep-monthly',
                    '12',
                    '--prune',
                ],
                env,
                FORGET_TIMEOUT_S,
                'clean-up of old copies',
                uploaded=True,
            )
        if check:
            self._run(['check'], env, CHECK_TIMEOUT_S, 'weekly check', uploaded=True)
        return OffsiteResult(checked=check)

    def _env(self) -> dict[str, str]:
        env = {key: value for key, value in self.environ().items() if key not in _DROPPED_ENV}
        env['RESTIC_REPOSITORY'] = str(self.repo)
        env['RESTIC_PASSWORD_FILE'] = str(self.password_file)
        return env

    def _run(
        self, args: list[str], env: Mapping[str, str], timeout: float, what: str, *, uploaded: bool = False
    ) -> CommandResult:
        log.info('off-site: restic %s', args[0])
        try:
            result = (self.runner or run_restic)(args, env=env, timeout=timeout)
        except OffsiteError as exc:
            raise OffsiteError(
                self._scrub(str(exc)), uploaded=uploaded, for_server=self._scrub(exc.for_server)
            ) from None
        if result.returncode != 0:
            stderr = self._scrub(result.stderr)
            log.warning('off-site: restic %s exited with %d: %s', args[0], result.returncode, stderr.strip())
            reason = _reason(stderr)
            raise OffsiteError(
                f'The off-site {what} failed: {reason}',
                uploaded=uploaded,
                for_server=f'The off-site {what} failed: {_REASONS_FOR_SERVER.get(reason, reason)}',
            )
        return result

    def _scrub(self, text: str) -> str:
        """restic's words without the repository (a URL may hold credentials) or the password file's path."""
        if self.repo:
            text = text.replace(self.repo, '<the off-site repository>')
        if self.password_file is not None:
            text = text.replace(str(self.password_file), '<the password file>')
        return text


NO_REPOSITORY = "there's no restic repository there yet; whoever runs the server creates it once."
# A reason with the command for whoever runs the server, for the log and a command's output: never in the status.
_REASONS_FOR_SERVER = {
    NO_REPOSITORY: "there's no restic repository there yet; create it once with `restic init` (see docs/backup.md).",
}


def _reason(stderr: str) -> str:
    """restic's complaint as one line for the cook, with a hint for the usual ones."""
    text = stderr.lower()
    if 'wrong password' in text:
        return 'restic could not open the repository with the password in the password file.'
    if 'repository does not exist' in text or 'unable to open config file' in text or 'is there a repository' in text:
        return NO_REPOSITORY
    if 'rclone' in text and ('not found' in text or 'executable file not found' in text):
        return "rclone isn't installed (not found on PATH)."
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    last = lines[-1] if lines else 'restic gave no reason'
    return last[:_MAX_REASON]


def check_due(last_check_at: datetime | None, now: datetime) -> bool:
    """Whether the weekly `restic check` is due."""
    return last_check_at is None or now - last_check_at >= CHECK_EVERY
