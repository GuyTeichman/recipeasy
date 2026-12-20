from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/src/recipeasy/config.py -> repo root. Paths in settings are anchored here so running from
# `backend/` (the usual cwd for `uv run`) and from the repo root behave the same.
REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Runtime settings, read from RECIPEASY_* environment variables or the repo-root .env file."""

    model_config = SettingsConfigDict(env_prefix='RECIPEASY_', env_file=REPO_ROOT / '.env', extra='ignore')

    # Holds the SQLite database, photos, and import originals. Gitignored; never committed.
    data_dir: Path = REPO_ROOT / 'data'
    # Only this machine can connect by default: Tailscale (or another proxy on the host) is the way in from the
    # phone (docs/deploy.md). 0.0.0.0 is for the mkcert fallback, with TLS set below.
    host: str = '127.0.0.1'
    port: int = 8000
    # The built web app (`npm run build`, or the release's web archive), served beside the API. Empty: API only.
    web_dir: Path | None = REPO_ROOT / 'web' / 'dist'
    # The mkcert fallback (docs/deploy.md): serve HTTPS directly with this certificate and key. Both or neither.
    # Never in the repo: they live outside it, like the data dir.
    tls_cert: Path | None = None
    tls_key: Path | None = None
    # Where nightly backups go (#48): a folder on a second drive. Unset or empty: backups are off.
    backup_dir: Path | None = None
    # A backup folder on the same drive as the data is refused unless this is set (for tests, or a
    # setup whose only copy off the machine is the off-site one).
    backup_allow_same_device: bool = False
    # The off-site copy (#48): a restic repository (e.g. rclone:gdrive:recipeasy) and the absolute path of the
    # file holding its password. Both unset: off. Never in the repo or the database.
    offsite_repo: str | None = None
    offsite_password_file: Path | None = None
    # Access control (#47): with this on, the server refuses to start while no account exists, and refuses every
    # request if the accounts vanish while it runs, so a lost users table fails closed instead of opening the app.
    require_login: bool = False
    # Model extraction (#45): which model reads PDFs, photos, and pages or text no rule could read. `none`, the
    # default, turns it off: imports work as without it, the cook filling the form in beside the original.
    extract_provider: Literal['none'] = 'none'

    @field_validator('data_dir')
    @classmethod
    def _anchor_relative_to_repo_root(cls, value: Path) -> Path:
        return value if value.is_absolute() else REPO_ROOT / value

    @field_validator(
        'backup_dir', 'offsite_repo', 'offsite_password_file', 'web_dir', 'tls_cert', 'tls_key', mode='before'
    )
    @classmethod
    def _empty_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator('backup_dir', 'web_dir', 'tls_cert', 'tls_key')
    @classmethod
    def _anchor_optional_paths(cls, value: Path | None) -> Path | None:
        return value if value is None or value.is_absolute() else REPO_ROOT / value

    @model_validator(mode='after')
    def _tls_needs_both(self) -> 'Settings':
        # Half a TLS setup would start on plain HTTP, and the phone would quietly lose its offline copy.
        if (self.tls_cert is None) != (self.tls_key is None):
            raise ValueError('set both RECIPEASY_TLS_CERT and RECIPEASY_TLS_KEY, or neither')
        return self
