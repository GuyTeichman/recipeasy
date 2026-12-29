"""Create base → add a variant with its own notes, description and tin size → read, search, export, import (#287).

Patch format v2 lets a variant's `set_meta` replace its base's description, notes and tin size (ADR-0007). This follows
those texts into every place a cook reads them: the variant's view, its resolved recipe, search, a later base edit, and
an export imported into a fresh library, whose stored patch is checked against the literal JSON. A variant using no v2
field is stored as format version 1, so a Recipeasy from before v2 can still read it (Q1). Every recipe is invented.
"""

import io
import json
import sqlite3
import zipfile

import pytest
from fastapi.testclient import TestClient
from flows import get, ingredient, ok, post, put, replace_body, search

from recipeasy import db
from recipeasy.domain import patch
from recipeasy.main import create_app

CUPCAKE_META = {
    'op': 'set_meta',
    'description': None,
    'tin_size': 'muffin tin',
    'notes': 'Bake 18 minutes; cool on a wire rack.',
}
"""The cupcakes' own details: no description, their own tin, and notes with a word ("rack") the base never uses."""

BASE_WAS = {
    'description': 'A light sponge for layering.',
    'tin_size': '20 cm round',
    'notes': 'Cool in the tin for 10 minutes.',
}
"""What the base said of each detail the cupcakes set for themselves, when they did, as the server recorded it."""

CUPCAKES_STORED = CUPCAKE_META | {'base_was': BASE_WAS}
"""The cupcakes' set_meta as stored and read back: the server added `base_was`; the client never sends it."""


@pytest.fixture
def sponge(client):
    """Invented vanilla sponge baked as two 20 cm layers, its "Cupcakes" variant, and a v1-only "Quick" variant."""
    butter = ingredient(client, 'Test unsalted butter')
    flour = ingredient(client, 'Test cake flour')
    base = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented vanilla sponge',
            'description': 'A light sponge for layering.',
            'yield_quantity': 2,
            'yield_unit': 'layers',
            'tin_size': '20 cm round',
            'notes': 'Cool in the tin for 10 minutes.',
            'lines': [
                {'ingredient_id': butter['id'], 'quantity_text': '200 g', 'unit': 'g'},
                {'ingredient_id': flour['id'], 'quantity_text': '200 g', 'unit': 'g'},
            ],
            'steps': [{'text': 'Cream, fold and bake 25 minutes.', 'input_lines': [0, 1]}],
        },
    )
    variants = f'/api/recipes/{base["id"]}/variants'
    cupcakes = post(client, variants, {'name': 'Cupcakes', 'operations': [CUPCAKE_META]})
    quick = post(client, variants, {'name': 'Quick', 'operations': [{'op': 'set_meta', 'work_time_s': 600}]})
    return {'base': base, 'cupcakes': cupcakes, 'quick': quick, 'variants': variants}


def stored(data_dir, variant_id):
    """The variant's row as stored: its patch format version and its operations."""
    conn = sqlite3.connect(data_dir / db.DATABASE_FILENAME)
    try:
        row = conn.execute('SELECT format_version, operations FROM variant WHERE id = ?', (variant_id,)).fetchone()
    finally:
        conn.close()
    return row[0], json.loads(row[1])


def export_of(client) -> bytes:
    response = client.get('/api/export')
    assert response.status_code == 200, response.text
    return response.content


def details(view):
    return (view['description'], view['tin_size'], view['notes'])


def check_the_variant_reads_its_own_details(client, sponge):
    """The cupcakes show their own texts everywhere; the base keeps its own."""
    cupcakes = f'{sponge["variants"]}/{sponge["cupcakes"]["id"]}'
    assert get(client, cupcakes)['operations'] == [CUPCAKES_STORED]
    # Its description cleared, its tin and notes its own; the yield is still the base's (v2's yields come in PR 2).
    view = get(client, f'{cupcakes}/view')
    assert details(view) == (None, 'muffin tin', 'Bake 18 minutes; cool on a wire rack.')
    assert view['yield_text'] == '2 layers'
    resolved = get(client, f'{cupcakes}/resolved')
    assert details(resolved) == (None, 'muffin tin', 'Bake 18 minutes; cool on a wire rack.')
    base_view = get(client, f'/api/recipes/{sponge["base"]["id"]}/view')
    assert details(base_view) == ('A light sponge for layering.', '20 cm round', 'Cool in the tin for 10 minutes.')
    # A word only in the variant's notes finds the variant alone; one only in the base's notes, the base and Quick.
    assert search(client, 'rack') == [('Invented vanilla sponge', 'Cupcakes')]
    assert sorted(search(client, 'layering'), key=lambda hit: hit[1] or '') == [
        ('Invented vanilla sponge', None),
        ('Invented vanilla sponge', 'Quick'),
    ]


def test_a_variants_own_details_are_read_searched_exported_and_imported(client, data_dir, sponge, tmp_path):
    # Q1: Cupcakes uses v2 fields and is stored as v2; Quick uses none and stays v1.
    assert stored(data_dir, sponge['cupcakes']['id']) == (2, [CUPCAKES_STORED])
    assert stored(data_dir, sponge['quick']['id']) == (1, [{'op': 'set_meta', 'work_time_s': 600}])
    check_the_variant_reads_its_own_details(client, sponge)

    # The base's notes change: the cupcakes keep their own (a copy, by the cook's choice); Quick follows the base.
    base_path = f'/api/recipes/{sponge["base"]["id"]}'
    put(client, base_path, replace_body(get(client, base_path), notes='Cool in the tin for 15 minutes.'))
    cupcakes = f'{sponge["variants"]}/{sponge["cupcakes"]["id"]}'
    assert get(client, f'{cupcakes}/view')['notes'] == 'Bake 18 minutes; cool on a wire rack.'
    assert get(client, f'{sponge["variants"]}/{sponge["quick"]["id"]}/view')['notes'] == (
        'Cool in the tin for 15 minutes.'
    )
    put(client, base_path, replace_body(get(client, base_path), notes='Cool in the tin for 10 minutes.'))

    # The export carries each patch in the version it was stored in, operations exactly as stored.
    exported = export_of(client)
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        document = json.loads(archive.read('recipeasy.json'))
    assert sorted((v['name'], v['format_version'], v['operations']) for v in document['variants']) == [
        ('Cupcakes', 2, [CUPCAKES_STORED]),
        ('Quick', 1, [{'op': 'set_meta', 'work_time_s': 600}]),
    ]

    # Imported into a fresh library, everything reads as before.
    fresh_dir = tmp_path / 'fresh'
    with TestClient(create_app(data_dir=fresh_dir)) as fresh:
        ok(fresh.post('/api/export/import', files={'file': ('export.zip', exported, 'application/zip')}), 201)
        assert stored(fresh_dir, sponge['cupcakes']['id']) == (2, [CUPCAKES_STORED])
        assert stored(fresh_dir, sponge['quick']['id']) == (1, [{'op': 'set_meta', 'work_time_s': 600}])
        check_the_variant_reads_its_own_details(fresh, sponge)

        # Taking the variant's own details out of its patch stores it as v1 again.
        put(fresh, cupcakes, {'name': 'Cupcakes', 'operations': [{'op': 'set_meta', 'complexity': 2}]})
        assert stored(fresh_dir, sponge['cupcakes']['id']) == (1, [{'op': 'set_meta', 'complexity': 2}])
        assert details(get(fresh, f'{cupcakes}/view')) == (
            'A light sponge for layering.',
            '20 cm round',
            'Cool in the tin for 10 minutes.',
        )
        assert search(fresh, 'rack') == []


def test_a_variants_own_text_past_its_cap_is_refused_naming_the_operation(client, sponge):
    # The caps are the recipe's (#365): the notes 10,000 characters. Nothing is stored.
    cupcakes = f'{sponge["variants"]}/{sponge["cupcakes"]["id"]}'
    body = {'name': 'Cupcakes', 'operations': [CUPCAKE_META | {'notes': 'n' * 10_001}]}
    detail = put(client, cupcakes, body, status=422)['detail']
    assert [(error['loc'], error['msg']) for error in detail] == [
        (['body', 'operations', 0, 'notes'], 'at most 10,000 characters for the notes, and this is 10,001: shorten it')
    ]
    assert get(client, cupcakes)['operations'] == [CUPCAKES_STORED]


def test_a_v1_patch_carrying_a_v2_field_imports_as_unreadable_and_is_kept(client, data_dir, sponge, tmp_path):
    # An export claiming v1 for a patch with notes is damaged: it is kept as stored, its variant needs review.
    exported = export_of(client)
    changed = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(exported)) as old, zipfile.ZipFile(changed, 'w') as new:
        for name in old.namelist():
            data = old.read(name)
            if name == 'recipeasy.json':
                document = json.loads(data)
                cupcakes = next(v for v in document['variants'] if v['name'] == 'Cupcakes')
                cupcakes['format_version'] = 1
                data = json.dumps(document).encode()
            new.writestr(name, data)
    fresh_dir = tmp_path / 'fresh'
    with TestClient(create_app(data_dir=fresh_dir)) as fresh:
        ok(fresh.post('/api/export/import', files={'file': ('export.zip', changed.getvalue(), 'application/zip')}), 201)
        assert stored(fresh_dir, sponge['cupcakes']['id']) == (1, [CUPCAKES_STORED])
        listed = {v['name']: v for v in get(fresh, sponge['variants'])}
        assert listed['Cupcakes']['status'] == 'unreadable'
        assert listed['Cupcakes']['unreadable_reason'] == (
            "variant 'Cupcakes' cannot be read: a format version 1 set_meta has no description"
        )
        assert listed['Quick']['status'] == 'ok'


def test_an_export_with_a_v2_patch_imported_by_a_recipeasy_that_reads_only_v1_keeps_it(
    client, sponge, tmp_path_factory, monkeypatch
):
    # Q1's point: the Quick variant (v1) stays readable by an older Recipeasy; Cupcakes (v2) is kept as stored and
    # listed as unreadable, never dropped or rewritten. The older reader is this one with its versions capped at 1.
    exported = export_of(client)
    reads_up_to_2 = patch.upgrade

    def reads_only_v1(operations, from_version, **options):
        return reads_up_to_2(operations, from_version, **(options | {'to_version': 1}))

    with monkeypatch.context() as older_reader:  # undone before the flows' own checks run
        older_reader.setattr(patch, 'upgrade', reads_only_v1)
        # Outside tmp_path: its rows are fresh by the older reader's rules, which the flows' rebuild check cannot know.
        older_dir = tmp_path_factory.mktemp('older')
        with TestClient(create_app(data_dir=older_dir)) as older:
            ok(older.post('/api/export/import', files={'file': ('export.zip', exported, 'application/zip')}), 201)
            assert stored(older_dir, sponge['cupcakes']['id']) == (2, [CUPCAKES_STORED])
            assert stored(older_dir, sponge['quick']['id']) == (1, [{'op': 'set_meta', 'work_time_s': 600}])
            listed = {v['name']: v for v in get(older, sponge['variants'])}
            assert (listed['Cupcakes']['status'], listed['Cupcakes']['unreadable_reason']) == (
                'unreadable',
                "variant 'Cupcakes' cannot be read: patch format version 2 is newer than this Recipeasy knows (1); "
                'upgrade Recipeasy to read it',
            )
            assert listed['Quick']['status'] == 'ok'
            assert get(older, f'{sponge["variants"]}/{sponge["quick"]["id"]}/view')['work_time_s'] == 600


# ---- a variant's own yields (#287, PR 2) ----

CUPCAKE_YIELDS = CUPCAKE_META | {
    'yield_quantity': 24,
    'yield_unit': 'cupcakes',
    'yield_label': None,
    'extra_yields': [],
}
"""The cupcakes' own details with their own yield: 24 cupcakes, and none of the base's extra yields (#257)."""

YIELDS_STORED = CUPCAKE_YIELDS | {
    'base_was': BASE_WAS
    | {
        'main_yield': {'quantity': 2, 'unit': 'layers', 'label': None},
        'extra_yields': [{'quantity': 18, 'unit': 'cupcakes', 'note': None, 'tin': 'muffin tin'}],
    }
}
"""As stored once the base makes 2 layers or 18 cupcakes: the base's yields then recorded beside the variant's own."""


def check_a_line_choosing_the_variant_takes_its_yield(client, sponge, tower_id):
    """The cupcakes make 24; the tower's 12 cupcakes of them are half a batch, where of the base they were 2/3."""
    cupcakes = f'{sponge["variants"]}/{sponge["cupcakes"]["id"]}'
    assert get(client, cupcakes)['operations'] == [YIELDS_STORED]
    view = get(client, f'{cupcakes}/view')
    assert view['yield_text'] == '24 cupcakes'
    assert (view['yield_quantity'], view['yield_unit'], view['extra_yields']) == (24, 'cupcakes', [])
    # Scaled to 36 cupcakes, the variant's own yield: 36 / 24 = 1.5 times.
    assert get(client, f'{cupcakes}/view', yield_amount=36, yield_unit='cupcakes')['factor'] == pytest.approx(1.5)
    base_view = get(client, f'/api/recipes/{sponge["base"]["id"]}/view')
    assert base_view['yield_text'].startswith('2 layers')
    # The tower's line: 12 of 24, on its page and in its scaled tree, whose cupcakes come out at 12.
    [line] = get(client, f'/api/recipes/{tower_id}')['lines']
    assert (line['sub_recipe_variant_id'], line['sub_recipe_factor']) == (sponge['cupcakes']['id'], 0.5)
    [node] = get(client, f'/api/recipes/{tower_id}/scaled', factor=1)['sub_recipes']
    assert node['factor'] == pytest.approx(0.5)
    assert (node['recipe']['yield_quantity'], node['recipe']['yield_unit']) == (pytest.approx(12), 'cupcakes')
    assert search(client, 'rack') == [('Invented vanilla sponge', 'Cupcakes')]


def test_a_line_choosing_a_variant_takes_its_own_yield_through_export_and_import(client, data_dir, sponge, tmp_path):
    # The base also makes 18 cupcakes (an extra yield); the variant makes 24 and lists no extra yields.
    base_path = f'/api/recipes/{sponge["base"]["id"]}'
    extra = [{'quantity': 18, 'unit': 'cupcakes', 'note': None, 'tin': 'muffin tin'}]
    put(client, base_path, replace_body(get(client, base_path), extra_yields=extra))
    cupcakes = f'{sponge["variants"]}/{sponge["cupcakes"]["id"]}'
    put(client, cupcakes, {'name': 'Cupcakes', 'operations': [CUPCAKE_YIELDS]})
    assert stored(data_dir, sponge['cupcakes']['id']) == (2, [YIELDS_STORED])

    def tower_line(variant_id):
        return {
            'sub_recipe_id': sponge['base']['id'],
            'sub_recipe_variant_id': variant_id,
            'quantity_text': '12 cupcakes',
            'unit': 'cupcakes',
        }

    # Of the base, 12 cupcakes are 12 of its 18: 2/3.
    plain = post(client, '/api/recipes', {'title': 'Invented plain tower', 'lines': [tower_line(None)]})
    assert plain['lines'][0]['sub_recipe_factor'] == pytest.approx(2 / 3, abs=1e-6)
    tower = post(
        client, '/api/recipes', {'title': 'Invented cupcake tower', 'lines': [tower_line(sponge['cupcakes']['id'])]}
    )
    check_a_line_choosing_the_variant_takes_its_yield(client, sponge, tower['id'])

    # Back to 2 layers, the cupcakes would strand the tower's line: refused, naming it, and nothing changes.
    layers = CUPCAKE_YIELDS | {'yield_quantity': 2, 'yield_unit': 'layers'}
    refused = put(client, cupcakes, {'name': 'Cupcakes', 'operations': [layers]}, status=409)
    assert refused['detail'].startswith("'Invented cupcake tower' takes an amount of variant 'Cupcakes'")
    # The base's extra yield changes to 20 cupcakes: the tower's line is still 12 of the variant's 24.
    put(client, base_path, replace_body(get(client, base_path), extra_yields=[extra[0] | {'quantity': 20}]))
    [line] = get(client, f'/api/recipes/{tower["id"]}')['lines']
    assert line['sub_recipe_factor'] == 0.5
    put(client, base_path, replace_body(get(client, base_path), extra_yields=extra))

    # The export carries the patch as stored, literally.
    exported = export_of(client)
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        document = json.loads(archive.read('recipeasy.json'))
    [exported_cupcakes] = [v for v in document['variants'] if v['name'] == 'Cupcakes']
    assert (exported_cupcakes['format_version'], exported_cupcakes['operations']) == (
        2,
        [
            {
                'op': 'set_meta',
                'description': None,
                'tin_size': 'muffin tin',
                'notes': 'Bake 18 minutes; cool on a wire rack.',
                'yield_quantity': 24,
                'yield_unit': 'cupcakes',
                'yield_label': None,
                'extra_yields': [],
                'base_was': {
                    'description': 'A light sponge for layering.',
                    'tin_size': '20 cm round',
                    'notes': 'Cool in the tin for 10 minutes.',
                    'main_yield': {'quantity': 2, 'unit': 'layers', 'label': None},
                    'extra_yields': [{'quantity': 18, 'unit': 'cupcakes', 'note': None, 'tin': 'muffin tin'}],
                },
            }
        ],
    )
    fresh_dir = tmp_path / 'fresh'
    with TestClient(create_app(data_dir=fresh_dir)) as fresh:
        ok(fresh.post('/api/export/import', files={'file': ('export.zip', exported, 'application/zip')}), 201)
        assert stored(fresh_dir, sponge['cupcakes']['id']) == (2, [YIELDS_STORED])
        check_a_line_choosing_the_variant_takes_its_yield(fresh, sponge, tower['id'])


def test_one_batch_of_a_variant_making_two_batches_stays_half_through_export_and_import(
    client, data_dir, sponge, tmp_path
):
    # "1 batch" of the base (2 layers) is one whole sponge; of a variant making 2 batches, half of it. The line keeps
    # its unit, saved and imported, so the share is not read as a multiple.
    cupcakes = f'{sponge["variants"]}/{sponge["cupcakes"]["id"]}'
    doubled = CUPCAKE_YIELDS | {'yield_quantity': 2, 'yield_unit': 'batches'}
    put(client, cupcakes, {'name': 'Cupcakes', 'operations': [doubled]})
    line = {
        'sub_recipe_id': sponge['base']['id'],
        'sub_recipe_variant_id': sponge['cupcakes']['id'],
        'quantity_text': '1 batch',
        'unit': 'batch',
    }
    trifle = post(client, '/api/recipes', {'title': 'Invented trifle', 'lines': [line]})
    assert (trifle['lines'][0]['unit'], trifle['lines'][0]['sub_recipe_factor']) == ('batch', 0.5)
    exported = export_of(client)
    fresh_dir = tmp_path / 'fresh'
    with TestClient(create_app(data_dir=fresh_dir)) as fresh:
        ok(fresh.post('/api/export/import', files={'file': ('export.zip', exported, 'application/zip')}), 201)
        [read] = get(fresh, f'/api/recipes/{trifle["id"]}')['lines']
        assert (read['unit'], read['sub_recipe_factor']) == ('batch', 0.5)
        [node] = get(fresh, f'/api/recipes/{trifle["id"]}/scaled', factor=1)['sub_recipes']
        assert node['factor'] == pytest.approx(0.5)


def test_one_batch_switched_to_a_variant_making_two_batches_is_half_saved_and_imported(client, tmp_path):
    # A 1-cake sponge: "1 batch" of it is a whole sponge. Its variant Double makes 2 batches, so "1 batch" switched to
    # it, a stored line or one the patch adds, is half of it, as a line choosing Double saved now is (#287 review).
    cake = post(client, '/api/recipes', {'title': 'Invented cake sponge', 'yield_quantity': 1, 'yield_unit': 'cake'})
    doubled = post(
        client,
        f'/api/recipes/{cake["id"]}/variants',
        {'name': 'Double', 'operations': [CUPCAKE_YIELDS | {'yield_quantity': 2, 'yield_unit': 'batches'}]},
    )
    one_batch = {'sub_recipe_id': cake['id'], 'quantity_text': '1 batch', 'unit': 'batch'}
    trifle = post(client, '/api/recipes', {'title': 'Invented batch trifle', 'lines': [one_batch]})
    [line] = trifle['lines']
    assert (line['unit'], line['sub_recipe_factor']) == ('x', 1)
    added = '00000000-0000-4000-8000-000000000777'
    operations = [
        {'op': 'switch_sub_variant', 'line_id': line['id'], 'variant_id': doubled['id']},
        {
            'op': 'add_line',
            'after_line_id': line['id'],
            'line': {'id': added, 'sub_recipe_id': cake['id'], 'quantity_text': '1 batch', 'unit': 'batch'},
        },
        {'op': 'switch_sub_variant', 'line_id': added, 'variant_id': doubled['id']},
    ]
    big = post(client, f'/api/recipes/{trifle["id"]}/variants', {'name': 'Big', 'operations': operations})
    big_path = f'/api/recipes/{trifle["id"]}/variants/{big["id"]}'

    def factors(app):
        view = get(app, f'{big_path}/view')  # each line's sub-recipe as its page shows it
        return [line['sub_recipe']['factor'] for line in view['lines']]

    assert factors(client) == [0.5, 0.5]
    exported = export_of(client)
    fresh_dir = tmp_path / 'fresh'
    with TestClient(create_app(data_dir=fresh_dir)) as fresh:
        ok(fresh.post('/api/export/import', files={'file': ('export.zip', exported, 'application/zip')}), 201)
        assert factors(fresh) == [0.5, 0.5]

    # Base and Double both making 2 batches, Double dropping its own yield leaves the same yields, but no own unit to
    # read "batch" against: both lines would take a whole sponge. Refused, naming Big, and nothing changes.
    base_path = f'/api/recipes/{cake["id"]}'
    put(client, base_path, replace_body(get(client, base_path), yield_quantity=2, yield_unit='batches'))
    assert factors(client) == [0.5, 0.5]
    double_path = f'{base_path}/variants/{doubled["id"]}'
    refused = put(
        client, double_path, {'name': 'Double', 'operations': [{'op': 'set_meta', 'complexity': 2}]}, status=409
    )
    assert refused['detail'].startswith("variant 'Big' of 'Invented batch trifle' takes an amount of variant 'Double'")
    assert factors(client) == [0.5, 0.5]

    # Nor may the trifle's own line be retyped "1 x": stored the same, but Big's switched line would take a whole one.
    trifle_path = f'/api/recipes/{trifle["id"]}'
    current = get(client, trifle_path)
    current['lines'][0]['quantity_text'] = '1 x'
    refused = put(client, trifle_path, replace_body(current), status=409)
    assert refused['detail'].startswith("variant 'Big' of 'Invented batch trifle' switches the line '1 batch'")
    assert factors(client) == [0.5, 0.5]


# ---- "the base's version changed since" (#287, Q4: set_meta.base_was) ----


def test_a_base_edit_of_a_detail_the_variant_set_warns_until_the_cook_keeps_theirs(client, data_dir, sponge, tmp_path):
    cupcakes = f'{sponge["variants"]}/{sponge["cupcakes"]["id"]}'
    base_path = f'/api/recipes/{sponge["base"]["id"]}'
    # The server recorded the base's values when the cupcakes were made; the client never sent them.
    assert stored(data_dir, sponge['cupcakes']['id']) == (2, [CUPCAKES_STORED])
    assert get(client, f'{cupcakes}/view')['base_changes'] == []

    # The base's notes change: the cupcakes keep their own, and their view lists the change with both texts.
    put(client, base_path, replace_body(get(client, base_path), notes='Cool in the tin for 15 minutes.'))
    warned = [
        {
            'field': 'notes',
            'base_then': 'Cool in the tin for 10 minutes.',
            'base_now': 'Cool in the tin for 15 minutes.',
            # As the page shows them, the variant's own beside the base's then and now.
            'own_shown': ['Bake 18 minutes; cool on a wire rack.'],
            'then_shown': ['Cool in the tin for 10 minutes.'],
            'now_shown': ['Cool in the tin for 15 minutes.'],
        }
    ]
    view = get(client, f'{cupcakes}/view')
    assert (view['notes'], view['base_changes']) == ('Bake 18 minutes; cool on a wire rack.', warned)
    # Quick sets no notes of its own: it follows the base and has nothing to warn about.
    assert get(client, f'{sponge["variants"]}/{sponge["quick"]["id"]}/view')['base_changes'] == []

    # An unrelated save, sending the notes back as read (and once with no base_was at all), keeps the warning.
    put(client, cupcakes, {'name': 'Cupcakes', 'operations': [CUPCAKE_META | {'complexity': 2}]})
    put(client, cupcakes, {'name': 'Cupcake batch', 'operations': get(client, cupcakes)['operations']})
    assert get(client, f'{cupcakes}/view')['base_changes'] == warned
    # A malformed base_was from a client is dropped unread, never refused: the server's record stands.
    bogus = CUPCAKE_META | {'complexity': 2, 'base_was': {'notes': 5, 'servings': 4}}
    put(client, cupcakes, {'name': 'Cupcake batch', 'operations': [bogus]})
    assert get(client, f'{cupcakes}/view')['base_changes'] == warned
    assert stored(data_dir, sponge['cupcakes']['id']) == (
        2,
        [CUPCAKE_META | {'complexity': 2, 'base_was': BASE_WAS}],
    )

    # The warning travels with the patch through an export: a fresh library warns the same.
    exported = export_of(client)
    fresh_dir = tmp_path / 'fresh'
    with TestClient(create_app(data_dir=fresh_dir)) as fresh:
        ok(fresh.post('/api/export/import', files={'file': ('export.zip', exported, 'application/zip')}), 201)
        assert get(fresh, f'{cupcakes}/view')['base_changes'] == warned

    # Rewording its own notes is not seeing the base's change: the warning stays, what the base said then unchanged.
    reworded = CUPCAKE_META | {'complexity': 2, 'notes': 'Bake 20 minutes; cool on a wire rack.'}
    put(client, cupcakes, {'name': 'Cupcake batch', 'operations': [reworded]})
    # Its own value shown is the reworded one.
    assert get(client, f'{cupcakes}/view')['base_changes'] == [
        warned[0] | {'own_shown': ['Bake 20 minutes; cool on a wire rack.']}
    ]
    put(client, cupcakes, {'name': 'Cupcake batch', 'operations': [CUPCAKE_META | {'complexity': 2}]})
    assert get(client, f'{cupcakes}/view')['base_changes'] == warned

    # "Keep mine": a detail the variant does not set is refused; the notes' warning is cleared, base_was refreshed.
    refused = post(client, f'{cupcakes}/keep-own', {'details': ['main_yield']}, status=422)
    assert [error['loc'] for error in refused['detail']] == [['body', 'details', 0]]
    kept = post(client, f'{cupcakes}/keep-own', {'details': ['notes']}, status=200)
    assert kept['name'] == 'Cupcake batch'
    assert get(client, f'{cupcakes}/view')['base_changes'] == []
    refreshed = BASE_WAS | {'notes': 'Cool in the tin for 15 minutes.'}
    assert stored(data_dir, sponge['cupcakes']['id']) == (
        2,
        [CUPCAKE_META | {'complexity': 2, 'base_was': refreshed}],
    )

    # An unrelated save keeps that state too: still no warning.
    put(client, cupcakes, {'name': 'Cupcakes', 'operations': [CUPCAKE_META | {'complexity': 3}]})
    assert get(client, f'{cupcakes}/view')['base_changes'] == []
    assert stored(data_dir, sponge['cupcakes']['id']) == (
        2,
        [CUPCAKE_META | {'complexity': 3, 'base_was': refreshed}],
    )

    # The base's tin changes: warned. "Use the original's" is a save without the variant's own tin: nothing to warn.
    put(client, base_path, replace_body(get(client, base_path), tin_size='22 cm round'))
    assert get(client, f'{cupcakes}/view')['base_changes'] == [
        {
            'field': 'tin_size',
            'base_then': '20 cm round',
            'base_now': '22 cm round',
            'own_shown': ['muffin tin'],
            'then_shown': ['20 cm round'],
            'now_shown': ['22 cm round'],
        }
    ]
    own_tin_dropped = {key: value for key, value in CUPCAKE_META.items() if key != 'tin_size'}
    # As a client would: the operation as read, its tin taken out, its base_was (which still records the tin) left in.
    [read] = get(client, cupcakes)['operations']
    sent = {key: value for key, value in read.items() if key != 'tin_size'}
    assert 'tin_size' in sent['base_was']
    put(client, cupcakes, {'name': 'Cupcakes', 'operations': [sent]})
    view = get(client, f'{cupcakes}/view')
    assert (view['tin_size'], view['base_changes']) == ('22 cm round', [])
    assert stored(data_dir, sponge['cupcakes']['id']) == (
        2,
        [
            own_tin_dropped
            | {
                'complexity': 3,
                'base_was': {'description': 'A light sponge for layering.', 'notes': refreshed['notes']},
            }
        ],
    )


def test_the_warning_shows_each_yield_as_the_page_does(client, sponge):
    cupcakes = f'{sponge["variants"]}/{sponge["cupcakes"]["id"]}'
    base_path = f'/api/recipes/{sponge["base"]["id"]}'
    put(client, cupcakes, {'name': 'Cupcakes', 'operations': [CUPCAKE_YIELDS]})
    # The base now makes 1500 ml, or 900 g to fill a loaf tin: both written as the recipe page writes them.
    extra = [{'quantity': 900, 'unit': 'g', 'note': 'to fill', 'tin': 'loaf tin'}]
    put(
        client,
        base_path,
        replace_body(get(client, base_path), yield_quantity=1500, yield_unit='ml', extra_yields=extra),
    )
    assert get(client, f'{cupcakes}/view')['base_changes'] == [
        {
            'field': 'main_yield',
            'base_then': {'quantity': 2, 'unit': 'layers', 'label': None},
            'base_now': {'quantity': 1500, 'unit': 'ml', 'label': None},
            'own_shown': ['24 cupcakes'],
            'then_shown': ['2 layers'],
            'now_shown': ['1.5 l'],
        },
        {
            'field': 'extra_yields',
            'base_then': [],
            'base_now': extra,
            'own_shown': [],
            'then_shown': [],
            'now_shown': ['900 g (to fill; loaf tin)'],
        },
    ]
