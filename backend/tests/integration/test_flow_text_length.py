"""A recipe's title and a variant's name hold at most 50 characters, and its other free text has caps of its own
(#365): typed, imported, and stored before the cap."""

import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from flows import EGG, form_line, get, ok, post, put, replace_body, review_body, serve_page

from recipeasy.main import create_app

FIFTY = 'Invented three-layer caramelised hazelnut meringue'
LONG = FIFTY + 's with cream'  # 62
HEBREW = 'עוגה ' * 9 + 'עוגות'


def test_the_samples_are_as_long_as_they_say():
    assert (len(FIFTY), len(LONG), len(HEBREW)) == (50, 62, 50)


def refused(client, method, path, body, loc):
    detail = method(client, path, body, status=422)['detail']
    assert [error['loc'] for error in detail] == [['body', *loc]]
    assert detail[0]['msg'] == 'at most 50 characters, and this is 62: shorten it'


def test_a_title_and_a_variant_name_are_at_most_50_characters(client):
    recipe = post(client, '/api/recipes', {'title': f'  {FIFTY}  '})  # the spaces around it do not count
    post(client, '/api/recipes', {'title': HEBREW})
    refused(client, post, '/api/recipes', {'title': LONG}, ['title'])
    path = f'/api/recipes/{recipe["id"]}'
    refused(client, put, path, replace_body(recipe, title=LONG), ['title'])

    variant = post(client, f'{path}/variants', {'name': FIFTY})
    refused(client, post, f'{path}/variants', {'name': LONG}, ['name'])
    refused(client, put, f'{path}/variants/{variant["id"]}', {'name': LONG, 'operations': []}, ['name'])
    assert get(client, f'{path}/variants/{variant["id"]}')['name'] == FIFTY


@pytest.mark.parametrize('title', [LONG, 'Invented ' * 14 + 'cake'], ids=['62', '130'])
def test_an_imported_title_over_the_cap_reaches_the_review_whole(client, monkeypatch, title):
    page = f'<h1>{title}</h1><h2>Ingredients</h2><p>200 g flour</p><p>2 eggs</p><h2>Method</h2><p>Mix it all well.</p>'
    monkeypatch.setattr(client.app.state, 'fetch_page', serve_page(page.encode()))
    job = post(client, '/api/imports/url', {'url': 'https://example.com/cake'})
    assert job['draft']['title'] == title
    body = review_body(job['draft'], [])
    detail = post(client, f'/api/imports/{job["id"]}/save', body, status=422)['detail']
    assert detail[0]['loc'] == ['body', 'title']
    assert get(client, '/api/recipes') == []
    assert post(client, f'/api/imports/{job["id"]}/save', body | {'title': FIFTY})['title'] == FIFTY


@pytest.fixture
def older(client, tmp_path):
    """A library with a title and a variant's name stored before the cap, brought in through its export."""
    recipe = post(client, '/api/recipes', {'title': 'Short'})
    variant = post(client, f'/api/recipes/{recipe["id"]}/variants', {'name': 'Short too'})
    exported = client.get('/api/export')
    changed = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(exported.content)) as old, zipfile.ZipFile(changed, 'w') as new:
        for name in old.namelist():
            data = old.read(name)
            if name == 'recipeasy.json':
                document = json.loads(data)
                document['recipes'][0]['title'] = document['variants'][0]['name'] = f' {LONG} '
                data = json.dumps(document).encode()
            new.writestr(name, data)
    with TestClient(create_app(data_dir=tmp_path / 'older')) as other:
        ok(other.post('/api/export/import', files={'file': ('export.zip', changed.getvalue(), 'application/zip')}), 201)
        yield other, f'/api/recipes/{recipe["id"]}', variant['id']


def test_a_longer_title_stored_before_the_cap_stays_until_it_is_changed(older, tmp_path):
    client, path, variant_id = older
    recipe = get(client, path)
    assert recipe['title'].strip() == LONG
    recipe = put(client, path, replace_body(recipe, title=LONG, notes='Invented note.'))
    assert (recipe['title'], recipe['notes']) == (LONG, 'Invented note.')
    refused(client, put, path, replace_body(recipe, title=LONG[1:] + 's'), ['title'])

    variant_path = f'{path}/variants/{variant_id}'
    kept = put(client, variant_path, {'name': LONG, 'operations': [], 'source': 'An invented aunt'})
    assert (kept['name'], kept['source']) == (LONG, 'An invented aunt')
    refused(client, put, variant_path, {'name': LONG[1:] + 's', 'operations': []}, ['name'])

    # Its export still imports.
    exported = client.get('/api/export').content
    with TestClient(create_app(data_dir=tmp_path / 'again')) as again:
        ok(again.post('/api/export/import', files={'file': ('export.zip', exported, 'application/zip')}), 201)
        assert get(again, path)['title'] == LONG
        assert get(again, variant_path)['name'] == LONG

    assert put(client, path, replace_body(recipe, title=FIFTY))['title'] == FIFTY
    assert put(client, variant_path, {'name': FIFTY, 'operations': []})['name'] == FIFTY


# ---- the other free text (#365) ----

FROZEN = Path(__file__).parents[1] / 'fixtures' / 'export' / 'v1.zip'
BUTTERCREAM = '8f03c155-e808-4907-b2e7-f45640ef625c'
HAZELNUT = 'b18f5b95-2be4-407f-9ee5-b5ca33a8b3b0'
SECOND_STEP = '0b0f9a5c-2a51-4d2c-9a1e-6d0c1c7f3e10'  # invented: the id of an extra step the variant adds


def words(length: int) -> str:
    """Invented text of exactly `length` characters, in words."""
    text = ('Fold the invented batter gently over itself. ' * (length // 45 + 1))[:length]
    return text[:-1] + 'x' if text.endswith(' ') else text


def test_the_text_is_as_long_as_it_says():
    assert [len(words(n)) for n in (501, 5000, 5001, 5002)] == [501, 5000, 5001, 5002]


def too_long(client, method, path, body, loc, cap, length, name):
    detail = method(client, path, body, status=422)['detail']
    assert [error['loc'] for error in detail] == [['body', *loc]]
    assert detail[0]['msg'] == f'at most {cap:,} characters for {name}, and this is {length:,}: shorten it'


def test_free_text_past_its_cap_is_refused_on_every_save_from_the_app(client):
    step = {'text': words(5001), 'input_lines': [], 'input_steps': [], 'portions': []}
    too_long(
        client, post, '/api/recipes', {'title': 'Fig loaf', 'steps': [step]}, ['steps', 0, 'text'], 5000, 5001, 'a step'
    )
    recipe = post(client, '/api/recipes', {'title': 'Fig loaf', 'steps': [step | {'text': words(5000)}]})
    assert len(get(client, f'/api/recipes/{recipe["id"]}')['steps'][0]['text']) == 5000
    path = f'/api/recipes/{recipe["id"]}'
    too_long(client, put, path, replace_body(recipe, notes='n' * 10_001), ['notes'], 10_000, 10_001, 'the notes')
    too_long(client, put, path, replace_body(recipe, source='s' * 2049), ['source'], 2048, 2049, 'the source')
    line = {'ingredient_id': EGG, 'quantity_text': '2', 'prep_note': words(501)}  # as a patch holds it
    form = line | {'group_label': None, 'unit': None, 'item_size': None, 'sub_recipe_id': None, 'optional': False}
    form |= {'sub_recipe_variant_id': None}
    too_long(client, put, path, replace_body(recipe, lines=[form]), ['lines', 0, 'prep_note'], 500, 501, 'a prep note')
    assert get(client, path)['revision'] == 1  # none of them was written

    # A variant's patch: a line or step it puts in, and its source.
    step_id = recipe['steps'][0]['id']
    replace_step = {'op': 'replace_step', 'step_id': step_id, 'step': {'text': words(5001)}}
    variants = f'{path}/variants'
    body = {'name': 'Longer', 'operations': [replace_step]}
    too_long(client, post, variants, body, ['operations', 0, 'step', 'text'], 5000, 5001, 'a step')
    add_line = {'op': 'add_line', 'after_line_id': None, 'line': line | {'id': SECOND_STEP}}
    body = {'name': 'Longer', 'operations': [add_line]}
    too_long(client, post, variants, body, ['operations', 0, 'line', 'prep_note'], 500, 501, 'a prep note')
    too_long(client, post, variants, {'name': 'Longer', 'source': 's' * 2049}, ['source'], 2048, 2049, 'the source')
    variant = post(client, variants, {'name': 'Longer', 'operations': [replace_step | {'step': {'text': words(5000)}}]})
    shown = get(client, f'{variants}/{variant["id"]}/resolved')
    assert len(shown['steps'][0]['text']) == 5000
    # The variant keeps the base's text as it is: the base's step stays its own at 5000.
    too_long(
        client,
        put,
        f'{variants}/{variant["id"]}',
        {'name': 'Longer', 'operations': [replace_step]},
        ['operations', 0, 'step', 'text'],
        5000,
        5001,
        'a step',
    )


def test_an_imported_step_over_its_cap_reaches_the_review_whole(client, monkeypatch):
    long = words(5001)
    data = {
        '@context': 'https://schema.org',
        '@type': 'Recipe',
        'name': 'Invented fig loaf',
        'recipeIngredient': ['2 eggs'],
        'recipeInstructions': [{'@type': 'HowToStep', 'text': long}],
    }
    page = f'<script type="application/ld+json">{json.dumps(data)}</script><h1>Invented fig loaf</h1>'
    monkeypatch.setattr(client.app.state, 'fetch_page', serve_page(page.encode()))
    job = post(client, '/api/imports/url', {'url': 'https://example.com/fig-loaf'})
    assert job['draft']['steps'][0]['text'] == long  # not cut to fit
    body = review_body(job['draft'], [form_line(job['draft']['lines'][0], ingredient_id=EGG)])
    too_long(client, post, f'/api/imports/{job["id"]}/save', body, ['steps', 0, 'text'], 5000, 5001, 'a step')
    assert get(client, '/api/recipes') == []
    body['steps'][0]['text'] = long[:5000]
    assert len(post(client, f'/api/imports/{job["id"]}/save', body)['steps'][0]['text']) == 5000


@pytest.fixture
def frozen(tmp_path):
    """The frozen v1 export with free text past today's caps, as an older version could have written it, imported."""
    with zipfile.ZipFile(FROZEN) as old:
        entries = {name: old.read(name) for name in old.namelist()}
    document = json.loads(entries['recipeasy.json'])
    buttercream = next(recipe for recipe in document['recipes'] if recipe['id'] == BUTTERCREAM)
    buttercream['title'] = LONG
    buttercream['description'] = words(5001)
    buttercream['steps'][0]['text'] = words(5001) + '\n'  # the web form trims it when it sends it back
    buttercream['lines'][0]['prep_note'] = words(501)
    hazelnut = document['variants'][0]
    hazelnut['operations'][0]['line']['prep_note'] = words(501) + '\n'
    hazelnut['operations'].append(
        {'op': 'add_step', 'after_step_id': None, 'step': {'id': SECOND_STEP, 'text': words(5002)}}
    )
    entries['recipeasy.json'] = json.dumps(document).encode()
    changed = io.BytesIO()
    with zipfile.ZipFile(changed, 'w') as new:
        for name, data in entries.items():
            new.writestr(name, data)
    with TestClient(create_app(data_dir=tmp_path / 'older')) as client:
        ok(client.post('/api/export/import', files={'file': ('v1.zip', changed.getvalue(), 'application/zip')}), 201)
        yield client


def test_free_text_stored_before_its_cap_imports_whole_and_must_be_shortened_only_once_changed(frozen, tmp_path):
    client = frozen
    path = f'/api/recipes/{BUTTERCREAM}'
    recipe = get(client, path)
    assert (recipe['title'], recipe['description'], recipe['steps'][0]['text'], recipe['lines'][0]['prep_note']) == (
        LONG,
        words(5001),
        words(5001) + '\n',
        words(501),
    )
    variant_path = f'{path}/variants/{HAZELNUT}'
    variant = get(client, variant_path)
    shown = get(client, f'{variant_path}/resolved')
    assert [len(step['text']) for step in shown['steps']] == [
        5002,
        5002,
        len('Beat in half the sugar.'),
    ]  # 5,001 and its newline
    assert shown['lines'][0]['prep_note'] == words(501) + '\n'

    # An edit leaving them as they are saves them whole, as the form sends them (trimmed); nothing is cut.
    body = replace_body(recipe, notes='Invented note.')
    body['steps'][0]['text'] = body['steps'][0]['text'].strip()
    recipe = put(client, path, body)
    assert (recipe['notes'], recipe['description'], recipe['steps'][0]['text']) == (
        'Invented note.',
        words(5001),
        words(5001),
    )
    variant['operations'][0]['line']['prep_note'] = words(501)  # trimmed, as the variant editor sends it
    kept = put(client, variant_path, {'name': 'Hazelnut', 'operations': variant['operations'], 'source': 'An aunt'})
    assert (kept['source'], kept['operations']) == ('An aunt', variant['operations'])

    # A changed one must be shortened to save, and the error says by how much.
    body = replace_body(recipe)
    body['steps'][0]['text'] = words(5001) + ' More.'
    too_long(client, put, path, body, ['steps', 0, 'text'], 5000, 5007, 'a step')
    too_long(
        client, put, path, replace_body(recipe, description=words(5002)), ['description'], 5000, 5002, 'the description'
    )
    operations = json.loads(json.dumps(variant['operations']))
    operations[0]['line']['prep_note'] = words(501) + 's'
    body = {'name': 'Hazelnut', 'operations': operations}
    too_long(client, put, variant_path, body, ['operations', 0, 'line', 'prep_note'], 500, 502, 'a prep note')
    assert get(client, path)['revision'] == recipe['revision']

    # Its export still imports, whole.
    exported = client.get('/api/export').content
    with TestClient(create_app(data_dir=tmp_path / 'again')) as again:
        ok(again.post('/api/export/import', files={'file': ('export.zip', exported, 'application/zip')}), 201)
        assert get(again, path)['steps'][0]['text'] == words(5001)
        assert get(again, f'{variant_path}/resolved')['steps'][0]['text'] == words(5002)

    body = replace_body(recipe)
    body['steps'][0]['text'] = words(5000)
    assert get(client, path)['steps'][0]['text'] != words(5000)
    assert put(client, path, body)['steps'][0]['text'] == words(5000)


def test_a_variants_own_description_may_be_its_bases_longer_one_or_its_own_stored_one(frozen):
    # Patch format v2 (#287): a set_meta's texts have the recipe's caps as a save rule, and leave alone a text the base
    # has (its 5,001-character description from before the cap) or the stored patch has.
    client = frozen
    path = f'/api/recipes/{BUTTERCREAM}'
    variant_path = f'{path}/variants/{HAZELNUT}'
    operations = get(client, variant_path)['operations']
    operations[0]['line']['prep_note'] = operations[0]['line']['prep_note'].strip()
    own = {'op': 'set_meta', 'description': words(5001)}  # the base's, as stored
    kept = put(client, variant_path, {'name': 'Hazelnut', 'operations': [*operations, own]})
    # The server records the base's description beside it (#287 Q4): the same text, uncapped, as the base holds it.
    assert kept['operations'][-1] == own | {'base_was': {'description': words(5001)}}
    index = len(operations)
    longer = {'name': 'Hazelnut', 'operations': [*operations, {'op': 'set_meta', 'description': words(5002)}]}
    too_long(client, put, variant_path, longer, ['operations', index, 'description'], 5000, 5002, 'the description')

    # The base shortens its own: the variant's copy, stored now, still saves as it is; changed, it must be shortened.
    put(client, path, replace_body(get(client, path), description='A short invented description.'))
    sent_back = put(client, variant_path, {'name': 'Hazelnut', 'operations': [*operations, own]})
    assert sent_back['operations'][-1] == own | {'base_was': {'description': words(5001)}}  # unchanged: kept
    assert get(client, f'{variant_path}/resolved')['description'] == words(5001)
    too_long(client, put, variant_path, longer, ['operations', index, 'description'], 5000, 5002, 'the description')
