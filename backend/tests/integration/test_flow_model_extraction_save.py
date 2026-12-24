"""Model extraction (provider mocked) → review → save → read back (#222, inventory #6).

`test_model_extraction_api.py` covers what a reading makes of a reply, ending at the draft. This flow goes on to save
what the model read. A photo of one card becomes a recipe. A photo holding a sponge and a layer cake built on it
becomes two recipes, the second linked to the first, and the layer cake scales through it.

The model is `model_fakes.FakeExtractor` at the provider interface (`app.state.readers`, what `build_extractor`
returns in the app). Its replies are JSON in the shape `model_draft.OUTPUT_SCHEMA` asks for. Nothing is sent anywhere.
"""

import pytest
from flows import EGG, FLOUR, form_line, get, post, review_body, texts
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes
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
    app.state.readers = OnlyReader(fake)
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

    draft = post(client, f'/api/imports/{job["id"]}/extract?reader=anthropic', None, status=200)['draft']

    flour, eggs, honey = draft['lines']
    assert [(line['quantity_text'], line['quantity']) for line in draft['lines']] == [
        ('200 g', 200),
        ('3', 3),
        ('100 g', 100),
    ]
    # The model said it was unsure of the honey line (`unsure`: lines.2): every part of it is marked low.
    assert honey['confidence'] == {'quantity': 'low', 'unit': 'low', 'name': 'low', 'ingredient': 'low'}
    assert eggs['ingredient_id'] == EGG  # "3 eggs" matched in the seeded catalogue
    # The cook picks flour, keeps the eggs, makes a honey ingredient, and reads the honey as 120 g on the photo.
    honey_id = post(client, '/api/ingredients', {'name': 'Test wildflower honey'})['id']
    body = review_body(
        draft,
        [
            form_line(flour, ingredient_id=FLOUR),
            form_line(eggs, ingredient_id=EGG),
            form_line(honey, ingredient_id=honey_id, quantity_text='120 g'),
        ],
    )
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
    sponge_draft = post(client, f'/api/imports/{job["id"]}/extract?reader=anthropic', None, status=200)['draft']
    assert sponge_draft['title'] == 'Invented chiffon sponge'
    [layer_job] = [item for item in get(client, '/api/imports') if item['id'] != job['id']]
    layer_draft = get(client, f'/api/imports/{layer_job["id"]}')['draft']
    # The layer cake's line is offered the sponge's import, never linked by itself.
    assert layer_draft['lines'][0]['recipe_offers'] == [{'recipe_id': None, 'import_id': job['id']}]
    assert layer_draft['lines'][0]['sub_recipe_id'] is None

    flour, eggs = sponge_draft['lines']
    sponge_lines = [form_line(flour, ingredient_id=FLOUR), form_line(eggs, ingredient_id=EGG)]
    # The cook gives the sponge a yield the card left out: 1 sponge.
    body = review_body(sponge_draft, sponge_lines, yield_quantity=1, yield_unit='sponge')
    sponge = post(client, f'/api/imports/{job["id"]}/save', body)
    # Saved, the sponge is offered as the recipe it became.
    layer_draft = get(client, f'/api/imports/{layer_job["id"]}')['draft']
    assert layer_draft['lines'][0]['recipe_offers'] == [{'recipe_id': sponge['id'], 'import_id': None}]

    # The cook takes the offer: 2 x the sponge.
    body = review_body(layer_draft, [form_line(layer_draft['lines'][0], sub_recipe_id=sponge['id'], quantity_text='2')])
    body['lines'][0]['unit'] = 'x'  # "2 invented chiffon sponges": the cook makes it 2 x the recipe
    body['steps'][0]['input_lines'] = [0]
    layer = post(client, f'/api/imports/{layer_job["id"]}/save', body)
    assert layer['steps'][0]['input_line_ids'] == [layer['lines'][0]['id']]  # the step takes the sponges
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


def test_a_page_titled_with_a_trailing_recipe_is_offered_to_another_imports_line(client, extractor):
    # Two separate photos: a buttercream card titled "... Recipe", as many pages are, and a cake whose assembly
    # line names the buttercream without the word.
    buttercream = CARD | {
        'title': 'Invented Swiss Buttercream Recipe',
        'ingredient_groups': [{'label': None, 'lines': ['3 eggs']}],
        'unsure': [],
    }
    cake = CARD | {
        'title': 'Invented frosted cake',
        'ingredient_groups': [{'label': 'Assembly', 'lines': ['1 Recipe Invented Swiss Buttercream']}],
        'unsure': [],
    }
    extractor.replies = [ok(recipes(buttercream)), ok(recipes(cake))]
    buttercream_job = upload_photo(client)
    post(client, f'/api/imports/{buttercream_job["id"]}/extract?reader=anthropic', None, status=200)
    cake_job = upload_photo(client)
    cake_draft = post(client, f'/api/imports/{cake_job["id"]}/extract?reader=anthropic', None, status=200)['draft']

    [line] = cake_draft['lines']
    assert (line['quantity'], line['unit'], line['name']) == (1, 'Recipe', 'Invented Swiss Buttercream')
    # Offered the other import's draft, never linked by itself.
    assert line['recipe_offers'] == [{'recipe_id': None, 'import_id': buttercream_job['id']}]
    assert line['sub_recipe_id'] is None
    # Opened again from the list, the review still offers it.
    reopened = get(client, f'/api/imports/{cake_job["id"]}')['draft']
    assert reopened['lines'][0]['recipe_offers'] == [{'recipe_id': None, 'import_id': buttercream_job['id']}]
