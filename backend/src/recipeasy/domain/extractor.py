"""The model-extraction provider interface (#45): one document in, one reply out, nothing else.

A provider (Claude in the cloud, or a local Ollama model) is chosen in configuration and built with its transport
injected, so tests drive the real request building over a fake transport and never touch the network. A provider
only sends the document under `model_draft.system_prompt` and asks for `model_draft.output_schema` (each translating
into English or not, as the document says: #294), unless the document carries a `ModelTask` of its own (suggesting
type tags, #288: `domain.tag_suggestion`); it has no tools, and what it returns is raw text for the caller to validate.
Pure: these are only the shapes.
"""

import math
import threading
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Literal, Protocol

Provider = Literal['anthropic', 'ollama']
DocumentKind = Literal['image', 'pdf', 'text', 'scan']
Stop = Literal['end', 'max_tokens', 'refusal']
# `unavailable`: the provider failed, or could not be connected to, before any output, so nothing is charged.
# `unreachable`: no answer to a call that may have been read (a time-out, a reply cut off), so it may be charged.
FailureKind = Literal['unavailable', 'unreachable', 'busy', 'auth', 'failed']


@dataclass(frozen=True)
class ModelTask:
    """What to ask about a document other than to transcribe it (#288): the prompt, the reply's JSON schema, and the
    most tokens a reply may take, which is also what the cost caps reserve for one. `timeout_s` is a local model's
    time limit for it, when shorter than a reading's (#484); None for the reading's. `alike_entries`: a right reply is
    one entry after another alike but for their numbers (the type tags of each recipe), so a local model's reply is not
    given up as stuck repeating itself; its short reply limit ends one that is."""

    system: str
    instruction: str
    schema: dict[str, Any]
    max_tokens: int
    timeout_s: float | None = None
    alike_entries: bool = False


@dataclass(frozen=True)
class ModelDocument:
    """What is sent: a photo or a PDF as stored, or text (a page's readable text, or the typed text). For a local model
    a PDF becomes its text, or a `scan`: the picture each of its pages is (#442)."""

    kind: DocumentKind
    media_type: str
    data: bytes = b''
    text: str = ''
    pages: tuple[bytes, ...] = ()  # a scan's pictures, a page each, in order
    # Whether to translate it into English as it is read (#294): it picks `model_draft`'s prompt and schema.
    translate: bool = False
    # None: transcribe it. Otherwise what to do with it instead (then `translate` means nothing).
    task: ModelTask | None = None

    @property
    def size(self) -> int:
        """Bytes of a photo, a PDF or a scan's pictures, characters of text."""
        if self.kind == 'scan':
            return sum(len(page) for page in self.pages)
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
    # Whether the token counts above are the whole of what the call is charged at one model's price; when not (a
    # fallback, several attempts, cache tokens), the cost caps keep the call's reservation as its cost.
    usage_exact: bool = True
    # What the cook must know of how it was read, in the app's own words (never the model's): shown beside the first
    # draft (#442: another model stood in, or some of it could not be translated).
    note: str | None = None
    # The models that then translated what `model` read, on this PC (#442); empty if nothing was translated apart.
    translated_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReadBy:
    """Who read an import's draft (#462): the model that was used, whatever is set now."""

    provider: Provider
    model: str
    translated_by: tuple[str, ...] = ()  # as `ModelReply` has it


class DocumentRefusedError(Exception):
    """This provider will not take this document (too large, or a PDF for a provider that reads only images).

    Nothing was sent. str() is the reason, in plain words.
    """


class ExtractionFailedError(Exception):
    """The provider could not answer: unavailable, unreachable, busy, the key refused, or another failure. The job is
    untouched.

    str() is the reason in plain words, never the key or the document: Settings and an import show it. `for_server`
    is the same with the exact setting or command, for whoever runs the server (a command's output, the log).
    """

    def __init__(
        self, kind: FailureKind, message: str, *, retry_after_s: int | None = None, for_server: str | None = None
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.retry_after_s = retry_after_s
        self.for_server = for_server or message


class CallCancelledError(Exception):
    """The call was stopped while it ran (#584): nothing it read is kept, and a local model's call costs nothing."""


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens, in and out: the same as millionths of a dollar per token."""

    input: Fraction
    output: Fraction
    # A long-prompt tier: a request whose input is over `long_above` tokens is charged these rates, in and out.
    long_above: int | None = None
    long_input: Fraction | None = None
    long_output: Fraction | None = None


def cost_microusd(price: Price, input_tokens: int, output_tokens: int) -> int:
    """What a call costs in millionths of a dollar, rounded up: never under what is charged."""
    rate_in, rate_out = price.input, price.output
    if price.long_above is not None and input_tokens > price.long_above:
        rate_in, rate_out = price.long_input or rate_in, price.long_output or rate_out
    return math.ceil(rate_in * input_tokens + rate_out * output_tokens)


class Extractor(Protocol):
    """A configured model provider."""

    provider: Provider  # as configured
    model: str
    local: bool  # runs on this machine: nothing leaves it, and it costs nothing per call

    def check(self, document: ModelDocument) -> None:
        """Raise DocumentRefusedError if this provider will not take `document`; nothing is sent."""
        ...

    def extract(self, document: ModelDocument) -> ModelReply:
        """Send `document` for transcription, or its own task; the reply, or ExtractionFailedError if there is none."""
        ...


def text_model(extractor: Extractor) -> str:
    """The model that takes text: a local provider may have another for it than for pictures (#442)."""
    return getattr(extractor, 'text_model', None) or extractor.model


def model_names(extractor: Extractor) -> str:
    """The models that read imports, to show the cook: both, if pictures and text go to different ones."""
    text = text_model(extractor)
    return extractor.model if text == extractor.model else f'{extractor.model} for pictures and {text} for text'


class LocalExtractor(Extractor, Protocol):
    """A provider on this machine. It takes no PDF: `model_extraction` gives it the text or the scanned pages (#442)."""

    max_scan_pages: int  # the most pictures of pages one reading may take

    def installed(self) -> dict[str, int | None]:
        """The models on this machine, by name; ExtractionFailedError if it does not answer. Asks no model."""
        ...


class CancellableExtractor(Extractor, Protocol):
    """A provider whose call can be stopped while it runs (#584): a local model, which is charged nothing for it."""

    def cancellable(self, cancel: threading.Event) -> 'CancellableExtractor':
        """A copy for one call with a connection of its own: once `cancel` is set, its call raises CallCancelledError,
        and `close` cuts the connection, even before an answer begins."""
        ...

    def close(self) -> None:
        """Close the copy's own connection; a call on it then ends."""
        ...


class PaidExtractor(Extractor, Protocol):
    """A provider charged per token (the cloud): its prices, and the exact input of a call before it is made."""

    price: Price
    fallback_price: Price | None  # the model that answers on the server if this one declines, if any
    max_pdf_pages: int  # the most PDF pages one request may carry; a longer PDF goes in parts
    max_pdf_bytes: int | None  # the most PDF bytes one request may carry; a larger PDF goes in parts

    def count_input_tokens(self, document: ModelDocument) -> int:
        """The exact input tokens of the call for `document`, from a free counting endpoint; nothing is read."""
        ...
