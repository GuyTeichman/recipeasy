"""Every write that can change a resolved recipe leaves search fresh (#366).

Search reads a stored copy of every resolved recipe. Each test here makes one kind of write the way the app does it
(through the API, or the command that makes it) and then checks two things: what search, or the recipe's view, says
now, worked out by hand; and that the stored copy is exactly what a full rebuild would make (`assert_fresh`). The
last test makes a long run of mixed writes and checks the copy after each. Every recipe here is invented.
"""

import json
import sqlite3
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from flows import FLOUR, edit_line, form_line, get, ingredient, ok, post, put, replace_body, review_body, search
from resolved_freshness import assert_fresh

from recipeasy import db, seed
from recipeasy.main import create_app
from recipeasy.services import curated_seed


@pytest.fixture
def conn(data_dir, client) -> Iterator[sqlite3.Connection]:
    """A second connection to the app's database, as another request would have."""
    connection = db.connect(data_dir / db.DATABASE_FILENAME)
    yield connection
    connection.close()


def found(client, q):
    """Search hits as (title, variant name) pairs, in name order: these tests are about what is found, not rank."""
    return sorted(search(client, q), key=lambda hit: (hit[0], hit[1] or ''))


def recipe(client, title, lines=(), **fields):
    return post(client, '/api/recipes', {'title': title, 'lines': list(lines), **fields})


def grams(ingredient_id, amount):
    return {'ingredient_id': ingredient_id, 'quantity_text': f'{amount} g', 'unit': 'g'}


def batches(sub_recipe_id, count=1, variant_id=None):
    return {
        'sub_recipe_id': sub_recipe_id,
        'sub_recipe_variant_id': variant_id,
        'quantity_text': str(count),
        'unit': 'x',
    }


@pytest.fixture
def cake(client):
    """Invented: a sponge (flour, quince paste) and a cake of 2 sponges and some walnut oil; nobody else uses them."""
    quince = ingredient(client, 'Test quince paste')
    oil = ingredient(client, 'Test walnut oil')
    sponge = recipe(client, 'Invented sponge', [grams(FLOUR, 200), grams(quince['id'], 50)])
    layered = recipe(client, 'Invented layered cake', [batches(sponge['id'], 2), grams(oil['id'], 10)])
    return {'sponge': sponge, 'cake': layered, 'quince': quince, 'oil': oil}


def test_creating_editing_and_deleting_a_recipe(client, conn):
    created = recipe(client, 'Invented barley loaf', [grams(FLOUR, 300)])
    assert found(client, 'barley') == [('Invented barley loaf', None)]
    assert_fresh(conn)
    put(client, f'/api/recipes/{created["id"]}', replace_body(created, title='Invented rye loaf'))
    assert (found(client, 'barley'), found(client, 'rye')) == ([], [('Invented rye loaf', None)])
    assert_fresh(conn)
    ok(client.delete(f'/api/recipes/{created["id"]}'), 204)
    assert found(client, 'rye') == []
    assert_fresh(conn)


def test_a_sub_recipe_edit_reaches_the_recipe_using_it(client, conn, cake):
    put(client, f'/api/recipes/{cake["sponge"]["id"]}', replace_body(cake['sponge'], title='Invented genoise'))
    # The cake's ingredients column holds its sub-recipes' titles: found by the new one, not the old.
    assert found(client, 'genoise') == [('Invented genoise', None), ('Invented layered cake', None)]
    assert found(client, 'sponge') == []
    assert_fresh(conn)


def test_a_recipe_region_set_on_its_own(client, conn, cake):
    put(client, f'/api/recipes/{cake["sponge"]["id"]}/region', {'region': 'eu'})
    assert_fresh(conn)


def test_variants_created_renamed_and_deleted(client, conn, cake):
    sponge = cake['sponge']
    flour_line = sponge['lines'][0]['id']
    path = f'/api/recipes/{sponge["id"]}/variants'
    variant = post(client, path, {'name': 'Invented chestnut sponge', 'operations': []})
    assert found(client, 'chestnut') == [('Invented sponge', 'Invented chestnut sponge')]
    assert_fresh(conn)
    body = {'name': 'Invented hazel sponge', 'operations': [{'op': 'rescale_line', 'line_id': flour_line, 'factor': 2}]}
    put(client, f'{path}/{variant["id"]}', body)
    assert (found(client, 'chestnut'), found(client, 'hazel')) == ([], [('Invented sponge', 'Invented hazel sponge')])
    assert_fresh(conn)
    # The cake chooses the variant for its sponge, and is then found by its name (#447) as it is renamed.
    cake_now = get(client, f'/api/recipes/{cake["cake"]["id"]}')
    put(
        client,
        f'/api/recipes/{cake["cake"]["id"]}',
        edit_line(cake_now, cake_now['lines'][0]['id'], sub_recipe_variant_id=variant['id']),
    )
    put(client, f'{path}/{variant["id"]}', body | {'name': 'Invented pecan sponge'})
    assert found(client, 'pecan') == [('Invented layered cake', None), ('Invented sponge', 'Invented pecan sponge')]
    assert_fresh(conn)
    cake_now = get(client, f'/api/recipes/{cake["cake"]["id"]}')
    put(
        client,
        f'/api/recipes/{cake["cake"]["id"]}',
        edit_line(cake_now, cake_now['lines'][0]['id'], sub_recipe_variant_id=None),
    )
    ok(client.delete(f'{path}/{variant["id"]}'), 204)
    assert found(client, 'pecan') == []
    assert_fresh(conn)


def test_a_variant_switching_a_sub_recipe_to_another_recipe_variant(client, conn, cake):
    # A variant of the cake switches its sponge to the sponge's variant: renaming that variant reaches the cake's.
    sponge_variant = post(client, f'/api/recipes/{cake["sponge"]["id"]}/variants', {'name': 'Invented cocoa sponge'})
    sub_line = cake['cake']['lines'][0]['id']
    switch = {'op': 'switch_sub_variant', 'line_id': sub_line, 'variant_id': sponge_variant['id']}
    post(client, f'/api/recipes/{cake["cake"]["id"]}/variants', {'name': 'Invented dark cake', 'operations': [switch]})
    put(
        client,
        f'/api/recipes/{cake["sponge"]["id"]}/variants/{sponge_variant["id"]}',
        {'name': 'Invented mocha sponge', 'operations': []},
    )
    assert found(client, 'mocha') == [
        ('Invented layered cake', 'Invented dark cake'),
        ('Invented sponge', 'Invented mocha sponge'),
    ]
    assert_fresh(conn)


def test_ingredient_edits_reach_every_recipe_using_them(client, conn, cake):
    quince = cake['quince']
    body = {key: value for key, value in get(client, f'/api/ingredients/{quince["id"]}').items() if key != 'id'}
    put(client, f'/api/ingredients/{quince["id"]}', body | {'aliases': ['membrillo']})
    # The sponge has the paste; the cake has it through the sponge.
    assert found(client, 'membrillo') == [('Invented layered cake', None), ('Invented sponge', None)]
    assert_fresh(conn)
    unused = ingredient(client, 'Test medlar')
    assert_fresh(conn)
    ok(client.delete(f'/api/ingredients/{unused["id"]}'), 204)
    assert_fresh(conn)


def test_ingredient_categories(client, conn, cake):
    category = post(client, '/api/ingredient-categories', {'name': 'Invented pastes', 'parent_id': None})
    put(client, f'/api/ingredient-categories/{category["id"]}', {'name': 'Invented fruit pastes', 'parent_id': None})
    ok(client.delete(f'/api/ingredient-categories/{category["id"]}'), 204)
    assert_fresh(conn)


def test_tags_added_renamed_merged_and_deleted(client, conn, cake):
    sponge = put(
        client,
        f'/api/recipes/{cake["sponge"]["id"]}',
        replace_body(cake['sponge'], tags=[{'name': 'Invented teatime', 'kind': 'occasion'}]),
    )
    assert found(client, 'teatime') == [('Invented sponge', None)]
    assert_fresh(conn)
    tag = sponge['tags'][0]
    put(client, f'/api/tags/{tag["id"]}', {'name': 'Invented elevenses', 'kind': 'occasion'})
    assert (found(client, 'teatime'), found(client, 'elevenses')) == ([], [('Invented sponge', None)])
    assert_fresh(conn)
    kept = post(client, '/api/tags', {'name': 'Invented brunch', 'kind': 'occasion'}, status=200)
    assert_fresh(conn)
    post(client, f'/api/tags/{tag["id"]}/merge', {'into': kept['id']}, status=200)
    assert found(client, 'brunch') == [('Invented sponge', None)]
    assert_fresh(conn)
    ok(client.delete(f'/api/tags/{kept["id"]}'), 204)
    assert found(client, 'brunch') == []
    assert_fresh(conn)


def test_type_tags_accepted_from_suggestions(client, conn, cake):
    tag = post(client, '/api/tags', {'name': 'Invented gateau', 'kind': 'type'}, status=200)
    sponge = get(client, f'/api/recipes/{cake["sponge"]["id"]}')
    accepted = {'recipe_id': sponge['id'], 'revision': sponge['revision'], 'tag_ids': [tag['id']]}
    post(client, '/api/tag-suggestions/accept', {'recipes': [accepted]}, status=200)
    assert found(client, 'gateau') == [('Invented sponge', None)]
    assert_fresh(conn)


def test_the_kitniyot_setting(client, conn):
    flags = dict.fromkeys(('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'dairy', 'egg', 'not_kosher'), False)
    rice = ingredient(client, 'Test pudding rice', flags=flags | {'chametz': False, 'kitniyot': True})
    pudding = recipe(client, 'Invented rice pudding', [grams(rice['id'], 100)])
    view = f'/api/recipes/{pudding["id"]}/view'

    def passover():
        return next(t['value'] for t in get(client, view)['derived_tags']['tags'] if t['key'] == 'kosher_for_passover')

    # On by default (the Ashkenazi custom): kitniyot bars it. Off (the Sephardi custom), the rice is no bar.
    assert passover() == 'no'
    put(client, '/api/settings/kitniyot', {'on': False})
    assert passover() == 'yes'
    assert_fresh(conn)


def test_settings_no_resolved_row_reads(client, conn, cake):
    put(client, '/api/settings/kitchen-region', {'region': 'us'})
    assert_fresh(conn)


def test_a_recipe_saved_from_a_typed_import(client, conn):
    job = post(client, '/api/imports/text', {'text': 'Invented oat bake\n\nIngredients\n200 g flour\n\nMethod\nBake.'})
    [line] = job['draft']['lines']
    post(client, f'/api/imports/{job["id"]}/save', review_body(job['draft'], [form_line(line, ingredient_id=FLOUR)]))
    assert found(client, 'oat') == [('Invented oat bake', None)]
    assert_fresh(conn)


def test_a_library_restored_from_an_export(client, conn, cake, tmp_path):
    post(client, f'/api/recipes/{cake["sponge"]["id"]}/variants', {'name': 'Invented citrus sponge'})
    exported = client.get('/api/export').content
    with TestClient(create_app(data_dir=tmp_path / 'other')) as other:
        response = other.post('/api/export/import', files={'file': ('export.zip', exported, 'application/zip')})
        assert response.status_code == 201, response.text
        assert found(other, 'sponge') == [
            ('Invented layered cake', None),
            ('Invented sponge', None),
            ('Invented sponge', 'Invented citrus sponge'),
        ]
        restored = db.connect(tmp_path / 'other' / db.DATABASE_FILENAME)
        try:
            assert_fresh(restored)
        finally:
            restored.close()


def test_flags_filled_from_the_curated_catalogue(client, conn, cake):
    # The cook clears every flag of the flour; `recipeasy-ingredients fill-flags` fills them back from the catalogue.
    stored = get(client, f'/api/ingredients/{FLOUR}')
    put(client, f'/api/ingredients/{FLOUR}', {k: v for k, v in stored.items() if k != 'id'} | {'flags': {}})
    view = f'/api/recipes/{cake["sponge"]["id"]}/view'

    def gluten_free():
        return next(t['value'] for t in get(client, view)['derived_tags']['tags'] if t['key'] == 'gluten_free')

    assert gluten_free() == 'unknown'
    curated_seed.apply_fills(conn, curated_seed.plan_fills(conn).fills)
    # All-purpose flour has gluten whatever the brand: the sponge is not gluten free.
    assert gluten_free() == 'no'
    assert_fresh(conn)


def test_a_seeded_sample_library(tmp_path):
    seed.seed(tmp_path / 'seeded')
    seeded = db.connect(tmp_path / 'seeded' / db.DATABASE_FILENAME)
    try:
        titles = {row[0] for row in seeded.execute('SELECT title FROM resolved_recipe WHERE variant_id IS NULL')}
        assert titles == {spec['title'] for spec in seed.RECIPES}
        assert_fresh(seeded)
    finally:
        seeded.close()


def test_a_long_run_of_mixed_writes_keeps_the_copy_fresh_at_every_step(client, conn, cake, tmp_path):
    """Writes of every kind one after another, the stored copy compared with a full rebuild after each."""
    sponge, layered, quince = cake['sponge'], cake['cake'], cake['quince']
    steps = []

    def step(name, action):
        result = action()
        steps.append(name)
        assert_fresh(conn)
        return result

    glaze = step('recipe created', lambda: recipe(client, 'Invented glaze', [grams(quince['id'], 30)]))
    showpiece = step(
        'recipe using a recipe that uses another',
        lambda: recipe(client, 'Invented showpiece', [batches(layered['id']), batches(glaze['id'])]),
    )
    variant = step(
        'variant of the deepest recipe',
        lambda: post(
            client,
            f'/api/recipes/{sponge["id"]}/variants',
            {
                'name': 'Invented lemon sponge',
                'operations': [{'op': 'rescale_line', 'line_id': sponge['lines'][1]['id'], 'factor': 3}],
            },
        ),
    )
    step(
        'deepest recipe edited',
        lambda: put(
            client,
            f'/api/recipes/{sponge["id"]}',
            edit_line(get(client, f'/api/recipes/{sponge["id"]}'), sponge['lines'][0]['id'], quantity_text='250 g'),
        ),
    )
    step(
        'middle recipe chooses the variant',
        lambda: put(
            client,
            f'/api/recipes/{layered["id"]}',
            edit_line(
                get(client, f'/api/recipes/{layered["id"]}'),
                layered['lines'][0]['id'],
                sub_recipe_variant_id=variant['id'],
            ),
        ),
    )
    step(
        'chosen variant renamed',
        lambda: put(
            client,
            f'/api/recipes/{sponge["id"]}/variants/{variant["id"]}',
            {'name': 'Invented lime sponge', 'operations': []},
        ),
    )
    top_variant = step(
        'variant of the top recipe adds a sub-recipe',
        lambda: post(
            client,
            f'/api/recipes/{showpiece["id"]}/variants',
            {
                'name': 'Invented double glazed',
                'operations': [
                    {
                        'op': 'add_line',
                        'after_line_id': None,
                        'line': {
                            'id': '7d3c8c55-9a51-4b6e-9a43-0f1b2c3d4e5f',
                            'sub_recipe_id': glaze['id'],
                            'quantity_text': '2',
                            'unit': 'x',
                        },
                    }
                ],
            },
        ),
    )
    step(
        'the sub-recipe it adds edited',
        lambda: put(
            client,
            f'/api/recipes/{glaze["id"]}',
            replace_body(get(client, f'/api/recipes/{glaze["id"]}'), title='Invented mirror glaze'),
        ),
    )
    step(
        'an ingredient renamed',
        lambda: put(
            client,
            f'/api/ingredients/{quince["id"]}',
            {k: v for k, v in get(client, f'/api/ingredients/{quince["id"]}').items() if k != 'id'}
            | {'name': 'Test quince cheese', 'aliases': ['membrillo']},
        ),
    )
    tagged = step(
        'a tag added by a save',
        lambda: put(
            client,
            f'/api/recipes/{glaze["id"]}',
            replace_body(
                get(client, f'/api/recipes/{glaze["id"]}'), tags=[{'name': 'Invented shiny', 'kind': 'other'}]
            ),
        ),
    )
    step(
        'the tag renamed',
        lambda: put(client, f'/api/tags/{tagged["tags"][0]["id"]}', {'name': 'Invented glossy', 'kind': 'other'}),
    )
    step('kitniyot off', lambda: put(client, '/api/settings/kitniyot', {'on': False}))
    step(
        'top variant deleted',
        lambda: ok(client.delete(f'/api/recipes/{showpiece["id"]}/variants/{top_variant["id"]}'), 204),
    )
    step('top recipe deleted', lambda: ok(client.delete(f'/api/recipes/{showpiece["id"]}'), 204))
    step('flags filled from the catalogue', lambda: curated_seed.apply_fills(conn, curated_seed.plan_fills(conn).fills))
    assert found(client, 'membrillo') == [
        ('Invented layered cake', None),
        ('Invented mirror glaze', None),
        ('Invented sponge', None),
        ('Invented sponge', 'Invented lime sponge'),
    ]
    exported = client.get('/api/export').content
    with TestClient(create_app(data_dir=tmp_path / 'restored')) as other:
        response = other.post('/api/export/import', files={'file': ('export.zip', exported, 'application/zip')})
        assert response.status_code == 201, response.text
        restored = db.connect(tmp_path / 'restored' / db.DATABASE_FILENAME)
        try:
            assert_fresh(restored)
            assert found(other, 'lime') == [
                ('Invented layered cake', None),
                ('Invented sponge', 'Invented lime sponge'),
            ]
        finally:
            restored.close()
    assert len(steps) == 15, json.dumps(steps)
