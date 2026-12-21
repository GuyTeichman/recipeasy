"""Every variant of every recipe, for the Recipes page (#283): `GET /api/variants`.

Read from the resolved rows the search already keeps, so a variant is listed as the resolved recipe it is: its own
name, its times after its patch's overrides, its own photo or its base's. Every test drives a real app over a really
migrated database in a temp data dir and builds its state through the API. Invented recipes only.
"""

import pytest
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'data')) as test_client:
        yield test_client


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def jpeg(color='red') -> bytes:
    return encode(Image.new('RGB', (64, 48), color), 'JPEG')


def recipe(client, title, **fields):
    return ok(client.post('/api/recipes', json={'title': title, 'steps': [{'text': 'Churn.'}], **fields}), 201)


def variant(client, base, name, operations=()):
    return ok(
        client.post(f'/api/recipes/{base["id"]}/variants', json={'name': name, 'operations': list(operations)}), 201
    )


def test_with_no_variants_the_list_is_empty(client):
    recipe(client, 'Test vanilla ice cream')
    assert ok(client.get('/api/variants')) == []


def test_each_variant_is_listed_by_its_own_name_with_its_bases_title_and_its_resolved_times(client):
    vanilla = recipe(client, 'Test vanilla ice cream', work_time_s=1200, total_time_s=14400, complexity=3)
    shortbread = recipe(client, 'Test shortbread', work_time_s=900)
    pandan = variant(client, vanilla, 'pandan ice cream', [{'op': 'set_meta', 'work_time_s': 1800}])
    almond = variant(client, shortbread, 'Almond shortbread')

    listed = ok(client.get('/api/variants'))

    # By the name key of the variant's own name ("Almond" before "pandan", case folded), not by the base's title.
    assert [entry['id'] for entry in listed] == [almond['id'], pandan['id']]
    assert listed[1] == {
        'id': pandan['id'],
        'recipe_id': vanilla['id'],
        'name': 'pandan ice cream',
        'base_title': 'Test vanilla ice cream',
        'work_time_s': 1800,  # the patch's override, not the base's 1200
        'total_time_s': 14400,  # the base's, which the patch leaves alone
        'complexity': 3,
        'problem': None,
        'photo_url': None,
        'tags': [],
        'created_at': pandan['created_at'],
        'updated_at': pandan['updated_at'],
    }
    assert listed[0]['base_title'] == 'Test shortbread'
    assert listed[0]['work_time_s'] == 900


def test_a_variant_without_a_photo_shows_its_bases_and_one_with_its_own_shows_that(client):
    vanilla = recipe(client, 'Test vanilla ice cream')
    base_photo = ok(
        client.put(f'/api/recipes/{vanilla["id"]}/photo', files={'file': ('b.jpg', jpeg('blue'), 'image/jpeg')})
    )['photo_url']
    variant(client, vanilla, 'Pandan ice cream')
    coffee = variant(client, vanilla, 'Coffee ice cream')
    own = ok(
        client.put(
            f'/api/recipes/{vanilla["id"]}/variants/{coffee["id"]}/photo',
            files={'file': ('v.jpg', jpeg('green'), 'image/jpeg')},
        )
    )['photo_url']

    by_name = {entry['name']: entry for entry in ok(client.get('/api/variants'))}

    assert base_photo.startswith(f'/api/recipes/{vanilla["id"]}/photo?v=')
    assert by_name['Pandan ice cream']['photo_url'] == base_photo
    assert own.startswith(f'/api/recipes/{vanilla["id"]}/variants/{coffee["id"]}/photo?v=')
    assert by_name['Coffee ice cream']['photo_url'] == own


def test_renaming_a_base_or_a_variant_and_deleting_one_show_at_once(client):
    vanilla = recipe(client, 'Test vanilla ice cream')
    pandan = variant(client, vanilla, 'Pandan ice cream')
    coffee = variant(client, vanilla, 'Coffee ice cream')

    # The variants change nothing, so the base's PUT may leave its one step out.
    kept = ('description', 'yield_quantity', 'yield_unit', 'yield_label', 'work_time_s', 'total_time_s', 'complexity')
    kept += ('tin_size', 'servings_low', 'servings_high', 'measured_weight_g', 'source', 'notes', 'region')
    body = {key: vanilla[key] for key in (*kept, 'region_inferred')} | {'lines': [], 'steps': [], 'tags': []}
    ok(client.put(f'/api/recipes/{vanilla["id"]}', json=body | {'title': 'Test custard ice cream'}))
    ok(
        client.put(
            f'/api/recipes/{vanilla["id"]}/variants/{pandan["id"]}',
            json={'name': 'Green pandan ice cream', 'operations': []},
        )
    )
    ok(client.delete(f'/api/recipes/{vanilla["id"]}/variants/{coffee["id"]}'), 204)

    listed = ok(client.get('/api/variants'))
    assert [(entry['name'], entry['base_title']) for entry in listed] == [
        ('Green pandan ice cream', 'Test custard ice cream')
    ]


def test_each_variant_carries_its_tags_after_its_patch(client):
    # The shelves (#285) file a variant under its own tags: its base's, then its patch's add_tag and remove_tag.
    sponge = recipe(
        client, 'Test sponge', tags=[{'name': 'Cakes', 'kind': 'type'}, {'name': 'Invented summer', 'kind': 'occasion'}]
    )
    cakes, summer = (next(t for t in sponge['tags'] if t['name'] == name) for name in ('Cakes', 'Invented summer'))
    syrup = ok(client.post('/api/tags', json={'name': 'Simple syrups', 'kind': 'type'}))
    soaked = variant(
        client,
        sponge,
        'Soaked sponge',
        [{'op': 'add_tag', 'tag_id': syrup['id']}, {'op': 'remove_tag', 'tag_id': summer['id']}],
    )
    plain = variant(client, sponge, 'Plain sponge')

    by_name = {entry['name']: entry for entry in ok(client.get('/api/variants'))}

    # By name, as the recipe's tags are listed: Cakes, then Simple syrups; Invented summer is removed.
    assert by_name['Soaked sponge']['tags'] == [
        {'id': cakes['id'], 'name': 'Cakes', 'kind': 'type'},
        {'id': syrup['id'], 'name': 'Simple syrups', 'kind': 'type'},
    ]
    assert by_name['Plain sponge']['tags'] == [
        {'id': cakes['id'], 'name': 'Cakes', 'kind': 'type'},
        {'id': summer['id'], 'name': 'Invented summer', 'kind': 'occasion'},
    ]
    assert by_name['Soaked sponge']['updated_at'] == soaked['updated_at']
    assert by_name['Plain sponge']['created_at'] == plain['created_at']


def test_editing_a_variant_moves_its_updated_at_on(client):
    sponge = recipe(client, 'Test sponge')
    soaked = variant(client, sponge, 'Soaked sponge')
    edited = ok(
        client.put(
            f'/api/recipes/{sponge["id"]}/variants/{soaked["id"]}',
            json={'name': 'Syrup-soaked sponge', 'operations': []},
        )
    )
    (listed,) = ok(client.get('/api/variants'))
    assert listed['updated_at'] == edited['updated_at'] > soaked['updated_at']
    assert listed['created_at'] == soaked['created_at']
