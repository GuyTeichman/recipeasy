"""Claude is out of credits, so the cook has the model on this PC read the import instead (#442), and saves the recipe.

Both providers are the real ones over mock transports. The app must say why Claude failed, read nothing by itself with
the other, charge nothing, and save what the cook reviewed.
"""

import io

import pytest
from flows import EGG, FLOUR, form_line, get, post, put, review_body
from model_fakes import card
from PIL import Image
from reader_fakes import OUT_OF_CREDITS, Pc

from recipeasy.main import create_app


@pytest.fixture
def pc(monkeypatch):
    return Pc(monkeypatch)


@pytest.fixture
def app(data_dir, monkeypatch, pc):
    monkeypatch.setenv('RECIPEASY_EXTRACT_PROVIDER', 'anthropic')
    return create_app(data_dir=data_dir)


def test_an_import_claude_could_not_read_is_read_on_this_pc_when_asked_and_saved(client, pc):
    pc.claude = OUT_OF_CREDITS
    lines = [{'label': None, 'lines': ['250 g flour', '2 eggs']}]
    pc.reply = card(title='Invented flat cake', ingredient_groups=lines, steps=['Bake for 30 minutes.'])
    picture = io.BytesIO()
    Image.new('RGB', (600, 800), 'white').save(picture, 'PNG')
    files = {'file': ('invented.png', picture.getvalue(), 'image/png')}
    job = client.post('/api/imports/file', files=files).json()['id']

    failed = client.post(f'/api/imports/{job}/extract?reader=anthropic')
    assert (failed.status_code, failed.json()['code']) == (502, 'model_auth')
    assert pc.read_by == [] and get(client, f'/api/imports/{job}')['draft'] is None

    claude, local = get(client, '/api/readers')['readers']
    assert (claude['provider'], local['provider'], local['problem']) == ('anthropic', 'ollama', None)
    draft = post(client, f'/api/imports/{job}/extract?reader=ollama', None, status=200)['draft']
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
