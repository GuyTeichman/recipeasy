"""GET /api/recipes/{id}/shopping-list and its variant twin: the summed list, as shown (#66).

State is built through the API with invented recipes: a layer cake of 2x sponge + 1x buttercream,
a vegan variant switching the sponge to its vegan variant, and lines that cannot be summed. Eggs are
the seeded Egg (shown as a count; US large 50 g, EU large 60 g). Every expected string is worked
out by hand in the comments.
"""

import pytest
from helpers import post


def ingredient(client, name, **fields):
    return post(client, '/api/ingredients', {'name': name, **fields})['id']


def seeded(client, name):
    response = client.get('/api/ingredients/lookup', params={'name': name})
    assert response.status_code == 200, response.text
    return response.json()['id']


def shopping(client, path, **params):
    response = client.get(f'{path}/shopping-list', params=params)
    assert response.status_code == 200, response.text
    return response.json()


def item(body, name):
    (found,) = [i for i in body['items'] if i['name'] == name]
    return found


def totals(body, name, which='required'):
    return [t['text'] for t in item(body, name)[which]['totals']]


@pytest.fixture
def cake(client):
    """Sample layer cake: 2x sponge + 1x buttercream + 25 g butter for the tins."""
    butter = ingredient(client, 'Sample butter', density_g_per_ml=0.911)
    flour = ingredient(client, 'Sample flour')
    icing = ingredient(client, 'Sample icing sugar')
    milk = ingredient(client, 'Sample milk')  # no density
    oil = ingredient(client, 'Sample oil', density_g_per_ml=0.92)
    egg = seeded(client, 'Egg')
    sponge = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample sponge',
            'region': 'us',
            'yield_quantity': 1,
            'yield_unit': 'layer',
            'lines': [
                {'ingredient_id': flour, 'quantity': 120, 'unit': 'g'},
                {'ingredient_id': butter, 'quantity': 100, 'unit': 'g'},
                {'ingredient_id': egg, 'quantity': 2},
            ],
        },
    )
    vegan_sponge = post(
        client,
        f'/api/recipes/{sponge["id"]}/variants',
        {
            'name': 'Vegan',
            'operations': [
                {
                    'op': 'replace_line',
                    'line_id': sponge['lines'][1]['id'],
                    'line': {'ingredient_id': oil, 'quantity_text': '½ cup', 'quantity': 0.5, 'unit': 'cup'},
                },
                {'op': 'remove_line', 'line_id': sponge['lines'][2]['id']},
            ],
        },
    )
    cream = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample buttercream',
            'yield_quantity': 500,
            'yield_unit': 'g',
            'lines': [
                {'ingredient_id': butter, 'quantity': 150, 'unit': 'g'},
                {'ingredient_id': icing, 'quantity': 300, 'unit': 'g'},
                {'ingredient_id': milk, 'quantity': 2, 'unit': 'tbsp'},
            ],
        },
    )
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample layer cake',
            'lines': [
                {'sub_recipe_id': sponge['id'], 'quantity': 2, 'unit': 'x'},
                {'sub_recipe_id': cream['id'], 'quantity': 1, 'unit': 'x'},
                {'ingredient_id': butter, 'quantity': 25, 'unit': 'g'},
            ],
        },
    )
    vegan = post(
        client,
        f'/api/recipes/{cake["id"]}/variants',
        {
            'name': 'Vegan',
            'operations': [
                {'op': 'switch_sub_variant', 'line_id': cake['lines'][0]['id'], 'variant_id': vegan_sponge['id']}
            ],
        },
    )
    return {'cake': cake, 'vegan': vegan}


def test_a_cake_scaled_by_one_and_a_half_sums_every_level(client, cake):
    path = f'/api/recipes/{cake["cake"]["id"]}'
    body = shopping(client, path, factor=1.5)

    assert (body['title'], body['factor'], body['units'], body['variant']) == (
        'Sample layer cake',
        1.5,
        'metric_weight',
        None,
    )
    names = [i['name'] for i in body['items']]
    assert names == ['Egg', 'Sample butter', 'Sample flour', 'Sample icing sugar', 'Sample milk']
    # Butter: 3 x 100 g + 1.5 x 150 g + 1.5 x 25 g = 562.5 g, shown whole, half up: "563 g".
    assert totals(body, 'Sample butter') == ['563 g']
    assert totals(body, 'Sample flour') == ['360 g']  # 3 x 120 g
    assert totals(body, 'Sample icing sugar') == ['450 g']  # 1.5 x 300 g
    # Eggs: 3 x 2 = 6 US large eggs, shown count first: "6 large Egg (300 g)".
    (eggs,) = item(body, 'Egg')['required']['totals']
    assert (eggs['text'], eggs['weight_text'], eggs['item_size']) == ('6', '300 g', 'l')
    # Milk: 1.5 x 2 tbsp = 3 tbsp, which has no density to give grams: as entered, with a note.
    (milk,) = item(body, 'Sample milk')['required']['totals']
    assert (milk['text'], milk['note']) == ('3 tbsp', 'missing_density')
    assert body['flagged'] == []


def test_units_as_entered_and_metric_volume(client, cake):
    path = f'/api/recipes/{cake["cake"]["id"]}'
    entered = shopping(client, path, factor=1.5, units='as_entered')
    assert totals(entered, 'Sample milk') == ['3 tbsp']
    assert totals(entered, 'Egg') == ['6']  # a count, no grams beside it
    assert item(entered, 'Egg')['required']['totals'][0]['weight_text'] is None
    volume = shopping(client, path, factor=1.5, units='metric_volume')
    # 3 x 14.78676478125 ml = 44.36 ml -> "44 ml"; butter 562.5 g / 0.911 g/ml = 617.45 ml -> "617 ml".
    assert totals(volume, 'Sample milk') == ['44 ml']
    assert totals(volume, 'Sample butter') == ['617 ml']


def test_a_target_yield_scales_the_list(client, cake):
    sponge_id = cake['cake']['lines'][0]['sub_recipe_id']
    # 3 layers of a sponge yielding 1: 3 x 120 g flour = 360 g.
    body = shopping(client, f'/api/recipes/{sponge_id}', yield_amount=3)
    scaled = (body['factor'], body['yield_quantity'], body['yield_unit'], body['yield_text'])
    assert scaled == (3, 3, 'layer', '3 layer')
    assert totals(body, 'Sample flour') == ['360 g']


def test_a_variant_shops_for_the_sub_recipe_variant_it_switches_to(client, cake):
    path = f'/api/recipes/{cake["cake"]["id"]}/variants/{cake["vegan"]["id"]}'
    body = shopping(client, path, factor=2, units='as_entered')

    assert body['variant'] == {'id': cake['vegan']['id'], 'name': 'Vegan', 'status': 'ok'}
    names = [i['name'] for i in body['items']]
    # No egg (the vegan sponge removes it) and oil instead of the sponge's butter.
    assert names == ['Sample butter', 'Sample flour', 'Sample icing sugar', 'Sample milk', 'Sample oil']
    # Butter: 2 x 150 g + 2 x 25 g = 350 g. Oil: 4 sponges x ½ cup = 2 cups.
    assert totals(body, 'Sample butter') == ['350 g']
    assert totals(body, 'Sample oil') == ['2 cups']


def test_the_list_names_the_sub_recipe_variant_a_line_or_a_problem_is_in(client):
    salt = ingredient(client, 'Sample salt')
    flour = ingredient(client, 'Sample flour')
    sauce = post(
        client,
        '/api/recipes',
        {'title': 'Sample sauce', 'lines': [{'ingredient_id': salt, 'quantity_text': 'to taste'}]},
    )
    variants = f'/api/recipes/{sauce["id"]}/variants'
    hot = post(client, variants, {'name': 'Hot'})
    no_salt = {'op': 'remove_line', 'line_id': sauce['lines'][0]['id']}
    bare = post(client, variants, {'name': 'Bare', 'operations': [no_salt]})

    def uses(variant_id, **amount):
        return {'sub_recipe_id': sauce['id'], 'sub_recipe_variant_id': variant_id, **amount}

    dish = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample dish',
            'lines': [
                {'ingredient_id': flour, 'quantity': 100, 'unit': 'g'},
                uses(None, quantity=1),
                uses(hot['id'], quantity=1),
                uses(hot['id']),  # as needed
                uses(bare['id'], quantity=1),
            ],
        },
    )
    body = shopping(client, f'/api/recipes/{dish["id"]}')
    found = item(body, 'Sample salt')
    assert [part['recipe_title'] for part in found['required']['others']] == [
        'Sample sauce',
        'Sample sauce (Hot)',
        'Sample sauce (Hot)',
    ]
    assert [(flag['title'], flag['problem']) for flag in body['flagged']] == [
        ('Sample sauce (Hot)', 'amount_unknown'),
        ('Sample sauce (Bare)', 'no_lines'),
    ]
    # What a tick on the item is kept against stays as it was: a list ticked before this is still ticked.
    assert {need['what']: need['amount'] for need in found['needs']} == {'line Sample sauce: to taste': 3}
    # The recipe chosen is named by the page's heading, so its own lines name it alone, a variant of it too.
    own = shopping(client, f'{variants}/{hot["id"]}')
    assert [part['recipe_title'] for part in item(own, 'Sample salt')['required']['others']] == ['Sample sauce']


def test_kitchen_region_translates_the_summed_eggs(client, cake):
    assert client.put('/api/settings/kitchen-region', json={'region': 'eu'}).status_code == 200
    body = shopping(client, f'/api/recipes/{cake["cake"]["id"]}', factor=1.5)
    # 6 US large eggs are 300 g: 5 EU large eggs of 60 g, exactly.
    (eggs,) = item(body, 'Egg')['required']['totals']
    assert eggs['translation'] == {
        'count': 5,
        'count_text': '5',
        'item_size': 'l',
        'display_name': 'eggs',
        'weight_text': '300 g',
    }
    assert eggs['region_tag'] == 'us'


@pytest.fixture
def pantry(client):
    """Sample tart: lines that cannot be summed, an optional line and garnish, and an empty sub-recipe."""
    lemon = ingredient(client, 'Sample lemon')  # no weight per item
    vanilla = ingredient(client, 'Sample vanilla')
    nuts = ingredient(client, 'Sample hazelnuts')
    tomatoes = ingredient(client, 'Sample tomatoes')
    garnish = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample praline',
            'yield_quantity': 200,
            'yield_unit': 'g',
            'lines': [{'ingredient_id': nuts, 'quantity_text': '150', 'quantity': 150, 'unit': 'g'}],
        },
    )
    empty = post(client, '/api/recipes', {'title': 'Sample mystery sauce', 'yield_quantity': 1, 'yield_unit': 'jar'})
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Sample tart',
            'lines': [
                {'ingredient_id': lemon, 'quantity_text': '1', 'quantity': 1},
                {'ingredient_id': vanilla, 'quantity_text': 'to taste'},
                {'ingredient_id': tomatoes, 'quantity_text': '2', 'quantity': 2, 'unit': 'cans'},
                {'ingredient_id': nuts, 'quantity': 20, 'unit': 'g'},
                {'ingredient_id': nuts, 'quantity': 50, 'unit': 'g', 'optional': True},
                {'sub_recipe_id': garnish['id'], 'optional': True},
                {'sub_recipe_id': empty['id'], 'quantity': 1, 'unit': 'x'},
            ],
        },
    )


def others(body, name, which='required'):
    return [
        (p['text'], p['quantity_text'], p['excluded'], p['recipe_title']) for p in item(body, name)[which]['others']
    ]


def test_parts_that_cannot_be_summed_are_listed_beside_the_totals(client, pantry):
    body = shopping(client, f'/api/recipes/{pantry["id"]}', factor=2)
    # 2 x 1 lemon, with no weight: a count, never grams, with the note saying why.
    (lemon,) = item(body, 'Sample lemon')['required']['totals']
    assert (lemon['text'], lemon['weight_text'], lemon['note'], lemon['not_scaled']) == (
        '2',
        None,
        'missing_weight_per_item',
        False,
    )
    assert others(body, 'Sample lemon') == []
    assert others(body, 'Sample vanilla') == [(None, 'to taste', 'unmeasured', 'Sample tart')]
    # A free-text unit is scaled as a count, 2 x 2 = 4 cans, and summed by unit, never in grams.
    assert totals(body, 'Sample tomatoes') == ['4 cans']
    assert others(body, 'Sample tomatoes') == []


def test_optional_lines_are_their_own_total(client, pantry):
    body = shopping(client, f'/api/recipes/{pantry["id"]}', factor=2)
    # Required 2 x 20 g = 40 g; optional 2 x 50 g = 100 g, plus the garnish's 150 g, whose amount is unknown.
    assert totals(body, 'Sample hazelnuts') == ['40 g']
    assert totals(body, 'Sample hazelnuts', 'optional') == ['100 g']
    assert others(body, 'Sample hazelnuts', 'optional') == [
        ('150 g', '150', 'sub_recipe_amount_unknown', 'Sample praline')
    ]
    assert body['flagged'] == [
        {'line_id': pantry['lines'][5]['id'], 'title': 'Sample praline', 'problem': 'amount_unknown'},
        {'line_id': pantry['lines'][6]['id'], 'title': 'Sample mystery sauce', 'problem': 'no_lines'},
    ]


def test_a_missing_recipe_or_variant_is_404(client, cake):
    assert client.get('/api/recipes/00000000-0000-4000-8000-000000000000/shopping-list').status_code == 404
    path = f'/api/recipes/{cake["cake"]["id"]}/variants/00000000-0000-4000-8000-000000000000/shopping-list'
    assert client.get(path).status_code == 404


def test_factor_and_target_yield_together_are_refused(client, cake):
    response = client.get(f'/api/recipes/{cake["cake"]["id"]}/shopping-list', params={'factor': 2, 'yield_amount': 3})
    assert response.status_code == 422


def test_a_total_including_a_range_is_never_translated(client):
    # 2-3 US large eggs: up to 150 g, which 3 EU medium (153 g, +2 %) would fit; but one count cannot stand for a range.
    egg = seeded(client, 'Egg')
    recipe = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample omelette',
            'region': 'us',
            'lines': [{'ingredient_id': egg, 'quantity_text': '2-3', 'quantity': 3}],
        },
    )
    assert client.put('/api/settings/kitchen-region', json={'region': 'eu'}).status_code == 200
    (eggs,) = item(shopping(client, f'/api/recipes/{recipe["id"]}'), 'Egg')['required']['totals']
    assert (eggs['text'], eggs['weight_text'], eggs['has_range']) == ('3', '150 g', True)
    assert eggs['translation'] is None


def test_a_variant_needing_review_anywhere_in_the_tree_is_listed(client):
    butter = ingredient(client, 'Sample butter')
    oil = ingredient(client, 'Sample oil', density_g_per_ml=0.92)
    flour = ingredient(client, 'Sample flour')
    sponge_body = {
        'title': 'Sample sponge',
        'yield_quantity': 1,
        'yield_unit': 'layer',
        'lines': [
            {'ingredient_id': flour, 'quantity': 120, 'unit': 'g'},
            {'ingredient_id': butter, 'quantity': 100, 'unit': 'g'},
        ],
    }
    sponge = post(client, '/api/recipes', sponge_body)
    butter_line = sponge['lines'][1]['id']
    swap = {'ingredient_id': oil, 'quantity_text': '100', 'quantity': 100, 'unit': 'ml'}
    oily = post(
        client,
        f'/api/recipes/{sponge["id"]}/variants',
        {'name': 'Oily', 'operations': [{'op': 'replace_line', 'line_id': butter_line, 'line': swap}]},
    )
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample cake',
            'lines': [{'sub_recipe_id': sponge['id'], 'quantity': 2, 'unit': 'x', 'sub_recipe_variant_id': oily['id']}],
        },
    )
    assert shopping(client, f'/api/recipes/{cake["id"]}')['needs_review'] == []
    # The base loses its butter line: the variant's "replace butter" no longer applies.
    derived = ('ingredient_name', 'normalised_quantity', 'normalised_unit', 'scaled_by', 'sub_recipe_factor')
    kept = {k: v for k, v in sponge['lines'][0].items() if k not in derived}
    fields = ('title', 'description', 'yield_quantity', 'yield_unit', 'yield_label', 'work_time_s', 'total_time_s')
    fields += ('complexity', 'tin_size', 'source', 'notes', 'region', 'region_inferred', 'servings_low')
    fields += ('servings_high', 'measured_weight_g')
    body = {key: sponge[key] for key in fields} | {'lines': [kept], 'steps': [], 'tags': []}
    response = client.put(f'/api/recipes/{sponge["id"]}', json=body)
    assert response.status_code == 200, response.text

    stale = [
        {'variant_id': oily['id'], 'variant_name': 'Oily', 'recipe_id': sponge['id'], 'recipe_title': 'Sample sponge'}
    ]
    # Through the cake that uses it, two levels down...
    assert shopping(client, f'/api/recipes/{cake["id"]}')['needs_review'] == stale
    # ...and on the variant's own list.
    assert shopping(client, f'/api/recipes/{sponge["id"]}/variants/{oily["id"]}')['needs_review'] == stale
    # ...and once on a list across several recipes holding both, whichever way it is reached.
    both = {'recipes': [{'recipe_id': cake['id']}, {'recipe_id': sponge['id'], 'variant_id': oily['id']}]}
    response = client.post('/api/shopping-list', json=both)
    assert response.status_code == 200, response.text
    assert response.json()['needs_review'] == stale


# --- POST /api/shopping-list: one list across several recipes -------------------------------------------


def combined(client, *chosen, units=None):
    body = {'recipes': list(chosen)} | ({} if units is None else {'units': units})
    response = client.post('/api/shopping-list', json=body)
    assert response.status_code == 200, response.text
    return response.json()


def shares(body, name, which='required'):
    """Each chosen recipe's share of an item, as (its place in the selection, its totals' texts)."""
    return [(s['source'], [t['text'] for t in s[which]]) for s in item(body, name)['by_source']]


@pytest.fixture
def cookies(client, cake):
    """Sample cookies, sharing the cake's butter, flour and egg: 50 g butter, 100 g flour, 1 egg, for 12."""
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Sample cookies',
            'region': 'us',
            'yield_quantity': 12,
            'yield_unit': 'cookies',
            'lines': [
                {'ingredient_id': seeded(client, 'Sample butter'), 'quantity': 50, 'unit': 'g'},
                {'ingredient_id': seeded(client, 'Sample flour'), 'quantity': 100, 'unit': 'g'},
                {'ingredient_id': seeded(client, 'Egg'), 'quantity': 1},
            ],
        },
    )


def test_two_recipes_sharing_butter_at_different_scales(client, cake, cookies):
    body = combined(client, {'recipe_id': cake['cake']['id']}, {'recipe_id': cookies['id'], 'factor': 2})

    assert body['units'] == 'metric_weight'
    assert [(s['recipe_id'], s['title'], s['variant'], s['factor'], s['yield_text']) for s in body['sources']] == [
        (cake['cake']['id'], 'Sample layer cake', None, 1, None),
        (cookies['id'], 'Sample cookies', None, 2, '24 cookies'),  # 2 x 12 cookies
    ]
    # Butter: the cake's 2 x 100 g + 150 g + 25 g = 375 g, and the cookies' 2 x 50 g = 100 g: 475 g.
    assert totals(body, 'Sample butter') == ['475 g']
    assert shares(body, 'Sample butter') == [(0, ['375 g']), (1, ['100 g'])]
    # Flour: 2 x 120 g = 240 g, and 2 x 100 g = 200 g: 440 g.
    assert totals(body, 'Sample flour') == ['440 g']
    # Eggs: 2 x 2 = 4 US large from the cake, 2 x 1 = 2 from the cookies: 6 large, 300 g, still a count.
    (eggs,) = item(body, 'Egg')['required']['totals']
    assert (eggs['text'], eggs['weight_text'], eggs['item_size']) == ('6', '300 g', 'l')
    assert [(s['source'], [t['weight_text'] for t in s['required']]) for s in item(body, 'Egg')['by_source']] == [
        (0, ['200 g']),
        (1, ['100 g']),
    ]
    # Icing sugar is the cake's alone.
    assert shares(body, 'Sample icing sugar') == [(0, ['300 g'])]
    assert body['flagged'] == [] and body['needs_review'] == []


def test_a_target_yield_scales_one_recipe_of_several(client, cake, cookies):
    chosen = {'recipe_id': cookies['id'], 'yield_amount': 36}  # 36 cookies of a recipe for 12: x3
    body = combined(client, chosen, {'recipe_id': cookies['id']})
    assert [(s['factor'], s['yield_quantity'], s['yield_unit']) for s in body['sources']] == [
        (3, 36, 'cookies'),
        (1, 12, 'cookies'),
    ]
    # The same recipe twice: 3 x 50 g + 50 g = 200 g butter, each share apart.
    assert totals(body, 'Sample butter') == ['200 g']
    assert shares(body, 'Sample butter') == [(0, ['150 g']), (1, ['50 g'])]


def test_a_variant_and_its_base_together(client, cake):
    cake_id, vegan_id = cake['cake']['id'], cake['vegan']['id']
    body = combined(client, {'recipe_id': cake_id}, {'recipe_id': cake_id, 'variant_id': vegan_id, 'factor': 2})
    assert body['sources'][1]['variant'] == {'id': vegan_id, 'name': 'Vegan', 'status': 'ok'}
    # Butter: the cake's 375 g; the vegan cake's sponges use oil, so 2 x (150 g + 25 g) = 350 g. 725 g.
    assert totals(body, 'Sample butter') == ['725 g']
    assert shares(body, 'Sample butter') == [(0, ['375 g']), (1, ['350 g'])]
    # Eggs only from the base (the vegan sponge removes them): 4 large.
    assert [s['source'] for s in item(body, 'Egg')['by_source']] == [0]
    # Oil only from the variant: 2 x 2 sponges x ½ cup = 2 cups.
    assert [s['source'] for s in item(body, 'Sample oil')['by_source']] == [1]
    entered = combined(
        client, {'recipe_id': cake_id}, {'recipe_id': cake_id, 'variant_id': vegan_id, 'factor': 2}, units='as_entered'
    )
    assert totals(entered, 'Sample oil') == ['2 cups']


def test_unconvertible_parts_stay_beside_the_total_and_say_where_from(client, cake, pantry):
    milk = seeded(client, 'Sample milk')
    tomatoes = seeded(client, 'Sample tomatoes')
    dip = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample dip',
            'lines': [
                {'ingredient_id': tomatoes, 'quantity': 400, 'unit': 'g'},
                {'ingredient_id': milk, 'quantity': 100, 'unit': 'g'},
            ],
        },
    )
    body = combined(client, {'recipe_id': pantry['id']}, {'recipe_id': dip['id']}, {'recipe_id': cake['cake']['id']})
    # Tomatoes: the dip's 400 g is summed; the tart's "2 cans" (free text) is summed by its unit beside it, never
    # converted, and is the tart's share.
    assert totals(body, 'Sample tomatoes') == ['400 g', '2 cans']
    assert shares(body, 'Sample tomatoes') == [(0, ['2 cans']), (1, ['400 g'])]
    assert item(body, 'Sample tomatoes')['required']['others'] == []
    # Milk has no density: the dip's 100 g and the cake's 2 tbsp stay two totals, never one guessed.
    (grams, spoons) = item(body, 'Sample milk')['required']['totals']
    assert (grams['text'], spoons['text'], spoons['note']) == ('100 g', '2 tbsp', 'missing_density')
    # Optional hazelnuts are their own total, and the tart's flags say they are the tart's.
    assert totals(body, 'Sample hazelnuts') == ['20 g']
    assert totals(body, 'Sample hazelnuts', 'optional') == ['50 g']
    assert shares(body, 'Sample hazelnuts', 'optional') == [(0, ['50 g'])]
    assert [(f['title'], f['problem'], f['source']) for f in body['flagged']] == [
        ('Sample praline', 'amount_unknown', 0),
        ('Sample mystery sauce', 'no_lines', 0),
    ]


def test_too_many_or_no_recipes_are_refused(client, cookies):
    one = {'recipe_id': cookies['id']}
    assert client.post('/api/shopping-list', json={'recipes': [one] * 30}).status_code == 200
    too_many = client.post('/api/shopping-list', json={'recipes': [one] * 31})
    assert too_many.status_code == 422
    assert too_many.json()['detail'][0]['loc'] == ['body', 'recipes']
    assert client.post('/api/shopping-list', json={'recipes': []}).status_code == 422


def test_a_bad_scale_is_refused_at_its_recipe(client, cookies):
    one = {'recipe_id': cookies['id']}
    both = {'recipe_id': cookies['id'], 'factor': 2, 'yield_amount': 24}
    response = client.post('/api/shopping-list', json={'recipes': [one, both]})
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'recipes', 1, 'yield_amount']
    huge = client.post('/api/shopping-list', json={'recipes': [{'recipe_id': cookies['id'], 'factor': 1001}]})
    assert huge.status_code == 422


def test_a_missing_recipe_or_a_variant_of_another_recipe_is_404(client, cake, cookies):
    missing = {'recipe_id': '00000000-0000-4000-8000-000000000000'}
    assert client.post('/api/shopping-list', json={'recipes': [missing]}).status_code == 404
    elsewhere = {'recipe_id': cookies['id'], 'variant_id': cake['vegan']['id']}
    assert client.post('/api/shopping-list', json={'recipes': [elsewhere]}).status_code == 404


def test_counts_with_no_weight_are_summed_as_counts(client):
    lemon = ingredient(client, 'Sample lemon')  # no weight per item
    garlic = ingredient(client, 'Sample garlic')
    curd = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample curd',
            'yield_quantity': 1,
            'yield_unit': 'jar',
            'lines': [
                {'ingredient_id': lemon, 'quantity': 3},
                {'ingredient_id': garlic, 'quantity': 1, 'unit': 'clove'},
            ],
        },
    )
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample lemon cake',
            'lines': [
                {'ingredient_id': lemon, 'quantity': 3},
                {'sub_recipe_id': curd['id'], 'quantity': 1.5, 'unit': 'x'},
                {'ingredient_id': lemon, 'quantity': 2, 'item_size': 's'},
                {'ingredient_id': garlic, 'quantity': 2, 'unit': 'cloves'},
            ],
        },
    )
    body = shopping(client, f'/api/recipes/{cake["id"]}', units='as_entered')
    # 3 lemons + 1.5 x 3 lemons = 7.5 lemons, shown as a count is: "7½". The 2 small lemons are a count of their own.
    lemons = item(body, 'Sample lemon')['required']['totals']
    assert [(t['text'], t['item_size'], t['weight_text']) for t in lemons] == [('7½', 'each', None), ('2', 's', None)]
    # 1.5 x 1 clove + 2 cloves = 3.5 cloves: "clove" and "cloves" are one unit.
    assert totals(body, 'Sample garlic') == ['3½ cloves']


def flan(client):
    """Sample flan (US): 2 large eggs, and a custard of no region with 1 large egg."""
    egg = seeded(client, 'Egg')  # US large 50 g, EU large 60 g: regional only
    custard = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample custard',
            'yield_quantity': 1,
            'yield_unit': 'bowl',
            'lines': [{'ingredient_id': egg, 'quantity': 1}],
        },
    )
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Sample flan',
            'region': 'us',
            'lines': [
                {'ingredient_id': egg, 'quantity': 2},
                {'sub_recipe_id': custard['id'], 'quantity': 1, 'unit': 'x'},
            ],
        },
    )


def test_eggs_of_unknown_region_are_taken_as_the_kitchens_and_said_to_be(client):
    recipe = flan(client)
    assert client.put('/api/settings/kitchen-region', json={'region': 'eu'}).status_code == 200
    # 2 US large = 100 g; the custard's large egg, of no region, is taken as an EU large, 60 g: 160 g. In EU eggs:
    # L 2.67 -> 3 = 180 g (+12.5 %), M 3.14 -> 3 = 153 g (-4.4 %): 3 medium. The assumption is said.
    (eggs,) = item(shopping(client, f'/api/recipes/{recipe["id"]}'), 'Egg')['required']['totals']
    assert (eggs['text'], eggs['weight_text'], eggs['item_size'], eggs['note']) == ('160 g', None, None, None)
    assert eggs['translation'] == {
        'count': 3,
        'count_text': '3',
        'item_size': 'm',
        'display_name': 'eggs',
        'weight_text': '160 g',
    }
    assert eggs['assumed'] == {'count': 1, 'text': '1', 'region': 'eu'}


def test_with_no_kitchen_region_eggs_of_unknown_region_are_counted_apart(client):
    recipe = flan(client)
    # No kitchen region: nothing to take the custard's egg as. 2 US large (100 g), and 1 large of unknown region with
    # no grams beside it, never folded into the US eggs.
    found = item(shopping(client, f'/api/recipes/{recipe["id"]}'), 'Egg')['required']['totals']
    assert [(t['text'], t['weight_text'], t['item_size'], t['note'], t['assumed']) for t in found] == [
        ('2', '100 g', 'l', None, None),
        ('1', None, 'l', 'region_unknown', None),
    ]
    assert [t['translation'] for t in found] == [None, None]


def test_eggs_of_two_regions_merge_into_a_half_or_one_decimal_of_the_kitchens(client):
    egg = seeded(client, 'Egg')
    brioche = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample brioche',
            'region': 'eu',
            'yield_quantity': 1,
            'yield_unit': 'loaf',
            'lines': [{'ingredient_id': egg, 'quantity': 1}],
        },
    )
    half = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample pancakes',
            'region': 'us',
            'lines': [{'ingredient_id': egg, 'quantity': 1}, {'ingredient_id': egg, 'quantity': 25, 'unit': 'g'}],
        },
    )
    tenth = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample buns',
            'region': 'us',
            'lines': [
                {'ingredient_id': egg, 'quantity': 1},
                {'sub_recipe_id': brioche['id'], 'quantity': 1, 'unit': 'x'},
            ],
        },
    )
    assert client.put('/api/settings/kitchen-region', json={'region': 'eu'}).status_code == 200
    # 1 US large (50 g) + 25 g = 75 g. No whole EU egg within 5 % (1 L 60 g, 1 M 51 g); 1½ M = 76.5 g (+2 %).
    (eggs,) = item(shopping(client, f'/api/recipes/{half["id"]}'), 'Egg')['required']['totals']
    assert eggs['translation'] == {
        'count': 1.5,
        'count_text': '1½',
        'item_size': 'm',
        'display_name': 'eggs',
        'weight_text': '75 g',
    }
    # 1 US large (50 g) + 1 EU large (60 g) = 110 g. 2 L is +9.1 %, 2 M -7.3 %, and a half rounds to those same
    # counts: one decimal, 1.8 L (108 g).
    (eggs,) = item(shopping(client, f'/api/recipes/{tenth["id"]}'), 'Egg')['required']['totals']
    assert eggs['translation'] == {
        'count': 1.8,
        'count_text': '1.8',
        'item_size': 'l',
        'display_name': 'eggs',
        'weight_text': '110 g',
    }
    # Not under other units: the cook asked for those.
    (eggs,) = item(shopping(client, f'/api/recipes/{tenth["id"]}', units='as_entered'), 'Egg')['required']['totals']
    assert eggs['translation'] is None


def test_free_text_units_are_summed_by_unit(client):
    beans = ingredient(client, 'Sample beans')
    chili = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample chili',
            'yield_quantity': 1,
            'yield_unit': 'pot',
            'lines': [{'ingredient_id': beans, 'quantity_text': '2', 'quantity': 2, 'unit': 'Cans'}],
        },
    )
    party = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample party',
            'lines': [
                {'ingredient_id': beans, 'quantity_text': '2', 'quantity': 2, 'unit': 'cans'},
                {'sub_recipe_id': chili['id'], 'quantity': 2, 'unit': 'x'},
                {'ingredient_id': beans, 'quantity_text': '1', 'quantity': 1, 'unit': 'jar'},
            ],
        },
    )
    # 2 cans + 2 x 2 Cans = 6 cans, one unit whatever the case; the jar is another: 1 jar.
    body = shopping(client, f'/api/recipes/{party["id"]}')
    assert totals(body, 'Sample beans') == ['6 cans', '1 jar']
    assert others(body, 'Sample beans') == []


def test_free_text_units_of_one_size_are_summed_and_name_the_size(client):
    # "2 small cans" + "1 small can" are one count, 3 cans, of small ones: the size comes back as the API's key, 's'.
    # A free-text total's size was the line's text, not an ItemSize, and reading `.value` of it failed (#372).
    tomatoes = ingredient(client, 'Sample tomatoes')
    stew = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample stew',
            'lines': [
                {'ingredient_id': tomatoes, 'quantity_text': '2', 'quantity': 2, 'unit': 'cans', 'item_size': 's'},
                {'ingredient_id': tomatoes, 'quantity_text': '1', 'quantity': 1, 'unit': 'can', 'item_size': 's'},
            ],
        },
    )
    body = shopping(client, f'/api/recipes/{stew["id"]}')
    (total,) = item(body, 'Sample tomatoes')['required']['totals']
    assert (total['text'], total['item_size']) == ('3 cans', 's')


def test_amount_words_are_summed_by_word_and_never_scaled(client):
    salt = ingredient(client, 'Sample salt')
    stock = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample stock',
            'yield_quantity': 1,
            'yield_unit': 'pot',
            'lines': [{'ingredient_id': salt, 'quantity_text': 'pinch of'}],
        },
    )
    soup = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample soup',
            'lines': [
                {'ingredient_id': salt, 'quantity_text': 'a pinch'},
                {'sub_recipe_id': stock['id'], 'quantity': 1, 'unit': 'x'},
                {'ingredient_id': salt, 'quantity_text': 'a dash'},
                {'ingredient_id': salt, 'quantity_text': 'to taste'},
            ],
        },
    )
    body = shopping(client, f'/api/recipes/{soup["id"]}', factor=3)
    # Made 3 times, still a pinch + a pinch = 2 pinches, and 1 dash apart: as written, at any scale.
    found = item(body, 'Sample salt')['required']['totals']
    assert [(t['text'], t['not_scaled'], t['note']) for t in found] == [
        ('2 pinches', True, None),
        ('1 dash', True, None),
    ]
    # "To taste" is listed, never summed.
    assert others(body, 'Sample salt') == [(None, 'to taste', 'unmeasured', 'Sample soup')]


def test_counts_and_pinches_across_recipes_with_each_share(client):
    lemon = ingredient(client, 'Sample lemon')  # no weight per item
    salt = ingredient(client, 'Sample salt')
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample cake',
            'lines': [{'ingredient_id': lemon, 'quantity': 3}, {'ingredient_id': salt, 'quantity_text': 'a pinch'}],
        },
    )
    tart = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample tart',
            'lines': [{'ingredient_id': lemon, 'quantity': 3}, {'ingredient_id': salt, 'quantity_text': 'a pinch'}],
        },
    )
    body = combined(client, {'recipe_id': cake['id']}, {'recipe_id': tart['id'], 'factor': 1.5}, units='as_entered')
    # 3 lemons + 1.5 x 3 = 4.5 lemons: 7.5, shown "7½"; each share a count: the cake 3, the tart 4½.
    assert totals(body, 'Sample lemon') == ['7½']
    assert shares(body, 'Sample lemon') == [(0, ['3']), (1, ['4½'])]
    # A pinch each, as written whatever the tart's scale: 2 pinches, 1 each.
    assert totals(body, 'Sample salt') == ['2 pinches']
    assert shares(body, 'Sample salt') == [(0, ['1 pinch']), (1, ['1 pinch'])]


def test_shares_of_eggs_in_the_kitchens_own_add_up_to_the_total(client):
    egg = seeded(client, 'Egg')  # US large 50 g; EU medium 51 g, large 60 g
    cake = post(
        client,
        '/api/recipes',
        {'title': 'Sample cake', 'region': 'us', 'lines': [{'ingredient_id': egg, 'quantity': 2}]},
    )
    tart = post(client, '/api/recipes', {'title': 'Sample tart', 'lines': [{'ingredient_id': egg, 'quantity': 2}]})
    assert client.put('/api/settings/kitchen-region', json={'region': 'eu'}).status_code == 200
    body = combined(client, {'recipe_id': cake['id']}, {'recipe_id': tart['id']})
    # 2 US large = 100 g; the tart has no region, so its 2 large are taken as EU large, 120 g, and said so: 220 g.
    # No whole EU egg within 5 % (4 L +9.1 %, 4 M -7.3 %); 3½ large = 210 g (-4.5 %). The shares in halves of a 60 g
    # egg: the cake 100/30 = 3.33 halves, the tart 120/30 = 4; rounded down, 3 + 4 = 7 halves: 1½ + 2 = 3½.
    (eggs,) = item(body, 'Egg')['required']['totals']
    assert (eggs['translation']['count_text'], eggs['translation']['item_size']) == ('3½', 'l')
    assert eggs['assumed'] == {'count': 2, 'text': '2', 'region': 'eu'}
    by_share = [(s['source'], s['required']) for s in item(body, 'Egg')['by_source']]
    assert [
        (source, t['translation']['count_text'], t['translation']['item_size'], t['translation']['weight_text'])
        for source, (t,) in by_share
    ] == [(0, '1½', 'l', '100 g'), (1, '2', 'l', '120 g')]


def test_a_part_listed_as_written_names_its_free_text_unit_once(client):
    # #148: a sub-recipe line of unknown amount lists its lines as written; "2 sprigs" typed with the unit
    # "sprigs" reads "2 sprigs", not "2 sprigs sprigs".
    thyme = ingredient(client, 'Sample thyme')
    syrup = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample syrup',
            'yield_quantity': 300,
            'yield_unit': 'ml',
            'lines': [{'ingredient_id': thyme, 'quantity_text': '2 sprigs', 'quantity': 2, 'unit': 'sprigs'}],
        },
    )
    drink = post(client, '/api/recipes', {'title': 'Sample drink', 'lines': [{'sub_recipe_id': syrup['id']}]})
    body = shopping(client, f'/api/recipes/{drink["id"]}')
    assert others(body, 'Sample thyme') == [('2 sprigs', '2 sprigs', 'sub_recipe_amount_unknown', 'Sample syrup')]


def test_a_count_with_no_weight_keeps_its_note_in_imperial(client, pantry):
    # As in Metric: 2 x 1 lemon with no weight per item stays a count, saying why it has no weight (#169).
    body = shopping(client, f'/api/recipes/{pantry["id"]}', factor=2, units='imperial')
    (lemon,) = item(body, 'Sample lemon')['required']['totals']
    assert (lemon['text'], lemon['weight_text'], lemon['note']) == ('2', None, 'missing_weight_per_item')


def test_items_are_grouped_by_top_level_category_with_uncategorised_last(client):
    # Invented: Dairy > Butter, and Baking. Butter's category is under Dairy, so it is in Dairy.
    dairy = post(client, '/api/ingredient-categories', {'name': 'Sample dairy'})['id']
    butter_cat = post(client, '/api/ingredient-categories', {'name': 'Sample butters', 'parent_id': dairy})['id']
    baking = post(client, '/api/ingredient-categories', {'name': 'Sample baking'})['id']
    butter = ingredient(client, 'Sample butter', category_id=butter_cat)
    milk = ingredient(client, 'Sample milk', category_id=dairy)
    flour = ingredient(client, 'Sample flour', category_id=baking)
    zest = ingredient(client, 'Sample zest')  # no category
    apricot = ingredient(client, 'Sample apricot')  # no category
    lines = [{'ingredient_id': food, 'quantity': 10, 'unit': 'g'} for food in (zest, milk, butter, apricot, flour)]
    recipe = post(client, '/api/recipes', {'title': 'Sample bake', 'lines': lines})
    body = shopping(client, f'/api/recipes/{recipe["id"]}')
    # Groups by name: Sample baking, then Sample dairy; uncategorised last; names in order inside each.
    assert [(i['name'], i['category'] and i['category']['name']) for i in body['items']] == [
        ('Sample flour', 'Sample baking'),
        ('Sample butter', 'Sample dairy'),
        ('Sample milk', 'Sample dairy'),
        ('Sample apricot', None),
        ('Sample zest', None),
    ]
    assert item(body, 'Sample butter')['category'] == {'id': dairy, 'name': 'Sample dairy'}

    combined = client.post('/api/shopping-list', json={'recipes': [{'recipe_id': recipe['id']}]})
    assert combined.status_code == 200, combined.text
    assert [i['name'] for i in combined.json()['items']] == [i['name'] for i in body['items']]
    assert combined.json()['items'][1]['category'] == {'id': dairy, 'name': 'Sample dairy'}


# --- whole items to buy, staples, and what a tick is compared by (#380) ---------------------------------


def bought(body, name, which='required'):
    return [(t['text'], t['buy_text']) for t in item(body, name)[which]['totals']]


def needs(body, name):
    return {need['what']: need['amount'] for need in item(body, name)['needs']}


@pytest.fixture
def curd(client):
    """Sample curd: 3 lemons, 3 cloves, 201 g sugar, 3 jars, 3 eggs of no region, and an optional lemon."""
    client.put('/api/settings/kitchen-region', json={'region': 'eu'}).raise_for_status()
    lemon = ingredient(client, 'Sample lemon')  # no weight per item
    lines = [
        {'ingredient_id': lemon, 'quantity': 3},
        {'ingredient_id': ingredient(client, 'Sample garlic'), 'quantity': 3, 'unit': 'cloves'},
        {'ingredient_id': ingredient(client, 'Sample sugar'), 'quantity': 201, 'unit': 'g'},
        {'ingredient_id': ingredient(client, 'Sample chutney'), 'quantity': 3, 'unit': 'jars'},
        {'ingredient_id': seeded(client, 'Egg'), 'quantity': 3},
        {'ingredient_id': lemon, 'quantity': 1, 'optional': True},
    ]
    return post(client, '/api/recipes', {'title': 'Sample curd', 'lines': lines})


def test_a_fraction_of_a_whole_item_says_how_many_to_buy(client, curd):
    body = shopping(client, f'/api/recipes/{curd["id"]}', factor=0.5)
    assert bought(body, 'Sample lemon') == [('1½', '2')]
    assert bought(body, 'Sample lemon', 'optional') == [('½', '1')]
    assert bought(body, 'Sample garlic') == [('1½ cloves', '2 cloves')]
    # 1.5 EU large eggs (90 g): counted, so 2 to buy, the need and its grams still said.
    (eggs,) = item(body, 'Egg')['required']['totals']
    assert (eggs['text'], eggs['weight_text'], eggs['buy_text']) == ('1½', '90 g', '2')
    # Never a weight (100.5 g), nor a unit the catalogue does not know to be whole items ("jars" could be "handfuls").
    assert bought(body, 'Sample sugar') == [('101 g', None)]
    assert bought(body, 'Sample chutney') == [('1½ jars', None)]


def test_whole_counts_and_small_parts_of_one(client, curd):
    path = f'/api/recipes/{curd["id"]}'
    assert bought(shopping(client, path), 'Sample lemon') == [('3', None)]
    # 0.6 of a lemon reads ½, and 0.15 of one reads "<½": one to buy, either way.
    assert bought(shopping(client, path, factor=0.2), 'Sample lemon') == [('½', '1')]
    assert bought(shopping(client, path, factor=0.05), 'Sample lemon') == [('<½', '1')]
    # 2.1 lemons read "2", as on the recipe page: rounding up starts from the number the cook is shown.
    assert bought(shopping(client, path, factor=0.7), 'Sample lemon') == [('2', None)]


def test_a_count_shown_as_a_weight_is_not_rounded_up(client):
    onion = ingredient(client, 'Sample onion', item_weights={'each': {'weight_g': 150}})
    lines = [{'ingredient_id': onion, 'quantity': 1.5}]
    path = f'/api/recipes/{post(client, "/api/recipes", {"title": "Sample soup", "lines": lines})["id"]}'
    assert bought(shopping(client, path), 'Sample onion') == [('225 g', None)]
    assert bought(shopping(client, path, units='as_entered'), 'Sample onion') == [('1½', '2')]


def test_eggs_given_in_the_kitchens_own_are_rounded_up_in_its_size(client):
    # 1 US large + 1 EU large = 110 g: 1.8 EU large, so 2 to buy. 2 US large (100 g) are 2 medium: whole already.
    client.put('/api/settings/kitchen-region', json={'region': 'eu'}).raise_for_status()
    egg = seeded(client, 'Egg')
    us, eu, two = [
        post(
            client,
            '/api/recipes',
            {'title': title, 'region': region, 'lines': [{'ingredient_id': egg, 'quantity': quantity}]},
        )['id']
        for title, region, quantity in [('Sample us bun', 'us', 1), ('Sample eu bun', 'eu', 1), ('Sample pie', 'us', 2)]
    ]
    body = combined(client, {'recipe_id': us}, {'recipe_id': eu})
    (eggs,) = item(body, 'Egg')['required']['totals']
    assert (eggs['translation']['count_text'], eggs['translation']['item_size'], eggs['buy_text']) == ('1.8', 'l', '2')
    # A recipe's share is what it needs, not what to buy: rounded each, they would not add up.
    assert [share['required'][0]['buy_text'] for share in item(body, 'Egg')['by_source']] == [None, None]
    (eggs,) = item(combined(client, {'recipe_id': two}), 'Egg')['required']['totals']
    assert (eggs['translation']['count_text'], eggs['buy_text']) == ('2', None)


def test_water_and_salt_are_staples_whatever_they_are_called(client):
    water, salt, sea_salt = (seeded(client, name) for name in ('Water', 'Salt', 'Sea salt'))
    stored = client.get(f'/api/ingredients/{salt}').json()
    renamed = {key: value for key, value in stored.items() if key not in ('id', 'display_as_count')}
    response = client.put(f'/api/ingredients/{salt}', json=renamed | {'name': 'Invented house salt'})
    assert response.status_code == 200, response.text
    lines = [{'ingredient_id': found, 'quantity': 5, 'unit': 'g'} for found in (water, salt, sea_salt)]
    lines.append({'ingredient_id': ingredient(client, 'Sample water biscuit'), 'quantity': 5, 'unit': 'g'})
    recipe = post(client, '/api/recipes', {'title': 'Sample brine', 'lines': lines})
    body = shopping(client, f'/api/recipes/{recipe["id"]}')
    assert {i['name']: i['staple'] for i in body['items']} == {
        'Water': True,
        'Invented house salt': True,
        'Sea salt': False,
        'Sample water biscuit': False,
    }


def test_needs_are_the_same_in_any_units_and_grow_with_the_scale(client, curd):
    path = f'/api/recipes/{curd["id"]}'
    body = shopping(client, path)
    assert needs(body, 'Sample sugar') == {'g': 201}
    assert needs(body, 'Sample lemon') == {'count piece each': 3, 'optional count piece each': 1}
    assert needs(body, 'Sample garlic') == {'count clove each': 3}
    assert needs(body, 'Sample chutney') == {'unit jar': 3}
    assert needs(body, 'Egg') == {'g': 180}  # 3 large of no region, taken as the EU kitchen's: 60 g each
    for units in ('as_entered', 'metric_volume', 'imperial'):
        assert [i['needs'] for i in shopping(client, path, units=units)['items']] == [i['needs'] for i in body['items']]
    # Exact, not as rounded to show: 100.5 g.
    assert needs(shopping(client, path, factor=0.5), 'Sample sugar') == {'g': 100.5}


def share_needs(body, name):
    return [{need['what']: need['amount'] for need in share['needs']} for share in item(body, name)['by_source']]


def test_each_recipes_needs_add_up_to_the_items(client, curd):
    # The curd at 1 and at 0.5: 3 + 1.5 lemons, 1 + 0.5 optional; 201 + 100.5 g of sugar.
    body = combined(client, {'recipe_id': curd['id']}, {'recipe_id': curd['id'], 'factor': 0.5})
    assert needs(body, 'Sample lemon') == {'count piece each': 4.5, 'optional count piece each': 1.5}
    assert share_needs(body, 'Sample lemon') == [
        {'count piece each': 3, 'optional count piece each': 1},
        {'count piece each': 1.5, 'optional count piece each': 0.5},
    ]
    assert share_needs(body, 'Sample sugar') == [{'g': 201}, {'g': 100.5}]
    assert share_needs(body, 'Egg') == [{'g': 180}, {'g': 90}]


def test_needs_are_in_grams_wherever_a_density_gives_them(client):
    # 100 g, and 200 ml at 0.5 g/ml = 100 g: one kind of need, whichever of the two is on the list.
    syrup = ingredient(client, 'Sample syrup', density_g_per_ml=0.5)
    weighed, poured = [
        post(
            client,
            '/api/recipes',
            {'title': title, 'lines': [{'ingredient_id': syrup, 'quantity': quantity, 'unit': unit}]},
        )['id']
        for title, quantity, unit in [('Sample weighed bun', 100, 'g'), ('Sample poured bun', 200, 'ml')]
    ]
    body = combined(client, {'recipe_id': weighed}, {'recipe_id': poured})
    assert needs(body, 'Sample syrup') == {'g': 200}
    assert share_needs(body, 'Sample syrup') == [{'g': 100}, {'g': 100}]
    assert needs(shopping(client, f'/api/recipes/{poured}'), 'Sample syrup') == {'g': 100}


def test_a_line_that_cannot_be_summed_is_a_need_too(client, pantry):
    body = shopping(client, f'/api/recipes/{pantry["id"]}')
    assert needs(body, 'Sample vanilla') == {'line Sample tart: to taste': 1}
    # 20 g needed, 50 g optional, and the praline's 150 g, whose share is unknown: never counted as 150 g.
    assert needs(body, 'Sample hazelnuts') == {'g': 20, 'optional g': 50, 'optional line Sample praline: 150 g': 1}
    # And its recipe's: chosen alone, its share is all of it.
    body = combined(client, {'recipe_id': pantry['id']})
    assert share_needs(body, 'Sample vanilla') == [{'line Sample tart: to taste': 1}]
    assert share_needs(body, 'Sample hazelnuts') == [needs(body, 'Sample hazelnuts')]


def test_amount_words_are_needs_by_word(client):
    salt = ingredient(client, 'Sample salt')
    lines = [{'ingredient_id': salt, 'quantity_text': text} for text in ('a pinch', 'a pinch', 'a dash')]
    recipe = post(client, '/api/recipes', {'title': 'Sample broth', 'lines': lines})
    assert needs(shopping(client, f'/api/recipes/{recipe["id"]}'), 'Sample salt') == {'word pinch': 2, 'word dash': 1}


def test_a_need_a_little_over_what_is_shown_says_so(client, curd):
    path = f'/api/recipes/{curd["id"]}'

    def over(name, **params):
        (total,) = item(shopping(client, path, **params), name)['required']['totals']
        return total['text'], total['buy_text'], total['needs_over']

    # 3 x 0.7 = 2.1 lemons read "2": bought as 2, so the row must say that is a little short.
    assert over('Sample lemon', factor=0.7) == ('2', None, True)
    assert over('Sample garlic', factor=0.7) == ('2 cloves', None, True)
    assert over('Sample chutney', factor=0.7) == ('2 jars', None, True)
    # 1.8 read "2" and 1.5 bought as 2 cover the need; 3 is exact.
    assert over('Sample lemon', factor=0.6) == ('2', None, False)
    assert over('Sample lemon', factor=0.5) == ('1½', '2', False)
    assert over('Sample lemon') == ('3', None, False)
    # 1.62 lemons read "1½" but 2 are bought. 201 x 0.7 = 140.7 g: a weight is rounded as every page does.
    assert over('Sample lemon', factor=0.54) == ('1½', '2', False)
    assert over('Sample sugar', factor=0.7) == ('141 g', None, False)


def test_a_variants_list_scaled_to_a_target_yield_takes_its_own_yield(client):
    # Patch format v2 (#287): an invented sponge makes 2 layers (or 18 cupcakes) from 240 g flour; its variant makes
    # 24 cupcakes. 36 of the variant's 24 cupcakes is x1.5: 1.5 x 240 g = 360 g flour (of the base's 18, x2, 480 g).
    flour = ingredient(client, 'Sample cupcake flour')
    sponge = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample cupcake sponge',
            'yield_quantity': 2,
            'yield_unit': 'layers',
            'extra_yields': [{'quantity': 18, 'unit': 'cupcakes'}],
            'lines': [{'ingredient_id': flour, 'quantity': 240, 'unit': 'g'}],
        },
    )
    meta = {'op': 'set_meta', 'yield_quantity': 24, 'yield_unit': 'cupcakes', 'yield_label': None, 'extra_yields': []}
    cupcakes = post(client, f'/api/recipes/{sponge["id"]}/variants', {'name': 'Cupcakes', 'operations': [meta]})
    body = shopping(
        client, f'/api/recipes/{sponge["id"]}/variants/{cupcakes["id"]}', yield_amount=36, yield_unit='cupcakes'
    )
    assert body['factor'] == 1.5
    assert totals(body, 'Sample cupcake flour') == ['360 g']
    base = shopping(client, f'/api/recipes/{sponge["id"]}', yield_amount=36, yield_unit='cupcakes')
    assert (base['factor'], totals(base, 'Sample cupcake flour')) == (2, ['480 g'])
