"""Model extraction suggests the earlier steps a step uses (#230): capture → extraction → review → save → read back.

A photo of an invented sponge roll is read by the model (`model_fakes.FakeExtractor`, at the provider interface, as
`build_extractor` returns it in the app; nothing is sent anywhere). The model says step 3 folds in "the egg mixture"
step 1 made, and step 4 fills with half the cream step 2 whipped. The draft only offers both; the cook confirms them
as the review page does (`confirmedInputs`: the step ticked under Uses, its portion typed), and the saved recipe's
steps take those steps as inputs.

Expected values are worked out by hand from the canned reply below.
"""

import pytest
from flows import EGG, FLOUR, form_line, get, post, put, review_body
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes
from PIL import Image

ROLL = CARD | {
    'title': 'Invented sponge roll',
    'servings_text': None,
    'work_time_min': None,
    'total_time_min': None,
    'ingredient_groups': [{'label': None, 'lines': ['3 eggs', '90 g sugar', '75 g flour', '200 ml cream']}],
    'steps': [
        'Whisk the eggs and sugar until thick.',  # step 1: makes "the egg mixture"
        'Whip the cream to soft peaks.',  # step 2
        'Fold the flour into the egg mixture.',  # step 3: uses step 1
        'Bake in a lined tin for 10 minutes, then spread with half the whipped cream and roll.',  # step 4: ½ of step 2
    ],
    'unsure': [],
    # 0-based, as the schema asks: step 3 (index 2) uses step 1 (index 0); step 4 uses half of step 2.
    'step_uses': [
        {'step': 2, 'uses': 0, 'words': 'the egg mixture', 'fraction': None},
        {'step': 3, 'uses': 1, 'words': 'half the whipped cream', 'fraction': 0.5},
        {'step': 3, 'uses': 3, 'words': 'roll', 'fraction': None},  # itself: dropped
        {'step': 1, 'uses': 2, 'words': 'the cream', 'fraction': None},  # a later step: dropped
    ],
}


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.readers = OnlyReader(fake)
    return fake


def test_a_step_the_model_read_as_using_an_earlier_one_saves_with_it_once_the_cook_confirms(client, extractor):
    photo = encode(Image.new('RGB', (64, 48), 'white'), 'PNG')
    response = client.post('/api/imports/file', files={'file': ('roll.png', photo, 'image/png')})
    assert response.status_code == 201, response.text
    job = response.json()
    extractor.replies = [ok(recipes(ROLL))]

    post(client, f'/api/imports/{job["id"]}/extract?reader=anthropic', None, status=200)
    # What the review page reads: the stored draft.
    draft = get(client, f'/api/imports/{job["id"]}')['draft']

    step_suggestions = [[s for s in step['suggested_inputs'] if s['steps']] for step in draft['steps']]
    assert step_suggestions == [
        [],
        [],  # the later step it named is dropped
        [{'lines': [], 'steps': [0], 'mention': 'the egg mixture', 'portion': None, 'confidence': 'medium'}],
        [{'lines': [], 'steps': [1], 'mention': 'half the whipped cream', 'portion': '½', 'confidence': 'medium'}],
    ]
    # Our own reader still suggests the lines first: "the flour" in step 3 is the flour line (index 2), named as
    # parsed (high); "egg" before "mixture" names the mixture, not the eggs.
    assert draft['steps'][2]['suggested_inputs'][0] == {
        'lines': [2],
        'steps': [],
        'mention': 'flour',
        'portion': None,
        'confidence': 'high',
    }
    # Only offered: no step uses anything until the cook confirms it.
    assert all(step['input_steps'] == [] and step['portions'] == [] for step in draft['steps'])

    # The cook saves progress before deciding: the open suggestions are kept as they are.
    saved_progress = put(client, f'/api/imports/{job["id"]}/draft', draft)['draft']
    assert [s['suggested_inputs'] for s in saved_progress['steps']] == [s['suggested_inputs'] for s in draft['steps']]

    # The cook confirms both step suggestions, as the review page does: the suggested step ticked under Uses, and
    # the suggested portion as its "how much".
    sugar = post(client, '/api/ingredients', {'name': 'Test roll sugar'})['id']
    cream = post(client, '/api/ingredients', {'name': 'Test roll cream'})['id']
    eggs, sugar_line, flour, cream_line = draft['lines']
    body = review_body(
        draft,
        [
            form_line(eggs, ingredient_id=EGG),
            form_line(sugar_line, ingredient_id=sugar),
            form_line(flour, ingredient_id=FLOUR),
            form_line(cream_line, ingredient_id=cream),
        ],
    )
    for index, step in enumerate(saved_progress['steps']):
        for suggestion in step['suggested_inputs']:
            if suggestion['steps']:
                [used] = suggestion['steps']
                body['steps'][index]['input_steps'].append(used)
                if suggestion['portion'] is not None:
                    body['steps'][index]['portions'].append({'step': used, 'text': suggestion['portion']})
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)

    saved = get(client, f'/api/recipes/{recipe["id"]}')
    whisk, whip, fold, bake = saved['steps']
    assert [step['input_step_ids'] for step in saved['steps']] == [[], [], [whisk['id']], [whip['id']]]
    # Step 3 takes all of step 1's egg mixture; step 4 half of step 2's cream.
    assert fold['portions'] == {}
    assert bake['portions'] == {whip['id']: {'kind': 'fraction', 'value': 0.5, 'text': '½'}}
    assert [step['input_line_ids'] for step in saved['steps']] == [[], [], [], []]  # no line was confirmed
    assert [step['text'] for step in saved['steps']] == ROLL['steps']
