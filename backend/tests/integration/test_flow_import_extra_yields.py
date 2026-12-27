"""Import a buttercream that states two yields → review → save → take "3 cups" of it in a cake (#259).

The model is `model_fakes.FakeExtractor` (nothing is sent anywhere). The card's yield reads "Yield 6 cups, or enough
to frost 30 cupcakes": the main yield and one extra yield, read by our rules from the text the model copied. Saved,
a cake asks for 3 cups of it, which is taken from the main yield; the cupcakes' yield is the same batch. Expected
amounts are worked out by hand in comments.
"""

import pytest
import reading
from flows import form_line, get, ingredient, post, review_body
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes
from PIL import Image

BUTTERCREAM = CARD | {
    'title': 'Invented vanilla buttercream',
    'yield_text': 'Yield 6 cups, or enough to frost 30 cupcakes',
    'servings_text': None,
    'ingredient_groups': [{'label': None, 'lines': ['250 g butter', '500 g icing sugar']}],
    'steps': ['Beat the butter until pale, then beat in the sugar.'],
    'unsure': [],
}


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.readers = OnlyReader(fake)
    return fake


def test_a_buttercream_with_two_yields_is_taken_by_the_cup_in_a_cake(client, extractor):
    extractor.replies = [ok(recipes(BUTTERCREAM))]
    photo = encode(Image.new('RGB', (64, 48), 'white'), 'PNG')
    response = client.post('/api/imports/file', files={'file': ('card.png', photo, 'image/png')})
    assert response.status_code == 201, response.text
    job = response.json()
    draft = reading.read(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')['draft']

    # Read: 6 cups, and 30 cupcakes "enough to frost", both at medium (an "or" says the same batch; rule 7).
    assert (draft['yield_quantity'], draft['yield_unit'], draft['yield_label']) == (6, 'cups', None)
    assert draft['extra_yields'] == [
        {
            'quantity': 30,
            'unit': 'cupcakes',
            'note': 'enough to frost',
            'tin': None,
            'confidence': {'quantity': 'medium', 'unit': 'medium', 'note': 'medium'},
            'checked': [],
        }
    ]

    butter = ingredient(client, 'Test unsalted butter')['id']
    sugar = ingredient(client, 'Test icing sugar')['id']
    first, second = draft['lines']
    body = review_body(draft, [form_line(first, ingredient_id=butter), form_line(second, ingredient_id=sugar)])
    cream = post(client, f'/api/imports/{job["id"]}/save', body)
    assert (cream['yield_quantity'], cream['yield_unit']) == (6, 'cups')
    assert cream['extra_yields'] == [{'quantity': 30, 'unit': 'cupcakes', 'note': 'enough to frost', 'tin': None}]

    flour = ingredient(client, 'Test cake flour')['id']
    cake = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented frosted sponge',
            'yield_quantity': 12,
            'yield_unit': 'cupcakes',
            'lines': [
                {'ingredient_id': flour, 'quantity_text': '200 g', 'unit': 'g'},
                {'sub_recipe_id': cream['id'], 'quantity_text': '3', 'unit': 'cups'},
            ],
        },
    )

    # 3 cups of a 6-cup batch is half of it: 250 g / 2 = 125 g butter, 500 g / 2 = 250 g sugar.
    tree = get(client, f'/api/recipes/{cake["id"]}/scaled', factor=1)
    [cream_tree] = tree['sub_recipes']
    assert cream_tree['factor'] == pytest.approx(0.5)
    assert [line['quantity'] for line in cream_tree['recipe']['lines']] == [pytest.approx(125), pytest.approx(250)]
    # The half batch states its yields halved: 3 cups, or 15 cupcakes.
    assert cream_tree['recipe']['yield_quantity'] == pytest.approx(3)
    assert [e['quantity'] for e in cream_tree['recipe']['extra_yields']] == [pytest.approx(15)]

    # The cake's shopping list, as entered: 200 g flour, 125 g butter, 250 g icing sugar.
    shopping = get(client, f'/api/recipes/{cake["id"]}/shopping-list', units='as_entered')
    totals = {item['name']: [t['text'] for t in item['required']['totals']] for item in shopping['items']}
    assert totals == {'Test cake flour': ['200 g'], 'Test unsalted butter': ['125 g'], 'Test icing sugar': ['250 g']}

    # Doubled: a whole batch of the cream, 6 cups or 30 cupcakes of it, so 250 g butter and 500 g sugar.
    shopping = get(client, f'/api/recipes/{cake["id"]}/shopping-list', factor=2, units='as_entered')
    totals = {item['name']: [t['text'] for t in item['required']['totals']] for item in shopping['items']}
    assert totals == {'Test cake flour': ['400 g'], 'Test unsalted butter': ['250 g'], 'Test icing sugar': ['500 g']}
