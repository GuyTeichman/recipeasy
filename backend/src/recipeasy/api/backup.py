"""Backups (#48): their status, for the banner and Settings, and "Back up now"."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from recipeasy.api.auth import Owner
from recipeasy.api.errors import CONFLICT
from recipeasy.backup import BackupService
from recipeasy.domain.errors import ConflictError

router = APIRouter(prefix='/api/backup', tags=['backup'])

BackupState = Literal['ok', 'stale', 'failing', 'incomplete', 'not_configured']


class OffsiteStatusOut(BaseModel):
    """How the off-site copy (restic) is doing. Never names the repository or the password file."""

    state: Literal['ok', 'stale', 'failing'] = Field(
        description='ok; stale: no upload for 48 h (or ever); failing: the last upload failed'
    )
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    failing_since: datetime | None
    last_error: str | None = Field(description='Why the last upload failed, written for the cook')
    last_check_at: datetime | None = Field(description='The last weekly `restic check` that passed')
    last_snapshot: str | None = Field(description='The local snapshot last uploaded')


class BackupStatusOut(BaseModel):
    """How the backups are doing. Any state but `ok` is worth a banner."""

    state: BackupState = Field(
        description='ok; stale: no success for 48 h (or ever); failing: the last attempt failed; '
        'incomplete: it was made, but without a file already missing from the data folder; '
        'not_configured: RECIPEASY_BACKUP_DIR is not set'
    )
    running: bool = Field(description='Whether a backup is in progress')
    target: str | None = Field(description='The backup folder; null when not configured')
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    failing_since: datetime | None = Field(description='The first failed attempt since the last success')
    last_snapshot: str | None = Field(description='The newest verified snapshot, e.g. 2026-12-18T030000Z')
    last_error: str | None = Field(description='Why the last attempt failed, written for the cook')
    warning: str | None = Field(description='What the last backup lacks and what to do, written for the cook')
    warning_summary: str | None = Field(description='The same as one short sentence, for the banner')
    files: int | None = Field(description='Photo and original files in the last snapshot')
    bytes: int | None = Field(description='Bytes in the last snapshot, the database included')
    snapshots: int | None = Field(description='Snapshots kept after the last success')
    offsite: OffsiteStatusOut | None = Field(description='The off-site copy; null when it is off')


def _service(request: Request) -> BackupService:
    return request.app.state.backup


@router.get('/status', dependencies=[Owner])
def get_backup_status(request: Request) -> BackupStatusOut:
    """Read the backup status."""
    return BackupStatusOut(**_service(request).status())


@router.post('', dependencies=[Owner], status_code=202, responses=CONFLICT)
def run_backup(request: Request) -> BackupStatusOut:
    """Start a backup now, in the background; a backup already running is not started twice.

    409 when no backup folder is set (RECIPEASY_BACKUP_DIR).
    """
    service = _service(request)
    if not service.configured:
        raise ConflictError('Backups are not set up: set RECIPEASY_BACKUP_DIR to a folder on a second drive.')
    service.start()
    return BackupStatusOut(**service.status())
