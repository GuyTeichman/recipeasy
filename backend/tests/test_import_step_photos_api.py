"""An import's suggested step photos (#310): who says which step, what accepting changes, and what never gets lost.

The happy paths are flows (`integration/test_flow_import_step_photos.py`); these are the edges. The model is
`FakeExtractor`; every image and PDF is drawn here, and every recipe is invented.
"""

import io
import json
import sqlite3
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
import reading
from fastapi.testclient import TestClient
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes, step_photo
from PIL import Image
from test_import_photo_schema import migrated_to

from recipeasy import db, fetcher, pdf_pages, photos
from recipeasy.backup import make_snapshot
from recipeasy.fetcher import FetchedPage, FetchError
from recipeasy.main import create_app
from recipeasy.repositories import imports as imports_repo
from recipeasy.repositories import recipe_photos as photos_repo
from recipeasy.services import import_capture, model_extraction, photo_suggestion
from recipeasy.services.model_budget import Budget

REAL_FETCH_IMAGE = fetcher.fetch_image  # before conftest replaces it for each test
NOW = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)
BOX = {'page': 1, 'width': 200, 'height': 150, 'left': 100, 'top': 0, 'right': 200, 'bottom': 75}
TWO = CARD | {'step_photos': [step_photo(BOX, 0), step_photo(BOX, 1, best_guess=True)]}

TYPED = (
    'Invented honey cake\n\nIngredients\n200 g flour\n3 eggs\n100 g honey\n\n'
    'Method\nWhisk the eggs.\nBake for 40 minutes.\n'
)


@pytest.fixture
def extractor():
    return FakeExtractor(replies=[ok(recipes(TWO))])


@pytest.fixture
def app(data_dir, extractor):
    app = create_app(data_dir=data_dir)
    app.state.readers = OnlyReader(extractor)
    return app


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def conn(client, data_dir):
    connection = db.connect(data_dir / db.DATABASE_FILENAME)
    yield connection
    connection.close()


def moved(steps: list[dict]) -> list[dict]:
    """Steps moved or removed as the review page sends them: an earlier step suggested (#484) goes with its place, as
    `openSuggestions` drops one no longer before the step."""
    return [step | {'suggested_inputs': [s for s in step['suggested_inputs'] if not s['steps']]} for step in steps]


def answer(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def drawn(colour=(220, 30, 30), size=(400, 300)) -> bytes:
    return encode(Image.new('RGB', size, colour), 'PNG')


def upload(client, data=None, name='card.png', kind='image/png') -> str:
    return answer(client.post('/api/imports/file', files={'file': (name, data or drawn(), kind)}), 201)['id']


def read(client, job_id, **params):
    """Read the import with the model and wait for it (#360): the import as the reading left it."""
    return reading.read(client, f'/api/imports/{job_id}/extract', {'reader': 'anthropic'} | params)


def files(data_dir) -> int:
    folder = data_dir / 'photos'
    return len(list(folder.iterdir())) if folder.exists() else 0


def placed(job) -> list[list[str]]:
    return [step['photos'] for step in job['draft']['steps']]


def save_body(*steps) -> dict:
    return {'title': 'Invented honey cake', 'steps': [{'text': 'Whisk.', 'photos': list(ids)} for ids in steps]}


# ---- accepting and dismissing ----


def test_accepting_or_dismissing_never_writes_the_draft(client):
    job = read(client, upload(client))
    base, (first, second) = f'/api/imports/{job["id"]}', [photo['id'] for photo in job['step_photos']]

    accepted = answer(client.post(f'{base}/step-photos/{first}/accept'))
    assert [p['accepted'] for p in accepted['step_photos']] == [True, False]
    assert client.delete(f'{base}/step-photos/{second}').status_code == 204

    after = answer(client.get(base))
    # The review remounts its form, dropping unsaved edits, when `updated_at` changes: it must not.
    assert after['updated_at'] == accepted['updated_at'] == job['updated_at']
    assert [p['id'] for p in after['step_photos']] == [first]
    assert placed(after) == [[first], []]  # the draft as read no longer names the one dismissed


def test_a_photo_is_not_accepted_or_dismissed_while_a_reading_is_in_flight(client, extractor, data_dir):
    # #360: the import is held while the model reads it, so the reading, paid for, stands as read.
    job = read(client, upload(client))
    base, (first, second) = f'/api/imports/{job["id"]}', [photo['id'] for photo in job['step_photos']]
    extractor.replies = [ok(recipes(TWO))]
    extractor.gate, extractor.started = threading.Event(), threading.Event()
    reading.start(client, f'{base}/extract', {'reader': 'anthropic', 'replace': True})
    try:
        assert extractor.started.wait(10)
        refused = [
            client.post(f'{base}/step-photos/{first}/accept'),
            client.post(f'{base}/step-photos/accept', json={'photo_ids': [first]}),
            client.post(f'{base}/step-photos/{first}/make-import-photo'),
            client.delete(f'{base}/step-photos/{second}'),
        ]
        assert [(r.status_code, r.json()['code']) for r in refused] == [(409, 'import_reading')] * 4
    finally:
        extractor.gate.set()
        reading.finish(client)
    again = answer(client.get(base))
    assert len(again['step_photos']) == 2 and files(data_dir) == 2
    assert not any(photo['accepted'] for photo in again['step_photos'])


def accept_all(client, job, *photo_ids, status=200):
    ids = list(photo_ids) or [photo['id'] for photo in job['step_photos']]
    return answer(client.post(f'/api/imports/{job["id"]}/step-photos/accept', json={'photo_ids': ids}), status)


def test_accepting_several_accepts_those_named_and_twice_is_the_same(client):
    job = read(client, upload(client))
    first, second = [photo['id'] for photo in job['step_photos']]
    gone = '00000000-0000-4000-8000-000000000000'  # dismissed in another window: the others are still used
    for _ in range(2):
        out = accept_all(client, job, second, gone)
        assert [(p['id'], p['accepted']) for p in out['step_photos']] == [(first, False), (second, True)]
        assert out['updated_at'] == job['updated_at']


def test_a_photo_of_another_import_or_none_is_not_found(client, extractor, data_dir):
    extractor.replies *= 2
    mine, other = read(client, upload(client)), read(client, upload(client, drawn((30, 30, 220))))
    foreign = other['step_photos'][0]['id']
    base = f'/api/imports/{mine["id"]}/step-photos'
    assert client.get(f'{base}/{foreign}').status_code == 404
    assert client.post(f'{base}/{foreign}/accept').status_code == 404
    assert client.delete(f'{base}/{foreign}').status_code == 204  # nothing of this import's to drop
    assert answer(client.get(f'/api/imports/{other["id"]}'))['step_photos'] == other['step_photos']
    assert files(data_dir) == 4
    assert client.post('/api/imports/none/step-photos/accept', json={'photo_ids': [foreign]}).status_code == 404
    accept_all(client, mine, foreign)
    assert not any(p['accepted'] for p in answer(client.get(f'/api/imports/{other["id"]}'))['step_photos'])


def test_a_dismissed_photo_is_deleted_accepted_or_not_and_again_is_fine(client, data_dir):
    job = read(client, upload(client))
    accept_all(client, job)
    url = f'/api/imports/{job["id"]}/step-photos/{job["step_photos"][0]["id"]}'
    assert client.delete(url).status_code == 204
    assert files(data_dir) == 1
    assert client.delete(url).status_code == 204


# ---- one is the dish itself: it becomes the import's photo (#437) ----


def make_main(client, job, photo, status=200):
    url = f'/api/imports/{job["id"]}/step-photos/{photo["id"]}/make-import-photo'
    return answer(client.post(url), status)


def on_disk(data_dir) -> set[str]:
    return {f'photos/{path.name}' for path in (data_dir / 'photos').iterdir()}


def put_photo(client, job) -> dict:
    sent = {'file': ('dish.png', drawn((30, 180, 30)), 'image/png')}
    return answer(client.put(f'/api/imports/{job["id"]}/photo', files=sent))


@pytest.mark.parametrize('accepted', [False, True])
@pytest.mark.parametrize('suggested', [False, True])
@pytest.mark.parametrize('has_photo', [False, True])
def test_a_step_photo_becomes_the_imports_photo_in_place_of_any_other(
    client, extractor, conn, data_dir, accepted, suggested, has_photo
):
    extractor.replies = [ok(recipes(TWO | ({'photo': BOX} if suggested else {})))]
    job = read(client, upload(client))
    first, second = job['step_photos']
    if accepted:
        accept_all(client, job)
    if has_photo:
        put_photo(client, job)
    before = imports_repo.get_job(conn, job['id'])
    assert (before.photo is not None, before.suggested_photo is not None) == (has_photo, suggested)
    chosen, kept = (photo.path for photo in before.step_photos)
    assert files(data_dir) == 2 + suggested + has_photo

    out = make_main(client, job, first)

    after = imports_repo.get_job(conn, job['id'])
    assert (after.photo, after.suggested_photo, after.suggested_photo_note) == (chosen, None, None)
    assert [photo.path for photo in after.step_photos] == [kept]
    assert on_disk(data_dir) == {chosen, kept}
    assert client.get(out['photo_url']).content == (data_dir / chosen).read_bytes()
    assert out['suggested_photo_url'] is None and out['suggested_photo_note'] is None
    assert out['step_photos'] == [second | {'accepted': accepted}]
    assert placed(out) == [[], [second['id']]]
    # As accepting one, it leaves the draft's version alone, so what the cook has typed stands.
    assert out['updated_at'] == job['updated_at'] and out['status'] == 'review'
    assert answer(client.get(f'/api/imports/{job["id"]}')) == out

    recipe = answer(client.post(f'/api/imports/{job["id"]}/save', json=save_body([], [second['id']])), 201)
    assert client.get(recipe['photo_url']).content == (data_dir / chosen).read_bytes()
    assert [len(step['photos']) for step in recipe['steps']] == [0, int(accepted)]
    assert on_disk(data_dir) == ({chosen, kept} if accepted else {chosen})


def test_a_photo_on_no_step_can_become_the_imports_photo_and_no_longer_stops_a_save(client, data_dir):
    job = read(client, upload(client))
    first, second = job['step_photos']
    accept_all(client, job, first['id'])
    draft = job['draft'] | {'steps': moved(job['draft']['steps'][1:])}
    answer(client.put(f'/api/imports/{job["id"]}/draft', json=draft))
    make_main(client, job, first)
    recipe = answer(client.post(f'/api/imports/{job["id"]}/save', json=save_body([second['id']])), 201)
    assert recipe['photo_url'] is not None and files(data_dir) == 1


def test_making_a_step_photo_the_imports_photo_is_refused_when_gone_foreign_or_saved(client, extractor, data_dir):
    extractor.replies *= 2
    job, other = read(client, upload(client)), read(client, upload(client, drawn((30, 30, 220))))
    first, second = job['step_photos']
    make_main(client, job, other['step_photos'][0], 404)
    make_main(client, {'id': 'none'}, first, 404)
    made = make_main(client, job, first)
    make_main(client, job, first, 404)  # pressed again in another window: the photo it made stands
    assert answer(client.get(f'/api/imports/{job["id"]}')) == made
    assert answer(client.get(f'/api/imports/{other["id"]}')) == other
    assert files(data_dir) == 4
    answer(client.post(f'/api/imports/{job["id"]}/save', json=save_body([], [])), 201)
    make_main(client, job, second, 409)
    assert files(data_dir) == 3


def test_a_failure_to_make_one_the_imports_photo_changes_nothing(client, extractor, conn, data_dir):
    extractor.replies = [ok(recipes(TWO | {'photo': BOX}))]
    job = read(client, upload(client))
    put_photo(client, job)
    before, on_disk_before = imports_repo.get_job(conn, job['id']), on_disk(data_dir)
    # The import's row cannot be written: the step photo's, dropped in the same transaction, must come back.
    conn.execute("CREATE TRIGGER broken BEFORE UPDATE ON import_job BEGIN SELECT RAISE(ABORT, 'invented'); END")
    with pytest.raises(sqlite3.IntegrityError, match='invented'):
        make_main(client, job, job['step_photos'][0])
    assert imports_repo.get_job(conn, job['id']) == before
    assert on_disk(data_dir) == on_disk_before and len(on_disk_before) == 4


# ---- the draft says which step ----


def test_a_draft_edit_keeps_only_this_imports_photos_and_loses_none_of_them(client, extractor, data_dir):
    extractor.replies *= 2
    job, other = read(client, upload(client)), read(client, upload(client, drawn((30, 30, 220))))
    first, second = [photo['id'] for photo in job['step_photos']]
    draft = job['draft']
    # The second step is removed; the first names another import's photo and one that never was.
    unknown = '00000000-0000-4000-8000-000000000000'
    draft['steps'] = [draft['steps'][0] | {'photos': [other['step_photos'][0]['id'], first, unknown]}]

    out = answer(client.put(f'/api/imports/{job["id"]}/draft', json=draft))

    assert placed(out) == [[first]]
    assert [p['id'] for p in out['step_photos']] == [first, second]  # on no step now, still there to move
    assert files(data_dir) == 4
    draft['steps'][0]['photos'] = [first, second]
    assert placed(answer(client.put(f'/api/imports/{job["id"]}/draft', json=draft))) == [[first, second]]


def test_a_photo_on_two_steps_or_a_seventh_on_one_is_refused(client):
    job = read(client, upload(client))
    draft, first = job['draft'], job['step_photos'][0]['id']
    for photos_of in ([[first], [first]], [[first] * 7, []]):
        draft['steps'] = [step | {'photos': ids} for step, ids in zip(draft['steps'], photos_of, strict=True)]
        assert client.put(f'/api/imports/{job["id"]}/draft', json=draft).status_code == 422


# ---- saving and discarding ----


def test_saving_is_refused_while_an_accepted_photo_is_on_no_step(client, data_dir):
    job = read(client, upload(client))
    base, (first, second) = f'/api/imports/{job["id"]}', [photo['id'] for photo in job['step_photos']]
    accept_all(client, job)

    refused = answer(client.post(f'{base}/save', json=save_body([first])), 422)

    [problem] = refused['detail']
    assert problem['msg'] == (
        "a photo you chose to use is on no step: move it to a step, use it as the recipe's photo, or remove it"
    )
    assert answer(client.get(base))['status'] == 'review'
    assert answer(client.get('/api/recipes')) == []
    assert files(data_dir) == 2
    recipe = answer(client.post(f'{base}/save', json=save_body([second, first])), 201)
    assert len(recipe['steps'][0]['photos']) == 2


@pytest.mark.parametrize('wrong', ['gone', 'twice'])
def test_saving_a_photo_that_is_gone_or_on_two_steps_is_refused(client, wrong):
    job = read(client, upload(client))
    base, first = f'/api/imports/{job["id"]}', job['step_photos'][0]['id']
    if wrong == 'gone':
        client.delete(f'{base}/step-photos/{first}')
    refused = answer(client.post(f'{base}/save', json=save_body([first], [first])), 422)
    assert 'steps' in str(refused) and 'photos' in str(refused)
    assert answer(client.get(base))['status'] == 'review'


def test_photos_never_accepted_are_deleted_on_saving_whether_named_or_not(client, data_dir):
    job = read(client, upload(client))
    body = save_body([job['step_photos'][0]['id']], [])
    recipe = answer(client.post(f'/api/imports/{job["id"]}/save', json=body), 201)
    assert [step['photos'] for step in recipe['steps']] == [[], []]
    assert files(data_dir) == 0
    accept_all(client, job, status=409)


def test_a_save_that_fails_keeps_the_photos_with_the_import(client, data_dir):
    job = read(client, upload(client))
    accept_all(client, job)
    body = save_body([p['id'] for p in job['step_photos']]) | {'yield_quantity': 3}  # a quantity with no unit
    assert client.post(f'/api/imports/{job["id"]}/save', json=body).status_code == 422
    assert files(data_dir) == 2
    assert len(answer(client.get(f'/api/imports/{job["id"]}'))['step_photos']) == 2


def test_a_plain_new_recipe_takes_no_import_photos(client):
    assert client.post('/api/recipes', json=save_body([])).status_code == 422


def test_a_base_draft_with_an_accepted_photo_on_no_step_is_refused(client, extractor, data_dir):
    plain = TWO | {'ingredient_groups': [], 'servings_text': None, 'unsure': []}
    variant = plain | {'kind': 'variant', 'variant_of': 0, 'title': 'Invented lemon cake', 'step_photos': []}
    extractor.replies = [ok(recipes(plain, variant))]
    base = read(client, upload(client))
    [variant_id] = [item['id'] for item in answer(client.get('/api/imports')) if item['id'] != base['id']]
    accept_all(client, base)
    draft = base['draft'] | {'steps': base['draft']['steps'][:1]}
    base = answer(client.put(f'/api/imports/{base["id"]}/draft', json=draft))

    body = {'base_import_id': base['id'], 'operations': [], 'base_updated_at': base['updated_at']}
    refused = answer(client.post(f'/api/imports/{variant_id}/save-with-base', json=body), 422)

    assert 'base_import' in str(refused) and 'on no step' in str(refused)
    assert files(data_dir) == 2


def test_discarding_deletes_them_and_reading_again_deletes_a_siblings(client, extractor, data_dir):
    extractor.replies = [ok(recipes(TWO, TWO | {'title': 'Invented scones'})), ok(recipes(CARD))]
    job = read(client, upload(client))
    assert files(data_dir) == 4
    read(client, job['id'], replace=True)
    assert files(data_dir) == 0 and len(answer(client.get('/api/imports'))) == 1

    extractor.replies = [ok(recipes(TWO))]
    other = read(client, upload(client, drawn((30, 30, 220))))
    assert files(data_dir) == 2
    assert client.delete(f'/api/imports/{other["id"]}').status_code == 204
    assert files(data_dir) == 0


def test_the_sweep_and_a_backup_know_them(client, conn, data_dir, tmp_path):
    job = read(client, upload(client))
    kept = {photo.path for photo in imports_repo.get_job(conn, job['id']).step_photos}
    assert len(kept) == 2 and photos_repo.photo_paths(conn) == kept
    assert photos.sweep(data_dir, photos_repo.photo_paths(conn), grace_s=0) == []

    backups = tmp_path / 'backups'
    backups.mkdir()
    taken = make_snapshot(data_dir, backups, now=NOW, allow_same_device=True)
    copied = {f'photos/{path.name}' for path in (backups / taken.name / 'photos').iterdir()}
    assert copied == kept
    (data_dir / min(kept)).unlink()
    again = make_snapshot(data_dir, backups, now=NOW + timedelta(days=1), allow_same_device=True)
    assert [(file.path, file.what, file.id) for file in again.missing] == [
        (min(kept), 'a step photo of import', job['id'])
    ]


def test_a_database_from_before_them_is_backed_up(tmp_path):
    # An update backs up with the new code first, the database still at the version before (29).
    data_dir, backups = tmp_path / 'old', tmp_path / 'backups'
    data_dir.mkdir()
    backups.mkdir()
    conn = migrated_to(data_dir, 29)
    assert photos_repo.photo_paths(conn) == set()
    conn.close()
    assert make_snapshot(data_dir, backups, now=NOW, allow_same_device=True).snapshots == 1


# ---- offering photos found any other way (the plain function) ----


def offered(conn, data_dir, job_id, found):
    photo_suggestion.offer_step_photos(conn, data_dir, job_id, found)
    return imports_repo.get_job(conn, job_id)


def test_photos_are_offered_for_a_typed_imports_steps_within_the_limits(client, conn, data_dir):
    job_id = import_capture.capture_text(conn, data_dir, TYPED)
    steps = len(imports_repo.get_job(conn, job_id).draft['steps'])
    assert steps == 2
    photo = photos.prepare(drawn())

    job = offered(conn, data_dir, job_id, [(1, photo, True), (2, photo, False), (0, photo, False), (-1, photo, False)])

    by_id = {found.id: found for found in job.step_photos}
    assert [[by_id[i].best_guess for i in step['photos']] for step in job.draft['steps']] == [[False], [True]]
    assert files(data_dir) == 2  # those for steps it does not have are not kept
    job = offered(conn, data_dir, job_id, [(0, photo, False)] * 8)
    assert [len(step['photos']) for step in job.draft['steps']] == [6, 0]
    assert files(data_dir) == 6


def test_forty_photos_an_import_at_most(client, conn, data_dir):
    job_id = import_capture.capture_text(conn, data_dir, TYPED)
    imports_repo.update_draft(conn, job_id, {'steps': [{'text': f'Step {n}.'} for n in range(9)]})
    photo = photos.prepare(drawn())
    job = offered(conn, data_dir, job_id, [(n // 5, photo, False) for n in range(45)])
    assert len(job.step_photos) == files(data_dir) == 40


def test_an_import_with_no_draft_takes_none_and_a_failure_leaves_no_file(client, conn, data_dir, monkeypatch):
    job_id = import_capture.capture_text(conn, data_dir, 'Nothing to cook here.')
    photo = photos.prepare(drawn())
    assert offered(conn, data_dir, job_id, [(0, photo, False)]).step_photos == ()
    assert files(data_dir) == 0

    def locked(*args):
        raise RuntimeError('invented')

    monkeypatch.setattr(imports_repo, 'set_step_photos', locked)
    with pytest.raises(RuntimeError):
        photo_suggestion.offer_step_photos(conn, data_dir, job_id, [(0, photo, False)])
    assert files(data_dir) == 0


def test_a_text_read_again_keeps_its_photos_on_the_same_steps_while_there_are_as_many(
    client, extractor, conn, data_dir
):
    job_id = import_capture.capture_text(conn, data_dir, TYPED)
    photo = photos.prepare(drawn())
    [first, second] = offered(conn, data_dir, job_id, [(0, photo, False), (1, photo, False)]).step_photos
    answer(client.post(f'/api/imports/{job_id}/step-photos/{second.id}/accept'))
    three = CARD | {'steps': ['Whisk.', 'Rest.', 'Bake.']}
    extractor.replies = [ok(recipes(TWO)), ok(recipes(three))]  # boxes in a text mean nothing

    job = read(client, job_id, replace=True)

    assert job['draft']['title'] == CARD['title']
    assert placed(job) == [[first.id], [second.id]]
    assert [p['accepted'] for p in job['step_photos']] == [False, True]

    # A step more: which is which is anyone's guess, so the cook places them.
    job = read(client, job_id, replace=True)
    assert placed(job) == [[], [], []]
    assert [p['accepted'] for p in job['step_photos']] == [False, True] and files(data_dir) == 2


@pytest.mark.parametrize('change', ['reordered', 'reworded', 'one gone, one new'])
def test_photos_of_steps_changed_since_the_capture_are_on_no_step_when_read_again(
    client, extractor, conn, data_dir, change
):
    # The model reads the original order: as many steps by place would put an accepted photo on the wrong one.
    job_id = import_capture.capture_text(conn, data_dir, TYPED)
    photo = photos.prepare(drawn())
    offered(conn, data_dir, job_id, [(0, photo, False), (1, photo, False)])
    job = answer(client.get(f'/api/imports/{job_id}'))
    accept_all(client, job)
    draft = job['draft']
    whisk, bake = draft['steps']
    draft['steps'] = {
        'reordered': moved([bake, whisk]),
        'reworded': [whisk | {'text': 'Whisk the eggs well.'}, bake],
        'one gone, one new': moved([bake, whisk | {'text': 'Dust with sugar.', 'photos': []}]),
    }[change]
    answer(client.put(f'/api/imports/{job_id}/draft', json=draft))
    extractor.replies = [ok(recipes(CARD))]

    job = read(client, job_id, replace=True)

    assert len(job['draft']['steps']) == 2 and placed(job) == [[], []]
    assert [p['accepted'] for p in job['step_photos']] == [True, True] and files(data_dir) == 2


def test_photos_never_go_to_another_recipe_the_model_lists_first(client, extractor, conn, data_dir):
    job_id = import_capture.capture_text(conn, data_dir, TYPED)
    photo = photos.prepare(drawn())
    offered(conn, data_dir, job_id, [(0, photo, False), (1, photo, False)])
    accept_all(client, answer(client.get(f'/api/imports/{job_id}')))
    icing = CARD | {'title': 'Invented icing', 'steps': ['Melt the chocolate.', 'Whip the cream.']}
    extractor.replies = [ok(recipes(icing, CARD))]

    job = read(client, job_id, replace=True)

    assert job['draft']['title'] == 'Invented icing' and placed(job) == [[], []]
    assert [p['accepted'] for p in job['step_photos']] == [True, True] and files(data_dir) == 2


@pytest.mark.parametrize('data', [True, False])
def test_a_page_read_again_keeps_photos_where_the_cook_moved_them(client, extractor, conn, data_dir, data):
    page = web_page(told('one', 'two'))
    if not data:  # drafted from its readable text instead
        lines = '<h2>Ingredients</h2><ul><li>200 g flour</li><li>3 eggs</li><li>100 g honey</li></ul>'
        method = ''.join(f'<p>{text}</p>' for text in WORDS)
        body = f'<h1>Invented honey cake</h1>{lines}<h2>Method</h2>{method}'
        page = FetchedPage(url=SITE, media_type='text/html', charset='utf-8', body=body.encode())
    job_id = captured(conn, data_dir, page, picture).id
    if not data:
        offered(conn, data_dir, job_id, [(0, photos.prepare(drawn()), False), (1, photos.prepare(drawn()), False)])
    job = answer(client.get(f'/api/imports/{job_id}'))
    [[first], [second]] = placed(job)
    job['draft']['steps'][0]['photos'], job['draft']['steps'][1]['photos'] = [], [second, first]
    answer(client.put(f'/api/imports/{job_id}/draft', json=job['draft']))
    extractor.replies = [ok(recipes(CARD))]

    assert placed(read(client, job_id, replace=True)) == [[], [second, first]]


def test_a_draft_saved_without_naming_photos_keeps_those_stored_by_place(client):
    job = read(client, upload(client))
    base, (first, second) = f'/api/imports/{job["id"]}', [photo['id'] for photo in job['step_photos']]
    draft = job['draft']
    silent = [{key: value for key, value in step.items() if key != 'photos'} for step in draft['steps']]

    out = answer(client.put(f'{base}/draft', json=draft | {'steps': silent}))
    assert placed(out) == [[first], [second]]

    # One step says, taking the other's photo: it is on one step only.
    out = answer(
        client.put(f'{base}/draft', json=draft | {'steps': [silent[0] | {'photos': [first, second]}, silent[1]]})
    )
    assert placed(out) == [[first, second], []]
    # As many steps no longer: not guessed at, and none is lost.
    out = answer(client.put(f'{base}/draft', json=draft | {'steps': silent[:1]}))
    assert placed(out) == [[]] and len(out['step_photos']) == 2


# ---- cutting: pages, one budget, failures ----

PAGE_COLOURS = [(220, 30, 30), (30, 180, 30), (30, 30, 220), (230, 220, 30), (200, 40, 200)]


def scanned(colours) -> bytes:
    """A PDF whose every 200 x 150 pt page is one image, white with its left half in the page's own colour."""
    pages = []
    for colour in colours:
        page = Image.new('RGB', (200, 150), 'white')
        page.paste(colour, (0, 0, 100, 150))
        pages.append(page)
    out = io.BytesIO()
    pages[0].save(out, 'PDF', save_all=True, append_images=pages[1:], resolution=72)
    return out.getvalue()


def near(colour, expected) -> bool:
    return all(abs(a - b) < 12 for a, b in zip(colour, expected, strict=True))  # the PDF holds JPEGs


def middle(client, url) -> tuple[tuple[int, int], tuple[int, int, int]]:
    with Image.open(io.BytesIO(client.get(url).content)) as image:
        return image.size, image.convert('RGB').getpixel((image.width // 2, image.height // 2))


LEFT = {'width': 400, 'height': 300, 'left': 0, 'top': 0, 'right': 200, 'bottom': 300}


def test_a_photo_on_another_page_of_a_pdf_read_in_parts_is_cut_from_the_right_page(app, client, extractor):
    # 5 pages at 100 tokens, 300 a request: parts [1-3] and [3-5]. The second part's page 2 is the PDF's page 4; its
    # page 4 is past the part, so names nothing.
    app.state.budget = Budget(Decimal(20), Decimal(3), 300)
    extractor.tokens_per_page = 100
    in_first = CARD | {'step_photos': [step_photo(LEFT | {'page': 2}, 1)]}
    in_second = CARD | {
        'title': 'Invented scones',
        'step_photos': [step_photo(LEFT | {'page': page}, 0) for page in (2, 4, 3)],
    }
    extractor.replies = [ok(recipes(in_first)), ok(recipes(in_second))]
    first = read(client, upload(client, scanned(PAGE_COLOURS), 'book.pdf', 'application/pdf'))
    [other] = [item['id'] for item in answer(client.get('/api/imports')) if item['id'] != first['id']]
    second = answer(client.get(f'/api/imports/{other}'))

    size, colour = middle(client, first['step_photos'][0]['url'])
    assert size == (100, 150) and near(colour, PAGE_COLOURS[1])
    assert [len(ids) for ids in placed(first)] == [0, 1]
    found = [middle(client, photo['url'])[1] for photo in second['step_photos']]
    assert len(found) == 2 and near(found[0], PAGE_COLOURS[3]) and near(found[1], PAGE_COLOURS[4])


def test_a_page_is_read_once_however_its_boxes_are_ordered(client, extractor, monkeypatch):
    # Two rounds over five pages, more than the images kept at a time.
    order = [1, 2, 3, 4, 5, 1, 2, 3, 4, 5]
    boxes = [step_photo(LEFT | {'page': page}, i % 2) for i, page in enumerate(order)]
    extractor.replies = [ok(recipes(CARD | {'step_photos': boxes}))]
    reads = []
    image_data = pdf_pages.image_data
    monkeypatch.setattr(pdf_pages, 'image_data', lambda *args: reads.append(args[1]) or image_data(*args))

    job = read(client, upload(client, scanned(PAGE_COLOURS), 'scan.pdf', 'application/pdf'))

    assert reads == [1, 2, 3, 4, 5]
    # Still offered in the reply's order: step 0 has the entries at even places, pages 1, 3, 5, 2, 4.
    urls = {photo['id']: photo['url'] for photo in job['step_photos']}
    found = [middle(client, urls[photo_id])[1] for photo_id in placed(job)[0]]
    assert all(near(colour, PAGE_COLOURS[page - 1]) for colour, page in zip(found, [1, 3, 5, 2, 4], strict=True))


def test_the_dish_is_cut_first_and_one_budget_covers_the_steps(client, extractor, data_dir, monkeypatch, caplog):
    # A clock that stands at 0 for the start and the dish's turn, then is past the budget.
    ticks = iter([0.0, 0.0])
    monkeypatch.setattr(model_extraction, 'time', SimpleNamespace(monotonic=lambda: next(ticks, 1000.0)))
    extractor.replies = [ok(recipes(TWO | {'photo': BOX}))]
    with caplog.at_level('INFO', logger='recipeasy.services.model_extraction'):
        job = read(client, upload(client))
    assert job['suggested_photo_url'] is not None and job['step_photos'] == []
    assert job['draft']['title'] == CARD['title'] and files(data_dir) == 1
    assert caplog.text.count('no more photos cut') == 1


def test_a_photo_that_cannot_be_cut_costs_only_itself_and_is_logged(client, extractor, caplog):
    turned = step_photo(BOX | {'width': 150, 'height': 200, 'left': 0, 'right': 150}, 0)
    refused = step_photo(BOX | {'right': 260}, 0)
    extractor.replies = [ok(recipes(CARD | {'step_photos': [turned, refused, *TWO['step_photos']]}))]
    with caplog.at_level('INFO', logger='recipeasy.services.model_extraction'):
        job = read(client, upload(client))
    assert [len(ids) for ids in placed(job)] == [1, 1]
    assert 'recipe 1: no photo of step 1 cut: the 150 x 200 frame is not the shape' in caplog.text
    assert 'recipe 1: the step photo box is refused: its edges are not whole pixels' in caplog.text


def test_a_reading_that_cannot_be_stored_leaves_no_file(client, extractor, data_dir, monkeypatch):
    def refuse(*args, **kwargs):
        raise RuntimeError('invented')

    job_id = upload(client)
    monkeypatch.setattr(imports_repo, 'set_step_photos', refuse)
    failed = reading.failed(client, f'/api/imports/{job_id}/extract?reader=anthropic')
    assert failed['error_code'] == 'failed'
    assert files(data_dir) == 0
    assert answer(client.get(f'/api/imports/{job_id}'))['draft'] is None


# ---- a web page's own (its recipe data, its article) ----

SITE = 'https://kitchen.example/'
WORDS = ['Whisk the eggs with the honey until pale.', 'Fold in the flour and bake for 40 minutes.']


def web_page(article='', steps=WORDS, image=None) -> FetchedPage:
    """An invented recipe page: `article` above the recipe data, whose steps may be texts or HowToSteps."""
    data = {
        '@context': 'https://schema.org',
        '@type': 'Recipe',
        'name': 'Invented honey cake',
        'recipeIngredient': ['200 g flour', '3 eggs', '100 g honey'],
        'recipeInstructions': [{'@type': 'HowToStep', 'text': s} if isinstance(s, str) else s for s in steps],
    }
    data |= {'image': image} if image else {}
    html = f'<h1>Invented honey cake</h1>{article}<script type="application/ld+json">{json.dumps(data)}</script>'
    return FetchedPage(url=SITE, media_type='text/html', charset='utf-8', body=html.encode())


def told(*names) -> str:
    """The article's method: a photo above each step's words."""
    shown = zip(names, WORDS, strict=True)
    return '<h2>How to make it</h2>' + ''.join(
        f'<div><img src="/{name}.png"><p>{text}</p></div>' for name, text in shown
    )


def captured(conn, data_dir, page, fetch_image):
    return imports_repo.get_job(
        conn, import_capture.capture_url(conn, data_dir, SITE, fetch_page=lambda url: page, fetch_image=fetch_image)
    )


def picture(url) -> FetchedPage:
    return FetchedPage(url=url, media_type='image/png', charset=None, body=drawn())


def test_a_steps_own_photo_in_the_recipe_data_is_used_before_the_articles(client, conn, data_dir):
    asked = []
    own = {'@type': 'HowToStep', 'text': WORDS[0], 'image': {'@type': 'ImageObject', 'url': f'{SITE}own.png'}}
    page = web_page(told('one', 'two'), [own, WORDS[1]])

    job = captured(conn, data_dir, page, lambda url: asked.append(url) or picture(url))

    assert sorted(asked) == [f'{SITE}own.png', f'{SITE}two.png']
    assert [len(step['photos']) for step in job.draft['steps']] == [1, 1]
    assert not any(photo.best_guess or photo.accepted for photo in job.step_photos)


def test_the_dish_photo_named_for_every_step_is_no_step_photo(client, conn, data_dir):
    asked = []
    dish, other = f'{SITE}dish.png', f'{SITE}other.png'
    three = [*WORDS, 'Leave to cool.']
    for images in ([dish, None, None], [other, other, None]):
        steps = [{'@type': 'HowToStep', 'text': t, 'image': i} for t, i in zip(three, images, strict=True)]
        page = web_page(steps=steps, image=dish)
        assert captured(conn, data_dir, page, lambda url: asked.append(url) or picture(url)).step_photos == ()
    assert asked == [dish, dish]  # as the dish's photo alone


@pytest.mark.parametrize('names', [['dish.png'], ['wide.png', 'dish.png'], ['dish.png', 'wide.png']])
def test_no_photo_named_for_the_dish_is_a_step_photo(client, conn, data_dir, names):
    # Told again in the article beside the first step, and named by the second step's own data.
    asked = []
    own = {'@type': 'HowToStep', 'text': WORDS[1], 'image': f'{SITE}dish.png'}
    page = web_page(told('dish', 'two'), [WORDS[0], own], image=[f'{SITE}{name}' for name in names])

    job = captured(conn, data_dir, page, lambda url: asked.append(url) or picture(url))

    assert sorted(asked) == sorted([f'{SITE}{names[0]}', f'{SITE}two.png'])  # the dish's own, and the second step's
    assert [len(step['photos']) for step in job.draft['steps']] == [0, 1]


def test_the_photo_a_page_previews_itself_with_is_offered_as_the_dishs_and_for_no_step(client, conn, data_dir):
    asked = []
    own = {'@type': 'HowToStep', 'text': WORDS[0], 'image': f'{SITE}one.png'}
    page = web_page(told('one', 'two'), [own, WORDS[1]])
    page = replace(page, body=f'<meta property="og:image" content="{SITE}one.png">'.encode() + page.body)

    job = captured(conn, data_dir, page, lambda url: asked.append(url) or picture(url))

    assert sorted(asked) == [f'{SITE}one.png', f'{SITE}two.png']
    assert job.suggested_photo is not None
    assert [len(step['photos']) for step in job.draft['steps']] == [0, 1]


@pytest.mark.parametrize('heading', [True, False])
def test_an_articles_photo_of_a_step_is_never_offered_as_the_dishs(client, conn, data_dir, heading):
    # Nothing names a photo of the dish, and the first the article shows is the first step's, whether a heading says
    # where the method is or only the words beside the photo do (#433).
    asked = []
    article = told('one', 'two')
    page = web_page(article if heading else article.replace('<h2>How to make it</h2>', ''))

    job = captured(conn, data_dir, page, lambda url: asked.append(url) or picture(url))

    assert sorted(asked) == [f'{SITE}one.png', f'{SITE}two.png']
    assert (job.suggested_photo, job.suggested_photo_note) == (None, None)
    assert [len(step['photos']) for step in job.draft['steps']] == [1, 1]


def test_a_page_whose_photo_cannot_be_looked_for_is_still_captured(client, conn, data_dir, monkeypatch):
    def fail(*args):
        raise RuntimeError('invented')

    monkeypatch.setattr(import_capture, 'page_photo', fail)
    job = captured(conn, data_dir, web_page(told('one', 'two')), picture)
    assert job.draft['title'] == 'Invented honey cake'
    assert (job.suggested_photo, job.suggested_photo_note) == (None, None)
    assert [len(step['photos']) for step in job.draft['steps']] == [1, 1]


def test_a_step_made_of_directions_keeps_its_own_photo(client, conn, data_dir):
    asked = []
    parts = [{'@type': 'HowToDirection', 'text': text} for text in WORDS]
    step = {'@type': 'HowToStep', 'image': f'{SITE}own.png', 'itemListElement': parts}
    last = {'@type': 'HowToStep', 'itemListElement': [{'@type': 'HowToDirection', 'text': 'Cool.'}]}

    job = captured(conn, data_dir, web_page(steps=[step, last]), lambda url: asked.append(url) or picture(url))

    assert [step['text'] for step in job.draft['steps']] == [*WORDS, 'Cool.']
    assert asked == [f'{SITE}own.png']
    assert [len(step['photos']) for step in job.draft['steps']] == [1, 0, 0]


def test_a_step_photo_that_fails_costs_only_itself(client, conn, data_dir):
    def fetch(url):
        if url.endswith('one.png'):
            raise FetchError('the site answered with status 404')
        return picture(url)

    job = captured(conn, data_dir, web_page(told('one', 'two')), fetch)

    assert [len(step['photos']) for step in job.draft['steps']] == [0, 1]
    assert job.suggested_photo_note is None and files(data_dir) == 1


def test_a_slow_site_holds_a_capture_only_so_long(client, conn, data_dir, monkeypatch):
    monkeypatch.setattr(photo_suggestion, 'STEP_PHOTOS_S', 0.5)
    release = threading.Event()

    def fetch(url):
        if url.endswith('one.png'):
            release.wait(30)
        return picture(url)

    try:
        job = captured(conn, data_dir, web_page(told('one', 'two')), fetch)
        assert not release.is_set() and [len(step['photos']) for step in job.draft['steps']] == [0, 1]
    finally:
        release.set()


@pytest.mark.parametrize('broken', ['read_article', 'match_step_photos'])
def test_an_article_that_cannot_be_read_never_fails_the_capture(client, conn, data_dir, monkeypatch, broken):
    def fail(*args):
        raise RuntimeError('invented')

    monkeypatch.setattr(import_capture, broken, fail)
    job = captured(conn, data_dir, web_page(told('one', 'two')), picture)
    assert job.draft['title'] == 'Invented honey cake' and job.step_photos == () and files(data_dir) == 0


def test_photos_are_not_put_on_a_draft_changed_while_they_were_fetched(client, conn, data_dir):
    def fetch(url):
        if url.endswith('/one.png'):  # one edit: the two photos are fetched at the same time
            [job] = answer(client.get('/api/imports'))
            draft = answer(client.get(f'/api/imports/{job["id"]}'))['draft']
            answer(client.put(f'/api/imports/{job["id"]}/draft', json=draft | {'steps': moved(draft['steps'][1:])}))
        return picture(url)

    job = captured(conn, data_dir, web_page(told('one', 'two')), fetch)
    assert len(job.draft['steps']) == 1 and job.step_photos == () and files(data_dir) == 0


def test_a_private_address_in_an_article_is_never_reached(client, conn, data_dir):
    # The real fetcher, no network under it: a private address is refused before any connection.
    article = told('one', 'two').replace('src="/one.png"', 'src="http://192.168.1.1/one.png"')
    refused = []

    def fetch(url):
        if '192.168' not in url:
            return picture(url)
        with pytest.raises(FetchError) as error:
            REAL_FETCH_IMAGE(url, limits=photo_suggestion.PAGE_PHOTO_LIMITS)
        refused.append(str(error.value))
        raise error.value

    job = captured(conn, data_dir, web_page(article), fetch)
    assert len(refused) == 1 and [len(step['photos']) for step in job.draft['steps']] == [0, 1]
