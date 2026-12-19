"""The default display as a baker measures (#169): the recipe view, step portions and the shopping list.

State is built through the API with invented recipes and the seeded catalogue (0003/0004, measured as 0017 seeds
it): whole milk 1.031 g/ml and vanilla extract 0.879 (pour), baking powder 0.933, honey 1.433 and all-purpose
flour 0.528 (weigh), almond extract (pour, no density). 1 US tsp = 4.92892159375 ml, 1 US cup = 236.5882365 ml.
Every expected string is worked out by hand in the comments.
"""

import pytest
from fastapi.testclient import TestClient

from recipeasy.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def post(client, path, body):
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def seeded(client, name):
    response = client.get('/api/ingredients/lookup', params={'name': name})
    assert response.status_code == 200, response.text
    return response.json()['id']


def view(client, recipe_id, **params):
    response = client.get(f'/api/recipes/{recipe_id}/view', params=params)
    assert response.status_code == 200, response.text
    return response.json()


def shown(body):
    return [(line['text'], line['display_name'], line['weight_text'], line['note']) for line in body['lines']]


@pytest.fixture
def cake(client):
    """Sample honey cake, every kind of line, with a step taking half the vanilla and 2 g of baking powder."""
    lines = [
        ('Vanilla extract', 1, 'tsp'),
        ('Baking powder', 3, 'g'),
        ('Whole milk', 250, 'ml'),
        ('Honey', 100, 'g'),
        ('Honey', 200, 'ml'),
        ('Almond extract', 1, 'tsp'),
        ('All-purpose flour', 2, 'cup'),
    ]
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Sample honey cake',
            'region': 'us',
            'lines': [
                {'ingredient_id': seeded(client, name), 'quantity': quantity, 'unit': unit}
                for name, quantity, unit in lines
            ],
            'steps': [
                {
                    'text': 'Whisk the vanilla and baking powder into the milk.',
                    'input_lines': [0, 1, 2],
                    'portions': [{'line': 0, 'text': '1/2'}, {'line': 1, 'text': '2 g'}],
                }
            ],
        },
    )


def test_the_recipe_view_shows_each_line_as_a_baker_measures_it(client, cake):
    assert shown(view(client, cake['id'])) == [
        ('1 tsp', 'vanilla extract', '4.5 g', None),  # 4.929 ml x 0.879 = 4.33 g
        ('¾ tsp', 'baking powder', '3 g', None),  # 3 / 0.933 = 3.22 ml = 0.65 tsp: ¾ tsp is 15 % over
        ('250 ml', 'whole milk', None, None),  # poured
        ('100 g', 'honey', None, None),  # sticky: weighed
        ('287 g', 'honey', None, None),  # 200 ml x 1.433 = 286.6 g
        ('1 tsp', 'almond extract', None, 'missing_density'),  # no density: as typed, never guessed
        ('250 g', 'all-purpose flour', None, None),  # 473.18 ml x 0.528 = 249.8 g
    ]


def test_a_scaled_recipe_shows_its_scaled_spoons(client, cake):
    lines = shown(view(client, cake['id'], factor=0.5))
    # ½ tsp vanilla = 2.46 ml x 0.879 = 2.17 g -> 2 g; 1.5 g baking powder = 1.61 ml = 0.33 tsp: ¼ tsp is 25 % off,
    # ½ tsp 52 %: grams alone; 125 ml milk.
    assert lines[:3] == [
        ('½ tsp', 'vanilla extract', '2 g', None),
        ('1.5 g', 'baking powder', None, None),
        ('125 ml', 'whole milk', None, None),
    ]


def test_other_units_are_unchanged(client, cake):
    volume = shown(view(client, cake['id'], units='metric_volume'))
    assert [text for text, _, _, _ in volume[:4]] == ['5 ml', '3 ml', '250 ml', '70 ml']  # 100 / 1.433 = 69.8 ml
    assert all(weight is None for _, _, weight, _ in volume)
    entered = shown(view(client, cake['id'], units='as_entered'))
    assert [text for text, _, _, _ in entered[:3]] == ['1 tsp', '3 g', '250 ml']


def test_step_portions_show_spoons_with_their_grams(client, cake):
    step = view(client, cake['id'])['steps'][0]
    vanilla, powder = cake['lines'][0]['id'], cake['lines'][1]['id']
    # Half the vanilla: ½ tsp, 2.17 g -> 2 g. 2 g of baking powder = 2.14 ml = 0.43 tsp: ½ tsp is 15 % over.
    assert (step['portions'][vanilla]['amount_text'], step['portions'][vanilla]['weight_text']) == ('½ tsp', '2 g')
    assert (step['portions'][powder]['text'], step['portions'][powder]['weight_text']) == ('½ tsp', '2 g')


def test_measured_as_follows_the_ingredient_editor(client, cake):
    honey_id = seeded(client, 'Honey')
    honey = client.get(f'/api/ingredients/{honey_id}').json()
    body = {key: value for key, value in honey.items() if key not in ('id', 'display_as_count')}
    assert client.put(f'/api/ingredients/{honey_id}', json=body | {'measured_as': 'pour'}).status_code == 200
    lines = shown(view(client, cake['id']))
    assert lines[3:5] == [('70 ml', 'honey', None, None), ('200 ml', 'honey', None, None)]  # 100 / 1.433 = 69.8


# --- the shopping list ----------------------------------------------------------------------------


def combined(client, *recipes):
    response = client.post('/api/shopping-list', json={'recipes': [{'recipe_id': r['id']} for r in recipes]})
    assert response.status_code == 200, response.text
    return response.json()


def item(body, name):
    (found,) = [i for i in body['items'] if i['name'] == name]
    return found


def texts(totals):
    return [(t['text'], t['weight_text']) for t in totals]


@pytest.fixture
def custard(client):
    """Sample custard: 100 g milk (97 ml), 1 tsp vanilla, 1 tsp baking powder (a test, not a recipe)."""
    return post(
        client,
        '/api/recipes',
        {
            'title': 'Sample custard',
            'lines': [
                {'ingredient_id': seeded(client, 'Whole milk'), 'quantity': 100, 'unit': 'g'},
                {'ingredient_id': seeded(client, 'Vanilla extract'), 'quantity': 1, 'unit': 'tsp'},
                {'ingredient_id': seeded(client, 'Baking powder'), 'quantity': 1, 'unit': 'tsp'},
            ],
        },
    )


def test_the_shopping_list_totals_milk_in_millilitres(client, cake, custard):
    body = combined(client, cake, custard)
    milk = item(body, 'Whole milk')
    # 250 ml + 100 g / 1.031 = 250 + 96.99 = 346.99 ml, summed through the density and poured.
    assert texts(milk['required']['totals']) == [('347 ml', None)]
    assert [texts(share['required']) for share in milk['by_source']] == [[('250 ml', None)], [('97 ml', None)]]


def test_a_small_total_shows_a_spoon_and_its_shares_do_too(client, cake, custard):
    body = combined(client, cake, custard)
    powder = item(body, 'Baking powder')
    # 3 g + 1 tsp (4.929 ml x 0.933 = 4.60 g) = 7.60 g = 8.15 ml = 1.65 tsp: 1¾ tsp is 6 % over; 7.60 g -> 7.5 g.
    assert texts(powder['required']['totals']) == [('1¾ tsp', '7.5 g')]
    # The shares, in spoons as the total is: ¾ tsp (3 g); 1 tsp (4.60 g -> 4.5 g).
    assert [texts(share['required']) for share in powder['by_source']] == [
        [('¾ tsp', '3 g')],
        [('1 tsp', '4.5 g')],
    ]


def test_shares_of_a_total_too_large_for_a_spoon_have_no_spoon_either(client, custard):
    body = combined(client, *[custard] * 4)
    vanilla = item(body, 'Vanilla extract')
    # 4 tsp = 19.7 ml: over 15 ml, poured; each share (4.9 ml, under 15 ml alone) reads as the total: 5 ml.
    assert texts(vanilla['required']['totals']) == [('20 ml', None)]
    assert [texts(share['required']) for share in vanilla['by_source']] == [[('5 ml', None)]] * 4


# --- Imperial: the same rule in ounces, pounds, US cups and spoons ----------------------------------------------
#
# 1 oz = 28.349523125 g; ounces to 0.1, half up. A cup when ¼ ⅓ ½ ⅔ ¾ or whole is within 10 %, else fl oz
# (29.5735295625 ml). A small amount is the spoon alone.


def test_the_recipe_view_in_imperial(client, cake):
    assert shown(view(client, cake['id'], units='imperial')) == [
        ('1 tsp', 'vanilla extract', None, None),  # the spoon alone: 0.15 oz would mean nothing
        ('¾ tsp', 'baking powder', None, None),  # 3.22 ml = 0.65 tsp, as in Metric
        ('1 cup', 'whole milk', None, None),  # 250 ml = 1.057 cups: 1 cup is 5.4 % off
        ('3.5 oz', 'honey', None, None),  # 100 / 28.3495 = 3.527
        ('10.1 oz', 'honey', None, None),  # 286.6 g = 10.110 oz
        ('1 tsp', 'almond extract', None, 'missing_density'),  # no density: as typed, never guessed
        ('8.8 oz', 'all-purpose flour', None, None),  # 249.84 g = 8.813 oz
    ]


def test_a_scaled_recipe_in_imperial(client, cake):
    assert shown(view(client, cake['id'], units='imperial', factor=1.5)) == [
        ('1½ tsp', 'vanilla extract', None, None),
        ('1 tsp', 'baking powder', None, None),  # 4.5 g / 0.933 = 4.82 ml = 0.98 tsp
        ('1⅔ cups', 'whole milk', None, None),  # 375 ml = 1.585 cups: 1⅔ is 0.082 off (5.2 %), 1½ 0.085
        ('5.3 oz', 'honey', None, None),  # 150 g = 5.291 oz
        ('15.2 oz', 'honey', None, None),  # 300 ml x 1.433 = 429.9 g = 15.164 oz
        ('1½ tsp', 'almond extract', None, 'missing_density'),
        ('13.2 oz', 'all-purpose flour', None, None),  # 3 cups = 374.76 g = 13.219 oz
    ]


def test_step_portions_in_imperial_show_the_spoon_alone(client, cake):
    step = view(client, cake['id'], units='imperial')['steps'][0]
    vanilla, powder = cake['lines'][0]['id'], cake['lines'][1]['id']
    assert (step['portions'][vanilla]['amount_text'], step['portions'][vanilla]['weight_text']) == ('½ tsp', None)
    assert (step['portions'][powder]['text'], step['portions'][powder]['weight_text']) == ('½ tsp', None)


def test_eggs_in_imperial_are_counted_first_with_ounces(client):
    egg = seeded(client, 'Egg')
    recipe = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample omelette',
            'region': 'us',
            'lines': [{'ingredient_id': egg, 'quantity_text': '3', 'quantity': 3, 'item_size': 'l'}],
        },
    )
    # 3 large US eggs x 50 g = 150 g = 5.291 oz.
    assert shown(view(client, recipe['id'], units='imperial')) == [('3', 'eggs', '5.3 oz', None)]
    assert client.put('/api/settings/kitchen-region', json={'region': 'eu'}).status_code == 200
    (line,) = view(client, recipe['id'], units='imperial')['lines']
    assert line['translation']['weight_text'] == '5.3 oz'  # the kitchen's eggs, weighed in the same ounces


def test_the_shopping_list_in_imperial(client, cake, custard):
    response = client.post(
        '/api/shopping-list',
        json={'recipes': [{'recipe_id': cake['id']}, {'recipe_id': custard['id']}], 'units': 'imperial'},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    milk = item(body, 'Whole milk')
    # 346.99 ml = 1.467 cups: 1½ is 2.3 % off. Shares: 250 ml = 1 cup; 96.99 ml = 0.41 cups, ⅓ is 19 % off, so
    # fl oz: 3.28 -> 3.5 (to 0.5 from 1 to 10).
    assert texts(milk['required']['totals']) == [('1½ cups', None)]
    assert [texts(share['required']) for share in milk['by_source']] == [[('1 cup', None)], [('3.5 fl oz', None)]]
    powder = item(body, 'Baking powder')
    # 1.65 tsp: 1¾ tsp; shares ¾ tsp and 1 tsp, the spoon alone.
    assert texts(powder['required']['totals']) == [('1¾ tsp', None)]
    assert [texts(share['required']) for share in powder['by_source']] == [[('¾ tsp', None)], [('1 tsp', None)]]
    honey = item(body, 'Honey')
    # 100 g + 286.6 g = 386.6 g = 13.637 oz.
    assert texts(honey['required']['totals']) == [('13.6 oz', None)]
