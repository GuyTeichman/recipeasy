"""The starter taxonomy reaching search (#272, #497): golden paths through the real app.

On a fresh install, a cook tags a recipe with the starter tag "Swiss meringue buttercream", as the recipe form sends a
tag (by name and kind), and searches the way the search page filters. By the starter tree (Frostings › Buttercreams ›
Meringue buttercreams › Swiss meringue buttercream, Meringue buttercreams also under Meringues), Frostings and
Meringues both find it, and excluding Buttercreams drops it.

Then a cook restores an export from before the second batch (#497) and goes on cooking: the batch is there, beside
their own tags, and their recipes keep the tags they had.
"""

import io
import json
import zipfile

from fastapi.testclient import TestClient
from flows import get, post

from recipeasy.main import create_app
from recipeasy.starter_tags import BATCHES, STARTER_TAGS

STARTER = {tag.name: tag.id for tag in STARTER_TAGS}


def titles(client, **params):
    return sorted(hit['title'] for hit in get(client, '/api/search', **params))


def test_a_recipe_tagged_swiss_meringue_buttercream_is_a_frosting_and_a_meringue_not_without_buttercreams(client):
    smbc = post(
        client,
        '/api/recipes',
        {'title': 'Invented vanilla SMBC', 'tags': [{'name': 'swiss meringue buttercream', 'kind': 'type'}]},
    )
    # The form's tag found the starter tag by name key, not a new one.
    assert [tag['id'] for tag in smbc['tags']] == [STARTER['Swiss meringue buttercream']]
    post(client, '/api/recipes', {'title': 'Invented pavlova', 'tags': [{'name': 'Pavlova', 'kind': 'type'}]})
    post(client, '/api/recipes', {'title': 'Invented scones', 'tags': []})

    assert titles(client, tag=[STARTER['Frostings']]) == ['Invented vanilla SMBC']
    assert titles(client, tag=[STARTER['Meringues']]) == ['Invented pavlova', 'Invented vanilla SMBC']
    assert titles(client, exclude_tag=[STARTER['Buttercreams']]) == ['Invented pavlova', 'Invented scones']


def test_an_export_from_before_the_second_batch_restores_with_it_and_recipes_keep_their_tags(tmp_path):
    second = BATCHES[1]
    with TestClient(create_app(data_dir=tmp_path / 'source')) as source:
        # The cook's own "soups", made the way the form makes a tag, and a soup tagged with it. (This install has the
        # batch already; with its Soups gone, the form's tag is a new one, as it was before the batch.)
        assert source.delete(f'/api/tags/{STARTER["Soups"]}').status_code == 204
        soup = {'title': 'Invented leek soup', 'tags': [{'name': 'soups', 'kind': 'type'}]}
        soup = post(source, '/api/recipes', soup)
        post(source, '/api/recipes', {'title': 'Invented madeleines', 'tags': [{'name': 'Cakes', 'kind': 'type'}]})
        [theirs] = soup['tags']
        files = unzip(source.get('/api/export').content)
    # What the version before the batch exported: none of its tags, and Custards & pastry creams under Fillings only.
    doc = json.loads(files['recipeasy.json'])
    doc['schema_version'] = second.migration - 1
    ours = {tag.id for tag in second.tags}
    doc['tags'] = [
        tag | {'parents': [p for p in tag.get('parents', []) if p not in ours]}
        for tag in doc['tags']
        if tag['id'] not in ours
    ]
    files['recipeasy.json'] = json.dumps(doc).encode()

    with TestClient(create_app(data_dir=tmp_path / 'target')) as target:
        restored = target.post('/api/export/import', files={'file': ('export.zip', rezip(files), 'application/zip')})
        assert restored.status_code == 201, restored.text

        # The soup keeps the cook's tag; the starter Soups is skipped for it, and nothing is retagged.
        assert [tag['id'] for tag in get(target, f'/api/recipes/{soup["id"]}')['tags']] == [theirs['id']]
        names = {tag['name']: tag for tag in get(target, '/api/tags')}
        assert names['soups']['id'] == theirs['id']
        assert STARTER['Soups'] not in {tag['id'] for tag in names.values()}
        assert len(names) == len(STARTER_TAGS)  # every starter tag but Soups, and the cook's soups
        # The batch is linked into the first's tree: canelés tagged Small cakes are cakes, a flan is a pudding.
        post(target, '/api/recipes', {'title': 'Invented canelés', 'tags': [{'name': 'small cakes', 'kind': 'type'}]})
        flan = {'title': 'Invented flan', 'tags': [{'name': 'Custards & pastry creams', 'kind': 'type'}]}
        post(target, '/api/recipes', flan)
        assert titles(target, tag=[STARTER['Cakes']]) == ['Invented canelés', 'Invented madeleines']
        assert titles(target, tag=[STARTER['Puddings & spoon desserts']]) == ['Invented flan']
        assert titles(target, tag=[STARTER['Fillings']]) == ['Invented flan']


def unzip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def rezip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return buffer.getvalue()
