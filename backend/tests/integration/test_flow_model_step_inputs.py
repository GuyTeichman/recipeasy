"""What each step uses, suggested on import (#484): capture → reading → the draft's suggestions → confirm → save.

An invented sponge roll. Read by the rules alone (typed text: the default read, no model), its steps are offered
what the order rules find, each with why. Read by a model (a photo, `model_fakes.FakeExtractor` at the provider
interface as `build_extractor` returns it in the app; nothing is sent anywhere), the model is asked once more, over
the draft it read, which lines and earlier steps each step uses; what it answers is merged with the rules' own.
The cook confirms the suggestions as the review page does (`confirmedInputs`), and the saved recipe's steps take
them as inputs.

Expected values are worked out by hand from the recipe below and the canned replies.
"""

import json
import sqlite3

import pytest
import reading
from flows import form_line, get, post, put, review_body
from images import encode
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes, unreachable
from PIL import Image

from recipeasy.domain import step_input_reading
from recipeasy.domain.extractor import ModelReply

LINES = ['3 eggs', '90 g sugar', '75 g flour', '200 ml cream']
STEPS = [
    'Heat the oven to 200°C and line a swiss roll tin.',  # 1: set-up
    'Whisk the eggs and sugar until thick.',  # 2: the first sugar
    'Fold in the flour, spread in the tin and bake for 10 minutes.',  # 3: carries on 2, fills step 1's tin
    'Whip the cream to soft peaks.',  # 4: a new part, though nothing says so
    'Spread the sponge with the cream, roll up and dust with the sugar.',  # 5: the last
]
ROLL = CARD | {
    'title': 'Invented sponge roll',
    'servings_text': None,
    'work_time_min': None,
    'total_time_min': None,
    'ingredient_groups': [{'label': None, 'lines': LINES}, {'label': 'To finish', 'lines': ['1 tbsp sugar']}],
    'steps': STEPS,
    'unsure': [],
}
TYPED = '\n'.join(
    ['Invented sponge roll', '', 'Ingredients', *LINES, '', 'To finish:', '1 tbsp sugar', '', 'Method', *STEPS]
)

# By hand, what the order rules offer each step (lines: eggs 0, sugar 1, flour 2, cream 3, the finishing sugar 4),
# as (lines, steps, confidence, reason).
RULES = [
    [],
    [([0], [], 'high', 'named'), ([1], [], 'medium', 'first unused sugar')],
    [
        ([2], [], 'high', 'named'),
        ([], [1], 'low', 'follows on from step 2'),
        ([], [0], 'low', 'set up in step 1'),  # "the tin", "bake"
    ],
    [([3], [], 'high', 'named'), ([], [2], 'low', 'follows on from step 3')],
    [
        ([3], [], 'low', 'already used in step 4'),  # the cream again, used whole in step 4
        ([4], [], 'medium', 'first unused sugar'),
        ([], [3], 'low', 'follows on from step 4'),
    ],
]


def use(id: str, evidence: str = '', fraction: float | None = None) -> dict:
    return {'id': id, 'fraction': fraction, 'evidence': evidence}


# The model's reading of the steps, by the ids it was sent. Two of its uses are off the rules: S5 is no earlier step
# of step 2, and there is no L9. Both are dropped.
STEP_INPUTS = {
    'steps': [
        {'step': 'S1', 'starts_new': False, 'uses': []},
        {'step': 'S2', 'starts_new': False, 'uses': [use('L1', 'the eggs'), use('L2', 'sugar'), use('S5')]},
        {'step': 'S3', 'starts_new': False, 'uses': [use('L3', 'the flour'), use('S2'), use('S1', 'the tin')]},
        {'step': 'S4', 'starts_new': True, 'uses': [use('L4', 'the cream'), use('L9')]},
        {
            'step': 'S5',
            'starts_new': False,
            'uses': [use('S3', 'the sponge'), use('S4', 'the cream'), use('L5', 'the sugar')],
        },
    ],
    'unused': [],
}
# Merged, by hand: what both name is raised a level and says so; what the model alone names is offered at medium;
# what the rules alone name stays as it was (the model leaving it out takes nothing away).
MERGED = [
    [],
    [([0], [], 'high', 'named; the model agrees'), ([1], [], 'high', 'first unused sugar; the model agrees')],
    [
        ([2], [], 'high', 'named; the model agrees'),
        ([], [1], 'medium', 'follows on from step 2; the model agrees'),
        ([], [0], 'medium', 'set up in step 1; the model agrees'),
    ],
    [([3], [], 'high', 'named; the model agrees'), ([], [2], 'low', 'follows on from step 3')],
    [
        ([3], [], 'low', 'already used in step 4'),
        ([4], [], 'high', 'first unused sugar; the model agrees'),
        ([], [3], 'medium', 'follows on from step 4; the model agrees'),
        ([], [2], 'medium', "the model's reading"),  # "the sponge": step 3's
    ],
]


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.readers = OnlyReader(fake)
    return fake


def offered(draft: dict) -> list[list[tuple]]:
    return [
        [(s['lines'], s['steps'], s['confidence'], s['reason']) for s in step['suggested_inputs']]
        for step in draft['steps']
    ]


def ledger(data_dir, job_id: str) -> list[dict]:
    with sqlite3.connect(data_dir / 'recipeasy.db') as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute('SELECT * FROM model_usage WHERE import_job_id = ? ORDER BY rowid', (job_id,))
        return [dict(row) for row in rows]


def read_photo(client, extractor, reader: str = 'anthropic') -> str:
    photo = encode(Image.new('RGB', (64, 48), 'white'), 'PNG')
    response = client.post('/api/imports/file', files={'file': ('roll.png', photo, 'image/png')})
    assert response.status_code == 201, response.text
    job_id = response.json()['id']
    extractor.replies = [ok(recipes(ROLL))]
    reading.read(client, f'/api/imports/{job_id}/extract?reader={reader}')
    return job_id


def test_typed_text_is_read_by_the_rules_alone_and_each_suggestion_says_why(client, extractor):
    job = post(client, '/api/imports/text', {'text': TYPED})
    # The default read uses no model, though one is set up: nothing was sent, nor asked.
    assert extractor.sent == [] and extractor.asked == []
    assert job['model_outcome'] is None
    draft = get(client, f'/api/imports/{job["id"]}')['draft']
    assert [line['text'] for line in draft['lines']] == [*LINES, '1 tbsp sugar']
    assert offered(draft) == RULES


def test_a_models_reading_asks_it_the_step_inputs_and_merges_them_with_the_rules(client, extractor, data_dir):
    extractor.step_replies = [
        ModelReply(json.dumps(STEP_INPUTS), stop='end', model='invented-model', input_tokens=900, output_tokens=300)
    ]
    job_id = read_photo(client, extractor)

    # One reading of the photo, then one request over the draft read: its lines and steps by id, as text only.
    assert len(extractor.sent) == 1 and extractor.sent[0].kind == 'image'
    [asked] = extractor.asked
    assert asked.kind == 'text' and step_input_reading.is_task(asked.task) and asked.data == b''
    assert asked.text.startswith('<document>\nINGREDIENT LINES\nL1: 3 eggs\n')
    assert 'L5 [To finish]: 1 tbsp sugar\nSTEPS\nS1: Heat the oven' in asked.text
    # Both calls count, each reserved against the caps and settled: the second at its cost, $1 in and $5 out per
    # million tokens.
    rows = ledger(data_dir, job_id)
    assert [(row['outcome'], row['input_tokens'], row['output_tokens']) for row in rows] == [
        ('ok', None, None),  # the reading: its canned reply gives no usage, so its reservation stands
        ('ok', 900, 300),
    ]
    assert rows[1]['cost_microusd'] == 900 * 1 + 300 * 5

    # What the review reads: the stored draft, each suggestion with its reason.
    draft = get(client, f'/api/imports/{job_id}')['draft']
    assert offered(draft) == MERGED
    assert draft['steps'][4]['suggested_inputs'][3]['mention'] == 'the sponge'  # the step's own words
    # Only offered (rule 7): no step uses anything until the cook confirms it.
    assert all(step['input_lines'] == [] and step['input_steps'] == [] for step in draft['steps'])

    # The cook keeps it for later: the open suggestions are kept, reasons and all.
    kept = put(client, f'/api/imports/{job_id}/draft', draft)['draft']
    assert offered(kept) == MERGED

    # The cook confirms every earlier step offered at medium, as the review page does (ticked under Uses), and none
    # of the lines; then saves.
    egg = post(client, '/api/ingredients', {'name': 'Test roll egg'})['id']
    sugar = post(client, '/api/ingredients', {'name': 'Test roll sugar'})['id']
    flour = post(client, '/api/ingredients', {'name': 'Test roll flour'})['id']
    cream = post(client, '/api/ingredients', {'name': 'Test roll cream'})['id']
    ids = [egg, sugar, flour, cream, sugar]
    body = review_body(kept, [form_line(line, ingredient_id=i) for line, i in zip(kept['lines'], ids, strict=True)])
    for index, step in enumerate(kept['steps']):
        for suggestion in step['suggested_inputs']:
            if suggestion['steps'] and suggestion['confidence'] == 'medium':
                body['steps'][index]['input_steps'] += suggestion['steps']
    recipe = post(client, f'/api/imports/{job_id}/save', body)

    saved = get(client, f'/api/recipes/{recipe["id"]}')
    heat, whisk, fold, whip, _ = (step['id'] for step in saved['steps'])
    assert [sorted(step['input_step_ids']) for step in saved['steps']] == [
        [],
        [],
        sorted([whisk, heat]),
        [],  # its follow-on was low: not confirmed
        sorted([whip, fold]),
    ]
    assert [step['text'] for step in saved['steps']] == STEPS


def test_a_failed_request_for_the_step_inputs_leaves_the_reading_with_the_rules_suggestions(
    client, extractor, data_dir
):
    extractor.step_replies = [unreachable()]
    job_id = read_photo(client, extractor)
    job = get(client, f'/api/imports/{job_id}')
    assert job['model_outcome'] == 'ok' and job['draft_problem'] is None
    assert offered(job['draft']) == RULES
    # The failed call is in the ledger: no answer may still have been charged, so its reservation stands.
    assert [row['outcome'] for row in ledger(data_dir, job_id)] == ['ok', 'error']


@pytest.mark.parametrize(
    ('answer', 'outcome'),
    [
        (ModelReply('Sure! Here they are', stop='end', model='m', input_tokens=1, output_tokens=1), 'invalid_output'),
        (ModelReply('{"steps": [', stop='max_tokens', model='m', input_tokens=1, output_tokens=1), 'truncated'),
        (ModelReply('', stop='refusal', model='m', input_tokens=1, output_tokens=0), 'refused'),
    ],
)
def test_an_answer_that_cannot_be_used_leaves_the_rules_suggestions(client, extractor, data_dir, answer, outcome):
    extractor.step_replies = [answer]
    job_id = read_photo(client, extractor)
    assert offered(get(client, f'/api/imports/{job_id}')['draft']) == RULES
    assert [row['outcome'] for row in ledger(data_dir, job_id)] == ['ok', outcome]


def test_the_model_on_this_pc_is_asked_the_step_inputs_too(client, app):
    local = FakeExtractor(provider='ollama', local=True)
    app.state.readers = OnlyReader(local)
    local.step_replies = [ModelReply(json.dumps(STEP_INPUTS), stop='end', model='invented-local')]
    job_id = read_photo(client, local, reader='ollama')
    assert len(local.asked) == 1
    assert offered(get(client, f'/api/imports/{job_id}')['draft']) == MERGED


def test_the_step_inputs_are_not_asked_when_the_month_has_no_room_for_them(client, app, extractor, data_dir):
    from decimal import Decimal

    from recipeasy.services.model_budget import Budget

    # $0.10 a month. The reading reserves 1 000 tokens in at $1/M and 16 000 out at $5/M: $0.081, kept, as its canned
    # reply gives no usage. The step inputs of 5 steps would reserve 1 000 in and 4 000 + 5 x 400 = 6 000 out: $0.031,
    # and $0.112 is over the cap. Nothing is sent for them, and the reading keeps the rules' suggestions.
    app.state.budget = Budget(Decimal('0.10'), Decimal('3'), 200_000)
    job_id = read_photo(client, extractor)
    assert extractor.asked == []
    assert [row['reserved_microusd'] for row in ledger(data_dir, job_id)] == [81_000]
    job = get(client, f'/api/imports/{job_id}')
    assert job['model_outcome'] == 'ok' and offered(job['draft']) == RULES
