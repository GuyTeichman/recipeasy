"""The local provider (#45): a model served by Ollama on this machine, reading one document under a fixed prompt.

What is sent, to `http://127.0.0.1:11434` or another address on this machine (config.py refuses any other): a photo
as an image, or text as `document_for` cleaned and wrapped it in `<document>` delimiters; with
`model_draft.SYSTEM_PROMPT` as the system message and `model_draft.OUTPUT_SCHEMA` as the required output (Ollama's
structured `format`). No tools. Nothing leaves the machine, and nothing is charged, so no cost caps apply: a time
limit and size caps do instead. A PDF is refused: Ollama's vision models read images, and turning a PDF into page
images would mean rendering an untrusted file here.

The HTTP client is injected, so tests drive this over a mock transport and never reach the network.
"""

import base64
from typing import Any

import httpx

from recipeasy.domain import model_draft
from recipeasy.domain.extractor import DocumentRefusedError, ExtractionFailedError, ModelDocument, ModelReply

MAX_IMAGE_BYTES = 10 * 1024 * 1024  # what the import keeps of a photo at most
MAX_TEXT_CHARS = 200_000
MAX_TOKENS = 16_000  # the most the reply may be, as for the cloud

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
        self._client = http_client if http_client is not None else httpx.Client()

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
        if document.kind == 'text':  # cleaned and wrapped by document_for
            user: dict[str, Any] = {'role': 'user', 'content': f'{document.text}\n\n{model_draft.USER_INSTRUCTION}'}
        else:
            image = base64.standard_b64encode(document.data).decode('ascii')
            user = {'role': 'user', 'content': model_draft.USER_INSTRUCTION, 'images': [image]}
        return {
            'model': self.model,
            'stream': False,
            'format': model_draft.OUTPUT_SCHEMA,
            'options': {'temperature': 0, 'num_predict': MAX_TOKENS},
            'messages': [{'role': 'system', 'content': model_draft.SYSTEM_PROMPT}, user],
        }

    def extract(self, document: ModelDocument) -> ModelReply:
        """Send the document for transcription; the reply's text is untrusted until parsed."""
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
        if response.status_code == 404:
            # Never the body's own words: only that the model is missing, and how to fetch it.
            raise ExtractionFailedError(
                'failed', f'The model {self.model} is not on this PC: run `ollama pull {self.model}`'
            )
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
        return ModelReply(
            text=text,
            stop='max_tokens' if isinstance(body, dict) and body.get('done_reason') == 'length' else 'end',
            model=body.get('model') if isinstance(body, dict) and isinstance(body.get('model'), str) else self.model,
            input_tokens=counted[0] if isinstance(counted[0], int) else None,
            output_tokens=counted[1] if isinstance(counted[1], int) else None,
        )
