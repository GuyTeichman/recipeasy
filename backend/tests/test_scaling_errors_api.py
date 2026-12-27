"""A tree that cannot be resolved or scaled answers 409 with its reason, on every route that reads one (#368)."""

import pytest
from helpers import post

# Written by hand from scaling.py's guard: 16 levels below the top is as deep as a walk goes.
DEEP = {'detail': 'sub-recipes are nested too deep (more than 16 levels)'}


@pytest.fixture
def too_deep(client) -> dict:
    """A recipe with 17 levels of sub-recipes below it: one more than scaling follows."""
    recipe = post(client, '/api/recipes', {'title': 'Invented level 0'})
    for level in range(1, 18):
        recipe = post(
            client,
            '/api/recipes',
            {
                'title': f'Invented level {level}',
                'lines': [{'sub_recipe_id': recipe['id'], 'quantity': 1, 'unit': 'x'}],
            },
        )
    return recipe


@pytest.mark.parametrize('route', ['scaled?factor=2', 'view', 'shopping-list'])
def test_a_recipe_route_answers_409_with_the_reason(client, too_deep, route):
    response = client.get(f'/api/recipes/{too_deep["id"]}/{route}')
    assert (response.status_code, response.json()) == (409, DEEP)


def test_the_combined_shopping_list_answers_409_with_the_reason(client, too_deep):
    response = client.post('/api/shopping-list', json={'recipes': [{'recipe_id': too_deep['id']}]})
    assert (response.status_code, response.json()) == (409, DEEP)


def test_a_variant_s_shopping_list_answers_409_with_the_reason(client, too_deep):
    variant = post(client, f'/api/recipes/{too_deep["id"]}/variants', {'name': 'Invented doubled', 'operations': []})
    response = client.get(f'/api/recipes/{too_deep["id"]}/variants/{variant["id"]}/shopping-list')
    assert (response.status_code, response.json()) == (409, DEEP)


def test_a_variant_resolved_for_its_editor_answers_409_with_the_reason(client, too_deep):
    # Was an unhandled 500: this route never caught ScalingError itself.
    variant = post(client, f'/api/recipes/{too_deep["id"]}/variants', {'name': 'Invented doubled', 'operations': []})
    response = client.get(f'/api/recipes/{too_deep["id"]}/variants/{variant["id"]}/resolved')
    assert (response.status_code, response.json()) == (409, DEEP)
