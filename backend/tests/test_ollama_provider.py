"""The local provider (#45): Ollama on this machine, over a mock transport. No network, no Ollama installed."""

import base64
import json

import httpx
import pytest
from model_fakes import card

from recipeasy.domain import model_draft
from recipeasy.domain.extractor import DocumentRefusedError, ExtractionFailedError, ModelDocument
from recipeasy.domain.tag_suggestion import TASK
from recipeasy.providers.ollama import MAX_IMAGE_BYTES, OllamaExtractor

PNG = ModelDocument('image', 'image/png', data=b'\x89PNG invented card')
TEXT = ModelDocument('text', 'text/plain', text=model_draft.wrap_text('Invented flapjacks\n200 g oats'))


class Recorder:
    """Answers each request with the next response, and keeps what was sent."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.responses.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def body(self, index=0) -> dict:
        return json.loads(self.requests[index].content)


def reply(content=None, done_reason='stop', **extra) -> httpx.Response:
    body = {
        'model': 'llava',
        'message': {'role': 'assistant', 'content': card() if content is None else content},
        'done': True,
        'done_reason': done_reason,
        'prompt_eval_count': 812,
        'eval_count': 240,
    } | extra
    return httpx.Response(200, json=body)


def extractor(recorder, **kwargs) -> OllamaExtractor:
    client = httpx.Client(transport=httpx.MockTransport(recorder))
    return OllamaExtractor(model='llava', host='http://127.0.0.1:11434', timeout_s=120, http_client=client, **kwargs)


def test_it_is_local_and_free():
    model = extractor(Recorder())
    assert (model.provider, model.model, model.local) == ('ollama', 'llava', True)


def test_a_photo_is_sent_with_the_fixed_prompt_and_schema_and_no_tools():
    recorder = Recorder(reply())
    out = extractor(recorder).extract(PNG)
    request = recorder.requests[0]
    assert (request.method, str(request.url)) == ('POST', 'http://127.0.0.1:11434/api/chat')
    body = recorder.body()
    assert body['model'] == 'llava'
    assert body['stream'] is False
    assert body['format'] == model_draft.OUTPUT_SCHEMA
    assert 'tools' not in body
    assert body['messages'] == [
        {'role': 'system', 'content': model_draft.SYSTEM_PROMPT},
        {
            'role': 'user',
            'content': model_draft.USER_INSTRUCTION,
            'images': [base64.standard_b64encode(PNG.data).decode('ascii')],
        },
    ]
    assert body['options']['temperature'] == 0
    assert (out.text, out.stop, out.model, out.input_tokens, out.output_tokens) == (card(), 'end', 'llava', 812, 240)


def test_text_is_sent_as_given_already_inside_its_delimiters():
    recorder = Recorder(reply())
    extractor(recorder).extract(TEXT)
    user = recorder.body()['messages'][1]
    assert user == {'role': 'user', 'content': f'{TEXT.text}\n\n{model_draft.USER_INSTRUCTION}'}


def test_a_reply_cut_at_its_limit_says_so():
    out = extractor(Recorder(reply('{"recipes": [', done_reason='length'))).extract(PNG)
    assert out.stop == 'max_tokens'


def test_a_pdf_is_refused_unsent_with_a_clear_reason():
    recorder = Recorder()
    model = extractor(recorder)
    with pytest.raises(DocumentRefusedError) as refused:
        model.check(ModelDocument('pdf', 'application/pdf', data=b'%PDF-1.7 invented'))
    assert str(refused.value) == (
        'the local model reads photos and text, not PDFs: read a PDF with Claude (RECIPEASY_EXTRACT_PROVIDER='
        'anthropic), or import a photo of each page'
    )
    assert recorder.requests == []


def test_a_photo_over_the_size_cap_is_refused_unsent():
    with pytest.raises(DocumentRefusedError, match='MiB'):
        extractor(Recorder()).check(ModelDocument('image', 'image/png', data=b'x' * (MAX_IMAGE_BYTES + 1)))


def test_ollama_not_running_is_unreachable_in_plain_words():
    recorder = Recorder(httpx.ConnectError('refused'))
    with pytest.raises(ExtractionFailedError) as raised:
        extractor(recorder).extract(PNG)
    assert raised.value.kind == 'unreachable'
    assert str(raised.value) == 'The local model could not be reached at http://127.0.0.1:11434: is Ollama running?'


def test_a_slow_model_times_out_as_unreachable():
    with pytest.raises(ExtractionFailedError) as raised:
        extractor(Recorder(httpx.ReadTimeout('slow'))).extract(PNG)
    assert raised.value.kind == 'unreachable'
    assert 'did not answer within 120 s' in str(raised.value)


def test_a_model_not_pulled_says_how_to_pull_it():
    missing = httpx.Response(404, json={'error': "model 'llava' not found"})
    with pytest.raises(ExtractionFailedError) as raised:
        extractor(Recorder(missing)).extract(PNG)
    assert raised.value.kind == 'failed'
    assert str(raised.value) == 'The model llava is not on this PC: run `ollama pull llava`'


def test_another_error_is_a_failure_without_echoing_the_answer():
    broken = httpx.Response(500, json={'error': 'SECRET-ish internal detail'})
    with pytest.raises(ExtractionFailedError) as raised:
        extractor(Recorder(broken)).extract(PNG)
    assert raised.value.kind == 'failed'
    assert 'SECRET' not in str(raised.value)


def test_an_answer_that_is_not_a_chat_reply_is_kept_as_unreadable_text():
    out = extractor(Recorder(httpx.Response(200, json={'unexpected': True}))).extract(PNG)
    assert out.text == '' and out.stop == 'end'


@pytest.mark.parametrize('host', ['http://192.168.1.20:11434', 'http://ollama.example.test:11434', 'file:///x'])
def test_the_host_must_be_this_machine(host, monkeypatch):
    from pydantic import ValidationError

    from recipeasy.config import Settings

    monkeypatch.setenv('RECIPEASY_EXTRACT_PROVIDER', 'ollama')
    monkeypatch.setenv('RECIPEASY_OLLAMA_HOST', host)
    with pytest.raises(ValidationError, match='this machine'):
        Settings()


@pytest.mark.parametrize('host', ['http://127.0.0.1:11434', 'http://localhost:11500', 'http://[::1]:11434'])
def test_a_loopback_host_is_taken(host, monkeypatch):
    from recipeasy.config import Settings
    from recipeasy.services.model_extraction import build_extractor

    monkeypatch.setenv('RECIPEASY_EXTRACT_PROVIDER', 'ollama')
    monkeypatch.setenv('RECIPEASY_OLLAMA_HOST', host)
    monkeypatch.setenv('RECIPEASY_OLLAMA_MODEL', 'llava')
    model = build_extractor(Settings())
    assert (model.provider, model.model, model.local) == ('ollama', 'llava', True)


# From the clean-context review of #216.


def test_a_proxy_in_the_environment_is_never_used(monkeypatch):
    # A system or environment proxy would carry the "local" reading off the machine.
    from recipeasy.config import Settings
    from recipeasy.services.model_extraction import build_extractor

    monkeypatch.setenv('HTTP_PROXY', 'http://proxy.invalid:3128')
    monkeypatch.setenv('ALL_PROXY', 'http://proxy.invalid:3128')
    monkeypatch.setenv('RECIPEASY_EXTRACT_PROVIDER', 'ollama')
    model = build_extractor(Settings())
    client = model._client
    assert client.trust_env is False
    assert client.follow_redirects is False
    # No proxy is mounted: the request goes straight to the address given.
    assert client._transport_for_url(httpx.URL('http://127.0.0.1:11434/api/chat')) is client._transport


def test_the_context_is_set_and_the_reply_limited_so_both_fit():
    recorder = Recorder(reply())
    extractor(recorder).extract(TEXT)
    options = recorder.body()['options']
    # 32 768 tokens of context: 8 000 for the reply, the rest for the prompt and the document.
    assert options == {'temperature': 0, 'num_ctx': 32768, 'num_predict': 8000}


def test_text_over_what_the_context_holds_is_refused_unsent():
    # 40 000 characters, at 2 a token or more, is at most 20 000 tokens: with the ~2 000-token prompt and the
    # 8 000-token reply, under 32 768.
    recorder = Recorder()
    model = extractor(recorder)
    model.check(ModelDocument('text', 'text/plain', text='x' * 40_000))
    with pytest.raises(DocumentRefusedError, match='40,000 characters'):
        model.check(ModelDocument('text', 'text/plain', text='x' * 40_001))
    assert recorder.requests == []


def test_a_full_context_means_part_was_cut_and_nothing_is_kept():
    # Ollama drops what overflows its context without an error: a reading that filled it may have missed some.
    full = reply(prompt_eval_count=30_000, eval_count=2_768)
    with pytest.raises(ExtractionFailedError, match='too long for the local model') as caught:
        extractor(Recorder(full)).extract(TEXT)
    assert caught.value.kind == 'failed'
    room = reply(prompt_eval_count=24_000, eval_count=2_000)
    assert extractor(Recorder(room)).extract(TEXT).stop == 'end'


def test_a_404_without_a_missing_model_is_not_blamed_on_the_model():
    answer = httpx.Response(404, text='404 page not found')
    with pytest.raises(ExtractionFailedError) as caught:
        extractor(Recorder(answer)).extract(PNG)
    assert 'ollama pull' not in str(caught.value)
    assert 'http://127.0.0.1:11434' in str(caught.value) and 'Ollama' in str(caught.value)
    assert 'page not found' not in str(caught.value)


def test_a_busy_ollama_is_busy():
    with pytest.raises(ExtractionFailedError) as caught:
        extractor(Recorder(httpx.Response(503, json={'error': 'server busy'}))).extract(PNG)
    assert caught.value.kind == 'busy'
    assert 'server busy' not in str(caught.value)


def test_too_large_says_so():
    with pytest.raises(ExtractionFailedError, match='too large for the local model'):
        extractor(Recorder(httpx.Response(413, json={'error': 'x'}))).extract(PNG)


def test_the_model_named_is_the_one_asked_for_not_the_server_s_word():
    assert extractor(Recorder(reply(model='something else'))).extract(PNG).model == 'llava'


@pytest.mark.parametrize(
    'host',
    [
        'http://127.0.0.1@evil.test:11434',
        'http://0.0.0.0:11434',
        'http://127.0.0.2:11434',
        'ftp://127.0.0.1:11434',
        'http://evil@127.0.0.1:11434',
        'http://127.0.0.1:99999',
        'http://127.0.0.1:11434/sub',
        'http://127.0.0.1:11434?x=1',
        'http://127.0.0.1:11434#x',
    ],
)
def test_the_host_is_a_plain_address_on_this_machine(host, monkeypatch):
    from pydantic import ValidationError

    from recipeasy.config import Settings

    monkeypatch.setenv('RECIPEASY_OLLAMA_HOST', host)
    with pytest.raises(ValidationError, match='this machine'):
        Settings()


@pytest.mark.parametrize(
    ('host', 'kept'),
    [
        ('http://LOCALHOST:11434/', 'http://localhost:11434'),
        ('https://127.0.0.1', 'https://127.0.0.1'),
        ('http://[::1]:11500', 'http://[::1]:11500'),
    ],
)
def test_the_host_is_kept_plain(host, kept, monkeypatch):
    from recipeasy.config import Settings

    monkeypatch.setenv('RECIPEASY_OLLAMA_HOST', host)
    assert Settings().ollama_host == kept


# ---- translated into English (#294) ----


def test_a_translating_reading_is_sent_under_the_translating_prompt_and_schema():
    recorder = Recorder(reply())
    extractor(recorder).extract(ModelDocument('text', 'text/plain', text=TEXT.text, translate=True))
    body = recorder.body()
    assert body['format'] == model_draft.TRANSLATING_OUTPUT_SCHEMA
    assert body['messages'] == [
        {'role': 'system', 'content': model_draft.TRANSLATING_SYSTEM_PROMPT},
        {'role': 'user', 'content': f'{TEXT.text}\n\n{model_draft.TRANSLATING_USER_INSTRUCTION}'},
    ]


def test_a_task_goes_with_its_own_prompt_schema_and_reply_limit():
    recorder = Recorder(reply('{"suggestions": []}'))
    document = ModelDocument('text', 'text/plain', text='<document>\n{}\n</document>', task=TASK)
    assert extractor(recorder).extract(document).text == '{"suggestions": []}'
    body = recorder.body()
    assert body['format'] == TASK.schema
    assert body['options']['num_predict'] == 4_000
    assert body['messages'] == [
        {'role': 'system', 'content': TASK.system},
        {'role': 'user', 'content': f'{document.text}\n\n{TASK.instruction}'},
    ]
