"""Exports from older versions still import (#49, AGENTS.md rule 6).

`tests/fixtures/export/` holds one frozen export per format version, made from invented recipes only and never
edited afterwards. v1.zip is `export_library`'s library as Recipeasy 0.1.0 (schema 14) exported it. Every build
imports each of them and checks explicit values, worked out by hand from that library, so a migration that changes
what stored data means without an upgrade step for the format fails here. A new format version adds its fixture
and its entry in EXPECTED.

A new *patch* format version adds one too (#287, Q5): v1-patch-v2.zip is export format 1 holding a patch format v2
variant, its own small library (below), so a later patch format must keep importing v2 patches.
"""

import hashlib
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.main import create_app

FIXTURES = Path(__file__).parent / 'fixtures' / 'export'

POUND_CAKE = '9e940ab0-680d-4dcb-ab0b-f00bf6f6191c'
BUTTERCREAM = '8f03c155-e808-4907-b2e7-f45640ef625c'
LAYER_CAKE = 'e3cac1cd-ac87-4b3e-a6b2-3ed5c75fe30d'
HAZELNUT = 'b18f5b95-2be4-407f-9ee5-b5ca33a8b3b0'
HAZELNUT_PASTE = '7e12002b-f3d4-43cb-890e-454db7905fdf'
PICNIC = '56e17f06-a009-4819-b79b-536bd424ff20'
BUTTER = '0a74503f-86fa-47f7-8a36-a621bb45d106'
SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'
US_CUP_ML = 236.5882365

EXPECTED = {
    'v1.zip': {
        'counts': {'recipes': 3, 'variants': 1, 'ingredients': 69, 'tags': 2, 'photos': 2},
        'layer_photo_sha256': '2f733c03c9e3f1e17266e6d6bbbfa8045178559a6f89b6865892fab5cc4901af',
    },
}


def test_every_fixture_has_expectations():
    assert sorted(path.name for path in FIXTURES.glob('*.zip')) == sorted([*EXPECTED, *PATCH_FIXTURES])


@pytest.fixture(params=sorted(EXPECTED))
def imported(request, tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'data')) as client:
        data = (FIXTURES / request.param).read_bytes()
        response = client.post('/api/export/import', files={'file': (request.param, data, 'application/zip')})
        assert response.status_code == 201, response.text
        yield client, response.json(), EXPECTED[request.param]


def get(client, path, **params):
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_fixture_imports_whole(imported):
    client, counts, expected = imported
    assert counts == expected['counts']
    assert sorted(r['title'] for r in get(client, '/api/recipes')) == ['Buttercream', 'Layer cake', 'Pound cake']
    assert get(client, '/api/settings/kitniyot') == {'on': False}
    assert get(client, '/api/settings/kitchen-region') == {'region': 'eu'}
    assert get(client, f'/api/ingredients/{BUTTER}')['density_g_per_ml'] == 0.95
    photo = client.get(f'/api/recipes/{LAYER_CAKE}/photo')
    assert hashlib.sha256(photo.content).hexdigest() == expected['layer_photo_sha256']


def test_a_fixtures_lines_weigh_what_they_did(imported):
    client, _, _ = imported
    pound = get(client, f'/api/recipes/{POUND_CAKE}')
    assert (pound['region'], pound['region_inferred']) == ('us', True)
    # 1 cup sugar, 2 cups flour, 1 cup butter (in ml), and 4 large US eggs at 50 g.
    assert [(line['normalised_quantity'], line['normalised_unit']) for line in pound['lines']] == [
        (pytest.approx(US_CUP_ML), 'ml'),
        (pytest.approx(2 * US_CUP_ML), 'ml'),
        (pytest.approx(US_CUP_ML), 'ml'),
        (200.0, 'g'),
    ]
    # The layer cake takes 250 g of the 500 g buttercream's Hazelnut variant: half of 200 g paste and 250 g sugar.
    tree = get(client, f'/api/recipes/{LAYER_CAKE}/scaled', factor=1)
    assert [sub['factor'] for sub in tree['sub_recipes']] == [2, 0.5]
    cream = tree['sub_recipes'][1]['recipe']
    assert [(line['ingredient_id'], line['normalised_quantity']) for line in cream['lines'][:2]] == [
        (HAZELNUT_PASTE, 100.0),
        (SUGAR, 125.0),
    ]


def test_a_fixtures_variant_keeps_its_patch(imported):
    client, _, _ = imported
    variant = get(client, f'/api/recipes/{BUTTERCREAM}/variants/{HAZELNUT}')
    assert (variant['name'], variant['status']) == ('Hazelnut', 'ok')
    assert variant['operations'] == [
        {
            'op': 'replace_line',
            'line_id': '7e9128a8-5db9-4c18-806a-11ee4526d68b',
            'line': {'quantity': 200.0, 'unit': 'g', 'ingredient_id': HAZELNUT_PASTE},
        },
        {'op': 'add_tag', 'tag_id': PICNIC},
    ]


def test_fixtures_are_never_edited():
    """A fixture is frozen: its bytes are pinned, so editing one (rather than adding a new one) fails."""
    for name, sha256 in PINNED.items():
        assert hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() == sha256
    assert sorted(PINNED) == sorted([*EXPECTED, *PATCH_FIXTURES])


PINNED = {
    'v1.zip': '8dd5b30706af3f7a40e6f15391a76b299e72b7fcb49280b9aa0e5139dac8a70a',
    'v1-patch-v2.zip': '1cb8b0ee575f077c0dbf91f171e23e639054121aa6a9496e5915e7596066b2ca',
}


def test_a_fixture_from_before_plurals_imports_every_plural_as_null(imported):
    # v1 predates #124: no ingredient carries `plural_name`, so each reads its plural by rule.
    client, _, _ = imported
    ingredients = get(client, '/api/ingredients')
    assert ingredients
    assert {i['plural_name'] for i in ingredients} == {None}


def test_a_fixture_from_before_measured_as_reads_it_from_display_as_count_and_the_seed(imported):
    # v1 (schema 14) predates #169: its eggs carry display_as_count true, which is 'count'. The seed catch-up pours
    # 0017's seeded liquids still under their seeded names; every other ingredient is the default, 'weigh'.
    client, _, _ = imported
    ingredients = {i['name']: i for i in get(client, '/api/ingredients')}
    assert {name for name, i in ingredients.items() if i['measured_as'] == 'count'} == {'Egg', 'Egg white', 'Egg yolk'}
    poured = {name for name, i in ingredients.items() if i['measured_as'] == 'pour'}
    assert {'Whole milk', 'Water', 'Vanilla extract', 'Olive oil', 'Lemon juice', 'Almond extract'} <= poured
    assert len(poured) == 15
    assert (ingredients['Honey']['measured_as'], ingredients['Butter']['measured_as']) == ('weigh', 'weigh')


def test_a_fixture_from_before_revisions_imports_every_recipe_at_revision_1(imported):
    # v1 (schema 14) predates #106: no recipe carries `revision`, so each starts at 1, as 0018 starts stored ones.
    client, _, _ = imported
    revisions = {get(client, f'/api/recipes/{r["id"]}')['revision'] for r in get(client, '/api/recipes')}
    assert revisions == {1}


def test_a_fixture_from_before_variant_photos_imports_every_variant_with_none(imported):
    # v1 (schema 14) predates #176: no variant carries `photo`, so each shows its base's. The buttercream has none,
    # so the Hazelnut view has no photo at all; its two photos are the layer cake's and a buttercream step's.
    client, counts, _ = imported
    assert get(client, f'/api/recipes/{BUTTERCREAM}/variants/{HAZELNUT}')['photo_url'] is None
    assert [v['photo_url'] for v in get(client, f'/api/recipes/{BUTTERCREAM}/variants')] == [None]
    view = get(client, f'/api/recipes/{BUTTERCREAM}/variants/{HAZELNUT}/view')
    assert (view['photo_url'], view['photo_is_base']) == (None, False)
    assert counts['photos'] == 2


def test_a_fixture_from_before_aliases_imports_every_recipe_with_none_and_is_searched_by_title(imported):
    # v1 (schema 14) predates #268: no recipe carries `aliases`, so each has none, and a search names no alias.
    client, _, _ = imported
    assert {tuple(r['aliases']) for r in get(client, '/api/recipes')} == {()}
    assert all(hit['matched_alias'] is None for hit in get(client, '/api/search', q='butter'))


def test_a_fixture_from_before_shelves_imports_with_the_default_layout(imported):
    # v1 (schema 14) predates #285: `settings` has no `shelves`, so none is stored and the page shows its default.
    client, _, _ = imported
    assert get(client, '/api/settings/shelves') == {'order': [], 'hidden': []}


def test_a_fixture_from_before_the_starter_taxonomy_gets_both_batches_beside_its_own_tags(imported):
    # v1 (schema 14) predates #272 and #497: the seed catch-up adds both batches of starter tags, none named as its
    # two tags (Picnic, an occasion, and Cake, a type: "cake" is not "cakes"), and links them as the tree lists.
    client, _, _ = imported
    tags = {tag['name']: tag for tag in get(client, '/api/tags')}
    assert (tags['Picnic']['kind'], tags['Picnic']['parents']) == ('occasion', [])
    assert (tags['Cake']['kind'], tags['Cake']['parents']) == ('type', [])
    assert len(tags) == 2 + 53 + 37
    name = {tag['id']: tag_name for tag_name, tag in tags.items()}

    def parents(tag):
        return [name[parent] for parent in tags[tag]['parents']]

    # The second batch under the first's tags, and the first's Custards under the second's Puddings & spoon desserts.
    assert parents('Small cakes') == ['Cakes']
    assert parents('Savory pastries') == ['Pastries', 'Savory bakes']
    assert parents('Pizza & flatbreads') == ['Savory bakes', 'Yeast breads']
    assert parents('Jams') == ['Condiments & preserves', 'Fruit fillings']
    assert parents('Custards & pastry creams') == ['Fillings', 'Puddings & spoon desserts']
    assert parents('Crumbles & cobblers') == ['Fruit desserts']
    assert parents('Soups') == parents('Breakfast') == parents('Crêpes & pancakes') == []


# ---- patch format v2 (#287) ----

# v1-patch-v2.zip, exported by Recipeasy 0.9.0 (schema 35) from an invented library: "Lemon drizzle loaf" (1 loaf, a
# 900 g loaf tin, complexity 3, 225 g flour and 120 g lemon curd), with two variants. "Muffins" is patch format v2: its
# set_meta clears the description and sets its own tin, notes and complexity. "Less curd" halves the curd and uses no
# v2 field, so it was stored, and exported, as v1.
PATCH_FIXTURES = ('v1-patch-v2.zip',)
LOAF = 'baebddc8-abd0-437d-9658-195a3a8b3944'
MUFFINS = '32539569-9eee-49bd-b612-7b44a14f8f04'
LESS_CURD = 'a8c51e18-5339-4fa3-a15e-0a9e001861e6'
CURD_LINE = 'de234cdc-0de7-45ac-8348-cfe18d431840'


def test_a_fixture_with_a_v2_patch_imports_it_whole(tmp_path):
    data_dir = tmp_path / 'data'
    with TestClient(create_app(data_dir=data_dir)) as client:
        data = (FIXTURES / 'v1-patch-v2.zip').read_bytes()
        response = client.post('/api/export/import', files={'file': ('v1-patch-v2.zip', data, 'application/zip')})
        assert response.status_code == 201, response.text
        assert {key: response.json()[key] for key in ('recipes', 'variants', 'photos')} == {
            'recipes': 1,
            'variants': 2,
            'photos': 0,
        }
        variants = f'/api/recipes/{LOAF}/variants'
        muffins = get(client, f'{variants}/{MUFFINS}')
        assert (muffins['name'], muffins['status']) == ('Muffins', 'ok')
        assert muffins['operations'] == [
            {
                'op': 'set_meta',
                'complexity': 2,
                'description': None,
                'notes': 'Bake 20 minutes; drizzle each muffin.',
                'tin_size': '12-hole muffin tin',
            }
        ]
        view = get(client, f'{variants}/{MUFFINS}/view')
        assert (view['description'], view['tin_size'], view['notes'], view['complexity'], view['yield_text']) == (
            None,
            '12-hole muffin tin',
            'Bake 20 minutes; drizzle each muffin.',
            2,
            '1 loaf',  # v2's own yields are not in this fixture: the base's
        )
        base = get(client, f'/api/recipes/{LOAF}/view')
        assert (base['description'], base['tin_size'], base['notes'], base['complexity']) == (
            'An invented loaf soaked in lemon syrup.',
            '900 g loaf tin',
            'Drizzle while warm; slice when cold.',
            3,
        )
        # Half of the 120 g curd.
        less = get(client, f'{variants}/{LESS_CURD}')
        assert (less['status'], less['operations']) == (
            'ok',
            [{'op': 'rescale_line', 'line_id': CURD_LINE, 'factor': 0.5}],
        )
        assert get(client, f'{variants}/{LESS_CURD}/resolved')['lines'][1]['quantity'] == 60
        # A word only in the Muffins' own notes finds them alone.
        assert [(hit['title'], hit['variant_name']) for hit in get(client, '/api/search', q='each')] == [
            ('Lemon drizzle loaf', 'Muffins')
        ]
    conn = sqlite3.connect(data_dir / db.DATABASE_FILENAME)
    try:
        stored = dict(conn.execute('SELECT name, format_version FROM variant').fetchall())
    finally:
        conn.close()
    assert stored == {'Muffins': 2, 'Less curd': 1}  # each in the lowest version that holds it, as a save writes it
