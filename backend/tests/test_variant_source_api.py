"""A variant's own source (#286) over the API: kept by every write, given by an import, and carried by an export.

It sits beside the variant's photo, outside its patch. Every recipe, person and address here is invented.
"""

import io
import json
import re
import zipfile

import pytest
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy import db
from recipeasy.main import create_app

FLOUR = '6739b077-67da-449a-8c97-5a0254029b13'  # All-purpose flour, seeded
BASE_SOURCE = 'https://bakes.example/shortbread'


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / 'data'


@pytest.fixture
def client(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as test_client:
        yield test_client


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


@pytest.fixture
def base(client):
    body = {
        'title': 'Invented shortbread',
        'source': BASE_SOURCE,
        'lines': [{'ingredient_id': FLOUR, 'quantity_text': '200 g', 'unit': 'g'}],
        'steps': [{'text': 'Rub and bake.'}],
    }
    return ok(client.post('/api/recipes', json=body), 201)


def variants(base) -> str:
    return f'/api/recipes/{base["id"]}/variants'


def add(client, base, **fields):
    return ok(client.post(variants(base), json={'name': 'Rye'} | fields), 201)


def stored_source(client, base, variant):
    """The source as both reads give it: the variant itself and its page."""
    path = f'{variants(base)}/{variant["id"]}'
    read, view = ok(client.get(path)), ok(client.get(f'{path}/view'))
    assert view['source'] == base['source']  # the base's, whatever the variant's own
    assert view['variant']['source'] == read['source']
    return read['source']


# ---- creating and editing ----


@pytest.mark.parametrize(
    ('sent', 'stored'),
    [
        ('Dana Sample', 'Dana Sample'),
        ('  https://rye.example/a?b=1  ', 'https://rye.example/a?b=1'),
        ('javascript:alert(1)', 'javascript:alert(1)'),  # free text: only the page decides what is a link
        ('x' * 12_000, 'x' * 12_000),  # no limit of its own, as a recipe's source has none
        ('', None),
        (' \t\u200b ', None),
        (None, None),
    ],
)
def test_a_new_variants_source_is_stored_trimmed_and_blank_is_none(client, base, sent, stored):
    variant = add(client, base, source=sent)
    assert variant['source'] == stored
    assert stored_source(client, base, variant) == stored


def test_a_variant_created_without_the_field_has_no_source(client, base):
    assert add(client, base)['source'] is None


def test_an_edit_sets_and_clears_the_source_and_leaves_it_when_left_out(client, base):
    variant = add(client, base, source='Dana Sample')
    path = f'{variants(base)}/{variant["id"]}'
    ops = [{'op': 'set_meta', 'complexity': 3}]

    # A client from before the field renames it and edits its patch: the source is kept.
    kept = ok(client.put(path, json={'name': 'Dark rye', 'operations': ops}))
    assert (kept['name'], kept['operations'], kept['source']) == ('Dark rye', ops, 'Dana Sample')

    moved = ok(client.put(path, json={'name': 'Dark rye', 'operations': ops, 'source': ' Noor Sample '}))
    assert moved['source'] == 'Noor Sample'
    for cleared in (None, '  '):
        ok(client.put(path, json={'name': 'Dark rye', 'operations': ops, 'source': 'Noor Sample'}))
        assert ok(client.put(path, json={'name': 'Dark rye', 'operations': ops, 'source': cleared}))['source'] is None
    assert stored_source(client, base, variant) is None


def test_a_refused_edit_leaves_the_source_alone(client, base):
    variant = add(client, base, source='Dana Sample')
    bad = {'name': 'Rye', 'operations': [{'op': 'remove_line', 'line_id': base['id']}], 'source': 'Noor Sample'}
    ok(client.put(f'{variants(base)}/{variant["id"]}', json=bad), 422)
    assert stored_source(client, base, variant) == 'Dana Sample'


def test_photo_changes_base_edits_and_tag_changes_keep_the_source(client, base):
    tag = ok(client.post('/api/tags', json={'name': 'Test rye bakes', 'kind': 'other'}))
    other = ok(client.post('/api/tags', json={'name': 'Test dark bakes', 'kind': 'other'}))
    line = base['lines'][0]['id']
    ops = [{'op': 'rescale_line', 'line_id': line, 'factor': 0.5}, {'op': 'add_tag', 'tag_id': tag['id']}]
    variant = add(client, base, operations=ops, source='Dana Sample')
    path = f'{variants(base)}/{variant["id"]}'

    photo = {'file': ('p.jpg', encode(Image.new('RGB', (40, 30), 'red'), 'JPEG'), 'image/jpeg')}
    ok(client.put(f'{path}/photo', files=photo))
    assert stored_source(client, base, variant) == 'Dana Sample'
    ok(client.delete(f'{path}/photo'), 204)
    assert stored_source(client, base, variant) == 'Dana Sample'

    # Merging and deleting a tag rewrite the variant's patch.
    ok(client.post(f'/api/tags/{tag["id"]}/merge', json={'into': other['id']}))
    assert stored_source(client, base, variant) == 'Dana Sample'
    ok(client.delete(f'/api/tags/{other["id"]}'), 204)
    assert stored_source(client, base, variant) == 'Dana Sample'

    # The base loses the line the patch rescales: the variant needs review, then is reviewed (the change dropped).
    fields = ('title', 'description', 'yield_quantity', 'yield_unit', 'yield_label', 'work_time_s', 'total_time_s')
    fields += ('complexity', 'tin_size', 'servings_low', 'servings_high', 'measured_weight_g', 'source', 'notes')
    fields += ('region', 'region_inferred')
    body = {key: base[key] for key in fields} | {'lines': [], 'steps': [], 'tags': []}
    ok(client.put(f'/api/recipes/{base["id"]}', json=body))
    broken = ok(client.get(path))
    assert (broken['status'], broken['source']) == ('needs_review', 'Dana Sample')
    fixed = ok(client.put(path, json={'name': 'Rye', 'operations': []}))
    assert (fixed['status'], fixed['source']) == ('ok', 'Dana Sample')


# ---- importing ----


def draft_job(client, **draft):
    job = ok(client.post('/api/imports/text', json={'text': 'Invented cake\n\n100 g flour\n\nMix and bake.'}), 201)
    line = {'text': '200 g flour', 'quantity_text': '200 g', 'quantity': 200, 'unit': 'g', 'ingredient_id': FLOUR}
    body = {'title': 'Invented rye', 'lines': [line], 'steps': [{'text': 'Rub and bake.'}]} | draft
    return ok(client.put(f'/api/imports/{job["id"]}/draft', json=body))


@pytest.mark.parametrize(
    ('source', 'stored'),
    [('https://rye.example/shortbread', 'https://rye.example/shortbread'), (' ', None), (None, None)],
)
def test_an_import_saved_as_a_variant_carries_its_own_source(client, base, source, stored):
    job = draft_job(client, source=source)
    body = {'base_recipe_id': base['id'], 'name': 'Rye', 'operations': []}
    variant = ok(client.post(f'/api/imports/{job["id"]}/save-as-variant', json=body), 201)
    assert variant['source'] == stored
    assert stored_source(client, base, variant) == stored


def test_an_import_saved_with_its_base_gives_each_its_own_source(client):
    base_job = draft_job(client, title='Invented shortbread', source=BASE_SOURCE)
    job = draft_job(client, source='Dana Sample')
    saved = ok(client.post(f'/api/imports/{job["id"]}/save-with-base', json={'base_import_id': base_job['id']}), 201)
    assert (saved['recipe']['source'], saved['variant']['source']) == (BASE_SOURCE, 'Dana Sample')
    assert stored_source(client, saved['recipe'], saved['variant']) == 'Dana Sample'


def test_variations_saved_together_carry_each_its_own_source_the_bases_too(client):
    base_job = draft_job(client, title='Invented shortbread', source=BASE_SOURCE)
    jobs = [
        draft_job(client, title='Invented rye', source='Dana Sample'),
        draft_job(client, title='Invented oat', source=BASE_SOURCE),  # the page both were read from
        draft_job(client, title='Invented plain'),
    ]
    body = {'variations': [{'import_id': job['id']} for job in jobs]}
    saved = ok(client.post(f'/api/imports/{base_job["id"]}/save-with-variations', json=body), 201)
    assert saved['recipe']['source'] == BASE_SOURCE
    # Stored even when it is the base's own: the credit stays when the base's source is later changed.
    assert [(v['name'], v['source']) for v in saved['variants']] == [
        ('Invented rye', 'Dana Sample'),
        ('Invented oat', BASE_SOURCE),
        ('Invented plain', None),
    ]


# ---- exporting ----


def entries(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def with_document(data: bytes, change) -> bytes:
    """The export with its recipeasy.json changed in place by `change(doc)`."""
    files = entries(data)
    doc = json.loads(files['recipeasy.json'])
    change(doc)
    files['recipeasy.json'] = json.dumps(doc).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return buffer.getvalue()


def import_into(data_dir, data: bytes):
    target = TestClient(create_app(data_dir=data_dir))
    ok(target.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')}), 201)
    return target


def test_an_export_carries_the_source_only_where_there_is_one(client, base, tmp_path):
    rye = add(client, base, source='https://rye.example/shortbread')
    plain = add(client, base, name='Plain')
    data = client.get('/api/export').content
    doc = json.loads(entries(data)['recipeasy.json'])

    assert doc['format_version'] == 1  # an optional field added: the version stays
    exported = {v['name']: v for v in doc['variants']}
    assert exported['Rye']['source'] == 'https://rye.example/shortbread'
    # Left out: a Recipeasy from before the field refuses one it does not know, and can read this export.
    assert 'source' not in exported['Plain']

    with import_into(tmp_path / 'target', data) as target:
        assert stored_source(target, base, rye) == 'https://rye.example/shortbread'
        assert stored_source(target, base, plain) is None
        again = json.loads(entries(target.get('/api/export').content)['recipeasy.json'])
        assert again['variants'] == doc['variants']


def test_an_export_from_before_variant_sources_imports_with_none(client, base, tmp_path):
    rye = add(client, base, source='Dana Sample')

    def before_the_field(doc):
        for variant in doc['variants']:
            variant.pop('source', None)

    with import_into(tmp_path / 'target', with_document(client.get('/api/export').content, before_the_field)) as old:
        assert stored_source(old, base, rye) is None


def test_a_variant_whose_patch_cannot_be_read_keeps_its_source_through_an_export(client, base, data_dir, tmp_path):
    rye = add(client, base, source='Dana Sample')
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    with conn:
        conn.execute('UPDATE variant SET format_version = 99 WHERE id = ?', (rye['id'],))
    conn.close()
    with import_into(tmp_path / 'target', client.get('/api/export').content):
        pass
    conn = db.connect(tmp_path / 'target' / db.DATABASE_FILENAME)
    row = conn.execute('SELECT format_version, source FROM variant').fetchone()
    assert tuple(row) == (99, 'Dana Sample')
    conn.close()


def test_the_markdown_credits_both_as_the_page_does(client, base):
    rye = add(client, base, source='Dana *Sample*')
    plain = add(client, base, name='Plain')
    same = add(client, base, name='Same', source=BASE_SOURCE)
    files = {name: body.decode() for name, body in entries(client.get('/api/export').content).items()}

    def page(variant):
        slug = variant['name'].lower()
        return files[f'markdown/invented-shortbread-{slug}-{variant["id"][:8]}.md']

    of = f'[Invented shortbread](invented-shortbread-{base["id"][:8]}.md)'
    base_page = files[f'markdown/invented-shortbread-{base["id"][:8]}.md']
    [source_fact] = [line for line in base_page.splitlines() if line.startswith('- Source: ')]
    shown = source_fact.removeprefix('- Source: ')
    assert f'\n\nVariant by: Dana \\*Sample\\* · based on {of} (source: {shown}).\n' in page(rye)
    assert '- Source:' not in page(rye)
    for variant in (plain, same):  # as before variant sources; the same source is said once
        assert f'\n\nA variant of {of}.\n' in page(variant)
        assert source_fact in page(variant) and 'Variant by' not in page(variant)


def test_the_markdown_leaves_out_a_base_source_that_is_only_spaces(client):
    blank = client.post('/api/recipes', json={'title': 'Invented scone', 'source': '  '}).json()
    add(client, blank, source='Dana Sample')
    files = [body.decode() for name, body in entries(client.get('/api/export').content).items() if '/' in name]
    [page] = [text for text in files if 'Variant by' in text]
    assert re.search(r'Variant by: Dana Sample · based on \[Invented scone\]\([^)]+\)\.\n', page), page
