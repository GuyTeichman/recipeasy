import re
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

if TYPE_CHECKING:
    from recipeasy.domain.extractor import Price

# backend/src/recipeasy/config.py -> repo root. Paths in settings are anchored here so running from
# `backend/` (the usual cwd for `uv run`) and from the repo root behave the same.
REPO_ROOT = Path(__file__).resolve().parents[3]


def is_cloud_model(name: str) -> bool:
    """Whether Ollama would send what this model reads to its own servers, though asked at a local address: it names
    such models "x:cloud" and "x:120b-cloud"."""
    return re.search(r'[:-]cloud$', name.strip().casefold().removesuffix(':latest')) is not None


class Settings(BaseSettings):
    """Runtime settings, read from RECIPEASY_* environment variables or the repo-root .env file."""

    model_config = SettingsConfigDict(env_prefix='RECIPEASY_', env_file=REPO_ROOT / '.env', extra='ignore')

    # Holds the SQLite database, photos, and import originals. Gitignored; never committed.
    data_dir: Path = REPO_ROOT / 'data'
    # Only this machine can connect by default: Tailscale (or another proxy on the host) is the way in from the
    # phone (docs/deploy.md). 0.0.0.0 is for the mkcert fallback, with TLS set below.
    host: str = '127.0.0.1'
    port: int = 8000
    # Names of your own the server also answers to (#356), separated by commas. Seldom needed: api/host_check.py says
    # which names are answered without it.
    allowed_hosts: Annotated[tuple[str, ...], NoDecode] = ()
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
    extract_provider: Literal['none', 'anthropic', 'ollama'] = 'none'
    # `anthropic`: Claude, on Anthropic's API (docs/model-extraction.md says what is sent). Credentials: a key here
    # (never in the repo), or unset: the SDK's own ANTHROPIC_API_KEY, or the `ant auth login` sign-in (about 8 hours).
    # RECIPEASY_LLM_API_KEY is the older name, still read.
    anthropic_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices('RECIPEASY_ANTHROPIC_API_KEY', 'RECIPEASY_LLM_API_KEY')
    )
    anthropic_model: str = 'claude-opus-5-5'
    # Only for a model the app has no price for (providers/anthropic.py PRICES): dollars per million tokens.
    anthropic_price_input_usd: Decimal | None = Field(default=None, ge=0)
    anthropic_price_output_usd: Decimal | None = Field(default=None, ge=0)
    # The cloud's cost caps (services/model_budget.py), in US dollars. Raise the monthly one freely: it only stops the
    # app, never Anthropic's own billing. A local model has none.
    model_monthly_cap_usd: Decimal = Field(default=Decimal('20'), ge=0)
    model_import_cap_usd: Decimal = Field(default=Decimal('3'), ge=0)
    model_max_input_tokens: int = Field(default=200_000, ge=1)
    # How long one call to Claude may take before it is given up (a whole cookbook page range can take minutes).
    model_timeout_s: float = Field(default=600, gt=0, le=3600)
    # The local provider: Ollama on this machine only (a model elsewhere would not be "on this PC").
    ollama_host: str = 'http://127.0.0.1:11434'
    # Two models, since a small one is good at one of the two jobs (docs/model-extraction.md, *Quality*): reading
    # pictures, and reading and translating text. The same name in both is one model, loaded once.
    ollama_model: str = 'qwen2.5vl:7b'
    ollama_text_model: str = 'gemma3:12b'
    # How long one local reading may take, all its requests together: a model too big for the graphics card runs partly
    # on the processor, and may need many minutes.
    ollama_timeout_s: float = Field(default=1800, gt=0, le=7200)

    @field_validator('anthropic_api_key', mode='before')
    @classmethod
    def _empty_key_is_unset(cls, value: object) -> object:
        # An empty `RECIPEASY_ANTHROPIC_API_KEY=` would send requests with no key, instead of using the sign-in.
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator('allowed_hosts', mode='before')
    @classmethod
    def _plain_host_names(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        names = [name.strip().lower().removesuffix('.') for name in value.split(',') if name.strip()]
        for name in names:
            if not re.fullmatch(r'[a-z0-9._-]+', name):
                raise ValueError(
                    f'RECIPEASY_ALLOWED_HOSTS takes plain names separated by commas, such as recipes.example.com, '
                    f'without https:// or a port: not {name}'
                )
        return tuple(names)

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

    def anthropic_price(self) -> 'Price':
        """The configured Claude model's price: the app's table, or the two `RECIPEASY_ANTHROPIC_PRICE_*` settings."""
        from fractions import Fraction

        from recipeasy.domain.extractor import Price
        from recipeasy.providers.anthropic import PRICES

        if self.anthropic_price_input_usd is not None and self.anthropic_price_output_usd is not None:
            return Price(Fraction(self.anthropic_price_input_usd), Fraction(self.anthropic_price_output_usd))
        return PRICES[self.anthropic_model]

    @model_validator(mode='after')
    def _a_priced_model(self) -> 'Settings':
        # A model with no known price would make the caps meaningless: refuse to start instead.
        from recipeasy.providers.anthropic import PRICES

        if (self.anthropic_price_input_usd is None) != (self.anthropic_price_output_usd is None):
            raise ValueError('set both RECIPEASY_ANTHROPIC_PRICE_INPUT_USD and _OUTPUT_USD, or neither')
        if (
            self.extract_provider == 'anthropic'
            and self.anthropic_model not in PRICES
            and self.anthropic_price_input_usd is None
        ):
            raise ValueError(
                f'no price is known for {self.anthropic_model}: set RECIPEASY_ANTHROPIC_PRICE_INPUT_USD and '
                '_OUTPUT_USD (dollars per million tokens) so the cost caps can work'
            )
        return self

    @field_validator('ollama_model', 'ollama_text_model')
    @classmethod
    def _ollama_model_on_this_machine(cls, value: str) -> str:
        if is_cloud_model(value):
            raise ValueError(
                f"{value} runs on Ollama's own servers, not on this PC, so the original would leave it: "
                'RECIPEASY_OLLAMA_MODEL and RECIPEASY_OLLAMA_TEXT_MODEL must name models that run here'
            )
        return value

    @field_validator('ollama_host')
    @classmethod
    def _ollama_on_this_machine(cls, value: str) -> str:
        # The app tells the cook a local model's reading never leaves this PC: hold the host to that, and to a plain
        # scheme://host:port, so nothing in it can bend where the request goes.
        refused = ValueError(
            'RECIPEASY_OLLAMA_HOST must be a plain address on this machine (http://127.0.0.1, localhost or [::1], '
            'any port, nothing after it)'
        )
        url = urlsplit(value.strip())
        try:
            port = url.port
        except ValueError as exc:
            raise refused from exc
        plain = url.path in ('', '/') and not url.query and not url.fragment and '@' not in url.netloc
        if url.scheme not in ('http', 'https') or url.hostname not in ('127.0.0.1', 'localhost', '::1') or not plain:
            raise refused
        host = f'[{url.hostname}]' if url.hostname == '::1' else url.hostname
        return f'{url.scheme}://{host}' + (f':{port}' if port is not None else '')

    @model_validator(mode='after')
    def _tls_needs_both(self) -> 'Settings':
        # Half a TLS setup would start on plain HTTP, and the phone would quietly lose its offline copy.
        if (self.tls_cert is None) != (self.tls_key is None):
            raise ValueError('set both RECIPEASY_TLS_CERT and RECIPEASY_TLS_KEY, or neither')
        return self
