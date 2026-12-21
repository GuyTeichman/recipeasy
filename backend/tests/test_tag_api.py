"""POST /api/tags: find a manual tag by name, or store it, so a variant's patch can add it by id.

Each test drives a real app over a migrated database, with invented tags.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from recipeasy.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def test_a_new_tag_is_stored_and_returned_with_its_id(client):
    response = client.post('/api/tags', json={'name': '  Picnic ', 'kind': 'occasion'})
    assert response.status_code == 200, response.text
    tag = response.json()
    uuid.UUID(tag['id'])
    assert (tag['name'], tag['kind']) == ('Picnic', 'occasion')


def test_a_tag_already_stored_is_returned_as_stored_by_name_key(client):
    first = client.post('/api/tags', json={'name': 'Picnic', 'kind': 'occasion'}).json()
    # Compared by name key: case and spacing do not make a second tag; the stored spelling is kept.
    again = client.post('/api/tags', json={'name': ' PICNIC', 'kind': 'occasion'})
    assert again.status_code == 200
    assert again.json() == first


def test_a_tag_a_recipe_stored_is_found(client):
    recipe = client.post('/api/recipes', json={'title': 'Fig tart', 'tags': [{'name': 'Tart', 'kind': 'type'}]}).json()
    found = client.post('/api/tags', json={'name': 'tart', 'kind': 'type'}).json()
    assert found == recipe['tags'][0]


def test_a_tag_named_with_another_kind_is_a_422_at_kind(client):
    client.post('/api/tags', json={'name': 'Picnic', 'kind': 'occasion'})
    response = client.post('/api/tags', json={'name': 'picnic', 'kind': 'cuisine'})
    assert response.status_code == 422
    [error] = response.json()['detail']
    assert error['loc'] == ['body', 'kind']
    assert error['msg'] == "tag 'Picnic' already exists with kind 'occasion'"


def test_a_blank_name_or_unknown_kind_is_a_422(client):
    assert client.post('/api/tags', json={'name': '  ', 'kind': 'type'}).status_code == 422
    assert client.post('/api/tags', json={'name': 'Picnic', 'kind': 'mood'}).status_code == 422


def test_list_tags_returns_every_stored_tag_by_name_key(client):
    starter = client.get('/api/tags').json()  # a fresh install's starter tags (#272)
    client.post('/api/recipes', json={'title': 'Fig tart', 'tags': [{'name': 'tart', 'kind': 'type'}]})
    picnic = client.post('/api/tags', json={'name': 'Picnic', 'kind': 'occasion'}).json()
    apple = client.post('/api/tags', json={'name': 'apple', 'kind': 'type'}).json()

    response = client.get('/api/tags')

    assert response.status_code == 200
    tart = client.post('/api/tags', json={'name': 'Tart', 'kind': 'type'}).json()
    # By name key, so case does not count: "apple" before "Picnic" (plain byte order would put "P" first).
    none = {'parents': []}
    assert [tag for tag in response.json() if tag not in starter] == [apple | none, picnic | none, tart | none]
    assert tart['name'] == 'tart'  # as first stored
