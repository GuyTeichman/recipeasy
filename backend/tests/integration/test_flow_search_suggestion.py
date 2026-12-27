"""Did you mean (#392): a golden path through the real app, as the search page makes its calls.

A cook saves a recipe with another name and a variant, mistypes a search, finds nothing, is offered the words put
right, takes them and finds the recipe and its variant. Deleting the recipe takes its words out of what is offered.
Every recipe is invented.
"""

from flows import get, post


def found(client, **params):
    return [(hit['title'], hit['variant_name']) for hit in get(client, '/api/search', **params)]


def test_a_mistyped_search_is_offered_the_library_words_that_find_the_recipe(client):
    cocoa = post(client, '/api/ingredients', {'name': 'Test cocoa powder'})
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented chocolate sheet cake',
            'aliases': ['Wacky cake'],
            'lines': [{'ingredient_id': cocoa['id'], 'quantity_text': '40 g', 'unit': 'g'}],
        },
    )
    espresso = post(client, f'/api/recipes/{cake["id"]}/variants', {'name': 'Espresso', 'operations': []})

    # The typo finds nothing, so the page asks what was meant, with the same words and filters.
    assert found(client, q='choclate cake') == []
    assert get(client, '/api/search/suggestion', q='choclate cake') == {'query': 'chocolate cake'}
    # One tap searches the words offered: the recipe and its variant.
    assert found(client, q='chocolate cake') == [
        ('Invented chocolate sheet cake', None),
        ('Invented chocolate sheet cake', 'Espresso'),
    ]

    # Another name, an ingredient and a variant name are offered as readily as a title.
    assert get(client, '/api/search/suggestion', q='wackey') == {'query': 'wacky'}
    assert get(client, '/api/search/suggestion', q='coccoa') == {'query': 'cocoa'}
    assert get(client, '/api/search/suggestion', q='expresso') == {'query': 'espresso'}
    assert found(client, q='espresso') == [('Invented chocolate sheet cake', 'Espresso')]

    # Once the variant and then the recipe are gone, nothing in the library is near the typos.
    response = client.delete(f'/api/recipes/{cake["id"]}/variants/{espresso["id"]}')
    assert response.status_code == 204, response.text
    assert get(client, '/api/search/suggestion', q='expresso') == {'query': None}
    response = client.delete(f'/api/recipes/{cake["id"]}')
    assert response.status_code == 204, response.text
    assert get(client, '/api/search/suggestion', q='choclate cake') == {'query': None}
