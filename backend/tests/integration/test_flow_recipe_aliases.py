"""Save a recipe with another name → a later import's line names it by that name → the review offers the recipe →
the cook links it and saves → a search finds the recipe by its other name (#268).

The model is `model_fakes.FakeExtractor` (nothing is sent anywhere). Every recipe is invented: a chocolate buttermilk
cake the cook also calls "Chocolate cake", and a layer cake whose assembly asks for "1 Recipe Chocolate Cake".
"""

import pytest
import reading
from flows import form_line, get, ingredient, post, review_body
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes
from PIL import Image

LAYER_CAKE = CARD | {
    'title': 'Invented raspberry layer cake',
    'yield_text': None,
    'servings_text': 'Serves 12',
    'ingredient_groups': [{'label': 'Assembly', 'lines': ['1 Recipe Chocolate Cake', '1 jar raspberry jam']}],
    'steps': ['Split the cake, spread with jam and stack.'],
    'unsure': [],
}


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.readers = OnlyReader(fake)
    return fake


def test_a_recipe_saved_with_another_name_is_offered_by_it_and_found_by_it(client, extractor):
    flour = ingredient(client, 'Test cake flour')['id']
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented chocolate buttermilk cake',
            'aliases': ['Chocolate cake', 'Buttermilk sponge'],
            'yield_quantity': 2,
            'yield_unit': 'layers',
            'lines': [{'ingredient_id': flour, 'quantity_text': '250 g', 'unit': 'g'}],
        },
    )
    assert cake['aliases'] == ['Chocolate cake', 'Buttermilk sponge']
    # A recipe whose title is only like the line's name, to show the alias is what is offered.
    post(client, '/api/recipes', {'title': 'Invented chocolate loaf'})

    extractor.replies = [ok(recipes(LAYER_CAKE))]
    photo = encode(Image.new('RGB', (64, 48), 'white'), 'PNG')
    response = client.post('/api/imports/file', files={'file': ('card.png', photo, 'image/png')})
    assert response.status_code == 201, response.text
    job = response.json()
    reading.read(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')

    # The review, as the page reads it: the assembly line "1 Recipe Chocolate Cake" is offered the cake by its alias,
    # and only it; nothing is linked until the cook picks it.
    review = get(client, f'/api/imports/{job["id"]}')
    cake_line, jam_line = review['draft']['lines']
    assert (cake_line['quantity'], cake_line['unit'], cake_line['name']) == (1, 'Recipe', 'Chocolate Cake')
    assert cake_line['recipe_offers'] == [{'recipe_id': cake['id'], 'import_id': None}]
    assert cake_line['sub_recipe_id'] is None
    assert jam_line['recipe_offers'] == []
    assert review['offered_recipes'] == [
        {'recipe_id': cake['id'], 'import_id': None, 'title': 'Invented chocolate buttermilk cake'}
    ]

    # The cook picks the offer and saves: a multiple of the whole cake ("1 Recipe" is 1 x).
    jam = ingredient(client, 'Test raspberry jam')['id']
    body = review_body(
        review['draft'],
        [form_line(cake_line, sub_recipe_id=cake['id']), form_line(jam_line, ingredient_id=jam)],
    )
    layered = post(client, f'/api/imports/{job["id"]}/save', body)
    [linked, _] = layered['lines']
    assert (linked['sub_recipe_id'], linked['quantity'], linked['unit']) == (cake['id'], 1, 'x')
    assert layered['aliases'] == []

    # A search for the other name finds the cake, saying which name it matched, and the layer cake that uses it
    # (by the sub-recipe's alias, among its ingredients): the cake first, its alias weighted as a title.
    hits = get(client, '/api/search', q='buttermilk sponge')
    assert [(hit['title'], hit['matched_alias']) for hit in hits] == [
        ('Invented chocolate buttermilk cake', 'Buttermilk sponge'),
        ('Invented raspberry layer cake', None),
    ]
