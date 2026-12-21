"""The curated catalogue's flags reaching a recipe's tags (#233): a golden path through the real app.

A cook writes a bread from the catalogue as a fresh install ships it (no flag recorded by hand), and its view
must show what the best-case flags give, worked out by hand below from the design doc's tag table. Adding
butter must flip what dairy touches, and nothing else.
"""

from flows import get, post, put, replace_body, tags_of

from recipeasy.domain.derived_tags import TAG_KEYS


def catalogue_id(client, name):
    """The catalogue ingredient a name or alias finds, as the recipe form's picker finds it."""
    return get(client, '/api/ingredients/lookup', name=name)['id']


# Flour (gluten, chametz), water and salt (nothing), active dry yeast (chametz and kitniyot unknown, the rest no).
# Every flag a tag reads is recorded except the yeast's chametz and kitniyot, which only Passover reads, and it
# fails on the flour's chametz anyway.
BREAD = dict.fromkeys(TAG_KEYS, 'yes') | {'gluten_free': 'no', 'kosher_for_passover': 'no'}


def test_a_bread_from_the_catalogue_reads_vegan_dairy_free_and_parve_until_butter_goes_in(client):
    lines = [
        {'ingredient_id': catalogue_id(client, 'plain flour'), 'quantity': 500, 'unit': 'g'},
        {'ingredient_id': catalogue_id(client, 'water'), 'quantity': 350, 'unit': 'g'},
        {'ingredient_id': catalogue_id(client, 'salt'), 'quantity': 10, 'unit': 'g'},
        {'ingredient_id': catalogue_id(client, 'dry yeast'), 'quantity': 7, 'unit': 'g'},
    ]
    recipe = post(client, '/api/recipes', {'title': 'Invented plain loaf', 'lines': lines})
    derived = get(client, f'/api/recipes/{recipe["id"]}/view')['derived_tags']
    assert tags_of(derived) == BREAD
    assert derived['kosher_label'] == 'parve'

    # Butter is dairy (and so animal-derived): vegan and dairy free fail, and it is a dairy recipe, since every
    # ingredient records meat as no. Kosher still holds: dairy alone breaks no rule.
    body = replace_body(recipe)
    body['lines'].append({'ingredient_id': catalogue_id(client, 'butter'), 'quantity': 30, 'unit': 'g'})
    put(client, f'/api/recipes/{recipe["id"]}', body)
    derived = get(client, f'/api/recipes/{recipe["id"]}/view')['derived_tags']
    assert tags_of(derived) == BREAD | {'vegan': 'no', 'dairy_free': 'no'}
    assert derived['kosher_label'] == 'dairy'
    # Search reads the same resolved tags: the loaf is found as vegetarian, no longer as vegan.
    found = {hit['title'] for hit in get(client, '/api/search', derived=['vegetarian'])}
    assert 'Invented plain loaf' in found
    assert get(client, '/api/search', derived=['vegan']) == []
