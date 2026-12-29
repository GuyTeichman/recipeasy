"""The local provider (#45, #442): models served by Ollama on this machine, reading one document under a fixed prompt.

What is sent, to `http://127.0.0.1:11434` or another address on this machine (config.py refuses any other): a photo or a
scan's pages as images, or text as `document_for` cleaned and wrapped it in `<document>` delimiters, with
`local_reading`'s prompt and schema (Ollama's structured `format`); or, for a document with a `ModelTask` (#288), that
task's prompt, schema and shorter reply limit. No tools. Nothing leaves the machine, and nothing is charged, so no cost
caps apply: a time limit and size caps do instead. A PDF as it is, is refused: `model_extraction` takes its text, or the
pictures its pages are, out of it first.

Pictures go to one model and text to another, or to one that does both. With translation on (#294), a document that is
not in English is read as written, then what was read is translated by the text model, in requests of its own, every
answer checked (`local_reading`). A text model that is not installed is stood in for by the image model, and the
reply's note says so.

The HTTP client is injected, so tests drive this over a mock transport and never reach the network.

A call can be stopped while it runs (#584): `cancellable` makes a copy for one call with a client of its own. Once its
event is set the call raises CallCancelledError, at the latest the next time it waits for a line of the answer; `close`
closes that client, which ends a request still waiting for its answer to begin (Ollama reading the prompt). Leaving the
answer closes it, and Ollama stops generating once the client is gone.
"""

import base64
import json
import queue
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, cast

import httpx

from recipeasy.config import is_cloud_model
from recipeasy.domain import local_reading, model_draft
from recipeasy.domain.extractor import (
    CallCancelledError,
    DocumentRefusedError,
    ExtractionFailedError,
    ModelDocument,
    ModelReply,
    Provider,
)

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # as a photo upload may be (photos.MAX_PHOTO_BYTES); a larger stored one is refused
# Ollama's default context is 4 096 tokens on most PCs, and it drops what overflows without an error: ask for enough
# room, and keep the document and the reply inside it. A recipe's reply is a few thousand tokens. The same for every
# request: another size would make Ollama load the model again.
NUM_CTX = 32_768
MAX_TOKENS = 8_000
MAX_TEXT_CHARS = (
    40_000  # at 2 characters a token or more: at most 20 000 tokens, with the prompt and reply under NUM_CTX
)
# A page takes about 2 100 tokens, whatever its pixels: ten, the prompt and the reply are under NUM_CTX.
MAX_SCAN_PAGES = 10
CHECK_TIMEOUT_S = 2.0  # for asking which models there are
CANCEL_CHECK_S = 0.1  # how often a call that can be cancelled looks, while it waits for the answer's next line
CANCELLED = 'The call to the local model was stopped'

PDF_REFUSED = 'the local model reads pictures and text, not a PDF as it is'


class _NotInstalled(ExtractionFailedError):
    """The model asked for is not on this PC."""


@dataclass(frozen=True)
class _Answer:
    """One request's answer: its text, whether it was cut at the reply limit, and its tokens."""

    text: str
    cut: bool
    tokens_in: int | None
    tokens_out: int | None


class OllamaExtractor:
    """Models on this machine, through Ollama's chat endpoint."""

    provider: Provider = 'ollama'
    local = True
    max_scan_pages = MAX_SCAN_PAGES

    def __init__(
        self,
        *,
        model: str,
        host: str,
        timeout_s: float,
        text_model: str | None = None,
        http_client: httpx.Client | None = None,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        cancel: threading.Event | None = None,
    ) -> None:
        self.model = model
        self.text_model = text_model or model
        self._host = host.rstrip('/')
        self._timeout_s = timeout_s
        self._clock = clock
        self._transport = transport  # a client of the copies' own goes over it; None for the real network
        self._cancel = cancel
        # A client given without its transport: a copy's own would not go over it, so `cancellable` refuses.
        self._client_alone = http_client is not None and transport is None
        self._client = http_client if http_client is not None else self._new_client()

    def _new_client(self) -> httpx.Client:
        # No proxy from the environment or the system (one would carry the reading off this PC), and no redirects.
        return httpx.Client(transport=self._transport, trust_env=False, follow_redirects=False)

    def cancellable(self, cancel: threading.Event) -> 'OllamaExtractor':
        """A copy for one call, with a client of its own: `cancel` set stops its call, `close` cuts the client.

        RuntimeError when this one was given a client but not its transport: the copy's would reach the real network.
        """
        if self._client_alone:
            raise RuntimeError(
                'a call of its own needs the transport its client goes over: give OllamaExtractor transport=, '
                'not only http_client='
            )
        return OllamaExtractor(
            model=self.model, text_model=self.text_model, host=self._host, timeout_s=self._timeout_s,
            http_client=self._new_client(), transport=self._transport, clock=self._clock, cancel=cancel,
        )  # fmt: skip

    def close(self) -> None:
        """Close this copy's client: a request on it ends, even one still waiting for its answer to begin."""
        self._client.close()

    def _cancelled(self) -> bool:
        return self._cancel is not None and self._cancel.is_set()

    def check(self, document: ModelDocument) -> None:
        """Refuse, unsent, what the local model can't take."""
        if document.kind == 'pdf':
            raise DocumentRefusedError(PDF_REFUSED)
        pictures = (document.data,) if document.kind == 'image' else document.pages
        if len(pictures) > MAX_SCAN_PAGES:
            raise DocumentRefusedError(
                f'the PDF is {len(pictures)} scanned pages; the local model takes at most {MAX_SCAN_PAGES} at once'
            )
        if any(len(picture) > MAX_IMAGE_BYTES for picture in pictures):
            raise DocumentRefusedError(
                f'the photo is over {MAX_IMAGE_BYTES // (1024 * 1024)} MiB; the local model takes at most that'
            )
        if document.kind == 'text' and document.size > MAX_TEXT_CHARS:
            raise DocumentRefusedError(
                f'the text is over {MAX_TEXT_CHARS:,} characters long, more than the local model can hold: read it '
                'with Claude, or import it a recipe at a time'
            )

    def extract(self, document: ModelDocument) -> ModelReply:
        """Send the document for transcription, or its own task; the reply's text is untrusted until parsed."""
        deadline = self._clock() + self._timeout_s
        if document.task is not None:
            task = document.task
            # A task may have less time than a reading: the step inputs, asked after one (#484).
            limit = min(self._timeout_s, task.timeout_s or self._timeout_s)
            user = {'role': 'user', 'content': f'{document.text}\n\n{task.instruction}'}
            model, answer, stand_in = self._ask_text(
                task.system, user, task.schema, task.max_tokens, self._clock() + limit, limit_s=limit,
                loops=not task.alike_entries,
            )  # fmt: skip
            return self._reply(answer.text, answer, model, note=stand_in)
        return self._read(document, deadline)

    def _read(self, document: ModelDocument, deadline: float) -> ModelReply:
        language, stand_in = document.translate, None
        schema, system = local_reading.schema(language=language), local_reading.SYSTEM_PROMPT
        if document.kind == 'text':  # cleaned and wrapped by document_for
            text = local_reading.typographic_gershayim(document.text)
            user: dict[str, Any] = {
                'role': 'user',
                'content': f'{text}\n\n{local_reading.instruction(language=language)}',
            }
            model, answer, stand_in = self._ask_text(system, user, schema, MAX_TOKENS, deadline)
        else:
            pictures = (document.data,) if document.kind == 'image' else document.pages
            user = {
                'role': 'user',
                'content': local_reading.instruction(language=language, pages=len(pictures)),
                'images': [base64.standard_b64encode(picture).decode('ascii') for picture in pictures],
            }
            model, answer = self.model, self._ask(self.model, system, user, schema, MAX_TOKENS, deadline)
        if answer.cut:
            return self._reply(answer.text, answer, model, note=stand_in)
        try:
            read = local_reading.completed(answer.text, from_image=document.kind != 'text')
        except model_draft.ModelReplyError:
            return self._reply(answer.text, answer, model, note=stand_in)  # the parser says what is wrong with it
        notes, translators = [stand_in], ()
        spoken = local_reading.document_language(read) if language else None
        if spoken is None:
            read.pop('source_language', None)
        else:
            read, said, translators = self._translate(read, spoken, deadline)
            notes += [note for note in said if note != stand_in]
        note = ' '.join(note for note in notes if note) or None
        text = json.dumps(read, ensure_ascii=False)
        return self._reply(text, answer, model, note=note, translated_by=translators)

    def _translate(
        self, read: dict[str, Any], language: str, deadline: float
    ) -> tuple[dict[str, Any], list[str], tuple[str, ...]]:
        """What was read, translated by the text model and checked, with what to tell the cook of it, and the models
        that translated it (none if no translation could be used). A failure on the way leaves the rest as written: the
        reading itself is not lost."""
        items = local_reading.translation_items(read)
        notes: list[str] = []
        answered: list[str] = []
        found, failed = self._translations(items, deadline, notes, answered)
        # What does not hold, such as a step that lost a sentence, is asked for once more, sentence by sentence.
        parts = {} if failed else local_reading.parts_to_ask_again(items, found)
        again: dict[local_reading.Item, str] = {}
        if parts:
            pieces = [part for each in parts.values() for part in each]
            again, failed = self._translations(pieces, deadline, notes, answered)
        whole = local_reading.put_together(parts, again)
        read, kept = local_reading.with_translations(read, items, found, language, by_sentence=whole)
        if failed:
            notes.append(f'The translation stopped: {str(failed).rstrip(".")}.')
        if kept:
            notes.append(
                f'{kept} of {len(items)} texts were left in {language}: their translation was missing or too short, or '
                'did not match in its numbers, units or lines. They are marked as unsure.'
            )
        if kept < len(items):
            notes.append('Only the numbers, units and length of the translation are checked, never its wording.')
        return read, notes, tuple(answered) if kept < len(items) else ()

    def _translations(
        self, items: Sequence[local_reading.Item], deadline: float, notes: list[str], answered: list[str]
    ) -> tuple[dict[local_reading.Item, str], ExtractionFailedError | None]:
        """What the text model says of each piece, unchecked, and the failure that stopped it, if one did. Adds to
        `notes` what the cook must know, and to `answered` each model that gave a translation."""
        found: dict[local_reading.Item, str] = {}
        # An answer whose lines cannot be told apart is asked for once more, in two halves: the same request again would
        # get the same answer.
        waiting = [(batch, True) for batch in local_reading.batches(items)]
        while waiting:
            batch, again = waiting.pop(0)
            content = f'{local_reading.numbered(batch)}\n\n{local_reading.TRANSLATION_INSTRUCTION}'
            try:
                model, answer, stand_in = self._ask_text(
                    local_reading.TRANSLATION_SYSTEM_PROMPT,
                    {'role': 'user', 'content': content},
                    local_reading.TRANSLATION_SCHEMA,
                    MAX_TOKENS,
                    deadline,
                )
            except ExtractionFailedError as exc:
                return found, exc
            if stand_in is not None and stand_in not in notes:
                notes.append(stand_in)
            said = local_reading.read_translations(answer.text, batch)
            if said is not None:
                found |= said
                answered += [model] if model not in answered else []
            elif again and len(batch) > 1:
                middle = len(batch) // 2
                waiting[:0] = [(batch[:middle], False), (batch[middle:], False)]
        return found, None

    def _ask_text(
        self,
        system: str,
        user: dict[str, Any],
        schema: dict[str, Any],
        max_tokens: int,
        deadline: float,
        limit_s: float | None = None,
        *,
        loops: bool = True,
    ) -> tuple[str, _Answer, str | None]:
        """Ask the text model, or the image model if it is not installed: which answered, its answer, and a note."""
        try:
            answer = self._ask(self.text_model, system, user, schema, max_tokens, deadline, limit_s, loops=loops)
            return self.text_model, answer, None
        except _NotInstalled:
            if self.text_model == self.model:
                raise
        answer = self._ask(self.model, system, user, schema, max_tokens, deadline, limit_s, loops=loops)
        note = (
            f'The text model {self.text_model} is not on this PC, so {self.model} read or translated the text instead; '
            f'`ollama pull {self.text_model}` installs it.'
        )
        return self.model, answer, note

    def _reply(
        self, text: str, answer: _Answer, model: str, *, note: str | None, translated_by: tuple[str, ...] = ()
    ) -> ModelReply:
        return ModelReply(
            text=text,
            stop='max_tokens' if answer.cut else 'end',
            model=model,  # the request names it; the server's word for it is not needed
            input_tokens=answer.tokens_in,
            output_tokens=answer.tokens_out,
            note=note,
            translated_by=translated_by,
        )

    def installed(self) -> dict[str, int | None]:
        """The models Ollama has on this PC, by name, and each one's size in bytes if it says. It loads none, and
        answers at once or is taken to be off."""
        try:
            response = self._client.get(f'{self._host}/api/tags', timeout=CHECK_TIMEOUT_S)
            listed = response.json()['models'] if response.status_code == 200 else None
            if not isinstance(listed, list):
                raise ValueError('not a list of models')
            # One that runs on Ollama's own servers is listed too, under any name if it was copied.
            models = cast(list[Any], listed)  # decoded JSON: what each entry is, the reads below check
            here = [model for model in models if not (model.get('remote_host') or model.get('remote_model'))]
            return {
                model['name']: size if type(size := model.get('size')) is int and size > 0 else None
                for model in here
                if isinstance(model['name'], str) and not is_cloud_model(model['name'])
            }
        except httpx.HTTPError as exc:
            raise ExtractionFailedError(
                'unreachable', f'Ollama is not running on this PC ({self._host}): start it, then check again'
            ) from exc
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ExtractionFailedError(
                'failed', f'What answered at {self._host} is not an Ollama that lists its models'
            ) from exc

    # ---- one request ----

    def _ask(
        self,
        model: str,
        system: str,
        user: dict[str, Any],
        schema: dict[str, Any],
        max_tokens: int,
        deadline: float,
        limit_s: float | None = None,
        *,
        loops: bool = True,
    ) -> _Answer:
        """One request's answer, read as it is written, so that one that never ends is given up early. `limit_s` is the
        time the deadline allows, if not the reading's; without `loops`, one that repeats itself is not looked for, as
        a right answer does (`ModelTask.alike_entries`). CallCancelledError once the call is stopped (#584)."""
        if self._cancelled():
            raise CallCancelledError(CANCELLED)
        try:
            return self._ask_once(model, system, user, schema, max_tokens, deadline, limit_s, loops=loops)
        except CallCancelledError:
            raise
        except Exception as exc:
            # Whatever the stop broke on its way (a closed client, an answer cut off) is the stop, not a failure.
            if self._cancelled():
                raise CallCancelledError(CANCELLED) from exc
            raise

    def _ask_once(
        self,
        model: str,
        system: str,
        user: dict[str, Any],
        schema: dict[str, Any],
        max_tokens: int,
        deadline: float,
        limit_s: float | None,
        *,
        loops: bool,
    ) -> _Answer:
        body = {
            'model': model,
            'stream': True,
            'think': False,  # a model that can think aloud first is told not to; one that can't ignores it
            'format': schema,
            'options': {'temperature': 0, 'num_ctx': NUM_CTX, 'num_predict': max_tokens},
            'messages': [{'role': 'system', 'content': system}, user],
        }
        slow = ExtractionFailedError(
            'unreachable',
            f'The local model did not finish within {limit_s or self._timeout_s:g} s; try again, or allow it more time '
            '(RECIPEASY_OLLAMA_TIMEOUT_S)',
        )
        left = deadline - self._clock()
        if left <= 0:
            raise slow
        try:
            with self._client.stream('POST', f'{self._host}/api/chat', json=body, timeout=left) as response:
                if response.status_code != 200:
                    response.read()
                    raise self._refusal(response, model)
                return self._answer(response, deadline, slow, model, loops=loops)
        except httpx.TimeoutException as exc:
            raise slow from exc
        except httpx.HTTPError as exc:
            raise ExtractionFailedError(
                'unreachable', f'The local model could not be reached at {self._host}: is Ollama running?'
            ) from exc

    def _answer(
        self, response: httpx.Response, deadline: float, slow: ExtractionFailedError, model: str, *, loops: bool
    ) -> _Answer:
        parts: list[str] = []
        length = checked = 0
        thought = False
        last: dict[str, Any] = {}
        broken = ExtractionFailedError(
            'failed', "The local model's answer did not arrive whole, so nothing was kept; try again"
        )
        for line in self._lines(response, deadline, slow):
            if self._clock() > deadline:
                raise slow
            if not line.strip():
                continue
            try:
                chunk = json.loads(line)
            except ValueError:
                chunk = None
            if not isinstance(chunk, dict):  # a piece lost could be a digit of an amount
                raise broken
            chunk = cast(dict[str, Any], chunk)  # decoded JSON: an object's keys are strings
            if chunk.get('error'):  # after a 200, an error comes as a line of its own; never shown
                raise ExtractionFailedError('failed', 'The local model stopped with an error; try again')
            message = chunk.get('message')
            said = cast(dict[str, Any], message) if isinstance(message, dict) else {}  # decoded JSON, as the chunk
            content = said.get('content')
            thought = thought or bool(said.get('thinking'))
            if isinstance(content, str):
                parts.append(content)
                length += len(content)
            if chunk.get('done') is True:
                last = chunk
            if loops and length - checked >= 1_000:
                checked = length
                if local_reading.is_looping(''.join(parts)):
                    raise ExtractionFailedError(
                        'failed',
                        'The local model got stuck repeating itself, so nothing was kept. Read it with Claude, or '
                        'import fewer pages at once',
                    )
        if not last:
            raise broken
        text = ''.join(parts)
        cut = last.get('done_reason') == 'length'
        if not text.strip() and (thought or cut):
            raise ExtractionFailedError(
                'failed',
                f'{model} spent its whole answer thinking and wrote nothing: choose a model that can answer without '
                'thinking',
            )
        tokens_in, tokens_out = (
            count if isinstance(count := last.get(name), int) else None for name in ('prompt_eval_count', 'eval_count')
        )
        if (tokens_in or 0) + (tokens_out or 0) >= NUM_CTX:
            # The context filled up: Ollama may have dropped part of the original, and a draft of part of a recipe
            # would pass for the whole of it.
            raise ExtractionFailedError(
                'failed',
                'The original is too long for the local model: it could read only part of it, so nothing '
                'was kept. Read it with Claude, or import it in parts',
            )
        return _Answer(text, cut, tokens_in, tokens_out)

    def _lines(self, response: httpx.Response, deadline: float, slow: ExtractionFailedError) -> Iterator[str]:
        """The answer's lines as they come; `slow` once the deadline passes, even in a wait for the next one.

        httpx limits each wait, not all of them together, so a stall late in an answer could take the whole limit
        again. The lines are read in a thread of their own, given up at the deadline; closing the response ends it.
        """
        lines: queue.Queue[str | Exception | None] = queue.Queue(maxsize=16)
        stopped = threading.Event()

        def put(item: str | Exception | None) -> bool:
            while not stopped.is_set():
                try:
                    lines.put(item, timeout=0.1)
                    return True
                except queue.Full:
                    continue
            return False

        def read() -> None:
            try:
                for line in response.iter_lines():
                    if not put(line):
                        return
                put(None)
            except Exception as exc:  # noqa: BLE001 (raised again where the answer is read)
                put(exc)

        threading.Thread(target=read, name='ollama-answer', daemon=True).start()
        try:
            while True:
                left = max(deadline - self._clock(), 0.001)
                try:
                    # A call that can be stopped looks now and then; one that can't waits out its time at once.
                    item = lines.get(timeout=left if self._cancel is None else min(left, CANCEL_CHECK_S))
                except queue.Empty:
                    if self._cancelled():
                        raise CallCancelledError(CANCELLED) from None
                    if self._cancel is None or self._clock() >= deadline:
                        raise slow from None
                    continue
                if self._cancelled():
                    raise CallCancelledError(CANCELLED)
                if item is None:
                    return
                if isinstance(item, Exception):
                    raise item
                yield item
        finally:
            stopped.set()

    def _refusal(self, response: httpx.Response, model: str) -> ExtractionFailedError:
        """What an answer other than 200 means. Never the body's own words: it decides which one, at most."""
        if response.status_code == 404:
            if 'not found' in _error_of(response):
                return _NotInstalled(
                    'failed',
                    f'The model {model} is not on this PC: choose another in Settings, or run `ollama pull {model}`',
                )
            return ExtractionFailedError(
                'failed',
                f'What answered at {self._host} is not an Ollama that reads chats (HTTP 404): is it Ollama, '
                'and up to date?',
            )
        if response.status_code == 503:
            return ExtractionFailedError('busy', 'The local model is busy with other work; try again in a moment')
        if response.status_code == 413:
            return ExtractionFailedError('failed', 'The original is too large for the local model')
        return ExtractionFailedError('failed', f'The local model refused the request (HTTP {response.status_code})')


def _error_of(response: httpx.Response) -> str:
    """Ollama's `error` field, lower-cased, to tell its answers apart; never shown."""
    try:
        body = response.json()
    except ValueError:
        return ''
    error = cast(dict[str, Any], body).get('error') if isinstance(body, dict) else None  # decoded JSON: keys are str
    return error.lower() if isinstance(error, str) else ''
