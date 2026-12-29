"""Suggesting type tags as a background run (#584): 202 at once, a run to poll, suggestions kept until the cook acts.

The model is `TagModel` (tests/model_fakes.py): it answers each call with tags by recipe title, and can hold a call
until a test lets it go. Paid at $1 in / $5 out a million tokens, 1 000 in and 100 out a call: $0.0015 each, its worst
case 1 000 x $1 + 4 000 x $5 = $0.021 reserved first. Invented recipes only; nothing reaches a network.
"""

import io
import json
import sqlite3
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from images import encode
from model_fakes import OnlyReader, TagModel, tag_document, unreachable
from PIL import Image

from recipeasy import db
from recipeasy.domain.extractor import CallCancelledError, ModelDocument, ModelReply
from recipeasy.main import create_app
from recipeasy.repositories import tag_suggestions as suggestions_repo
from recipeasy.services import tag_runs
from recipeasy.services.model_budget import Budget
from recipeasy.starter_tags import STARTER_TAGS

STARTER = {tag.name: tag.id for tag in STARTER_TAGS}
CAKES, CURDS, BREADS = STARTER['Cakes'], STARTER['Curds'], STARTER['Breads']
RUNS, RUN, STOP = '/api/tag-suggestions/runs', '/api/tag-suggestions/run', '/api/tag-suggestions/run/stop'
LIST = '/api/tag-suggestions'
WAIT_S = 10

TAGS = {'Invented apple cake': ['Cakes'], 'Invented lemon curd': ['Curds'], 'Invented rye loaf': ['Breads']}


@pytest.fixture
def model():
    return TagModel(tags=TAGS)


@pytest.fixture
def app(tmp_path, model):
    application = create_app(data_dir=tmp_path / 'data')
    application.state.readers = OnlyReader(model)
    application.state.tag_runs.wait_s = 0.02  # how often a run waiting for the model looks again
    return application


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def make(client, title, *tags):
    body = {'title': title, 'tags': [{'name': name, 'kind': kind} for name, kind in tags]}
    response = client.post('/api/recipes', json=body)
    assert response.status_code == 201, response.text
    return response.json()['id']


def three(client):
    """Three untagged recipes, by title: the cake, the curd, the loaf."""
    return [make(client, title) for title in TAGS]


def start(client, batches, reader='anthropic', status=202):
    response = client.post(RUNS, json={'reader': reader, 'batches': batches})
    assert response.status_code == status, response.text
    return response.json()


def finish(app):
    assert app.state.tag_runs.wait(WAIT_S), 'the run did not end'


def run(client):
    response = client.get(RUN)
    assert response.status_code == 200, response.text
    return response.json()


def listed(client):
    response = client.get(LIST)
    assert response.status_code == 200, response.text
    return [(s['recipe_id'], s['tag_ids']) for s in response.json()['suggestions']]


def ledger(app):
    with sqlite3.connect(app.state.db_path) as conn:
        return conn.execute('SELECT outcome, reserved_microusd, cost_microusd FROM model_usage').fetchall()


def until(check, what):
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        if found := check():
            return found
        time.sleep(0.01)
    raise AssertionError(f'never: {what}')


# ---- a run, in batches ----


def test_a_run_answers_at_once_and_keeps_each_batch_as_it_arrives(client, app, model):
    cake, curd, loaf = three(client)
    second = model.holds[2] = threading.Event()
    started = start(client, [[cake], [curd], [loaf]])
    assert started['state'] in ('queued', 'running')
    assert (started['provider'], started['model'], started['local']) == ('anthropic', 'invented-model', False)
    assert (started['batches'], started['recipes'], started['stop_requested']) == (3, 3, False)

    assert model.reach(2).wait(WAIT_S)
    going = run(client)
    assert (going['state'], going['batches_done'], going['asking']) == ('running', 1, 2)
    assert going['finished_at'] is None and going['waiting'] is None
    assert listed(client) == [(cake, [CAKES])]  # the first batch's, kept as it came

    second.set()
    finish(app)
    ended = run(client)
    assert (ended['state'], ended['batches_done'], ended['asking'], ended['error']) == ('done', 3, None, None)
    assert ended['finished_at'] is not None and ended['failures'] == [] and ended['skipped'] == 0
    assert sorted(listed(client)) == sorted([(cake, [CAKES]), (curd, [CURDS]), (loaf, [BREADS])])
    # A call each, in the order planned; each reserved at its worst case, $0.021, and settled at $0.0015.
    assert [tag_suggestion_titles(d) for d in model.sent] == [['Invented apple cake'], ['Invented lemon curd'],
                                                              ['Invented rye loaf']]  # fmt: skip
    assert ledger(app) == [('ok', 21_000, 1_500)] * 3


def tag_suggestion_titles(document: ModelDocument) -> list[str]:
    return [title for _, title, _ in tag_document(document)['recipes']]


def test_the_list_gives_title_and_revision_in_title_order(client, app):
    cake, curd, loaf = three(client)
    start(client, [[loaf, cake], [curd]])
    finish(app)
    body = client.get(LIST).json()
    assert body['suggestions'] == [
        {'recipe_id': cake, 'title': 'Invented apple cake', 'revision': 1, 'tag_ids': [CAKES], 'changed': False,
         'lost': False},
        {'recipe_id': curd, 'title': 'Invented lemon curd', 'revision': 1, 'tag_ids': [CURDS], 'changed': False,
         'lost': False},
        {'recipe_id': loaf, 'title': 'Invented rye loaf', 'revision': 1, 'tag_ids': [BREADS], 'changed': False,
         'lost': False},
    ]  # fmt: skip


def test_with_no_run_yet_there_is_none(client):
    assert client.get(RUN).json() is None
    assert client.post(STOP).status_code == 404


# ---- stop ----


def test_stop_with_claude_finishes_the_batch_in_progress_keeps_it_and_asks_no_more(client, app, model):
    cake, curd, loaf = three(client)
    first = model.holds[1] = threading.Event()
    start(client, [[cake], [curd], [loaf]])
    assert model.reach(1).wait(WAIT_S)

    stopping = client.post(STOP)
    assert stopping.status_code == 200, stopping.text
    assert (stopping.json()['state'], stopping.json()['stop_requested']) == ('running', True)

    first.set()  # Claude answers: that answer is paid for, so it is kept
    finish(app)
    ended = run(client)
    assert (ended['state'], ended['batches_done'], ended['error_code']) == ('stopped', 1, None)
    assert model.calls == 1
    assert listed(client) == [(cake, [CAKES])]
    assert ledger(app) == [('ok', 21_000, 1_500)]


def test_stop_between_batches_asks_no_more(client, app, model):
    cake, curd = three(client)[:2]
    slot = app.state.extraction
    between, go_on = threading.Event(), threading.Event()
    give_back = slot.give_back

    def held_between():
        give_back()
        if threading.current_thread().name == tag_runs.THREAD_NAME and not between.is_set():
            between.set()
            go_on.wait(WAIT_S)

    slot.give_back = held_between
    start(client, [[cake], [curd]])
    assert between.wait(WAIT_S)  # batch 1 is stored, batch 2 not begun
    assert client.post(STOP).json()['stop_requested'] is True
    go_on.set()
    finish(app)
    ended = run(client)
    assert (ended['state'], ended['batches_done']) == ('stopped', 1)
    assert model.calls == 1
    assert listed(client) == [(cake, [CAKES])]


@dataclass
class LocalModel:
    """A model on this PC whose call can be cancelled: it waits until cancelled, then raises as Ollama's provider."""

    provider: str = 'ollama'
    model: str = 'invented-local'
    local: bool = True
    max_scan_pages: int = 10
    started: threading.Event = field(default_factory=threading.Event)
    closed: list[bool] = field(default_factory=list)
    cancel: threading.Event | None = None

    def check(self, document: ModelDocument) -> None:
        pass

    def cancellable(self, cancel: threading.Event) -> 'LocalModel':
        return LocalModel(started=self.started, closed=self.closed, cancel=cancel)

    def close(self) -> None:
        self.closed.append(True)

    def extract(self, document: ModelDocument) -> ModelReply:
        assert self.cancel is not None, 'a run calls the cancellable copy'
        self.started.set()
        assert self.cancel.wait(WAIT_S), 'never cancelled'
        raise CallCancelledError('the call was stopped')


def test_stop_with_the_local_model_cancels_the_call_now_keeps_nothing_and_bills_nothing(client, app):
    local = LocalModel()
    app.state.readers = OnlyReader(local)
    cake, curd = three(client)[:2]
    started = start(client, [[cake], [curd]], reader='ollama')
    assert started['local'] is True
    assert local.started.wait(WAIT_S)

    client.post(STOP)
    finish(app)
    ended = run(client)
    assert (ended['state'], ended['batches_done'], ended['error']) == ('stopped', 0, None)
    assert local.closed  # its own connection, closed by the stop
    assert listed(client) == []
    assert ledger(app) == []


# ---- the one model, shared ----


def png() -> bytes:
    return encode(Image.new('RGB', (64, 48), 'white'), 'PNG')


def test_between_two_batches_an_import_reading_goes_first_and_the_run_waits_for_it(client, app, model):
    cake, curd = three(client)[:2]
    job_id = client.post('/api/imports/file', files={'file': ('card.png', png(), 'image/png')}).json()['id']
    slot = app.state.extraction
    between, go_on = threading.Event(), threading.Event()
    give_back = slot.give_back

    def held_between():
        give_back()
        if threading.current_thread().name == tag_runs.THREAD_NAME and not between.is_set():
            between.set()
            go_on.wait(WAIT_S)

    slot.give_back = held_between
    start(client, [[cake], [curd]])
    assert between.wait(WAIT_S)

    # The cook starts reading an import while the run is between batches: it gets the model.
    model.gate = reading = threading.Event()
    model.started.clear()
    response = client.post(f'/api/imports/{job_id}/extract?reader=anthropic')
    assert response.status_code == 202, response.text
    assert model.started.wait(WAIT_S)
    go_on.set()

    waiting = until(lambda: run(client)['waiting'], 'the run says what it waits for')
    assert (waiting['kind'], waiting['import_id'], waiting['title']) == ('import_reading', job_id, 'card.png')
    assert run(client)['state'] == 'running'
    assert model.calls == 1  # the second batch waits

    reading.set()
    assert app.state.readings.wait(WAIT_S)
    finish(app)
    ended = run(client)
    assert (ended['state'], ended['batches_done'], ended['waiting']) == ('done', 2, None)
    assert client.get(f'/api/imports/{job_id}/reading').json()['state'] == 'done'
    assert sorted(listed(client)) == sorted([(cake, [CAKES]), (curd, [CURDS])])


def test_a_reading_asked_for_mid_batch_is_refused_naming_the_run_and_its_batch(client, app, model):
    cake, curd = three(client)[:2]
    first = model.holds[1] = threading.Event()
    job_id = client.post('/api/imports/file', files={'file': ('card.png', png(), 'image/png')}).json()['id']
    start(client, [[cake], [curd]])
    assert model.reach(1).wait(WAIT_S)
    response = client.post(f'/api/imports/{job_id}/extract?reader=anthropic')
    body = response.json()
    assert (response.status_code, body['code']) == (409, 'extraction_running')
    assert (body['busy']['kind'], body['busy']['batch'], body['busy']['batches']) == ('tag_suggestions', 1, 2)
    first.set()
    finish(app)


def test_a_run_is_refused_while_the_model_is_busy_and_while_another_goes_on(client, app, model):
    cake, curd = three(client)[:2]
    job_id = client.post('/api/imports/file', files={'file': ('card.png', png(), 'image/png')}).json()['id']
    with app.state.extraction.hold(job_id):
        busy = start(client, [[cake]], status=409)
    assert (busy['code'], busy['busy']['kind'], busy['busy']['import_id']) == ('extraction_running', 'import_reading',
                                                                               job_id)  # fmt: skip
    assert client.get(RUN).json() is None and model.calls == 0

    first = model.holds[1] = threading.Event()
    start(client, [[cake]])
    assert model.reach(1).wait(WAIT_S)
    again = start(client, [[curd]], status=409)
    assert again['code'] == 'run_going_on'
    first.set()
    finish(app)
    assert model.calls == 1


def test_a_run_is_refused_unsent_when_this_month_has_no_room(client, app, model):
    cake = three(client)[0]
    app.state.budget = Budget(Decimal('0.02'), Decimal(3), 200_000)  # a call's worst case is over $0.02
    body = start(client, [[cake]], status=402)
    assert body['code'] == 'over_budget'
    # 1 000 x $1 + 4 000 x $5 a million is $0.021, shown to the cent.
    assert body['detail'] == (
        'this month $0.00 of $0.02 is spent or reserved, and the first call could cost up to $0.02; '
        'raise RECIPEASY_MODEL_MONTHLY_CAP_USD to go on'
    )
    assert client.get(RUN).json() is None and model.calls == 0 and ledger(app) == []


def test_with_no_model_a_run_is_refused(client, app):
    cake = three(client)[0]
    app.state.readers = OnlyReader()
    assert start(client, [[cake]], status=503)['code'] == 'extraction_off'


def test_with_no_type_tags_a_run_is_refused(client, app, model):
    cake = three(client)[0]
    for tag in client.get('/api/tags').json():
        if tag['kind'] == 'type':
            assert client.delete(f'/api/tags/{tag["id"]}').status_code == 204
    assert start(client, [[cake]], status=409)['code'] == 'no_type_tags'


@pytest.mark.parametrize('batches', [[], [[]], [['x'] * 31]])
def test_a_run_names_batches_of_one_to_thirty_recipes(client, batches):
    assert client.post(RUNS, json={'reader': 'anthropic', 'batches': batches}).status_code == 422


# ---- what ends a run ----


def test_one_unusable_reply_is_said_and_the_run_goes_on(client, app, model):
    cake, curd = three(client)[:2]
    model.instead[1] = ModelReply(text='not json', stop='end', model='invented-model', input_tokens=1_000,
                                  output_tokens=100)  # fmt: skip
    start(client, [[cake], [curd]])
    finish(app)
    ended = run(client)
    assert (ended['state'], ended['batches_done']) == ('done', 2)
    assert ended['failures'] == ["The model's answer could not be read"]
    assert listed(client) == [(curd, [CURDS])]
    assert ledger(app) == [('invalid_output', 21_000, 1_500), ('ok', 21_000, 1_500)]


def test_two_unusable_replies_in_a_row_stop_the_run(client, app, model):
    cake, curd, loaf = three(client)
    unusable = ModelReply(text='not json', stop='end', model='invented-model', input_tokens=1_000, output_tokens=100)
    model.instead = {1: unusable, 2: ModelReply(text='', stop='refusal', model='invented-model', input_tokens=1_000,
                                                output_tokens=0)}  # fmt: skip
    start(client, [[cake], [curd], [loaf]])
    finish(app)
    ended = run(client)
    assert (ended['state'], ended['batches_done'], ended['error_code']) == ('failed', 2, 'unusable_replies')
    assert ended['error'] == 'Stopped, as two answers in a row could not be used.'
    assert ended['failures'] == ["The model's answer could not be read", 'The model declined these recipes']
    assert model.calls == 2 and listed(client) == []


def test_the_monthly_cap_reached_mid_run_ends_it_failed_and_keeps_what_was_read(client, app, model):
    cake, curd = three(client)[:2]
    # The first call costs 1 000 x $1 + 3 900 x $5 = $0.0205; the second's worst case, $0.021, would pass $0.04.
    model.output_tokens = 3_900
    app.state.budget = Budget(Decimal('0.04'), Decimal(3), 200_000)
    start(client, [[cake], [curd]])
    finish(app)
    ended = run(client)
    assert (ended['state'], ended['batches_done'], ended['error_code']) == ('failed', 1, 'over_budget')
    assert 'raise RECIPEASY_MODEL_MONTHLY_CAP_USD' in ended['error']
    assert listed(client) == [(cake, [CAKES])]
    assert model.calls == 1 and ledger(app) == [('ok', 21_000, 20_500)]


def test_a_failed_call_ends_the_run_at_once(client, app, model):
    cake, curd = three(client)[:2]
    model.instead[1] = unreachable()
    start(client, [[cake], [curd]])
    finish(app)
    ended = run(client)
    assert (ended['state'], ended['batches_done'], ended['error_code']) == ('failed', 0, 'model_unreachable')
    assert ended['error'] == 'The model could not be reached; try again'
    assert model.calls == 1


def test_recipes_tagged_deleted_or_suggested_since_the_plan_are_skipped(client, app, model):
    cake, curd, loaf = three(client)
    start(client, [[cake]])
    finish(app)  # the cake has a suggestion waiting
    tagged = make(client, 'Invented fig loaf')
    edit_tags(client, tagged, CAKES)
    assert client.delete(f'/api/recipes/{loaf}').status_code == 204
    model.sent.clear()
    start(client, [[cake, curd, tagged, loaf]])
    finish(app)
    assert run(client)['skipped'] == 3
    assert [tag_suggestion_titles(d) for d in model.sent] == [['Invented lemon curd']]


def edit_tags(client, recipe_id, *tag_ids):
    response = client.post(
        '/api/tag-suggestions/accept',
        json={'recipes': [{'recipe_id': recipe_id, 'revision': 1, 'tag_ids': list(tag_ids)}]},  # fmt: skip
    )
    assert response.status_code == 200, response.text


# ---- interrupted ----


def test_a_run_left_going_on_by_a_crash_is_interrupted_at_start_up_keeping_what_it_read(tmp_path, model):
    data_dir = tmp_path / 'data'
    first_app = create_app(data_dir=data_dir)
    first_app.state.readers = OnlyReader(model)
    second = model.holds[2] = threading.Event()
    with TestClient(first_app) as client:
        cake, curd = three(client)[:2]
        start(client, [[cake], [curd]])
        assert model.reach(2).wait(WAIT_S)

        # The server is started again over the same data while that one is stuck mid-call: its run has ended.
        with TestClient(create_app(data_dir=data_dir)) as again:
            ended = again.get(RUN).json()
            assert (ended['state'], ended['batches_done'], ended['error_code']) == ('failed', 1, 'interrupted')
            assert ended['error'] == tag_runs.INTERRUPTED_TEXT
            assert listed(again) == [(cake, [CAKES])]
            # What is left to ask about leaves out the one suggested already.
            assert [b['recipe_ids'] for b in again.get('/api/tag-suggestions/estimate').json()['batches']] == [
                sorted([curd, three_titles_loaf(again)], key=title_of(again))
            ]
        second.set()
        finish(first_app)


def three_titles_loaf(client):
    return next(r['id'] for r in client.get('/api/recipes').json() if r['title'] == 'Invented rye loaf')


def title_of(client):
    titles = {r['id']: r['title'] for r in client.get('/api/recipes').json()}
    return lambda recipe_id: titles[recipe_id]


def test_a_run_said_to_go_on_with_nothing_running_it_is_marked_interrupted_when_read(client, app):
    cake = three(client)[0]
    conn = db.connect(app.state.db_path)
    try:
        run_id = suggestions_repo.claim_run(conn, 'anthropic', 'invented-model', [[cake]])
        assert run_id is not None and suggestions_repo.start_run(conn, run_id)
    finally:
        conn.close()
    ended = run(client)
    assert (ended['id'], ended['state'], ended['error_code']) == (run_id, 'failed', 'interrupted')


def test_a_stop_of_the_server_marks_a_run_still_going_after_the_wait_interrupted(client, app, model):
    cake, curd = three(client)[:2]
    first = model.holds[1] = threading.Event()
    start(client, [[cake], [curd]])
    assert model.reach(1).wait(WAIT_S)
    app.state.tag_runs.stop(timeout=0)  # as the server's stop does, its wait over at once: Claude is still answering
    ended = run(client)
    assert (ended['state'], ended['error_code'], ended['stop_requested']) == ('failed', 'interrupted', True)
    first.set()  # the answer that comes after is paid for: kept, and nothing more is asked
    finish(app)
    assert run(client)['state'] == 'failed'
    assert model.calls == 1 and listed(client) == [(cake, [CAKES])]


def test_stopping_the_server_cuts_a_run_on_the_local_model_off_at_once_as_interrupted(tmp_path):
    local = LocalModel()
    application = create_app(data_dir=tmp_path / 'data')
    application.state.readers = OnlyReader(local)
    with TestClient(application) as client:
        cake = three(client)[0]
        start(client, [[cake]], reader='ollama')
        assert local.started.wait(WAIT_S)
        begun = time.monotonic()
    assert time.monotonic() - begun < 5  # not the 20 s wait: the call was cut off
    conn = db.connect(application.state.db_path)
    try:
        ended = suggestions_repo.latest_run(conn)
    finally:
        conn.close()
    # Ended by the server's stop, not the cook's: interrupted, as the start-up would have it.
    assert ended is not None
    assert (ended.state, ended.error_code, ended.error) == ('failed', 'interrupted', tag_runs.INTERRUPTED_TEXT)


# ---- the suggestions kept ----


def test_accepting_deletes_the_suggestions_it_added_and_keeps_one_changed_since(client, app):
    cake, curd, loaf = three(client)
    start(client, [[cake, curd, loaf]])
    finish(app)
    rename(client, loaf, 'Invented dark rye loaf')  # saved since: revision 2
    body = {'recipes': [{'recipe_id': cake, 'revision': 1, 'tag_ids': [CAKES]},
                        {'recipe_id': loaf, 'revision': 1, 'tag_ids': [BREADS]}]}  # fmt: skip
    results = client.post('/api/tag-suggestions/accept', json=body).json()['results']
    assert [r['status'] for r in results] == ['added', 'changed']
    after = {s['recipe_id']: s for s in client.get(LIST).json()['suggestions']}
    assert sorted(after) == sorted([curd, loaf])
    assert (after[loaf]['changed'], after[loaf]['revision'], after[curd]['changed']) == (True, 1, False)


def rename(client, recipe_id, title):
    from recipeasy.api.recipe_requests import RecipeReplace

    recipe = client.get(f'/api/recipes/{recipe_id}').json()
    body = {key: recipe[key] for key in RecipeReplace.model_fields if key in recipe}
    response = client.put(f'/api/recipes/{recipe_id}', json=body | {'title': title})
    assert response.status_code == 200, response.text


def test_skipping_one_and_clearing_the_rest(client, app):
    cake, curd, loaf = three(client)
    start(client, [[cake, curd, loaf]])
    finish(app)
    assert client.delete(f'{LIST}/{curd}').status_code == 204
    assert client.delete(f'{LIST}/{curd}').status_code == 204  # skipped already: the same
    assert sorted(r for r, _ in listed(client)) == sorted([cake, loaf])
    assert client.delete(LIST).status_code == 204
    assert listed(client) == []
    # Nothing was added to any recipe.
    assert all(client.get(f'/api/recipes/{r}').json()['tags'] == [] for r in (cake, curd, loaf))


def test_a_recipe_tagged_since_leaves_the_list_and_a_tag_gone_is_dropped(client, app):
    cake, curd, loaf = three(client)
    start(client, [[cake, curd, loaf]])
    finish(app)
    edit_tags(client, cake, CURDS)  # the cook tagged it another way meanwhile
    assert client.delete(f'/api/tags/{BREADS}').status_code == 204
    after = client.get(LIST).json()['suggestions']
    assert [(s['recipe_id'], s['tag_ids'], s['lost']) for s in after] == [(curd, [CURDS], False), (loaf, [], True)]
    conn = db.connect(app.state.db_path)
    try:
        assert suggestions_repo.pending_ids(conn) == {curd, loaf}  # the tagged one's row is gone
    finally:
        conn.close()


def test_the_estimate_leaves_out_recipes_with_a_suggestion_waiting(client, app):
    cake, curd, loaf = three(client)
    assert [b['recipe_ids'] for b in client.get('/api/tag-suggestions/estimate').json()['batches']] == [
        [cake, curd, loaf]
    ]
    start(client, [[curd]])
    finish(app)
    assert [b['recipe_ids'] for b in client.get('/api/tag-suggestions/estimate').json()['batches']] == [[cake, loaf]]
    assert client.delete(f'{LIST}/{curd}').status_code == 204  # skipped: it may be asked about again
    assert [b['recipe_ids'] for b in client.get('/api/tag-suggestions/estimate').json()['batches']] == [
        [cake, curd, loaf]
    ]


def test_an_export_with_suggestions_waiting_is_the_export_without_them(client, app):
    three(client)

    def export():
        response = client.get('/api/export')
        assert response.status_code == 200, response.text
        return response.content

    def without_times(content):
        # Every entry byte for byte, but the one line that says when it was taken.
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        library = json.loads(entries.pop('recipeasy.json'))
        assert library.pop('exported_at')
        return entries, library

    before = without_times(export())
    start(client, [[r] for r in suggestions_repo_ids(app)])
    finish(app)
    assert listed(client)
    assert without_times(export()) == before


def suggestions_repo_ids(app):
    conn = db.connect(app.state.db_path)
    try:
        return [row[0] for row in conn.execute('SELECT id FROM recipe ORDER BY title')]
    finally:
        conn.close()


def test_a_run_just_claimed_is_never_taken_for_one_left_going_on(client, app, model, monkeypatch):
    """Another device reads the run in the moment between its claim and its thread's start: it waits for the start,
    and finds the run going on, not interrupted."""
    cake = three(client)[0]
    claim = suggestions_repo.claim_run
    seen: list[dict] = []

    def claim_then_read(conn, *args):
        run_id = claim(conn, *args)
        reader = threading.Thread(target=lambda: seen.append(TestClient(app).get(RUN).json()))
        reader.start()
        reader.join(0.5)  # without the lock it reads, and marks the run, in this time
        return run_id

    monkeypatch.setattr(suggestions_repo, 'claim_run', claim_then_read)
    first = model.holds[1] = threading.Event()
    started = start(client, [[cake]])
    until(lambda: seen, 'the other device read the run')
    assert seen[0]['id'] == started['id'] and seen[0]['state'] in ('queued', 'running')
    first.set()
    finish(app)
    assert (run(client)['state'], listed(client)) == ('done', [(cake, [CAKES])])


def test_a_run_counts_each_recipe_once(client, app):
    cake, curd = three(client)[:2]
    assert start(client, [[cake, curd], [cake]])['recipes'] == 2
    finish(app)


def test_claiming_a_run_keeps_the_latest_twenty_ended_and_any_whose_suggestions_wait(conn):
    from recipeasy.domain.recipe import Recipe
    from recipeasy.repositories import recipes as recipes_repo

    recipe_id = recipes_repo.create_recipe(conn, Recipe(id=str(uuid.uuid4()), title='Invented pear tart'),
                                           minted_ids=()).id  # fmt: skip
    claimed = []
    for n in range(1, 23):  # runs 1 to 22, each ended before the next
        run_id = suggestions_repo.claim_run(conn, 'anthropic', 'invented-model', [[recipe_id]])
        assert run_id is not None
        if n == 1:  # its suggestion still waits
            suggestions_repo.store_batch(conn, run_id, [suggestions_repo.Found(recipe_id, 1, [])], skipped=0)
        suggestions_repo.end_run(conn, run_id, 'done')
        claimed.append(run_id)
    latest = suggestions_repo.claim_run(conn, 'anthropic', 'invented-model', [[recipe_id]])
    kept = {row[0] for row in conn.execute('SELECT id FROM tag_suggestion_run')}
    # The latest 20 are runs 4 to 22 and the new one; run 1 stays for its suggestion; runs 2 and 3 go.
    assert kept == {claimed[0], *claimed[3:], latest}
    assert len(kept) == 21
