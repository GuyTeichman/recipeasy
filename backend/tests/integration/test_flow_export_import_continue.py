"""Export → import into a fresh library → keep working (#222, inventory #3).

`test_export_roundtrip.py` checks that an imported library reads as it was exported. This flow goes on from there,
the way a cook does after moving to a new machine: edit the imported base and its variant still applies to the
right lines (by their stable ids); edit an imported sub-recipe and its imported parent rescales.
"""

import pytest
from fastapi.testclient import TestClient
from flows import edit_line, get, ingredient, post, put, search, texts

from recipeasy.main import create_app


@pytest.fixture
def exported(client):
    """A small library built through the API, and its export.

    Invented shortbread (1 batch): butter 100 g, a sub-recipe line of 2 x vanilla sugar, flour 150 g. Vanilla sugar
    (yields 50 g): sugar 50 g. Variant "Brown butter": butter x1.2.
    """
    butter = ingredient(client, 'Test unsalted butter')
    sugar = ingredient(client, 'Test granulated sugar')
    flour = ingredient(client, 'Test pastry flour')
    vanilla = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented vanilla sugar',
            'yield_quantity': 50,
            'yield_unit': 'g',
            'lines': [{'ingredient_id': sugar['id'], 'quantity_text': '50 g', 'unit': 'g'}],
        },
    )
    shortbread = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented shortbread',
            'yield_quantity': 1,
            'yield_unit': 'batch',
            'lines': [
                {'ingredient_id': butter['id'], 'quantity_text': '100 g', 'unit': 'g'},
                {'sub_recipe_id': vanilla['id'], 'quantity_text': '2', 'unit': 'x'},
                {'ingredient_id': flour['id'], 'quantity_text': '150 g', 'unit': 'g'},
            ],
        },
    )
    butter_line = shortbread['lines'][0]['id']
    variant = post(
        client,
        f'/api/recipes/{shortbread["id"]}/variants',
        {'name': 'Brown butter', 'operations': [{'op': 'rescale_line', 'line_id': butter_line, 'factor': 1.2}]},
    )
    response = client.get('/api/export')
    assert response.status_code == 200, response.text
    return {'zip': response.content, 'shortbread': shortbread, 'vanilla': vanilla, 'variant': variant}


@pytest.fixture
def fresh(tmp_path, exported):
    """A second, empty install with the export imported into it."""
    with TestClient(create_app(data_dir=tmp_path / 'fresh')) as other:
        response = other.post('/api/export/import', files={'file': ('export.zip', exported['zip'], 'application/zip')})
        assert response.status_code == 201, response.text
        stored = response.json()
        assert (stored['recipes'], stored['variants'], stored['photos']) == (2, 1, 0)
        yield other


def test_an_imported_base_edited_still_carries_its_variant(fresh, exported):
    shortbread_id, variant_id = exported['shortbread']['id'], exported['variant']['id']
    imported = get(fresh, f'/api/recipes/{shortbread_id}')
    butter_line, _, flour_line = (line['id'] for line in imported['lines'])
    # Ids survive the move.
    assert [line['id'] for line in imported['lines']] == [line['id'] for line in exported['shortbread']['lines']]

    # On the new machine the cook raises the butter to 120 g and the flour to 180 g.
    imported = put(fresh, f'/api/recipes/{shortbread_id}', edit_line(imported, butter_line, quantity_text='120 g'))
    put(fresh, f'/api/recipes/{shortbread_id}', edit_line(imported, flour_line, quantity_text='180 g'))

    view = get(fresh, f'/api/recipes/{shortbread_id}/variants/{variant_id}/view', units='as_entered')
    # Butter 120 g x 1.2 = 144 g; the sub-recipe line as written; flour 180 g from the base.
    assert [line['text'] for line in view['lines']] == ['144 g', '2×', '180 g']
    assert view['variant']['status'] == 'ok'
    assert search(fresh, 'shortbread') == [('Invented shortbread', None), ('Invented shortbread', 'Brown butter')]


def test_an_imported_sub_recipe_edited_rescales_its_imported_parent(fresh, exported):
    shortbread_id, vanilla_id = exported['shortbread']['id'], exported['vanilla']['id']
    before = get(fresh, f'/api/recipes/{shortbread_id}/scaled', factor=1)
    [vanilla_tree] = before['sub_recipes']
    # 2 x vanilla sugar: its 50 g of sugar x 2 = 100 g.
    assert [line['quantity'] for line in vanilla_tree['recipe']['lines']] == [100]

    vanilla = get(fresh, f'/api/recipes/{vanilla_id}')
    put(fresh, f'/api/recipes/{vanilla_id}', edit_line(vanilla, vanilla['lines'][0]['id'], quantity_text='60 g'))

    # No save of the parent: its 2 x now takes 60 g x 2 = 120 g; scaled by 1.5, 180 g.
    after = get(fresh, f'/api/recipes/{shortbread_id}/scaled', factor=1.5)
    [vanilla_tree] = after['sub_recipes']
    assert vanilla_tree['factor'] == pytest.approx(3)  # 2 x 1.5
    assert [line['quantity'] for line in vanilla_tree['recipe']['lines']] == [pytest.approx(180)]
    view = get(fresh, f'/api/recipes/{vanilla_id}/view', units='as_entered')
    assert texts(view) == [('Test granulated sugar', '60 g')]


def test_a_second_import_of_the_same_export_is_refused_and_changes_nothing(fresh, exported):
    edited = get(fresh, f'/api/recipes/{exported["shortbread"]["id"]}')
    butter_line = edited['lines'][0]['id']
    put(fresh, f'/api/recipes/{edited["id"]}', edit_line(edited, butter_line, quantity_text='110 g'))

    again = fresh.post('/api/export/import', files={'file': ('export.zip', exported['zip'], 'application/zip')})
    # The library is not empty: importing over it is refused, and the cook's edit is kept.
    assert again.status_code == 409, again.text
    assert get(fresh, f'/api/recipes/{edited["id"]}')['lines'][0]['quantity'] == 110
