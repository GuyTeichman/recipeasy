"""Claude is out of credits: the cook has the model on this PC read a card, then makes it the default (#442)."""

import json
import re

from PIL import Image
from playwright.sync_api import Page, expect

CARD = {
    'kind': 'recipe',
    'variant_of': None,
    'title': 'Invented honey cake',
    'description': None,
    'yield_text': None,
    'servings_text': None,
    'work_time_min': None,
    'total_time_min': None,
    'tin_size': None,
    'ingredient_groups': [{'label': None, 'lines': ['250 g flour', '100 g honey']}],
    'steps': ['Bake for 30 minutes.'],
    'notes': None,
    'changes': [],
    'starts_before_document': False,
    'continues_after_document': False,
    'unsure': [],
    'step_uses': [],
}


def test_a_card_claude_cannot_read_is_read_on_this_pc_when_the_cook_says_so(page: Page, start, tmp_path):
    reply, photo = tmp_path / 'reply.json', tmp_path / 'card.png'
    reply.write_text(json.dumps({'recipes': [CARD], 'source_language': None}), encoding='utf-8')
    Image.new('RGB', (300, 400), '#efe6d8').save(photo)
    server = start(model_reply=reply, claude_default=True)
    with photo.open('rb') as file:
        job = server.api.post('/api/imports/file', files={'file': ('card.png', file, 'image/png')}).json()

    page.goto(f'{server.url}/imports/{job["id"]}')
    page.get_by_role('button', name='Read with Claude').click()
    expect(page.get_by_role('alert')).to_contain_text('out of credits')
    expect(page.get_by_role('alert')).to_contain_text('The model on this PC can do it instead')
    assert server.api.get(f'/api/imports/{job["id"]}').json()['draft'] is None  # nothing was read unasked

    page.get_by_role('button', name='Read with the local model').click()
    expect(page.get_by_role('button', name='Read again with the local model')).to_be_visible(timeout=20_000)
    draft = server.api.get(f'/api/imports/{job["id"]}').json()['draft']
    assert (draft['title'], [line['quantity'] for line in draft['lines']]) == ('Invented honey cake', [250, 100])
    read_by = page.get_by_role('region', name='What needs you').get_by_text('Read by qwen2.5vl:7b on this PC:')
    expect(read_by).to_be_visible()

    page.goto(f'{server.url}/settings')
    heading = page.get_by_role('heading', name='Reading imports with a model', level=3)
    section = page.locator('.settings-row').filter(has=heading)
    expect(section).to_contain_text('Claude this month: $0.00 of $20.00.')
    section.get_by_role('radio', name=re.compile('A model on this PC')).click()
    expect(section.get_by_role('radio', name=re.compile('A model on this PC'))).to_be_checked()
    section.get_by_label('On this PC, pictures and scans are read by').select_option('invented:7b')
    expect(section).to_contain_text('invented:7b for pictures and gemma3:12b for text')
    page.reload()
    expect(section.get_by_role('radio', name=re.compile('A model on this PC'))).to_be_checked()
    assert [r['model'] for r in server.api.get('/api/readers').json()['readers']] == ['invented:7b', 'claude-opus-5-5']


def test_a_reading_that_ends_after_the_connection_dropped_is_shown(page: Page, start, tmp_path):
    """The server goes on with it and stores the draft; the page, never answered, finds it by itself."""
    reply, photo = tmp_path / 'reply.json', tmp_path / 'card.png'
    reply.write_text(json.dumps({'recipes': [CARD], 'source_language': None}), encoding='utf-8')
    Image.new('RGB', (300, 400), '#efe6d8').save(photo)
    server = start(model_reply=reply, claude_default=True)
    with photo.open('rb') as file:
        job = server.api.post('/api/imports/file', files={'file': ('card.png', file, 'image/png')}).json()

    def drop(route):
        assert route.fetch().ok
        route.abort('connectionreset')

    page.route('**/extract?*', drop)
    page.goto(f'{server.url}/imports/{job["id"]}')
    page.get_by_role('button', name='Read with the local model').click()
    expect(page.get_by_label('Title')).to_have_value('Invented honey cake', timeout=20_000)
    expect(page.get_by_text('Could not read it')).to_have_count(0)
    summary = page.get_by_role('region', name='What needs you')
    expect(summary).to_contain_text('Read by qwen2.5vl:7b on this PC:')
    page.reload()
    expect(page.get_by_label('Title')).to_have_value('Invented honey cake')


def test_a_draft_kept_over_a_newer_reading_is_not_given_that_models_name(page: Page, start, tmp_path):
    """Typed in while another window had the import read again: kept, it is no draft of that reading (#465)."""
    reply, photo = tmp_path / 'reply.json', tmp_path / 'card.png'
    reply.write_text(json.dumps({'recipes': [CARD], 'source_language': None}), encoding='utf-8')
    Image.new('RGB', (300, 400), '#efe6d8').save(photo)
    server = start(model_reply=reply)
    with photo.open('rb') as file:
        job = server.api.post('/api/imports/file', files={'file': ('card.png', file, 'image/png')}).json()
    path = f'/api/imports/{job["id"]}'
    summary = page.get_by_role('region', name='What needs you')

    # Typed by hand first, then kept by "Keep for later"; a reading ends elsewhere.
    page.goto(f'{server.url}/imports/{job["id"]}')
    title = page.get_by_label('Title')
    title.fill('Typed by hand')
    server.api.post(f'{path}/extract?reader=ollama').raise_for_status()
    page.get_by_role('button', name='Keep for later').click()
    notice = page.get_by_role('alert').filter(has_text='A model has read this import since you opened it')
    notice.get_by_role('button', name='Keep what is here').click()
    expect(page.get_by_text('Progress saved.')).to_be_visible()
    page.reload()
    expect(title).to_have_value('Typed by hand')
    expect(summary).to_be_visible()
    expect(summary).to_contain_text('Compare it with the original before you save.')
    expect(summary).not_to_contain_text(re.compile('read|qwen', re.IGNORECASE))  # nobody but the cook wrote it
    assert server.api.get(path).json()['read_by'] is None

    # Read again, it is named; an edit of that draft keeps the name.
    server.api.post(f'{path}/extract?reader=ollama&replace=true').raise_for_status()
    page.reload()
    expect(summary).to_contain_text('Read by qwen2.5vl:7b on this PC:')
    title.fill('Invented honey loaf')
    page.get_by_role('button', name='Keep for later').click()
    expect(page.get_by_text('Progress saved.')).to_be_visible()
    page.reload()
    expect(title).to_have_value('Invented honey loaf')
    expect(summary).to_contain_text('Read by qwen2.5vl:7b on this PC:')


def test_a_long_model_name_wraps_on_a_phone(page: Page, start, tmp_path):
    """One word as long as a model's name may be: the page is no wider for it (#462)."""
    reply, photo = tmp_path / 'reply.json', tmp_path / 'card.png'
    reply.write_text(json.dumps({'recipes': [CARD], 'source_language': None}), encoding='utf-8')
    Image.new('RGB', (300, 400), '#efe6d8').save(photo)
    server = start(model_reply=reply)
    with photo.open('rb') as file:
        job = server.api.post('/api/imports/file', files={'file': ('card.png', file, 'image/png')}).json()
    server.api.post(f'/api/imports/{job["id"]}/extract?reader=ollama').raise_for_status()
    name = 'invented' * 25

    def renamed(route):
        response = route.fetch()
        read = response.json()
        assert read['read_by'] == {'provider': 'ollama', 'model': 'qwen2.5vl:7b', 'translated_by': []}
        read['read_by']['model'] = name
        route.fulfill(response=response, json=read)

    page.route(f'**/api/imports/{job["id"]}', renamed)
    page.goto(f'{server.url}/imports/{job["id"]}')
    expect(page.get_by_role('region', name='What needs you')).to_contain_text(f'Read by {name} on this PC:')
    assert page.evaluate('document.documentElement.scrollWidth') == 390
