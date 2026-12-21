"""Derived tags through a real flow (#222, inventory #8): what the app claims about a recipe it imported (rule 7).

An imported line names an ingredient the catalogue lacks; the cook creates it by name (as the review's "new
ingredient" does), so nothing about it is known. The recipe must then claim nothing that depends on it, in its view
and in search. Classifying the ingredient later, in the catalogue, must reach the recipe and its variant with no save
of either.
"""

import pytest
from flows import ALL_UNKNOWN, get, ingredient, post, put, search, tags_of

from recipeasy.domain.derived_tags import FLAG_KEYS, TAG_KEYS

TEXT = """Invented amaranth bars

Ingredients
100 g testamaranth puffs
50 g testdate syrup

Method
Press into a tin and chill.
"""


def all_no():
    return dict.fromkeys(FLAG_KEYS, False)


def reclassify(client, ingredient_id, flags):
    """Save an ingredient again from the ingredient form with new flags: the full PUT body, its other fields kept."""
    stored = get(client, f'/api/ingredients/{ingredient_id}')
    body = {key: value for key, value in stored.items() if key != 'id'} | {'flags': flags}
    return put(client, f'/api/ingredients/{ingredient_id}', body)


@pytest.fixture
def bars(client):
    """The bars imported from typed text and saved, each line's ingredient created by its proposed name."""
    job = post(client, '/api/imports/text', {'text': TEXT})
    puffs, syrup = job['draft']['lines']
    # Neither name is in the catalogue: nothing is matched, a new ingredient is proposed for each.
    assert (puffs['ingredient_id'], syrup['ingredient_id']) == (None, None)
    assert puffs['new_ingredient_name'] and syrup['new_ingredient_name']
    # The cook creates both by name only (no flags: unknown), then saves the reviewed lines as read.
    created = [ingredient(client, line['new_ingredient_name']) for line in (puffs, syrup)]
    lines = [
        {
            'quantity_text': line['quantity_text'],
            'quantity': line['quantity'],
            'unit': line['unit'],
            'ingredient_id': i['id'],
        }
        for line, i in zip((puffs, syrup), created, strict=True)
    ]
    recipe = post(
        client,
        f'/api/imports/{job["id"]}/save',
        {'title': job['draft']['title'], 'lines': lines, 'steps': [{'text': 'Press into a tin and chill.'}]},
    )
    return {'recipe': recipe, 'puffs': created[0], 'syrup': created[1]}


def view_tags(client, recipe_id, variant_id=None):
    path = f'/api/recipes/{recipe_id}' + (f'/variants/{variant_id}' if variant_id else '') + '/view'
    return get(client, path)['derived_tags']


def test_an_imported_recipe_with_unclassified_ingredients_claims_nothing(client, bars):
    derived = view_tags(client, bars['recipe']['id'])
    # Nothing is recorded about either ingredient: every tag unknown, never yes, and no kosher label.
    assert tags_of(derived) == ALL_UNKNOWN
    assert derived['kosher_label'] == 'unknown'
    for key in TAG_KEYS:
        assert search(client, derived=[key]) == [], key
    [hit] = get(client, '/api/search', q='amaranth')
    assert tags_of(hit['derived_tags']) == ALL_UNKNOWN


def test_classifying_one_ingredient_is_not_enough_and_both_is(client, bars):
    reclassify(client, bars['puffs']['id'], all_no())
    # The syrup is still unknown: still nothing claimed.
    assert tags_of(view_tags(client, bars['recipe']['id'])) == ALL_UNKNOWN
    assert search(client, derived=['vegan']) == []

    reclassify(client, bars['syrup']['id'], all_no())
    # Every flag of both recorded no: every tag yes, parve, with no save of the recipe.
    derived = view_tags(client, bars['recipe']['id'])
    assert tags_of(derived) == dict.fromkeys(TAG_KEYS, 'yes')
    assert derived['kosher_label'] == 'parve'
    assert search(client, derived=['vegan', 'sesame_free']) == [('Invented amaranth bars', None)]
    assert get(client, f'/api/recipes/{bars["recipe"]["id"]}')['revision'] == bars['recipe']['revision']


def test_a_partly_recorded_ingredient_claims_only_what_it_records(client, bars):
    reclassify(client, bars['puffs']['id'], all_no())
    # The syrup records only that it has no gluten and no sesame; the rest of its flags stay unknown.
    reclassify(client, bars['syrup']['id'], {'gluten': False, 'sesame': False})
    tags = tags_of(view_tags(client, bars['recipe']['id']))
    assert (tags['gluten_free'], tags['sesame_free']) == ('yes', 'yes')
    # Vegan reads seven flags the syrup leaves unknown: unknown, never yes.
    assert (tags['vegan'], tags['dairy_free'], tags['kosher']) == ('unknown', 'unknown', 'unknown')
    assert search(client, derived=['gluten_free']) == [('Invented amaranth bars', None)]
    assert search(client, derived=['vegan']) == []


def test_reclassifying_an_ingredient_as_an_allergen_turns_the_claim_to_no_in_base_and_variant(client, bars):
    reclassify(client, bars['puffs']['id'], all_no())
    reclassify(client, bars['syrup']['id'], all_no())
    recipe = bars['recipe']
    syrup_line = recipe['lines'][1]['id']
    # A variant that halves the syrup still uses it.
    variant = post(
        client,
        f'/api/recipes/{recipe["id"]}/variants',
        {'name': 'Less sweet', 'operations': [{'op': 'rescale_line', 'line_id': syrup_line, 'factor': 0.5}]},
    )
    assert tags_of(view_tags(client, recipe['id'], variant['id']))['sesame_free'] == 'yes'

    # The catalogue learns the syrup has sesame in it.
    reclassify(client, bars['syrup']['id'], all_no() | {'sesame': True})

    assert tags_of(view_tags(client, recipe['id']))['sesame_free'] == 'no'
    assert tags_of(view_tags(client, recipe['id'], variant['id']))['sesame_free'] == 'no'
    assert tags_of(view_tags(client, recipe['id']))['vegan'] == 'yes'  # sesame says nothing about animals
    assert search(client, derived=['sesame_free']) == []
    assert search(client, derived=['vegan']) == [
        ('Invented amaranth bars', None),
        ('Invented amaranth bars', 'Less sweet'),
    ]
