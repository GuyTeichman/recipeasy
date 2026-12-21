"""Model extraction (provider mocked) → review → save → read back (#222, inventory #6).

`test_model_extraction_api.py` covers what a reading makes of a reply, ending at the draft. This flow goes on to save
what the model read. A photo of one card becomes a recipe. A photo holding a sponge and a layer cake built on it
becomes two recipes, the second linked to the first, and the layer cake scales through it.

The model is `model_fakes.FakeExtractor` at the provider interface (`app.state.extractor`, what `build_extractor`
returns in the app). Its replies are JSON in the shape `model_draft.OUTPUT_SCHEMA` asks for. Nothing is sent anywhere.
"""

import pytest
from flows import EGG, FLOUR, get, post, texts
from images import encode
from model_fakes import CARD, FakeExtractor, ok, recipes
from PIL import Image

SPONGE = CARD | {
    'title': 'Invented chiffon sponge',
    'yield_text': None,
    'ingredient_groups': [{'label': None, 'lines': ['200 g flour', '3 eggs']}],
    'unsure': [],
}
LAYER = CARD | {
    'title': 'Invented chiffon layer cake',
    'ingredient_groups': [{'label': None, 'lines': ['2 invented chiffon sponges']}],
    'steps': ['Stack the sponges.'],
    'unsure': [],
}


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.extractor = fake
    return fake


def photo() -> bytes:
    return encode(Image.new('RGB', (64, 48), 'white'), 'PNG')


def upload_photo(client):
    response = client.post('/api/imports/file', files={'file': ('card.png', photo(), 'image/png')})
    assert response.status_code == 201, response.text
    return response.json()


def test_a_photo_read_by_the_model_saves_as_the_recipe_the_cook_reviewed(client, extractor):
    job = upload_photo(client)
    assert job['draft'] is None  # a photo has nothing to read without the model
    extractor.replies = [ok()]  # the invented honey cake: 200 g flour, 3 eggs, 100 g honey

    draft = post(client, f'/api/imports/{job["id"]}/extract', None, status=200)['draft']

    flour, eggs, honey = draft['lines']
    assert [(line['quantity_text'], line['quantity']) for line in draft['lines']] == [
        ('200 g', 200),
        ('3', 3),
        ('100 g', 100),
    ]
    # The model said it was unsure of the honey line: the draft carries that mark for the review.
    assert honey['confidence']
    # The cook picks flour, keeps the eggs, makes a honey ingredient, and reads the honey as 120 g on the photo.
    honey_id = post(client, '/api/ingredients', {'name': 'Test wildflower honey'})['id']
    body = {
        'title': draft['title'],
        'servings_low': draft['servings_low'],
        'work_time_s': draft['work_time_s'],
        'total_time_s': draft['total_time_s'],
        'lines': [
            {'quantity_text': '200 g', 'quantity': 200, 'unit': 'g', 'ingredient_id': FLOUR},
            {'quantity_text': '3', 'quantity': 3, 'unit': None, 'ingredient_id': eggs['ingredient_id'] or EGG},
            {'quantity_text': '120 g', 'unit': 'g', 'ingredient_id': honey_id},
        ],
        'steps': [{'text': step['text']} for step in draft['steps']],
    }
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)

    view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered')
    assert view['title'] == 'Invented honey cake'
    assert [line['text'] for line in view['lines']] == ['200 g', '3', '120 g']
    # 15 and 60 minutes on the card, Serves 6.
    assert (view['work_time_s'], view['total_time_s']) == (900, 3600)
    assert [step['text'] for step in view['steps']] == [
        'Whisk the eggs and honey until pale.',
        'Fold in the flour and bake for 40 minutes.',
    ]
    # The photo is kept with the saved import as its original.
    assert client.get(f'/api/imports/{job["id"]}/original').content == photo()
    assert len(extractor.sent) == 1


def test_two_recipes_on_one_photo_save_as_a_layer_cake_built_on_its_sponge(client, extractor):
    extractor.replies = [ok(recipes(SPONGE, LAYER))]
    job = upload_photo(client)
    sponge_draft = post(client, f'/api/imports/{job["id"]}/extract', None, status=200)['draft']
    assert sponge_draft['title'] == 'Invented chiffon sponge'
    [layer_job] = [item for item in get(client, '/api/imports') if item['id'] != job['id']]
    layer_draft = get(client, f'/api/imports/{layer_job["id"]}')['draft']
    # The layer cake's line is offered the sponge's import, never linked by itself.
    assert layer_draft['lines'][0]['recipe_offers'] == [{'recipe_id': None, 'import_id': job['id']}]
    assert layer_draft['lines'][0]['sub_recipe_id'] is None

    sponge = post(
        client,
        f'/api/imports/{job["id"]}/save',
        {
            'title': sponge_draft['title'],
            'yield_quantity': 1,
            'yield_unit': 'sponge',
            'lines': [
                {'quantity_text': '200 g', 'quantity': 200, 'unit': 'g', 'ingredient_id': FLOUR},
                {'quantity_text': '3', 'quantity': 3, 'unit': None, 'ingredient_id': EGG},
            ],
        },
    )
    # Saved, the sponge is offered as the recipe it became.
    layer_draft = get(client, f'/api/imports/{layer_job["id"]}')['draft']
    assert layer_draft['lines'][0]['recipe_offers'] == [{'recipe_id': sponge['id'], 'import_id': None}]

    # The cook takes the offer: 2 x the sponge.
    layer = post(
        client,
        f'/api/imports/{layer_job["id"]}/save',
        {
            'title': layer_draft['title'],
            'lines': [{'quantity_text': '2', 'unit': 'x', 'sub_recipe_id': sponge['id']}],
            'steps': [{'text': 'Stack the sponges.', 'input_lines': [0]}],
        },
    )
    # Scaled by 1.5: 3 sponges, so 600 g flour and 9 eggs.
    tree = get(client, f'/api/recipes/{layer["id"]}/scaled', factor=1.5)
    [sponge_tree] = tree['sub_recipes']
    assert sponge_tree['factor'] == pytest.approx(3)
    assert [line['quantity'] for line in sponge_tree['recipe']['lines']] == [pytest.approx(600), pytest.approx(9)]
    assert texts(get(client, f'/api/recipes/{sponge["id"]}/view', units='as_entered')) == [
        ('All-purpose flour', '200 g'),
        ('Egg', '3'),
    ]
    # Both are saved; the shared original stays while either recipe does.
    assert get(client, '/api/imports') == []
    assert client.delete(f'/api/recipes/{layer["id"]}').status_code == 204
    assert client.get(f'/api/imports/{job["id"]}/original').status_code == 200
