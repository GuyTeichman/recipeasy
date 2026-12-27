"""An import whose document names the recipe's other names → the review suggests them → the cook adds one →
saved with only that one → a search finds the recipe by it (#270).

The model is `model_fakes.FakeExtractor` (nothing is sent anywhere). Every recipe is invented: an eggless chocolate
cake the card says is "also known as Wacky cake, Depression cake or Crazy cake", in a library that already has a
recipe called "Crazy cake".
"""

import pytest
import reading
from flows import form_line, get, ingredient, post, review_body
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes
from PIL import Image

WACKY = CARD | {
    'title': 'Invented eggless chocolate cake',
    'ingredient_groups': [{'label': None, 'lines': ['200 g flour', '30 g cocoa']}],
    'steps': ['Mix everything in the tin and bake.'],
    'unsure': [],
    # As the model reads "also known as …": one repeats the title, as written, and is never suggested.
    'aliases': ['Wacky cake', 'Depression cake', 'Crazy cake', 'Invented eggless chocolate cake'],
}


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.readers = OnlyReader(fake)
    return fake


def test_the_names_a_card_gives_are_suggested_and_only_the_one_added_is_saved(client, extractor):
    crazy = post(client, '/api/recipes', {'title': 'Crazy cake'})

    extractor.replies = [ok(recipes(WACKY))]
    photo = encode(Image.new('RGB', (64, 48), 'white'), 'PNG')
    response = client.post('/api/imports/file', files={'file': ('card.png', photo, 'image/png')})
    assert response.status_code == 201, response.text
    job = response.json()
    reading.read(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')

    # The review reads the suggestions in the card's order, the title's own name left out. "Crazy cake" is still
    # suggested: whether it is free is the library's to say, when the cook adds it.
    review = get(client, f'/api/imports/{job["id"]}')
    draft = review['draft']
    assert draft['alias_suggestions'] == ['Wacky cake', 'Depression cake', 'Crazy cake']

    flour, cocoa = ingredient(client, 'Test flour')['id'], ingredient(client, 'Test cocoa')['id']
    flour_line, cocoa_line = draft['lines']
    lines = [form_line(flour_line, ingredient_id=flour), form_line(cocoa_line, ingredient_id=cocoa)]

    # Saving the name another recipe holds is refused at that name, saying whose it is.
    refused = post(client, f'/api/imports/{job["id"]}/save', review_body(draft, lines, aliases=['Crazy cake']), 422)
    [problem] = refused['detail']
    assert problem['loc'][-2:] == ['aliases', 0]
    assert 'Crazy cake' in problem['msg']

    # The cook adds "Wacky cake" alone: the recipe is saved with it and no other.
    saved = post(client, f'/api/imports/{job["id"]}/save', review_body(draft, lines, aliases=['Wacky cake']))
    assert saved['title'] == 'Invented eggless chocolate cake'
    assert saved['aliases'] == ['Wacky cake']
    assert get(client, f'/api/recipes/{saved["id"]}')['aliases'] == ['Wacky cake']
    assert get(client, f'/api/recipes/{crazy["id"]}')['aliases'] == []

    # A search by the added name finds it, saying which name matched; a suggestion not added finds nothing.
    hits = get(client, '/api/search', q='wacky')
    assert [(hit['title'], hit['matched_alias']) for hit in hits] == [('Invented eggless chocolate cake', 'Wacky cake')]
    assert get(client, '/api/search', q='depression') == []
