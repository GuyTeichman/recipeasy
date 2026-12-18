"""Plural ingredient names in counted lines (#124): `display_name` in the recipe view, and `plural_name`.

State is built through the API with invented recipes, using the seeded Egg (shown as a count, US large egg
50 g, from 0003 and 0010). Every expected string is worked out by hand from the rules on #124:

- the name follows its count directly only for a bare count, the unit `piece`, or a count unit that is the
  name's own noun ("2 eggs" of Egg); it is then plural when the count shown is above 1, a range by its high end;
- any other line keeps the name singular, and every line lower-cases a plain sentence-case name;
- a sub-recipe line shows its title as it is.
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
    return response.json()


def view(client, recipe_id, **params):
    response = client.get(f'/api/recipes/{recipe_id}/view', params=params)
    assert response.status_code == 200, response.text
    return response.json()


def lines(body):
    """Each line as (text, display_name, weight_text): what the page joins, size aside."""
    return [(line['text'], line['display_name'], line['weight_text']) for line in body['lines']]


def recipe(client, title, *line_bodies, **fields):
    return post(client, '/api/recipes', {'title': title, 'region': 'us', 'lines': list(line_bodies), **fields})


def test_a_count_of_eggs_reads_eggs_and_a_third_of_it_reads_one_egg(client):
    egg = seeded(client, 'Egg')
    custard = recipe(client, 'Sample custard', {'ingredient_id': egg['id'], 'quantity': 3, 'item_size': 'l'})

    # 3 large x 50 g = 150 g: "3 large eggs (150 g)".
    assert lines(view(client, custard['id'])) == [('3', 'eggs', '150 g')]
    # x1/3: 1 large egg, 50 g. The catalogue name is unchanged beside it.
    third = view(client, custard['id'], factor=1 / 3)
    assert lines(third) == [('1', 'egg', '50 g')]
    assert third['lines'][0]['name'] == 'Egg'


@pytest.mark.parametrize(
    ('quantity_text', 'quantity', 'text', 'name'),
    [
        ('1', 1, '1', 'egg'),
        ('½', 0.5, '½', 'egg'),  # at or below 1: singular
        ('0.2', 0.2, '<½', 'egg'),  # shown as less than half an egg: still singular
        ('1½', 1.5, '1½', 'eggs'),  # above 1: plural
        ('1-2', 2, '1–2', 'eggs'),  # a range follows its high end
        ('½-1', 1, '½–1', 'egg'),
    ],
)
def test_the_count_shown_decides_singular_or_plural(client, quantity_text, quantity, text, name):
    egg = seeded(client, 'Egg')
    body = recipe(
        client, 'Sample eggs', {'ingredient_id': egg['id'], 'quantity_text': quantity_text, 'quantity': quantity}
    )
    assert [(line['text'], line['display_name']) for line in view(client, body['id'], units='as_entered')['lines']] == [
        (text, name)
    ]


def test_a_unit_that_names_the_ingredient_is_not_said_twice(client):
    # "2 eggs" typed with the unit `egg` on Egg read "2 eggs Egg" before #124: the unit's word is the name's noun.
    egg = seeded(client, 'Egg')
    lemon = post(client, '/api/ingredients', {'name': 'Test lemon'})
    clove = post(client, '/api/ingredients', {'name': 'Test garlic clove'})
    garlic = post(client, '/api/ingredients', {'name': 'Test garlic'})
    body = recipe(
        client,
        'Sample units',
        {'ingredient_id': egg['id'], 'quantity': 2, 'unit': 'egg'},
        {'ingredient_id': lemon['id'], 'quantity': 2, 'unit': 'piece'},  # "2 pieces" of a lemon: 2 lemons
        {'ingredient_id': clove['id'], 'quantity': 3, 'unit': 'clove'},
        {'ingredient_id': garlic['id'], 'quantity': 3, 'unit': 'clove'},  # the unit carries the plural
        {'ingredient_id': egg['id'], 'quantity': 1, 'unit': 'egg'},
    )

    assert [(line['text'], line['display_name']) for line in view(client, body['id'], units='as_entered')['lines']] == [
        ('2', 'eggs'),
        ('2', 'test lemons'),
        ('3', 'test garlic cloves'),
        ('3 cloves', 'test garlic'),
        ('1', 'egg'),
    ]
    # Under metric weight the eggs are shown count first: "2 large eggs (100 g)" (default size large, 50 g each).
    assert lines(view(client, body['id']))[0] == ('2', 'eggs', '100 g')


def test_other_lines_keep_the_name_singular_in_line_case(client):
    egg = seeded(client, 'Egg')
    butter = post(client, '/api/ingredients', {'name': 'Test butter'})
    apple = post(client, '/api/ingredients', {'name': 'Granny Smith apple'})
    milk = post(client, '/api/ingredients', {'name': 'UHT milk'})
    walnuts = post(client, '/api/ingredients', {'name': 'Test walnuts'})
    base = recipe(client, 'Sample pound cake', {'ingredient_id': butter['id'], 'quantity': 200, 'unit': 'g'})
    body = recipe(
        client,
        'Sample assembly',
        {'ingredient_id': butter['id'], 'quantity': 200, 'unit': 'g'},
        {'ingredient_id': egg['id'], 'quantity': 150, 'unit': 'g'},  # grams of egg: no count to follow
        {'ingredient_id': apple['id'], 'quantity': 2},
        {'ingredient_id': milk['id'], 'quantity': 1, 'unit': 'cup'},
        {'ingredient_id': walnuts['id'], 'quantity': 1},  # a plural mass noun: "1 test walnuts" (rename to fix)
        {'ingredient_id': butter['id'], 'quantity_text': 'a knob'},  # unmeasured
        {'sub_recipe_id': base['id'], 'quantity': 2, 'unit': 'x'},
    )

    assert [(line['text'], line['display_name']) for line in view(client, body['id'], units='as_entered')['lines']] == [
        ('200 g', 'test butter'),
        ('150 g', 'egg'),
        ('2', 'Granny Smith apples'),
        ('1 cup', 'UHT milk'),
        ('1', 'test walnuts'),
        (None, 'test butter'),
        ('2×', 'Sample pound cake'),  # a title, never inflected or lower-cased
    ]


def test_a_stored_plural_is_shown_as_stored_and_round_trips(client):
    loaf = post(client, '/api/ingredients', {'name': 'Test loaf of bread', 'plural_name': 'loaves of test bread'})
    assert loaf['plural_name'] == 'loaves of test bread'
    assert client.get(f'/api/ingredients/{loaf["id"]}').json()['plural_name'] == 'loaves of test bread'
    plain = post(client, '/api/ingredients', {'name': 'Test bun'})
    assert plain['plural_name'] is None  # by rule

    body = recipe(client, 'Sample picnic', {'ingredient_id': loaf['id'], 'quantity': 2})
    assert [line['display_name'] for line in view(client, body['id'])['lines']] == ['loaves of test bread']
    one = view(client, body['id'], factor=0.5)
    assert [line['display_name'] for line in one['lines']] == ['test loaf of bread']

    put = {key: value for key, value in loaf.items() if key != 'id'} | {'plural_name': None}
    response = client.put(f'/api/ingredients/{loaf["id"]}', json=put)
    assert response.status_code == 200, response.text
    assert response.json()['plural_name'] is None
    assert [line['display_name'] for line in view(client, body['id'])['lines']] == ['test loaf of breads']


@pytest.mark.parametrize(
    ('plural_name', 'why'),
    [
        ('Test peach', 'the name of another ingredient'),
        ('test PEACHY', 'an alias of another ingredient'),  # compared by name key, like an alias
        ('   ', 'blank'),
        ('x' * 201, 'too long'),
    ],
)
def test_a_plural_that_names_another_ingredient_or_is_blank_is_refused(client, plural_name, why):
    post(client, '/api/ingredients', {'name': 'Test peach', 'aliases': ['Test peachy']})
    response = client.post('/api/ingredients', json={'name': 'Test plum', 'plural_name': plural_name})
    assert response.status_code == 422, why
    assert response.json()['detail'][0]['loc'][-1] == 'plural_name', response.json()


def test_a_plural_may_equal_its_own_name(client):
    # A plural mass noun ("Test oats") is its own plural.
    created = post(client, '/api/ingredients', {'name': 'Test oats', 'plural_name': 'Test oats'})
    assert created['plural_name'] == 'Test oats'


def test_a_put_must_say_the_plural(client):
    # PUT replaces the whole ingredient, so leaving the plural out must not silently clear it.
    loaf = post(client, '/api/ingredients', {'name': 'Test cob', 'plural_name': 'test cobs'})
    put = {key: value for key, value in loaf.items() if key not in ('id', 'plural_name')}
    assert client.put(f'/api/ingredients/{loaf["id"]}', json=put).status_code == 422


def test_a_kitchen_translation_carries_its_own_name(client):
    # 150 g of egg in a US recipe, in an EU kitchen: 3 medium (153 g, +2 %), so "≈ 3 medium eggs (150 g)".
    egg = seeded(client, 'Egg')
    body = recipe(
        client,
        'Sample omelette',
        {'ingredient_id': egg['id'], 'quantity': 150, 'unit': 'g'},
        {'ingredient_id': egg['id'], 'quantity': 1, 'item_size': 'l'},  # 50 g -> 1 medium (51 g): "≈ 1 medium egg"
    )
    assert client.put('/api/settings/kitchen-region', json={'region': 'eu'}).status_code == 200

    found = view(client, body['id'])['lines']
    assert [(line['display_name'], line['translation']['display_name']) for line in found] == [
        ('egg', 'eggs'),
        ('egg', 'egg'),
    ]


def test_step_portions_name_their_input_as_its_line_does(client):
    egg = seeded(client, 'Egg')
    jam = post(client, '/api/ingredients', {'name': 'Test jam'})
    body = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample slice',
            'region': 'us',
            'lines': [
                {'ingredient_id': egg['id'], 'quantity': 3},
                {'ingredient_id': jam['id'], 'quantity': 400, 'unit': 'g'},
                {'ingredient_id': egg['id'], 'quantity': 4, 'unit': 'egg'},
            ],
            'steps': [
                {
                    'text': 'Beat in the eggs and spread the jam.',
                    'input_lines': [0, 1, 2],
                    'portions': [
                        {'line': 0, 'text': '½'},
                        {'line': 1, 'text': '½'},
                        {'line': 2, 'text': '1 egg'},
                    ],
                }
            ],
        },
    )
    shown = view(client, body['id'], units='as_entered')
    line_ids = [line['id'] for line in shown['lines']]
    portions = shown['steps'][0]['portions']
    # "½ of the eggs", "½ of the test jam (≈ 200 g)", "1 egg" of the 4 typed in eggs (one: singular, said once).
    assert [(portions[i]['text'], portions[i]['display_name']) for i in line_ids] == [
        ('½', 'eggs'),
        ('½', 'test jam'),
        ('1', 'egg'),
    ]


def test_a_fraction_of_a_line_typed_in_its_own_noun_keeps_the_noun_in_its_amount(client):
    # "½ of eggs (≈ 3 eggs)": the bracket is an amount on its own, so it keeps its unit's word.
    egg = seeded(client, 'Egg')
    body = post(
        client,
        '/api/recipes',
        {
            'title': 'Sample frittata',
            'region': 'us',
            'lines': [{'ingredient_id': egg['id'], 'quantity': 6, 'unit': 'egg'}],
            'steps': [{'text': 'Beat half the eggs.', 'input_lines': [0], 'portions': [{'line': 0, 'text': '½'}]}],
        },
    )
    shown = view(client, body['id'], units='as_entered')
    portion = shown['steps'][0]['portions'][shown['lines'][0]['id']]
    assert (portion['text'], portion['display_name'], portion['amount_text']) == ('½', 'eggs', '3 eggs')


@pytest.mark.parametrize(
    ('body', 'field'),
    [
        ({'name': 'Loaves of test bread'}, ['name']),  # the other's plural, by name key: case folded
        ({'name': 'Test bap', 'aliases': ['test cob', 'LOAVES OF TEST BREAD']}, ['aliases', 1]),
    ],
)
def test_a_name_or_alias_that_is_another_ingredients_plural_is_refused(client, body, field):
    # The other direction of the check above: a word must find one ingredient, so a name or alias may not be
    # what another ingredient stores as its plural.
    loaf = post(client, '/api/ingredients', {'name': 'Test loaf of bread', 'plural_name': 'loaves of test bread'})
    response = client.post('/api/ingredients', json=body)
    assert response.status_code == 422, response.text
    (error,) = response.json()['detail']
    assert error['loc'][-len(field) :] == field
    assert 'Test loaf of bread' in error['msg']
    # Renaming another ingredient to it is refused the same way; its own plural may still be its name (above).
    bun = post(client, '/api/ingredients', {'name': 'Test bun'})
    put = {key: value for key, value in bun.items() if key != 'id'} | body
    assert client.put(f'/api/ingredients/{bun["id"]}', json=put).status_code == 422
    own = {key: value for key, value in loaf.items() if key != 'id'} | {'aliases': ['loaves of test bread']}
    assert client.put(f'/api/ingredients/{loaf["id"]}', json=own).status_code == 200
