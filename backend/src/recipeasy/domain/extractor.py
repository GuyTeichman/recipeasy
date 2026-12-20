"""The model-extraction provider interface (#45): one document in, one reply out, nothing else.

A provider (Claude in the cloud, or a local Ollama model) is chosen in configuration and built with its transport
injected, so tests drive the real request building over a fake transport and never touch the network. A provider
only sends the document under `model_draft.SYSTEM_PROMPT` and asks for `model_draft.OUTPUT_SCHEMA`; it has no tools,
and what it returns is raw text for `model_draft.parse_reply` to validate. Pure: these are only the shapes.
"""

from dataclasses import dataclass
from typing import Literal, Protocol

DocumentKind = Literal['image', 'pdf', 'text']
Stop = Literal['end', 'max_tokens', 'refusal']
FailureKind = Literal['unreachable', 'busy', 'auth', 'failed']


@dataclass(frozen=True)
class ModelDocument:
    """What is sent: a photo or a PDF as stored, or text (a page's readable text, or the typed text)."""

    kind: DocumentKind
    media_type: str
    data: bytes = b''
    text: str = ''

    @property
    def size(self) -> int:
        """Bytes of a photo or PDF, characters of text."""
        return len(self.text) if self.kind == 'text' else len(self.data)


@dataclass(frozen=True)
class ModelReply:
    """What came back: the raw text (untrusted until parsed), why it stopped, and what it used."""

    text: str
    stop: Stop
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    # Whether another model answered after the requested one declined (the cloud's refusal fallback).
    fallback: bool = False


class DocumentRefusedError(Exception):
    """This provider will not take this document (too large, or a PDF for a provider that reads only images).

    Nothing was sent. str() is the reason, in plain words.
    """


class ExtractionFailedError(Exception):
    """The provider could not answer: unreachable, busy, the key refused, or another failure. The job is untouched.

    str() is the reason in plain words, never the key or the document.
    """

    def __init__(self, kind: FailureKind, message: str, *, retry_after_s: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.retry_after_s = retry_after_s


class Extractor(Protocol):
    """A configured model provider."""

    provider: str  # 'anthropic' or 'ollama', as configured
    model: str
    local: bool  # runs on this machine: nothing leaves it, and it costs nothing per call

    def check(self, document: ModelDocument) -> None:
        """Raise DocumentRefusedError if this provider will not take `document`; nothing is sent."""
        ...

    def extract(self, document: ModelDocument) -> ModelReply:
        """Send `document` for transcription and return the reply; ExtractionFailedError if there is none."""
        ...
