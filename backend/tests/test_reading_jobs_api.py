"""A model's reading of an import runs as a background job (#360): 202 at once, a state to poll, the import locked.

The model is `FakeExtractor` (tests/model_fakes.py); its `gate` holds a reading mid-call. Invented content only.
"""

import dataclasses
import sqlite3
import threading
import time
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from images import encode
from model_fakes import FakeExtractor, OnlyReader, ok, unreachable
from PIL import Image
from reading import failed, finish, read, start

from recipeasy import db
from recipeasy.main import create_app
from recipeasy.services import model_extraction


@pytest.fixture
def extractor():
    return FakeExtractor()


@pytest.fixture
def app(data_dir, extractor):
    application = create_app(data_dir=data_dir)
    application.state.readers = OnlyReader(extractor)
    return application


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def upload(client) -> dict:
    data = encode(Image.new('RGB', (64, 48), 'white'), 'PNG')
    response = client.post('/api/imports/file', files={'file': ('card.png', data, 'image/png')})
    assert response.status_code == 201, response.text
    return response.json()


# The ledger's rows (outcome, tokens in, out): the reading's call, then the step inputs asked over its draft (#484).
READ, STEPS = ('ok', None, None), ('ok', 0, 0)


def connect(data_dir) -> sqlite3.Connection:
    return db.connect(data_dir / db.DATABASE_FILENAME)


def ledger(data_dir) -> list[tuple]:
    conn = connect(data_dir)
    try:
        return [tuple(row) for row in conn.execute('SELECT outcome, input_tokens, output_tokens FROM model_usage')]
    finally:
        conn.close()


def held(extractor: FakeExtractor) -> threading.Event:
    """Hold the model's next reply until the returned event is set."""
    extractor.gate = threading.Event()
    return extractor.gate


def wait_started(extractor: FakeExtractor) -> None:
    assert extractor.started.wait(10), 'the model was never asked'


# ---- read, poll, done ----


def test_the_read_request_answers_202_at_once_and_the_reading_ends_done_with_its_draft(client, extractor, data_dir):
    job = upload(client)
    gate = held(extractor)
    started = start(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    assert started['state'] in ('queued', 'running')  # answered before the model replied
    assert (started['provider'], started['error'], started['finished_at']) == ('anthropic', None, None)
    wait_started(extractor)
    polled = client.get(f'/api/imports/{job["id"]}/reading').json()
    assert polled['state'] == 'running'
    assert client.get(f'/api/imports/{job["id"]}').json()['extraction']['state'] == 'running'

    gate.set()
    finish(client)

    polled = client.get(f'/api/imports/{job["id"]}/reading').json()
    assert polled['state'] == 'done' and polled['finished_at'] is not None and polled['error'] is None
    assert polled['reply_kept'] is False  # let go once the draft is stored
    out = client.get(f'/api/imports/{job["id"]}').json()
    assert out['draft']['title'] == 'Invented honey cake'
    assert (out['model_outcome'], out['extraction']['state']) == ('ok', 'available')
    assert ledger(data_dir) == [READ, STEPS]  # its calls, settled


def test_a_second_request_while_it_reads_is_refused_and_follows_the_running_one(client, extractor):
    job, other = upload(client), upload(client)
    gate = held(extractor)
    start(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    wait_started(extractor)
    again = client.post(f'/api/imports/{job["id"]}/extract?reader=anthropic')
    assert (again.status_code, again.json()['code']) == (409, 'extraction_running')
    elsewhere = client.post(f'/api/imports/{other["id"]}/extract?reader=anthropic')
    assert (elsewhere.status_code, elsewhere.json()['code']) == (409, 'extraction_running')
    assert client.get(f'/api/imports/{other["id"]}/reading').json()['state'] is None  # nothing claimed
    gate.set()
    finish(client)
    assert len(extractor.sent) == 1


def test_the_claim_is_atomic_two_requests_at_once_start_one_reading(client, extractor):
    job = upload(client)
    gate = held(extractor)
    answers = []
    barrier = threading.Barrier(2)

    def ask():
        barrier.wait()
        answers.append(client.post(f'/api/imports/{job["id"]}/extract?reader=anthropic').status_code)

    threads = [threading.Thread(target=ask) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    gate.set()
    finish(client)
    assert sorted(answers) == [202, 409]
    assert len(extractor.sent) == 1


def test_what_may_not_start_is_answered_at_once_with_nothing_claimed(client, extractor):
    job = read(client, f'/api/imports/{upload(client)["id"]}/extract?reader=anthropic')
    has_draft = client.post(f'/api/imports/{job["id"]}/extract?reader=anthropic')
    assert (has_draft.status_code, has_draft.json()['code']) == (409, 'has_draft')
    assert client.get(f'/api/imports/{job["id"]}/reading').json()['state'] == 'done'  # unchanged
    assert client.post('/api/imports/no-such-import/extract?reader=anthropic').status_code == 404


# ---- locked while it reads: option (a) ----


def test_while_it_reads_the_import_cannot_be_edited_saved_or_discarded_but_others_can(client, extractor):
    other = read(client, f'/api/imports/{upload(client)["id"]}/extract?reader=anthropic')
    job = upload(client)
    gate = held(extractor)
    start(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    wait_started(extractor)
    base = f'/api/imports/{job["id"]}'
    draft = other['draft'] | {'title': 'Invented lime loaf'}
    refused = [
        client.put(f'{base}/draft', json=draft),
        client.post(f'{base}/save', json={'title': 'Invented lime loaf'}),
        client.delete(base),
        client.put(f'{base}/photo', files={'file': ('p.png', encode(Image.new('RGB', (8, 8)), 'PNG'), 'image/png')}),
        client.delete(f'{base}/photo'),
    ]
    assert [(r.status_code, r.json()['code']) for r in refused] == [(409, 'import_reading')] * len(refused)
    # Another import, and the recipes, stay editable meanwhile.
    edited = client.put(f'/api/imports/{other["id"]}/draft', json=draft)
    assert edited.status_code == 200, edited.text
    assert client.post('/api/recipes', json={'title': 'Invented plain scone'}).status_code == 201

    gate.set()
    finish(client)
    assert client.get(base).json()['draft']['title'] == 'Invented honey cake'  # nothing was changed under it
    assert client.put(f'{base}/draft', json=draft).status_code == 200  # and now it can be


# ---- failed, and tried again ----


def test_a_failure_before_any_reply_is_kept_with_its_reason_and_trying_again_sends_a_new_call(
    client, extractor, data_dir
):
    extractor.replies = [unreachable(), ok()]
    job = upload(client)
    reading = failed(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    assert reading['error_code'] == 'model_unreachable'
    assert reading['error'] == 'The model could not be reached; try again'
    assert reading['reply_kept'] is False  # so trying again is a new call, at its likely cost
    assert client.get(f'/api/imports/{job["id"]}').json()['draft'] is None  # the import as it was
    # A failed reading holds nothing: the import can be edited again.
    assert client.delete(f'/api/imports/{upload(client)["id"]}').status_code == 204

    again = read(client, f'/api/imports/{job["id"]}/extract/retry')
    assert again['draft']['title'] == 'Invented honey cake'
    assert len(extractor.sent) == 2
    assert ledger(data_dir) == [('error', None, None), READ, STEPS]


def test_a_failure_after_the_reply_arrived_keeps_it_and_trying_again_reads_it_at_no_charge(
    client, extractor, data_dir, monkeypatch
):
    job = upload(client)
    real = model_extraction.prepare_draft

    def broken(*args, **kwargs):
        raise RuntimeError('an invented bug past the reply')

    monkeypatch.setattr(model_extraction, 'prepare_draft', broken)
    reading = failed(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    assert (reading['error_code'], reading['reply_kept']) == ('failed', True)
    assert 'invented bug' not in reading['error']  # the server's words, never the exception's
    assert len(extractor.sent) == 1
    assert ledger(data_dir) == [READ]  # it failed before the step inputs were asked

    monkeypatch.setattr(model_extraction, 'prepare_draft', real)
    extractor.replies = [unreachable()]  # were the model asked again, this reading would fail
    again = read(client, f'/api/imports/{job["id"]}/extract/retry')
    assert again['draft']['title'] == 'Invented honey cake'
    assert len(extractor.sent) == 1  # nothing sent again
    assert ledger(data_dir) == [READ, STEPS]  # nor charged again: only the step inputs, never asked before, are
    assert again['reading']['reply_kept'] is False


def test_a_new_reading_lets_the_kept_reply_go_and_asks_again(client, extractor, data_dir, monkeypatch):
    job = upload(client)
    monkeypatch.setattr(model_extraction, 'prepare_draft', lambda *a, **k: 1 / 0)
    failed(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    monkeypatch.undo()
    read(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    assert len(extractor.sent) == 2


def test_only_a_failed_reading_is_tried_again(client, extractor):
    job = upload(client)
    never = client.post(f'/api/imports/{job["id"]}/extract/retry')
    assert (never.status_code, never.json()['code']) == (409, 'not_failed')
    read(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    done = client.post(f'/api/imports/{job["id"]}/extract/retry')
    assert (done.status_code, done.json()['code']) == (409, 'not_failed')


def test_a_reading_over_the_monthly_cap_fails_with_its_code_and_sends_nothing(client, extractor, app):
    app.state.budget = dataclasses.replace(app.state.budget, monthly_cap_usd=Decimal(0))
    reading = failed(client, f'/api/imports/{upload(client)["id"]}/extract?reader=anthropic')
    assert reading['error_code'] == 'over_budget'
    assert extractor.sent == []


# ---- stopped, crashed ----


def test_a_reading_left_going_on_by_a_crash_is_marked_interrupted_at_start_up(data_dir, extractor):
    with TestClient(create_app(data_dir=data_dir)) as client:
        job = upload(client)
    conn = connect(data_dir)
    conn.execute(
        "UPDATE import_job SET reading_state = 'running', reading_provider = 'anthropic', "
        "reading_started_at = '2026-12-27T18:00:00.000Z' WHERE id = ?",
        (job['id'],),
    )
    conn.close()

    app = create_app(data_dir=data_dir)
    app.state.readers = OnlyReader(extractor)
    with TestClient(app) as client:
        reading = client.get(f'/api/imports/{job["id"]}/reading').json()
        assert (reading['state'], reading['error_code']) == ('failed', 'interrupted')
        assert reading['error'] == 'The server stopped while the model was reading this import. Try again.'
        assert client.put(f'/api/imports/{job["id"]}/photo', files={'file': ('p.png', encode(
            Image.new('RGB', (8, 8)), 'PNG'), 'image/png')}).status_code == 200  # fmt: skip
        assert read(client, f'/api/imports/{job["id"]}/extract/retry')['draft'] is not None


def test_a_stop_waits_briefly_then_marks_it_interrupted_and_what_it_reads_later_is_not_stored(
    client, extractor, data_dir
):
    job = upload(client)
    gate = held(extractor)
    start(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    wait_started(extractor)
    began = time.monotonic()
    client.app.state.readings.stop(timeout=0.2)
    assert time.monotonic() - began < 5
    reading = client.get(f'/api/imports/{job["id"]}/reading').json()
    assert (reading['state'], reading['error_code']) == ('failed', 'interrupted')

    gate.set()  # the model answers after all
    finish(client)
    out = client.get(f'/api/imports/{job["id"]}').json()
    assert (out['draft'], out['model_outcome'], out['reading']['state']) == (None, None, 'failed')
    assert out['reading']['reply_kept'] is True  # its reply is kept: trying again costs nothing more
    assert ledger(data_dir) == [READ]  # and its cost is settled; nothing else was asked


def test_an_import_gone_mid_reading_stores_nothing_but_its_cost_is_settled(client, extractor, data_dir):
    job = upload(client)
    gate = held(extractor)
    start(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    wait_started(extractor)
    conn = connect(data_dir)  # past the lock, as nothing in the app can
    conn.execute('DELETE FROM import_job WHERE id = ?', (job['id'],))
    conn.close()
    gate.set()
    finish(client)
    assert client.get(f'/api/imports/{job["id"]}').status_code == 404
    assert client.get('/api/imports').json() == []  # no sibling, nothing stored
    assert [row[0] for row in ledger(data_dir)] == ['ok']
    # and the slot is free for the next one
    assert read(client, f'/api/imports/{upload(client)["id"]}/extract?reader=anthropic')['draft'] is not None


# ---- short transactions ----


def test_a_requests_write_held_open_while_the_job_stores_its_reply_and_both_succeed(client, extractor, data_dir):
    job, other = upload(client), upload(client)
    gate = held(extractor)
    start(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    wait_started(extractor)
    # A request's write on another connection, its transaction open while the reply arrives and is kept and stored.
    writer = connect(data_dir)
    writer.execute('BEGIN IMMEDIATE')
    writer.execute("UPDATE import_job SET original_name = 'invented-renamed.png' WHERE id = ?", (other['id'],))
    gate.set()
    time.sleep(1)  # the job waits on the write lock meanwhile (busy_timeout), never failing
    writer.execute('COMMIT')
    writer.close()
    finish(client)

    assert client.get(f'/api/imports/{job["id"]}').json()['draft']['title'] == 'Invented honey cake'
    assert client.get(f'/api/imports/{other["id"]}').json()['original_name'] == 'invented-renamed.png'
