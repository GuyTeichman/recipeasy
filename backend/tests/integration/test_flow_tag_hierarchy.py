"""The starter taxonomy reaching search (#272): a golden path through the real app on a fresh install.

A cook tags a recipe with the starter tag "Swiss meringue buttercream", as the recipe form sends a tag (by name and
kind), and searches the way the search page filters. By the starter tree (Frostings › Buttercreams › Meringue
buttercreams › Swiss meringue buttercream, Meringue buttercreams also under Meringues), Frostings and Meringues
both find it, and excluding Buttercreams drops it.
"""

from flows import get, post

from recipeasy.starter_tags import STARTER_TAGS

STARTER = {tag.name: tag.id for tag in STARTER_TAGS}


def titles(client, **params):
    return sorted(hit['title'] for hit in get(client, '/api/search', **params))


def test_a_recipe_tagged_swiss_meringue_buttercream_is_a_frosting_and_a_meringue_not_without_buttercreams(client):
    smbc = post(
        client,
        '/api/recipes',
        {'title': 'Invented vanilla SMBC', 'tags': [{'name': 'swiss meringue buttercream', 'kind': 'type'}]},
    )
    # The form's tag found the starter tag by name key, not a new one.
    assert [tag['id'] for tag in smbc['tags']] == [STARTER['Swiss meringue buttercream']]
    post(client, '/api/recipes', {'title': 'Invented pavlova', 'tags': [{'name': 'Pavlova', 'kind': 'type'}]})
    post(client, '/api/recipes', {'title': 'Invented scones', 'tags': []})

    assert titles(client, tag=[STARTER['Frostings']]) == ['Invented vanilla SMBC']
    assert titles(client, tag=[STARTER['Meringues']]) == ['Invented pavlova', 'Invented vanilla SMBC']
    assert titles(client, exclude_tag=[STARTER['Buttercreams']]) == ['Invented pavlova', 'Invented scones']
