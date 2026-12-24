"""Extra yields (#257) through the recipe API, the scaled endpoint, the view, variants and the shopping list.

State is built through the API with invented recipes: a vanilla buttercream that makes 1 batch, or 6 cups, or enough
to frost 30 cupcakes, and a vanilla cake batter that makes 2 layers (8″ round) or 18 cupcakes (muffin tin). Every
expected value is worked out by hand in a comment next to it.
"""

import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from helpers import post

from recipeasy.main import create_app

CREAM_YIELDS = [
    {'quantity': 6, 'unit': 'cups', 'note': None, 'tin': None},
    {'quantity': 30, 'unit': 'cupcakes', 'note': 'to frost', 'tin': None},
]


def put_body(recipe, **changes):
    """A full PUT body for a stored recipe, its lines kept by id; no steps or tags. Extra yields left out."""
    keys = (
        'title',
        'description',
        'yield_quantity',
        'yield_unit',
        'yield_label',
        'work_time_s',
        'total_time_s',
        'complexity',
        'tin_size',
        'servings_low',
        'servings_high',
        'measured_weight_g',
        'source',
        'notes',
        'region',
        'region_inferred',
    )
    line_keys = (
        'id',
        'group_label',
        'quantity_text',
        'quantity',
        'unit',
        'item_size',
        'ingredient_id',
        'sub_recipe_id',
        'sub_recipe_variant_id',
        'optional',
        'prep_note',
    )
    lines = [{key: line[key] for key in line_keys} for line in recipe['lines']]
    return {key: recipe[key] for key in keys} | {'lines': lines, 'steps': [], 'tags': []} | changes


@pytest.fixture
def butter(client):
    return post(client, '/api/ingredients', {'name': 'Sample butter', 'density_g_per_ml': 0.911})['id']


@pytest.fixture
def cream(client, butter):
    """1 batch of buttercream, or 6 cups, or 30 cupcakes (to frost): 250 g butter."""
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Sample buttercream',
            'yield_quantity': 1,
            'yield_unit': 'batch',
            'extra_yields': [
                {'quantity': 6, 'unit': 'cups'},
                {'quantity': 30, 'unit': 'cupcakes', 'note': 'to frost'},
            ],
            'lines': [{'ingredient_id': butter, 'quantity_text': '250 g', 'quantity': 250, 'unit': 'g'}],
        },
    )


@pytest.fixture
def batter(client, butter):
    """A cake batter: 2 layers (8″ round), or 18 cupcakes (muffin tin): 180 g butter."""
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Sample cake batter',
            'yield_quantity': 2,
            'yield_unit': 'layers',
            'tin_size': '8″ round',
            'extra_yields': [{'quantity': 18, 'unit': 'cupcakes', 'tin': 'muffin tin'}],
            'lines': [{'ingredient_id': butter, 'quantity_text': '180 g', 'quantity': 180, 'unit': 'g'}],
        },
    )


def cake_taking(client, cream, text, quantity, unit):
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Sample frosted cake',
            'yield_label': 'One cake',
            'lines': [{'sub_recipe_id': cream['id'], 'quantity_text': text, 'quantity': quantity, 'unit': unit}],
        },
    )


# ---- stored and read back ----


def test_extra_yields_are_stored_in_order_and_read_back(client, cream):
    assert cream['extra_yields'] == CREAM_YIELDS
    assert client.get(f'/api/recipes/{cream["id"]}').json()['extra_yields'] == CREAM_YIELDS
    (listed,) = client.get('/api/recipes').json()
    assert listed['extra_yields'] == CREAM_YIELDS


def test_a_recipe_without_extra_yields_reads_an_empty_list(client):
    recipe = post(client, '/api/recipes', {'title': 'Plain loaf', 'yield_quantity': 1, 'yield_unit': 'loaf'})
    assert recipe['extra_yields'] == []


def test_a_put_that_leaves_extra_yields_out_keeps_them(client, cream):
    # A client from before extra yields sends none: what is stored is kept, never silently erased.
    response = client.put(f'/api/recipes/{cream["id"]}', json=put_body(cream, title='Vanilla buttercream'))
    assert response.status_code == 200, response.text
    assert response.json()['extra_yields'] == CREAM_YIELDS
    assert response.json()['revision'] == 2


def test_a_put_replaces_and_clears_extra_yields(client, cream):
    swapped = [{'quantity': 30, 'unit': 'cupcakes', 'note': 'to frost', 'tin': None}, CREAM_YIELDS[0]]
    response = client.put(f'/api/recipes/{cream["id"]}', json=put_body(cream, extra_yields=swapped))
    assert response.json()['extra_yields'] == swapped
    cleared = client.put(f'/api/recipes/{cream["id"]}', json=put_body(cream, extra_yields=[])).json()
    assert cleared['extra_yields'] == []
    assert cleared['revision'] == 3


def test_a_conditional_save_of_extra_yields_is_refused_when_stale(client, cream):
    body = put_body(cream, extra_yields=[], expected_revision=1)
    assert client.put(f'/api/recipes/{cream["id"]}', json=body).status_code == 200
    stale = client.put(f'/api/recipes/{cream["id"]}', json=body)  # still expects revision 1; it is at 2
    assert stale.status_code == 409
    assert stale.json()['code'] == 'revision_changed'


@pytest.mark.parametrize(
    ('extra', 'loc'),
    [
        ({'quantity': 0, 'unit': 'cups'}, ['body', 'extra_yields', 0, 'quantity']),
        ({'quantity': 2}, ['body', 'extra_yields', 0, 'unit']),
        ({'quantity': 2, 'unit': ' '}, ['body', 'extra_yields', 0, 'unit']),
        ({'quantity': 2, 'unit': 'batches'}, ['body', 'extra_yields', 0, 'unit']),
        ({'quantity': 2, 'unit': 'cups', 'tin': ' '}, ['body', 'extra_yields', 0, 'tin']),
        ({'quantity': 2, 'unit': 'cups', 'colour': 'red'}, ['body', 'extra_yields', 0, 'colour']),
    ],
)
def test_a_bad_extra_yield_is_a_422_naming_it(client, extra, loc):
    body = {'title': 'Fig jam', 'yield_quantity': 1, 'yield_unit': 'jar', 'extra_yields': [extra]}
    response = client.post('/api/recipes', json=body)
    assert response.status_code == 422, response.text
    assert loc in [error['loc'][:4] for error in response.json()['detail']]


def test_more_than_five_extra_yields_is_a_422(client):
    extras = [{'quantity': n, 'unit': f'tray {n}'} for n in range(1, 7)]
    body = {'title': 'Fig jam', 'yield_quantity': 1, 'yield_unit': 'jar', 'extra_yields': extras}
    response = client.post('/api/recipes', json=body)
    assert response.status_code == 422
    assert ['body', 'extra_yields'] in [error['loc'] for error in response.json()['detail']]


def test_extra_yields_need_a_main_yield(client):
    response = client.post('/api/recipes', json={'title': 'Fig jam', 'extra_yields': [{'quantity': 2, 'unit': 'jars'}]})
    assert response.status_code == 422
    assert ['body', 'extra_yields'] in [error['loc'] for error in response.json()['detail']]


# ---- a sub-recipe line in an extra yield's unit ----


def test_a_line_in_an_extra_yield_unit_takes_that_share(client, cream):
    # 3 cups of a buttercream yielding 6 cups: half of it.
    cake = cake_taking(client, cream, '3 cups', 3, 'cups')
    assert cake['lines'][0]['sub_recipe_factor'] == 0.5


def test_a_line_no_yield_fits_is_refused_naming_every_yield(client, cream):
    response = client.post(
        '/api/recipes',
        json={'title': 'Cake', 'lines': [{'sub_recipe_id': cream['id'], 'quantity': 100, 'unit': 'g'}]},
    )
    assert response.status_code == 422
    (error,) = response.json()['detail']
    assert error['loc'][:4] == ['body', 'lines', 0, 'unit']
    assert '1 batch or 6 cups or 30 cupcakes' in error['msg']


def test_removing_an_extra_yield_a_line_relies_on_is_a_409(client, cream):
    cake_taking(client, cream, '3 cups', 3, 'cups')
    response = client.put(f'/api/recipes/{cream["id"]}', json=put_body(cream, extra_yields=[CREAM_YIELDS[1]]))
    assert response.status_code == 409, response.text
    assert 'Sample frosted cake' in response.json()['detail']
    assert 'extra yields' in response.json()['detail']
    # Nothing changed.
    assert client.get(f'/api/recipes/{cream["id"]}').json()['extra_yields'] == CREAM_YIELDS


def test_changing_an_extra_yield_a_line_takes_rescales_the_line(client, cream):
    # As a main yield's change does: 3 cups of a buttercream now yielding 8 cups is 3/8 of it.
    cake = cake_taking(client, cream, '3 cups', 3, 'cups')
    eight = [{'quantity': 8, 'unit': 'cups', 'note': None, 'tin': None}, CREAM_YIELDS[1]]
    response = client.put(f'/api/recipes/{cream["id"]}', json=put_body(cream, extra_yields=eight))
    assert response.status_code == 200, response.text
    assert client.get(f'/api/recipes/{cake["id"]}').json()['lines'][0]['sub_recipe_factor'] == 0.375


def test_removing_an_unused_extra_yield_is_fine(client, cream):
    cake_taking(client, cream, '3 cups', 3, 'cups')
    response = client.put(f'/api/recipes/{cream["id"]}', json=put_body(cream, extra_yields=[CREAM_YIELDS[0]]))
    assert response.status_code == 200, response.text


# ---- scaling and the view ----


def test_the_view_scales_every_yield_and_flags_them(client, batter):
    # ×1.25: 2 layers are 2.5 (flagged), 18 cupcakes 22.5 (flagged); both tins flagged.
    view = client.get(f'/api/recipes/{batter["id"]}/view', params={'factor': 1.25}).json()
    assert view['yield_text'] == '2.5 layers'
    assert view['flags'] == ['fractional_count', 'tin_size']
    assert view['extra_yields'] == [
        {
            'quantity': 22.5,
            'unit': 'cupcakes',
            'note': None,
            'tin': 'muffin tin',
            'text': '22.5 cupcakes',
            'flags': ['fractional_count', 'tin_size'],
        }
    ]


def test_the_view_unscaled_flags_nothing(client, cream):
    view = client.get(f'/api/recipes/{cream["id"]}/view').json()
    assert [(extra['text'], extra['note'], extra['flags']) for extra in view['extra_yields']] == [
        ('6 cups', None, []),
        ('30 cupcakes', 'to frost', []),
    ]


def test_scaling_to_an_extra_yield(client, batter):
    # 36 cupcakes of a batter making 18: ×2, so 4 layers and 360 g butter.
    view = client.get(f'/api/recipes/{batter["id"]}/view', params={'yield_amount': 36, 'yield_unit': 'cupcakes'})
    assert view.status_code == 200, view.text
    body = view.json()
    assert (body['factor'], body['yield_text'], body['extra_yields'][0]['text']) == (2, '4 layers', '36 cupcakes')
    assert body['lines'][0]['text'] == '360 g'


def test_scaling_to_a_target_no_yield_takes_is_a_422(client, batter):
    response = client.get(f'/api/recipes/{batter["id"]}/view', params={'yield_amount': 3, 'yield_unit': 'jars'})
    assert response.status_code == 422


def test_the_scaled_endpoint_scales_extra_yields_and_points_flags_at_them(client, batter):
    body = client.get(f'/api/recipes/{batter["id"]}/scaled', params={'factor': 1.25}).json()
    assert body['recipe']['extra_yields'][0]['quantity'] == 22.5
    flags = [(flag['target'], flag['reason'], flag['index']) for flag in body['flags']]
    assert flags == [
        ('recipe', 'fractional_count', None),
        ('recipe', 'tin_size', None),
        ('extra_yield', 'fractional_count', 0),
        ('extra_yield', 'tin_size', 0),
    ]


def test_a_cake_taking_three_cups_scales_the_buttercream_by_half(client, cream):
    # The cake ×2 takes 6 cups, the whole batch: 250 g butter, and the buttercream's yields at ×1.
    cake = cake_taking(client, cream, '3 cups', 3, 'cups')
    view = client.get(f'/api/recipes/{cake["id"]}/view', params={'factor': 2}).json()
    sub = view['lines'][0]['sub_recipe']
    assert sub['factor'] == 1
    assert sub['lines'][0]['text'] == '250 g'
    assert [extra['text'] for extra in sub['extra_yields']] == ['6 cups', '30 cupcakes']
    assert view['lines'][0]['flags'] == []
    # Unscaled, half: 125 g butter, 3 cups or 15 cupcakes.
    view = client.get(f'/api/recipes/{cake["id"]}/view').json()
    sub = view['lines'][0]['sub_recipe']
    assert (sub['factor'], sub['lines'][0]['text']) == (0.5, '125 g')
    assert [extra['text'] for extra in sub['extra_yields']] == ['3 cups', '15 cupcakes']


def test_the_shopping_list_takes_the_share(client, cream):
    # 3 cups of a 6-cup buttercream of 250 g butter: 125 g.
    cake = cake_taking(client, cream, '3 cups', 3, 'cups')
    body = client.get(f'/api/recipes/{cake["id"]}/shopping-list').json()
    (butter,) = body['items']
    assert [total['text'] for total in butter['required']['totals']] == ['125 g']
    assert body['flagged'] == []


def test_the_shopping_lists_take_a_target_in_an_extra_yield_as_the_recipe_page_does(client, batter):
    # 45 cupcakes of 18 is 2.5x: 180 g x 2.5 = 450 g of butter, and the same batch is 2 x 2.5 = 5 layers. The plain
    # batter, chosen again at 1x on the list across recipes, adds its 180 g: 630 g in all.
    path = f'/api/recipes/{batter["id"]}'
    lighter = post(client, f'{path}/variants', {'name': 'Lighter', 'operations': [{'op': 'set_meta', 'complexity': 2}]})
    target = {'yield_amount': 45, 'yield_unit': 'cupcakes'}

    view = client.get(f'{path}/view', params=target).json()
    assert view['factor'] == 2.5
    assert view['lines'][0]['text'] == '450 g'

    for page in (path, f'{path}/variants/{lighter["id"]}'):
        listed = client.get(f'{page}/shopping-list', params=target).json()
        assert [total['text'] for total in listed['items'][0]['required']['totals']] == ['450 g']
        assert (listed['factor'], listed['yield_quantity'], listed['yield_unit']) == (2.5, 5, 'layers')
        assert listed['extra_yields'] == [{'quantity': 45, 'unit': 'cupcakes'}]

    chosen = [{'recipe_id': batter['id']} | target, {'recipe_id': batter['id']}]
    combined = client.post('/api/shopping-list', json={'recipes': chosen}).json()
    assert [total['text'] for total in combined['items'][0]['required']['totals']] == ['630 g']
    assert [source['factor'] for source in combined['sources']] == [2.5, 1]
    assert [source['extra_yields'] for source in combined['sources']] == [
        [{'quantity': 45, 'unit': 'cupcakes'}],
        [{'quantity': 18, 'unit': 'cupcakes'}],
    ]


def test_a_cupcake_line_of_a_batter_with_a_cupcake_extra_yield_is_the_whole_batch(client, batter):
    tray = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample cupcake tray',
            'yield_quantity': 18,
            'yield_unit': 'cupcakes',
            'lines': [
                {'sub_recipe_id': batter['id'], 'quantity_text': '18 cupcakes', 'quantity': 18, 'unit': 'cupcakes'}
            ],
        },
    )
    assert tray['lines'][0]['sub_recipe_factor'] == 1


# ---- variants ----


def test_a_variant_inherits_its_base_extra_yields(client, cream):
    variant = post(
        client,
        f'/api/recipes/{cream["id"]}/variants',
        {'name': 'Lighter', 'operations': [{'op': 'set_meta', 'complexity': 2}]},
    )
    view = client.get(f'/api/recipes/{cream["id"]}/variants/{variant["id"]}/view', params={'factor': 2}).json()
    assert [extra['text'] for extra in view['extra_yields']] == ['12 cups', '60 cupcakes']


def test_a_variant_line_taking_an_extra_yield_amount_is_checked_and_relied_on(client, cream, butter):
    cake = post(client, '/api/recipes', {'title': 'Sample plain cake', 'yield_label': 'One cake', 'lines': []})
    body = {
        'name': 'Frosted',
        'operations': [
            {
                'op': 'add_line',
                'after_line_id': None,
                'line': {
                    'id': '0b6f2d4e-3c5a-4f7e-9a1b-2c3d4e5f6a7b',
                    'sub_recipe_id': cream['id'],
                    'quantity_text': '3 cups',
                    'quantity': 3,
                    'unit': 'cups',
                },
            }
        ],
    }
    post(client, f'/api/recipes/{cake["id"]}/variants', body)
    response = client.put(f'/api/recipes/{cream["id"]}', json=put_body(cream, extra_yields=[]))
    assert response.status_code == 409
    assert "variant 'Frosted' of 'Sample plain cake'" in response.json()['detail']


def test_a_client_from_before_extra_yields_is_told_why_it_cannot_clear_the_yield(client, cream):
    # It leaves extra_yields out (so they are kept) and clears the main yield: refused, saying what to remove.
    body = put_body(cream, yield_quantity=None, yield_unit=None)
    assert 'extra_yields' not in body
    response = client.put(f'/api/recipes/{cream["id"]}', json=body)
    assert response.status_code == 422
    assert 'remove the extra yields first' in response.text


# ---- a recipe from before singular and plural were one word: "24 cookies" beside "12 cookie" ----


@pytest.fixture
def pair(client, tmp_path):
    """Cookies (480 g flour) yielding 24 cookies, or 12 cookie, and a trifle taking "6 cookie": half of the 12."""
    cookies, trifle_id = stored_pair(client, tmp_path, (24, 'cookies'), (12, 'cookie'), taking=6)
    assert taken(client, trifle_id) == (0.5, ['240 g'])
    return cookies, trifle_id


def stored_pair(client, tmp_path, main, extra, *, taking, **fields):
    """Cookies (480 g flour) with two yields a save refuses together, and the id of a recipe taking `taking` of the
    extra one's unit. They come in as an older library would: written under another word, exported, the word changed
    in the file, and imported.
    """
    with TestClient(create_app(data_dir=tmp_path / 'source')) as source:
        flour = post(source, '/api/ingredients', {'name': 'Sample flour', 'density_g_per_ml': 0.5})['id']
        cookies = {
            'title': 'Sample cookies',
            'yield_quantity': main[0],
            'yield_unit': main[1],
            'extra_yields': [{'quantity': extra[0], 'unit': 'biscuit'}],
            'lines': [{'ingredient_id': flour, 'quantity_text': '480 g', 'quantity': 480, 'unit': 'g'}],
        } | fields
        cookies_id = post(source, '/api/recipes', cookies)['id']
        trifle_id = cake_taking(source, {'id': cookies_id}, str(taking), taking, 'biscuit')['id']
        exported = source.get('/api/export').content
    changed = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(exported)) as old, zipfile.ZipFile(changed, 'w') as new:
        for name in old.namelist():
            data = old.read(name)
            if name == 'recipeasy.json':
                data = data.replace(b'"biscuit"', f'"{extra[1]}"'.encode())
            new.writestr(name, data)
    response = client.post('/api/export/import', files={'file': ('export.zip', changed.getvalue(), 'application/zip')})
    assert response.status_code == 201, response.text
    return client.get(f'/api/recipes/{cookies_id}').json(), trifle_id


def taken(client, recipe_id):
    """How much of its one sub-recipe the recipe takes, and what its shopping list needs."""
    (item,) = client.get(f'/api/recipes/{recipe_id}/shopping-list').json()['items']
    line = client.get(f'/api/recipes/{recipe_id}').json()['lines'][0]
    return line['sub_recipe_factor'], [total['text'] for total in item['required']['totals']]


COOKIE = {'quantity': 12, 'unit': 'cookie', 'note': None, 'tin': None}


@pytest.mark.parametrize(
    'changes',
    [
        {'extra_yields': []},
        {'extra_yields': [COOKIE | {'unit': 'big cookie'}]},
        # The main yield takes over the word, but not the 12: 6 of 24 would be a quarter.
        {'yield_unit': 'cookie', 'extra_yields': []},
    ],
)
def test_an_edit_of_a_yield_pair_that_would_halve_a_line_is_refused(client, pair, changes):
    cookies, trifle_id = pair
    response = client.put(f'/api/recipes/{cookies["id"]}', json=put_body(cookies, **changes))
    assert response.status_code == 409, response.text
    assert 'Sample frosted cake' in response.json()['detail']
    assert taken(client, trifle_id) == (0.5, ['240 g'])


def test_the_yield_a_line_takes_can_become_the_main_one(client, pair):
    cookies, trifle_id = pair
    body = put_body(cookies, yield_quantity=12, yield_unit='cookie', extra_yields=[])
    response = client.put(f'/api/recipes/{cookies["id"]}', json=body)
    assert response.status_code == 200, response.text
    assert taken(client, trifle_id) == (0.5, ['240 g'])


def test_a_yield_pair_can_go_once_the_line_no_longer_needs_it(client, pair):
    cookies, trifle_id = pair
    trifle = client.get(f'/api/recipes/{trifle_id}').json()
    trifle['lines'][0] |= {'quantity': 0.5, 'quantity_text': '0.5', 'unit': 'x'}
    assert client.put(f'/api/recipes/{trifle_id}', json=put_body(trifle)).status_code == 200
    response = client.put(f'/api/recipes/{cookies["id"]}', json=put_body(cookies, extra_yields=[]))
    assert response.status_code == 200, response.text
    assert taken(client, trifle_id) == (0.5, ['240 g'])


def test_an_edit_that_leaves_a_stored_yield_pair_alone_is_saved(client, pair):
    cookies, trifle_id = pair
    tray = {'quantity': 1, 'unit': 'tray', 'note': None, 'tin': None}
    body = put_body(cookies, title='Sample oat cookies', extra_yields=[COOKIE, tray])
    response = client.put(f'/api/recipes/{cookies["id"]}', json=body)
    assert response.status_code == 200, response.text
    assert response.json()['extra_yields'] == [COOKIE, tray]
    assert taken(client, trifle_id) == (0.5, ['240 g'])


@pytest.mark.parametrize(
    'changes',
    [
        {'yield_quantity': 30, 'extra_yields': [COOKIE]},
        {'extra_yields': [COOKIE | {'quantity': 15}]},
        {'yield_quantity': 12, 'yield_unit': 'cookie', 'extra_yields': [COOKIE | {'quantity': 24, 'unit': 'cookies'}]},
    ],
)
def test_a_changed_yield_pair_is_refused(client, pair, changes):
    cookies, _ = pair
    response = client.put(f'/api/recipes/{cookies["id"]}', json=put_body(cookies, **changes))
    assert response.status_code == 422, response.text
    assert ['body', 'extra_yields', 0, 'unit'] in [error['loc'] for error in response.json()['detail']]


@pytest.mark.parametrize(
    ('main', 'extras', 'line', 'changes', 'before', 'after'),
    [
        # 1 of 1 loaf is all of it (480 g), of 2 loaves half; 2 of 2 is all, of 1 loaf twice it.
        ((1, 'loaf'), [], (1, 'loaf'), {'yield_quantity': 2, 'yield_unit': 'loaves'}, (1, '480 g'), (0.5, '240 g')),
        ((2, 'loaves'), [], (2, 'loaves'), {'yield_quantity': 1, 'yield_unit': 'loaf'}, (1, '480 g'), (2, '960 g')),
        (
            (4, 'layers'),
            [{'quantity': 1, 'unit': 'cake'}],
            (1, 'cake'),
            {'extra_yields': [{'quantity': 2, 'unit': 'cakes'}]},
            (1, '480 g'),
            (0.5, '240 g'),
        ),
        # 6 of 24 is a quarter, of 30 a fifth.
        ((24, 'rolls'), [], (6, 'rolls'), {'yield_quantity': 30, 'yield_unit': 'roll'}, (0.25, '120 g'), (0.2, '96 g')),
        ((24, 'rolls'), [], (6, 'rolls'), {'yield_unit': 'roll'}, (0.25, '120 g'), (0.25, '120 g')),
    ],
)
def test_a_new_count_may_change_the_yield_to_its_singular_or_plural(client, main, extras, line, changes, before, after):
    flour = post(client, '/api/ingredients', {'name': 'Sample flour', 'density_g_per_ml': 0.5})['id']
    bread = {
        'title': 'Sample bread',
        'yield_quantity': main[0],
        'yield_unit': main[1],
        'extra_yields': extras,
        'lines': [{'ingredient_id': flour, 'quantity_text': '480 g', 'quantity': 480, 'unit': 'g'}],
    }
    bread = post(client, '/api/recipes', bread)
    parent_id = cake_taking(client, bread, str(line[0]), *line)['id']
    assert taken(client, parent_id) == (pytest.approx(before[0]), [before[1]])
    response = client.put(f'/api/recipes/{bread["id"]}', json=put_body(bread, **changes))
    assert response.status_code == 200, response.text
    assert taken(client, parent_id) == (pytest.approx(after[0]), [after[1]])


def test_a_main_weight_cannot_move_beside_the_measured_weight(client):
    # 250 of the 500 g yield is half; beside "2 layers" it would be 250 of the measured 480 g, 0.52.
    flour = post(client, '/api/ingredients', {'name': 'Sample flour', 'density_g_per_ml': 0.5})['id']
    sponge = {
        'title': 'Sample sponge',
        'yield_quantity': 500,
        'yield_unit': 'g',
        'measured_weight_g': 480,
        'lines': [{'ingredient_id': flour, 'quantity_text': '480 g', 'quantity': 480, 'unit': 'g'}],
    }
    sponge = post(client, '/api/recipes', sponge)
    parent_id = cake_taking(client, sponge, '250', 250, 'g')['id']
    body = put_body(sponge, yield_quantity=2, yield_unit='layers', extra_yields=[{'quantity': 500, 'unit': 'g'}])
    response = client.put(f'/api/recipes/{sponge["id"]}', json=body)
    assert response.status_code == 422, response.text
    assert [error['loc'] for error in response.json()['detail']] == [['body', 'extra_yields', 0, 'unit']]
    assert taken(client, parent_id) == (0.5, ['240 g'])


def test_a_pair_in_words_the_unit_table_has_learned_is_checked_the_same(client, tmp_path):
    # 6 is taken of the main 24, a quarter; with that yield gone it would be of the 12, half.
    pieces, parent_id = stored_pair(client, tmp_path, (24, 'pieces'), (12, 'pièces'), taking=6)
    assert taken(client, parent_id) == (0.25, ['120 g'])
    path, twelve = f'/api/recipes/{pieces["id"]}', {'quantity': 12, 'unit': 'pièces'}
    refused = client.put(path, json=put_body(pieces, yield_quantity=1, yield_unit='tray', extra_yields=[twelve]))
    assert refused.status_code == 409, refused.text
    assert 'Sample frosted cake' in refused.json()['detail']
    # Without the 12 the line still takes its quarter.
    assert client.put(path, json=put_body(pieces, extra_yields=[])).status_code == 200
    assert taken(client, parent_id) == (0.25, ['120 g'])


def test_a_stored_weight_beside_the_measured_weight_is_checked_the_same(client, tmp_path):
    # 300 g is taken of the measured 1000 g, 0.3; without that it would be of the 900 g, a third.
    layers, parent_id = stored_pair(client, tmp_path, (2, 'layers'), (900, 'g'), taking=300, measured_weight_g=1000)
    assert taken(client, parent_id) == (0.3, ['144 g'])
    path, nine = f'/api/recipes/{layers["id"]}', {'quantity': 900, 'unit': 'g'}
    refused = client.put(path, json=put_body(layers, measured_weight_g=None, extra_yields=[nine]))
    assert refused.status_code == 409, refused.text
    assert 'Sample frosted cake' in refused.json()['detail']
    # Untouched, or without the 900 g, it is saved.
    assert client.put(path, json=put_body(layers, title='Sample layers', extra_yields=[nine])).status_code == 200
    assert client.put(path, json=put_body(layers, extra_yields=[])).status_code == 200
    assert taken(client, parent_id) == (0.3, ['144 g'])
