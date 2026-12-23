"""Tests on the default settings, whatever the developer's own are."""

import os
from pathlib import Path

import pytest

from recipeasy.config import Settings


def isolate_settings(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> None:
    """Cut the settings off from the repo-root .env and from every RECIPEASY_* variable already set, so each has its
    default: no backups (so no scheduler and no off-site repository), no model, no TLS, no sign-in, the default caps.

    Nothing here names a setting it turns off, so a new one is covered as it is added. A test that wants one sets it.
    """
    monkeypatch.setitem(Settings.model_config, 'env_file', None)
    for name in list(os.environ):
        # The settings match names in any case.
        if name.upper().startswith('RECIPEASY_'):
            monkeypatch.delenv(name)
    # The two whose defaults point into the repo: nothing may land in the real ./data, and a web/dist built on the
    # developer's machine must not change what the API tests see.
    monkeypatch.setenv('RECIPEASY_DATA_DIR', str(data_dir))
    monkeypatch.setenv('RECIPEASY_WEB_DIR', '')
