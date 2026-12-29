"""Both readers as the app has them (#442), over mock transports: Ollama on this PC, and Claude's API. No network."""

import json

import httpx
import httpx2
from model_fakes import card

from recipeasy.config import Settings
from recipeasy.domain import step_input_reading
from recipeasy.domain.extractor import Extractor
from recipeasy.providers.ollama import OllamaExtractor
from recipeasy.services import model_extraction, readers

SIZES = {'gemma3:12b': {'size': 8_149_190_253}}
KEY = 'sk-ant-invented-test-key-0000'
OUT_OF_CREDITS = httpx2.Response(402, json={'type': 'error', 'error': {'type': 'billing_error', 'message': 'echo'}})


class Pc:
    """This PC and Claude's API: what each answers, and every request each was sent."""

    def __init__(self, monkeypatch) -> None:
        self.models: list[str] | None = ['qwen2.5vl:7b', 'gemma3:12b', 'invented:latest']  # None: Ollama is off
        self.key: str | None = KEY
        self.claude: httpx2.Response = httpx2.Response(500)
        self.reply = card()
        self.ollama_asked: list[httpx.Request] = []
        self.claude_asked: list[httpx2.Request] = []
        monkeypatch.setattr(readers, 'build_extractor', self._build)

    def _build(self, settings: Settings, provider: str) -> Extractor:
        if provider == 'ollama':
            return OllamaExtractor(
                model=settings.ollama_model,
                text_model=settings.ollama_text_model,
                host=settings.ollama_host,
                timeout_s=60,
                transport=httpx.MockTransport(self._ollama),  # a tag run's call has a client of its own (#584)
            )
        made = model_extraction.build_extractor(settings, 'anthropic')
        made._api_key = self.key  # noqa: SLF001
        made._http_client = httpx2.Client(transport=httpx2.MockTransport(self._claude))  # noqa: SLF001
        return made

    def _ollama(self, request: httpx.Request) -> httpx.Response:
        self.ollama_asked.append(request)
        if self.models is None:
            raise httpx.ConnectError('refused', request=request)
        if request.url.path == '/api/tags':
            return httpx.Response(200, json={'models': [{'name': name} | SIZES.get(name, {}) for name in self.models]})
        if (asked := json.loads(request.content)['model']) not in self.models:
            return httpx.Response(404, json={'error': f"model '{asked}' not found"})
        # Asked what each step uses (#484): no step uses anything, so the rules' suggestions stand.
        reply = json.dumps({'steps': [], 'unused': []}) if _steps_asked(request) else self.reply
        chunk = {'message': {'content': reply}, 'done': True, 'done_reason': 'stop'}
        return httpx.Response(200, content=json.dumps(chunk).encode())

    def _claude(self, request: httpx2.Request) -> httpx2.Response:
        self.claude_asked.append(request)
        if request.url.path.endswith('/count_tokens'):
            return httpx2.Response(200, json={'input_tokens': 1_000})
        return self.claude

    @property
    def checks(self) -> int:
        """How often Ollama was asked which models it has."""
        return sum(request.url.path == '/api/tags' for request in self.ollama_asked)

    @property
    def read_by(self) -> list[str]:
        """The model of each reading Ollama was asked for."""
        chats = [r for r in self.ollama_asked if r.url.path == '/api/chat' and not _steps_asked(r)]
        return [json.loads(request.content)['model'] for request in chats]

    @property
    def steps_asked_of(self) -> list[str]:
        """The model Ollama was asked of what each step uses, after each reading (#484)."""
        chats = [r for r in self.ollama_asked if r.url.path == '/api/chat' and _steps_asked(r)]
        return [json.loads(request.content)['model'] for request in chats]


def _steps_asked(request: httpx.Request) -> bool:
    return json.loads(request.content)['messages'][0]['content'] == step_input_reading.SYSTEM_PROMPT
