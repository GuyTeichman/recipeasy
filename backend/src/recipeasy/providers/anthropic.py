"""The cloud provider (#45): Claude, through Anthropic's official SDK, reading one document under a fixed prompt.

What is sent is the document and nothing else: a photo as an image block, a PDF as a document block (it is never
opened here), or text as `document_for` cleaned and wrapped it in `<document>` delimiters; with
`model_draft.system_prompt` as the system prompt and `model_draft.output_schema` as the required output format
(structured outputs), each translating into English or not as the document says (#294); or, for a document with a
`ModelTask` (#288), that task's prompt, schema and shorter reply limit. No tools of any kind. The SDK's
HTTP client is injected, so tests drive this over a mock transport and never reach the network.

Thinking is adaptive (Claude Opus 5.5 cannot turn it off) at low effort: transcription needs little reasoning. A
refusal is answered once more by a named fallback model on the server (`fallbacks`), whose price is known, so the
cost caps stay exact. `stop_reason` is read before the content.
"""

import base64
import math
from fractions import Fraction
from typing import TYPE_CHECKING, Any, cast

import httpx2

from recipeasy.domain import model_draft
from recipeasy.domain.extractor import (
    DocumentRefusedError,
    ExtractionFailedError,
    ModelDocument,
    ModelReply,
    Price,
    Provider,
    Stop,
)

# The SDK is slow to load, and the settings read PRICES from here whatever the provider: each function that calls
# Claude imports it itself, so an app with no model, or a local one, never loads it (#368).
if TYPE_CHECKING:
    import anthropic
    from anthropic.types.beta import BetaMessage

DEFAULT_MODEL = 'claude-opus-5-5'
# Plain words for Settings and an import (#389); the exact steps, for whoever runs the server, go to a command and log.
NO_CREDENTIALS = 'No Claude credentials on the server: whoever runs it can sign in to Claude again or give it a key'
NO_CREDENTIALS_FOR_SERVER = (
    'No Claude credentials: sign in with `ant auth login` (it lasts about 8 hours) or set RECIPEASY_ANTHROPIC_API_KEY'
)
REFUSED_CREDENTIALS = (
    'Claude refused the credentials: whoever runs the server can sign in to Claude again or check its key'
)
REFUSED_CREDENTIALS_FOR_SERVER = (
    'Claude refused the credentials: sign in again with `ant auth login`, or check RECIPEASY_ANTHROPIC_API_KEY'
)
NO_CREDITS = 'Claude cannot be charged: the account is out of credits or at its spend limit (see the Claude Console)'
MAX_TOKENS = 16_000
FALLBACK_BETA = 'server-side-fallback-2026-07-01'
# The API's own limits on what one request may carry: an image of at most 5 MB, a request of at most 32 MB (a PDF
# is sent base64, a third larger). Past them nothing is sent; a large PDF is split into page ranges first (#45).
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_REQUEST_BYTES = 32 * 1000 * 1000
MAX_PDF_BYTES = (MAX_REQUEST_BYTES - 1_000_000) * 3 // 4
MAX_TEXT_CHARS = 500_000
# Statuses that say the request timed out, perhaps while it was being answered (524 is the API's proxy, Cloudflare).
TIMEOUT_STATUSES = frozenset({408, 504, 524})
# The API's page limit for one PDF; a longer one goes in parts (services/model_extraction.py).
MAX_PDF_PAGES = 100


def _price(input_usd: str, output_usd: str) -> Price:
    return Price(Fraction(input_usd), Fraction(output_usd))


# Anthropic's first-party prices per million tokens, as published on 2026-11-03 (re-checked 2026-12-20). A model
# not listed here needs RECIPEASY_ANTHROPIC_PRICE_INPUT and _OUTPUT, or the caps would mean nothing.
PRICES: dict[str, Price] = {
    'claude-opus-5-5': _price('4', '20'),
    'claude-opus-5': _price('5', '25'),
    'claude-opus-4-8': _price('5', '25'),
    'claude-sonnet-5-5': _price('2', '10'),
    'claude-sonnet-5': _price('2', '10'),
    # Over 100 000 input tokens the whole request is charged $0.50 / $2.50.
    'claude-haiku-5-5': Price(Fraction('0.10'), Fraction('0.50'), 100_000, Fraction('0.50'), Fraction('2.50')),
}
# The model that answers on the server when the requested one declines, named rather than left to the API's
# default, so its price is known and the caps can reserve for it. A model with no server-side fallback has none.
FALLBACKS: dict[str, str] = {
    'claude-opus-5-5': 'claude-opus-4-8',
    'claude-sonnet-5-5': 'claude-sonnet-5',
}


class AnthropicExtractor:
    """Claude reading one document per call; `http_client` is injected (a mock transport in tests)."""

    provider: Provider = 'anthropic'
    local = False

    def __init__(
        self,
        *,
        model: str,
        price: Price,
        api_key: str | None,
        timeout_s: float,
        http_client: httpx2.Client | None = None,
    ) -> None:
        self.model = model
        self.price = price
        fallback = FALLBACKS.get(model)
        self.fallback_model = fallback
        self.fallback_price = PRICES[fallback] if fallback is not None else None
        self.max_pdf_pages = MAX_PDF_PAGES
        self.max_pdf_bytes = MAX_PDF_BYTES
        self._api_key = api_key
        self._timeout_s = timeout_s
        self._http_client = http_client

    def _client(self) -> 'anthropic.Anthropic':
        """A client for one call. Built per call, not at start-up: with no key the SDK reads ANTHROPIC_API_KEY or the
        `ant auth login` sign-in, which lasts hours and may be renewed meanwhile, or may be missing (an auth failure
        then, never a server that will not start)."""
        import anthropic

        try:
            return anthropic.Anthropic(
                api_key=self._api_key, timeout=self._timeout_s, max_retries=2, http_client=self._http_client
            )
        except anthropic.CredentialsError as exc:
            raise ExtractionFailedError('auth', NO_CREDENTIALS, for_server=NO_CREDENTIALS_FOR_SERVER) from exc

    def ready(self) -> None:
        """ExtractionFailedError if there are no credentials here for Claude. Nothing is sent, so a key that was
        refused, a sign-in that ran out or an account out of credits is found only by a reading."""
        client = self._client()
        if self._http_client is None:  # an injected one is not ours to close
            client.close()

    # ---- the request ----

    def check(self, document: ModelDocument) -> None:
        """Refuse, unsent, a document over what one request may carry."""
        if document.kind == 'image' and 4 * math.ceil(document.size / 3) > MAX_IMAGE_BYTES:  # measured as base64
            raise DocumentRefusedError(
                f'the photo is {_mib(document.size)} MiB; Claude takes at most {_mib(MAX_IMAGE_BYTES)} MiB a photo'
            )
        if document.kind == 'pdf' and document.size > MAX_PDF_BYTES:
            raise DocumentRefusedError(
                f'the PDF is {_mib(document.size)} MiB; one request takes at most {_mib(MAX_PDF_BYTES)} MiB of PDF'
            )
        if document.kind == 'text' and document.size > MAX_TEXT_CHARS:
            raise DocumentRefusedError(f'the text is over {MAX_TEXT_CHARS:,} characters long')

    def _request(self, document: ModelDocument) -> dict[str, Any]:
        """Everything but the document: fixed for every call, but for translating into English or not (#294), or for a
        document with a task of its own (#288)."""
        task = document.task
        system = task.system if task else model_draft.system_prompt(translate=document.translate)
        schema = task.schema if task else model_draft.output_schema(translate=document.translate)
        return {
            'model': self.model,
            'system': system,
            'thinking': {'type': 'adaptive'},
            'output_config': {
                'effort': 'low',
                'format': {'type': 'json_schema', 'schema': schema},
            },
        }

    def _messages(self, document: ModelDocument) -> list[dict[str, Any]]:
        if document.kind == 'text':
            block = {'type': 'text', 'text': document.text}  # cleaned and wrapped by document_for
        else:
            source = {
                'type': 'base64',
                'media_type': document.media_type,
                'data': base64.standard_b64encode(document.data).decode('ascii'),
            }
            block = {'type': 'image' if document.kind == 'image' else 'document', 'source': source}
        task = document.task
        instruction = task.instruction if task else model_draft.user_instruction(translate=document.translate)
        return [
            {
                'role': 'user',
                'content': [
                    block,
                    {'type': 'text', 'text': instruction},
                ],
            }
        ]

    def count_input_tokens(self, document: ModelDocument) -> int:
        """The exact input size of the request for `document`, from the free token-counting endpoint."""
        import anthropic

        try:
            # The messages are built as the plain JSON the SDK sends; its TypedDicts would ask each media type as a
            # Literal the document already holds (reportArgumentType), so they are not checked against them.
            counted = self._client().messages.count_tokens(
                messages=self._messages(document),  # pyright: ignore[reportArgumentType]
                **self._request(document),
            )
        except anthropic.CredentialsError as exc:  # a sign-in that ran out mid-way
            raise ExtractionFailedError('auth', NO_CREDENTIALS, for_server=NO_CREDENTIALS_FOR_SERVER) from exc
        except anthropic.APIError as exc:
            raise _failure(exc) from exc
        return counted.input_tokens

    def extract(self, document: ModelDocument) -> ModelReply:
        """Send the document for transcription, or its own task; the reply's text is untrusted until parsed."""
        import anthropic

        max_tokens = document.task.max_tokens if document.task else MAX_TOKENS
        fallback: dict[str, Any] = {}
        if self.fallback_model is not None:
            fallback = {
                'betas': [FALLBACK_BETA],
                'fallbacks': [{'model': self.fallback_model, 'max_tokens': max_tokens}],
            }
        try:
            # Never retried by the SDK: a retried call could be charged twice under one reservation. Pressing Extract
            # again, or re-running a batch, is a new call, reserved anew.
            # The rest of the request is a plain dict too, so pyright can't tell which overload the call takes (one
            # without `stream` returns a BetaMessage, one with it a stream) and leaves the reply unknown. Without
            # `stream` it is always a BetaMessage, and the cast says so, so the reading below is checked.
            message = cast(
                'BetaMessage',
                self._client()
                .with_options(max_retries=0)
                .beta.messages.create(  # pyright: ignore[reportCallIssue] - the messages, as in count_input_tokens
                    max_tokens=max_tokens,
                    messages=self._messages(document),  # pyright: ignore[reportArgumentType]
                    **self._request(document),
                    **fallback,
                ),
            )
        except anthropic.CredentialsError as exc:  # a sign-in that ran out mid-way
            raise ExtractionFailedError('auth', NO_CREDENTIALS, for_server=NO_CREDENTIALS_FOR_SERVER) from exc
        except anthropic.APIError as exc:
            raise _failure(exc) from exc
        usage = message.usage
        iterations = usage.iterations or []
        fell_back = any(getattr(entry, 'type', None) == 'fallback_message' for entry in iterations) or (
            message.model != self.model
        )
        cached = (usage.cache_creation_input_tokens or 0) + (usage.cache_read_input_tokens or 0)
        stops: dict[str, Stop] = {'refusal': 'refusal', 'max_tokens': 'max_tokens'}
        stop = stops.get(message.stop_reason or '', 'end')
        # After a refusal mid-reply, the declined model's partial text stays before a `fallback` block: only what
        # follows the last one is the answer.
        blocks = list(message.content)
        last = max((i for i, block in enumerate(blocks) if block.type == 'fallback'), default=-1)
        text = '' if stop == 'refusal' else ''.join(b.text for b in blocks[last + 1 :] if b.type == 'text')
        return ModelReply(
            text=text,
            stop=stop,
            model=message.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            fallback=fell_back,
            usage_exact=not fell_back and not cached and len(iterations) <= 1,
        )


def _mib(size: int) -> str:
    return f'{size / (1024 * 1024):.1f}'.rstrip('0').rstrip('.')


def _failure(exc: 'anthropic.APIError') -> ExtractionFailedError:
    """An SDK error in plain words; never its body, which may echo the request, and never the key."""
    import anthropic

    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return ExtractionFailedError('auth', REFUSED_CREDENTIALS, for_server=REFUSED_CREDENTIALS_FOR_SERVER)
    # Neither ends by waiting a little, so it is not `busy`: the account is unpaid, or its spend limit is reached.
    unpaid = getattr(exc, 'status_code', None) == 402 or getattr(exc, 'type', None) == 'billing_error'
    if unpaid or getattr(exc, 'error_code', None) == 'enforced_spend_limit_reached':
        return ExtractionFailedError('auth', NO_CREDITS)
    if isinstance(exc, anthropic.RateLimitError | anthropic.OverloadedError):
        retry = _retry_after(exc)
        wait = f' in {retry} s' if retry is not None else ' later'
        return ExtractionFailedError('busy', f'The model is busy; try again{wait}', retry_after_s=retry)
    if isinstance(exc, anthropic.APIConnectionError):
        # The SDK raises one error for all of these; its cause says whether a connection was made at all. Without one
        # nothing was sent; with one (a read time-out, a reply cut off) the document may have been read and charged.
        unsent = isinstance(exc.__cause__, httpx2.ConnectError | httpx2.ConnectTimeout | httpx2.PoolTimeout)
        kind = 'unavailable' if unsent else 'unreachable'
        return ExtractionFailedError(kind, 'The model could not be reached; try again')
    if isinstance(exc, anthropic.APIStatusError):
        # "Timed out while processing", which the API may also say with another status, such as 500.
        if exc.type == 'timeout_error' or exc.status_code in TIMEOUT_STATUSES:
            return ExtractionFailedError('unreachable', 'The model did not answer in time; try again')
        if exc.status_code >= 500:
            return ExtractionFailedError('unavailable', 'The model had a failure of its own; try again')
    status = getattr(exc, 'status_code', None)
    # A 400 may also be the account's own spend limit, which the API tells apart by its message alone.
    limit = (
        '. If this keeps happening, check the credits and spend limit in the Claude Console' if status == 400 else ''
    )
    return ExtractionFailedError('failed', f'Claude refused the request (HTTP {status}); nothing was read{limit}')


def _retry_after(exc: 'anthropic.APIError') -> int | None:
    response = getattr(exc, 'response', None)
    value = response.headers.get('retry-after') if response is not None else None
    try:
        return max(1, math.ceil(float(value))) if value is not None else None
    except ValueError:
        return None
