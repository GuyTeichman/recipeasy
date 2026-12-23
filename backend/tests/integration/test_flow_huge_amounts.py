"""Absurdly large but finite amounts: save → view, scale, shop, export → import (#327).

An amount such as 1e308 g is a number like any other to a save, and libraries and exports may already hold one, so
the pages show it rather than fail: with an exponent, in the unit it converts to, or as entered where the converted
number is too large for a float (at most about 1.8e308). Expected texts are worked out by hand in comments.
"""

import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from flows import FLOUR, form_line, get, ingredient, ok, post, put, replace_body, review_body

from recipeasy.main import create_app

UNITS = ('as_entered', 'metric_weight', 'metric_volume', 'imperial')


def line(ingredient_id, quantity, unit='g'):
    return {'ingredient_id': ingredient_id, 'quantity': quantity, 'unit': unit}


def totals(shopping):
    return {item['name']: [total['text'] for total in item['required']['totals']] for item in shopping['items']}


@pytest.fixture
def salt(client):
    """No density and no weight per item: nothing it could be converted with."""
    return ingredient(client, 'Test moon salt')['id']


def test_a_recipe_of_huge_amounts_is_saved_shown_scaled_and_shopped_for(client, salt):
    body = {
        'title': 'Invented planet cake',
        'yield_quantity': 1e308,
        'yield_unit': 'l',
        'measured_weight_g': 1e308,
        'extra_yields': [{'quantity': 1e308, 'unit': 'cupcakes'}],
        'lines': [line(salt, 1e308)],
        'steps': [{'text': 'Stir in half of it.', 'input_lines': [0], 'portions': [{'line': 0, 'text': '1/2'}]}],
    }
    recipe = post(client, '/api/recipes', body)
    assert (recipe['yield_quantity'], recipe['measured_weight_g']) == (1e308, 1e308)
    path = f'/api/recipes/{recipe["id"]}'

    # 1e308 g is 1e305 kg. 1e308 l is more ml than a float holds, so it stays in litres.
    view = get(client, f'{path}/view', units='as_entered')
    assert [shown['text'] for shown in view['lines']] == ['1e+305 kg']
    assert view['yield_text'] == '1e+308 l'
    assert view['measured_weight_text'] == '1e+305 kg'
    assert [extra['text'] for extra in view['extra_yields']] == ['1e+308 cupcakes']
    [portion] = view['steps'][0]['portions'].values()
    assert portion['amount_text'] == '5e+304 kg'
    # 1e308 g / 453.59237 g = 2.20462262184878e305 lb.
    view = get(client, f'{path}/view', units='imperial')
    assert [shown['text'] for shown in view['lines']] == ['2.20462262184878e+305 lb']

    # Halved, 5e307 g; 1000 times it is no number, which is said, not shown.
    assert get(client, f'{path}/view', factor=0.5)['lines'][0]['text'] == '5e+304 kg'
    assert 'out of range' in get(client, f'{path}/view', status=409, factor=1000)['detail']

    for units in UNITS:
        [shown] = totals(get(client, f'{path}/shopping-list', units=units)).values()
        assert shown == ['2.20462262184878e+305 lb' if units == 'imperial' else '1e+305 kg']


@pytest.mark.parametrize(
    ('unit', 'shown'),
    [
        ('kg', '1e+305 kg'),  # 1e305 kg is 1e308 g
        ('cup', '1e+305 cups'),
        (None, '1e+305'),
        ('sprigs', '1e+305 sprigs'),
    ],
)
def test_every_kind_of_unit_shows_a_huge_line(client, salt, unit, shown):
    recipe = post(client, '/api/recipes', {'title': 'Invented comet bread', 'lines': [line(salt, 1e305, unit)]})
    view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered')
    assert [entry['text'] for entry in view['lines']] == [shown]
    for units in UNITS:
        get(client, f'/api/recipes/{recipe["id"]}/view', units=units)
        get(client, f'/api/recipes/{recipe["id"]}/shopping-list', units=units)


def test_an_amount_its_density_takes_out_of_range_is_shown_as_entered(client):
    # 1.5 g per ml: 1.5e308 ml is 2.25e308 g, more than a float holds. In litres, as entered, it is 1.5e305.
    syrup = ingredient(client, 'Test star syrup', density_g_per_ml=1.5)['id']
    recipe = post(client, '/api/recipes', {'title': 'Invented star tart', 'lines': [line(syrup, 1.5e308, 'ml')]})
    for units in ('metric_weight', 'imperial'):
        view = get(client, f'/api/recipes/{recipe["id"]}/view', units=units)
        assert view['lines'][0]['text'] == '1.5e+305 l'
        assert totals(get(client, f'/api/recipes/{recipe["id"]}/shopping-list', units=units)) == {
            'Test star syrup': ['1.5e+305 l']
        }
    # The export's readable copy of it leaves out the grams, as for any amount whose grams are unknown.
    with zipfile.ZipFile(io.BytesIO(client.get('/api/export').content)) as archive:
        [name] = [name for name in archive.namelist() if 'invented-star-tart' in name]
        [entry] = [text for text in archive.read(name).decode().splitlines() if 'star syrup' in text]
    assert entry == '- 1.5e+305 l test star syrup'  # as the page above shows it


def test_a_total_too_large_to_add_up_names_its_ingredient(client, salt):
    # Each line shows; 1e308 g twice is 2e308 g, more than a float holds.
    recipe = post(client, '/api/recipes', {'title': 'Invented twin cake', 'lines': [line(salt, 1e308)] * 2})
    view = get(client, f'/api/recipes/{recipe["id"]}/view')
    assert [shown['text'] for shown in view['lines']] == ['1e+305 kg', '1e+305 kg']
    said = get(client, f'/api/recipes/{recipe["id"]}/shopping-list', status=409)['detail']
    assert "'Test moon salt'" in said
    listed = client.post('/api/shopping-list', json={'recipes': [{'recipe_id': recipe['id']}]})
    assert (listed.status_code, listed.json()['detail']) == (409, said)

    # The cook can still open it and put it right.
    fixed = replace_body(recipe)
    for entry in fixed['lines']:
        entry['quantity'] = 100
    put(client, f'/api/recipes/{recipe["id"]}', fixed)
    assert totals(get(client, f'/api/recipes/{recipe["id"]}/shopping-list')) == {'Test moon salt': ['200 g']}


def test_a_sub_recipe_and_a_variant_of_huge_amounts_are_shown(client, salt):
    filling = post(client, '/api/recipes', {'title': 'Invented moon filling', 'lines': [line(salt, 1e307)]})
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented moon cake',
            'lines': [line(FLOUR, 200), {'sub_recipe_id': filling['id'], 'quantity': 2, 'unit': 'x'}],
        },
    )
    # Twice 1e307 g is 2e307 g: 2e304 kg.
    view = get(client, f'/api/recipes/{cake["id"]}/view')
    assert view['lines'][1]['sub_recipe']['lines'][0]['text'] == '2e+304 kg'
    assert totals(get(client, f'/api/recipes/{cake["id"]}/shopping-list'))['Test moon salt'] == ['2e+304 kg']

    operations = [
        {'op': 'replace_line', 'line_id': cake['lines'][0]['id'], 'line': line(salt, 1e308)},
        {'op': 'set_meta', 'measured_weight_g': 1e308},
    ]
    variant = post(client, f'/api/recipes/{cake["id"]}/variants', {'name': 'Heavy', 'operations': operations})
    path = f'/api/recipes/{cake["id"]}/variants/{variant["id"]}'
    view = get(client, f'{path}/view')
    assert (view['lines'][0]['text'], view['measured_weight_text']) == ('1e+305 kg', '1e+305 kg')
    # 1e308 g and 2e307 g of the filling's: 1.2e308 g.
    assert totals(get(client, f'{path}/shopping-list')) == {'Test moon salt': ['1.2e+305 kg']}


def test_an_import_of_a_huge_amount_is_saved_and_shown(client, salt):
    digits = '1' + '0' * 30
    text = f'Invented nebula buns\n\nIngredients\n{digits} g moon salt\n\nMethod\n1. Stir.'
    draft_job = post(client, '/api/imports/text', {'text': text})
    [read] = draft_job['draft']['lines']
    body = review_body(draft_job['draft'], [form_line(read, ingredient_id=salt)], yield_quantity=1e30, yield_unit='g')
    recipe = post(client, f'/api/imports/{draft_job["id"]}/save', body)
    # 1e30 g is 1e27 kg.
    view = get(client, f'/api/recipes/{recipe["id"]}/view')
    assert (view['lines'][0]['text'], view['yield_text']) == ('1e+27 kg', '1e+27 kg')


def test_an_export_holding_a_huge_amount_still_imports(client, salt, tmp_path):
    recipe = post(client, '/api/recipes', {'title': 'Invented old cake', 'lines': [line(salt, 1e308)]})
    export = client.get('/api/export')
    assert export.status_code == 200
    with TestClient(create_app(data_dir=tmp_path / 'other')) as other:
        ok(other.post('/api/export/import', files={'file': ('export.zip', export.content, 'application/zip')}), 201)
        assert get(other, f'/api/recipes/{recipe["id"]}')['lines'][0]['quantity'] == 1e308
        assert get(other, f'/api/recipes/{recipe["id"]}/view')['lines'][0]['text'] == '1e+305 kg'
