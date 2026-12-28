"""A web import's article introduction (#311): offered beside the recipe data's description, or filled in for it.

Read by `domain/article.py` from the stored page; nothing new is stored. No test touches the network: the app's fetch
is the real fetcher over an `httpx.MockTransport` and a fake resolver. Every page here is invented.
"""

import json
import socket
from functools import partial

import httpx
import pytest
from fastapi.testclient import TestClient

from recipeasy import db, imports
from recipeasy.fetcher import fetch_page
from recipeasy.main import create_app
from recipeasy.repositories import imports as imports_repo

PUBLIC = '93.184.216.34'
FIRST = 'This loaf came out of a wet afternoon and a bowl of lemons that needed using up.'
SECOND = 'It keeps for three days, wrapped, and is better on the second.'
INTRO = f'{FIRST}\n\n{SECOND}'
ARTICLE = (
    '<h1>Invented lemon loaf</h1>'
    '<p>By Test Baker</p>'
    f'<p>{FIRST}</p>'
    '<p>Sign up for our newsletter and never miss a recipe.</p>'
    f'<p>{SECOND}</p>'
    '<h2>Ingredients</h2><ul><li>200 g flour</li><li>3 eggs</li></ul>'
    '<h2>Method</h2><ol><li>Bake at 180 C for 40 minutes.</li></ol>'
)


def page(body: str = ARTICLE, *, description: str | None = 'A quick lemon loaf.', data: bool = True) -> bytes:
    """An invented recipe page: its article, and schema.org Recipe data (with `description`) unless not `data`."""
    recipe = {
        '@context': 'https://schema.org',
        '@type': 'Recipe',
        'name': 'Invented lemon loaf',
        'recipeIngredient': ['200 g flour', '3 eggs'],
        'recipeInstructions': ['Bake at 180 C for 40 minutes.'],
    }
    if description is not None:
        recipe['description'] = description
    script = f'<script type="application/ld+json">{json.dumps(recipe)}</script>' if data else ''
    return f'<html><head>{script}</head><body><article>{body}</article></body></html>'.encode()


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Fail any test that reaches for a real socket or real DNS, instead of quietly going online."""

    def refuse(*args, **kwargs):
        raise AssertionError('a test tried to use the real network')

    monkeypatch.setattr(socket, 'create_connection', refuse)
    monkeypatch.setattr(socket, 'getaddrinfo', refuse)


@pytest.fixture
def app(data_dir):
    return create_app(data_dir=data_dir)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def import_page(app, client, body: bytes) -> dict:
    """Import `body` as the page at an invented address; the job as the review first reads it."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={'content-type': 'text/html; charset=utf-8'}, stream=httpx.ByteStream(body))

    app.state.fetch_page = partial(
        fetch_page, resolve=lambda host, port: [PUBLIC], transport=httpx.MockTransport(handler)
    )
    response = client.post('/api/imports/url', json={'url': 'https://example.com/lemon-loaf'})
    assert response.status_code == 201, response.text
    return response.json()


def choice(client, job_id: str) -> dict:
    """What the review is offered: the introduction, and the recipe data's own description to go back to."""
    response = client.get(f'/api/imports/{job_id}/introduction')
    assert response.status_code == 200, response.text
    return response.json()


def introduction(client, job_id: str) -> str | None:
    return choice(client, job_id)['introduction']


def test_the_recipe_data_s_description_is_kept_and_the_introduction_offered(app, client):
    job = import_page(app, client, page())
    # The recipe data's own words stay, as sure as before: the introduction is only offered.
    assert job['draft']['description'] == 'A quick lemon loaf.'
    assert 'description' not in job['draft']['confidence']
    # The byline and the newsletter prompt are left out; the two paragraphs are parted by a blank line.
    assert choice(client, job['id']) == {'introduction': INTRO, 'description': 'A quick lemon loaf.'}


def test_the_data_s_description_is_offered_back_whatever_the_saved_draft_holds(app, client):
    job = import_page(app, client, page())
    # The cook used the introduction and saved the draft: the draft no longer holds the data's words.
    saved = client.put(f'/api/imports/{job["id"]}/draft', json=job['draft'] | {'description': INTRO})
    assert saved.status_code == 200, saved.text
    assert saved.json()['draft']['description'] == INTRO
    # Read again from the original, they are still there to go back to.
    assert choice(client, job['id']) == {'introduction': INTRO, 'description': 'A quick lemon loaf.'}


def test_the_data_s_description_is_cleaned_as_the_draft_s(app, client):
    job = import_page(app, client, page(description='A quick <b>lemon</b> loaf\u202e for tea.'))
    assert job['draft']['description'] == 'A quick lemon loaf for tea.'
    assert choice(client, job['id'])['description'] == 'A quick lemon loaf for tea.'


def test_with_no_description_in_the_data_the_introduction_is_filled_in_as_unsure(app, client):
    job = import_page(app, client, page(description=None))
    assert job['draft']['description'] == INTRO
    # Medium, not low: unsure, for the cook to check, but read, so it does not stand in the way of saving.
    assert job['draft']['confidence']['description'] == 'medium'
    # Nothing to go back to.
    assert choice(client, job['id']) == {'introduction': INTRO, 'description': None}


def test_a_blank_description_in_the_data_is_no_description(app, client):
    job = import_page(app, client, page(description='   '))
    assert (job['draft']['description'], job['draft']['confidence']['description']) == (INTRO, 'medium')


def test_a_page_read_from_its_text_has_the_introduction_filled_in(app, client):
    job = import_page(app, client, page(data=False))
    assert job['draft']['title'] == 'Invented lemon loaf'
    assert (job['draft']['description'], job['draft']['confidence']['description']) == (INTRO, 'medium')
    assert choice(client, job['id']) == {'introduction': INTRO, 'description': None}


def test_a_page_with_no_introduction_offers_none_and_fills_in_nothing(app, client):
    bare = '<h1>Invented lemon loaf</h1><h2>Ingredients</h2><ul><li>200 g flour</li></ul>'
    job = import_page(app, client, page(bare, description=None))
    assert job['draft']['description'] is None
    assert 'description' not in job['draft']['confidence']
    assert introduction(client, job['id']) is None


def test_the_introduction_is_plain_text_never_the_page_s_markup(app, client):
    # A script, markup and a bidi override in the article: only the words reach the review.
    hostile = (
        '<h1>Invented lemon loaf</h1>'
        '<p>A loaf <b>for</b> a wet <script>alert(1)</script>afternoon\u202e, with lemons that needed using up.</p>'
        '<h2>Ingredients</h2><ul><li>200 g flour</li></ul>'
    )
    job = import_page(app, client, page(hostile, description=None))
    expected = 'A loaf for a wet afternoon, with lemons that needed using up.'
    assert introduction(client, job['id']) == expected
    assert job['draft']['description'] == expected


def test_typed_text_has_no_article_to_offer(client):
    response = client.post('/api/imports/text', json={'text': 'Invented toast\n\n1 slice bread\n\nToast it.'})
    assert response.status_code == 201, response.text
    assert choice(client, response.json()['id']) == {'introduction': None, 'description': None}


def test_an_unknown_import_or_a_missing_original_has_no_introduction(app, client, data_dir):
    assert client.get('/api/imports/no-such-import/introduction').status_code == 404
    job = import_page(app, client, page())
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        stored = imports_repo.get_job(conn, job['id']).original_path
    finally:
        conn.close()
    path = imports.locate(data_dir, stored)
    assert path is not None
    path.unlink()
    assert client.get(f'/api/imports/{job["id"]}/introduction').status_code == 404
