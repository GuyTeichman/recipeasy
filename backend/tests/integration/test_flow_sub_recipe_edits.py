"""Scaling through sub-recipes, and search, as the sub-recipes and the catalogue change (#222, inventories #9, #10).

A layer cake holds its sponge and its cream by reference, so editing either one changes the cake without saving it.
Here each kind of edit is followed into the cake's scaled view, shopping list and search: an amount, a yield, a
rename, and an ingredient's alias. A cake using a sub-recipe's variant is found by that variant's name too (#447),
as the variant is renamed, chosen, switched to by a patch, moved in an export, or was indexed by an older version.
"""

import pytest
from fastapi.testclient import TestClient
from flows import FLOUR, edit_line, get, ingredient, post, put, replace_body, search

from recipeasy import db
from recipeasy.main import create_app


@pytest.fixture
def cake(client):
    """Invented layer cake: 2 x sponge + 300 g of cream.

    Sponge (yields 1 sponge): flour 200 g, eggs 4. Cream (yields 600 g): cream 500 g, sugar 100 g.
    """
    flour = ingredient(client, 'Test cake flour')
    egg = ingredient(client, 'Test duck egg', measured_as='count')
    cream = ingredient(client, 'Test double cream')
    sugar = ingredient(client, 'Test icing sugar', aliases=['zuckerstaub'])
    sponge = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented genoise',
            'yield_quantity': 1,
            'yield_unit': 'sponge',
            'lines': [
                {'ingredient_id': flour['id'], 'quantity_text': '200 g', 'unit': 'g'},
                {'ingredient_id': egg['id'], 'quantity_text': '4', 'unit': None},
            ],
        },
    )
    filling = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented chantilly',
            'yield_quantity': 600,
            'yield_unit': 'g',
            'lines': [
                {'ingredient_id': cream['id'], 'quantity_text': '500 g', 'unit': 'g'},
                {'ingredient_id': sugar['id'], 'quantity_text': '100 g', 'unit': 'g'},
            ],
        },
    )
    layer = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented layer cake',
            'lines': [
                {'sub_recipe_id': sponge['id'], 'quantity_text': '2', 'unit': 'x'},
                {'sub_recipe_id': filling['id'], 'quantity_text': '300 g', 'unit': 'g'},
            ],
        },
    )
    return {'layer': layer, 'sponge': sponge, 'filling': filling, 'sugar': sugar}


def sub_lines(client, layer_id, factor):
    """Each sub-recipe's factor and its lines' quantities, in the cake scaled by `factor`."""
    tree = get(client, f'/api/recipes/{layer_id}/scaled', factor=factor)
    return [(sub['factor'], [line['quantity'] for line in sub['recipe']['lines']]) for sub in tree['sub_recipes']]


BEFORE = [
    # x1.5: sponge 2 x 1.5 = 3 → 600 g flour, 12 eggs; cream 300 g x 1.5 = 450 g of 600 g = 0.75 → 375 g, 75 g.
    (pytest.approx(3), [pytest.approx(600), pytest.approx(12)]),
    (pytest.approx(0.75), [pytest.approx(375), pytest.approx(75)]),
]


def test_an_amount_edited_in_a_sub_recipe_reaches_the_cake_unsaved(client, cake):
    sponge = cake['sponge']
    assert sub_lines(client, cake['layer']['id'], 1.5) == BEFORE
    put(client, f'/api/recipes/{sponge["id"]}', edit_line(sponge, sponge['lines'][0]['id'], quantity_text='240 g'))
    # x1.5: 240 g x 3 = 720 g flour.
    assert sub_lines(client, cake['layer']['id'], 1.5)[0] == (pytest.approx(3), [pytest.approx(720), pytest.approx(12)])
    # The shopping list for the cake, x1.5, as entered: 720 g flour, 12 eggs, 375 g cream, 75 g sugar.
    shopping = get(client, f'/api/recipes/{cake["layer"]["id"]}/shopping-list', factor=1.5, units='as_entered')
    totals = {item['name']: [t['text'] for t in item['required']['totals']] for item in shopping['items']}
    assert totals == {
        'Test cake flour': ['720 g'],
        'Test double cream': ['375 g'],
        'Test duck egg': ['12'],
        'Test icing sugar': ['75 g'],
    }
    assert get(client, f'/api/recipes/{cake["layer"]["id"]}')['revision'] == cake['layer']['revision']


def test_a_sub_recipes_new_yield_changes_the_share_the_cake_takes(client, cake):
    filling = cake['filling']
    assert sub_lines(client, cake['layer']['id'], 1.5) == BEFORE
    # The cream now yields 750 g from the same lines: 300 g of it is 0.4, and x1.5 is 0.6 → 300 g cream, 60 g sugar.
    put(client, f'/api/recipes/{filling["id"]}', replace_body(filling, yield_quantity=750))
    assert get(client, f'/api/recipes/{cake["layer"]["id"]}')['revision'] == cake['layer']['revision']
    assert sub_lines(client, cake['layer']['id'], 1.5)[1] == (
        pytest.approx(0.6),
        [pytest.approx(300), pytest.approx(60)],
    )


def test_a_yield_edit_that_would_change_what_a_batch_means_is_refused_until_the_line_is_fixed(client):
    # The curd makes 2 batches from 100 g of juice, so the tart's "1 batch" is half of it: 50 g.
    juice = ingredient(client, 'Test yuzu juice')
    curd = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented yuzu curd',
            'yield_quantity': 2,
            'yield_unit': 'batches',
            'lines': [{'ingredient_id': juice['id'], 'quantity_text': '100 g', 'unit': 'g'}],
        },
    )
    tart = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented yuzu tart',
            'lines': [{'sub_recipe_id': curd['id'], 'quantity_text': '1 batch', 'unit': 'batch'}],
        },
    )
    half = [(pytest.approx(0.5), [pytest.approx(50)])]
    assert sub_lines(client, tart['id'], 1) == half

    # As "24 cookies" the same line would read as one whole curd, 100 g: refused, naming the tart, nothing saved.
    in_cookies = replace_body(curd, yield_quantity=24, yield_unit='cookies')
    refused = put(client, f'/api/recipes/{curd["id"]}', in_cookies, status=409)
    assert refused == {
        'detail': "'Invented yuzu tart' takes an amount of 'Invented yuzu curd' that would not mean the same with its "
        'new yield; change that recipe first (a multiple, unit "x", works with any yield)'
    }
    unchanged = get(client, f'/api/recipes/{curd["id"]}')
    assert (unchanged['yield_quantity'], unchanged['yield_unit'], unchanged['revision']) == (2, 'batches', 1)
    assert sub_lines(client, tart['id'], 1) == half

    # The cook says half a curd as a multiple; the yield edit then goes through and the tart takes the same 50 g.
    put(
        client,
        f'/api/recipes/{tart["id"]}',
        edit_line(tart, tart['lines'][0]['id'], quantity_text='0.5', unit='x'),
    )
    put(client, f'/api/recipes/{curd["id"]}', in_cookies)
    assert sub_lines(client, tart['id'], 1) == half


@pytest.mark.parametrize(
    ('old', 'line', 'new', 'factor'),
    [
        ((1, 'batch'), ('1 batch', 'batch'), (24, 'cookies'), 1),  # 1 of 1 batch, then 1 x the recipe
        ((1, 'batch'), ('2 batches', 'batches'), (1, 'kg'), 2),  # 2 of 1 batch, then 2 x
        ((1, 'recipe'), ('1 recipe', 'recipe'), (None, None), 1),
    ],
)
def test_a_yield_edit_after_which_a_batch_is_as_much_as_before_is_saved(client, old, line, new, factor):
    juice = ingredient(client, 'Test yuzu juice')
    curd = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented yuzu curd',
            'yield_quantity': old[0],
            'yield_unit': old[1],
            'lines': [{'ingredient_id': juice['id'], 'quantity_text': '100 g', 'unit': 'g'}],
        },
    )
    tart = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented yuzu tart',
            'lines': [{'sub_recipe_id': curd['id'], 'quantity_text': line[0], 'unit': line[1]}],
        },
    )
    taken = [(pytest.approx(factor), [pytest.approx(100 * factor)])]
    assert sub_lines(client, tart['id'], 1) == taken

    path = f'/api/recipes/{curd["id"]}'
    curd = put(client, path, replace_body(curd, yield_quantity=new[0], yield_unit=new[1]))
    assert (curd['yield_quantity'], curd['yield_unit']) == new
    assert sub_lines(client, tart['id'], 1) == taken

    # Two of the line's word would halve what the tart takes: refused, and nothing changes.
    refused = put(client, path, replace_body(curd, yield_quantity=2, yield_unit=old[1]), status=409)
    assert "'Invented yuzu tart' takes an amount" in refused['detail']
    assert sub_lines(client, tart['id'], 1) == taken


def test_search_follows_a_renamed_sub_recipe_and_a_new_alias(client, cake):
    # The cake is found by an ingredient in its sub-recipe, and by its alias.
    # Both match in the ingredients column; their order is search's ranking, not what this flow checks.
    assert sorted(search(client, 'zuckerstaub')) == [('Invented chantilly', None), ('Invented layer cake', None)]
    # Rename the cream: the cake is found by its sub-recipe's new title (design doc, Search: "each sub-recipe's
    # title"), the cream first, by its own title; by the old one, neither.
    put(client, f'/api/recipes/{cake["filling"]["id"]}', replace_body(cake['filling'], title='Invented whipped cream'))
    assert search(client, 'chantilly') == []
    assert search(client, 'whipped') == [('Invented whipped cream', None), ('Invented layer cake', None)]
    # The icing sugar learns an alias: both recipes are found by it, with no save of either.
    sugar = get(client, f'/api/ingredients/{cake["sugar"]["id"]}')
    body = {key: value for key, value in sugar.items() if key != 'id'} | {'aliases': ['zuckerstaub', 'sucreglas']}
    put(client, f'/api/ingredients/{sugar["id"]}', body)
    assert sorted(search(client, 'sucreglas')) == [('Invented layer cake', None), ('Invented whipped cream', None)]
    # Deleting the cake takes its hit away; the cream is still found.
    assert client.delete(f'/api/recipes/{cake["layer"]["id"]}').status_code == 204
    assert search(client, 'sucreglas') == [('Invented whipped cream', None)]


@pytest.fixture
def torte(client):
    """A torte covered with the "Zesty" variant of a ganache, a party box holding the torte, and the plain ganache's
    other variant, "Smoky", which nothing uses yet."""
    line = {'ingredient_id': FLOUR, 'quantity_text': '10 g', 'unit': 'g'}
    ganache = post(client, '/api/recipes', {'title': 'Invented ganache', 'lines': [line]})
    path = f'/api/recipes/{ganache["id"]}/variants'
    zesty, smoky = (post(client, path, {'name': name, 'operations': []}) for name in ('Zesty', 'Smoky'))
    covering = {'sub_recipe_id': ganache['id'], 'quantity_text': '1', 'unit': 'x'}
    cake = post(
        client,
        '/api/recipes',
        {'title': 'Invented torte', 'lines': [covering | {'sub_recipe_variant_id': zesty['id']}]},
    )
    held = {'sub_recipe_id': cake['id'], 'quantity_text': '1', 'unit': 'x'}
    post(client, '/api/recipes', {'title': 'Invented party box', 'lines': [held]})
    return {'torte': cake, 'variants': path, 'zesty': zesty, 'smoky': smoky}


ZESTY = ('Invented ganache', 'Zesty')
SMOKY = ('Invented ganache', 'Smoky')
TORTE = ('Invented torte', None)
BOX = ('Invented party box', None)


def test_search_finds_a_recipe_by_the_variant_its_line_uses(client, torte):
    # The variant itself first, by its own name; then what holds it, at any depth, in the ranking's order.
    hits = search(client, 'zesty')
    assert (hits[0], set(hits[1:]), len(hits)) == (ZESTY, {TORTE, BOX}, 3)
    # Both names at once, as the recipe page writes the line: "Invented ganache (Zesty)".
    assert set(search(client, 'ganache (zesty)')) == {ZESTY, TORTE, BOX}
    # A variant nothing uses finds only itself.
    assert search(client, 'smoky') == [SMOKY]


def test_search_follows_a_sub_recipe_variant_renamed_switched_and_deleted(client, torte):
    # Renamed, with no save of the torte.
    zesty = f'{torte["variants"]}/{torte["zesty"]["id"]}'
    put(client, zesty, {'name': 'Tangy', 'operations': []})
    assert search(client, 'zesty') == []
    assert set(search(client, 'tangy')) == {('Invented ganache', 'Tangy'), TORTE, BOX}

    # The torte's line takes the other variant.
    cake, [line] = torte['torte'], torte['torte']['lines']
    cake = put(
        client, f'/api/recipes/{cake["id"]}', edit_line(cake, line['id'], sub_recipe_variant_id=torte['smoky']['id'])
    )
    assert search(client, 'tangy') == [('Invented ganache', 'Tangy')]
    assert set(search(client, 'smoky')) == {SMOKY, TORTE, BOX}

    # In use it cannot be deleted; once the line takes the plain ganache it can, and nothing is found by its name.
    smoky = f'{torte["variants"]}/{torte["smoky"]["id"]}'
    assert client.delete(smoky).status_code == 409
    assert set(search(client, 'smoky')) == {SMOKY, TORTE, BOX}
    put(client, f'/api/recipes/{cake["id"]}', edit_line(cake, line['id'], sub_recipe_variant_id=None))
    assert search(client, 'smoky') == [SMOKY]
    assert client.delete(smoky).status_code == 204
    assert search(client, 'smoky') == []
    assert set(search(client, 'ganache')) == {('Invented ganache', None), ('Invented ganache', 'Tangy'), TORTE, BOX}


def test_search_reads_the_sub_recipe_variant_a_patch_switches_to(client, torte):
    [line] = torte['torte']['lines']
    path = f'/api/recipes/{torte["torte"]["id"]}/variants'
    switch = {'op': 'switch_sub_variant', 'line_id': line['id'], 'variant_id': torte['smoky']['id']}
    campfire = post(client, path, {'name': 'Campfire', 'operations': [switch]})
    # The torte's own variant is covered with the smoky ganache, not the zesty one its base has.
    assert set(search(client, 'smoky')) == {SMOKY, ('Invented torte', 'Campfire')}
    assert set(search(client, 'zesty')) == {ZESTY, TORTE, BOX}
    # Back to the plain ganache: found by neither name.
    put(client, f'{path}/{campfire["id"]}', {'name': 'Campfire', 'operations': [switch | {'variant_id': None}]})
    assert search(client, 'smoky') == [SMOKY]
    assert set(search(client, 'zesty')) == {ZESTY, TORTE, BOX}


def test_an_imported_library_is_found_by_its_sub_recipe_variants(client, torte, tmp_path):
    exported = client.get('/api/export')
    assert exported.status_code == 200, exported.text
    with TestClient(create_app(data_dir=tmp_path / 'fresh')) as fresh:
        files = {'file': ('export.zip', exported.content, 'application/zip')}
        response = fresh.post('/api/export/import', files=files)
        assert response.status_code == 201, response.text
        assert set(search(fresh, 'zesty')) == {ZESTY, TORTE, BOX}


def test_a_library_indexed_by_0_7_1_is_found_by_its_sub_recipe_variants_after_an_upgrade(client, torte, data_dir):
    # As 0.7.1 (build 5) left the index: what holds the ganache has its title and its flour, no variant's name.
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    conn.execute("UPDATE resolved_recipe SET search_ingredients = replace(search_ingredients, 'zesty', '')")
    conn.execute('UPDATE resolved_meta SET build_version = 5')
    conn.close()
    assert search(client, 'zesty') == [ZESTY]

    with TestClient(create_app(data_dir=data_dir)) as upgraded:
        assert set(search(upgraded, 'zesty')) == {ZESTY, TORTE, BOX}


def test_a_line_in_the_singular_takes_its_share_of_a_plural_yield(client):
    # 24 cookies take 480 g of oats, so a trifle's "6 cookie" is a quarter of them: 120 g.
    oats = ingredient(client, 'Test oat flakes')
    cookies = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented oat cookies',
            'yield_quantity': 24,
            'yield_unit': 'cookies',
            'lines': [{'ingredient_id': oats['id'], 'quantity_text': '480 g', 'unit': 'g'}],
        },
    )
    trifle = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented cookie trifle',
            'lines': [{'sub_recipe_id': cookies['id'], 'quantity_text': '6', 'unit': 'cookie'}],
        },
    )
    line = get(client, f'/api/recipes/{trifle["id"]}')['lines'][0]
    assert (line['quantity'], line['unit'], line['sub_recipe_factor']) == (6, 'cookie', 0.25)
    view = get(client, f'/api/recipes/{trifle["id"]}/view', factor=1.25)
    # x1.25: 7.5 cookies, a share of the batch and so no count to flag; 0.3125 of the batch, 150 g of oats.
    assert view['lines'][0]['flags'] == []
    assert view['lines'][0]['sub_recipe']['factor'] == 0.3125
    assert view['lines'][0]['sub_recipe']['lines'][0]['text'] == '150 g'
    shopping = get(client, f'/api/recipes/{trifle["id"]}/shopping-list')
    assert [[t['text'] for t in item['required']['totals']] for item in shopping['items']] == [['120 g']]
    assert shopping['flagged'] == []
    # The yield renamed to the singular is the same yield; one in jars is not, and is refused as before.
    put(client, f'/api/recipes/{cookies["id"]}', replace_body(cookies, yield_unit='cookie'))
    assert get(client, f'/api/recipes/{trifle["id"]}')['lines'][0]['sub_recipe_factor'] == 0.25
    refused = client.put(f'/api/recipes/{cookies["id"]}', json=replace_body(cookies, yield_unit='jars'))
    assert refused.status_code == 409
