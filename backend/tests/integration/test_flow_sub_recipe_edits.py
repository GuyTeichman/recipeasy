"""Scaling through sub-recipes, and search, as the sub-recipes and the catalogue change (#222, inventories #9, #10).

A layer cake holds its sponge and its cream by reference, so editing either one changes the cake without saving it.
Here each kind of edit is followed into the cake's scaled view, shopping list and search: an amount, a yield, a
rename, and an ingredient's alias.
"""

import pytest
from flows import edit_line, get, ingredient, post, put, replace_body, search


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
