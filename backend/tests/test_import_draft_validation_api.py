"""What `PUT /api/imports/{id}/draft` accepts, coerces and refuses, value by value: the status, place and message.

A body is checked twice: by the API's model, which reports every problem at once and coerces as Pydantic does ("2" is
a quantity of 2), then by the domain's draft schema, which reports the first problem it finds in its own words. Both
come from one definition (`domain/draft.py`), so these pin the behaviour of the two layers together.
"""

import json

import pytest
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.main import create_app

SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'
LINE_PARTS = "'quantity', 'unit', 'item_size', 'name', 'prep_note', 'optional' or 'ingredient'"


@pytest.fixture(scope='module')
def api(tmp_path_factory):
    """A client, and the draft URL of one import in review; a refused draft leaves it as it was."""
    app = create_app(data_dir=tmp_path_factory.mktemp('drafts') / 'data')
    with TestClient(app) as client:
        job = client.post('/api/imports/text', json={'text': 'abc'}).json()
        yield app, client, f'/api/imports/{job["id"]}/draft'


def put(api, body):
    _, client, url = api
    content = body if isinstance(body, str) else json.dumps(body)
    return client.put(url, content=content, headers={'content-type': 'application/json'})


def stored(api):
    conn = db.connect(api[0].state.db_path)
    try:
        return json.loads(conn.execute('SELECT draft FROM import_job').fetchone()[0])
    finally:
        conn.close()


def line(**fields):
    return {'lines': [{'text': 'x', **fields}]}


def step(**fields):
    return {'steps': [{'text': 'x', **fields}]}


@pytest.mark.parametrize(
    ('field', 'sent', 'kept'),
    [
        ('yield_quantity', '2', 2.0),
        ('yield_quantity', True, 1.0),
        ('yield_quantity', 2, 2.0),
        ('complexity', '3', 3),
        ('complexity', 3.0, 3),
        ('complexity', True, 1),
        ('region_inferred', 'yes', True),
        ('region_inferred', 1, True),
        ('work_time_s', 2**53 - 1, 9007199254740991),
        ('title', 'Lemon\u202e drizzle\x07', 'Lemon drizzle'),
        ('title', 'x' * 200, 'x' * 200),
        ('image_url', 'HTTPS://example.com/a.png', 'HTTPS://example.com/a.png'),
    ],
)
def test_a_value_is_coerced_and_stored(api, field, sent, kept):
    response = put(api, {field: sent})
    assert response.status_code == 200, response.text
    value = stored(api)[field]
    assert value == kept
    assert type(value) is type(kept)
    assert response.json()['draft'][field] == kept


def test_the_bracketed_amount_mark_may_be_sent_and_is_never_stored(api):
    response = put(api, line(amount_in_brackets=True))
    assert response.status_code == 200
    assert response.json()['draft']['lines'][0]['amount_in_brackets'] is False  # worked out again when served
    assert 'amount_in_brackets' not in stored(api)['lines'][0]


@pytest.mark.parametrize(
    ('body', 'errors'),
    [
        # Refused by the API's model.
        ({'title': 5}, [('string_type', ['title'], 'Input should be a valid string')]),
        (
            {'title': 'x' * 200 + '\x07'},  # counted before it is cleaned, unlike in the domain
            [('string_too_long', ['title'], 'String should have at most 200 characters')],
        ),
        (
            {'source_language': 'x' * 41},
            [('string_too_long', ['source_language'], 'String should have at most 40 characters')],
        ),
        (
            {'yield_quantity': -1},
            [('greater_than_equal', ['yield_quantity'], 'Input should be greater than or equal to 0')],
        ),
        (
            {'complexity': 3.5},
            [
                (
                    'int_from_float',
                    ['complexity'],
                    'Input should be a valid integer, got a number with a fractional part',
                )
            ],
        ),
        (
            {'region_inferred': 2},
            [('bool_parsing', ['region_inferred'], 'Input should be a valid boolean, unable to interpret input')],
        ),
        (
            {'calories': 1, 'lines': [{'text': 'x', 'colour': 1}]},  # every problem at once
            [
                ('extra_forbidden', ['lines', 0, 'colour'], 'Extra inputs are not permitted'),
                ('extra_forbidden', ['calories'], 'Extra inputs are not permitted'),
            ],
        ),
        ({'lines': None}, [('list_type', ['lines'], 'Input should be a valid list')]),
        ({'lines': [{}]}, [('missing', ['lines', 0, 'text'], 'Field required')]),
        (
            {'lines': ['x']},
            [
                (
                    'model_attributes_type',
                    ['lines', 0],
                    'Input should be a valid dictionary or object to extract fields from',
                )
            ],
        ),
        (
            {'aliases': ['x'] * 11},
            [('too_long', ['aliases'], 'List should have at most 10 items after validation, not 11')],
        ),
        (
            {'aliases': ['x' * 201]},
            [('string_too_long', ['aliases', 0], 'String should have at most 200 characters')],
        ),
        ({'region': 'mars'}, [('literal_error', ['region'], "Input should be 'us' or 'eu'")]),
        (
            line(item_size='huge'),
            [('enum', ['lines', 0, 'item_size'], "Input should be 'each', 's', 'm', 'l' or 'xl'")],
        ),
        (
            line(quantity='a'),
            [
                (
                    'float_parsing',
                    ['lines', 0, 'quantity'],
                    'Input should be a valid number, unable to parse string as a number',
                )
            ],
        ),
        (
            line(confidence={'colour': 'low', 'unit': 'sure'}),
            [
                ('literal_error', ['lines', 0, 'confidence', 'colour', '[key]'], f'Input should be {LINE_PARTS}'),
                ('literal_error', ['lines', 0, 'confidence', 'unit'], "Input should be 'high', 'medium' or 'low'"),
            ],
        ),
        (line(checked=['x']), [('literal_error', ['lines', 0, 'checked', 0], f'Input should be {LINE_PARTS}')]),
        (
            line(candidates=[{'ingredient_id': SUGAR, 'score': 1.5}]),
            [('less_than_equal', ['lines', 0, 'candidates', 0, 'score'], 'Input should be less than or equal to 1')],
        ),
        (
            step(input_lines=['0', -1]),
            [('greater_than_equal', ['steps', 0, 'input_lines', 1], 'Input should be greater than or equal to 0')],
        ),
        (
            {'image_url': 'javascript:alert(1)'},
            [
                (
                    'string_pattern_mismatch',
                    ['image_url'],
                    "String should match pattern '^[Hh][Tt][Tt][Pp][Ss]?://[^\\s<>\"]+$'",
                )
            ],
        ),
        # Accepted by the API's model, refused by the domain.
        (
            {'work_time_s': 2**53},
            [('value_error', ['work_time_s'], 'must be a whole number of at most 9007199254740991')],
        ),
        (line(ingredient_id='42'), [('value_error', ['lines', 0, 'ingredient_id'], 'must be an id')]),
        (line(checked=['name', 'name']), [('value_error', ['lines', 0, 'checked', 1], 'names a part twice')]),
        (
            line(recipe_offers=[{}]),
            [('value_error', ['lines', 0, 'recipe_offers', 0], 'must name either a recipe or an import')],
        ),
        (
            step(suggested_inputs=[{'mention': 'x'}]),
            [('value_error', ['steps', 0, 'suggested_inputs', 0], 'must name lines or an earlier step')],
        ),
        (
            step(portions=[{'text': 'x'}]),
            [('value_error', ['steps', 0, 'portions', 0], 'must name either a line or a step')],
        ),
    ],
)
def test_a_draft_that_does_not_fit_is_refused_at_its_place(api, body, errors):
    assert put(api, {'title': 'Lemon drizzle'}).status_code == 200
    response = put(api, body)
    assert response.status_code == 422
    found = [(error['type'], error['loc'], error['msg']) for error in response.json()['detail']]
    assert found == [(kind, ['body', *loc], message) for kind, loc, message in errors]
    assert stored(api)['title'] == 'Lemon drizzle'


def test_a_lone_surrogate_is_refused_in_text_and_in_a_key(api):
    message = 'Input should be a valid string, unable to parse raw data as a unicode string'
    for body, loc in (('{"title": "a\\ud800"}', ['body', 'title']), ('{"\\ud800": 1}', ['body', '\\ud800', '[key]'])):
        response = put(api, body)
        assert response.status_code == 422
        [error] = response.json()['detail']
        assert (error['type'], error['loc'], error['msg']) == ('string_unicode', loc, message)
