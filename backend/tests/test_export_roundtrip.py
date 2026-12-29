"""Export and re-import (#49): the export holds the library by value, and an import restores it whole.

The library is built through the API (`export_library.build_library`), exported, and imported into a fresh data
dir. Expected values are worked out by hand from the invented recipes, in comments, not read from the code.
"""

import hashlib
import io
import json
import zipfile

import pytest
from export_library import BUTTER, EGG, FLOUR, NUTS, SUGAR, build_library
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.main import create_app
from recipeasy.starter_tags import STARTER_TAGS

US_CUP_ML = 236.5882365  # the US cup, as the unit table defines it

SEEDED_INGREDIENTS = 221  # migrations 0003 (39), 0004 (28) and 0019 (2), and the curated catalogue's 152 (#233)


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def read_export(data: bytes) -> tuple[dict, zipfile.ZipFile]:
    archive = zipfile.ZipFile(io.BytesIO(data))
    return json.loads(archive.read('recipeasy.json')), archive


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture(scope='module')
def source(tmp_path_factory):
    """The invented library, its export, and the photo bytes the app serves for it."""
    data_dir = tmp_path_factory.mktemp('source')
    with TestClient(create_app(data_dir=data_dir)) as client:
        lib = build_library(client)
        response = client.get('/api/export')
        assert response.status_code == 200, response.text
        layer, cream = lib['layer'], lib['cream']
        lib['recipes'] = {
            r['id']: r for r in (ok(client.get(f'/api/recipes/{x["id"]}')) for x in lib.values() if 'title' in x)
        }
        lib['layer_photo'] = client.get(f'/api/recipes/{layer["id"]}/photo').content
        lib['step_photo'] = client.get(cream['steps'][0]['photos'][0]['url']).content
        lib['export'] = response.content
        lib['headers'] = response.headers
        lib['data_dir'] = data_dir
    return lib


@pytest.fixture(scope='module')
def target(source, tmp_path_factory):
    """A fresh install the export was imported into, with the import's response."""
    data_dir = tmp_path_factory.mktemp('target')
    with TestClient(create_app(data_dir=data_dir)) as client:
        response = client.post(
            '/api/export/import', files={'file': ('export.zip', source['export'], 'application/zip')}
        )
        yield client, response, data_dir


# ---- the export ----


def test_the_export_is_a_zip_download_named_by_date(source):
    assert source['headers']['content-type'] == 'application/zip'
    assert source['headers']['content-disposition'].startswith('attachment; filename="recipeasy-export-')
    doc, archive = read_export(source['export'])
    photo_names = sorted(doc['files'])
    markdown = sorted(name for name in archive.namelist() if name.startswith('markdown/'))
    assert len(markdown) == 5  # three recipes, one variant, the index
    assert 'markdown/index.md' in markdown
    assert sorted(archive.namelist()) == sorted(['README.txt', 'recipeasy.json', *photo_names, *markdown])
    # Written for the download, then deleted once sent.
    assert list((source['data_dir'] / 'exports').iterdir()) == []


def test_the_export_holds_the_library_by_value(source):
    doc, archive = read_export(source['export'])
    pound, cream, layer, hazelnut = source['pound'], source['cream'], source['layer'], source['hazelnut']
    # No import job, draft or original, though one waits in review; no resolved rows; no name keys.
    assert list(doc) == [
        'format',
        'format_version',
        'schema_version',
        'app_version',
        'exported_at',
        'settings',
        'categories',
        'ingredients',
        'tags',
        'recipes',
        'variants',
        'files',
    ]
    assert (doc['format'], doc['format_version'], doc['schema_version']) == ('recipeasy-export', 1, 37)
    assert doc['settings'] == {'kitniyot': 'off', 'kitchen_region': 'eu'}

    ingredients = {i['name']: i for i in doc['ingredients']}
    assert len(ingredients) == SEEDED_INGREDIENTS + 2
    assert ingredients['Butter']['id'] == BUTTER
    assert ingredients['Butter']['density_g_per_ml'] == 0.95
    assert {k: v for k, v in ingredients['Mystery spice'].items() if k not in ('id', 'created_at', 'updated_at')} == {
        'name': 'Mystery spice',
        'category_id': None,
        'density_g_per_ml': None,
        'density_source': None,
        'default_item_size': None,
        'leavening': False,
        'measured_as': 'weigh',  # none given: weighed
        'plural_name': None,  # none given: read by rule
        'aliases': ['spice X'],
        'flags': {'gluten': 'no', 'tree_nut': 'yes'},
        'item_weights': [
            {'size': 'each', 'region': None, 'weight_g': 2.0, 'source': None},
            {'size': 'l', 'region': 'eu', 'weight_g': 3.0, 'source': 'Weighed at home'},
        ],
    }
    # The seeded egg keeps its seeded regional weights: the US large egg 50 g, the EU one 60 g.
    egg_weights = {(w['size'], w['region']): w['weight_g'] for w in ingredients['Egg']['item_weights']}
    assert egg_weights[('l', 'us')] == 50.0 and egg_weights[('l', 'eu')] == 60.0
    categories = {c['name']: c for c in doc['categories']}
    assert categories['Nut pastes']['parent_id'] == NUTS

    starter = {tag.id for tag in STARTER_TAGS}  # a fresh install's (#272), exported with the rest
    assert {t['id'] for t in doc['tags']} >= starter
    own = [t for t in doc['tags'] if t['id'] not in starter]
    assert sorted((t['name'], t['kind']) for t in own) == [('Cake', 'type'), ('Picnic', 'occasion')]
    recipes = {r['title']: r for r in doc['recipes']}
    assert [r['id'] for r in doc['recipes']] == sorted(r['id'] for r in doc['recipes'])
    first = recipes['Layer cake']['lines'][0]
    assert (first['unit'], first['quantity'], first['quantity_text'], first['sub_recipe_id']) == (
        'x',
        2.0,
        '2',
        pound['id'],
    )
    second = recipes['Layer cake']['lines'][1]
    assert (second['sub_recipe_id'], second['sub_recipe_variant_id'], second['quantity'], second['unit']) == (
        cream['id'],
        hazelnut['id'],
        250.0,
        'g',
    )
    assert (recipes['Pound cake']['region'], recipes['Pound cake']['region_inferred']) == ('us', True)
    assert (recipes['Buttercream']['region'], recipes['Buttercream']['region_inferred']) == (None, False)
    # 4 large eggs at the US large egg's 50 g.
    eggs = recipes['Pound cake']['lines'][3]
    assert (eggs['ingredient_id'], eggs['item_size'], eggs['normalised_quantity'], eggs['normalised_unit']) == (
        EGG,
        'l',
        200.0,
        'g',
    )
    beat, half = recipes['Buttercream']['steps']
    assert half['inputs'] == [
        {'line_id': cream['lines'][1]['id'], 'portion_kind': 'fraction', 'portion_value': 0.5},
        {'from_step_id': beat['id'], 'portion_kind': None, 'portion_value': None},
    ]
    assert beat['photos'] == [
        {
            'id': cream['steps'][0]['photos'][0]['id'],
            'position': 0,
            'path': beat['photos'][0]['path'],
            'caption': 'Pale and fluffy',
            'created_at': beat['photos'][0]['created_at'],
        }
    ]
    assert beat['photos'][0]['created_at'].startswith('20')  # stamped by the database when the photo was added

    (variant,) = doc['variants']
    assert (
        variant['id'],
        variant['base_recipe_id'],
        variant['name'],
        variant['format_version'],
        variant['status'],
        'photo' in variant,
    ) == (
        hazelnut['id'],
        cream['id'],
        'Hazelnut',
        1,
        'ok',
        False,  # no photo of its own (#176), so left out: an export 0.1.0 can still read
    )
    assert variant['operations'] == [
        {
            'op': 'replace_line',
            'line_id': cream['lines'][0]['id'],
            'line': {'ingredient_id': source['paste']['id'], 'quantity': 200.0, 'unit': 'g'},
        },
        {'op': 'add_tag', 'tag_id': source['picnic']['id']},
    ]

    # The two photos, each listed once with the sha256 and size of the bytes the app serves.
    layer_photo = recipes['Layer cake']['photo']
    step_photo = beat['photos'][0]['path']
    assert doc['files'] == {
        layer_photo: {'sha256': sha256(source['layer_photo']), 'size': len(source['layer_photo'])},
        step_photo: {'sha256': sha256(source['step_photo']), 'size': len(source['step_photo'])},
    }
    assert archive.read(layer_photo) == source['layer_photo']
    assert archive.read(step_photo) == source['step_photo']
    assert recipes['Layer cake']['id'] == layer['id']


def test_two_exports_of_one_library_differ_only_in_exported_at(source):
    with TestClient(create_app(data_dir=source['data_dir'])) as client:
        again = client.get('/api/export').content
    first, _ = read_export(source['export'])
    second, _ = read_export(again)
    assert first.pop('exported_at') != '' and second.pop('exported_at') != ''
    assert first == second


# ---- the import ----


def test_the_import_reports_what_it_stored(target):
    _, response, _ = target
    assert response.status_code == 201, response.text
    assert response.json() == {
        'recipes': 3,
        'variants': 1,
        'ingredients': SEEDED_INGREDIENTS + 2,
        'tags': 2 + len(STARTER_TAGS),  # its own, and the starter tags it was exported with (#272)
        'photos': 2,
    }


def test_the_import_keeps_ids_and_timestamps(source, target):
    client, _, _ = target
    for recipe_id, before in source['recipes'].items():
        after = ok(client.get(f'/api/recipes/{recipe_id}'))
        assert (after['title'], after['created_at'], after['updated_at']) == (
            before['title'],
            before['created_at'],
            before['updated_at'],
        )
        assert [line['id'] for line in after['lines']] == [line['id'] for line in before['lines']]
        assert [step['id'] for step in after['steps']] == [step['id'] for step in before['steps']]
    # A step photo's time is the one the export holds, not the import's.
    doc, _ = read_export(source['export'])
    exported = doc['recipes'][[r['title'] for r in doc['recipes']].index('Buttercream')]['steps'][0]['photos'][0]
    conn = db.connect(target[2] / db.DATABASE_FILENAME)
    try:
        stored = conn.execute('SELECT created_at FROM step_photo WHERE id = ?', (exported['id'],)).fetchone()[0]
    finally:
        conn.close()
    assert stored == exported['created_at']
    variant = ok(client.get(f'/api/recipes/{source["cream"]["id"]}/variants/{source["hazelnut"]["id"]}'))
    assert (variant['name'], variant['status'], variant['created_at']) == (
        'Hazelnut',
        'ok',
        source['hazelnut']['created_at'],
    )


def test_the_import_restores_catalogue_and_settings(source, target):
    client, _, _ = target
    assert ok(client.get(f'/api/ingredients/{BUTTER}'))['density_g_per_ml'] == 0.95
    spice = ok(client.get('/api/ingredients/lookup', params={'name': 'Spice x'}))
    assert spice['id'] == source['spice']['id']
    assert spice['flags'] == {'tree_nut': True, 'gluten': False}
    assert spice['item_weights'] == {'each': {'weight_g': 2.0, 'source': None}}
    assert spice['regional_item_weights'] == {'eu': {'l': {'weight_g': 3.0, 'source': 'Weighed at home'}}}
    category = ok(client.get(f'/api/ingredient-categories/{source["nut_pastes"]["id"]}'))
    assert (category['name'], category['parent_id']) == ('Nut pastes', NUTS)
    assert ok(client.get('/api/settings/kitniyot')) == {'on': False}
    assert ok(client.get('/api/settings/kitchen-region')) == {'region': 'eu'}
    # The import job stayed behind.
    assert ok(client.get('/api/imports')) == []


def test_the_layer_cake_scales_through_its_sub_recipes_as_before(source, target):
    client, _, _ = target
    tree = ok(client.get(f'/api/recipes/{source["layer"]["id"]}/scaled', params={'factor': 1}))
    pound, cream = tree['sub_recipes']
    # 2x pound cake: every line doubled. 1 cup sugar = 236.5882365 ml, so 473.176473 ml; 2 cups flour 946.352946 ml;
    # 1 cup butter 473.176473 ml; 4 large US eggs at 50 g = 200 g, so 400 g.
    assert pound['factor'] == 2
    assert [
        (line['ingredient_id'], line['normalised_quantity'], line['normalised_unit'])
        for line in pound['recipe']['lines']
    ] == [
        (SUGAR, pytest.approx(2 * US_CUP_ML), 'ml'),
        (FLOUR, pytest.approx(4 * US_CUP_ML), 'ml'),
        (BUTTER, pytest.approx(2 * US_CUP_ML), 'ml'),
        (EGG, 400.0, 'g'),
    ]
    # 250 g of the 500 g buttercream is half of it, as its Hazelnut variant: 100 g paste, 125 g sugar, the spice
    # unmeasured.
    assert cream['factor'] == 0.5
    assert [(line['ingredient_id'], line['normalised_quantity']) for line in cream['recipe']['lines']] == [
        (source['paste']['id'], 100.0),
        (SUGAR, 125.0),
        (source['spice']['id'], None),
    ]


def test_the_variant_resolves_as_before(source, target):
    client, _, _ = target
    resolved = ok(client.get(f'/api/recipes/{source["cream"]["id"]}/variants/{source["hazelnut"]["id"]}/resolved'))
    # The butter line is replaced in place (same id, same place) by 200 g hazelnut paste.
    assert [(line['id'], line['ingredient_id'], line['quantity'], line['unit']) for line in resolved['lines']] == [
        (source['cream']['lines'][0]['id'], source['paste']['id'], 200.0, 'g'),
        (source['cream']['lines'][1]['id'], SUGAR, 250.0, 'g'),
        (source['cream']['lines'][2]['id'], source['spice']['id'], None, None),
    ]
    assert [tag['name'] for tag in resolved['tags']] == ['Picnic']


def test_search_and_derived_tags_are_rebuilt(source, target):
    client, _, _ = target
    hits = ok(client.get('/api/search', params={'q': 'hazelnut'}))
    # The layer cake holds the paste through its sub-recipe's variant.
    assert sorted((hit['title'], hit['variant_name']) for hit in hits) == [
        ('Buttercream', 'Hazelnut'),
        ('Layer cake', None),
    ]
    everything = ok(client.get('/api/search'))
    tree_nut_free = {
        (hit['title'], hit['variant_name']): next(
            (tag['value'], tag['optional_only']) for tag in hit['derived_tags']['tags'] if tag['key'] == 'tree_nut_free'
        )
        for hit in everything
    }
    # The base has only the optional spice (tree nut); the variant's paste is a tree nut and not optional.
    assert tree_nut_free[('Buttercream', None)] == ('no', True)
    assert tree_nut_free[('Buttercream', 'Hazelnut')] == ('no', False)


def test_photos_are_stored_under_new_names_with_the_same_bytes(source, target):
    client, _, data_dir = target
    layer = ok(client.get(f'/api/recipes/{source["layer"]["id"]}'))
    assert sha256(client.get(f'/api/recipes/{layer["id"]}/photo').content) == sha256(source['layer_photo'])
    cream = ok(client.get(f'/api/recipes/{source["cream"]["id"]}'))
    (photo,) = cream['steps'][0]['photos']
    assert (photo['id'], photo['caption']) == (source['cream']['steps'][0]['photos'][0]['id'], 'Pale and fluffy')
    assert sha256(client.get(photo['url']).content) == sha256(source['step_photo'])
    doc, _ = read_export(source['export'])
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    try:
        stored = {
            row[0]
            for row in conn.execute(
                'SELECT photo FROM recipe WHERE photo IS NOT NULL UNION SELECT path FROM step_photo'
            )
        }
    finally:
        conn.close()
    assert len(stored) == 2 and stored.isdisjoint(doc['files'])  # the server chose the names
    assert sorted(f'photos/{p.name}' for p in (data_dir / 'photos').iterdir()) == sorted(stored)


def test_normalised_quantities_come_out_as_exported(source, target):
    client, _, _ = target
    again, _ = read_export(client.get('/api/export').content)
    before, _ = read_export(source['export'])

    def normalised(doc):
        return {
            line['id']: (line['normalised_quantity'], line['normalised_unit'])
            for recipe in doc['recipes']
            for line in recipe['lines']
        }

    assert normalised(again) == normalised(before)
    # And so is everything else, but the date and the photos' new names.
    for doc in (again, before):
        doc.pop('exported_at')
        names = sorted(doc.pop('files').items())
        for recipe in doc['recipes']:
            recipe['photo'] = recipe['photo'] and 'photo'
            for step in recipe['steps']:
                for photo in step['photos']:
                    photo['path'] = 'photo'
        assert len(names) == 2
    assert again == before


# ---- plural names (#124) ----


def test_a_stored_plural_goes_out_and_comes_back(tmp_path):
    # "Loaf of bread" is one the English rules get wrong, so the cook stores its plural; a seeded ingredient has none.
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        body = {'name': 'Loaf of bread', 'plural_name': 'loaves of bread'}
        loaf = ok(client.post('/api/ingredients', json=body), 201)
        picnic = ok(
            client.post(
                '/api/recipes',
                json={'title': 'Picnic', 'lines': [{'ingredient_id': loaf['id'], 'quantity_text': '3', 'quantity': 3}]},
            ),
            201,
        )
        data = client.get('/api/export').content
    doc, _ = read_export(data)
    exported = {i['id']: i for i in doc['ingredients']}
    assert exported[loaf['id']]['plural_name'] == 'loaves of bread'
    assert exported[BUTTER]['plural_name'] is None  # read by rule

    with TestClient(create_app(data_dir=tmp_path / 'target')) as client:
        response = client.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})
        assert response.status_code == 201, response.text
        assert ok(client.get(f'/api/ingredients/{loaf["id"]}'))['plural_name'] == 'loaves of bread'
        assert ok(client.get(f'/api/ingredients/{BUTTER}'))['plural_name'] is None
        # 3 is above 1, so the line takes the stored plural as typed.
        line = ok(client.get(f'/api/recipes/{picnic["id"]}/view', params={'units': 'as_entered'}))['lines'][0]
        assert (line['text'], line['display_name']) == ('3', 'loaves of bread')


def test_measured_as_goes_out_and_comes_back(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        oat = ok(client.post('/api/ingredients', json={'name': 'Oat drink', 'measured_as': 'pour'}), 201)
        data = client.get('/api/export').content
    doc, _ = read_export(data)
    exported = {i['id']: i for i in doc['ingredients']}
    # The column's value, under the column's name; display_as_count, which it replaced, is no longer written.
    assert exported[oat['id']]['measured_as'] == 'pour'
    assert (exported[EGG]['measured_as'], exported[BUTTER]['measured_as']) == ('count', 'weigh')
    assert all('display_as_count' not in i for i in doc['ingredients'])

    with TestClient(create_app(data_dir=tmp_path / 'target')) as client:
        response = client.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})
        assert response.status_code == 201, response.text
        assert ok(client.get(f'/api/ingredients/{oat["id"]}'))['measured_as'] == 'pour'
        assert ok(client.get(f'/api/ingredients/{EGG}'))['measured_as'] == 'count'
        assert ok(client.get(f'/api/ingredients/{BUTTER}'))['measured_as'] == 'weigh'


# ---- revision (#106) ----


def test_a_recipes_revision_goes_out_and_comes_back(tmp_path):
    # A restore must not take a recipe back to an earlier revision: a device's unsent edit that started from
    # revision 1 would then match it again and overwrite the two saves made since without a conflict.
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        scone = ok(client.post('/api/recipes', json={'title': 'Scone'}), 201)  # 1
        keep = {k: v for k, v in scone.items() if k in ('region', 'region_inferred')}
        body = {
            'description': None,
            'yield_quantity': None,
            'yield_unit': None,
            'yield_label': None,
            'work_time_s': None,
            'total_time_s': None,
            'complexity': None,
            'tin_size': None,
            'servings_low': None,
            'servings_high': None,
            'measured_weight_g': None,
            'source': None,
            'notes': None,
            'lines': [],
            'steps': [],
            'tags': [],
        } | keep
        ok(client.put(f'/api/recipes/{scone["id"]}', json=body | {'title': 'Cheese scone'}))  # 2
        ok(client.put(f'/api/recipes/{scone["id"]}', json=body | {'title': 'Cheese scones'}))  # 3
        data = client.get('/api/export').content
    doc, _ = read_export(data)
    assert [r['revision'] for r in doc['recipes']] == [3]

    with TestClient(create_app(data_dir=tmp_path / 'target')) as client:
        response = client.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})
        assert response.status_code == 201, response.text
        restored = ok(client.get(f'/api/recipes/{scone["id"]}'))
        assert (restored['title'], restored['revision']) == ('Cheese scones', 3)
        stale = client.put(f'/api/recipes/{scone["id"]}', json=body | {'title': 'Scone', 'expected_revision': 1})
        assert stale.status_code == 409


def test_extra_yields_go_out_and_come_back(tmp_path):
    # Invented: a buttercream making 1 batch, or 6 cups, or 30 cupcakes (to frost), and a cake taking 3 cups of it.
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        cream = ok(
            client.post(
                '/api/recipes',
                json={
                    'title': 'Buttercream',
                    'yield_quantity': 1,
                    'yield_unit': 'batch',
                    'tin_size': 'mixing bowl',
                    'extra_yields': [
                        {'quantity': 6, 'unit': 'cups'},
                        {'quantity': 30, 'unit': 'cupcakes', 'note': 'to frost', 'tin': 'cupcake tray'},
                    ],
                    'lines': [{'ingredient_id': BUTTER, 'quantity': 250, 'unit': 'g'}],
                },
            ),
            201,
        )
        cake = ok(
            client.post(
                '/api/recipes',
                json={
                    'title': 'Frosted cake',
                    'lines': [{'sub_recipe_id': cream['id'], 'quantity_text': '3 cups', 'quantity': 3, 'unit': 'cups'}],
                },
            ),
            201,
        )
        data = client.get('/api/export').content
    doc, _ = read_export(data)
    recipes = {r['title']: r for r in doc['recipes']}
    assert recipes['Buttercream']['extra_yields'] == [
        {'quantity': 6.0, 'unit': 'cups', 'note': None, 'tin': None},
        {'quantity': 30.0, 'unit': 'cupcakes', 'note': 'to frost', 'tin': 'cupcake tray'},
    ]
    # Left out when there are none, so an export without extra yields still imports into a Recipeasy from before them.
    assert 'extra_yields' not in recipes['Frosted cake']
    assert doc['format_version'] == 1

    with TestClient(create_app(data_dir=tmp_path / 'target')) as client:
        response = client.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})
        assert response.status_code == 201, response.text
        restored = ok(client.get(f'/api/recipes/{cream["id"]}'))
        assert (restored['yield_quantity'], restored['yield_unit'], restored['tin_size']) == (1, 'batch', 'mixing bowl')
        assert restored['extra_yields'] == [
            {'quantity': 6.0, 'unit': 'cups', 'note': None, 'tin': None},
            {'quantity': 30.0, 'unit': 'cupcakes', 'note': 'to frost', 'tin': 'cupcake tray'},
        ]
        # 3 cups of a buttercream yielding 6 cups is still half of it.
        assert ok(client.get(f'/api/recipes/{cake["id"]}'))['lines'][0]['sub_recipe_factor'] == 0.5
        assert ok(client.get(f'/api/recipes/{cake["id"]}'))['extra_yields'] == []


def test_a_bad_extra_yield_in_an_export_is_refused_naming_it(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        ok(client.post('/api/recipes', json={'title': 'Jam', 'yield_quantity': 2, 'yield_unit': 'jars'}), 201)
        data = client.get('/api/export').content
    doc, archive = read_export(data)
    doc['recipes'][0]['extra_yields'] = [{'quantity': 1, 'unit': 'batches'}]
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as rewritten:
        for name in archive.namelist():
            body = json.dumps(doc).encode() if name == 'recipeasy.json' else archive.read(name)
            rewritten.writestr(name, body)
    with TestClient(create_app(data_dir=tmp_path / 'target')) as client:
        response = client.post('/api/export/import', files={'file': ('export.zip', out.getvalue(), 'application/zip')})
    assert response.status_code == 422
    assert 'recipes.0.extra_yields.0.unit' in response.text


def rewritten(data: bytes, change) -> bytes:
    """The export with its document changed by `change`, every other entry as it was."""
    doc, archive = read_export(data)
    change(doc)
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as zipped:
        for name in archive.namelist():
            zipped.writestr(name, json.dumps(doc).encode() if name == 'recipeasy.json' else archive.read(name))
    return out.getvalue()


def test_aliases_go_out_and_come_back(tmp_path):
    # Invented: a vegan chocolate cake also known as Depression cake and Wacky cake, a buttercream with none, and two
    # recipes of one title (allowed before aliases, and still).
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        cake = ok(
            client.post(
                '/api/recipes',
                json={'title': 'Vegan chocolate cake', 'aliases': ['Depression cake', 'Wacky cake']},
            ),
            201,
        )
        cream = ok(client.post('/api/recipes', json={'title': 'Buttercream'}), 201)
        ok(client.post('/api/recipes', json={'title': 'Buttercream'}), 201)
        data = client.get('/api/export').content
    doc, archive = read_export(data)
    recipes = {r['id']: r for r in doc['recipes']}
    assert recipes[cake['id']]['aliases'] == ['Depression cake', 'Wacky cake']
    # Left out when there are none, so such an export still imports into a Recipeasy from before aliases.
    assert 'aliases' not in recipes[cream['id']]
    assert doc['format_version'] == 1
    markdown = archive.read(f'markdown/vegan-chocolate-cake-{cake["id"][:8]}.md').decode()
    assert '\nAlso known as: Depression cake, Wacky cake\n' in markdown

    with TestClient(create_app(data_dir=tmp_path / 'target')) as client:
        response = client.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})
        assert response.status_code == 201, response.text
        assert ok(client.get(f'/api/recipes/{cake["id"]}'))['aliases'] == ['Depression cake', 'Wacky cake']
        assert ok(client.get(f'/api/recipes/{cream["id"]}'))['aliases'] == []
        # The search index is rebuilt with them: "wacky" finds the cake by its alias.
        hits = ok(client.get('/api/search', params={'q': 'wacky'}))
        assert [(hit['recipe_id'], hit['matched_alias']) for hit in hits] == [(cake['id'], 'Wacky cake')]
        # And the rule holds after the restore: another recipe cannot take the name.
        taken = client.post('/api/recipes', json={'title': 'Crazy cake', 'aliases': ['wacky cake']})
        assert taken.status_code == 422


@pytest.mark.parametrize(
    ('change', 'refused'),
    [
        # An alias that is another recipe's title (folded: case and punctuation).
        (lambda cake, cream: cream.update(aliases=['VEGAN chocolate-cake']), 'cream'),
        # One alias on two recipes: refused on the second listed.
        (lambda cake, cream: (cake.update(aliases=['Wacky cake']), cream.update(aliases=['wacky cake'])), 'second'),
        # A recipe's own rules, as a save checks them: its own title, and an alias with no letter.
        (lambda cake, cream: cake.update(aliases=['Vegan Chocolate Cake']), 'cake'),
        (lambda cake, cream: cake.update(aliases=['?!']), 'cake'),
    ],
)
def test_an_alias_that_collides_in_an_export_is_refused_naming_it_and_nothing_is_stored(tmp_path, change, refused):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        ok(client.post('/api/recipes', json={'title': 'Vegan chocolate cake'}), 201)
        ok(client.post('/api/recipes', json={'title': 'Swiss meringue buttercream'}), 201)
        data = client.get('/api/export').content
    doc, _ = read_export(data)
    at = {recipe['title']: index for index, recipe in enumerate(doc['recipes'])}
    cake, cream = at['Vegan chocolate cake'], at['Swiss meringue buttercream']
    index = {'cake': cake, 'cream': cream, 'second': max(cake, cream)}[refused]

    def edit(doc):
        change(doc['recipes'][cake], doc['recipes'][cream])

    with TestClient(create_app(data_dir=tmp_path / 'target')) as client:
        response = client.post(
            '/api/export/import', files={'file': ('export.zip', rewritten(data, edit), 'application/zip')}
        )
        assert response.status_code == 422, response.text
        assert f'recipes.{index}.aliases.0' in response.text
        assert ok(client.get('/api/recipes')) == []


def test_an_alias_written_with_spaces_around_it_imports_without_them(tmp_path):
    # A hand-edited export: the spaces are dropped, as the API drops them, and the name is kept.
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        cake = ok(client.post('/api/recipes', json={'title': 'Vegan chocolate cake'}), 201)
        data = client.get('/api/export').content

    def edit(doc):
        doc['recipes'][0]['aliases'] = ['  Wacky cake  ']

    with TestClient(create_app(data_dir=tmp_path / 'target')) as client:
        response = client.post(
            '/api/export/import', files={'file': ('export.zip', rewritten(data, edit), 'application/zip')}
        )
        assert response.status_code == 201, response.text
        assert ok(client.get(f'/api/recipes/{cake["id"]}'))['aliases'] == ['Wacky cake']


# ---- "Depends" (#234) ----


def test_a_depends_flag_goes_out_and_comes_back(tmp_path):
    # The export format stays at version 1: a flag's value may now be "depends" as well as "yes" and "no".
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        body = {'name': 'Test carob chips', 'flags': {'dairy': False, 'soy': False, 'gluten': False}}
        chips = ok(client.post('/api/ingredients', json=body | {'depends': ['soy', 'dairy']}), 201)
        data = client.get('/api/export').content
    doc, _ = read_export(data)
    assert doc['format_version'] == 1
    exported = {i['id']: i for i in doc['ingredients']}
    assert exported[chips['id']]['flags'] == {'dairy': 'depends', 'gluten': 'no', 'soy': 'depends'}

    with TestClient(create_app(data_dir=tmp_path / 'target')) as client:
        response = client.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})
        assert response.status_code == 201, response.text
        back = ok(client.get(f'/api/ingredients/{chips["id"]}'))
        assert (back['flags'], back['depends']) == ({'dairy': False, 'soy': False, 'gluten': False}, ['dairy', 'soy'])


def test_depends_beside_animal_derived_no_imports_and_an_unknown_value_is_refused(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as client:
        chips = ok(client.post('/api/ingredients', json={'name': 'Test carob chips'}), 201)
        data = client.get('/api/export').content

    def flags_of(values):
        def change(doc):
            next(i for i in doc['ingredients'] if i['id'] == chips['id'])['flags'] = values

        return change

    with TestClient(create_app(data_dir=tmp_path / 'target')) as client:
        archive = rewritten(data, flags_of({'dairy': 'maybe'}))
        response = client.post('/api/export/import', files={'file': ('export.zip', archive, 'application/zip')})
        assert response.status_code == 422
        index = [i['id'] for i in read_export(data)[0]['ingredients']].index(chips['id'])
        assert f'ingredients.{index}.flags.dairy' in response.text
        # Depends reads no, so dairy depends beside animal_derived no breaks no save rule.
        archive = rewritten(data, flags_of({'dairy': 'depends', 'animal_derived': 'no'}))
        response = client.post('/api/export/import', files={'file': ('export.zip', archive, 'application/zip')})
        assert response.status_code == 201, response.text
        back = ok(client.get(f'/api/ingredients/{chips["id"]}'))
        assert (back['flags'], back['depends']) == ({'dairy': False, 'animal_derived': False}, ['dairy'])
