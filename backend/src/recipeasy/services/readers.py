"""The models that can read an import or suggest tags (#442): Claude and the ones on this PC, both at once.

`RECIPEASY_EXTRACT_PROVIDER` turns reading on and names the default; `none` turns both off, whatever is stored. The
default and the two local models can be changed in Settings, and hold for this library on this server: they say what is
installed here, so an export leaves them out. The cook, or a command's option, picks another reader for one reading;
nothing here ever goes from one to the other by itself.
"""

import sqlite3
import time
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from recipeasy.config import Settings
from recipeasy.domain.extractor import ExtractionFailedError, Extractor, LocalExtractor, Provider
from recipeasy.repositories import settings as settings_repo
from recipeasy.services.model_extraction import build_extractor

if TYPE_CHECKING:  # only for its type, in `_look`
    from recipeasy.providers.anthropic import AnthropicExtractor

# How long what was found of a reader holds: opening several imports in a row asks once.
CHECK_HOLDS_S = 30.0

PROVIDERS: tuple[Provider, ...] = ('anthropic', 'ollama')


@dataclass(frozen=True)
class Reader:
    """One reader as the app shows it: which model it is, and why it cannot be used now, if it cannot."""

    provider: Provider
    model: str
    text_model: str | None  # the model on this PC that reads and translates text; None for Claude
    default: bool
    problem: str | None = None
    picture_problem: str | None = None  # why it cannot read pictures and scans now, though it reads text
    note: str | None = None  # it can be used, but not as set up
    installed: Mapping[str, int | None] | None = (
        None  # on this PC, each with its size in bytes; None for Claude, or when nothing answers
    )

    @property
    def local(self) -> bool:
        """Whether it runs on this machine: nothing leaves it, and it costs nothing."""
        return self.provider == 'ollama'


class Readers:
    """The readers of one server or command."""

    def __init__(self, settings: Settings, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._settings = settings
        self._clock = clock
        self._made: dict[tuple[str, str, str], Extractor] = {}
        self._checked: dict[tuple[str, str, str], tuple[float, Reader]] = {}

    @property
    def off(self) -> bool:
        """Whether no model may read anything."""
        return self._settings.extract_provider == 'none'

    def default(self, conn: sqlite3.Connection) -> Provider | None:
        """The reader used unless another is asked for: the one chosen in Settings, else the server's; None when off."""
        if self._settings.extract_provider == 'none':
            return None
        return settings_repo.reader(conn) or self._settings.extract_provider

    def models(self, conn: sqlite3.Connection) -> tuple[str, str]:
        """The models on this PC that read pictures and text: the ones chosen in Settings, else the server's."""
        image, text = settings_repo.local_models(conn)
        return image or self._settings.ollama_model, text or self._settings.ollama_text_model

    def describe(self, conn: sqlite3.Connection) -> Reader | None:
        """The default reader, unchecked: nothing is built or asked for it. None when off."""
        default = self.default(conn)
        return None if default is None else self._named(conn, default, default=True)

    def _named(self, conn: sqlite3.Connection, provider: Provider, *, default: bool = False) -> Reader:
        image, text = self.models(conn)
        if provider == 'ollama':
            return Reader(provider, image, text, default=default)
        return Reader(provider, self._settings.anthropic_model, None, default=default)

    def get(self, conn: sqlite3.Connection, provider: Provider | None = None) -> Extractor | None:
        """The reader asked for, or the default one; None when off. ExtractionFailedError if it is not set up."""
        provider, default = provider or self.default(conn), self.default(conn)
        if default is None or provider is None:
            return None
        key = self._key(conn, provider)
        if key not in self._made:
            _, image, text = key
            chosen = self._settings.model_copy(update={'ollama_model': image, 'ollama_text_model': text})
            self._made[key] = build_extractor(chosen, provider)
        return self._made[key]

    def choose(
        self,
        conn: sqlite3.Connection,
        *,
        reader: Provider | None = None,
        image_model: str | None = None,
        text_model: str | None = None,
    ) -> tuple[str, str] | None:
        """Store the default reader and the local models, those given (None leaves one as it is); the server's own is
        stored as no choice. A model not on this PC, unless it is the one in use, is refused: its field and name are
        returned and nothing is stored."""
        used = self.models(conn)
        changed = [
            (field, model)
            for field, model, now in zip(('image_model', 'text_model'), (image_model, text_model), used, strict=True)
            if model is not None and model != now
        ]
        if changed:
            installed = self._check(conn, 'ollama', fresh=True).installed or {}
            for field, model in changed:
                if not has_model(installed, model):
                    return field, model
        own = self._settings
        given = {
            'reader': (reader, own.extract_provider),
            'image_model': (image_model, own.ollama_model),
            'text_model': (text_model, own.ollama_text_model),
        }
        settings_repo.set_readers(
            conn, {name: None if value == server else value for name, (value, server) in given.items() if value}
        )
        return None

    def _key(self, conn: sqlite3.Connection, provider: Provider) -> tuple[str, str, str]:
        return (provider, *self.models(conn))

    def all(self, conn: sqlite3.Connection, *, fresh: bool = False) -> list[Reader]:
        """Every reader, the default first, each checked now or within the last CHECK_HOLDS_S seconds; empty when off.

        Checking sends nothing to read and costs nothing: whether Claude has credentials here, and which models Ollama
        on this PC has.
        """
        default = self.default(conn)
        if default is None:
            return []
        found = [self._check(conn, provider, fresh=fresh) for provider in PROVIDERS]
        return sorted(
            (replace(reader, default=reader.provider == default) for reader in found),
            key=lambda reader: not reader.default,
        )

    def _check(self, conn: sqlite3.Connection, provider: Provider, *, fresh: bool) -> Reader:
        key, now = self._key(conn, provider), self._clock()
        held = self._checked.get(key)
        if held is None or fresh or now - held[0] >= CHECK_HOLDS_S:
            held = (now, self._look(conn, provider))
            self._checked[key] = held
        return held[1]

    def _look(self, conn: sqlite3.Connection, provider: Provider) -> Reader:
        reader = self._named(conn, provider)
        try:
            extractor = self.get(conn, provider)
            assert extractor is not None  # noqa: S101 - `all` returned already when off
            if provider == 'anthropic':
                # The Anthropic reader's own check, which the Extractor protocol does not declare.
                claude: AnthropicExtractor = extractor  # pyright: ignore[reportAssignmentType] - built for 'anthropic'
                claude.ready()
                return reader
            local: LocalExtractor = extractor  # pyright: ignore[reportAssignmentType] - built for 'ollama', on this PC
            installed = local.installed()
        except ExtractionFailedError as exc:
            return replace(reader, problem=str(exc))
        image, text = self.models(conn)
        found = local_problems(image=image, text=text, installed=installed)
        return replace(
            reader, problem=found.problem, picture_problem=found.picture_problem, note=found.note, installed=installed
        )


@dataclass(frozen=True)
class LocalProblems:
    """What keeps the models on this PC from their work, in plain words: Settings shows them in its main text, so
    they name no command (`ollama pull` is in its fold for whoever runs the server, #477)."""

    problem: str | None = None
    picture_problem: str | None = None
    note: str | None = None


def local_problems(*, image: str, text: str, installed: Mapping[str, int | None]) -> LocalProblems:
    """Which of the chosen models on this PC are missing, and what that leaves them able to do."""
    if has_model(installed, image):
        if not has_model(installed, text):
            return LocalProblems(note=f'The text model {text} is not on this PC, so {image} does its work')
        return LocalProblems()
    if has_model(installed, text):
        return LocalProblems(
            picture_problem=f'The model {image}, which reads pictures and scans, is not on this PC: choose another in '
            'Settings, or whoever runs the server can install it'
        )
    if image == text:
        return LocalProblems(
            problem=f'The model {image} is not on this PC: choose another in Settings, or whoever runs the server can '
            'install it'
        )
    return LocalProblems(
        problem=f'Neither {image} nor {text} is on this PC: choose others in Settings, or whoever runs the server can '
        'install them'
    )


def has_model(installed: Collection[str], model: str) -> bool:
    """Whether a model is among the ones installed; one named without a tag is its `latest`, as Ollama reads it."""
    return model in installed or f'{model}:latest' in installed
