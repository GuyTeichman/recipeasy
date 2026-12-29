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
    butter = {key: value for key, value in body['lines'][0].items() if key != 'id'}  # a new line, as the form sends it
    butter |= {'ingredient_id': catalogue_id(client, 'butter'), 'quantity': 30, 'unit': 'g', 'quantity_text': None}
    body['lines'].append(butter)
    put(client, f'/api/recipes/{recipe["id"]}', body)
    derived = get(client, f'/api/recipes/{recipe["id"]}/view')['derived_tags']
    assert tags_of(derived) == BREAD | {'vegan': 'no', 'dairy_free': 'no'}
    assert derived['kosher_label'] == 'dairy'
    # Search reads the same resolved tags: the loaf is found as vegetarian, no longer as vegan.
    found = {hit['title'] for hit in get(client, '/api/search', derived=['vegetarian'])}
    assert 'Invented plain loaf' in found
    assert get(client, '/api/search', derived=['vegan']) == []


def test_a_category_implies_flags_only_through_the_form_never_on_save(client):
    # The form fills a category's implied flags (#233); the server itself infers nothing (rule 7 stays with the cook).
    dairy = next(c for c in get(client, '/api/ingredient-categories') if c['name'] == 'Dairy')
    assert dairy['implied_flags']['dairy'] is True and dairy['implied_flags']['meat'] is False
    # Saved with the category and no flags: stored with no flags.
    bare = post(client, '/api/ingredients', {'name': 'Test labne balls', 'category_id': dairy['id']})
    assert get(client, f'/api/ingredients/{bare["id"]}')['flags'] == {}
    # Saved as the form sends it after the pick: exactly those flags.
    filled = post(
        client,
        '/api/ingredients',
        {'name': 'Test kefir', 'category_id': dairy['id'], 'flags': dairy['implied_flags']},
    )
    assert get(client, f'/api/ingredients/{filled["id"]}')['flags'] == dairy['implied_flags']
    # A category of the cook's own implies nothing.
    mine = post(client, '/api/ingredient-categories', {'name': 'Test odds and ends'})
    assert mine['implied_flags'] == {}


def test_the_catalogues_dark_chocolate_reads_dairy_free_with_a_check(client):
    # #234: a fresh install's dark chocolate records its milk, soy and kitniyot as depending on the product. Bark of
    # dark chocolate and salt (every flag no) is dairy free and vegan, naming the chocolate to check.
    lines = [
        {'ingredient_id': catalogue_id(client, 'dark chocolate'), 'quantity': 200, 'unit': 'g'},
        {'ingredient_id': catalogue_id(client, 'salt'), 'quantity': 1, 'unit': 'g'},
    ]
    recipe = post(client, '/api/recipes', {'title': 'Invented chocolate bark', 'lines': lines})
    derived = get(client, f'/api/recipes/{recipe["id"]}/view')['derived_tags']
    checks = {tag['key']: [(c['name'], c['flags']) for c in tag['check']] for tag in derived['tags'] if tag['check']}
    assert checks == {
        'vegan': [('Dark chocolate', ['animal_derived', 'dairy'])],
        'dairy_free': [('Dark chocolate', ['dairy'])],
        'soy_free': [('Dark chocolate', ['soy'])],
        'kosher_for_passover': [('Dark chocolate', ['kitniyot'])],  # the kitniyot setting is on in a fresh install
    }
    assert tags_of(derived)['dairy_free'] == 'yes'
    assert (derived['kosher_label'], [c['name'] for c in derived['kosher_label_check']]) == (
        'parve',
        ['Dark chocolate'],
    )
