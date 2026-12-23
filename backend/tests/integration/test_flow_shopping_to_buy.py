"""Two recipes on one shopping list, one then scaled and the other edited: what to buy, and what ticks compare (#380).

A client ticks a row at its `needs` and compares them later, so they must grow exactly when the amount does, in any
units. Expected amounts are worked out by hand in comments.
"""

from flows import get, ingredient, post, put, replace_body


def shopped(client, *chosen, units='metric_weight'):
    """Each item's row, by name: (as shown, whole ones to buy), what it needs, and whether it is a staple."""
    body = post(client, '/api/shopping-list', {'recipes': list(chosen), 'units': units}, status=200)
    return {
        item['name']: (
            [(total['text'], total['buy_text']) for total in item['required']['totals']],
            {need['what']: need['amount'] for need in item['needs']},
            item['staple'],
        )
        for item in body['items']
    }


def test_what_to_buy_follows_a_scale_and_an_edit(client):
    butter = ingredient(client, 'Test butter')['id']
    lemon = ingredient(client, 'Test lemon')['id']
    salt = get(client, '/api/ingredients/lookup', name='Salt')['id']
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented lemon cake',
            'lines': [
                {'ingredient_id': butter, 'quantity_text': '100', 'unit': 'g'},
                {'ingredient_id': lemon, 'quantity_text': '1½'},
            ],
        },
    )
    brownies = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented brownies',
            'lines': [
                {'ingredient_id': butter, 'quantity_text': '70', 'unit': 'g'},
                {'ingredient_id': salt, 'quantity_text': 'a pinch'},
            ],
        },
    )
    once = shopped(client, {'recipe_id': cake['id']}, {'recipe_id': brownies['id']})
    assert once == {
        'Salt': ([('1 pinch', None)], {'word pinch': 1}, True),
        'Test butter': ([('170 g', None)], {'g': 170}, False),
        'Test lemon': ([('1½', '2')], {'count piece each': 1.5}, False),
    }

    # The brownies twice: 100 + 140 = 240 g of butter; the pinch and the lemons as before.
    twice = shopped(client, {'recipe_id': cake['id']}, {'recipe_id': brownies['id'], 'factor': 2})
    assert twice == once | {'Test butter': ([('240 g', None)], {'g': 240}, False)}
    # In ounces it reads otherwise (240 / 28.35 = 8.5) and needs the same.
    ounces = shopped(client, {'recipe_id': cake['id']}, {'recipe_id': brownies['id'], 'factor': 2}, units='imperial')
    assert ounces['Test butter'] == ([('8.5 oz', None)], {'g': 240}, False)

    # The cake edited to 2½ lemons: 3 to buy.
    body = replace_body(cake)
    body['lines'][1] |= {'quantity_text': '2½', 'quantity': 2.5}
    put(client, f'/api/recipes/{cake["id"]}', body)
    edited = shopped(client, {'recipe_id': cake['id']}, {'recipe_id': brownies['id']})
    assert edited == once | {'Test lemon': ([('2½', '3')], {'count piece each': 2.5}, False)}
