"""The type tag hierarchy over the API (#272): reading and setting parents, the guards, delete, merge and rename.

Each test drives a real app over a fresh, migrated database, so the starter taxonomy is there; the tags each test
makes for itself are invented and named so they cannot clash with it. Expected values are read off the small
drawings in each test.
"""

import io
import json
import uuid
import zipfile

import pytest
from fastapi.testclient import TestClient

from recipeasy.main import create_app
from recipeasy.starter_tags import STARTER_TAGS


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def make(client, name, kind='type'):
    response = client.post('/api/tags', json={'name': name, 'kind': kind})
    assert response.status_code == 200, response.text
    return response.json()['id']


def put_parents(client, tag_id, parents, *, name=None, kind='type'):
    tag = tag_of(client, tag_id)
    body = {'name': name or tag['name'], 'kind': kind, 'parents': parents}
    return client.put(f'/api/tags/{tag_id}', json=body)


def link(client, tag_id, *parents):
    response = put_parents(client, tag_id, list(parents))
    assert response.status_code == 200, response.text
    return response.json()


def tag_of(client, tag_id):
    [found] = [tag for tag in client.get('/api/tags').json() if tag['id'] == tag_id]
    return found


def parents_of(client, tag_id):
    return set(tag_of(client, tag_id)['parents'])


def error(response):
    assert response.status_code == 422, response.text
    [detail] = response.json()['detail']
    return detail['loc'], detail['msg']


STARTER = {tag.key: tag.id for tag in STARTER_TAGS}


# ---- reading ----


def test_the_tag_list_gives_every_tags_parents_so_one_call_has_the_whole_graph(client):
    tags = {tag['id']: tag for tag in client.get('/api/tags').json()}
    assert tags[STARTER['swiss_meringue_buttercream']]['parents'] == [STARTER['meringue_buttercreams']]
    assert set(tags[STARTER['ganache']]['parents']) == {
        STARTER['frostings'],
        STARTER['fillings'],
        STARTER['glazes_syrups'],
    }
    assert tags[STARTER['frostings']]['parents'] == []
    assert tags[STARTER['frostings']]['kind'] == 'type'


# ---- setting parents ----


def test_parents_are_set_replaced_and_cleared(client):
    tea, bakes, loaves = make(client, 'Test teatime'), make(client, 'Test bakes'), make(client, 'Test loaves')

    assert link(client, loaves, tea, bakes)['parents'] == [bakes, tea]  # by name: Test bakes, Test teatime
    assert parents_of(client, loaves) == {tea, bakes}
    link(client, loaves, bakes)
    assert parents_of(client, loaves) == {bakes}
    link(client, loaves)
    assert parents_of(client, loaves) == set()


def test_a_rename_or_a_body_without_parents_keeps_the_links(client):
    bakes, loaves = make(client, 'Test bakes'), make(client, 'Test loaves')
    link(client, loaves, bakes)

    response = client.put(f'/api/tags/{loaves}', json={'name': 'Test breads', 'kind': 'type'})

    assert response.status_code == 200, response.text
    assert response.json() == {'id': loaves, 'name': 'Test breads', 'kind': 'type', 'parents': [bakes]}


def test_each_guard_is_a_422_with_its_reason(client):
    # a ─ b ─ c, and a cuisine tag.
    a, b, c = make(client, 'Test a'), make(client, 'Test b'), make(client, 'Test c')
    link(client, b, a)
    link(client, c, b)
    italian = make(client, 'Test Italian', 'cuisine')
    d, e, f, g = (make(client, f'Test {n}') for n in 'defg')

    assert error(put_parents(client, a, [a])) == (['body', 'parents', 0], 'a tag cannot be its own parent')
    loc, msg = error(put_parents(client, a, [c]))
    assert loc == ['body', 'parents', 0] and 'cycle' in msg
    loc, msg = error(put_parents(client, g, [a, d, e, f]))
    assert loc == ['body', 'parents'] and 'at most 3' in msg
    loc, msg = error(put_parents(client, d, [italian]))
    assert loc == ['body', 'parents', 0] and 'cuisine' in msg
    loc, msg = error(put_parents(client, italian, [a], kind='cuisine'))
    assert loc == ['body', 'parents'] and 'cuisine' in msg
    loc, msg = error(put_parents(client, d, [str(uuid.uuid4())]))
    assert loc == ['body', 'parents', 0] and 'no tag' in msg
    loc, msg = error(put_parents(client, d, [a, a]))
    assert loc == ['body', 'parents', 1] and 'twice' in msg
    # a b c, then d under c is four levels; e under d would be five.
    link(client, d, c)
    loc, msg = error(put_parents(client, e, [d]))
    assert loc == ['body', 'parents', 0] and '5 levels' in msg
    # Nothing refused was stored.
    assert parents_of(client, a) == set() and parents_of(client, e) == set()


def test_a_tag_with_links_keeps_the_type_kind(client):
    bakes, loaves = make(client, 'Test bakes'), make(client, 'Test loaves')
    link(client, loaves, bakes)

    loc, msg = error(client.put(f'/api/tags/{bakes}', json={'name': 'Test bakes', 'kind': 'occasion'}))
    assert loc == ['body', 'kind'] and 'under it' in msg
    # A child may leave the hierarchy in the same save that changes its kind.
    response = client.put(f'/api/tags/{loaves}', json={'name': 'Test loaves', 'kind': 'other', 'parents': []})
    assert response.status_code == 200, response.text
    assert response.json()['parents'] == []


# ---- delete ----


def test_deleting_a_tag_puts_its_children_under_its_parents(client):
    # top ─ middle ─ low, and low also under side. Deleting middle puts low under top and side.
    top, middle, low, side = (make(client, f'Test {n}') for n in ('top', 'middle', 'low', 'side'))
    link(client, middle, top)
    link(client, low, middle, side)

    assert client.delete(f'/api/tags/{middle}').status_code == 204

    assert parents_of(client, low) == {top, side}
    assert all(tag['id'] != middle for tag in client.get('/api/tags').json())


def test_a_delete_that_would_give_a_child_four_parents_is_refused_and_changes_nothing(client):
    p1, p2, x, y, child = (make(client, f'Test {n}') for n in ('p1', 'p2', 'x', 'y', 'child'))
    middle = make(client, 'Test middle')
    link(client, middle, p1, p2)
    link(client, child, middle, x, y)

    response = client.delete(f'/api/tags/{middle}')

    assert response.status_code == 409
    assert "'Test child' would have 4 parents" in response.json()['detail']
    assert parents_of(client, child) == {middle, x, y}


# ---- merge ----


def test_a_merge_moves_the_links_and_says_which_it_dropped(client):
    # top ─ old ─ low, and old also under new: merging old into new keeps new under top, low under new, and drops
    # the old ─ new link (new under itself).
    top, old, new, low = (make(client, f'Test {n}') for n in ('top', 'old', 'new', 'low'))
    link(client, old, top, new)
    link(client, low, old)

    response = client.post(f'/api/tags/{old}/merge', json={'into': new})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body['id'] == new and body['parents'] == [top]
    assert body['dropped_links'] == [{'tag_id': new, 'parent_id': new, 'reason': 'self'}]
    assert parents_of(client, low) == {new}


def test_a_merge_into_a_flat_tag_drops_the_links(client):
    top, old = make(client, 'Test top'), make(client, 'Test old')
    link(client, old, top)
    party = make(client, 'Test party', 'occasion')

    body = client.post(f'/api/tags/{old}/merge', json={'into': party}).json()

    assert body['parents'] == []
    assert body['dropped_links'] == [{'tag_id': party, 'parent_id': top, 'reason': 'kind'}]


# ---- export and import ----


def export_doc(client):
    with zipfile.ZipFile(io.BytesIO(client.get('/api/export').content)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}, json.loads(
            archive.read('recipeasy.json')
        )


def reimport(tmp_path, files, doc):
    files = files | {'recipeasy.json': json.dumps(doc).encode()}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    target = TestClient(create_app(data_dir=tmp_path / 'target'))
    return target, buffer.getvalue()


def test_an_export_carries_parents_only_where_a_tag_has_some_and_they_import_back(client, tmp_path):
    bakes, loaves = make(client, 'Test bakes'), make(client, 'Test loaves')
    link(client, loaves, bakes, STARTER['breads'])
    files, doc = export_doc(client)
    by_id = {tag['id']: tag for tag in doc['tags']}
    assert by_id[loaves] == {'id': loaves, 'name': 'Test loaves', 'kind': 'type', 'parents': [STARTER['breads'], bakes]}
    assert by_id[bakes] == {'id': bakes, 'name': 'Test bakes', 'kind': 'type'}  # no parents: left out

    target, data = reimport(tmp_path, files, doc)
    with target:
        response = target.post('/api/export/import', files={'file': ('e.zip', data, 'application/zip')})
        assert response.status_code == 201, response.text
        assert set(parents_of(target, loaves)) == {STARTER['breads'], bakes}
        assert parents_of(target, STARTER['swiss_meringue_buttercream']) == {STARTER['meringue_buttercreams']}


def test_an_import_checks_the_hierarchys_rules(client, tmp_path):
    files, doc = export_doc(client)
    position = {tag['id']: i for i, tag in enumerate(doc['tags'])}
    # Frostings under Swiss meringue buttercream, which is three levels under it: a cycle.
    doc['tags'][position[STARTER['frostings']]]['parents'] = [STARTER['swiss_meringue_buttercream']]

    target, data = reimport(tmp_path, files, doc)
    with target:
        response = target.post('/api/export/import', files={'file': ('e.zip', data, 'application/zip')})
    assert response.status_code == 422, response.text
    [detail] = response.json()['detail']
    assert 'cycle' in detail['msg']
    assert detail['loc'][:2] == ['body', 'tags'] and detail['loc'][3] == 'parents'
