"""Managing manual tags (#174): rename (and change kind), merge one into another, delete, and how many use each.

Each test drives a real app over a migrated database and builds its state through the API, with invented recipes.
A rename or merge changes what the resolved rows hold (their tag set and search text), so each test also asks
search, which reads only those rows.
"""

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.main import create_app
from recipeasy.starter_tags import STARTER_TAGS

STARTER = {tag.id for tag in STARTER_TAGS}  # a fresh install's starter tags (#272), unused here


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def recipe(client, title, *tags):
    body = {'title': title, 'tags': [{'name': name, 'kind': kind} for name, kind in tags]}
    response = client.post('/api/recipes', json=body)
    assert response.status_code == 201, response.text
    return response.json()


def variant(client, recipe_id, name, operations):
    response = client.post(f'/api/recipes/{recipe_id}/variants', json={'name': name, 'operations': operations})
    assert response.status_code == 201, response.text
    return response.json()


def own_tags(client):
    """The tags a test made: every tag but the starter ones."""
    return [tag for tag in client.get('/api/tags').json() if tag['id'] not in STARTER]


def tag_id(client, name):
    [found] = [tag for tag in client.get('/api/tags').json() if tag['name'] == name]
    return found['id']


def found(client, **params) -> list[tuple[str, str | None]]:
    """The search hits for these parameters, as (title, variant name), sorted so order does not matter."""
    response = client.get('/api/search', params=params)
    assert response.status_code == 200, response.text
    return sorted((hit['title'], hit['variant_name'] or '') for hit in response.json())


def tag_names(client, recipe_id):
    return [(tag['name'], tag['kind']) for tag in client.get(f'/api/recipes/{recipe_id}').json()['tags']]


def operations(client, recipe_id, variant_id):
    return client.get(f'/api/recipes/{recipe_id}/variants/{variant_id}').json()['operations']


# ---- rename and kind ----


def test_a_rename_shows_on_every_recipe_and_search_finds_the_new_name_only(client):
    tart = recipe(client, 'Fig tart', ('Pinic', 'occasion'))
    misspelt = tart['tags'][0]['id']

    response = client.put(f'/api/tags/{misspelt}', json={'name': 'Picnic', 'kind': 'occasion'})

    assert response.status_code == 200, response.text
    assert response.json() == {'id': misspelt, 'name': 'Picnic', 'kind': 'occasion', 'parents': []}
    assert tag_names(client, tart['id']) == [('Picnic', 'occasion')]
    assert found(client, q='picnic') == [('Fig tart', '')]
    assert found(client, q='pinic') == []
    # The id is kept, so a tag filter saved before the rename still works.
    assert found(client, tag=[misspelt]) == [('Fig tart', '')]


def test_changing_the_kind_keeps_the_name_and_the_recipes(client):
    tart = recipe(client, 'Fig tart', ('Picnic', 'other'))
    picnic = tart['tags'][0]['id']

    response = client.put(f'/api/tags/{picnic}', json={'name': 'Picnic', 'kind': 'occasion'})

    assert response.status_code == 200, response.text
    assert tag_names(client, tart['id']) == [('Picnic', 'occasion')]


def test_a_rename_may_change_only_case_and_spacing(client):
    picnic = recipe(client, 'Fig tart', ('picnic', 'occasion'))['tags'][0]['id']
    response = client.put(f'/api/tags/{picnic}', json={'name': ' Picnic ', 'kind': 'occasion'})
    assert response.status_code == 200, response.text
    assert response.json()['name'] == 'Picnic'


def test_a_rename_to_another_tags_name_is_a_409_that_points_at_merge(client):
    recipe(client, 'Fig tart', ('Pinic', 'occasion'), ('Picnic', 'occasion'))
    response = client.put(f'/api/tags/{tag_id(client, "Pinic")}', json={'name': 'PICNIC', 'kind': 'occasion'})
    assert response.status_code == 409
    assert response.json() == {'detail': "'PICNIC' is already the name of tag 'Picnic'; merge the two instead"}
    assert {tag['name'] for tag in own_tags(client)} == {'Pinic', 'Picnic'}


def test_a_rename_refuses_a_blank_name_an_unknown_kind_and_an_unknown_tag(client):
    picnic = recipe(client, 'Fig tart', ('Picnic', 'occasion'))['tags'][0]['id']
    assert client.put(f'/api/tags/{picnic}', json={'name': ' ', 'kind': 'occasion'}).status_code == 422
    assert client.put(f'/api/tags/{picnic}', json={'name': 'Picnic', 'kind': 'mood'}).status_code == 422
    missing = client.put(f'/api/tags/{uuid.uuid4()}', json={'name': 'Picnic', 'kind': 'occasion'})
    assert missing.status_code == 404


# ---- merge ----


@pytest.fixture
def merge_lib(client):
    """Two spellings of one tag across recipes and variants; returns the ids by name.

    Fig tart has Pinic; Plum cake has both; Pear loaf has Picnic. Pear loaf's 'Outdoor' variant adds Pinic, and
    Fig tart's 'Indoor' variant removes it.
    """
    tart = recipe(client, 'Fig tart', ('Pinic', 'occasion'))
    cake = recipe(client, 'Plum cake', ('Pinic', 'occasion'), ('Picnic', 'occasion'))
    loaf = recipe(client, 'Pear loaf', ('Picnic', 'occasion'), ('Loaf', 'type'))
    pinic, picnic = tag_id(client, 'Pinic'), tag_id(client, 'Picnic')
    outdoor = variant(client, loaf['id'], 'Outdoor', [{'op': 'add_tag', 'tag_id': pinic}])
    indoor = variant(client, tart['id'], 'Indoor', [{'op': 'remove_tag', 'tag_id': pinic}])
    return {
        'tart': tart['id'],
        'cake': cake['id'],
        'loaf': loaf['id'],
        'outdoor': outdoor['id'],
        'indoor': indoor['id'],
        'pinic': pinic,
        'picnic': picnic,
    }


def test_merge_moves_every_recipe_and_variant_use_onto_the_kept_tag_and_removes_the_other(client, merge_lib):
    ids = merge_lib

    response = client.post(f'/api/tags/{ids["pinic"]}/merge', json={'into': ids['picnic']})

    assert response.status_code == 200, response.text
    assert response.json() == {
        'id': ids['picnic'],
        'name': 'Picnic',
        'kind': 'occasion',
        'parents': [],
        'dropped_links': [],
    }
    assert [tag['name'] for tag in own_tags(client)] == ['Loaf', 'Picnic']
    assert tag_names(client, ids['tart']) == [('Picnic', 'occasion')]
    assert tag_names(client, ids['cake']) == [('Picnic', 'occasion')]  # once, not twice
    assert tag_names(client, ids['loaf']) == [('Loaf', 'type'), ('Picnic', 'occasion')]
    assert operations(client, ids['loaf'], ids['outdoor']) == [{'op': 'add_tag', 'tag_id': ids['picnic']}]
    assert operations(client, ids['tart'], ids['indoor']) == [{'op': 'remove_tag', 'tag_id': ids['picnic']}]
    for recipe_id, variant_id in ((ids['loaf'], ids['outdoor']), (ids['tart'], ids['indoor'])):
        assert client.get(f'/api/recipes/{recipe_id}/variants/{variant_id}').json()['status'] == 'ok'


def test_after_a_merge_search_finds_every_use_by_the_kept_tag_and_its_name(client, merge_lib):
    ids = merge_lib
    client.post(f'/api/tags/{ids["pinic"]}/merge', json={'into': ids['picnic']})

    everyone = [('Fig tart', ''), ('Pear loaf', ''), ('Pear loaf', 'Outdoor'), ('Plum cake', '')]
    assert found(client, tag=[ids['picnic']]) == everyone  # Indoor removes it
    assert found(client, q='picnic') == everyone
    assert found(client, q='pinic') == []
    # The merged tag is gone: a filter naming it is refused, never silently empty.
    assert client.get('/api/search', params={'tag': [ids['pinic']]}).status_code == 422


def test_a_merge_never_changes_whether_a_variant_has_the_tag(client, merge_lib):
    ids = merge_lib
    # Plum cake has both spellings. 'No typo' removes only Pinic, so it still has Picnic; 'Swap' adds Pinic and
    # removes Picnic, so it has Pinic. Rewriting each op alone would leave both with neither.
    no_typo = variant(client, ids['cake'], 'No typo', [{'op': 'remove_tag', 'tag_id': ids['pinic']}])
    swap = variant(
        client,
        ids['loaf'],
        'Swap',
        [{'op': 'add_tag', 'tag_id': ids['pinic']}, {'op': 'remove_tag', 'tag_id': ids['picnic']}],
    )

    assert client.post(f'/api/tags/{ids["pinic"]}/merge', json={'into': ids['picnic']}).status_code == 200

    assert ('Plum cake', 'No typo') in found(client, tag=[ids['picnic']])
    assert ('Pear loaf', 'Swap') in found(client, tag=[ids['picnic']])
    # Both bases now have Picnic themselves, so neither patch needs a tag operation at all.
    assert operations(client, ids['cake'], no_typo['id']) == []
    assert operations(client, ids['loaf'], swap['id']) == []


def test_merge_refuses_itself_an_unknown_target_and_an_unknown_tag(client, merge_lib):
    ids = merge_lib
    itself = client.post(f'/api/tags/{ids["pinic"]}/merge', json={'into': ids['pinic']})
    assert itself.status_code == 422
    assert [e['loc'] for e in itself.json()['detail']] == [['body', 'into']]
    unknown = client.post(f'/api/tags/{ids["pinic"]}/merge', json={'into': str(uuid.uuid4())})
    assert unknown.status_code == 422
    assert [e['loc'] for e in unknown.json()['detail']] == [['body', 'into']]
    assert client.post(f'/api/tags/{uuid.uuid4()}/merge', json={'into': ids['picnic']}).status_code == 404
    assert len(own_tags(client)) == 3


def test_merge_refuses_while_a_variant_it_cannot_read_may_use_the_tag_and_changes_nothing(client, merge_lib):
    ids = merge_lib
    # A variant written by a newer Recipeasy: its operations cannot be read, so they cannot be rewritten safely.
    conn = db.connect(client.app.state.db_path)
    with conn:
        conn.execute(
            'INSERT INTO variant (id, base_recipe_id, name, name_key, format_version, operations) '
            "VALUES (?, ?, 'Future', 'future', 99, ?)",
            (str(uuid.uuid4()), ids['cake'], json.dumps([{'op': 'add_tag_v99', 'tag_id': ids['pinic']}])),
        )
    conn.close()

    response = client.post(f'/api/tags/{ids["pinic"]}/merge', json={'into': ids['picnic']})

    assert response.status_code == 409
    assert response.json() == {
        'detail': "tag 'Pinic' may be used by variant 'Future' of 'Plum cake', which this version cannot read"
    }
    assert tag_names(client, ids['tart']) == [('Pinic', 'occasion')]


# ---- a save made from before the change (#106) ----


def stale_save(client, loaded):
    """The save another device sends for a recipe it loaded earlier, with new notes: its tags by name, as loaded."""
    not_sent = {'id', 'tags', 'photo_url', 'created_at', 'updated_at', 'revision', 'warnings'}
    body = {key: value for key, value in loaded.items() if key not in not_sent} | {
        'tags': [{'name': tag['name'], 'kind': tag['kind']} for tag in loaded['tags']],
        'notes': 'Edited elsewhere.',
        'expected_revision': loaded['revision'],
    }
    return client.put(f'/api/recipes/{loaded["id"]}', json=body)


@pytest.mark.parametrize(
    ('change', 'left'),
    [
        (lambda client, pinic, picnic: client.post(f'/api/tags/{pinic}/merge', json={'into': picnic}), ['Picnic']),
        (lambda client, pinic, picnic: client.delete(f'/api/tags/{pinic}'), []),
        (
            lambda client, pinic, picnic: client.put(f'/api/tags/{pinic}', json={'name': 'Outing', 'kind': 'occasion'}),
            ['Outing'],
        ),
    ],
    ids=['merge', 'delete', 'rename'],
)
def test_a_save_from_before_a_tag_change_is_refused_and_does_not_bring_the_old_tag_back(client, change, left):
    loaded = recipe(client, 'Fig tart', ('Pinic', 'occasion'))
    other = recipe(client, 'Pear loaf', ('Picnic', 'occasion'))
    assert (loaded['revision'], other['revision']) == (1, 1)

    response = change(client, tag_id(client, 'Pinic'), tag_id(client, 'Picnic'))
    assert response.status_code in (200, 204), response.text

    refused = stale_save(client, loaded)
    assert refused.status_code == 409, refused.text
    current = refused.json()['current']
    assert refused.json()['code'] == 'revision_changed'
    assert (current['revision'], [tag['name'] for tag in current['tags']], current['notes']) == (2, left, None)
    # Not put first on the newest-first shelves by it.
    assert current['updated_at'] == loaded['updated_at']
    assert 'Pinic' not in {tag['name'] for tag in own_tags(client)}
    # A recipe the change did not touch still saves from what was loaded.
    assert stale_save(client, other).status_code == 200


def test_a_merge_raises_the_revision_once_of_the_recipes_that_had_the_merged_tag_only(client, merge_lib):
    ids = merge_lib
    client.post(f'/api/tags/{ids["pinic"]}/merge', json={'into': ids['picnic']})
    # Fig tart had Pinic and Plum cake both; Pear loaf only Picnic, and its variant's patch is not its own data.
    revisions = {name: client.get(f'/api/recipes/{ids[name]}').json()['revision'] for name in ('tart', 'cake', 'loaf')}
    assert revisions == {'tart': 2, 'cake': 2, 'loaf': 1}


def test_a_refused_merge_or_rename_leaves_the_revision(client, merge_lib):
    ids = merge_lib
    assert client.post(f'/api/tags/{ids["pinic"]}/merge', json={'into': ids['pinic']}).status_code == 422
    assert client.put(f'/api/tags/{ids["pinic"]}', json={'name': 'Picnic', 'kind': 'occasion'}).status_code == 409
    assert client.get(f'/api/recipes/{ids["tart"]}').json()['revision'] == 1


@pytest.mark.parametrize('body', [{'name': 'PINIC', 'kind': 'occasion'}, {'name': 'Pinic', 'kind': 'other'}])
def test_a_tag_change_that_keeps_the_name_leaves_the_revision_and_no_save_undoes_it(client, body):
    # The name still finds the tag, so a save from before cannot bring back another: a changed case is kept, and
    # a changed kind is refused on the tag's field.
    loaded = recipe(client, 'Fig tart', ('Pinic', 'occasion'))
    pinic = tag_id(client, 'Pinic')
    assert client.put(f'/api/tags/{pinic}', json=body).status_code == 200
    assert client.get(f'/api/recipes/{loaded["id"]}').json()['revision'] == 1
    assert stale_save(client, loaded).status_code == (200 if body['kind'] == 'occasion' else 422)
    assert [(tag['id'], tag['name'], tag['kind']) for tag in own_tags(client)] == [(pinic, body['name'], body['kind'])]


@pytest.mark.parametrize('operation', ['add_tag', 'remove_tag'])
def test_a_variant_save_naming_a_merged_tag_is_refused(client, operation):
    # A patch names a tag by id, so one sent from before a merge cannot bring the merged tag back.
    base_tags = [('Pinic', 'occasion')] if operation == 'remove_tag' else []
    tart = recipe(client, 'Fig tart', *base_tags)
    recipe(client, 'Pear loaf', ('Pinic', 'occasion'), ('Picnic', 'occasion'))
    pinic, picnic = tag_id(client, 'Pinic'), tag_id(client, 'Picnic')
    before = [{'op': operation, 'tag_id': pinic}]
    indoor = variant(client, tart['id'], 'Indoor', before)
    assert client.post(f'/api/tags/{pinic}/merge', json={'into': picnic}).status_code == 200

    path = f'/api/recipes/{tart["id"]}/variants/{indoor["id"]}'
    refused = client.put(path, json={'name': 'Indoor', 'operations': before})
    assert refused.status_code == 422, refused.text
    assert refused.json()['detail'][0]['loc'] == ['body', 'operations', 0, 'tag_id']
    assert operations(client, tart['id'], indoor['id']) == [{'op': operation, 'tag_id': picnic}]


# ---- delete and usage ----


def test_usage_counts_the_recipes_and_variants_using_each_tag(client, merge_lib):
    ids = merge_lib
    response = client.get('/api/tags/usage')
    assert response.status_code == 200, response.text
    usage = {
        row['tag_id']: (row['recipes'], row['variants']) for row in response.json() if row['tag_id'] not in STARTER
    }
    loaf = tag_id(client, 'Loaf')
    # Pinic: Fig tart and Plum cake, and both variants (one adds it, one removes it).
    assert usage == {ids['pinic']: (2, 2), ids['picnic']: (2, 0), loaf: (1, 0)}


def test_an_unused_tag_counts_none(client):
    picnic = client.post('/api/tags', json={'name': 'Picnic', 'kind': 'occasion'}).json()
    usage = client.get('/api/tags/usage').json()
    assert [row for row in usage if row['tag_id'] not in STARTER] == [
        {'tag_id': picnic['id'], 'recipes': 0, 'variants': 0}
    ]
    assert all((row['recipes'], row['variants']) == (0, 0) for row in usage)


def test_deleting_a_tag_in_use_takes_it_off_every_recipe_and_out_of_every_patch(client, merge_lib):
    ids = merge_lib

    response = client.delete(f'/api/tags/{ids["pinic"]}')

    assert response.status_code == 204
    assert [tag['name'] for tag in own_tags(client)] == ['Loaf', 'Picnic']
    assert tag_names(client, ids['tart']) == []
    assert tag_names(client, ids['cake']) == [('Picnic', 'occasion')]
    # Adding or removing a tag that no longer exists means nothing: the operation goes, the variant stays ok.
    assert operations(client, ids['loaf'], ids['outdoor']) == []
    assert operations(client, ids['tart'], ids['indoor']) == []
    assert client.get(f'/api/recipes/{ids["loaf"]}/variants/{ids["outdoor"]}').json()['status'] == 'ok'
    assert found(client, q='pinic') == []
    assert found(client, tag=[ids['picnic']]) == [('Pear loaf', ''), ('Pear loaf', 'Outdoor'), ('Plum cake', '')]


def test_deleting_an_unknown_tag_is_a_404(client):
    assert client.delete(f'/api/tags/{uuid.uuid4()}').status_code == 404


def test_the_tag_endpoints_are_documented(client):
    paths = client.get('/openapi.json').json()['paths']
    assert set(paths['/api/tags/{tag_id}']) == {'put', 'delete'}
    assert set(paths['/api/tags/{tag_id}/merge']) == {'post'}
    assert set(paths['/api/tags/usage']) == {'get'}
    assert {'404', '409', '422'} <= set(paths['/api/tags/{tag_id}']['put']['responses'])
    assert {'404', '409', '422'} <= set(paths['/api/tags/{tag_id}/merge']['post']['responses'])
