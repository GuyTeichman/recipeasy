"""Search under a type tag takes in every tag below it (#272), walked at query time.

Each test builds its own invented hierarchy through the API:

    Test desserts
    └─ Test frostings
       └─ Test meringue creams   (also under Test meringues)
    Test meringues

and recipes tagged at different levels, so each expected hit list is read off the drawing.
"""

import pytest
from fastapi.testclient import TestClient

from recipeasy.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def recipe(client, title, *tags):
    body = {'title': title, 'tags': [{'name': name, 'kind': 'type'} for name in tags]}
    return ok(client.post('/api/recipes', json=body), 201)


def tag_id(client, name):
    [found] = [tag['id'] for tag in ok(client.get('/api/tags')) if tag['name'] == name]
    return found


def link(client, name, *parents):
    body = {'name': name, 'kind': 'type', 'parents': [tag_id(client, p) for p in parents]}
    ok(client.put(f'/api/tags/{tag_id(client, name)}', json=body))


def found(client, **params):
    return sorted((hit['title'], hit['variant_name'] or '') for hit in ok(client.get('/api/search', params=params)))


@pytest.fixture
def library(client):
    cream = recipe(client, 'Invented meringue cream', 'Test meringue creams')
    recipe(client, 'Invented sponge', 'Test desserts')
    recipe(client, 'Invented loaf', 'Test loaves')
    recipe(client, 'Invented kisses', 'Test meringues')
    recipe(client, 'Invented frosting', 'Test frostings')
    link(client, 'Test frostings', 'Test desserts')
    link(client, 'Test meringue creams', 'Test frostings', 'Test meringues')
    return cream


def test_a_tag_finds_recipes_tagged_with_any_tag_below_it(client, library):
    frostings = tag_id(client, 'Test frostings')
    desserts = tag_id(client, 'Test desserts')
    meringues = tag_id(client, 'Test meringues')
    creams = tag_id(client, 'Test meringue creams')

    assert found(client, tag=[frostings]) == [('Invented frosting', ''), ('Invented meringue cream', '')]
    assert found(client, tag=[desserts]) == [
        ('Invented frosting', ''),
        ('Invented meringue cream', ''),
        ('Invented sponge', ''),
    ]
    assert found(client, tag=[meringues]) == [('Invented kisses', ''), ('Invented meringue cream', '')]
    assert found(client, tag=[creams]) == [('Invented meringue cream', '')]
    # Several tags: each must hold, each through its own descendants.
    assert found(client, tag=[desserts, meringues]) == [('Invented meringue cream', '')]


def test_excluding_a_tag_excludes_every_tag_below_it(client, library):
    frostings = tag_id(client, 'Test frostings')
    meringues = tag_id(client, 'Test meringues')

    assert found(client, exclude_tag=[frostings]) == [
        ('Invented kisses', ''),
        ('Invented loaf', ''),
        ('Invented sponge', ''),
    ]
    assert found(client, exclude_tag=[meringues]) == [
        ('Invented frosting', ''),
        ('Invented loaf', ''),
        ('Invented sponge', ''),
    ]


def test_variants_come_along_with_the_tags_they_inherit_or_change(client, library):
    creams = tag_id(client, 'Test meringue creams')
    frostings = tag_id(client, 'Test frostings')
    base = library['id']
    for name, operations in (
        ('Chocolate', []),
        ('Plain', [{'op': 'remove_tag', 'tag_id': creams}]),
    ):
        ok(client.post(f'/api/recipes/{base}/variants', json={'name': name, 'operations': operations}), 201)

    assert found(client, tag=[frostings]) == [
        ('Invented frosting', ''),
        ('Invented meringue cream', ''),
        ('Invented meringue cream', 'Chocolate'),
    ]


def test_a_new_link_counts_at_once_with_no_rebuild(client, library):
    desserts = tag_id(client, 'Test desserts')
    assert ('Invented kisses', '') not in found(client, tag=[desserts])

    link(client, 'Test meringues', 'Test desserts')

    assert ('Invented kisses', '') in found(client, tag=[desserts])
