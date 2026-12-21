"""Steps shared by the golden-path flows (#222): the calls a user's clicks make, each checked for success.

Named `flows` (not `helpers`) so it cannot clash with another test folder's module on pytest's import path.
"""

from functools import partial

import httpx

from recipeasy.domain.derived_tags import TAG_KEYS
from recipeasy.fetcher import fetch_page

PUBLIC = '93.184.216.34'

# Seeded by migration 0003; their names are the catalogue's own.
FLOUR = '6739b077-67da-449a-8c97-5a0254029b13'  # All-purpose flour
EGG = 'a3a6b963-6907-4629-95a0-320bde2fd067'  # Egg


def ok(response, status=200):
    """The response's JSON, after checking its status."""
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def post(client, path, body, status=201):
    return ok(client.post(path, json=body), status)


def put(client, path, body, status=200):
    return ok(client.put(path, json=body), status)


def get(client, path, status=200, **params):
    return ok(client.get(path, params=params), status)


def serve_page(body: bytes, content_type: str = 'text/html; charset=utf-8'):
    """The real fetcher, over a mock transport answering every URL with `body` from a public address."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={'content-type': content_type}, stream=httpx.ByteStream(body))

    return partial(fetch_page, resolve=lambda host, port: [PUBLIC], transport=httpx.MockTransport(handler))


def ingredient(client, name, *, flags=None, **fields):
    """Create a catalogue ingredient as the ingredient form does."""
    body = {'name': name, **fields}
    if flags is not None:
        body['flags'] = flags
    return post(client, '/api/ingredients', body)


def replace_body(recipe, **changes):
    """The full PUT body the recipe form sends for a stored recipe: every field, lines and steps keeping their ids."""
    derived = ('ingredient_name', 'normalised_quantity', 'normalised_unit', 'scaled_by', 'sub_recipe_factor')
    lines = [{k: v for k, v in line.items() if k not in derived} for line in recipe['lines']]
    line_index = {line['id']: index for index, line in enumerate(recipe['lines'])}
    step_index = {step['id']: index for index, step in enumerate(recipe['steps'])}
    steps = [
        {
            'id': step['id'],
            'text': step['text'],
            'duration_s': step['duration_s'],
            'temperature': step['temperature'],
            'temperature_unit': step['temperature_unit'],
            'input_lines': [line_index[i] for i in step['input_line_ids'] if i in line_index],
            'input_steps': [step_index[i] for i in step['input_step_ids']],
            'portions': [
                {'line': line_index[i], 'text': p['text']}
                if i in line_index
                else {'step': step_index[i], 'text': p['text']}
                for i, p in step['portions'].items()
                if i in line_index or i in step_index
            ],
        }
        for step in recipe['steps']
    ]
    keys = (
        'title',
        'description',
        'yield_quantity',
        'yield_unit',
        'yield_label',
        'work_time_s',
        'total_time_s',
        'complexity',
        'tin_size',
        'source',
        'notes',
        'region',
        'region_inferred',
        'servings_low',
        'servings_high',
        'measured_weight_g',
    )
    body = {key: recipe[key] for key in keys}
    body |= {'lines': lines, 'steps': steps, 'tags': [{'name': t['name'], 'kind': t['kind']} for t in recipe['tags']]}
    return body | changes


def edit_line(recipe, line_id, **changes):
    """The PUT body for the recipe with one line's fields changed (a changed amount drops its stored quantity)."""
    body = replace_body(recipe)
    for line in body['lines']:
        if line['id'] == line_id:
            if 'quantity_text' in changes and 'quantity' not in changes:
                line.pop('quantity')  # as the form does: the server reads the new text
            line.update(changes)
    return body


def texts(view):
    """A view's lines as (name, amount text) pairs."""
    return [(line['name'], line['text']) for line in view['lines']]


def tags_of(derived):
    """Derived tags as {key: value}, with '*' marking a no that is optional only."""
    return {tag['key']: tag['value'] + ('*' if tag['optional_only'] else '') for tag in derived['tags']}


ALL_UNKNOWN = dict.fromkeys(TAG_KEYS, 'unknown')


def search(client, q='', **filters):
    """Search hits as (title, variant name) pairs."""
    return [(hit['title'], hit['variant_name']) for hit in get(client, '/api/search', q=q, **filters)]
