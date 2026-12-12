from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings, read from RECIPEASY_* environment variables or a local .env file."""

    model_config = SettingsConfigDict(env_prefix='RECIPEASY_', env_file='.env', extra='ignore')

    # Holds the SQLite database, photos, and import originals. Never committed.
    data_dir: Path = Path('data')
    host: str = '127.0.0.1'
    port: int = 8000
