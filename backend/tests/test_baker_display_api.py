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
