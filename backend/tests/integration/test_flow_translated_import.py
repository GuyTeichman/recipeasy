"""A photo read and translated into English (#294), provider mocked → review → save → read back.

The setting is on by default, so a photo read by the model is sent under the translating prompt; the invented reply is
what a model gives for an invented French card: English words, the card's own numbers and units, and the language it
read. The draft says it was translated from French (the review page's note); the recipe saved from it is the English
recipe the cook reviewed, with nothing of the note in it. With the setting off, the next reading copies as written.

The model is `model_fakes.FakeExtractor` at the provider interface (`app.state.readers`). Nothing is sent anywhere.
"""

import pytest
from flows import EGG, FLOUR, form_line, get, post, put, review_body
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes, translated
from PIL import Image

from recipeasy.domain import model_draft

# An invented "gâteau au miel", as a translating model writes it: "200 g de farine" is "200 g flour", "3 oeufs" is
# "3 eggs", "100 g de miel" is "100 g honey"; "Préchauffer le four" is "Preheat the oven". Units are kept as written.
HONEY_CAKE = CARD | {
    'title': 'Invented honey cake',
    'ingredient_groups': [{'label': 'For the cake', 'lines': ['200 g flour', '3 eggs', '100 g honey']}],
    'steps': ['Preheat the oven.', 'Mix everything and bake for 40 minutes.'],
    'unsure': [],
}


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.readers = OnlyReader(fake)
    return fake


def upload_photo(client):
    photo = encode(Image.new('RGB', (64, 48), 'white'), 'PNG')
    response = client.post('/api/imports/file', files={'file': ('carte.png', photo, 'image/png')})
    assert response.status_code == 201, response.text
    return response.json()


def test_a_translated_photo_saves_as_the_english_recipe_the_cook_reviewed(client, extractor):
    assert get(client, '/api/settings/translate-imports') == {'on': True}  # the default
    job = upload_photo(client)
    assert job['extraction']['translate'] is True  # the review page says a reading translates
    extractor.replies = [ok(translated(HONEY_CAKE, language='French'))]

    out = post(client, f'/api/imports/{job["id"]}/extract?reader=anthropic', None, status=200)

    [sent] = extractor.sent
    assert sent.translate is True  # sent under the translating prompt and schema
    draft = out['draft']
    # What the review page's note reads ("Translated from French"), beside the original it links to.
    assert draft['source_language'] == 'French'
    assert out['original_url'] == f'/api/imports/{job["id"]}/original'
    assert draft['title'] == 'Invented honey cake'
    # Our reader reads the English lines with the card's own numbers and units: 200 g, 3, 100 g.
    assert [(line['quantity'], line['unit'], line['name']) for line in draft['lines']] == [
        (200, 'g', 'flour'),
        (3, None, 'eggs'),
        (100, 'g', 'honey'),
    ]
    assert {line['group_label'] for line in draft['lines']} == {'For the cake'}

    # The cook edits the title; the draft, saved for later, still says what it was translated from.
    edited = put(client, f'/api/imports/{job["id"]}/draft', draft | {'title': 'Invented honey loaf'})['draft']
    assert (edited['title'], edited['source_language']) == ('Invented honey loaf', 'French')

    # The cook picks flour, keeps the eggs, makes a honey ingredient, and saves.
    flour, eggs, honey = edited['lines']
    honey_id = post(client, '/api/ingredients', {'name': 'Test acacia honey'})['id']
    body = review_body(
        edited,
        [
            form_line(flour, ingredient_id=FLOUR),
            form_line(eggs, ingredient_id=EGG),
            form_line(honey, ingredient_id=honey_id),
        ],
    )
    # The note is the review's only: a save body naming the language is refused, so it can never reach a recipe.
    refused = client.post(f'/api/imports/{job["id"]}/save', json=body | {'source_language': 'French'})
    assert refused.status_code == 422, refused.text
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)

    view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered')
    assert view['title'] == 'Invented honey loaf'
    assert [line['text'] for line in view['lines']] == ['200 g', '3', '100 g']
    assert [step['text'] for step in view['steps']] == ['Preheat the oven.', 'Mix everything and bake for 40 minutes.']
    saved = get(client, f'/api/recipes/{recipe["id"]}')
    assert 'source_language' not in saved
    assert saved['notes'] is None and saved['description'] is None
    assert 'French' not in str(saved)  # nothing of the note in any field


def test_with_the_setting_off_the_next_reading_copies_the_card_as_written(client, extractor):
    assert put(client, '/api/settings/translate-imports', {'on': False}) == {'on': False}
    job = upload_photo(client)
    assert job['extraction']['translate'] is False
    # An invented French card, copied as written.
    gateau = HONEY_CAKE | {
        'title': 'Gâteau inventé au miel',
        'ingredient_groups': [{'label': None, 'lines': ['200 g de farine', '3 oeufs']}],
    }
    extractor.replies = [ok(recipes(gateau))]

    draft = post(client, f'/api/imports/{job["id"]}/extract?reader=anthropic', None, status=200)['draft']

    [sent] = extractor.sent
    assert sent.translate is False
    # The very prompt and schema of before #294.
    assert model_draft.system_prompt(translate=sent.translate) == model_draft.SYSTEM_PROMPT
    assert model_draft.output_schema(translate=sent.translate) == model_draft.OUTPUT_SCHEMA
    assert (draft['title'], draft['source_language']) == ('Gâteau inventé au miel', None)
    assert [line['text'] for line in draft['lines']] == ['200 g de farine', '3 oeufs']
