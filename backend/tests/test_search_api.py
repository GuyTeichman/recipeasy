"""GET /api/search (#36): ranked full-text hits over every resolved base recipe and variant.

Each test drives a real app over a migrated database, building state through the endpoints, with
invented recipes. Expected values are worked out by hand.
"""

import pytest
from fastapi.testclient import TestClient

from recipeasy.domain.derived_tags import TAG_KEYS
from recipeasy.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def post(client, path, body):
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def search(client, q=None) -> list[dict]:
    response = client.get('/api/search', params=None if q is None else {'q': q})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def library(client):
    """Toffee apples (a base and a variant 'Sticky') and a chocolate-dipped pear with nothing classified."""
    toffee = post(client, '/api/ingredients', {'name': 'Toffee sauce', 'aliases': ['Caramel sauce']})
    pear = post(client, '/api/ingredients', {'name': 'Conference pear'})
    apples = post(
        client,
        '/api/recipes',
        {
            'title': 'Toffee apples',
            'work_time_s': 900,
            'total_time_s': 1800,
            'complexity': 2,
            'lines': [{'ingredient_id': toffee['id'], 'quantity': 200, 'unit': 'g'}],
            'steps': [{'text': 'Dip each apple and leave to set.'}],
            'tags': [{'name': 'Bonfire night', 'kind': 'occasion'}],
        },
    )
    sticky = post(
        client,
        f'/api/recipes/{apples["id"]}/variants',
        {'name': 'Sticky', 'operations': [{'op': 'set_meta', 'total_time_s': 2700}]},
    )
    dipped = post(
        client,
        '/api/recipes',
        {
            'title': 'Chocolate-dipped pears',
            'lines': [{'ingredient_id': pear['id'], 'quantity': 4, 'unit': 'g'}],
            'notes': 'Pairs well with caramel.',
        },
    )
    return {'apples': apples, 'sticky': sticky, 'dipped': dipped}


def test_a_hit_carries_its_ids_names_times_tags_and_derived_tags(client, library):
    hits = search(client, 'toffee')
    apples, sticky = library['apples'], library['sticky']
    unknown = [{'key': key, 'value': 'unknown', 'optional_only': False} for key in TAG_KEYS]
    tag = apples['tags'][0]
    assert hits == [
        {
            'recipe_id': apples['id'],
            'variant_id': None,
            'title': 'Toffee apples',
            'variant_name': None,
            'work_time_s': 900,
            'total_time_s': 1800,
            'complexity': 2,
            'problem': None,
            'tags': [{'id': tag['id'], 'name': 'Bonfire night', 'kind': 'occasion'}],
            # Toffee sauce has no flags recorded: every tag unknown, never yes.
            'derived_tags': {'tags': unknown, 'kosher_label': 'unknown'},
            'matched_alias': None,  # found by its title (#268)
        },
        {
            'recipe_id': apples['id'],
            'variant_id': sticky['id'],
            'title': 'Toffee apples',
            'variant_name': 'Sticky',
            'work_time_s': 900,
            'total_time_s': 2700,  # its own set_meta
            'complexity': 2,
            'problem': None,
            'tags': [{'id': tag['id'], 'name': 'Bonfire night', 'kind': 'occasion'}],
            'derived_tags': {'tags': unknown, 'kosher_label': 'unknown'},
            'matched_alias': None,  # found by its title (#268)
        },
    ]


def test_hits_are_ranked_title_then_ingredient_then_notes(client, library):
    # "caramel": the apples' toffee sauce has it as an alias (ingredient), the pears' notes mention it.
    assert [(h['title'], h['variant_name']) for h in search(client, 'caramel')] == [
        ('Toffee apples', None),
        ('Toffee apples', 'Sticky'),
        ('Chocolate-dipped pears', None),
    ]
    assert [h['title'] for h in search(client, 'pear')] == ['Chocolate-dipped pears']  # title (and ingredient)


def test_no_query_lists_every_row_by_title(client, library):
    expected = [('Chocolate-dipped pears', None), ('Toffee apples', None), ('Toffee apples', 'Sticky')]
    assert [(h['title'], h['variant_name']) for h in search(client)] == expected
    assert [(h['title'], h['variant_name']) for h in search(client, '')] == expected


@pytest.mark.parametrize('q', ['"', 'NEAR(', '-x', '', 'a" OR "b', 'toffee"', '(', 'col:umn', '*', '^x', '\x00'])
def test_typed_query_syntax_is_never_an_error(client, library, q):
    search(client, q)  # 200, whatever the input


def test_a_query_beyond_the_limit_is_a_422(client):
    assert client.get('/api/search', params={'q': 'a' * 200}).status_code == 200
    assert client.get('/api/search', params={'q': 'a' * 201}).status_code == 422


def test_deleting_a_variant_removes_its_hit(client, library):
    # Editing a step is covered at the repository (test_search_repository); every save rebuilds the same way.
    apples = library['apples']
    assert client.delete(f'/api/recipes/{apples["id"]}/variants/{library["sticky"]["id"]}').status_code == 204
    assert [(h['title'], h['variant_name']) for h in search(client, 'toffee')] == [('Toffee apples', None)]
