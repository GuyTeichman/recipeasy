"""GET /api/recipes/{id}/ingredients-needing-details (#532): the recipe's ingredients with no category and no flags.

After an import is saved, its review offers a last step for the ingredients it created. Which those are is asked of
the server, not remembered by the page: the ones this recipe (or one of its variants) uses that have no category and
no recorded flag. State is built through the API with invented ingredients the seed does not contain.
"""

import pytest
from helpers import new_id, post

from recipeasy.repositories import patch_uses


def put(client, path, body):
    response = client.put(path, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def needing(client, recipe) -> list[str]:
    response = client.get(f'/api/recipes/{recipe["id"]}/ingredients-needing-details')
    assert response.status_code == 200, response.text
    return [ingredient['name'] for ingredient in response.json()]


@pytest.fixture
def nuts(client):
    """An invented category the bare ingredients are later put in."""
    return post(client, '/api/ingredient-categories', {'name': 'Invented nuts'})


@pytest.fixture
def pantry(client, nuts):
    """Five invented ingredients: two bare, one with a category only, one with a flag only, one with both."""
    return {
        'paste': post(client, '/api/ingredients', {'name': 'Zorble paste'}),
        'flour': post(client, '/api/ingredients', {'name': 'Glimmer flour'}),
        'filed': post(client, '/api/ingredients', {'name': 'Quibble nut', 'category_id': nuts['id']}),
        'flagged': post(client, '/api/ingredients', {'name': 'Wobble syrup', 'flags': {'dairy': False}}),
        'done': post(
            client, '/api/ingredients', {'name': 'Fizzle salt', 'category_id': nuts['id'], 'flags': {'gluten': False}}
        ),
    }


def recipe_with(client, *ingredients, title='Invented zorble bars'):
    return post(
        client,
        '/api/recipes',
        {
            'title': title,
            'lines': [
                {'ingredient_id': i['id'], 'quantity': 10 * (n + 1), 'unit': 'g'} for n, i in enumerate(ingredients)
            ],
        },
    )


def test_only_ingredients_with_neither_a_category_nor_a_flag_are_listed_in_the_recipes_order(client, pantry):
    # Glimmer flour is the first line and Zorble paste the last: listed as the recipe reads, not by name.
    recipe = recipe_with(
        client, pantry['flour'], pantry['filed'], pantry['flagged'], pantry['done'], pantry['paste'], pantry['flour']
    )
    response = client.get(f'/api/recipes/{recipe["id"]}/ingredients-needing-details')
    assert response.status_code == 200
    body = response.json()
    # Each listed once, as the ingredient page reads it, so the form saves the full body back.
    assert [i['name'] for i in body] == ['Glimmer flour', 'Zorble paste']
    assert body[0] == client.get(f'/api/ingredients/{pantry["flour"]["id"]}').json()


def test_a_recipe_whose_ingredients_all_have_details_lists_none(client, pantry):
    recipe = recipe_with(client, pantry['filed'], pantry['flagged'], pantry['done'])
    assert needing(client, recipe) == []


def test_an_ingredient_given_a_category_or_a_flag_is_no_longer_listed(client, pantry, nuts):
    recipe = recipe_with(client, pantry['paste'], pantry['flour'])
    paste = pantry['paste'] | {'category_id': nuts['id']}
    put(client, f'/api/ingredients/{paste["id"]}', {k: v for k, v in paste.items() if k != 'id'})
    assert needing(client, recipe) == ['Glimmer flour']
    flour = pantry['flour'] | {'flags': {'sesame': True}}
    put(client, f'/api/ingredients/{flour["id"]}', {k: v for k, v in flour.items() if k != 'id'})
    assert needing(client, recipe) == []


def test_an_ingredient_only_a_variant_adds_is_listed_after_the_recipes_own(client, pantry):
    # Saved with the import, a variant may add a line of an ingredient the review created.
    recipe = recipe_with(client, pantry['paste'], pantry['done'])
    added = {'id': new_id(), 'ingredient_id': pantry['flour']['id'], 'quantity_text': '30', 'unit': 'g'}
    after = recipe['lines'][0]['id']
    post(
        client,
        f'/api/recipes/{recipe["id"]}/variants',
        {'name': 'Floury', 'operations': [{'op': 'add_line', 'after_line_id': after, 'line': added}]},
    )
    assert needing(client, recipe) == ['Zorble paste', 'Glimmer flour']


def test_another_recipes_ingredients_are_not_listed(client, pantry):
    recipe = recipe_with(client, pantry['done'])
    recipe_with(client, pantry['paste'], title='Invented other bars')
    assert needing(client, recipe) == []


def test_a_missing_recipe_is_404(client):
    response = client.get(f'/api/recipes/{new_id()}/ingredients-needing-details')
    assert response.status_code == 404


def test_only_the_recipes_own_variants_patches_are_read(client, pantry, monkeypatch):
    # Every variant's patch is JSON to parse: those of other recipes are left unread (#545 review).
    recipe = recipe_with(client, pantry['paste'])
    other = recipe_with(client, pantry['done'], title='Invented other bars')
    for base, name in ((recipe, 'Own'), (other, 'Other one'), (other, 'Other two')):
        post(client, f'/api/recipes/{base["id"]}/variants', {'name': name})
    read = []
    real = patch_uses.parse_leniently

    def counted(operations, version):
        read.append(operations)
        return real(operations, version)

    monkeypatch.setattr(patch_uses, 'parse_leniently', counted)
    assert needing(client, recipe) == ['Zorble paste']
    assert len(read) == 1
