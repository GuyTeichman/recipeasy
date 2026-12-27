"""Recipe offers worked out as an import is read for review: against every saved recipe and every other import in
review, not only those found beside it in one original. A batch of separate originals (a layer cake's assembly, its
cake, its filling) is the case: invented recipes only, a stand-in model, no network.
"""

import itertools
import socket

import pytest
from fastapi.testclient import TestClient
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes
from PIL import Image
from reading import AsBefore

from recipeasy.main import create_app

ASSEMBLY = CARD | {
    'title': 'Invented layer cake',
    'ingredient_groups': [
        {
            'label': 'Assembly',
            'lines': [
                '1 Recipe Chocolate Cake',
                '1 Recipe German Chocolate Filling/Icing',
                '1/2 Recipe Ganache',
                '1 jar raspberry jam',
            ],
        }
    ],
    'unsure': [],
}
CAKE = CARD | {'title': 'Chocolate cake', 'unsure': []}
FILLING = CARD | {'title': "German's Chocolate Filling/Icing", 'unsure': []}


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError('a test tried to use the real network')

    monkeypatch.setattr(socket, 'create_connection', refuse)
    monkeypatch.setattr(socket, 'getaddrinfo', refuse)


@pytest.fixture
def extractor():
    return FakeExtractor()


@pytest.fixture
def client(tmp_path, extractor):
    app = create_app(data_dir=tmp_path / 'data')
    app.state.readers = OnlyReader(extractor)
    # Each reading runs in the background now (#360): waited for, and answered as when it ran in its request.
    with TestClient(app) as test_client:
        yield AsBefore(test_client)


_shades = itertools.count()


def imported(client, extractor, found: dict) -> str:
    """A new import of its own original (a photo), read by the model as `found`; its id."""
    shade = next(_shades) % 256  # a photo of its own, so no two imports share an original
    photo = encode(Image.new('RGB', (64, 48), (shade, 128, 64)), 'PNG')
    response = client.post('/api/imports/file', files={'file': ('card.png', photo, 'image/png')})
    assert response.status_code == 201, response.text
    job_id = response.json()['id']
    extractor.replies = [ok(recipes(found))]
    assert client.post(f'/api/imports/{job_id}/extract?reader=anthropic').status_code == 200
    return job_id


def read(client, job_id: str) -> dict:
    response = client.get(f'/api/imports/{job_id}')
    assert response.status_code == 200, response.text
    return response.json()


def test_an_assembly_is_offered_recipes_drafted_from_other_originals(client, extractor):
    assembly = imported(client, extractor, ASSEMBLY)
    # Read when nothing else was there: no offers stored.
    assert all(line['recipe_offers'] == [] for line in read(client, assembly)['draft']['lines'])
    cake = imported(client, extractor, CAKE)
    filling = imported(client, extractor, FILLING)

    out = read(client, assembly)
    cake_line, filling_line, ganache_line, jam_line = out['draft']['lines']
    assert (cake_line['unit'], cake_line['name']) == ('Recipe', 'Chocolate Cake')
    assert cake_line['recipe_offers'] == [{'recipe_id': None, 'import_id': cake}]
    # "German" meets "German's": a possessive is folded for an offer.
    assert filling_line['recipe_offers'] == [{'recipe_id': None, 'import_id': filling}]
    assert ganache_line['recipe_offers'] == []  # no recipe or import by that name
    assert jam_line['recipe_offers'] == []
    # Offered, never linked (rule 7): no line names a sub-recipe or an ingredient for the cook.
    assert all(line['sub_recipe_id'] is None for line in out['draft']['lines'])
    assert cake_line['ingredient_id'] is None and filling_line['ingredient_id'] is None
    # Each offer's title, as the review shows it.
    assert sorted(out['offered_recipes'], key=lambda o: o['title']) == [
        {'recipe_id': None, 'import_id': cake, 'title': 'Chocolate cake'},
        {'recipe_id': None, 'import_id': filling, 'title': "German's Chocolate Filling/Icing"},
    ]
    # Worked out on reading: nothing was written to the assembly's stored draft.
    assert out['updated_at'] == read(client, assembly)['updated_at']


def test_an_offer_turns_from_an_import_into_its_recipe_once_saved(client, extractor):
    assembly = imported(client, extractor, ASSEMBLY)
    cake = imported(client, extractor, CAKE)
    assert read(client, assembly)['draft']['lines'][0]['recipe_offers'] == [{'recipe_id': None, 'import_id': cake}]

    saved = client.post(f'/api/imports/{cake}/save', json={'title': 'Chocolate cake'})
    assert saved.status_code == 201, saved.text
    recipe_id = saved.json()['id']

    out = read(client, assembly)
    assert out['draft']['lines'][0]['recipe_offers'] == [{'recipe_id': recipe_id, 'import_id': None}]
    assert out['draft']['lines'][0]['sub_recipe_id'] is None  # still only offered
    assert out['offered_recipes'] == [{'recipe_id': recipe_id, 'import_id': None, 'title': 'Chocolate cake'}]


def test_an_import_is_never_offered_itself(client, extractor):
    # A draft whose own line names its own title: the import is not offered to itself.
    ganache = imported(client, extractor, CARD | {
        'title': 'Ganache',
        'ingredient_groups': [{'label': None, 'lines': ['1/2 Recipe Ganache', '200 ml cream']}],
        'unsure': [],
    })  # fmt: skip
    out = read(client, ganache)
    assert out['draft']['lines'][0]['recipe_offers'] == []
    assert out['offered_recipes'] == []
    # Another import with that line is offered it.
    assembly = imported(client, extractor, ASSEMBLY)
    assert read(client, assembly)['draft']['lines'][2]['recipe_offers'] == [{'recipe_id': None, 'import_id': ganache}]


def test_at_most_five_offers_exact_matches_first(client, extractor):
    # Sorted by title, the loose ones ("A ganache") come before the exact ones; exact still come first.
    loose = [client.post('/api/recipes', json={'title': 'A ganache'}).json()['id'] for _ in range(4)]
    exact = [client.post('/api/recipes', json={'title': 'Ganache'}).json()['id'] for _ in range(2)]
    draft_ganache = imported(client, extractor, CARD | {'title': 'Ganache', 'unsure': []})
    assembly = imported(client, extractor, ASSEMBLY)

    offers = read(client, assembly)['draft']['lines'][2]['recipe_offers']
    assert len(offers) == 5
    # Saved recipes of one title come in id order; exact first (saved, then the draft), then two of the loose.
    assert offers[:3] == [
        *({'recipe_id': i, 'import_id': None} for i in sorted(exact)),
        {'recipe_id': None, 'import_id': draft_ganache},
    ]
    assert offers[3:] == [{'recipe_id': i, 'import_id': None} for i in sorted(loose)[:2]]


def test_a_discarded_import_is_no_longer_offered(client, extractor):
    assembly = imported(client, extractor, ASSEMBLY)
    cake = imported(client, extractor, CAKE)
    assert client.delete(f'/api/imports/{cake}').status_code == 204
    out = read(client, assembly)
    assert out['draft']['lines'][0]['recipe_offers'] == []
    assert out['offered_recipes'] == []


def test_an_import_with_no_title_is_not_offered(client, extractor):
    assembly = imported(client, extractor, ASSEMBLY)
    untitled = imported(client, extractor, CAKE)
    draft = read(client, untitled)['draft'] | {'title': None}
    assert client.put(f'/api/imports/{untitled}/draft', json=draft).status_code == 200
    assert read(client, assembly)['draft']['lines'][0]['recipe_offers'] == []


def test_a_linked_line_keeps_no_stale_offer(client, extractor):
    # A draft put back with a line linked and an offer left on it from an import since discarded: read as it is
    # now, the linked line is offered nothing, and the read never fails on the offer it cannot title.
    assembly = imported(client, extractor, ASSEMBLY)
    cake = imported(client, extractor, CAKE)
    recipe = client.post('/api/recipes', json={'title': 'Sponge'}).json()['id']
    draft = read(client, assembly)['draft']
    draft['lines'][0] |= {'sub_recipe_id': recipe, 'recipe_offers': [{'recipe_id': None, 'import_id': cake}]}
    assert client.put(f'/api/imports/{assembly}/draft', json=draft).status_code == 200
    assert client.delete(f'/api/imports/{cake}').status_code == 204

    out = read(client, assembly)
    assert out['draft']['lines'][0]['sub_recipe_id'] == recipe
    assert out['draft']['lines'][0]['recipe_offers'] == []
    assert out['offered_recipes'] == []
