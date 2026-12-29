"""Derived tags through a real flow (#222, inventory #8): what the app claims about a recipe it imported (rule 7).

An imported line names an ingredient the catalogue lacks; the cook creates it by name (as the review's "new
ingredient" does), so nothing about it is known. The recipe must then claim nothing that depends on it, in its view
and in search. Classifying the ingredient later, in the catalogue, must reach the recipe and its variant with no save
of either.
"""

import pytest
from fastapi.testclient import TestClient
from flows import ALL_UNKNOWN, form_line, get, ingredient, post, put, review_body, search, tags_of

from recipeasy.domain.derived_tags import FLAG_KEYS, TAG_KEYS
from recipeasy.main import create_app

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
    lines = [form_line(line, ingredient_id=i['id']) for line, i in zip((puffs, syrup), created, strict=True)]
    recipe = post(client, f'/api/imports/{job["id"]}/save', review_body(job['draft'], lines))
    assert [line['quantity'] for line in recipe['lines']] == [100, 50]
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


def test_the_reviews_new_ingredients_step_lists_them_and_its_save_reaches_the_recipe(client, bars):
    """#532: after the save, the review asks which of the recipe's ingredients have no details, and saves them."""
    recipe_id = bars['recipe']['id']
    listed = get(client, f'/api/recipes/{recipe_id}/ingredients-needing-details')
    # Both were created by name only: listed in the recipe's order, as the ingredient page reads them.
    assert [i['id'] for i in listed] == [bars['puffs']['id'], bars['syrup']['id']]
    assert listed[0] == get(client, f'/api/ingredients/{bars["puffs"]["id"]}')

    # The step saves the puffs as the ingredient page does: the listed ingredient, the category picked and the
    # flags it filled in, by the same PUT. Seeds imply every animal flag no and gluten no (curated_catalogue).
    seeds = next(c for c in get(client, '/api/ingredient-categories') if c['name'] == 'Seeds')
    assert seeds['implied_flags']['gluten'] is False and seeds['implied_flags']['dairy'] is False
    puffs = {k: v for k, v in listed[0].items() if k != 'id'} | {
        'category_id': seeds['id'],
        'flags': dict(seeds['implied_flags']),
    }
    put(client, f'/api/ingredients/{bars["puffs"]["id"]}', puffs)
    # The syrup is left for later: still listed, and still unknown for what the recipe's tags need.
    assert [i['id'] for i in get(client, f'/api/recipes/{recipe_id}/ingredients-needing-details')] == [
        bars['syrup']['id']
    ]
    assert tags_of(view_tags(client, recipe_id))['gluten_free'] == 'unknown'

    # Done for the syrup too, by hand (no category): no gluten, no dairy. Nothing is listed, and the recipe's
    # gluten free and dairy free read yes with no save of the recipe; vegan still waits on the syrup's other flags.
    syrup = get(client, f'/api/ingredients/{bars["syrup"]["id"]}')
    body = {k: v for k, v in syrup.items() if k != 'id'} | {'flags': {'gluten': False, 'dairy': False}}
    put(client, f'/api/ingredients/{bars["syrup"]["id"]}', body)
    assert get(client, f'/api/recipes/{recipe_id}/ingredients-needing-details') == []
    tags = tags_of(view_tags(client, recipe_id))
    assert (tags['gluten_free'], tags['dairy_free'], tags['vegan']) == ('yes', 'yes', 'unknown')
    assert get(client, f'/api/recipes/{recipe_id}')['revision'] == bars['recipe']['revision']


def test_the_steps_save_keeps_what_was_changed_elsewhere_since_it_opened(client, bars):
    """#545 review: the step saves its category and flags onto the ingredient as it is now, never its old copy."""
    recipe_id = bars['recipe']['id']
    listed = get(client, f'/api/recipes/{recipe_id}/ingredients-needing-details')
    puffs_id = bars['puffs']['id']
    # While the step is open, the ingredient page gives the puffs another name, a density and a plural.
    opened = next(i for i in listed if i['id'] == puffs_id)
    elsewhere = {k: v for k, v in opened.items() if k != 'id'} | {
        'aliases': ['Test puffed amaranth'],
        'density_g_per_ml': 0.2,
        'plural_name': 'testamaranth puffs',
    }
    put(client, f'/api/ingredients/{puffs_id}', elsewhere)
    # Still listed: a name and a density are no details the diet tags read.
    assert puffs_id in [i['id'] for i in get(client, f'/api/recipes/{recipe_id}/ingredients-needing-details')]

    # The step's save, as the web does it: the ingredient asked for again, its category and flags put onto it.
    now = get(client, f'/api/ingredients/{puffs_id}')
    assert now['category_id'] is None and now['flags'] == {}  # not filled in elsewhere, so it is saved
    put(client, f'/api/ingredients/{puffs_id}', {k: v for k, v in now.items() if k != 'id'} | {'flags': all_no()})
    stored = get(client, f'/api/ingredients/{puffs_id}')
    assert (stored['aliases'], stored['density_g_per_ml'], stored['plural_name']) == (
        ['Test puffed amaranth'],
        0.2,
        'testamaranth puffs',
    )
    assert stored['flags'] == all_no()
    # And it is no longer listed: filled in, it is left alone by a step opened before.
    assert [i['id'] for i in get(client, f'/api/recipes/{recipe_id}/ingredients-needing-details')] == [
        bars['syrup']['id']
    ]


def test_a_recipe_saved_from_reused_ingredients_with_details_lists_none(client):
    """#532: an import whose lines all reuse ingredients the catalogue knows has no step."""
    oats = ingredient(client, 'Test puffed oats', flags=all_no())
    job = post(client, '/api/imports/text', {'text': TEXT.replace('testamaranth puffs', 'test puffed oats')})
    lines = [form_line(line, ingredient_id=oats['id']) for line in job['draft']['lines']]
    recipe = post(client, f'/api/imports/{job["id"]}/save', review_body(job['draft'], lines))
    assert get(client, f'/api/recipes/{recipe["id"]}/ingredients-needing-details') == []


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


def shown_as(derived, *keys):
    """The value each of these tags is listed with; None for one the list leaves out."""
    return [next(None if tag['implied'] else tag['value'] for tag in derived['tags'] if tag['key'] == k) for k in keys]


def diet_tags(derived):
    """The diet tags (vegan, vegetarian, pescatarian) a list of these shows, with their values."""
    diets = ('vegan', 'vegetarian', 'pescatarian')
    return {tag['key']: tag['value'] for tag in derived['tags'] if tag['key'] in diets and not tag['implied']}


def test_only_the_strictest_diet_tag_is_listed_as_ingredients_are_added(client):
    """Oats alone, then with egg, fish and an ingredient nobody classified (#409): the view and the search row agree."""
    oats = ingredient(client, 'Test oats', flags=all_no())
    egg = ingredient(client, 'Test egg', flags=all_no() | {'egg': True, 'animal_derived': True})
    fish = ingredient(client, 'Test fish', flags=all_no() | {'fish': True, 'animal_derived': True})
    mystery = ingredient(client, 'Test mystery')

    def listed(title, *used):
        lines = [{'quantity': 100, 'unit': 'g', 'ingredient_id': found['id']} for found in used]
        recipe = post(client, '/api/recipes', {'title': title, 'lines': lines})
        derived = view_tags(client, recipe['id'])
        [hit] = get(client, '/api/search', q=title)
        assert hit['derived_tags'] == derived
        return derived

    vegan = listed('Invented plain', oats)
    assert diet_tags(vegan) == {'vegan': 'yes'}
    # Every tag is still derived and returned; the list leaves out the six that vegan implies, and kosher.
    assert tags_of(vegan) == dict.fromkeys(TAG_KEYS, 'yes')
    assert {tag['key'] for tag in vegan['tags'] if tag['implied']} == {
        *('vegetarian', 'dairy_free', 'egg_free'),
        *('pescatarian', 'fish_free', 'shellfish_free'),
        'kosher',
    }

    animal_free = ('dairy_free', 'egg_free', 'fish_free', 'shellfish_free')
    eggy = listed('Invented eggy', oats, egg)
    assert diet_tags(eggy) == {'vegan': 'no', 'vegetarian': 'yes'}
    # Vegetarian says nothing about dairy or egg: dairy free is still listed, and egg free reads no.
    assert shown_as(eggy, *animal_free) == ['yes', 'no', None, None]
    fishy = {'vegan': 'no', 'vegetarian': 'no', 'pescatarian': 'yes'}
    fish_dish = listed('Invented fishy', oats, fish)
    assert diet_tags(fish_dish) == fishy
    assert shown_as(fish_dish, *animal_free) == ['yes', 'yes', 'no', 'yes']
    # Nothing recorded about the mystery: no yes, so nothing is left out (rule 7).
    unknown = dict.fromkeys(('vegan', 'vegetarian', 'pescatarian'), 'unknown')
    unclassified = listed('Invented mystery', oats, mystery)
    assert diet_tags(unclassified) == unknown
    assert shown_as(unclassified, *animal_free) == ['unknown'] * 4

    # What a list leaves out still counts in a filter.
    assert search(client, derived=['vegetarian']) == [('Invented eggy', None), ('Invented plain', None)]
    assert search(client, derived=['pescatarian']) == [
        ('Invented eggy', None),
        ('Invented fishy', None),
        ('Invented plain', None),
    ]
    # Dairy free finds the vegan recipe, fish free the vegetarian one, though neither is listed on it.
    assert ('Invented plain', None) in search(client, derived=['dairy_free'])
    assert search(client, derived=['fish_free']) == [('Invented eggy', None), ('Invented plain', None)]


def test_vegetarian_is_listed_beside_an_unknown_vegan(client):
    # No meat, fish, shellfish or by-product, but whether it is animal-derived was never recorded.
    flags = {key: False for key in FLAG_KEYS if key != 'animal_derived'}
    syrup = ingredient(client, 'Test syrup', flags=flags)
    lines = [{'quantity': 10, 'unit': 'g', 'ingredient_id': syrup['id']}]
    recipe = post(client, '/api/recipes', {'title': 'Invented syrup', 'lines': lines})
    assert diet_tags(view_tags(client, recipe['id'])) == {'vegan': 'unknown', 'vegetarian': 'yes'}
    # The unknown vegan hides neither dairy free nor egg free; the vegetarian yes covers the other two.
    listed = shown_as(view_tags(client, recipe['id']), 'dairy_free', 'egg_free', 'fish_free', 'shellfish_free')
    assert listed == ['yes', 'yes', None, None]


# ---- "Depends" (#234): a yes that holds only with a suitable product names it ----


def checks_of(derived):
    """Each tag with a check list, as {key: [(ingredient name, flags, optional)]}."""
    return {
        tag['key']: [(c['name'], c['flags'], c['optional']) for c in tag['check']]
        for tag in derived['tags']
        if tag['check']
    }


def test_depends_reads_no_and_names_what_to_check_through_a_sub_recipe_a_variant_and_a_restore(client, tmp_path):
    # The cook records, in the ingredient form, the chocolate's milk, soy and kitniyot and the spread's milk as
    # depending on the product; butter is dairy, flour gluten and chametz. Every other flag is no.
    animal = ['animal_derived', 'dairy']
    chocolate = ingredient(
        client, 'Test dark chocolate', flags=all_no(), depends=['dairy', 'soy', 'animal_derived', 'kitniyot']
    )
    assert (chocolate['flags']['dairy'], chocolate['depends']) == (
        False,
        ['animal_derived', 'dairy', 'soy', 'kitniyot'],
    )
    spread = ingredient(client, 'Test spread', flags=all_no(), depends=['dairy', 'animal_derived'])
    butter = ingredient(client, 'Test butter', flags=all_no() | {'dairy': True, 'animal_derived': True})
    flour = ingredient(client, 'Test flour', flags=all_no() | {'gluten': True, 'chametz': True})
    # Ganache: the chocolate alone. The cake: flour, the chocolate again, butter, then the ganache.
    ganache = post(
        client,
        '/api/recipes',
        {'title': 'Invented ganache', 'lines': [{'ingredient_id': chocolate['id'], 'quantity': 100, 'unit': 'g'}]},
    )
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented chocolate cake',
            'lines': [
                {'ingredient_id': flour['id'], 'quantity': 200, 'unit': 'g'},
                {'ingredient_id': chocolate['id'], 'quantity': 50, 'unit': 'g'},
                {'ingredient_id': butter['id'], 'quantity': 100, 'unit': 'g'},
                {'sub_recipe_id': ganache['id'], 'quantity_text': '1', 'unit': 'x'},
            ],
        },
    )

    # The cake: butter makes it dairy (meat no everywhere), so dairy free and vegan are no and name nothing. Soy free
    # is yes on the chocolate's suitable product: named once, though used directly and in the ganache. Kosher reads
    # dairy, but milk breaks it only beside meat: nothing to check. The flour fails gluten free and Passover.
    base = view_tags(client, cake['id'])
    assert tags_of(base) == dict.fromkeys(TAG_KEYS, 'yes') | {
        'vegan': 'no',
        'dairy_free': 'no',
        'gluten_free': 'no',
        'kosher_for_passover': 'no',
    }
    assert checks_of(base) == {'soy_free': [('Test dark chocolate', ['soy'], False)]}
    assert (base['kosher_label'], base['kosher_label_check']) == ('dairy', [])
    assert search(client, derived=['dairy_free']) == [('Invented ganache', None)]

    # A variant swaps the butter for the spread: dairy free and vegan now hold, each with both to check, in order of
    # first use, and the label is parve, with both too.
    butter_line = cake['lines'][2]['id']
    swap = {
        'op': 'replace_line',
        'line_id': butter_line,
        'line': {'ingredient_id': spread['id'], 'quantity': 100, 'unit': 'g'},
    }
    variant = post(client, f'/api/recipes/{cake["id"]}/variants', {'name': 'Dairy-free', 'operations': [swap]})
    swapped = view_tags(client, cake['id'], variant['id'])
    assert tags_of(swapped) == dict.fromkeys(TAG_KEYS, 'yes') | {'gluten_free': 'no', 'kosher_for_passover': 'no'}
    both_dairy = [('Test dark chocolate', ['dairy'], False), ('Test spread', ['dairy'], False)]
    assert checks_of(swapped) == {
        'vegan': [('Test dark chocolate', animal, False), ('Test spread', animal, False)],
        'dairy_free': both_dairy,
        'soy_free': [('Test dark chocolate', ['soy'], False)],
    }
    assert swapped['kosher_label'] == 'parve'
    assert [(c['name'], c['flags'], c['optional']) for c in swapped['kosher_label_check']] == both_dairy
    # The filter finds what it found before depends existed (best case); the card carries the same check.
    assert search(client, derived=['dairy_free']) == [
        ('Invented chocolate cake', 'Dairy-free'),
        ('Invented ganache', None),
    ]
    [hit] = [h for h in get(client, '/api/search', derived=['dairy_free']) if h['variant_name'] == 'Dairy-free']
    assert hit['derived_tags'] == swapped
    # The variants list shows each variant's own tags, checks and all.
    listed = get(client, f'/api/recipes/{cake["id"]}/variants')
    assert listed[0]['derived_tags'] == swapped

    # Exported and imported into an empty library: the depends values and the checks come back as they were.
    data = client.get('/api/export').content
    with TestClient(create_app(data_dir=tmp_path / 'restored')) as other:
        response = other.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})
        assert response.status_code == 201, response.text
        assert get(other, f'/api/ingredients/{spread["id"]}')['depends'] == ['animal_derived', 'dairy']
        assert view_tags(other, cake['id'], variant['id']) == swapped
        assert view_tags(other, cake['id']) == base
