"""A model's reading of an import runs as a background job (#360): 202 at once, a state to poll, the import locked.

The model is `FakeExtractor` (tests/model_fakes.py); its `gate` holds a reading mid-call. Invented content only.
"""

import dataclasses
import sqlite3
import threading
import time
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes, unreachable
from PIL import Image
from reading import failed, finish, read, start

from recipeasy import db, locks
from recipeasy.main import create_app
from recipeasy.repositories import imports as imports_repo
from recipeasy.services import model_extraction, reading_jobs, tag_suggestion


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
    assert polled['retry_sends'] is None  # it did not fail
    assert imports_repo.kept_replies(connect(data_dir), job['id']) == {}  # let go once stored
    out = client.get(f'/api/imports/{job["id"]}').json()
    assert out['draft']['title'] == 'Invented honey cake'
    assert (out['model_outcome'], out['extraction']['state']) == ('ok', 'available')
    assert ledger(data_dir) == [READ, STEPS]  # its calls, settled


@pytest.mark.parametrize(
    ('reply', 'state', 'title'), [(ok(), 'done', 'Invented honey cake'), (unreachable(), 'failed', None)]
)
def test_a_reading_that_has_ended_is_not_shown_going_on_while_its_thread_lets_the_model_go(
    client, app, extractor, monkeypatch, reply, state, title
):
    """Its end is stored before its thread gives the model back (#565): the import looked up in between is not
    'running', which kept the page waiting for nothing, its form out of reach, until it looked again 5 s later."""
    job = upload(client)
    extractor.replies = [reply]
    slot = app.state.extraction
    giving_back, let_go = threading.Event(), threading.Event()
    give_back = slot.give_back

    def held_back() -> None:
        giving_back.set()
        let_go.wait(10)
        give_back()

    monkeypatch.setattr(slot, 'give_back', held_back)
    start(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    try:
        assert giving_back.wait(10), 'the reading never ended'
        assert slot.job_id == job['id']  # the model not let go yet
        out = client.get(f'/api/imports/{job["id"]}').json()
        assert out['reading']['state'] == state
        assert (out['draft'] or {}).get('title') == title
        assert out['extraction']['state'] == 'available'
        # Still one reading at a time: another waits for the model to be let go.
        again = client.post(f'/api/imports/{job["id"]}/extract?reader=anthropic&replace=true')
        assert (again.status_code, again.json()['code']) == (409, 'extraction_running')
    finally:
        let_go.set()
        finish(client)
    assert client.get(f'/api/imports/{job["id"]}').json()['extraction']['state'] == 'available'


def test_a_reading_that_ends_while_the_import_is_looked_up_is_shown_ended_with_the_model_free(
    client, app, extractor, monkeypatch
):
    """Seen going on, then ended by the time the import itself is read (#565): shown as it is then, the model free,
    not with the draft it stored and the model said to be still at it."""
    job = upload(client)
    gate = held(extractor)
    slot = app.state.extraction
    given_back = threading.Event()
    give_back = slot.give_back

    def let_go() -> None:
        give_back()
        given_back.set()

    monkeypatch.setattr(slot, 'give_back', let_go)
    start(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    wait_started(extractor)
    get_job = imports_repo.get_job
    ended = []

    def ends_first(conn, job_id):
        # The request's own look, after its reading and extraction were worked out: the reading ends just before it.
        if threading.current_thread().name != 'recipeasy-reading' and not ended:
            ended.append(job_id)
            gate.set()
            assert given_back.wait(10), 'the reading did not end'
        return get_job(conn, job_id)

    monkeypatch.setattr(imports_repo, 'get_job', ends_first)
    out = client.get(f'/api/imports/{job["id"]}').json()
    finish(client)
    assert ended == [job['id']]
    assert (out['reading']['state'], out['draft']['title']) == ('done', 'Invented honey cake')
    assert out['extraction']['state'] == 'available'


def test_a_second_request_while_it_reads_is_refused_and_follows_the_running_one(client, extractor):
    job, other = upload(client), upload(client)
    gate = held(extractor)
    start(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    wait_started(extractor)
    again = client.post(f'/api/imports/{job["id"]}/extract?reader=anthropic')
    assert (again.status_code, again.json()['code']) == (409, 'extraction_running')
    elsewhere = client.post(f'/api/imports/{other["id"]}/extract?reader=anthropic')
    assert (elsewhere.status_code, elsewhere.json()['code']) == (409, 'extraction_running')
    # What holds the model (#583): the first import's reading, by the name it has so far.
    busy = elsewhere.json()['busy']
    assert (busy['kind'], busy['import_id'], busy['title']) == ('import_reading', job['id'], 'card.png')
    assert isinstance(busy['elapsed_s'], int) and busy['elapsed_s'] >= 0
    assert client.get(f'/api/imports/{other["id"]}/reading').json()['state'] is None  # nothing claimed
    gate.set()
    finish(client)
    assert len(extractor.sent) == 1


def test_a_reading_asked_for_while_tags_are_suggested_is_refused_saying_so(client, app, extractor):
    """#583: the model suggesting tags for 4 minutes; nothing is claimed or sent."""
    job = upload(client)
    slot = app.state.extraction
    times = [20.0]
    slot.clock = lambda: times[0]
    with slot.hold(tag_suggestion.SLOT_NAME, kind='tag_suggestions'):
        times[0] = 20.0 + 4 * 60
        refused = client.post(f'/api/imports/{job["id"]}/extract?reader=anthropic')
    body = refused.json()
    assert (refused.status_code, body['code']) == (409, 'extraction_running')
    assert body['busy'] == {
        'kind': 'tag_suggestions',
        'import_id': None,
        'title': None,
        'elapsed_s': 240,
        'batch': None,
        'batches': None,
    }  # the synchronous call names no batch
    assert client.get(f'/api/imports/{job["id"]}/reading').json()['state'] is None
    assert extractor.sent == []


def test_an_import_found_being_read_when_claimed_is_refused_naming_it(client, extractor, monkeypatch):
    """The slot was free, yet the import's reading is going on (a race with another request): it says so (#583)."""
    job = upload(client)
    monkeypatch.setattr(imports_repo, 'claim_reading', lambda *args, **kwargs: False)
    refused = client.post(f'/api/imports/{job["id"]}/extract?reader=anthropic')
    body = refused.json()
    assert (refused.status_code, body['code']) == (409, 'extraction_running')
    assert body['busy'] == {
        'kind': 'import_reading',
        'import_id': job['id'],
        'title': 'card.png',
        'elapsed_s': None,
        'batch': None,
        'batches': None,
    }
    assert extractor.sent == []


def test_a_reading_started_while_a_batch_run_holds_the_model_fails_saying_so(client, extractor, data_dir):
    """The slot is the server's, so the reading starts; the lock file a batch run holds is met in its thread (#583)."""
    job = upload(client)
    with model_extraction.across_processes(data_dir, program='batch'):
        reading = failed(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    assert (reading['state'], reading['error_code']) == ('failed', 'extraction_running')
    assert reading['error'] == 'a batch import on this PC is using the model; try again when it finishes'
    assert extractor.sent == []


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
    assert reading['retry_sends'] == 'original'  # so trying again is a new call, at its likely cost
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
    assert (reading['error_code'], reading['retry_sends']) == ('failed', 'steps')  # the step question is left
    assert 'invented bug' not in reading['error']  # the server's words, never the exception's
    assert len(extractor.sent) == 1
    assert ledger(data_dir) == [READ]  # it failed before the step inputs were asked

    monkeypatch.setattr(model_extraction, 'prepare_draft', real)
    extractor.replies = [unreachable()]  # were the model asked again, this reading would fail
    again = read(client, f'/api/imports/{job["id"]}/extract/retry')
    assert again['draft']['title'] == 'Invented honey cake'
    assert len(extractor.sent) == 1  # nothing sent again
    assert ledger(data_dir) == [READ, STEPS]  # nor charged again: only the step inputs, never asked before, are
    assert again['reading']['retry_sends'] is None


def test_a_failure_after_every_question_was_answered_is_tried_again_for_nothing(
    client, extractor, data_dir, monkeypatch
):
    job = upload(client)

    def broken(*args, **kwargs):
        raise RuntimeError('an invented bug past the step inputs')

    monkeypatch.setattr(model_extraction, '_suggested_photos', broken)
    reading = failed(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    assert (reading['error_code'], reading['retry_sends']) == ('failed', 'nothing')
    assert ledger(data_dir) == [READ, STEPS]

    monkeypatch.undo()
    extractor.replies = [unreachable()]  # were the model asked again, this reading would fail
    again = read(client, f'/api/imports/{job["id"]}/extract/retry')
    assert again['draft']['title'] == 'Invented honey cake'
    assert (len(extractor.sent), len(extractor.asked)) == (1, 1)  # the reading and its step question, each once
    assert ledger(data_dir) == [READ, STEPS]  # nothing more charged


def test_a_retry_asked_otherwise_than_the_kept_replies_says_it_sends_the_original_again(client, extractor, monkeypatch):
    job = upload(client)
    monkeypatch.setattr(model_extraction, '_suggested_photos', lambda *a, **k: 1 / 0)
    assert failed(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')['retry_sends'] == 'nothing'
    assert client.put('/api/settings/translate-imports', json={'on': False}).status_code == 200
    reading = client.get(f'/api/imports/{job["id"]}/reading').json()
    assert reading['retry_sends'] == 'original'  # the prompt is another now: the kept replies are not its answers
    assert client.get(f'/api/imports/{job["id"]}').json()['reading']['retry_sends'] == 'original'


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
    assert out['reading']['retry_sends'] == 'steps'  # its reply is kept: only the step question is left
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


def test_a_reading_left_going_on_is_marked_interrupted_at_start_up_while_a_batch_run_holds_the_lock(
    data_dir, extractor
):
    """Only the server claims readings: one left going on is its own, ended, whoever holds the lock now."""
    with TestClient(create_app(data_dir=data_dir)) as client:
        job = upload(client)
    conn = connect(data_dir)
    conn.execute(
        "UPDATE import_job SET reading_state = 'running', reading_provider = 'anthropic', "
        "reading_started_at = '2026-12-27T18:00:00.000Z' WHERE id = ?",
        (job['id'],),
    )
    conn.close()
    with locks.exclusive_file(data_dir / model_extraction.LOCK_FILENAME):  # a batch run, mid-call
        app = create_app(data_dir=data_dir)
        app.state.readers = OnlyReader(extractor)
        with TestClient(app):
            pass
    assert imports_repo.get_reading(connect(data_dir), job['id']).error_code == 'interrupted'


# ---- what goes wrong around the reading itself ----


def test_a_failed_reading_whose_first_write_fails_is_marked_failed_by_the_second(client, extractor, monkeypatch):
    real, calls = imports_repo.fail_reading, []

    def flaky(*args, **kwargs):
        calls.append(args[2])
        if len(calls) == 1:
            raise sqlite3.OperationalError('database is locked')
        return real(*args, **kwargs)

    monkeypatch.setattr(imports_repo, 'fail_reading', flaky)
    extractor.replies = [unreachable()]
    reading = failed(client, f'/api/imports/{upload(client)["id"]}/extract?reader=anthropic')
    assert (reading['error_code'], calls) == ('model_unreachable', ['model_unreachable'] * 2)


def test_a_reading_whose_end_could_not_be_written_is_ended_when_next_looked_at(
    client, extractor, data_dir, monkeypatch
):
    job = upload(client)

    def never(*args, **kwargs):
        raise sqlite3.OperationalError('disk I/O error')

    monkeypatch.setattr(imports_repo, 'fail_reading', never)
    extractor.replies = [unreachable()]
    start(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    finish(client)
    assert imports_repo.get_reading(connect(data_dir), job['id']).state == 'running'  # nothing reads it
    assert client.app.state.extraction.job_id is None  # the slot is given back all the same
    monkeypatch.undo()

    reading = client.get(f'/api/imports/{job["id"]}/reading').json()
    assert (reading['state'], reading['error_code']) == ('failed', 'interrupted')
    assert client.put(f'/api/imports/{job["id"]}/photo', files={'file': ('p.png', encode(
        Image.new('RGB', (8, 8)), 'PNG'), 'image/png')}).status_code == 200  # fmt: skip
    assert read(client, f'/api/imports/{job["id"]}/extract/retry')['draft'] is not None


def test_a_reading_left_queued_on_the_import_page_is_ended_and_can_be_tried_again(client, extractor, monkeypatch):
    """Its thread could not open the database: the slot is given back, and the import page ends the reading."""
    job = upload(client)

    def cannot(*args, **kwargs):
        raise sqlite3.OperationalError('unable to open database file')

    monkeypatch.setattr(reading_jobs, 'db', SimpleNamespace(connect=cannot))
    start(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    finish(client)
    assert client.app.state.extraction.job_id is None
    monkeypatch.undo()
    out = client.get(f'/api/imports/{job["id"]}').json()
    assert (out['reading']['state'], out['reading']['error_code']) == ('failed', 'interrupted')
    assert out['extraction']['state'] == 'available'
    assert extractor.sent == []
    assert read(client, f'/api/imports/{job["id"]}/extract/retry')['draft'] is not None


def test_a_reading_whose_thread_cannot_start_is_undone_and_the_slot_given_back(client, extractor, monkeypatch):
    job = upload(client)

    class Unstartable(threading.Thread):
        def start(self):
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(reading_jobs, 'threading', SimpleNamespace(Thread=Unstartable))
    with pytest.raises(RuntimeError):
        client.post(f'/api/imports/{job["id"]}/extract?reader=anthropic')
    assert client.app.state.extraction.job_id is None
    reading = client.get(f'/api/imports/{job["id"]}/reading').json()
    assert (reading['state'], reading['error_code']) == ('failed', 'failed')
    monkeypatch.undo()
    assert read(client, f'/api/imports/{job["id"]}/extract/retry')['draft'] is not None


# ---- siblings, and a saved import ----


def test_while_an_import_is_read_again_the_imports_found_in_it_cannot_be_changed(client, extractor):
    second = CARD | {'title': 'Invented lime loaf'}
    extractor.replies = [ok(recipes(CARD, second))]
    job = read(client, f'/api/imports/{upload(client)["id"]}/extract?reader=anthropic')
    [sibling] = [entry for entry in client.get('/api/imports').json() if entry['id'] != job['id']]
    sibling = client.get(f'/api/imports/{sibling["id"]}').json()
    assert sibling['extracted_from'] == job['id']

    gate = held(extractor)
    extractor.replies = [ok(recipes(CARD, second))]
    start(client, f'/api/imports/{job["id"]}/extract?reader=anthropic&replace=true')
    wait_started(extractor)
    base = f'/api/imports/{sibling["id"]}'
    refused = [
        client.put(f'{base}/draft', json=sibling['draft'] | {'title': 'Invented key lime loaf'}),
        client.delete(base),
        client.delete(f'{base}/photo'),
    ]
    assert [(r.status_code, r.json()['code']) for r in refused] == [(409, 'import_reading')] * len(refused)
    gate.set()
    finish(client)
    assert client.get(f'/api/imports/{job["id"]}/reading').json()['state'] == 'done'


def test_a_saved_import_keeps_no_reply_of_a_failed_reading(client, extractor, data_dir, monkeypatch):
    job = read(client, f'/api/imports/{upload(client)["id"]}/extract?reader=anthropic')
    monkeypatch.setattr(model_extraction, 'prepare_draft', lambda *a, **k: 1 / 0)
    failed(client, f'/api/imports/{job["id"]}/extract?reader=anthropic&replace=true')
    assert imports_repo.kept_replies(connect(data_dir), job['id']) != {}
    monkeypatch.undo()
    saved = client.post(f'/api/imports/{job["id"]}/save', json={'title': 'Invented honey cake'})
    assert saved.status_code == 201, saved.text
    assert imports_repo.kept_replies(connect(data_dir), job['id']) == {}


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


def test_the_schema_names_import_reading_on_every_write_that_answers_it(client):
    paths = client.get('/openapi.json').json()['paths']
    writes = [
        ('/api/imports/{job_id}/draft', 'put'),
        ('/api/imports/{job_id}/save', 'post'),
        ('/api/imports/{job_id}/save-as-variant', 'post'),
        ('/api/imports/{job_id}/save-with-base', 'post'),
        ('/api/imports/{job_id}', 'delete'),
        ('/api/imports/{job_id}/photo', 'put'),
        ('/api/imports/{job_id}/photo', 'delete'),
        ('/api/imports/{job_id}/suggested-photo/accept', 'post'),
        ('/api/imports/{job_id}/suggested-photo', 'delete'),
        ('/api/imports/{job_id}/step-photos/accept', 'post'),
        ('/api/imports/{job_id}/step-photos/{photo_id}/accept', 'post'),
        ('/api/imports/{job_id}/step-photos/{photo_id}/make-import-photo', 'post'),
        ('/api/imports/{job_id}/step-photos/{photo_id}', 'delete'),
    ]
    missing = [w for w in writes if 'import_reading' not in paths[w[0]][w[1]]['responses']['409']['description']]
    assert missing == []
