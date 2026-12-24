"""No test may see the developer's own settings: not one in the repo-root .env, nor one set in their shell."""

import os

import pytest
from pydantic import AliasChoices
from settings_isolation import isolate_settings

from recipeasy.config import Settings

# A value each setting takes that is not its default; any other setting gets the text below.
VALUES = {
    'port': '8999',
    'backup_allow_same_device': 'true',
    'require_login': 'true',
    'extract_provider': 'ollama',
    'anthropic_price_input_usd': '7',
    'anthropic_price_output_usd': '7',
    'model_monthly_cap_usd': '7',
    'model_import_cap_usd': '7',
    'model_max_input_tokens': '7',
    'model_timeout_s': '7',
    'ollama_timeout_s': '7',
    'ollama_host': 'http://127.0.0.1:7777',
}


def _developers_settings() -> dict[str, str]:
    """Every name any setting is read from, taken from the settings class, each with a value that is not its default."""
    env = {}
    for name, field in Settings.model_fields.items():
        alias = field.validation_alias
        if alias is None:
            names = [f'{Settings.model_config["env_prefix"]}{name}'.upper()]
        else:
            names = alias.choices if isinstance(alias, AliasChoices) else [alias]
        env |= {str(key): VALUES.get(name, 'developer') for key in names}
    return env


def _changed(settings: Settings) -> set[str]:
    return {name for name, field in Settings.model_fields.items() if getattr(settings, name) != field.get_default()}


def test_no_setting_of_the_developers_reaches_a_test(monkeypatch, tmp_path):
    developers = _developers_settings()
    env_file = tmp_path / 'developer.env'
    env_file.write_text(''.join(f'{name}={value}\n' for name, value in developers.items()))
    monkeypatch.setitem(Settings.model_config, 'env_file', env_file)
    # The check itself works: before the isolation, the file reaches every setting there is, a new one included.
    for name in developers:
        monkeypatch.delenv(name, raising=False)
    assert _changed(Settings()) == set(Settings.model_fields)
    for name, value in developers.items():
        monkeypatch.setenv(name, value)

    isolate_settings(monkeypatch, tmp_path / 'data')

    assert _changed(Settings()) == {'data_dir', 'web_dir'}
    assert Settings().data_dir == tmp_path / 'data'
    assert Settings().web_dir is None
    left = {name for name in developers if name in os.environ}
    assert left == {'RECIPEASY_DATA_DIR', 'RECIPEASY_WEB_DIR'}


@pytest.fixture(scope='module')
def seen_by_a_module_fixture() -> tuple[object, Settings]:
    """What a module-scoped fixture that builds an app gets: pytest sets it up before any function-scoped one."""
    return Settings.model_config['env_file'], Settings()


def test_a_module_scoped_fixture_runs_isolated(seen_by_a_module_fixture, tmp_path):
    env_file, settings = seen_by_a_module_fixture
    assert env_file is None
    assert _changed(settings) == {'data_dir', 'web_dir'}
    assert settings.web_dir is None
    # A temp dir of the session's, not this test's own and not the checkout's ./data.
    assert settings.data_dir not in (tmp_path / 'data', Settings.model_fields['data_dir'].get_default())


def test_every_test_runs_isolated(tmp_path):
    # Through the autouse fixture alone.
    assert Settings.model_config['env_file'] is None
    assert _changed(Settings()) == {'data_dir', 'web_dir'}
    assert Settings().data_dir == tmp_path / 'data'
