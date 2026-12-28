"""The import API (#39): capture from a URL, a file or typed text; review a draft; save it as a recipe or discard it.

No test touches the network: the app's fetch is replaced by the real fetcher over an `httpx.MockTransport` and a
fake resolver. Every recipe and page here is invented.
"""

import hashlib
import inspect
import json
import os
import socket
import sqlite3
import time
import uuid
from functools import partial

import httpx
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy import db
from recipeasy.api import imports as imports_api
from recipeasy.fetcher import fetch_page
from recipeasy.main import create_app
from recipeasy.repositories import imports as imports_repo
from recipeasy.services import import_capture

ABC_SHA256 = 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'
SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'  # seeded by 0003
FLOUR = '6739b077-67da-449a-8c97-5a0254029b13'  # seeded by 0003
EGG = 'a3a6b963-6907-4629-95a0-320bde2fd067'  # seeded by 0003
# What "flour" alone is offered from the seed, scored by hand in test_ingredient_matching_seeded.py: All-purpose
# (as "AP flour"), oat, rye, cake and chickpea flour (as "gram flour").
FLOUR_CANDIDATES = [
    (FLOUR, 0.8),
    ('6506edec-7428-41e6-b2fa-baf5d769ae09', 0.75),
    ('5dc57c83-4634-488d-a54e-8c8124b04bd3', 0.75),
    ('71ebd429-28c7-464e-b8bc-46356e0dfd41', 0.71),
    ('4bb5f5a1-d775-4fea-80c6-2e3c04e87b0e', 0.71),
]
# 74 bytes of markup around a 64-byte paragraph minus the 19 bytes counted with it, plus a newline:
# '<html><body><h1>Lemon drizzle</h1><p>' is 37, the paragraph 64, '</p></body></html>' 18, '\n' 1: 120 bytes.
PAGE = (
    b'<html><body><h1>Lemon drizzle</h1><p>Invented for tests. Sugar, butter, eggs, flour and three lemons.'
    b'</p></body></html>\n'
)
PDF = b'%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n'
PUBLIC = '93.184.216.34'


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Fail any test that reaches for a real socket or real DNS, instead of quietly going online."""

    def refuse(*args, **kwargs):
        raise AssertionError('a test tried to use the real network')

    monkeypatch.setattr(socket, 'create_connection', refuse)
    monkeypatch.setattr(socket, 'getaddrinfo', refuse)


def site(request: httpx.Request) -> httpx.Response:
    """An invented recipe site: /r redirects once to /recipe, which is the page."""
    if request.url.path == '/r':
        return httpx.Response(301, headers={'location': 'https://example.com/recipe'})
    if request.url.path == '/recipe':
        return httpx.Response(200, headers={'content-type': 'text/html; charset=utf-8'}, stream=httpx.ByteStream(PAGE))
    return httpx.Response(404)


def fake_fetch(addresses=(PUBLIC,), handler=site):
    """The real fetcher, over a mock transport and a resolver answering `addresses` for every name."""
    return partial(fetch_page, resolve=lambda host, port: list(addresses), transport=httpx.MockTransport(handler))


@pytest.fixture
def app(data_dir):
    application = create_app(data_dir=data_dir)
    application.state.fetch_page = fake_fetch()
    return application


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def rows(data_dir, sql='SELECT * FROM import_job', params=()):
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        return [dict(row) for row in conn.execute(sql, params)]
    finally:
        conn.close()


def stored_files(data_dir):
    folder = data_dir / 'imports'
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def import_text(client, text='abc'):
    response = client.post('/api/imports/text', json={'text': text})
    assert response.status_code == 201, response.text
    return response.json()


def upload(client, data, filename='card.pdf', content_type='application/pdf'):
    return client.post('/api/imports/file', files={'file': (filename, data, content_type)})


# ---- capture ----


def test_a_url_import_follows_the_redirect_and_stores_the_page(client, data_dir):
    response = client.post('/api/imports/url', json={'url': 'http://example.com/r'})
    assert response.status_code == 201, response.text
    job = response.json()
    assert job['status'] == 'review'
    assert job['source_kind'] == 'url'
    assert job['source_url'] == 'http://example.com/r'
    assert job['final_url'] == 'https://example.com/recipe'
    assert job['media_type'] == 'text/html'
    assert job['charset'] == 'utf-8'
    assert len(PAGE) == 120
    assert job['size_bytes'] == 120
    assert job['sha256'] == hashlib.sha256(PAGE).hexdigest()
    assert job['original_name'] is None
    # No schema.org Recipe data (#41), and no ingredient list in its text (#173): no draft, and why.
    assert job['draft'] is None and job['draft_raw'] is None
    assert job['draft_problem'] == (
        'the page has no schema.org Recipe data, and no ingredient list could be found in its text; '
        'fill the recipe in by hand beside the original'
    )
    assert job['recipe_id'] is None
    assert job['duplicates'] == []
    assert job['original_url'] == f'/api/imports/{job["id"]}/original'
    assert 'original_path' not in job
    [row] = rows(data_dir)
    assert (data_dir / row['original_path']).read_bytes() == PAGE
    assert row['original_path'].endswith('.html')


def test_a_private_address_is_refused_with_no_job_and_no_file(app, client, data_dir):
    app.state.fetch_page = fake_fetch(addresses=('192.168.1.10',))
    response = client.post('/api/imports/url', json={'url': 'http://example.com/r'})
    assert response.status_code == 422
    [error] = response.json()['detail']
    assert error['loc'] == ['body', 'url']
    assert error['msg'] == 'example.com is not a public address, so it is not fetched'
    assert rows(data_dir) == []
    assert stored_files(data_dir) == []


def test_a_url_that_is_not_http_is_refused(client, data_dir):
    response = client.post('/api/imports/url', json={'url': 'file:///etc/passwd'})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'url']
    assert rows(data_dir) == []


def test_a_page_that_is_not_html_is_refused(app, client, data_dir):
    app.state.fetch_page = fake_fetch(
        handler=lambda request: httpx.Response(
            200, headers={'content-type': 'application/pdf'}, stream=httpx.ByteStream(PDF)
        )
    )
    response = client.post('/api/imports/url', json={'url': 'https://example.com/recipe'})
    assert response.status_code == 422
    assert rows(data_dir) == [] and stored_files(data_dir) == []


def test_an_empty_page_is_refused(app, client, data_dir):
    app.state.fetch_page = fake_fetch(
        handler=lambda request: httpx.Response(200, headers={'content-type': 'text/html'}, stream=httpx.ByteStream(b''))
    )
    response = client.post('/api/imports/url', json={'url': 'https://example.com/recipe'})
    assert response.status_code == 422
    assert response.json()['detail'][0]['msg'] == 'the page is empty'
    assert rows(data_dir) == [] and stored_files(data_dir) == []


def test_a_hostile_charset_is_not_stored(app, client, data_dir):
    app.state.fetch_page = fake_fetch(
        handler=lambda request: httpx.Response(
            200, headers={'content-type': 'text/html; charset="x y"'}, stream=httpx.ByteStream(b'<p>Scones</p>')
        )
    )
    job = client.post('/api/imports/url', json={'url': 'https://example.com/recipe'}).json()
    assert job['charset'] is None
    served = client.get(job['original_url'])
    assert served.headers['content-type'] == 'text/plain; charset=utf-8'


def test_a_fifth_url_import_at_once_is_refused_with_429(app, client, data_dir):
    for _ in range(4):
        assert app.state.url_imports.acquire(blocking=False)
    try:
        response = client.post('/api/imports/url', json={'url': 'http://example.com/r'})
    finally:
        for _ in range(4):
            app.state.url_imports.release()
    assert response.status_code == 429
    assert rows(data_dir) == []
    assert client.post('/api/imports/url', json={'url': 'http://example.com/r'}).status_code == 201


def test_a_failed_insert_leaves_no_file(app, client, data_dir, monkeypatch):
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError('disk I/O error')

    monkeypatch.setattr(imports_repo, 'create_job', fail)
    with pytest.raises(sqlite3.OperationalError):
        client.post('/api/imports/text', json={'text': 'abc'})
    assert stored_files(data_dir) == []


def test_typed_text_is_stored_with_its_hash(client, data_dir):
    job = import_text(client, 'abc')
    assert (job['source_kind'], job['media_type'], job['size_bytes'], job['sha256']) == (
        'text',
        'text/plain',
        3,
        ABC_SHA256,
    )
    [row] = rows(data_dir)
    assert (data_dir / row['original_path']).read_bytes() == b'abc'


@pytest.mark.parametrize('text', ['', '  \n '])
def test_blank_text_is_refused(client, data_dir, text):
    response = client.post('/api/imports/text', json={'text': text})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'text']
    assert rows(data_dir) == []


def test_text_over_100_000_characters_is_refused(client, data_dir):
    assert client.post('/api/imports/text', json={'text': 'x' * 100_001}).status_code == 422
    assert rows(data_dir) == [] and stored_files(data_dir) == []


def test_an_upload_is_identified_by_its_content(client, data_dir):
    png = encode(Image.new('RGB', (40, 30), (200, 120, 40)), 'PNG')
    as_pdf = upload(client, png, filename='recipe.pdf', content_type='application/pdf')
    assert as_pdf.status_code == 201, as_pdf.text
    assert as_pdf.json()['media_type'] == 'image/png'
    assert as_pdf.json()['original_name'] == 'recipe.pdf'
    as_jpg = upload(client, PDF, filename='photo.jpg', content_type='image/jpeg')
    assert as_jpg.status_code == 201
    assert as_jpg.json()['media_type'] == 'application/pdf'
    assert as_jpg.json()['sha256'] == hashlib.sha256(PDF).hexdigest()
    assert sorted(name.rsplit('.', 1)[1] for name in stored_files(data_dir)) == ['pdf', 'png']


def test_html_cannot_be_uploaded(client, data_dir):
    response = upload(client, b'<html><script>alert(1)</script></html>', filename='page.html', content_type='text/html')
    assert response.status_code == 415
    assert rows(data_dir) == [] and stored_files(data_dir) == []


def test_a_pdf_past_the_old_20_mib_limit_is_stored_whole(client, data_dir):
    data = b'%PDF-' + b'x' * (24 * 1024 * 1024)
    response = upload(client, data)
    assert response.status_code == 201, response.text
    [row] = rows(data_dir)
    assert (row['size_bytes'], row['sha256']) == (len(data), hashlib.sha256(data).hexdigest())
    assert (data_dir / row['original_path']).stat().st_size == len(data)


def test_a_pdf_over_64_mib_is_refused(client, data_dir):
    response = upload(client, b'%PDF-' + b'x' * (64 * 1024 * 1024 - 4))
    assert response.status_code == 413
    assert rows(data_dir) == [] and stored_files(data_dir) == []


def test_an_empty_upload_is_refused(client, data_dir):
    response = upload(client, b'')
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'file']
    assert rows(data_dir) == []


def test_a_hostile_file_name_is_kept_only_as_display_text(client, data_dir):
    # A right-to-left override would make 'recipe\u202efdp.exe' read as 'recipeexe.pdf'; it is dropped.
    job = upload(client, PDF, filename='../../recipeasy\u202e.db.pdf').json()
    assert job['original_name'] == '../../recipeasy.db.pdf'
    [row] = rows(data_dir)
    assert row['original_path'].startswith('imports/') and row['original_path'].endswith('.pdf')
    assert (data_dir / 'recipeasy.db').stat().st_size > len(PDF)  # the database is untouched


# ---- reading ----


def test_the_same_original_twice_is_flagged_as_a_duplicate(client):
    first = import_text(client, 'abc')
    second = import_text(client, 'abc')
    assert second['duplicates'] == [{'id': first['id'], 'status': 'review', 'recipe_id': None}]
    assert client.get(f'/api/imports/{first["id"]}').json()['duplicates'] == [
        {'id': second['id'], 'status': 'review', 'recipe_id': None}
    ]
    assert import_text(client, 'abd')['duplicates'] == []


def test_the_same_final_url_is_a_duplicate_even_when_the_page_changed(app, client):
    first = client.post('/api/imports/url', json={'url': 'http://example.com/r'}).json()
    app.state.fetch_page = fake_fetch(
        handler=lambda request: httpx.Response(
            200, headers={'content-type': 'text/html'}, stream=httpx.ByteStream(b'<p>new</p>')
        )
    )
    second = client.post('/api/imports/url', json={'url': 'https://example.com/recipe'}).json()
    assert second['duplicates'] == [{'id': first['id'], 'status': 'review', 'recipe_id': None}]


def test_the_list_holds_jobs_in_review_newest_first_with_a_title(client):
    by_url = client.post('/api/imports/url', json={'url': 'http://example.com/r'}).json()
    by_file = upload(client, PDF, filename='Grandma card.pdf').json()
    by_text = import_text(client)
    titled = import_text(client, 'Scones')
    put_draft(client, titled['id'], {'title': 'Cheese scones'})
    listed = client.get('/api/imports').json()
    assert [(job['id'], job['source_kind'], job['title']) for job in listed] == [
        (titled['id'], 'text', 'Cheese scones'),
        (by_text['id'], 'text', None),
        (by_file['id'], 'file', 'Grandma card.pdf'),
        (by_url['id'], 'url', 'example.com'),
    ]
    assert all(job['created_at'] for job in listed)


def test_the_list_counts_each_jobs_duplicates(app, client):
    # Two copies of one text, a page fetched twice under two typed URLs, and one text of its own.
    first = import_text(client, 'abc')
    second = import_text(client, 'abc')
    by_url = client.post('/api/imports/url', json={'url': 'http://example.com/r'}).json()
    app.state.fetch_page = fake_fetch(
        handler=lambda request: httpx.Response(
            200, headers={'content-type': 'text/html'}, stream=httpx.ByteStream(b'<p>new</p>')
        )
    )
    again = client.post('/api/imports/url', json={'url': 'https://example.com/recipe'}).json()
    alone = import_text(client, 'abd')
    counts = {job['id']: job['duplicates'] for job in client.get('/api/imports').json()}
    assert counts == {first['id']: 1, second['id']: 1, by_url['id']: 1, again['id']: 1, alone['id']: 0}


def test_an_unknown_job_is_404(client):
    missing = str(uuid.uuid4())
    assert client.get(f'/api/imports/{missing}').status_code == 404
    assert client.get(f'/api/imports/{missing}/original').status_code == 404
    assert client.put(f'/api/imports/{missing}/draft', json={}).status_code == 404
    assert client.delete(f'/api/imports/{missing}').status_code == 404
    assert client.post(f'/api/imports/{missing}/save', json={'title': 'x'}).status_code == 404


def test_a_page_is_served_as_plain_text_never_html(client):
    job = client.post('/api/imports/url', json={'url': 'http://example.com/r'}).json()
    served = client.get(job['original_url'])
    assert served.status_code == 200
    assert served.headers['content-type'] == 'text/plain; charset=utf-8'
    assert served.headers['x-content-type-options'] == 'nosniff'
    assert served.content == PAGE


def test_a_pdf_and_an_image_are_served_as_their_type_with_nosniff(client):
    pdf = upload(client, PDF).json()
    served = client.get(pdf['original_url'])
    assert served.headers['content-type'] == 'application/pdf'
    assert served.headers['x-content-type-options'] == 'nosniff'
    assert served.content == PDF
    png = upload(client, encode(Image.new('RGB', (4, 4)), 'PNG'), filename='a.png').json()
    assert client.get(png['original_url']).headers['content-type'] == 'image/png'


def test_an_original_whose_file_is_gone_is_404(client, data_dir):
    job = import_text(client)
    [row] = rows(data_dir)
    (data_dir / row['original_path']).unlink()
    assert client.get(job['original_url']).status_code == 404


def test_a_tampered_path_is_never_served(client, data_dir):
    job = import_text(client)
    # The CHECK refuses the traversal itself, so the tamper has to come with the checks switched off.
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    conn.execute('PRAGMA ignore_check_constraints = ON')
    conn.execute("UPDATE import_job SET original_path = 'imports/../recipeasy.db'")
    conn.close()
    assert client.get(job['original_url']).status_code == 404
    assert client.delete(f'/api/imports/{job["id"]}').status_code == 204
    assert (data_dir / 'recipeasy.db').exists()


# ---- the draft ----

LINE = {
    'text': '1 ½ cups (180 g) flour, sifted',
    'quantity_text': '180 g',
    'quantity': 180,
    'unit': 'g',
    'name': 'flour',
    'prep_note': 'sifted',
    'confidence': {'unit': 'medium'},
}


def put_draft(client, job_id, draft):
    response = client.put(f'/api/imports/{job_id}/draft', json=draft)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_draft_round_trips_with_exactly_its_values(client):
    job = import_text(client)
    offered = {'candidates': [{'ingredient_id': FLOUR, 'score': 0.5}], 'new_ingredient_name': 'Flour'}
    put_draft(client, job['id'], {'title': 'Lemon drizzle', 'lines': [LINE | offered]})
    read = client.get(f'/api/imports/{job["id"]}').json()
    assert read['draft_version'] == 1
    assert read['draft']['title'] == 'Lemon drizzle'
    [line] = read['draft']['lines']
    assert line == {
        'text': '1 ½ cups (180 g) flour, sifted',
        'status': 'parsed',
        'group_label': None,
        'quantity_text': '180 g',
        'quantity': 180,
        'unit': 'g',
        'item_size': None,
        'name': 'flour',
        'ingredient_id': None,
        'candidates': [{'ingredient_id': FLOUR, 'score': 0.5}],
        'new_ingredient_name': 'Flour',
        'sub_recipe_id': None,
        'sub_recipe_variant_id': None,
        'recipe_offers': [],
        'optional': False,
        'prep_note': 'sifted',
        'confidence': {'unit': 'medium'},
        'checked': [],
        'amount_in_brackets': False,  # served with the draft: '180 g' gives its own 180; never stored
        'assumed': [],  # likewise: the grams are read as written, so whose cup it is does not matter
        'range_low': None,
    }


@pytest.mark.parametrize(
    'draft',
    [
        pytest.param({'lines': [{'text': 'x'}] * 501}, id='501 lines'),
        pytest.param({'lines': [{'text': 'x' * 501}]}, id='a 501-character line'),
        pytest.param({'lines': [LINE | {'confidence': {'unit': 'sure'}}]}, id='confidence sure'),
        pytest.param({'calories': 300}, id='an unknown field'),
        pytest.param({'lines': [LINE | {'ingredient_id': '../etc'}]}, id='an id that is not one'),
        pytest.param({'lines': [LINE | {'candidates': [{'ingredient_id': FLOUR, 'score': 1.5}]}]}, id='score over 1'),
        pytest.param({'lines': [LINE | {'candidates': [{'ingredient_id': FLOUR, 'score': 1}] * 6}]}, id='6 offered'),
    ],
)
def test_an_invalid_draft_is_refused_and_the_stored_one_kept(client, draft):
    job = import_text(client)
    put_draft(client, job['id'], {'title': 'Lemon drizzle', 'lines': [LINE]})
    response = client.put(f'/api/imports/{job["id"]}/draft', json=draft)
    assert response.status_code == 422
    read = client.get(f'/api/imports/{job["id"]}').json()
    assert read['draft']['title'] == 'Lemon drizzle'
    assert read['draft']['lines'][0]['text'] == LINE['text']


def test_hostile_text_in_a_draft_is_cleaned(client):
    job = import_text(client)
    draft = put_draft(client, job['id'], {'steps': [{'text': 'Bake\u202e at 180'}], 'notes': 'a\x00b\r\nc'})
    assert draft['draft']['steps'][0]['text'] == 'Bake at 180'
    assert draft['draft']['notes'] == 'ab\nc'
    # Markup is not interpreted, only kept as the plain text it is; the review UI shows it as text.
    draft = put_draft(client, job['id'], {'title': '<img src=x onerror=alert(1)>'})
    assert draft['draft']['title'] == '<img src=x onerror=alert(1)>'


def test_extractor_output_that_fails_validation_is_kept_as_raw_text(client, app):
    job = import_text(client)
    conn = db.connect(app.state.db_path)
    try:
        imports_repo.attach_extraction(conn, job['id'], {'title': 5})
    finally:
        conn.close()
    read = client.get(f'/api/imports/{job["id"]}').json()
    assert read['draft'] is None and read['draft_version'] is None
    assert read['draft_raw'] == '{"title": 5}'
    assert read['draft_problem'] == 'title: must be text'

    fixed = put_draft(client, job['id'], {'title': 'Lemon drizzle'})
    assert fixed['draft']['title'] == 'Lemon drizzle'
    assert fixed['draft_raw'] is None and fixed['draft_problem'] is None


def test_extractor_output_that_passes_becomes_the_draft(client, app):
    job = import_text(client)
    conn = db.connect(app.state.db_path)
    try:
        imports_repo.attach_extraction(
            conn, job['id'], '{"title": "Lemon\u202e drizzle", "lines": [{"text": "2 eggs"}]}'
        )
    finally:
        conn.close()
    read = client.get(f'/api/imports/{job["id"]}').json()
    assert read['draft']['title'] == 'Lemon drizzle'
    assert read['draft']['lines'][0]['text'] == '2 eggs'
    assert read['draft_raw'] is None


def test_raw_output_over_the_limit_is_cut_to_fit(client, app, data_dir):
    job = import_text(client)
    conn = db.connect(app.state.db_path)
    try:
        imports_repo.attach_extraction(conn, job['id'], 'x' * 2_000_000)
    finally:
        conn.close()
    [row] = rows(data_dir)
    assert len(row['draft_raw']) == 1_048_576
    assert row['draft_problem'].startswith('the draft is not valid JSON')


def test_an_ingredient_that_no_longer_exists_reads_as_unmatched(client):
    job = import_text(client)
    gone = str(uuid.uuid4())
    put_draft(
        client,
        job['id'],
        {
            'lines': [
                LINE | {'ingredient_id': FLOUR},
                LINE | {'ingredient_id': gone, 'confidence': {'unit': 'medium', 'ingredient': 'medium'}},
                LINE | {'sub_recipe_id': gone},
                LINE | {'candidates': [{'ingredient_id': gone, 'score': 0.9}, {'ingredient_id': FLOUR, 'score': 0.5}]},
            ]
        },
    )
    lines = client.get(f'/api/imports/{job["id"]}').json()['draft']['lines']
    assert [(line['ingredient_id'], line['sub_recipe_id']) for line in lines] == [
        (FLOUR, None),
        (None, None),
        (None, None),
        (None, None),
    ]
    # An ingredient matched and since deleted leaves the line unmatched, low; one offered is no longer offered.
    assert [line['confidence'] for line in lines[:2]] == [{'unit': 'medium'}, {'unit': 'medium', 'ingredient': 'low'}]
    assert lines[3]['candidates'] == [{'ingredient_id': FLOUR, 'score': 0.5}]


def test_a_draft_from_a_newer_version_is_shown_raw_and_never_overwritten(client, data_dir):
    job = import_text(client)
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    conn.execute('UPDATE import_job SET draft_version = 2, draft = \'{"title": "Scones", "new": 1}\'')
    conn.close()
    read = client.get(f'/api/imports/{job["id"]}').json()
    assert read['draft'] is None
    assert read['draft_version'] == 2
    assert read['draft_raw'] == '{"title": "Scones", "new": 1}'
    assert read['draft_problem'] == 'this draft was written by a newer Recipeasy (draft version 2)'
    assert client.put(f'/api/imports/{job["id"]}/draft', json={'title': 'x'}).status_code == 409
    assert rows(data_dir)[0]['draft'] == '{"title": "Scones", "new": 1}'


# ---- saving progress (#220) ----


def test_saving_progress_round_trips_the_edits_and_the_checked_marks(client, data_dir):
    # The review as the cook leaves it: a low title they marked checked, a medium unit they changed (so checked), an
    # ingredient they picked, a step input they confirmed with its portion, and the recipe weighed.
    job = import_text(client)
    imported = {
        'title': 'Lemon drizle',
        'confidence': {'title': 'low'},
        'lines': [
            {'text': '1 cup flour', 'quantity_text': '1', 'quantity': 1, 'unit': 'cup', 'name': 'flour',
             'confidence': {'unit': 'medium', 'ingredient': 'low'}},
            {'text': '2 eggs', 'quantity_text': '2', 'quantity': 2, 'name': 'eggs', 'ingredient_id': EGG},
        ],
        'steps': [{'text': 'Mix.', 'confidence': {'text': 'medium'}}],
    }  # fmt: skip
    put_draft(client, job['id'], imported)
    progress = {
        'title': 'Lemon drizzle',
        'confidence': {'title': 'low'},
        'checked': ['title'],
        'measured_weight_g': 950,
        'lines': [
            {'text': '1 cup flour', 'quantity_text': '125', 'unit': 'g', 'name': 'flour', 'ingredient_id': FLOUR,
             'confidence': {'unit': 'medium', 'ingredient': 'low'}, 'checked': ['quantity', 'unit', 'name',
                                                                                'ingredient']},
            {'text': '2 eggs', 'quantity_text': '2', 'quantity': 2, 'name': 'eggs', 'ingredient_id': EGG},
        ],
        'steps': [{'text': 'Mix.', 'confidence': {'text': 'medium'}, 'checked': ['text'], 'input_lines': [0, 1],
                   'portions': [{'line': 1, 'text': '½'}]}],
    }  # fmt: skip
    saved = put_draft(client, job['id'], progress)
    assert saved['status'] == 'review' and saved['recipe_id'] is None

    read = client.get(f'/api/imports/{job["id"]}').json()
    assert read['status'] == 'review'
    draft = read['draft']
    assert draft['title'] == 'Lemon drizzle'
    # The import's levels are kept as it read them; the cook's confirmations sit beside them.
    assert draft['confidence'] == {'title': 'low'}
    assert draft['checked'] == ['title']
    assert draft['measured_weight_g'] == 950
    flour, eggs = draft['lines']
    assert (flour['quantity_text'], flour['quantity'], flour['unit'], flour['ingredient_id']) == (
        '125',
        None,
        'g',
        FLOUR,
    )
    assert flour['confidence'] == {'unit': 'medium', 'ingredient': 'low'}
    assert flour['checked'] == ['quantity', 'unit', 'name', 'ingredient']
    assert eggs['checked'] == [] and eggs['ingredient_id'] == EGG
    [step] = draft['steps']
    assert step['checked'] == ['text']
    assert step['input_lines'] == [0, 1] and step['input_steps'] == []
    assert step['portions'] == [{'line': 1, 'step': None, 'text': '½'}]
    # Still an import in review, listed as such, with nothing saved as a recipe.
    assert [summary['title'] for summary in client.get('/api/imports').json()] == ['Lemon drizzle']
    assert rows(data_dir, 'SELECT count(*) AS n FROM recipe')[0]['n'] == 0


def test_a_draft_stored_before_checked_marks_still_loads(client, data_dir):
    job = import_text(client)
    old = (
        '{"title": "Scones", "confidence": {"title": "medium"}, "lines": [{"text": "2 eggs", "name": "eggs", '
        '"confidence": {"quantity": "low"}}], "steps": [{"text": "Bake.", "confidence": {"text": "low"}}]}'
    )
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    conn.execute('UPDATE import_job SET draft_version = 1, draft = ? WHERE id = ?', (old, job['id']))
    conn.close()
    read = client.get(f'/api/imports/{job["id"]}').json()
    assert read['draft_raw'] is None
    draft = read['draft']
    assert draft['title'] == 'Scones' and draft['confidence'] == {'title': 'medium'}
    assert draft['checked'] == [] and draft['measured_weight_g'] is None
    assert draft['lines'][0]['checked'] == [] and draft['lines'][0]['confidence'] == {'quantity': 'low'}
    assert draft['steps'][0]['checked'] == [] and draft['steps'][0]['input_lines'] == []


def test_a_checked_mark_that_names_no_part_is_refused_and_the_draft_kept(client):
    job = import_text(client)
    put_draft(client, job['id'], {'title': 'Scones'})
    response = client.put(f'/api/imports/{job["id"]}/draft', json={'title': 'x', 'checked': ['calories']})
    assert response.status_code == 422
    assert client.get(f'/api/imports/{job["id"]}').json()['draft']['title'] == 'Scones'


def test_a_linked_sub_recipe_variant_is_kept_until_it_or_its_recipe_is_deleted(client):
    curd = client.post('/api/recipes', json={'title': 'Invented lemon curd'}).json()
    lime = client.post(f'/api/recipes/{curd["id"]}/variants', json={'name': 'Lime'}).json()
    job = import_text(client)
    linked = {'text': '1 lime curd', 'sub_recipe_id': curd['id'], 'sub_recipe_variant_id': lime['id']}
    linked |= {'checked': ['quantity', 'ingredient'], 'confidence': {'quantity': 'medium', 'ingredient': 'high'}}

    stored = put_draft(client, job['id'], {'lines': [linked]})['draft']['lines'][0]
    assert (stored['sub_recipe_id'], stored['sub_recipe_variant_id']) == (curd['id'], lime['id'])
    assert stored['checked'] == ['quantity', 'ingredient'] and stored['confidence']['ingredient'] == 'high'

    # The variant deleted: the line stays linked to the recipe itself, which is not what the cook chose: to check.
    assert client.delete(f'/api/recipes/{curd["id"]}/variants/{lime["id"]}').status_code == 204
    read = client.get(f'/api/imports/{job["id"]}').json()['draft']['lines'][0]
    assert (read['sub_recipe_id'], read['sub_recipe_variant_id']) == (curd['id'], None)
    assert read['checked'] == ['quantity']
    assert read['confidence'] == {'quantity': 'medium', 'ingredient': 'low'}

    # Kept for later unanswered, it is still to check; answered, the plain recipe is the cook's choice.
    kept = put_draft(client, job['id'], {'lines': [read]})['draft']['lines'][0]
    assert (kept['checked'], kept['confidence']['ingredient']) == (['quantity'], 'low')
    answered = put_draft(client, job['id'], {'lines': [read | {'checked': ['ingredient']}]})['draft']['lines'][0]
    assert (answered['sub_recipe_id'], answered['checked']) == (curd['id'], ['ingredient'])


def test_a_variant_of_another_recipe_or_of_none_is_not_kept(client):
    curd = client.post('/api/recipes', json={'title': 'Invented lemon curd'}).json()
    jam = client.post('/api/recipes', json={'title': 'Invented jam'}).json()
    lime = client.post(f'/api/recipes/{curd["id"]}/variants', json={'name': 'Lime'}).json()
    job = import_text(client)

    alone = client.put(
        f'/api/imports/{job["id"]}/draft', json={'lines': [{'text': 'x', 'sub_recipe_variant_id': lime['id']}]}
    )
    assert alone.status_code == 422

    put_draft(
        client, job['id'], {'lines': [{'text': 'x', 'sub_recipe_id': jam['id'], 'sub_recipe_variant_id': lime['id']}]}
    )
    read = client.get(f'/api/imports/{job["id"]}').json()['draft']['lines'][0]
    assert (read['sub_recipe_id'], read['sub_recipe_variant_id']) == (jam['id'], None)


# ---- saving ----


def lemon_drizzle(source='https://example.com/recipe'):
    return {
        'title': 'Lemon drizzle',
        'source': source,
        'region': 'eu',
        'region_inferred': True,
        'lines': [
            {'quantity_text': '225 g', 'unit': 'g', 'ingredient_id': FLOUR},
            {'quantity_text': '175 g', 'unit': 'g', 'ingredient_id': SUGAR},
        ],
        'steps': [{'text': 'Bake for 45 minutes.'}],
    }


def test_saving_creates_the_recipe_and_keeps_the_job_without_its_draft(client, data_dir):
    job = client.post('/api/imports/url', json={'url': 'http://example.com/r'}).json()
    put_draft(client, job['id'], {'title': 'Lemon drizzle', 'lines': [LINE]})
    resolved_before = rows(data_dir, 'SELECT count(*) AS n FROM resolved_recipe')[0]['n']

    response = client.post(f'/api/imports/{job["id"]}/save', json=lemon_drizzle())

    assert response.status_code == 201, response.text
    recipe = response.json()
    assert recipe['title'] == 'Lemon drizzle'
    assert recipe['source'] == 'https://example.com/recipe'
    assert (recipe['region'], recipe['region_inferred']) == ('eu', True)
    assert [(line['quantity'], line['ingredient_id']) for line in recipe['lines']] == [(225, FLOUR), (175, SUGAR)]
    [stored] = rows(data_dir, 'SELECT title, source, region, region_inferred FROM recipe')
    assert stored == {
        'title': 'Lemon drizzle',
        'source': 'https://example.com/recipe',
        'region': 'eu',
        'region_inferred': 1,
    }
    [row] = rows(data_dir)
    assert row['status'] == 'saved'
    assert row['recipe_id'] == recipe['id']
    assert (row['draft'], row['draft_version'], row['draft_raw'], row['draft_problem']) == (None, None, None, None)
    assert (data_dir / row['original_path']).read_bytes() == PAGE  # the original is kept as provenance
    assert rows(data_dir, 'SELECT count(*) AS n FROM resolved_recipe')[0]['n'] == resolved_before + 1
    hits = client.get('/api/search', params={'q': 'drizzle'}).json()
    assert [hit['recipe_id'] for hit in hits] == [recipe['id']]
    # Saved jobs leave the review list, but can still be read.
    assert client.get('/api/imports').json() == []
    assert client.get(f'/api/imports/{job["id"]}').json()['status'] == 'saved'


def test_a_second_save_is_refused_and_makes_no_second_recipe(client, data_dir):
    job = import_text(client)
    assert client.post(f'/api/imports/{job["id"]}/save', json=lemon_drizzle()).status_code == 201
    assert client.post(f'/api/imports/{job["id"]}/save', json=lemon_drizzle()).status_code == 409
    assert len(rows(data_dir, 'SELECT id FROM recipe')) == 1


def test_a_draft_cannot_be_changed_once_saved(client):
    job = import_text(client)
    client.post(f'/api/imports/{job["id"]}/save', json=lemon_drizzle())
    assert client.put(f'/api/imports/{job["id"]}/draft', json={'title': 'x'}).status_code == 409


def test_a_save_breaking_a_recipe_rule_is_422_and_the_job_stays_in_review(client, data_dir):
    job = import_text(client)
    put_draft(client, job['id'], {'title': 'Lemon drizzle'})
    body = lemon_drizzle() | {'lines': [{'quantity_text': '225 g', 'unit': 'g'}]}
    response = client.post(f'/api/imports/{job["id"]}/save', json=body)
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'][:3] == ['body', 'lines', 0]
    [row] = rows(data_dir)
    assert (row['status'], row['recipe_id']) == ('review', None)
    assert json.loads(row['draft'])['title'] == 'Lemon drizzle'
    assert rows(data_dir, 'SELECT id FROM recipe') == []


def test_a_failed_job_update_rolls_the_recipe_back(client, data_dir, monkeypatch):
    job = import_text(client)
    original = imports_repo._mark_saved

    def lose_the_race(conn, job_id, recipe_id):
        conn.execute(
            "UPDATE import_job SET status = 'saved', recipe_id = ?, draft = NULL, draft_version = NULL, "
            'draft_raw = NULL, draft_problem = NULL WHERE id = ?',
            (recipe_id, job_id),
        )
        return original(conn, job_id, recipe_id)

    monkeypatch.setattr(imports_repo, '_mark_saved', lose_the_race)
    assert client.post(f'/api/imports/{job["id"]}/save', json=lemon_drizzle()).status_code == 409
    assert rows(data_dir, 'SELECT id FROM recipe') == []
    assert rows(data_dir)[0]['status'] == 'review'


# ---- discarding and deleting ----


def test_discarding_deletes_the_job_and_its_file(client, data_dir):
    job = upload(client, PDF).json()
    assert len(stored_files(data_dir)) == 1
    response = client.delete(f'/api/imports/{job["id"]}')
    assert response.status_code == 204
    assert rows(data_dir) == []
    assert stored_files(data_dir) == []


def test_a_saved_job_cannot_be_discarded(client, data_dir):
    job = import_text(client)
    client.post(f'/api/imports/{job["id"]}/save', json=lemon_drizzle())
    assert client.delete(f'/api/imports/{job["id"]}').status_code == 409
    assert len(rows(data_dir)) == 1 and len(stored_files(data_dir)) == 1


def test_deleting_the_saved_recipe_removes_its_job_and_original(client, data_dir):
    job = import_text(client)
    recipe = client.post(f'/api/imports/{job["id"]}/save', json=lemon_drizzle()).json()
    assert client.delete(f'/api/recipes/{recipe["id"]}').status_code == 204
    assert rows(data_dir) == []
    assert stored_files(data_dir) == []


def test_start_up_sweeps_orphaned_originals_but_keeps_referenced_ones(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as client:
        import_text(client)
    [row] = rows(data_dir)
    orphan = data_dir / 'imports' / ('a' * 32 + '.pdf')
    orphan.write_bytes(PDF)
    then = time.time() - 2 * 60 * 60
    for path in (orphan, data_dir / row['original_path']):
        os.utime(path, (then, then))
    create_app(data_dir=data_dir)
    assert stored_files(data_dir) == [row['original_path'].split('/')[1]]


# ---- extraction from a page's schema.org data (#41) ----

# An invented recipe page: JSON-LD in a Yoast-style graph, in windows-1255 (as the header says), so the page is
# decoded by its charset before it is read. Every value below is worked out by hand from it.
RECIPE_PAGE = (
    '<html><head><title>עוגת לימון | Example</title>'
    '<script type="application/ld+json">{"@context":"https://schema.org","@graph":['
    '{"@type":"WebSite","name":"Example"},'
    '{"@type":"Recipe","name":"עוגת לימון","recipeYield":"8 servings","totalTime":"PT1H",'
    '"recipeIngredient":["200 g flour","3 large eggs"],'
    '"recipeInstructions":[{"@type":"HowToStep","text":"Bake at 180°C for 40 minutes."}]}]}</script>'
    '</head><body><h1>עוגת לימון</h1><p>Invented for tests.</p><script>var x = 1;</script></body></html>'
).encode('cp1255')


def recipe_site(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200, headers={'content-type': 'text/html; charset=windows-1255'}, stream=httpx.ByteStream(RECIPE_PAGE)
    )


def test_a_page_with_recipe_data_gets_its_draft(app, client):
    app.state.fetch_page = fake_fetch(handler=recipe_site)
    response = client.post('/api/imports/url', json={'url': 'https://example.com/lemon-cake?ref=feed'})
    assert response.status_code == 201, response.text
    job = response.json()
    assert (job['draft_version'], job['draft_raw'], job['draft_problem']) == (1, None, None)
    no_line_part = {
        'item_size': None,
        'ingredient_id': None,
        'sub_recipe_id': None,
        'sub_recipe_variant_id': None,
        'optional': False,
    }
    no_line_part |= {'prep_note': None, 'group_label': None, 'status': 'parsed'}
    no_line_part |= {'candidates': [], 'new_ingredient_name': None, 'recipe_offers': [], 'checked': []}
    no_step_part = {'duration_s': None, 'temperature': None, 'temperature_unit': None, 'confidence': {}}
    no_step_part |= {'suggested_inputs': []}  # the step names no line (#46)
    no_step_part |= {'checked': [], 'input_lines': [], 'input_steps': [], 'portions': [], 'photos': []}
    assert job['draft'] == {
        'title': 'עוגת לימון',
        'description': None,
        'yield_quantity': None,
        'yield_unit': None,
        'yield_label': None,
        'servings_low': 8,
        'servings_high': None,
        'work_time_s': None,
        'total_time_s': 3600,
        'complexity': None,
        'tin_size': None,
        'source': 'https://example.com/lemon-cake?ref=feed',  # the final URL: here, as entered
        'notes': None,
        'region': 'eu',  # grams and °C, and nothing against them
        'image_url': None,
        'variant_of_import': None,
        'variant_complete': False,
        'variant_cut_off': False,
        'variant_changes': [],
        'region_inferred': True,
        'region_clues': ['grams', '°C'],
        'tags': [],
        'extra_yields': [],
        'aliases': [],
        'alias_suggestions': [],
        'lines': [
            # Matched against the seeded catalogue (#43): "flour" alone is never guessed, only offered.
            no_line_part
            | {'text': '200 g flour', 'quantity_text': '200 g', 'quantity': 200, 'unit': 'g', 'name': 'flour'}
            | {'amount_in_brackets': False, 'assumed': [], 'range_low': None}
            | {'confidence': {'ingredient': 'low'}, 'new_ingredient_name': 'Flour'}
            | {'candidates': [{'ingredient_id': i, 'score': s} for i, s in FLOUR_CANDIDATES]},
            no_line_part
            | {'text': '3 large eggs', 'quantity_text': '3', 'quantity': 3, 'unit': None, 'name': 'eggs'}
            | {'amount_in_brackets': False, 'assumed': [], 'range_low': None}
            | {'item_size': 'l', 'confidence': {}, 'ingredient_id': EGG},
        ],
        'steps': [no_step_part | {'text': 'Bake at 180°C for 40 minutes.'}],
        'confidence': {},
        'checked': [],
        'measured_weight_g': None,
        'source_language': None,  # read from recipe data by our own code: never translated (#294)
    }
    # The list shows the draft's title.
    assert [summary['title'] for summary in client.get('/api/imports').json()] == ['עוגת לימון']


def test_a_matched_draft_that_fails_validation_is_kept_unmatched(app, client, monkeypatch):
    # Matching adds to every line; should that ever break the draft, the cook still gets it, unmatched.
    def breaks(draft, index):
        for line in draft['lines']:
            line['new_ingredient_name'] = 'x' * 201
        return draft

    monkeypatch.setattr(import_capture.ingredient_matching, 'match_draft', breaks)
    app.state.fetch_page = fake_fetch(handler=recipe_site)
    job = client.post('/api/imports/url', json={'url': 'https://example.com/lemon-cake'}).json()
    assert job['draft_raw'] is None and job['draft_problem'] is None
    assert [(line['name'], line['ingredient_id'], line['new_ingredient_name']) for line in job['draft']['lines']] == [
        ('flour', None, None),
        ('eggs', None, None),
    ]


# An invented sponge whose steps name its lines (#46): by name, by a shared last word, with a fraction.
SPONGE_PAGE = (
    b'<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"Recipe",'
    b'"name":"Invented sponge","recipeIngredient":["200 g butter","3 large eggs","100 g brown sugar",'
    b'"100 g caster sugar"],"recipeInstructions":["Beat the butter with half the eggs.","Stir in the sugar.",'
    b'"Bake for 30 minutes."]}</script></head><body></body></html>'
)


def sponge_site(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, headers={'content-type': 'text/html'}, stream=httpx.ByteStream(SPONGE_PAGE))


def test_a_pages_steps_get_suggested_inputs_for_the_cook_to_confirm(app, client):
    app.state.fetch_page = fake_fetch(handler=sponge_site)
    job = client.post('/api/imports/url', json={'url': 'https://example.com/sponge'}).json()

    def follows(step: int) -> dict:
        reason = f'follows on from step {step + 1}'
        return {'lines': [], 'steps': [step], 'mention': '', 'portion': None, 'confidence': 'low', 'reason': reason}

    assert [step['suggested_inputs'] for step in job['draft']['steps']] == [
        [
            {'lines': [0], 'steps': [], 'mention': 'butter', 'portion': None, 'confidence': 'high', 'reason': 'named'},
            {'lines': [1], 'steps': [], 'mention': 'eggs', 'portion': '½', 'confidence': 'high', 'reason': 'named'},
        ],
        # Two sugars, neither used yet: the first in the list (#484), offered at medium for the cook to confirm.
        [
            {
                'lines': [2],
                'steps': [],
                'mention': 'sugar',
                'portion': None,
                'confidence': 'medium',
                'reason': 'first unused sugar',
            },
            follows(0),
        ],
        [follows(1)],
    ]
    # Nothing is an input until the cook confirms it: saving the reviewed form takes the inputs it sends.
    body = {
        'title': 'Invented sponge',
        'lines': [
            {'quantity_text': '3', 'unit': None, 'ingredient_id': job['draft']['lines'][1]['ingredient_id']},
        ],
        'steps': [{'text': 'Beat the eggs.', 'input_lines': [0], 'portions': [{'line': 0, 'text': '½'}]}],
    }
    recipe = client.post(f'/api/imports/{job["id"]}/save', json=body)
    assert recipe.status_code == 201, recipe.text
    step = recipe.json()['steps'][0]
    assert step['input_line_ids'] == [recipe.json()['lines'][0]['id']]
    assert step['portions'][step['input_line_ids'][0]]['text'] == '½'


def test_a_catalogue_that_cannot_be_read_keeps_the_draft_unmatched(app, client, monkeypatch):
    def fails(conn):
        raise sqlite3.OperationalError('database is locked')

    monkeypatch.setattr(import_capture.catalogue_repo, 'catalogue_entries', fails)
    app.state.fetch_page = fake_fetch(handler=sponge_site)
    response = client.post('/api/imports/url', json={'url': 'https://example.com/sponge'})
    assert response.status_code == 201, response.text
    job = response.json()
    assert [line['ingredient_id'] for line in job['draft']['lines']] == [None] * 4
    # Lines are still named by their parsed names, so the steps still get suggestions.
    assert job['draft']['steps'][0]['suggested_inputs'][0]['lines'] == [0]


def test_a_draft_whose_suggestions_fail_keeps_its_matches(app, client, monkeypatch):
    def fails(draft, catalogue):
        raise RuntimeError('boom')

    monkeypatch.setattr(import_capture.step_inputs, 'suggest_step_inputs', fails)
    app.state.fetch_page = fake_fetch(handler=sponge_site)
    job = client.post('/api/imports/url', json={'url': 'https://example.com/sponge'}).json()
    assert job['draft']['lines'][1]['ingredient_id'] == EGG
    assert all(step['suggested_inputs'] == [] for step in job['draft']['steps'])


def test_a_pages_readable_text_is_served_as_plain_text(app, client):
    app.state.fetch_page = fake_fetch(handler=recipe_site)
    job = client.post('/api/imports/url', json={'url': 'https://example.com/lemon-cake'}).json()
    served = client.get(f'/api/imports/{job["id"]}/text')
    assert served.status_code == 200
    assert served.headers['content-type'] == 'text/plain; charset=utf-8'
    assert served.headers['x-content-type-options'] == 'nosniff'
    assert served.text == 'עוגת לימון | Example\nעוגת לימון\nInvented for tests.'  # no JSON-LD, no script


def test_a_pages_text_is_served_without_controls_or_bidi_overrides(app, client):
    body = '<html><body><p>Bake\u202e at 180\x07</p></body></html>'.encode()

    def handler(request):
        return httpx.Response(200, headers={'content-type': 'text/html'}, stream=httpx.ByteStream(body))

    app.state.fetch_page = fake_fetch(handler=handler)
    job = client.post('/api/imports/url', json={'url': 'https://example.com/odd'}).json()
    assert client.get(f'/api/imports/{job["id"]}/text').text == 'Bake at 180'


def test_a_page_with_no_readable_text_serves_empty_plain_text(app, client):
    # #241: all of the recipe in schema.org data, no title and an empty body, so no text at all.
    body = (
        b'<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"Recipe",'
        b'"name":"Invented pea soup","recipeIngredient":["300 g peas"]}</script></head><body></body></html>'
    )

    def handler(request):
        return httpx.Response(200, headers={'content-type': 'text/html'}, stream=httpx.ByteStream(body))

    app.state.fetch_page = fake_fetch(handler=handler)
    job = client.post('/api/imports/url', json={'url': 'https://example.com/pea-soup'}).json()
    assert job['draft']['title'] == 'Invented pea soup'
    served = client.get(f'/api/imports/{job["id"]}/text')
    assert served.status_code == 200
    # An empty text, typed as text: never an empty JSON body a client could read as an object.
    assert served.headers['content-type'] == 'text/plain; charset=utf-8'
    assert served.content == b''


# An invented archived page, served the way an archive served a real one: the header says UTF-8, the archive's
# toolbar is UTF-8, but the page itself is windows-1252 ("½" is the byte 0xBD), with no schema.org data and its
# ingredients written name first. Read strictly as UTF-8, "2½" came out "2\ufffd".
ARCHIVED_PAGE = (
    b'<html><head><title>Invented fudge</title></head><body>'
    + '<!-- BEGIN WAYBACK TOOLBAR INSERT --><div id="wm-ipp-base"><h1>The Wayback Machine – 2 captures</h1>'
    '<div>Café</div></div><!-- END WAYBACK TOOLBAR INSERT -->'.encode()
    + (
        '<h1>Fudge</h1><h2>Ingredients</h2><ul><li>Sugar 2½ cups (500g)</li><li>Evaporated milk 6 fl oz</li>'
        '<li>Butter 1 stick (112g)</li></ul><h2>Instructions</h2>'
        '<p>Stir everything in a pan over a low heat until smooth.</p></body></html>'
    ).encode('cp1252')
)


def test_an_archived_page_misdeclared_as_utf8_reads_its_name_first_lines(app, client):
    def handler(request):
        headers = {'content-type': 'text/html; charset=utf-8'}
        return httpx.Response(200, headers=headers, stream=httpx.ByteStream(ARCHIVED_PAGE))

    app.state.fetch_page = fake_fetch(handler=handler)
    job = client.post('/api/imports/url', json={'url': 'https://example.com/fudge'}).json()
    draft = job['draft']
    assert job['draft_problem'] is None
    assert draft['title'] == 'Fudge'  # the page's heading, not the toolbar's
    # By hand: 2½ cups and 500 g cannot be compared, so the grams are kept, the cups the alternate.
    keys = ('text', 'quantity_text', 'quantity', 'unit', 'name')
    read = [tuple(line[key] for key in keys) for line in draft['lines']]
    assert read == [
        ('Sugar 2½ cups (500g)', '2½ cups (500g)', 500, 'g', 'Sugar'),
        ('Evaporated milk 6 fl oz', '6 fl oz', 6, 'us_fl_oz', 'Evaporated milk'),
        ('Butter 1 stick (112g)', '1 stick (112g)', 112, 'g', 'Butter'),
    ]  # fmt: skip
    assert '\ufffd' not in json.dumps(job, ensure_ascii=False)
    text = client.get(f'/api/imports/{job["id"]}/text').text
    assert 'Sugar 2½ cups (500g)' in text
    assert 'Wayback' not in text and '\ufffd' not in text


def test_typed_text_is_its_own_text_and_a_pdf_has_none(client, data_dir):
    job = import_text(client, 'Lemon drizzle\n<b>not markup</b>')
    assert client.get(f'/api/imports/{job["id"]}/text').text == 'Lemon drizzle\n<b>not markup</b>'
    pdf = upload(client, PDF).json()
    assert client.get(f'/api/imports/{pdf["id"]}/text').status_code == 404
    assert client.get(f'/api/imports/{uuid.uuid4()}/text').status_code == 404
    row = rows(data_dir, 'SELECT original_path FROM import_job WHERE id = ?', (job['id'],))[0]
    (data_dir / row['original_path']).unlink()
    assert client.get(f'/api/imports/{job["id"]}/text').status_code == 404


def test_an_extractor_failure_keeps_the_job_with_the_reason(app, client, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError('a bug, not the page')

    monkeypatch.setattr(import_capture.schema_org, 'document_draft', broken)
    response = client.post('/api/imports/url', json={'url': 'http://example.com/r'})
    assert response.status_code == 201
    job = response.json()
    assert job['draft'] is None
    assert job['draft_problem'] == (
        "the page's schema.org Recipe data could not be read; fill the recipe in by hand beside the original"
    )


def test_a_page_whose_draft_is_too_large_keeps_it_as_raw_text(app, client):
    steps = [{'@type': 'HowToStep', 'text': f'{i} ' + 'stir ' * 1999} for i in range(150)]  # 150 x ~10 000
    body = (
        '<script type="application/ld+json">'
        + json.dumps({'@type': 'Recipe', 'name': 'Endless', 'recipeInstructions': steps})
        + '</script>'
    ).encode()

    def handler(request):
        return httpx.Response(200, headers={'content-type': 'text/html'}, stream=httpx.ByteStream(body))

    app.state.fetch_page = fake_fetch(handler=handler)
    job = client.post('/api/imports/url', json={'url': 'https://example.com/endless'}).json()
    assert job['draft'] is None
    assert job['draft_problem'] == 'the draft is larger than 1 MiB'
    assert 0 < len(job['draft_raw']) <= 1_048_576


def test_a_draft_put_keeps_an_image_url_and_clears_the_problem(app, client):
    job = client.post('/api/imports/url', json={'url': 'http://example.com/r'}).json()
    assert job['draft_problem'] is not None
    updated = put_draft(client, job['id'], {'title': 'Lemon drizzle', 'image_url': 'https://example.com/a.jpg'})
    assert updated['draft']['image_url'] == 'https://example.com/a.jpg'
    assert updated['draft_problem'] is None
    refused = client.put(f'/api/imports/{job["id"]}/draft', json={'image_url': 'javascript:alert(1)'})
    assert refused.status_code == 422


# ---- off the event loop ----


def test_every_import_route_runs_in_the_threadpool():
    routes = [route for route in imports_api.router.routes if isinstance(route, APIRoute)]
    assert (
        len(routes) == 26
    )  # 12, the review photo's three, the suggested photo's three (#220), the step photos' five (#310, #437), and a
    # reading's retry and state (#360), and the article introduction (#311)
    for route in routes:
        assert not inspect.iscoroutinefunction(route.endpoint), route.name


def test_raw_extractor_output_is_kept_as_clean_text(client, app):
    job = import_text(client)
    conn = db.connect(app.state.db_path)
    try:
        imports_repo.attach_extraction(conn, job['id'], '{"title": 5, "x": "\u202e\x00\ud800"}')
    finally:
        conn.close()
    read = client.get(f'/api/imports/{job["id"]}').json()
    assert read['draft_raw'] == '{"title": 5, "x": ""}'


# ---- a dual-unit amount: what its text reads alone, and an edited one saved (the precise measure kept) ----

SALT_BREAD = 'Invented salt bread\n\nIngredients\nSalt 1/2 tsp (3g)\nFlour 500 g\n\nMethod\nMix and bake.\n'


def test_a_draft_line_says_when_its_quantity_is_the_bracketed_amount_and_that_is_never_stored(client, data_dir):
    job = import_text(client, SALT_BREAD)
    salt, flour = job['draft']['lines']
    # The import keeps the bracketed 3 g in g, where the text's leading number is 1/2: the precise measure.
    assert (salt['quantity_text'], salt['quantity'], salt['unit'], salt['amount_in_brackets']) == (
        '1/2 tsp (3g)',
        3,
        'g',
        True,
    )
    assert (flour['quantity'], flour['amount_in_brackets']) == (500, False)
    put_draft(client, job['id'], job['draft'])
    [row] = rows(data_dir, 'SELECT draft FROM import_job WHERE id = ?', (job['id'],))
    assert 'amount_in_brackets' not in row['draft']  # worked out when served, never stored


def test_saving_progress_keeps_the_other_names_the_cook_added(client):
    # The review's "Also known as" (#268): kept with the progress, so leaving and coming back loses none.
    job = import_text(client)
    put_draft(client, job['id'], {'title': 'Vegan chocolate cake', 'aliases': ['Wacky cake', 'Depression cake']})
    draft = client.get(f'/api/imports/{job["id"]}').json()['draft']
    assert draft['aliases'] == ['Wacky cake', 'Depression cake']
    # Held to a recipe's caps; whether another recipe has the name is checked when the recipe is saved.
    too_many = {'aliases': [f'Cake {n}' for n in range(11)]}
    assert client.put(f'/api/imports/{job["id"]}/draft', json=too_many).status_code == 422


# ---- a draft changed on another device or tab (#378) ----


def test_a_draft_stored_from_an_older_version_is_refused_and_leaves_the_other_ones_edit(client):
    job = import_text(client)
    path = f'/api/imports/{job["id"]}'
    mine = client.put(f'{path}/draft', params={'updated_at': job['updated_at']}, json={'title': 'Scones, first'})
    assert mine.status_code == 200, mine.text
    first = mine.json()
    assert first['updated_at'] > job['updated_at']

    # Another page, still on the import as it was, is refused; nothing of it is stored.
    other = client.put(f'{path}/draft', params={'updated_at': job['updated_at']}, json={'title': 'Scones, other'})
    assert other.status_code == 409
    assert other.json()['code'] == 'import_changed'
    stored = client.get(path).json()
    assert (stored['draft']['title'], stored['updated_at']) == ('Scones, first', first['updated_at'])

    # From the version it is at now it is stored; and with none named, as before there was one.
    again = client.put(f'{path}/draft', params={'updated_at': first['updated_at']}, json={'title': 'Scones, other'})
    assert (again.status_code, again.json()['draft']['title']) == (200, 'Scones, other')
    assert put_draft(client, job['id'], {'title': 'Scones, unversioned'})['draft']['title'] == 'Scones, unversioned'


def test_a_draft_sent_again_after_its_answer_was_lost_is_no_conflict(client):
    job = import_text(client)
    path = f'/api/imports/{job["id"]}'
    params = {'updated_at': job['updated_at']}
    stored = client.put(f'{path}/draft', params=params, json={'title': 'Scones'}).json()
    again = client.put(f'{path}/draft', params=params, json={'title': 'Scones'})
    assert again.status_code == 200, again.text
    assert (again.json()['draft'], again.json()['updated_at']) == (stored['draft'], stored['updated_at'])


def test_an_import_changed_since_the_page_loaded_it_is_not_saved_as_a_recipe(client):
    job = import_text(client)
    path = f'/api/imports/{job["id"]}'
    now = put_draft(client, job['id'], {'title': 'Scones, as another page left them'})
    refused = client.post(f'{path}/save', json={'title': 'Scones', 'updated_at': job['updated_at']})
    assert (refused.status_code, refused.json()['code']) == (409, 'import_changed')
    assert client.get('/api/recipes').json() == []
    assert client.get(path).json()['status'] == 'review'

    saved = client.post(f'{path}/save', json={'title': 'Scones', 'updated_at': now['updated_at']})
    assert (saved.status_code, saved.json()['title']) == (201, 'Scones')


# ---- what a line's reading assumed, and its range: worked out when served (#376) ----

GUESSES = (
    'Invented seed loaf\n\nIngredients\n300 g flour\n1 cup milk\n2 T honey\n3 eggs\n2-3 tbsp seeds\n'
    'Salt\nZest of 2 lemons\n\nMethod\nMix and bake.\n'
)


def test_a_draft_line_says_what_its_reading_assumed_and_a_ranges_low_end_and_neither_is_stored(client, data_dir):
    job = import_text(client, GUESSES)
    lines = job['draft']['lines']
    # Loose text is at most medium throughout, so the confidence alone singles no line out...
    assert all('medium' in line['confidence'].values() for line in lines)
    # ...what the reading of each line assumed does: whose cup, a one-letter T, a count, a dropped amount.
    assert [(line['text'], line['assumed']) for line in lines] == [
        ('300 g flour', []),
        ('1 cup milk', ['unit']),
        ('2 T honey', ['unit']),
        ('3 eggs', ['unit', 'name']),
        ('2-3 tbsp seeds', []),
        ('Salt', []),  # nothing in it says how much, so nothing was missed
        ('Zest of 2 lemons', ['quantity', 'name']),
    ]
    # A range is kept at its high end; its low end is served beside it.
    assert [(line['quantity'], line['range_low']) for line in lines] == [
        (300, None),
        (1, None),
        (2, None),
        (3, None),
        (3, 2),
        (None, None),
        (None, None),
    ]
    updated = put_draft(client, job['id'], job['draft'])
    assert updated['draft']['lines'] == lines  # sent back as served: taken, and worked out again
    [row] = rows(data_dir, 'SELECT draft FROM import_job WHERE id = ?', (job['id'],))
    assert 'assumed' not in row['draft']
    assert 'range_low' not in row['draft']


def test_a_line_written_name_first_assumes_its_order(client):
    job = import_text(client, 'Invented cream\n\nIngredients\nHeavy Cream 200 ml\n\nMethod\nWhip.\n')
    assert job['draft']['lines'][0]['assumed'] == ['quantity', 'unit', 'name']
