"""The local provider (#45): a model served by Ollama on this machine, reading one document under a fixed prompt.

What is sent, to `http://127.0.0.1:11434` or another address on this machine (config.py refuses any other): a photo
as an image, or text as `document_for` cleaned and wrapped it in `<document>` delimiters; with
`model_draft.system_prompt` as the system message and `model_draft.output_schema` as the required output (Ollama's
structured `format`), each translating into English or not as the document says (#294); or, for a document with a
`ModelTask` (#288), that task's prompt, schema and shorter reply limit. No tools. Nothing leaves the machine,
and nothing is charged, so no cost caps apply: a time limit and size caps do instead. A PDF is refused: Ollama's
vision models read images, and turning a PDF into page images would mean rendering an untrusted file here.

The HTTP client is injected, so tests drive this over a mock transport and never reach the network.
"""

import base64
from typing import Any

import httpx

from recipeasy.domain import model_draft
from recipeasy.domain.extractor import DocumentRefusedError, ExtractionFailedError, ModelDocument, ModelReply

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # as a photo upload may be (photos.MAX_PHOTO_BYTES); a larger stored one is refused
# Ollama's default context is 4 096 tokens on most PCs, and it drops what overflows without an error: ask for enough
# room, and keep the document and the reply inside it. A recipe's reply is a few thousand tokens.
NUM_CTX = 32_768
MAX_TOKENS = 8_000
MAX_TEXT_CHARS = (
    40_000  # at 2 characters a token or more: at most 20 000 tokens, with the prompt and reply under NUM_CTX
)

PDF_REFUSED = (
    'the local model reads photos and text, not PDFs: read a PDF with Claude (RECIPEASY_EXTRACT_PROVIDER=anthropic), '
    'or import a photo of each page'
)


class OllamaExtractor:
    """A model on this machine, through Ollama's chat endpoint."""

    provider = 'ollama'
    local = True

    def __init__(self, *, model: str, host: str, timeout_s: float, http_client: httpx.Client | None = None) -> None:
        self.model = model
        self._host = host.rstrip('/')
        self._timeout_s = timeout_s
        # No proxy from the environment or the system (one would carry the reading off this PC), and no redirects.
        self._client = http_client if http_client is not None else httpx.Client(trust_env=False, follow_redirects=False)

    def check(self, document: ModelDocument) -> None:
        """Refuse, unsent, what the local model can't take."""
        if document.kind == 'pdf':
            raise DocumentRefusedError(PDF_REFUSED)
        if document.kind == 'image' and document.size > MAX_IMAGE_BYTES:
            raise DocumentRefusedError(
                f'the photo is over {MAX_IMAGE_BYTES // (1024 * 1024)} MiB; the local model takes at most that'
            )
        if document.kind == 'text' and document.size > MAX_TEXT_CHARS:
            raise DocumentRefusedError(f'the text is over {MAX_TEXT_CHARS:,} characters long')

    def _request(self, document: ModelDocument) -> dict[str, Any]:
        task = document.task
        system = task.system if task else model_draft.system_prompt(translate=document.translate)
        instruction = task.instruction if task else model_draft.user_instruction(translate=document.translate)
        schema = task.schema if task else model_draft.output_schema(translate=document.translate)
        max_tokens = task.max_tokens if task else MAX_TOKENS
        if document.kind == 'text':  # cleaned and wrapped by document_for
            user: dict[str, Any] = {'role': 'user', 'content': f'{document.text}\n\n{instruction}'}
        else:
            image = base64.standard_b64encode(document.data).decode('ascii')
            user = {'role': 'user', 'content': instruction, 'images': [image]}
        return {
            'model': self.model,
            'stream': False,
            'format': schema,
            'options': {'temperature': 0, 'num_ctx': NUM_CTX, 'num_predict': max_tokens},
            'messages': [{'role': 'system', 'content': system}, user],
        }

    def extract(self, document: ModelDocument) -> ModelReply:
        """Send the document for transcription, or its own task; the reply's text is untrusted until parsed."""
        try:
            response = self._client.post(
                f'{self._host}/api/chat', json=self._request(document), timeout=self._timeout_s
            )
        except httpx.TimeoutException as exc:
            raise ExtractionFailedError(
                'unreachable', f'The local model did not answer within {self._timeout_s:g} s; try again'
            ) from exc
        except httpx.HTTPError as exc:
            raise ExtractionFailedError(
                'unreachable', f'The local model could not be reached at {self._host}: is Ollama running?'
            ) from exc
        # Never the body's own words in a message: it decides which one, at most.
        if response.status_code == 404:
            if 'not found' in _error_of(response):
                raise ExtractionFailedError(
                    'failed', f'The model {self.model} is not on this PC: run `ollama pull {self.model}`'
                )
            raise ExtractionFailedError(
                'failed',
                f'What answered at {self._host} is not an Ollama that reads chats (HTTP 404): is it Ollama, '
                'and up to date?',
            )
        if response.status_code == 503:
            raise ExtractionFailedError('busy', 'The local model is busy with other work; try again in a moment')
        if response.status_code == 413:
            raise ExtractionFailedError('failed', 'The original is too large for the local model')
        if response.status_code != 200:
            raise ExtractionFailedError('failed', f'The local model refused the request (HTTP {response.status_code})')
        try:
            body = response.json()
        except ValueError:
            body = {}
        message = body.get('message') if isinstance(body, dict) else None
        content = message.get('content') if isinstance(message, dict) else None
        text = content if isinstance(content, str) else ''
        counted = (body.get('prompt_eval_count'), body.get('eval_count')) if isinstance(body, dict) else (None, None)
        tokens_in = counted[0] if isinstance(counted[0], int) else None
        tokens_out = counted[1] if isinstance(counted[1], int) else None
        if (tokens_in or 0) + (tokens_out or 0) >= NUM_CTX:
            # The context filled up: Ollama may have dropped part of the original, and a draft of part of a recipe
            # would pass for the whole of it.
            raise ExtractionFailedError(
                'failed',
                'The original is too long for the local model: it could read only part of it, so nothing '
                'was kept. Read it with Claude, or import it in parts',
            )
        return ModelReply(
            text=text,
            stop='max_tokens' if isinstance(body, dict) and body.get('done_reason') == 'length' else 'end',
            model=self.model,  # the request names it; the server's word for it is not needed
            input_tokens=tokens_in,
            output_tokens=tokens_out,
        )


def _error_of(response: httpx.Response) -> str:
    """Ollama's `error` field, lower-cased, to tell its answers apart; never shown."""
    try:
        body = response.json()
    except ValueError:
        return ''
    error = body.get('error') if isinstance(body, dict) else None
    return error.lower() if isinstance(error, str) else ''
