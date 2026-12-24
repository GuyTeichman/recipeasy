"""Choosing between Claude and the models on this PC (#442), through the API; both are mocked at their HTTP client."""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from reader_fakes import OUT_OF_CREDITS, Pc

from recipeasy.main import create_app
from recipeasy.services.readers import Readers

EYES, WORDS, CLAUDE = 'qwen2.5vl:7b', 'gemma3:12b', 'claude-opus-5-5'


@pytest.fixture
def pc(monkeypatch, tmp_path):
    for name in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_PROFILE'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('ANTHROPIC_CONFIG_DIR', str(tmp_path / 'nobody'))
    return Pc(monkeypatch)


@pytest.fixture
def provider():
    return 'anthropic'


@pytest.fixture
def app(data_dir, monkeypatch, provider, pc):
    monkeypatch.setenv('RECIPEASY_EXTRACT_PROVIDER', provider)
    return create_app(data_dir=data_dir)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def listed(client, **params) -> list[dict]:
    response = client.get('/api/readers', params=params)
    assert response.status_code == 200, response.text
    return response.json()['readers']


def choose(client, reader='anthropic', image_model=EYES, text_model=WORDS):
    return client.put('/api/readers', json={'reader': reader, 'image_model': image_model, 'text_model': text_model})


def photo(client) -> str:
    out = io.BytesIO()
    Image.new('RGB', (64, 48), 'white').save(out, 'PNG')
    response = client.post('/api/imports/file', files={'file': ('card.png', out.getvalue(), 'image/png')})
    assert response.status_code == 201, response.text
    return response.json()['id']


def test_both_readers_are_listed_the_default_first(client):
    claude, local = listed(client)
    assert claude == {
        'provider': 'anthropic', 'model': CLAUDE, 'text_model': None, 'local': False, 'default': True,
        'problem': None, 'note': None,
    }  # fmt: skip
    assert local == {
        'provider': 'ollama', 'model': EYES, 'text_model': WORDS, 'local': True, 'default': False,
        'problem': None, 'note': None,
    }  # fmt: skip


@pytest.mark.parametrize('provider', ['ollama'])
def test_the_server_s_own_choice_is_the_default(client):
    assert [(reader['provider'], reader['default']) for reader in listed(client)] == [
        ('ollama', True),
        ('anthropic', False),
    ]
    job = client.get(f'/api/imports/{photo(client)}').json()
    assert job['extraction']['provider'] == 'ollama'


@pytest.mark.parametrize('provider', ['none'])
def test_none_turns_both_off_and_nothing_is_asked(client, pc):
    assert client.get('/api/readers').json() == {'readers': [], 'installed': None}
    job = photo(client)
    for response in (
        choose(client),
        client.post(f'/api/imports/{job}/extract', params={'reader': 'ollama'}),
        client.get(f'/api/imports/{job}/extract/estimate', params={'reader': 'anthropic'}),
    ):
        assert (response.status_code, response.json()['code']) == (503, 'extraction_off')
    assert (pc.ollama_asked, pc.claude_asked) == ([], [])


def test_one_that_cannot_be_used_says_why_and_the_other_stays(client, pc):
    pc.models = None
    claude, local = listed(client)
    assert claude['problem'] is None
    assert local['problem'].startswith('Ollama is not running on this PC')
    pc.models = [WORDS]
    assert '`ollama pull qwen2.5vl:7b`' in listed(client, fresh=True)[1]['problem']
    pc.models = [EYES]  # it reads pictures, and does the other's work
    [_, local] = listed(client, fresh=True)
    assert (local['problem'], local['note']) == (
        None,
        f'The text model {WORDS} is not on this PC, so {EYES} does its work',
    )


def test_claude_without_credentials_says_so_and_nothing_is_sent(client, pc):
    pc.key = None
    claude, local = listed(client)
    assert 'ant auth login' in claude['problem'] and local['problem'] is None
    assert pc.claude_asked == []


def test_what_was_found_holds_for_a_while_and_other_pages_never_ask(data_dir, conn, pc):
    from recipeasy.config import Settings

    now = [100.0]
    readers = Readers(Settings(extract_provider='ollama'), clock=lambda: now[0])
    readers.all(conn)
    now[0] = 129.0
    readers.all(conn)
    assert pc.checks == 1
    now[0] = 131.0  # 30 s are over
    readers.all(conn)
    assert pc.checks == 2
    readers.all(conn, fresh=True)
    assert pc.checks == 3


def test_opening_imports_or_settings_figures_asks_nobody(client, pc):
    job = photo(client)
    client.get(f'/api/imports/{job}')
    client.get('/api/imports')
    client.get('/api/model-usage')
    assert (pc.ollama_asked, pc.claude_asked) == ([], [])


def test_an_import_is_read_by_the_reader_asked_for(client, pc):
    job = photo(client)
    out = client.post(f'/api/imports/{job}/extract', params={'reader': 'ollama'})
    assert out.status_code == 200, out.text
    assert out.json()['draft']['title'] == 'Invented honey cake'
    assert (pc.read_by, pc.claude_asked) == ([EYES], [])
    assert client.get('/api/readers').json()['readers'][0]['provider'] == 'anthropic'  # the default is as it was


def test_out_of_credits_is_said_costs_nothing_and_is_never_read_by_the_other_unasked(client, pc):
    pc.claude = OUT_OF_CREDITS
    job = photo(client)
    failed = client.post(f'/api/imports/{job}/extract')
    assert (failed.status_code, failed.json()['code']) == (502, 'model_auth')
    assert 'out of credits' in failed.json()['detail']
    assert pc.read_by == []
    usage = client.get('/api/model-usage').json()
    assert usage['month_spent_usd'] == 0
    assert client.get(f'/api/imports/{job}').json()['draft'] is None


def test_the_estimate_is_for_the_reader_asked_for(client):
    path = f'/api/imports/{photo(client)}/extract/estimate'
    assert client.get(path).json()['likely_usd'] > 0
    assert client.get(path, params={'reader': 'ollama'}).json()['likely_usd'] is None
    tags = '/api/tag-suggestions/estimate'
    assert client.get(tags).json()['model'] == CLAUDE
    assert client.get(tags, params={'reader': 'ollama'}).json()['model'] == WORDS


def test_an_unknown_reader_is_refused(client):
    job = photo(client)
    assert client.post(f'/api/imports/{job}/extract', params={'reader': 'other'}).status_code == 422
    assert choose(client, reader='other').status_code == 422


def test_a_choice_holds_and_the_next_reading_follows_it(client, pc, data_dir):
    chosen = choose(client, 'ollama', image_model='invented:latest')
    assert chosen.status_code == 200, chosen.text
    first = chosen.json()['readers'][0]
    assert (first['provider'], first['model'], first['text_model']) == ('ollama', 'invented:latest', WORDS)
    client.post(f'/api/imports/{photo(client)}/extract')
    assert pc.read_by == ['invented:latest']
    with TestClient(create_app(data_dir=data_dir)) as restarted:
        assert listed(restarted)[0]['model'] == 'invented:latest'


def test_the_server_s_own_values_are_stored_as_no_choice(client, data_dir, monkeypatch):
    choose(client, 'ollama', image_model='invented:latest')
    choose(client, 'anthropic')  # back to what the server says
    monkeypatch.setenv('RECIPEASY_EXTRACT_PROVIDER', 'ollama')
    monkeypatch.setenv('RECIPEASY_OLLAMA_MODEL', 'another:7b')
    with TestClient(create_app(data_dir=data_dir)) as later:
        assert (listed(later)[0]['provider'], listed(later)[0]['model']) == ('ollama', 'another:7b')


def test_a_model_not_on_this_pc_is_refused_and_nothing_is_stored(client, pc):
    for name in ('missing:7b', 'invented:120b-cloud'):
        pc.models = [EYES, WORDS, 'invented:120b-cloud']
        refused = choose(client, 'ollama', text_model=name)
        assert refused.status_code == 422 and name in refused.text
    assert listed(client)[0]['provider'] == 'anthropic'


def test_the_default_can_change_while_ollama_is_off_if_the_models_stay(client, pc):
    pc.models = None
    assert choose(client, 'ollama').status_code == 200
    assert choose(client, 'ollama', image_model='invented:latest').status_code == 422


def test_the_models_on_this_pc_are_offered_by_name(client):
    assert client.get('/api/readers').json()['installed'] == [
        {'name': 'gemma3:12b', 'size_gb': 8.1},
        {'name': 'invented:latest', 'size_gb': None},
        {'name': 'qwen2.5vl:7b', 'size_gb': None},
    ]


def test_an_export_leaves_the_choice_out(client):
    # It says what is installed on this PC; a restore on another would name models it does not have.
    choose(client, 'ollama', image_model='invented:latest')
    exported = client.get('/api/export')
    assert exported.status_code == 200
    assert b'invented:latest' not in exported.content and b'local_image_model' not in exported.content


def test_a_local_default_still_shows_what_claude_cost_this_month(client):
    choose(client, 'ollama')
    usage = client.get('/api/model-usage').json()
    assert (usage['provider'], usage['month_spent_usd'], usage['monthly_cap_usd']) == ('ollama', 0, 20)
