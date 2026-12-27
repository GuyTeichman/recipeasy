"""Did you mean (#392): `GET /api/search/suggestion`, the query put right from the library's own words.

Each test drives a real app over a migrated database, building state through the endpoints, with invented
recipes. Expected suggestions are worked out by hand: each typo is one or two letters from the word it should be.

The library: Chocolate hazelnut cake (Test cocoa butter, Test hazelnuts; tagged Party; a step "Whisk the eggs");
its variant Mocha; Invented עוגת שוקולד (Test sugar).
"""

import pytest
from helpers import post


def suggestion(client, **params):
    response = client.get('/api/search/suggestion', params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def library(client):
    cocoa = post(client, '/api/ingredients', {'name': 'Test cocoa butter'})
    hazelnuts = post(client, '/api/ingredients', {'name': 'Test hazelnuts'})
    sugar = post(client, '/api/ingredients', {'name': 'Test sugar'})
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Chocolate hazelnut cake',
            'lines': [
                {'ingredient_id': cocoa['id'], 'quantity': 100, 'unit': 'g'},
                {'ingredient_id': hazelnuts['id'], 'quantity': 50, 'unit': 'g'},
            ],
            'steps': [{'text': 'Whisk the eggs.'}],
            'tags': [{'name': 'Party', 'kind': 'occasion'}],
        },
    )
    post(client, f'/api/recipes/{cake["id"]}/variants', {'name': 'Mocha', 'operations': []})
    post(
        client,
        '/api/recipes',
        {'title': 'Invented עוגת שוקולד', 'lines': [{'ingredient_id': sugar['id'], 'quantity': 100, 'unit': 'g'}]},
    )
    return {'cake': cake, 'party': cake['tags'][0]}


def test_an_english_typo_is_put_right(client, library):
    assert suggestion(client, q='choclate') == {'query': 'chocolate'}
    # Only the word that finds nothing changes; the rest stay as typed (normalised).
    assert suggestion(client, q='Choclate cake') == {'query': 'chocolate cake'}
    # An ingredient name, a tag and a variant name are names too.
    assert suggestion(client, q='hazelnuts cocao') == {'query': 'hazelnuts cocoa'}
    assert suggestion(client, q='parti') == {'query': 'party'}
    assert suggestion(client, q='mocca') == {'query': 'mocha'}


def test_a_hebrew_typo_is_put_right(client, library):
    assert suggestion(client, q='עוגת שקולד') == {'query': 'עוגת שוקולד'}


def test_nothing_is_suggested_when_the_words_already_find_something(client, library):
    assert suggestion(client, q='chocolate') == {'query': None}
    assert suggestion(client, q='choc') == {'query': None}  # a prefix of a word: it finds the cake
    assert suggestion(client, q='whisk') == {'query': None}  # a step word: found, if not a name


def test_nothing_is_suggested_when_no_word_is_close(client, library):
    assert suggestion(client, q='pineapple') == {'query': None}
    assert suggestion(client, q='choclate pineapple') == {'query': None}  # every word must be put right
    assert suggestion(client, q='whiks') == {'query': None}  # close only to a step word, which is no name
    assert suggestion(client, q='') == {'query': None}
    assert suggestion(client, q='"*"') == {'query': None}  # no word at all


def test_a_suggestion_must_find_something_with_the_filters_in_force(client, library):
    party = library['party']['id']
    assert suggestion(client, q='choclate', tag=party) == {'query': 'chocolate'}
    # Without Party, the chocolate cake (and its variant) is gone: "chocolate" would find nothing either.
    assert suggestion(client, q='choclate', exclude_tag=party) == {'query': None}


def test_a_filter_naming_nothing_is_a_422_as_in_search(client, library):
    missing = '00000000-0000-4000-8000-000000000000'
    response = client.get('/api/search/suggestion', params={'q': 'choclate', 'tag': missing})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['query', 'tag', 0]


def test_a_query_beyond_the_limit_is_a_422(client):
    response = client.get('/api/search/suggestion', params={'q': 'a' * 201})
    assert response.status_code == 422


def test_a_new_recipe_is_seen_by_the_next_suggestion(client, library):
    assert suggestion(client, q='brownei') == {'query': None}
    post(client, '/api/recipes', {'title': 'Invented brownie'})
    assert suggestion(client, q='brownei') == {'query': 'brownie'}


def test_when_the_closest_word_finds_nothing_with_the_filters_the_next_closest_is_offered(client, library):
    party = library['party']['id']
    post(client, '/api/recipes', {'title': 'Invented brownie', 'tags': [{'name': 'Party', 'kind': 'occasion'}]})
    post(client, '/api/recipes', {'title': 'Invented browned butter'})
    # 'brownei' is one edit from both; held alike, 'browned' comes first.
    assert suggestion(client, q='brownei') == {'query': 'browned'}
    # Only the brownie is a Party recipe: 'browned' finds nothing there, so the next closest is offered.
    assert suggestion(client, q='brownei', tag=party) == {'query': 'brownie'}
