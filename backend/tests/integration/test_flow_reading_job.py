"""A model's reading as a background job (#360): read → 202 → poll → done → review → save, and its failures.

The review asks for a reading and gets 202 at once; it polls `GET .../reading` until the reading ends, then reads the
import and starts afresh from its draft. A page reloaded meanwhile sees the reading going on and polls the same way.
While it reads, the import can't be edited. A failure says why, and "Try again" reads a reply already received at no
charge. The model is `model_fakes.FakeExtractor` at the provider interface; its `gate` holds a reply back.
"""

import threading

import pytest
from flows import EGG, FLOUR, form_line, get, post, put, review_body
from images import encode
from model_fakes import FakeExtractor, OnlyReader, ok, unreachable
from PIL import Image
from reading import finish, start

from recipeasy.services import model_extraction


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.readers = OnlyReader(fake)
    return fake


def upload_photo(client):
    data = encode(Image.new('RGB', (64, 48), 'white'), 'PNG')
    response = client.post('/api/imports/file', files={'file': ('card.png', data, 'image/png')})
    assert response.status_code == 201, response.text
    return response.json()


def spent(client):
    return get(client, '/api/model-usage')['month_spent_usd']


def test_read_poll_done_review_save_with_a_reload_and_an_edit_refused_while_it_reads(client, extractor):
    job = upload_photo(client)
    base = f'/api/imports/{job["id"]}'
    extractor.gate = threading.Event()
    extractor.replies = [ok()]  # the invented honey cake: 200 g flour, 3 eggs, 100 g honey

    started = start(client, f'{base}/extract?reader=anthropic')
    assert started['state'] in ('queued', 'running') and started['finished_at'] is None
    assert extractor.started.wait(10)

    # The page polls; a reload reads the import and finds the reading going on.
    assert get(client, f'{base}/reading')['state'] == 'running'
    reloaded = get(client, base)
    assert (reloaded['reading']['state'], reloaded['extraction']['state'], reloaded['draft']) == (
        'running',
        'running',
        None,
    )
    # Typed in the meanwhile and saved as progress: refused, the import is held by the reading.
    refused = client.put(f'{base}/draft', json={'title': 'Typed while it read', 'lines': [], 'steps': []})
    assert (refused.status_code, refused.json()['code']) == (409, 'import_reading')

    extractor.gate.set()
    finish(client)
    assert get(client, f'{base}/reading')['state'] == 'done'

    review = get(client, base)
    assert (review['reading']['state'], review['extraction']['state'], review['model_outcome']) == (
        'done',
        'available',
        'ok',
    )
    draft = review['draft']
    assert draft['title'] == 'Invented honey cake'
    flour, eggs, honey = draft['lines']
    honey_id = post(client, '/api/ingredients', {'name': 'Test acacia honey'})['id']
    body = review_body(
        draft,
        [
            form_line(flour, ingredient_id=FLOUR),
            form_line(eggs, ingredient_id=EGG),
            form_line(honey, ingredient_id=honey_id),
        ],
    )
    recipe = post(client, f'{base}/save', body)
    view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered')
    assert view['title'] == 'Invented honey cake'
    assert [line['text'] for line in view['lines']] == ['200 g', '3', '100 g']


def test_a_failure_says_why_and_try_again_reads_the_reply_already_received_at_no_charge(client, extractor, monkeypatch):
    job = upload_photo(client)
    base = f'/api/imports/{job["id"]}'

    # No reply at all: the reason is kept, and trying again is a new call.
    extractor.replies = [unreachable()]
    start(client, f'{base}/extract?reader=anthropic')
    finish(client)
    reading = get(client, f'{base}/reading')
    assert (reading['state'], reading['error_code']) == ('failed', 'model_unreachable')
    assert reading['retry_sends'] == 'original'
    assert reading['error'] == 'The model could not be reached; try again'
    assert get(client, base)['draft'] is None
    nothing = spent(client)

    # This time the reply arrives, and a fault past it fails the reading: the reply is kept.
    real = model_extraction.prepare_draft
    monkeypatch.setattr(model_extraction, 'prepare_draft', lambda *args, **kwargs: 1 / 0)
    extractor.replies = [ok()]
    start(client, f'{base}/extract/retry')
    finish(client)
    reading = get(client, f'{base}/reading')
    assert (reading['state'], reading['error_code'], reading['retry_sends']) == ('failed', 'failed', 'steps')
    paid = spent(client)
    assert paid > nothing
    assert len(extractor.sent) == 2

    # Try again: the kept reply is read, nothing is sent for it, and its cost is not counted twice.
    monkeypatch.setattr(model_extraction, 'prepare_draft', real)
    start(client, f'{base}/extract/retry')
    finish(client)
    review = get(client, base)
    assert (review['reading']['state'], review['draft']['title']) == ('done', 'Invented honey cake')
    assert len(extractor.sent) == 2
    assert spent(client) == paid  # the step inputs asked over the draft cost nothing here (input_tokens=0)
    # And the import can be edited again.
    edited = put(client, f'{base}/draft', review['draft'] | {'title': 'Invented acacia cake'})
    assert edited['draft']['title'] == 'Invented acacia cake'
