"""The local provider (#45, #442): Ollama on this machine, over a mock transport. No network, no Ollama installed."""

import base64
import json
import threading
import time

import httpx
import pytest
from model_fakes import card

from recipeasy.domain import local_reading, model_draft, step_input_reading
from recipeasy.domain.extractor import CallCancelledError, DocumentRefusedError, ExtractionFailedError, ModelDocument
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
    assert body['stream'] is True
    assert body['think'] is False
    assert body['format'] == local_reading.schema(language=False)
    assert 'tools' not in body
    assert body['messages'] == [
        {'role': 'system', 'content': local_reading.SYSTEM_PROMPT},
        {
            'role': 'user',
            'content': local_reading.INSTRUCTION,
            'images': [base64.standard_b64encode(PNG.data).decode('ascii')],
        },
    ]
    assert body['options']['temperature'] == 0
    assert json.loads(out.text)['recipes'][0]['title'] == 'Invented honey cake'
    assert (out.stop, out.model, out.input_tokens, out.output_tokens, out.note) == ('end', 'llava', 812, 240, None)


def test_text_is_sent_as_given_already_inside_its_delimiters():
    recorder = Recorder(reply())
    extractor(recorder).extract(TEXT)
    user = recorder.body()['messages'][1]
    assert user == {'role': 'user', 'content': f'{TEXT.text}\n\n{local_reading.INSTRUCTION}'}


def test_a_reply_cut_at_its_limit_says_so():
    out = extractor(Recorder(reply('{"recipes": [', done_reason='length'))).extract(PNG)
    assert out.stop == 'max_tokens'


def test_a_pdf_is_refused_unsent_with_a_clear_reason():
    recorder = Recorder()
    model = extractor(recorder)
    with pytest.raises(DocumentRefusedError) as refused:
        model.check(ModelDocument('pdf', 'application/pdf', data=b'%PDF-1.7 invented'))
    assert str(refused.value) == 'the local model reads pictures and text, not a PDF as it is'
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
    assert 'did not finish within 120 s' in str(raised.value)


def test_a_model_not_pulled_says_how_to_pull_it():
    missing = httpx.Response(404, json={'error': "model 'llava' not found"})
    with pytest.raises(ExtractionFailedError) as raised:
        extractor(Recorder(missing)).extract(PNG)
    assert raised.value.kind == 'failed'
    assert str(raised.value) == (
        'The model llava is not on this PC: choose another in Settings, or run `ollama pull llava`'
    )


def test_another_error_is_a_failure_without_echoing_the_answer():
    broken = httpx.Response(500, json={'error': 'SECRET-ish internal detail'})
    with pytest.raises(ExtractionFailedError) as raised:
        extractor(Recorder(broken)).extract(PNG)
    assert raised.value.kind == 'failed'
    assert 'SECRET' not in str(raised.value)


def test_an_answer_that_is_not_a_chat_reply_is_a_failure():
    with pytest.raises(ExtractionFailedError, match='did not arrive whole'):
        extractor(Recorder(httpx.Response(200, json={'unexpected': True}))).extract(PNG)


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
    model = build_extractor(Settings(), 'ollama')
    assert (model.provider, model.model, model.local) == ('ollama', 'llava', True)


# From the clean-context review of #216.


def test_a_proxy_in_the_environment_is_never_used(monkeypatch):
    # A system or environment proxy would carry the "local" reading off the machine.
    from recipeasy.config import Settings
    from recipeasy.services.model_extraction import build_extractor

    monkeypatch.setenv('HTTP_PROXY', 'http://proxy.invalid:3128')
    monkeypatch.setenv('ALL_PROXY', 'http://proxy.invalid:3128')
    monkeypatch.setenv('RECIPEASY_EXTRACT_PROVIDER', 'ollama')
    model = build_extractor(Settings(), 'ollama')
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


HEBREW = ModelDocument('text', 'text/plain', text=model_draft.wrap_text('עוגה מומצאת'), translate=True)


def hebrew_card(**changes) -> str:
    """An invented Hebrew card as a model copies it, before anything is translated."""
    return card(
        **{
            'title': 'עוגת דבש מומצאת',
            'ingredient_groups': [{'label': None, 'lines': ['2 כוסות קמח', '3 ביצים', '100 גרם דבש']}],
            'steps': ['לאפות 40 דקות ב-180 מעלות.'],
            'servings_text': None,
            'unsure': [],
        }
        | changes
    )


HEBREW_STARTS = ('עוגת דבש מומצאת', 'קמח', 'ביצים', 'דבש', 'לאפות 40 דקות')


def english(*lines: str, starts=HEBREW_STARTS) -> str:
    """The invented Hebrew card's pieces, translated: each under its number, repeating how it starts."""
    pairs = enumerate(zip(starts, lines, strict=True), 1)
    return json.dumps({'lines': [{'n': n, 'starts': start, 'english': line} for n, (start, line) in pairs]})


NOT_CHECKED = 'Only the numbers, units and length of the translation are checked, never its wording.'


def test_a_hebrew_reading_is_copied_first_then_translated_with_its_amounts_held_back():
    recorder = Recorder(
        reply(hebrew_card()),
        reply(english('Invented honey cake', 'flour', 'eggs', 'honey', 'Bake 40 minutes at 180°.')),
    )
    out = extractor(recorder).extract(HEBREW)
    first, second = recorder.body(0), recorder.body(1)
    assert first['format'] == local_reading.schema(language=True)
    assert first['messages'][0]['content'] == local_reading.SYSTEM_PROMPT  # which says to copy, never to translate
    assert first['messages'][1]['content'].endswith(local_reading.LANGUAGE_INSTRUCTION)
    assert second['format'] == local_reading.TRANSLATION_SCHEMA
    # "2 כוסות" and "100 גרם" are ours to keep; "ביצים" (eggs) is no unit, so only the 3 is held back.
    assert '1: עוגת דבש מומצאת\n2: קמח\n3: ביצים\n4: דבש\n5: לאפות 40 דקות' in second['messages'][1]['content']
    # The same size of context in both, or Ollama would load the model anew between them.
    assert first['options'] == second['options']
    read = json.loads(out.text)
    assert read['source_language'] == 'Hebrew'  # told by its script: the model said nothing
    [recipe] = read['recipes']
    assert recipe['title'] == 'Invented honey cake'
    assert recipe['ingredient_groups'][0]['lines'] == ['2 כוסות flour', '3 eggs', '100 גרם honey']
    assert recipe['steps'] == ['Bake 40 minutes at 180°.']
    assert recipe['unsure'] == [] and out.note == NOT_CHECKED and len(recorder.requests) == 2
    assert (out.model, out.translated_by) == ('llava', ('llava',))


def test_a_translation_that_changes_a_number_is_not_used_and_the_note_says_so():
    recorder = Recorder(
        reply(hebrew_card()),
        reply(english('Invented honey cake', 'flour', 'eggs', 'honey', 'Bake 40 minutes at 350°.')),
        reply(english('Bake 40 minutes at 350°.', starts=HEBREW_STARTS[4:])),  # asked again, and wrong again
    )
    out = extractor(recorder).extract(HEBREW)
    [recipe] = json.loads(out.text)['recipes']
    assert recipe['steps'] == ['לאפות 40 דקות ב-180 מעלות.']
    assert recipe['unsure'] == ['steps.0']
    assert out.note == (
        '1 of 5 texts were left in Hebrew: their translation was missing or too short, or did not match in its '
        f'numbers, units or lines. They are marked as unsure. {NOT_CHECKED}'
    )


MERGED = ('Invented honey cake', 'flour and eggs', 'honey', 'Bake 40 minutes at 180°.')
MERGED_STARTS = ('עוגת דבש מומצאת', 'קמח', 'דבש', 'לאפות 40 דקות')


def test_a_step_whose_translation_lost_a_sentence_is_asked_for_again_sentence_by_sentence():
    card = hebrew_card(steps=['מחממים מחבת על להבה נמוכה. משמנים את המחבת בחמאה מומסת.'])
    starts = (*HEBREW_STARTS[:4], 'מחממים מחבת')
    first = reply(english('Invented honey cake', 'flour', 'eggs', 'honey', 'Heat a pan over low heat.', starts=starts))
    sentences = ('Heat a pan over low heat.', 'Grease the pan with melted butter.')
    recorder = Recorder(reply(card), first, reply(english(*sentences, starts=('מחממים מחבת', 'משמנים את המחבת'))))
    out = extractor(recorder).extract(HEBREW)
    [recipe] = json.loads(out.text)['recipes']
    assert recipe['steps'] == [' '.join(sentences)] and recipe['unsure'] == [] and out.note == NOT_CHECKED
    asked = recorder.body(2)['messages'][1]['content']
    assert '1: מחממים מחבת על להבה נמוכה.\n2: משמנים את המחבת בחמאה מומסת.\n<' in asked  # and nothing else again


def test_a_translation_with_two_lines_merged_is_asked_for_again_in_halves():
    recorder = Recorder(
        reply(hebrew_card()),
        reply(english(*MERGED, starts=MERGED_STARTS)),
        reply(english('Invented honey cake', 'flour', starts=HEBREW_STARTS[:2])),
        reply(english('eggs', 'honey', 'Bake 40 minutes at 180°.', starts=HEBREW_STARTS[2:])),
    )
    out = extractor(recorder).extract(HEBREW)
    [recipe] = json.loads(out.text)['recipes']
    assert recipe['ingredient_groups'][0]['lines'] == ['2 כוסות flour', '3 eggs', '100 גרם honey']
    assert recipe['unsure'] == [] and out.note == NOT_CHECKED
    assert '1: ביצים\n2: דבש' in recorder.body(3)['messages'][1]['content']


def test_one_merged_again_leaves_its_lines_as_written_and_marked():
    bad = reply(english(*MERGED, starts=MERGED_STARTS))
    good = reply(english('Invented honey cake', 'flour', starts=HEBREW_STARTS[:2]))
    out = extractor(
        Recorder(
            reply(hebrew_card()),
            bad,
            good,
            reply(english('eggs', starts=HEBREW_STARTS[2:3])),
            reply('{}'),
            reply('{}'),
            reply('{}'),
        )
    ).extract(HEBREW)
    [recipe] = json.loads(out.text)['recipes']
    assert recipe['ingredient_groups'][0]['lines'] == ['2 כוסות flour', '3 ביצים', '100 גרם דבש']
    assert recipe['unsure'] == ['ingredient_groups.0.lines.1', 'ingredient_groups.0.lines.2', 'steps.0']
    assert out.note.startswith('3 of 5 texts were left in Hebrew')


def test_a_translation_that_fails_keeps_what_was_read():
    recorder = Recorder(reply(hebrew_card()), httpx.Response(503, json={'error': 'busy'}))
    out = extractor(recorder).extract(HEBREW)
    read = json.loads(out.text)
    assert read['recipes'][0]['ingredient_groups'][0]['lines'] == ['2 כוסות קמח', '3 ביצים', '100 גרם דבש']
    assert read['source_language'] is None  # nothing was translated, so nothing says it was
    assert out.translated_by == ()
    assert out.note.startswith('The translation stopped: The local model is busy')


def test_an_english_reading_is_not_translated():
    recorder = Recorder(reply())
    out = extractor(recorder).extract(ModelDocument('text', 'text/plain', text=TEXT.text, translate=True))
    assert len(recorder.requests) == 1 and 'source_language' not in json.loads(out.text)
    assert out.translated_by == ()


def test_with_translation_off_a_hebrew_reading_stays_as_written():
    recorder = Recorder(reply(hebrew_card()))
    out = extractor(recorder).extract(ModelDocument('text', 'text/plain', text=HEBREW.text))
    assert len(recorder.requests) == 1
    assert json.loads(out.text)['recipes'][0]['title'] == 'עוגת דבש מומצאת'


# ---- two models (#442) ----


def test_pictures_go_to_the_image_model_and_text_to_the_text_model():
    answer = reply(english('Invented honey cake', 'flour', 'eggs', 'honey', 'Bake 40 minutes at 180°.'))
    recorder = Recorder(reply(hebrew_card()), answer, reply())
    model = extractor(recorder, text_model='gemma')
    scan = ModelDocument('scan', 'application/pdf', pages=(b'page one', b'page two'), translate=True)
    read = model.extract(scan)
    assert (read.model, read.translated_by) == ('llava', ('gemma',))
    assert model.extract(TEXT).model == 'gemma'
    assert [recorder.body(n)['model'] for n in range(3)] == ['llava', 'gemma', 'gemma']
    user = recorder.body(0)['messages'][1]
    assert user['content'].startswith(local_reading.PAGES_INSTRUCTION)
    assert user['images'] == [base64.b64encode(page).decode() for page in scan.pages]


def test_a_text_model_not_installed_is_stood_in_for_by_the_image_model_and_said():
    missing = httpx.Response(404, json={'error': "model 'gemma' not found"})
    recorder = Recorder(missing, reply())
    out = extractor(recorder, text_model='gemma').extract(TEXT)
    assert [recorder.body(n)['model'] for n in range(2)] == ['gemma', 'llava']
    assert out.model == 'llava'
    assert out.note == (
        'The text model gemma is not on this PC, so llava read or translated the text instead; `ollama pull gemma` '
        'installs it.'
    )


def test_a_translation_the_image_model_stood_in_for_is_said_to_be_its_own():
    missing = httpx.Response(404, json={'error': "model 'gemma' not found"})
    answer = reply(english('Invented honey cake', 'flour', 'eggs', 'honey', 'Bake 40 minutes at 180°.'))
    recorder = Recorder(reply(hebrew_card()), missing, answer)
    photo = ModelDocument('image', 'image/png', data=PNG.data, translate=True)
    out = extractor(recorder, text_model='gemma').extract(photo)
    assert [recorder.body(n)['model'] for n in range(3)] == ['llava', 'gemma', 'llava']
    assert (out.model, out.translated_by) == ('llava', ('llava',))


def test_a_translation_none_of_which_could_be_used_names_no_translator():
    # Every piece still in Hebrew, then asked for once more in the same words.
    same = ('עוגת דבש מומצאת', 'קמח', 'ביצים', 'דבש', 'לאפות 40 דקות ב-180 מעלות.')
    recorder = Recorder(reply(hebrew_card()), *[reply(english(*same)) for _ in range(9)])
    out = extractor(recorder, text_model='gemma').extract(HEBREW)
    assert json.loads(out.text)['source_language'] is None
    assert out.translated_by == ()


def test_an_image_model_not_installed_is_never_stood_in_for():
    # A text model may not see pictures, or see them too small to read amounts.
    missing = httpx.Response(404, json={'error': "model 'llava' not found"})
    recorder = Recorder(missing)
    with pytest.raises(ExtractionFailedError, match='ollama pull llava'):
        extractor(recorder, text_model='gemma').extract(PNG)
    assert len(recorder.requests) == 1


# ---- answers that go wrong (#442) ----


def stream(*chunks: dict) -> httpx.Response:
    return httpx.Response(200, content=b''.join(json.dumps(chunk).encode() + b'\n' for chunk in chunks))


def said(content: str, **extra) -> dict:
    return {'message': {'role': 'assistant', 'content': content}, 'done': False} | extra


def test_the_answer_is_put_together_from_the_pieces_it_comes_in():
    text = card()
    last = {'done': True, 'done_reason': 'stop', 'prompt_eval_count': 5, 'eval_count': 7}
    out = extractor(Recorder(stream(said(text[:40]), said(text[40:]), last))).extract(PNG)
    assert json.loads(out.text)['recipes'][0]['title'] == 'Invented honey cake'
    assert (out.input_tokens, out.output_tokens) == (5, 7)


def test_an_answer_that_repeats_itself_is_given_up_long_before_its_limit():
    sent = []

    def endless():
        for n in range(100_000):
            sent.append(n)
            yield json.dumps(said(f'"{n} g invented flour, sifted twice", ')).encode() + b'\n'

    with pytest.raises(ExtractionFailedError, match='stuck repeating itself') as caught:
        extractor(Recorder(httpx.Response(200, content=endless()))).extract(PNG)
    assert caught.value.kind == 'failed'
    assert len(sent) < 1_000


def test_an_answer_of_thinking_alone_is_an_error_naming_the_model():
    thinking = {'message': {'role': 'assistant', 'content': '', 'thinking': 'Let me see'}, 'done': False}
    cut = {'message': {'role': 'assistant', 'content': ''}, 'done': True, 'done_reason': 'length'}
    for chunks in ((thinking, cut), (cut,), (thinking, cut | {'done_reason': 'stop'})):
        with pytest.raises(ExtractionFailedError, match='llava spent its whole answer thinking'):
            extractor(Recorder(stream(*chunks))).extract(PNG)


def test_an_error_in_the_middle_of_an_answer_is_a_failure_without_its_words():
    with pytest.raises(ExtractionFailedError) as caught:
        extractor(Recorder(stream(said('{"recipes"'), {'error': 'SECRET internal'}))).extract(PNG)
    assert caught.value.kind == 'failed' and 'SECRET' not in str(caught.value)


def test_the_time_limit_is_for_the_whole_reading():
    # 120 s in all: 50 s go by at each look at the clock, so the answer runs out of time among its pieces.
    now = iter(range(0, 10_000, 50))
    chunks = [said('{"recipes": [')] * 10
    with pytest.raises(ExtractionFailedError, match='did not finish within 120 s'):
        extractor(Recorder(stream(*chunks)), clock=lambda: float(next(now))).extract(PNG)


def test_a_stall_late_in_an_answer_cannot_take_the_time_limit_again():
    # httpx limits each wait on its own. Here the answer starts, then says nothing more for far longer than the limit.
    over = threading.Event()

    def stalls():
        yield json.dumps(said('{"recipes": [')).encode() + b'\n'
        over.wait(20)

    client = httpx.Client(transport=httpx.MockTransport(Recorder(httpx.Response(200, content=stalls()))))
    model = OllamaExtractor(model='llava', host='http://127.0.0.1:11434', timeout_s=0.5, http_client=client)
    start = time.monotonic()
    try:
        with pytest.raises(ExtractionFailedError, match='did not finish within 0.5 s'):
            model.extract(PNG)
        assert time.monotonic() - start < 10
    finally:
        over.set()


def test_an_answer_with_a_line_lost_or_no_end_is_a_failure():
    # "25 g" with its 5 lost is 2 g.
    end = json.dumps({'done': True, 'done_reason': 'stop'})
    first, second = json.dumps(said('{"recipes": "2')), json.dumps(said('5 g"}'))
    for lines in ((first, second[:20], end), (first, '[]', end), (first, second)):
        answer = httpx.Response(200, content='\n'.join(lines).encode())
        with pytest.raises(ExtractionFailedError, match='did not arrive whole') as caught:
            extractor(Recorder(answer)).extract(PNG)
        assert caught.value.kind == 'failed'


@pytest.mark.parametrize('name', ['invented:cloud', 'invented:120b-cloud', 'Invented:120B-Cloud', 'you/invented:cloud'])
@pytest.mark.parametrize('setting', ['RECIPEASY_OLLAMA_MODEL', 'RECIPEASY_OLLAMA_TEXT_MODEL'])
def test_a_model_on_ollama_s_own_servers_is_refused(name, setting, monkeypatch):
    # Asked at the local address, Ollama sends what such a model reads to its servers.
    from pydantic import ValidationError

    from recipeasy.config import Settings

    monkeypatch.setenv(setting, name)
    with pytest.raises(ValidationError, match='not on this PC'):
        Settings()


def test_a_model_here_with_cloud_in_its_name_is_not_refused(monkeypatch):
    from recipeasy.config import Settings

    monkeypatch.setenv('RECIPEASY_OLLAMA_MODEL', 'cloudy:7b')
    assert Settings().ollama_model == 'cloudy:7b'


def test_a_scan_of_too_many_pages_is_refused_unsent():
    model = extractor(Recorder())
    model.check(ModelDocument('scan', 'application/pdf', pages=(b'x',) * 10))
    with pytest.raises(DocumentRefusedError, match='11 scanned pages; the local model takes at most 10'):
        model.check(ModelDocument('scan', 'application/pdf', pages=(b'x',) * 11))


def test_both_models_and_the_time_limit_come_from_the_settings(monkeypatch):
    from recipeasy.config import Settings
    from recipeasy.services.model_extraction import build_extractor

    monkeypatch.setenv('RECIPEASY_EXTRACT_PROVIDER', 'ollama')
    model = build_extractor(Settings(), 'ollama')
    assert (model.model, model.text_model, model._timeout_s) == ('qwen2.5vl:7b', 'gemma3:12b', 1800)
    monkeypatch.setenv('RECIPEASY_OLLAMA_MODEL', 'one-for-both')
    monkeypatch.setenv('RECIPEASY_OLLAMA_TEXT_MODEL', 'one-for-both')
    monkeypatch.setenv('RECIPEASY_OLLAMA_TIMEOUT_S', '3600')
    model = build_extractor(Settings(), 'ollama')
    assert (model.model, model.text_model, model._timeout_s) == ('one-for-both', 'one-for-both', 3600)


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


def test_a_full_batch_of_type_tags_written_out_line_by_line_is_read_whole():
    # Thirty recipes, one tag each, set out with two spaces as models often write JSON: every entry is like the one
    # before but for its numbers, as a right answer is. 2 054 characters, sent a few at a time as Ollama does.
    text = json.dumps({'suggestions': [{'recipe': n, 'tags': [7 + n]} for n in range(1, 31)]}, indent=2)
    pieces = [said(text[at : at + 8]) for at in range(0, len(text), 8)]
    last = {'done': True, 'done_reason': 'stop', 'prompt_eval_count': 3_000, 'eval_count': 700}
    document = ModelDocument('text', 'text/plain', text='<document>\n{}\n</document>', task=TASK)
    out = extractor(Recorder(stream(*pieces, last))).extract(document)
    assert (out.text, out.stop) == (text, 'end')
    assert len(json.loads(out.text)['suggestions']) == 30


def test_a_reading_that_lists_the_same_line_over_and_over_is_still_given_up():
    # What a tag task may write is no loop; the same shape in a transcription still is one.
    text = json.dumps({'recipes': [{'lines': [f'{n} g invented flour' for n in range(1, 400)]}]}, indent=2)
    pieces = [said(text[at : at + 8]) for at in range(0, len(text), 8)]
    with pytest.raises(ExtractionFailedError, match='stuck repeating itself'):
        extractor(Recorder(stream(*pieces, {'done': True, 'done_reason': 'stop'}))).extract(TEXT)


def test_a_task_whose_entries_are_not_alike_still_gives_up_a_reply_that_repeats_itself():
    # The step inputs (#484) are no list of alike entries: their reply going round is given up as a reading's is.
    entry = {'step': 'S1', 'starts_new': False, 'uses': [{'id': 'L1', 'fraction': None, 'evidence': ''}]}
    text = json.dumps({'steps': [entry] * 200, 'unused': []}, indent=2)
    pieces = [said(text[at : at + 8]) for at in range(0, len(text), 8)]
    document = ModelDocument(
        'text', 'text/plain', text='<document>\nS1: Bake.\n</document>', task=step_input_reading.TASK
    )
    assert not step_input_reading.TASK.alike_entries
    with pytest.raises(ExtractionFailedError, match='stuck repeating itself'):
        extractor(Recorder(stream(*pieces, {'done': True, 'done_reason': 'stop'}))).extract(document)


# ---- which models are here (#442) ----


def tags(*models: dict | str) -> httpx.Response:
    listed = [model if isinstance(model, dict) else {'name': model} for model in models]
    return httpx.Response(200, json={'models': listed})


def test_the_models_on_this_pc_are_listed_without_loading_one():
    recorder = Recorder(tags({'name': 'invented-eyes:7b', 'size': 6_000_000_000}, 'invented-words:latest'))
    assert extractor(recorder).installed() == {'invented-eyes:7b': 6_000_000_000, 'invented-words:latest': None}
    [request] = recorder.requests
    assert (request.method, str(request.url)) == ('GET', 'http://127.0.0.1:11434/api/tags')


def test_a_model_on_ollama_s_own_servers_is_not_among_them_under_any_name():
    copied = {'name': 'looks-local:7b', 'remote_model': 'invented:120b', 'remote_host': 'https://ollama.example:443'}
    assert extractor(Recorder(tags('invented:120b-cloud', copied, {'name': 'here:7b', 'size': 'big'}))).installed() == {
        'here:7b': None
    }


@pytest.mark.parametrize(
    ('answer', 'said'),
    [
        (httpx.ConnectError('refused'), 'Ollama is not running on this PC'),
        (httpx.ReadTimeout('slow'), 'Ollama is not running on this PC'),
        (httpx.Response(200, text='<html>'), 'not an Ollama that lists its models'),
        (httpx.Response(200, json={'models': ['a']}), 'not an Ollama that lists its models'),
        (httpx.Response(404, json={}), 'not an Ollama that lists its models'),
    ],
)
def test_no_list_of_models_is_a_failure_in_plain_words(answer, said):
    with pytest.raises(ExtractionFailedError, match=said):
        extractor(Recorder(answer)).installed()


def test_a_task_with_its_own_time_limit_is_given_up_at_it():
    # A task may have less time than a reading (the step inputs, #484): here 60 s of the reading's 120, with 25 s
    # going by at each look at the clock.
    from dataclasses import replace

    from recipeasy.domain import step_input_reading

    task = replace(step_input_reading.TASK, timeout_s=60)
    document = ModelDocument('text', 'text/plain', text='<document>\nS1: Bake.\n</document>', task=task)
    now = iter(range(0, 100_000, 25))
    chunks = [said('{"steps": [')] * 10
    with pytest.raises(ExtractionFailedError, match='did not finish within 60 s'):
        extractor(Recorder(stream(*chunks)), clock=lambda: float(next(now))).extract(document)


# ---- a call stopped while it runs (#584) ----

TAGS_DOC = ModelDocument('text', 'text/plain', text='<document>\n{"tags": [], "recipes": []}\n</document>', task=TASK)


class Closing(httpx.MockTransport):
    """A mock transport that says when the client over it is closed, as a real one drops its connections then."""

    def __init__(self, handler):
        super().__init__(handler)
        self.closed = threading.Event()

    def close(self) -> None:
        self.closed.set()


class Stalling(httpx.SyncByteStream):
    """An answer that starts, then says nothing more until it is closed."""

    def __init__(self):
        self.closed = threading.Event()

    def __iter__(self):
        yield json.dumps(said('{"suggestions": [')).encode() + b'\n'
        self.closed.wait(20)

    def close(self) -> None:
        self.closed.set()


def stop_soon(model: OllamaExtractor, cancel: threading.Event, after: threading.Event) -> threading.Thread:
    """Stop the call as a run's Stop does, once `after` is set: the event, then the client closed."""

    def stop():
        assert after.wait(10)
        cancel.set()
        model.close()

    thread = threading.Thread(target=stop, daemon=True)
    thread.start()
    return thread


def test_a_call_stopped_mid_answer_raises_cancelled_and_closes_the_answer():
    answer = Stalling()
    asked = threading.Event()

    def handler(request):
        asked.set()
        return httpx.Response(200, stream=answer)

    base = OllamaExtractor(model='llava', host='http://127.0.0.1:11434', timeout_s=60, transport=Closing(handler))
    cancel = threading.Event()
    model = base.cancellable(cancel)
    stop_soon(model, cancel, asked)
    start = time.monotonic()
    with pytest.raises(CallCancelledError):
        model.extract(TAGS_DOC)
    assert time.monotonic() - start < 5  # at once, not at the 60 s limit
    assert answer.closed.wait(5)  # Ollama sees the answer dropped, and stops generating


def test_a_call_stopped_before_its_answer_begins_raises_cancelled_when_its_client_is_closed():
    # Ollama still reading the prompt: no answer has begun, so there is nothing to close but the connection.
    asked = threading.Event()
    transport = None

    def handler(request):
        asked.set()
        assert transport.closed.wait(10), 'the client was never closed'
        raise httpx.ReadError('connection closed', request=request)  # as a dropped connection answers

    transport = Closing(handler)
    base = OllamaExtractor(model='llava', host='http://127.0.0.1:11434', timeout_s=60, transport=transport)
    cancel = threading.Event()
    model = base.cancellable(cancel)
    stop_soon(model, cancel, asked)
    with pytest.raises(CallCancelledError):
        model.extract(TAGS_DOC)
    assert not base._client.is_closed  # only the call's own client: the reader's stays for the next


def test_a_call_of_its_own_refuses_a_client_given_without_its_transport():
    # The copy's client would go over the real network, to 127.0.0.1:11434: a test that gave only a client is told.
    base = OllamaExtractor(
        model='llava', host='http://127.0.0.1:11434', timeout_s=60, http_client=httpx.Client(transport=Closing(None))
    )
    with pytest.raises(RuntimeError, match='transport='):
        base.cancellable(threading.Event())


def test_a_call_already_stopped_sends_nothing():
    recorder = Recorder()
    cancel = threading.Event()
    cancel.set()
    model = OllamaExtractor(
        model='llava', host='http://127.0.0.1:11434', timeout_s=120, transport=httpx.MockTransport(recorder)
    ).cancellable(cancel)
    with pytest.raises(CallCancelledError):
        model.extract(TAGS_DOC)
    assert recorder.requests == []
