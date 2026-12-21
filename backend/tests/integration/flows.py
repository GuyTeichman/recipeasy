"""Steps shared by the golden-path flows (#222): the calls a user's clicks make, each checked for success.

Named `flows` (not `helpers`) so it cannot clash with another test folder's module on pytest's import path.
"""

from functools import partial

import httpx

from recipeasy import photos
from recipeasy.domain.derived_tags import TAG_KEYS
from recipeasy.fetcher import FetchLimits, fetch_image, fetch_page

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


def serve_image(body: bytes, content_type: str = 'image/jpeg'):
    """The real image fetcher (#220), with the app's byte limit, over a mock transport answering with `body`."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={'content-type': content_type}, stream=httpx.ByteStream(body))

    return partial(
        fetch_image,
        limits=FetchLimits(max_bytes=photos.MAX_PHOTO_BYTES),
        resolve=lambda host, port: [PUBLIC],
        transport=httpx.MockTransport(handler),
    )


def form_line(draft_line, *, ingredient_id=None, sub_recipe_id=None, quantity_text=None):
    """One reviewed line as the form sends it (web/src/recipe-form/draft.ts `toRequest`).

    The import's number goes along only while the cook left its amount text as read; once the text is edited, only
    the text is sent, for the server to read. `ingredient_id` is the cook's pick (the draft's match, or another).
    """
    shown = shown_amount(draft_line)
    text = shown if quantity_text is None else quantity_text
    line = {
        'group_label': draft_line['group_label'],
        'quantity_text': text or None,
        'unit': draft_line['unit'],
        'item_size': draft_line['item_size'] if ingredient_id else None,
        'ingredient_id': ingredient_id,
        'sub_recipe_id': sub_recipe_id,
        'sub_recipe_variant_id': None,
        'optional': draft_line['optional'],
        'prep_note': draft_line['prep_note'],
    }
    if shown and draft_line['quantity'] is not None and text == shown:
        line['quantity'] = draft_line['quantity']
    return line


def shown_amount(draft_line):
    """The amount the review shows for a draft line (`reviewFromImport`): its text, or the precise measure.

    When the quantity is the text's bracketed amount in the line's unit ("1/2 tsp (3g)" kept as 3 g), the form shows
    that number, written in full as JavaScript's String() writes it ("3", "113.4").
    """
    quantity = draft_line['quantity']
    if draft_line.get('amount_in_brackets') and quantity is not None:
        return str(int(quantity)) if float(quantity).is_integer() else repr(float(quantity))
    return draft_line['quantity_text']


def review_body(draft, lines, **changes):
    """The save body the review form builds from an import's draft (`reviewFromImport`, then `toRequest`).

    Every field the form carries over from the draft, with the cook's `lines` (see `form_line`); steps keep their
    text, time and temperature, and take no inputs until the cook confirms one.
    """
    region = draft['region']
    body = {
        'title': (draft['title'] or '').strip(),
        'description': draft['description'],
        'yield_quantity': draft['yield_quantity'],
        'yield_unit': draft['yield_unit'],
        'yield_label': draft['yield_label'],
        # Each extra yield's row (#259); a range left unset is the cook's to fill in or remove before saving.
        'extra_yields': [
            {'quantity': extra['quantity'], 'unit': extra['unit'], 'note': extra['note'], 'tin': extra['tin']}
            for extra in draft['extra_yields']
        ],
        # The draft's alias suggestions are only offered (#270): none is saved until the cook adds it.
        'aliases': [],
        'work_time_s': draft['work_time_s'],
        'total_time_s': draft['total_time_s'],
        'complexity': draft['complexity'],
        'tin_size': draft['tin_size'],
        'servings_low': draft['servings_low'],
        'servings_high': draft['servings_high'],
        'measured_weight_g': draft.get('measured_weight_g'),
        'source': draft['source'],
        'notes': draft['notes'],
        # A region with no value is the app's to work out; any other is kept as the draft has it.
        'region': region,
        'region_inferred': region is None or draft['region_inferred'],
        'lines': lines,
        'steps': [
            {
                'text': step['text'].strip(),
                'duration_s': step['duration_s'],
                'temperature': step['temperature'],
                'temperature_unit': None if step['temperature'] is None else (step['temperature_unit'] or 'C'),
                'input_lines': [],
                'input_steps': [],
                'portions': [],
            }
            for step in draft['steps']
        ],
        'tags': [{'name': tag['name'], 'kind': tag['kind']} for tag in draft['tags']],
    }
    return body | changes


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
