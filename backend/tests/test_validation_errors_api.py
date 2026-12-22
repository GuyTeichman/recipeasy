"""Request validation errors (422) on real routes, including bodies the default handler could not echo (#137).

A JSON string may escape a lone surrogate (`"\\ud800"`). Python's JSON parser accepts it, Pydantic refuses it, and
FastAPI's default handler echoes it back as `input`, which cannot be encoded as UTF-8: the client got a 500. The test
client cannot encode a lone surrogate itself, so these tests send the escaped JSON as raw bytes.
"""

import json
import math

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict

from recipeasy.api.errors import install_error_handlers
from recipeasy.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def send_raw(client, method, url, body):
    # json.dumps escapes the lone surrogate as the six ASCII characters \ud800, as a browser's JSON.stringify does.
    content = json.dumps(body).encode('ascii')
    return client.request(method, url, content=content, headers={'Content-Type': 'application/json'})


# What Pydantic says about a string it cannot read as Unicode; the echoed input shows the surrogate escaped.
UNICODE_MSG = 'Input should be a valid string, unable to parse raw data as a unicode string'


def test_recipe_post_with_a_lone_surrogate_is_422_on_its_field(client):
    response = send_raw(client, 'POST', '/api/recipes', {'title': 'a\ud800'})

    assert response.status_code == 422
    assert response.json() == {
        'detail': [{'type': 'string_unicode', 'loc': ['body', 'title'], 'msg': UNICODE_MSG, 'input': 'a\\ud800'}]
    }


def test_ingredient_put_with_a_lone_surrogate_is_422_on_its_field(client):
    created = client.post('/api/ingredients', json={'name': 'Quince paste'})
    assert created.status_code == 201, created.text
    ingredient = created.json()
    body = {key: value for key, value in ingredient.items() if key != 'id'}
    body['aliases'] = ['membrillo', 'x\udfff']

    response = send_raw(client, 'PUT', f'/api/ingredients/{ingredient["id"]}', body)

    assert response.status_code == 422, response.text
    assert response.json() == {
        'detail': [{'type': 'string_unicode', 'loc': ['body', 'aliases', 1], 'msg': UNICODE_MSG, 'input': 'x\\udfff'}]
    }
    # Refused, so nothing changed.
    assert client.get(f'/api/ingredients/{ingredient["id"]}').json()['aliases'] == []


@pytest.mark.parametrize(('number', 'echoed'), [(math.nan, 'nan'), (math.inf, 'inf'), (-math.inf, '-inf')])
@pytest.mark.parametrize(
    ('url', 'body', 'field'),
    [
        ('/api/recipes', {'title': 'Quince tart'}, 'yield_quantity'),
        ('/api/ingredients', {'name': 'Quince paste'}, 'density_g_per_ml'),
    ],
)
def test_a_number_that_is_not_finite_is_422_on_its_field(client, url, body, field, number, echoed):
    # Python's JSON parser reads a bare NaN or Infinity, but the answer cannot hold one: it was a 500 (#303).
    before = client.get(url).json()  # the catalogue starts seeded
    response = send_raw(client, 'POST', url, body | {field: number})

    assert response.status_code == 422, response.text
    [error] = response.json()['detail']
    assert error['loc'] == ['body', field]
    assert error['input'] == echoed
    assert client.get(url).json() == before


def test_a_lone_surrogate_in_a_key_and_a_nested_value_is_422_on_each(client):
    # A key's error sits at `[key]` under it, as Pydantic reports a bad dict key; the key is echoed escaped in `loc`.
    body = {'title': 'Quince tart', 'lines': [{'quantity_text': '2'}, {'\ud800': 'a\udc00'}]}
    response = send_raw(client, 'POST', '/api/recipes', body)

    assert response.status_code == 422
    assert response.json() == {
        'detail': [
            {
                'type': 'string_unicode',
                'loc': ['body', 'lines', 1, '\\ud800', '[key]'],
                'msg': UNICODE_MSG,
                'input': '\\ud800',
            },
            {'type': 'string_unicode', 'loc': ['body', 'lines', 1, '\\ud800'], 'msg': UNICODE_MSG, 'input': 'a\\udc00'},
        ]
    }
    assert client.get('/api/recipes').json() == []


def test_a_surrogate_pair_is_ordinary_text(client):
    # "🍋" escapes one character, a lemon: a valid pair, not a lone surrogate.
    response = send_raw(client, 'POST', '/api/recipes', {'title': 'Lemon bars 🍋'})

    assert response.status_code == 201, response.text
    assert response.json()['title'] == 'Lemon bars 🍋'


def test_the_handler_alone_makes_an_echoed_lone_surrogate_encodable():
    # Without the app's dependency, Pydantic itself refuses a lone surrogate in a dict key and echoes the whole body
    # as `input`; FastAPI's default handler then failed to encode it. The handler must escape it instead.
    app = FastAPI()
    install_error_handlers(app)

    class Tin(BaseModel):
        model_config = ConfigDict(extra='forbid')
        size: str = ''

    @app.post('/tins')
    def tins(tin: Tin) -> None:
        return None

    with TestClient(app) as bare_client:
        response = send_raw(bare_client, 'POST', '/tins', {'\ud800': 1})

    assert response.status_code == 422, response.text
    assert response.json() == {
        'detail': [{'type': 'string_unicode', 'loc': ['body'], 'msg': UNICODE_MSG, 'input': '\\ud800'}]
    }


def test_an_ordinary_422_keeps_fastapis_shape(client):
    # Hand-written: what FastAPI's default handler returns, input and ctx included.
    response = client.post('/api/ingredients', json={'name': 'Muhammara', 'density_g_per_ml': 0})

    assert response.status_code == 422
    assert response.json() == {
        'detail': [
            {
                'type': 'greater_than',
                'loc': ['body', 'density_g_per_ml'],
                'msg': 'Input should be greater than 0',
                'input': 0,
                'ctx': {'gt': 0},
            }
        ]
    }


def test_an_ordinary_422_with_non_ascii_text_echoes_it_unchanged(client):
    response = client.post('/api/recipes', json={'title': 'Crème brûlée', 'complexity': 'עשר'})

    assert response.status_code == 422
    assert response.json() == {
        'detail': [
            {
                'type': 'int_parsing',
                'loc': ['body', 'complexity'],
                'msg': 'Input should be a valid integer, unable to parse string as an integer',
                'input': 'עשר',
            }
        ]
    }


def test_a_deeply_nested_body_is_never_a_500(client):
    # Python's JSON parser nests deeper (2000 parses) than a recursive walk can follow, and refuses deeper still
    # (5000) with a RecursionError: neither may turn a request into a 500.
    headers = {'Content-Type': 'application/json'}
    for depth in (2000, 5000):
        body = b'[' * depth + b']' * depth
        assert client.request('GET', '/api/recipes', content=body, headers=headers).status_code == 200

    response = client.request('POST', '/api/recipes', content=b'[' * 2000 + b']' * 2000, headers=headers)
    assert response.status_code == 422, response.text
    # Echoing a body this deep cannot be encoded either, so its `input` is left out; the rest is as FastAPI's.
    assert response.json() == {
        'detail': [
            {
                'type': 'model_attributes_type',
                'loc': ['body'],
                'msg': 'Input should be a valid dictionary or object to extract fields from',
            }
        ]
    }

    deep = b'[' * 2000 + b'"a\\ud800"' + b']' * 2000
    response = client.request('POST', '/api/recipes', content=deep, headers=headers)
    assert response.status_code == 422, response.text
    assert response.json() == {
        'detail': [{'type': 'string_unicode', 'loc': ['body', *[0] * 2000], 'msg': UNICODE_MSG, 'input': 'a\\ud800'}]
    }
