"""Claude is out of credits, so the cook has the model on this PC read the import instead (#442), and saves the recipe.

Both providers are the real ones over mock transports. The app must say why Claude failed, read nothing by itself with
the other, charge nothing, and save what the cook reviewed.
"""

import io

import httpx2
import pytest
from flows import EGG, FLOUR, form_line, get, ok, post, put, review_body
from model_fakes import NO_RECIPE, card
from PIL import Image
from reader_fakes import OUT_OF_CREDITS, Pc
from test_anthropic_provider import message

from recipeasy import batch_cli, db
from recipeasy.main import create_app


@pytest.fixture
def pc(monkeypatch):
    return Pc(monkeypatch)


@pytest.fixture
def app(data_dir, monkeypatch, pc):
    monkeypatch.setenv('RECIPEASY_EXTRACT_PROVIDER', 'anthropic')
    return create_app(data_dir=data_dir)


def drawn() -> bytes:
    picture = io.BytesIO()
    Image.new('RGB', (600, 800), 'white').save(picture, 'PNG')
    return picture.getvalue()


def photographed(client) -> str:
    files = {'file': ('invented.png', drawn(), 'image/png')}
    return client.post('/api/imports/file', files=files).json()['id']


def test_an_import_claude_could_not_read_is_read_on_this_pc_when_asked_and_saved(client, pc):
    pc.claude = OUT_OF_CREDITS
    lines = [{'label': None, 'lines': ['250 g flour', '2 eggs']}]
    pc.reply = card(title='Invented flat cake', ingredient_groups=lines, steps=['Bake for 30 minutes.'])
    job = photographed(client)

    failed = client.post(f'/api/imports/{job}/extract?reader=anthropic')
    assert (failed.status_code, failed.json()['code']) == (502, 'model_auth')
    untouched = get(client, f'/api/imports/{job}')
    assert pc.read_by == [] and untouched['draft'] is None and untouched['read_by'] is None

    claude, local = get(client, '/api/readers')['readers']
    assert (claude['provider'], local['provider'], local['problem']) == ('anthropic', 'ollama', None)
    read = post(client, f'/api/imports/{job}/extract?reader=ollama', None, status=200)
    draft = read['draft']
    assert read['read_by'] == {'provider': 'ollama', 'model': 'qwen2.5vl:7b', 'translated_by': []}
    assert pc.read_by == ['qwen2.5vl:7b']
    assert [(line['quantity'], line['name']) for line in draft['lines']] == [(250, 'flour'), (2, 'eggs')]
    assert get(client, '/api/model-usage')['month_spent_usd'] == 0

    flour, eggs = draft['lines']
    body = review_body(draft, [form_line(flour, ingredient_id=FLOUR), form_line(eggs, ingredient_id=EGG)])
    recipe = post(client, f'/api/imports/{job}/save', body)
    saved = get(client, f'/api/recipes/{recipe["id"]}')
    assert saved['title'] == 'Invented flat cake'
    assert [(line['quantity'], line['unit']) for line in saved['lines']] == [(250, 'g'), (2, None)]
    assert [step['text'] for step in saved['steps']] == ['Bake for 30 minutes.']

    # Made the default, it is the reader the next import is offered first.
    put(client, '/api/readers', {'reader': 'ollama'})
    second = post(client, '/api/imports/text', {'text': 'Invented scones\n200 g flour\nBake.'})
    reader = second['extraction']['provider']
    assert reader == 'ollama'
    post(client, f'/api/imports/{second["id"]}/extract?reader={reader}&replace=true', None, status=200)
    assert pc.read_by == ['qwen2.5vl:7b', 'gemma3:12b']


def test_an_import_names_the_model_that_read_its_draft_until_another_reading_replaces_it(client, pc):
    """#462: what was used, not what is set; a reading that leaves no draft changes nothing."""
    job = photographed(client)
    pc.reply = card(title='Invented flat cake')
    post(client, f'/api/imports/{job}/extract?reader=ollama', None, status=200)
    local = {'provider': 'ollama', 'model': 'qwen2.5vl:7b', 'translated_by': []}

    # Another model chosen since has read nothing yet.
    put(client, '/api/readers', {'image_model': 'invented:latest'})
    assert get(client, f'/api/imports/{job}')['read_by'] == local

    again = f'/api/imports/{job}/extract?reader=anthropic&replace=true'
    pc.claude = OUT_OF_CREDITS
    assert client.post(again).status_code == 502
    assert get(client, f'/api/imports/{job}')['read_by'] == local
    pc.claude = httpx2.Response(200, json=message(NO_RECIPE))
    kept = post(client, again, None, status=200)
    assert (kept['model_outcome'], kept['draft']['title'], kept['read_by']) == (
        'no_recipe',
        'Invented flat cake',
        local,
    )

    # Claude's answer names the model that gave it, here not the one asked.
    pc.claude = httpx2.Response(200, json=message(card(title='Invented tall cake'), model='claude-invented-1'))
    replaced = post(client, again, None, status=200)
    assert replaced['draft']['title'] == 'Invented tall cake'
    claude = {'provider': 'anthropic', 'model': 'claude-invented-1', 'translated_by': []}
    assert replaced['read_by'] == claude

    # Kept with what the cook changes, and read back the same.
    put(client, f'/api/imports/{job}/draft', replaced['draft'] | {'title': 'Invented wide cake'})
    assert get(client, f'/api/imports/{job}')['read_by'] == claude


def test_a_batch_run_records_its_reader_too(client, data_dir, tmp_path, pc):
    db.open_database(data_dir).close()
    cards = tmp_path / 'cards'
    cards.mkdir()
    (cards / 'flat-cake.png').write_bytes(drawn())
    out = io.StringIO()
    args = ['--folder', str(cards), '--extract', '--reader', 'local', '--data-dir', str(data_dir)]
    assert batch_cli.main(args, out=out) == 0, out.getvalue()
    [listed] = get(client, '/api/imports')
    job = get(client, f'/api/imports/{listed["id"]}')
    assert job['draft']['title'] == 'Invented honey cake'
    assert job['read_by'] == {'provider': 'ollama', 'model': 'qwen2.5vl:7b', 'translated_by': []}


def kept_over(client, job: str, opened: dict, title: str) -> dict:
    """What "Keep what is here" does (#465): the draft as opened, retitled, over the stored one; then the import."""
    now = get(client, f'/api/imports/{job}')
    path = f'/api/imports/{job}/draft'
    params = {'updated_at': now['updated_at'], 'model_read_at': opened['model_read_at'] or ''}
    draft = (opened['draft'] or {}) | {'title': title}
    ok(client.put(path, params=params, json=draft))
    return get(client, f'/api/imports/{job}')


def test_a_draft_kept_over_a_newer_reading_does_not_take_that_models_name(client, pc):
    job = photographed(client)
    empty = get(client, f'/api/imports/{job}')
    pc.reply = card(title='Invented flat cake')
    read = post(client, f'/api/imports/{job}/extract?reader=ollama', None, status=200)
    local = {'provider': 'ollama', 'model': 'qwen2.5vl:7b', 'translated_by': []}
    again = f'/api/imports/{job}/extract?reader=anthropic&replace=true'

    # Only edited in another window since: it is still the draft the model on this PC read.
    put(client, f'/api/imports/{job}/draft', read['draft'] | {'title': 'Typed in another window'})
    kept = kept_over(client, job, read, 'Typed here')
    assert (kept['draft']['title'], kept['read_by']) == ('Typed here', local)

    # Read by Claude since: neither its name, nor a guess at another.
    pc.claude = httpx2.Response(200, json=message(card(title='Invented tall cake')))
    claudes = post(client, again, None, status=200)
    assert claudes['read_by']['provider'] == 'anthropic'
    kept = kept_over(client, job, read, 'Typed here too')
    assert (kept['draft']['title'], kept['read_by']) == ('Typed here too', None)
    assert kept['model_read_at'] == claudes['model_read_at']  # when it was last read stays known
    # The next edit goes on from that, and names nobody either.
    assert kept_over(client, job, kept, 'Typed after')['read_by'] is None

    # Another reading names itself again; what was typed before any reading was read by none.
    assert post(client, again, None, status=200)['read_by']['provider'] == 'anthropic'
    assert kept_over(client, job, empty, 'Typed by hand')['read_by'] is None


def test_a_save_that_does_not_say_its_reading_changes_no_name(client, pc):
    job = photographed(client)
    pc.reply = card(title='Invented flat cake')
    read = post(client, f'/api/imports/{job}/extract?reader=ollama', None, status=200)
    stored = put(client, f'/api/imports/{job}/draft', read['draft'] | {'title': 'Typed'})
    assert stored['read_by'] == read['read_by']
