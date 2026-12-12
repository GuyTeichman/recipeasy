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

    @field_validator('data_dir')
    @classmethod
    def _anchor_relative_to_repo_root(cls, value: Path) -> Path:
        return value if value.is_absolute() else REPO_ROOT / value
