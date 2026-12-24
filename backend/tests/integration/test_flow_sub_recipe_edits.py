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


# ---- a weight is taken from the main yield, the measured weight or an extra yield (#407) ----


def weighed_dough(client, **fields):
    """An invented dough of 480 g of flour."""
    flour = ingredient(client, 'Test spelt flour')
    line = {'ingredient_id': flour['id'], 'quantity_text': '480 g', 'unit': 'g'}
    return post(client, '/api/recipes', {'title': 'Invented dough', 'lines': [line], **fields})


def pie_of(client, dough, grams, variant_id=None):
    line = {'sub_recipe_id': dough['id'], 'quantity_text': grams, 'unit': 'g', 'sub_recipe_variant_id': variant_id}
    return post(client, '/api/recipes', {'title': 'Invented pie', 'lines': [line]})


def taken(client, recipe):
    """How much of the dough the recipe takes: its line's factor, and the flour to shop for."""
    [line] = get(client, f'/api/recipes/{recipe["id"]}')['lines']
    shopping = get(client, f'/api/recipes/{recipe["id"]}/shopping-list')
    [[total]] = [item['required']['totals'] for item in shopping['items']]
    return pytest.approx(line['sub_recipe_factor']), total['text']


IN_GRAMS = {'yield_quantity': 500, 'yield_unit': 'g'}
IN_LAYERS = {'yield_quantity': 2, 'yield_unit': 'layers'}


FROM_YIELD = 'counted as 500 g (its yield) and would count as 1000 g (its measured weight). A measured weight of 500 g'
TO_YIELD = 'counted as 1000 g (its measured weight) and would count as 500 g (its yield). A yield of 1000 g'


@pytest.mark.parametrize(
    ('before', 'after', 'takes', 'changed', 'why', 'keeping'),
    [
        # 250 g of the 500 g yield is half, 240 g of flour; of the 1000 g measured weight it would be a quarter, 120 g.
        (IN_GRAMS, IN_LAYERS, (0.5, '240 g'), 'yield', FROM_YIELD, IN_LAYERS | {'measured_weight_g': 500}),
        # And back: a quarter would become half.
        (IN_LAYERS, IN_GRAMS, (0.25, '120 g'), 'yield', TO_YIELD, IN_GRAMS | {'yield_quantity': 1000}),
        # The measured weight cleared in the same edit, its line left to the new yield.
        (
            IN_LAYERS,
            IN_GRAMS | {'measured_weight_g': None},
            (0.25, '120 g'),
            'yield and measured weight',
            TO_YIELD,
            {'yield_quantity': 1000, 'yield_unit': 'g', 'measured_weight_g': None},
        ),
        (
            IN_LAYERS,
            {'measured_weight_g': None, 'extra_yields': [{'quantity': 500, 'unit': 'g'}]},
            (0.25, '120 g'),
            'extra yields and measured weight',
            TO_YIELD,
            {'measured_weight_g': None, 'extra_yields': [{'quantity': 1000, 'unit': 'g'}]},
        ),
    ],
)
def test_a_yield_edit_that_moves_a_weight_to_or_from_the_stored_measured_weight_is_refused(
    client, before, after, takes, changed, why, keeping
):
    dough = weighed_dough(client, **before, measured_weight_g=1000)
    pie = pie_of(client, dough, '250 g')
    assert taken(client, pie) == takes

    path = f'/api/recipes/{dough["id"]}'
    refused = put(client, path, replace_body(dough, **after), status=409)
    assert refused['detail'] == (
        "'Invented pie' takes an amount of 'Invented dough' that would not mean the same with its new "
        f'{changed}: '
        f'the whole recipe {why} keeps the amounts; or change that recipe first (a multiple, unit "x", works with any '
        'yield)'
    )
    assert get(client, path)['revision'] == dough['revision']
    assert taken(client, pie) == takes

    # The weight the message names keeps the amounts, so that edit is saved; then back, for the other way.
    put(client, path, replace_body(dough, **keeping))
    assert taken(client, pie) == takes
    put(client, path, replace_body(dough, extra_yields=[]))

    # The line asked for as a multiple instead, the edit goes through and the pie takes as much as before.
    factor, _ = takes
    [line] = pie['lines']
    put(client, f'/api/recipes/{pie["id"]}', edit_line(pie, line['id'], quantity_text=str(factor), unit='x'))
    put(client, path, replace_body(dough, **after))
    assert taken(client, pie) == takes


@pytest.mark.parametrize(
    ('before', 'after', 'takes'),
    [
        # Measured at what it yields, so 250 g is half of it either way.
        (IN_GRAMS | {'measured_weight_g': 500}, IN_LAYERS, (0.5, '240 g')),
        (IN_LAYERS | {'measured_weight_g': 1000}, {'yield_quantity': 1, 'yield_unit': 'kg'}, (0.25, '120 g')),
        # The cook's own new number for what the line is taken from: 250 of 600 is 5/12, 200 g of 480 g.
        (IN_GRAMS | {'measured_weight_g': 1000}, {'yield_quantity': 600}, (5 / 12, '200 g')),
        (IN_LAYERS | {'measured_weight_g': 1000}, {'measured_weight_g': 600}, (5 / 12, '200 g')),
        # A weight the line is not taken from, set, changed or cleared.
        (IN_GRAMS, {'measured_weight_g': 1000}, (0.5, '240 g')),
        (IN_GRAMS | {'measured_weight_g': 1000}, {'measured_weight_g': 800}, (0.5, '240 g')),
        (IN_GRAMS | {'measured_weight_g': 1000}, {'measured_weight_g': None}, (0.5, '240 g')),
        # The yield's words, with the weight the line is taken from left alone.
        (IN_LAYERS | {'measured_weight_g': 1000}, {'yield_quantity': 12, 'yield_unit': 'slices'}, (0.25, '120 g')),
        # First weighed as its yield stops being a weight: that number is the cook's own.
        (IN_GRAMS, IN_LAYERS | {'measured_weight_g': 1000}, (0.25, '120 g')),
    ],
)
def test_an_edit_that_leaves_a_weight_where_it_was_taken_from_is_saved(client, before, after, takes):
    dough = weighed_dough(client, **before)
    pie = pie_of(client, dough, '250 g')
    put(client, f'/api/recipes/{dough["id"]}', replace_body(dough, **after))
    assert taken(client, pie) == takes


@pytest.mark.parametrize(
    ('made', 'measured', 'line', 'status', 'takes'),
    [
        # 1 lb is 453.59 g, so 8 oz of it is half; of 454 g, 226.8 g is 0.49955: the scale's rounding, 239.8 g of flour.
        ((1, 'lb'), 454, ('8 oz', 'oz'), 200, (226.796 / 454, '240 g')),
        # 250 g of 505 g is 0.49505, 0.99% less than half: 237.6 g of the 480 g. Of 506 g, 1.19% less: refused.
        ((500, 'g'), 505, ('250 g', 'g'), 200, (250 / 505, '238 g')),
        ((500, 'g'), 506, ('250 g', 'g'), 409, (0.5, '240 g')),
        ((500, 'g'), 496, ('250 g', 'g'), 200, (250 / 496, '242 g')),  # 0.8% more: 241.9 g
        ((500, 'g'), 494, ('250 g', 'g'), 409, (0.5, '240 g')),
    ],
)
def test_a_yield_and_a_measured_weight_within_a_scales_rounding_are_one_weight(
    client, made, measured, line, status, takes
):
    dough = weighed_dough(client, yield_quantity=made[0], yield_unit=made[1], measured_weight_g=measured)
    body = {'sub_recipe_id': dough['id'], 'quantity_text': line[0], 'unit': line[1]}
    pie = post(client, '/api/recipes', {'title': 'Invented pie', 'lines': [body]})
    assert taken(client, pie) == (0.5, '240 g')
    put(client, f'/api/recipes/{dough["id"]}', replace_body(dough, **IN_LAYERS), status=status)
    assert taken(client, pie) == (pytest.approx(takes[0], rel=1e-5), takes[1])


def weighing(name, grams):
    return {'name': name, 'operations': [{'op': 'set_meta', 'measured_weight_g': grams}]}


def test_no_weight_is_suggested_that_the_variant_a_line_takes_would_not_follow(client):
    # 250 g of the 500 g yield is half. The variant's own 1000 g stays whatever the recipe's is: a quarter.
    dough = weighed_dough(client, **IN_GRAMS, measured_weight_g=1000)
    path = f'/api/recipes/{dough["id"]}'
    variant = post(client, f'{path}/variants', weighing('Rye', 1000))
    pie = pie_of(client, dough, '250 g', variant['id'])
    refused = put(client, path, replace_body(dough, **IN_LAYERS), status=409)
    assert refused['detail'] == (
        "'Invented pie' takes an amount of 'Invented dough' that would not mean the same with its new yield: the whole "
        "recipe counted as 500 g (its yield) and would count as 1000 g (the variant's measured weight). Change that "
        'recipe first (a multiple, unit "x", works with any yield)'
    )
    put(client, path, replace_body(dough, **IN_LAYERS, measured_weight_g=500), status=409)
    assert taken(client, pie) == (0.5, '240 g')


def test_no_weight_is_suggested_when_no_one_weight_keeps_every_amount(client):
    # 250 g is half of the recipe, weighed at 500 g, and a quarter of its variant, weighed at 1000 g.
    dough = weighed_dough(client, **IN_LAYERS, measured_weight_g=500)
    path = f'/api/recipes/{dough["id"]}'
    variant = post(client, f'{path}/variants', weighing('Rye', 1000))
    of_base = pie_of(client, dough, '250 g')
    line = {'sub_recipe_id': dough['id'], 'quantity_text': '250 g', 'unit': 'g', 'sub_recipe_variant_id': variant['id']}
    of_variant = post(client, '/api/recipes', {'title': 'Invented rye pie', 'lines': [line]})
    for grams, refused_title, cause in (
        (500, 'Invented rye pie', "1000 g (the variant's measured weight) and would count as 500 g (its yield)"),
        (1000, 'Invented pie', '500 g (its measured weight) and would count as 1000 g (its yield)'),
    ):
        refused = put(client, path, replace_body(dough, yield_quantity=grams, yield_unit='g'), status=409)
        assert refused['detail'] == (
            f"'{refused_title}' takes an amount of 'Invented dough' that would not mean the same with its new yield: "
            f'the whole recipe counted as {cause}. Change that recipe first (a multiple, unit "x", works with any '
            'yield)'
        )
    assert (taken(client, of_base), taken(client, of_variant)) == ((0.5, '240 g'), (0.25, '120 g'))


@pytest.mark.parametrize(
    ('base_grams', 'status', 'takes'),
    [
        # 300 g of the variant's 1000 g is 0.3; of 1004 g 0.2988, 143.4 g of flour; of 1010 g 0.99% less, 142.6 g.
        (1004, 200, (300 / 1004, '143 g')),
        (1010, 200, (300 / 1010, '143 g')),
        (1011, 409, (0.3, '144 g')),  # 1.09% less
        (992, 200, (300 / 992, '145 g')),  # 0.8% more: 145.2 g
        (989, 409, (0.3, '144 g')),  # 1.1% more
    ],
)
def test_a_variants_weight_cleared_onto_the_bases_within_a_scales_rounding_is_saved(client, base_grams, status, takes):
    dough = weighed_dough(client, **IN_LAYERS, measured_weight_g=base_grams)
    variants = f'/api/recipes/{dough["id"]}/variants'
    variant = post(client, variants, weighing('Rye', 1000))
    pie = pie_of(client, dough, '300 g', variant['id'])
    assert taken(client, pie) == (0.3, '144 g')
    put(client, f'{variants}/{variant["id"]}', {'name': 'Rye', 'operations': []}, status=status)
    assert taken(client, pie) == takes


def test_clearing_a_variants_own_weight_is_refused_when_its_bases_would_change_what_a_line_takes(client):
    # 300 g of the variant's own 1000 g is 0.3 of it, 144 g of flour; of the base's 800 g it is 0.375, 180 g.
    dough = weighed_dough(client, **IN_LAYERS, measured_weight_g=800)
    variants = f'/api/recipes/{dough["id"]}/variants'

    def body(**weight):
        return {'name': 'Weighed', 'operations': [{'op': 'set_meta', 'complexity': 3, **weight}]}

    weighed = post(client, variants, body(measured_weight_g=1000))
    pie = pie_of(client, dough, '300 g', weighed['id'])
    assert taken(client, pie) == (0.3, '144 g')
    refused = put(client, f'{variants}/{weighed["id"]}', body(), status=409)
    assert refused['detail'] == (
        "'Invented pie' takes an amount of variant 'Weighed' of 'Invented dough' that would not mean the same with its "
        "new measured weight: the whole recipe counted as 1000 g (the variant's measured weight) and would count as "
        '800 g (the original '
        "recipe's measured weight). A measured weight of 1000 g keeps the amounts; or change that recipe first "
        '(a multiple, unit "x", works with any yield)'
    )
    assert taken(client, pie) == (0.3, '144 g')
    # Another number typed is the cook's own: 300 of 1200 is a quarter. Then the base's, so clearing changes nothing;
    # and one typed where there was none of its own.
    put(client, f'{variants}/{weighed["id"]}', body(measured_weight_g=1200))
    assert taken(client, pie) == (0.25, '120 g')
    put(client, f'{variants}/{weighed["id"]}', body(measured_weight_g=800))
    put(client, f'{variants}/{weighed["id"]}', body())
    assert taken(client, pie) == (0.375, '180 g')
    put(client, f'{variants}/{weighed["id"]}', body(measured_weight_g=1200))
    assert taken(client, pie) == (0.25, '120 g')


def test_a_variants_weight_set_or_cleared_beside_an_extra_weight_is_refused_when_it_changes_what_a_line_takes(client):
    # 300 g of the variant weighed at 1000 g is 0.3 of it, 144 g of flour; of the 900 g extra yield, 1/3, 160 g.
    dough = weighed_dough(client, **IN_LAYERS, extra_yields=[{'quantity': 900, 'unit': 'g'}])
    variants = f'/api/recipes/{dough["id"]}/variants'

    def body(name, **weight):
        return {'name': name, 'operations': [{'op': 'set_meta', 'complexity': 3, **weight}]}

    weighed = post(client, variants, body('Weighed', measured_weight_g=1000))
    plain = post(client, variants, body('Plain'))
    pie = pie_of(client, dough, '300 g', weighed['id'])
    assert taken(client, pie) == (0.3, '144 g')

    refused = put(client, f'{variants}/{weighed["id"]}', body('Weighed'), status=409)
    assert refused['detail'] == (
        "'Invented pie' takes an amount of variant 'Weighed' of 'Invented dough' that would not mean the same with its "
        "new measured weight: the whole recipe counted as 1000 g (the variant's measured weight) and would count as "
        '900 g (its '
        'yield). A measured weight of 1000 g keeps the amounts; or change that recipe first (a multiple, unit "x", '
        'works with any yield)'
    )
    assert taken(client, pie) == (0.3, '144 g')
    # Another weight is the cook's own new number: 300 of 1200 is a quarter. Then 900 g, as the extra yield says, so
    # clearing it changes nothing: 1/3 both times.
    put(client, f'{variants}/{weighed["id"]}', body('Weighed', measured_weight_g=1200))
    assert taken(client, pie) == (0.25, '120 g')
    put(client, f'{variants}/{weighed["id"]}', body('Weighed', measured_weight_g=900))
    put(client, f'{variants}/{weighed["id"]}', body('Weighed'))
    assert taken(client, pie) == (pytest.approx(1 / 3), '160 g')

    # The other way: a weight set on the variant a line takes a third of.
    [line] = pie['lines']
    put(client, f'/api/recipes/{pie["id"]}', edit_line(pie, line['id'], sub_recipe_variant_id=plain['id']))
    assert taken(client, pie) == (pytest.approx(1 / 3), '160 g')
    put(client, f'{variants}/{plain["id"]}', body('Plain', measured_weight_g=1000), status=409)
    assert taken(client, pie) == (pytest.approx(1 / 3), '160 g')
    put(client, f'{variants}/{plain["id"]}', body('Plain', measured_weight_g=900))
    # An edit that leaves the weight alone is never held up.
    renamed = put(client, f'{variants}/{plain["id"]}', body('Plainer', measured_weight_g=900))
    assert renamed['name'] == 'Plainer'


def test_a_library_holding_both_weights_is_imported_and_edited_as_before(client, tmp_path):
    """A variant's weight beside an extra yield by weight, stored before the check, is imported and saved as it is."""
    dough = weighed_dough(client, **IN_LAYERS, extra_yields=[{'quantity': 900, 'unit': 'g'}])
    operations = [{'op': 'set_meta', 'measured_weight_g': 1000}]
    variants = f'/api/recipes/{dough["id"]}/variants'
    weighed = post(client, variants, {'name': 'Weighed', 'operations': operations})
    pie = pie_of(client, dough, '300 g', weighed['id'])
    exported = client.get('/api/export')
    assert exported.status_code == 200

    with TestClient(create_app(data_dir=tmp_path / 'restored')) as fresh:
        file = {'file': ('export.zip', exported.content, 'application/zip')}
        assert fresh.post('/api/export/import', files=file).status_code == 201
        assert taken(fresh, pie) == (0.3, '144 g')
        stored = get(fresh, f'/api/recipes/{dough["id"]}')
        extras = [{'quantity': 900, 'unit': 'g'}]
        put(fresh, f'/api/recipes/{dough["id"]}', replace_body(stored, title='Renamed dough', extra_yields=extras))
        put(fresh, f'{variants}/{weighed["id"]}', {'name': 'Heavier', 'operations': operations})
        assert taken(fresh, pie) == (0.3, '144 g')
