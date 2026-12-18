from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/src/recipeasy/config.py -> repo root. Paths in settings are anchored here so running from
# `backend/` (the usual cwd for `uv run`) and from the repo root behave the same.
REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Runtime settings, read from RECIPEASY_* environment variables or the repo-root .env file."""

    model_config = SettingsConfigDict(env_prefix='RECIPEASY_', env_file=REPO_ROOT / '.env', extra='ignore')

    # Holds the SQLite database, photos, and import originals. Gitignored; never committed.
    data_dir: Path = REPO_ROOT / 'data'
    host: str = '127.0.0.1'
    port: int = 8000
    # Where nightly backups go (#48): a folder on a second drive. Unset or empty: backups are off.
    backup_dir: Path | None = None
    # A backup folder on the same drive as the data is refused unless this is set (for tests, or a
    # setup whose only copy off the machine is the off-site one).
    backup_allow_same_device: bool = False
    # The off-site copy (#48): a restic repository (e.g. rclone:gdrive:recipeasy) and the absolute path of the
    # file holding its password. Both unset: off. Never in the repo or the database.
    offsite_repo: str | None = None
    offsite_password_file: Path | None = None

    @field_validator('data_dir')
    @classmethod
    def _anchor_relative_to_repo_root(cls, value: Path) -> Path:
        return value if value.is_absolute() else REPO_ROOT / value

    @field_validator('backup_dir', 'offsite_repo', 'offsite_password_file', mode='before')
    @classmethod
    def _empty_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator('backup_dir')
    @classmethod
    def _anchor_backup_dir(cls, value: Path | None) -> Path | None:
        return value if value is None or value.is_absolute() else REPO_ROOT / value
