"""The whole JSON of the recipe view, the variant view and the shopping lists, pinned (#368).

The other view and shopping list tests assert the fields each rule is about; these hold everything a client gets,
key order included, over one invented library built through the API. The expected replies are the files in
`fixtures/shown/`, with ids written as names ('layers/lines/1') and a photo's version as 'VERSION'.

When a reply is meant to change (a new field, say), rewrite the files, from the repo root:

    REWRITE_SHOWN_PAGES=1 uv run --project backend pytest backend/tests/test_shown_pages_api.py

(in PowerShell, `$env:REWRITE_SHOWN_PAGES = '1'` first, and `Remove-Item Env:REWRITE_SHOWN_PAGES` after). Every test
then fails on purpose, so a rewrite never passes for a check. Read the whole `git diff` of `fixtures/shown/` before
committing it: the files are only worth what that reading is, and anything in it you did not mean to change is a bug.

Every ingredient is the test's own, the egg included, so a change to the seeded catalogue moves none of this. The egg is
counted, with weights by region: US small 38 g, medium 44 g, large 50 g, extra large 56 g; EU medium 51 g, large 60 g.
The kitchen region is EU. The arithmetic behind the numbers, by hand:

- **Sponge** (US region, 1 layer, weighs 400 g): 120 g flour (0.5 g/ml), 2 large eggs (US: 50 g each), 1 tsp rising
  powder (4.93 ml x 0.9 g/ml = 4.44 g), 100 ml milk (no density), 80 g butter. Its Oily variant takes 50 ml oil
  (0.92 g/ml: 46 g) for the butter. **Jam** (200 g, no region): 300 g berries, ½ cup sugar (118.29 ml x 0.85 g/ml =
  100.55 g), a pinch of salt.
- **Layer cake** (EU region): 2x sponge, 100 g jam (half of it), 3 large eggs, 2 cans of beans, 1 lemon (no weight per
  item), salt to taste, 30 g nuts (optional), and jam as needed (its lines listed as written, never summed).
- As made once: flour 2 x 120 = 240 g; butter 160 g; powder 2 tsp; milk 200 ml; berries 150 g; sugar 50.3 g; salt 1
  pinch. Eggs 2 x 2 US large + 3 EU large = 200 + 180 = 380 g: 6 large is 360 g (-5.3 %), 7 medium 357 g (-6.1 %),
  8 medium 408 g (+7.4 %), so the nearest half: 6½ large, 390 g (+2.6 %).
- The sponge's 2 US large eggs are 100 g: 2 EU medium, 102 g (+2 %; 2 large would be +20 %).
- **Flan** (no region): 2 large eggs, taken by the list as the kitchen's: 120 g; 1 lemon, 2 cans, a pinch of salt.
"""

import json
import os
import re
from pathlib import Path

import pytest
from helpers import new_id, post
from images import encode
from PIL import Image

EXPECTED = Path(__file__).parent / 'fixtures' / 'shown'
# Not a RECIPEASY_* name: the tests' isolation clears those.
REWRITE = bool(os.environ.get('REWRITE_SHOWN_PAGES'))
UUID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
VERSION = re.compile(r'\?v=[0-9a-f]{32}')
READ_ONLY = ('ingredient_name', 'normalised_quantity', 'normalised_unit', 'scaled_by', 'sub_recipe_factor')
NOT_IN_EGG = ('alcohol', 'chametz', 'dairy', 'fish', 'gluten', 'kitniyot', 'meat', 'not_halal', 'not_kosher', 'peanut')
NOT_IN_EGG += ('sesame', 'shellfish', 'slaughter_byproduct', 'soy', 'tree_nut')


class Library:
    """What was made, by name, and the name of every id in it."""

    def __init__(self, client):
        self.client = client
        self.names = {}

    def named(self, name, made):
        """`made`, its id and those of its lines, steps and tags named after `name`."""
        self.names[made['id']] = name
        for field in ('lines', 'steps', 'tags'):
            self.names |= {part['id']: f'{name}/{field}/{index}' for index, part in enumerate(made.get(field, []))}
        return made

    def ingredient(self, name, **fields):
        return self.named(name, post(self.client, '/api/ingredients', {'name': f'Sample {name}', **fields}))['id']

    def recipe(self, name, title, **fields):
        return self.named(name, post(self.client, '/api/recipes', {'title': title, **fields}))

    def variant(self, name, recipe, title, *operations):
        path = f'/api/recipes/{recipe["id"]}/variants'
        return self.named(name, post(self.client, path, {'name': title, 'operations': list(operations)}))

    def readable(self, response):
        """The reply's JSON text with each id as its name."""
        assert response.status_code == 200, response.text
        return VERSION.sub('?v=VERSION', UUID.sub(lambda found: self.names[found[0]], response.text))


def line(ingredient_id, text=None, quantity=None, unit=None, **fields):
    return {'ingredient_id': ingredient_id, 'quantity_text': text, 'quantity': quantity, 'unit': unit, **fields}


def photo():
    return {'file': ('photo.png', encode(Image.new('RGB', (40, 30), 'orange'), 'PNG'), 'image/png')}


@pytest.fixture
def library(client):
    """The invented library of the module's docstring."""
    made = Library(client)
    baking = made.named('baking', post(client, '/api/ingredient-categories', {'name': 'Sample baking'}))['id']
    eggs = made.named('egg-category', post(client, '/api/ingredient-categories', {'name': 'Invented eggs'}))['id']
    weights = {'us': {'s': 38, 'm': 44, 'l': 50, 'xl': 56}, 'eu': {'m': 51, 'l': 60}}
    egg = made.ingredient(
        'egg',
        plural_name='sample eggs',
        category_id=eggs,
        density_g_per_ml=1.027,
        measured_as='count',
        default_item_size='l',
        regional_item_weights={
            region: {size: {'weight_g': grams} for size, grams in sizes.items()} for region, sizes in weights.items()
        },
        flags=dict.fromkeys(NOT_IN_EGG, False) | {'egg': True, 'animal_derived': True},
    )
    flour = made.ingredient('flour', density_g_per_ml=0.5, category_id=baking, flags={'gluten': True})
    powder = made.ingredient('rising powder', density_g_per_ml=0.9, leavening=True, category_id=baking)
    milk = made.ingredient('milk')
    butter = made.ingredient('butter', density_g_per_ml=0.911)
    oil = made.ingredient('oil', density_g_per_ml=0.92, measured_as='pour')
    berries = made.ingredient('berry', plural_name='Sample berries')
    sugar = made.ingredient('sugar', density_g_per_ml=0.85)
    salt = made.ingredient('salt')
    beans = made.ingredient('beans')
    lemon = made.ingredient('lemon', plural_name='Sample lemons')
    nuts = made.ingredient('nuts')
    jam = made.recipe(
        'jam',
        'Sample jam',
        yield_quantity=200,
        yield_unit='g',
        lines=[line(berries, '300', 300, 'g'), line(sugar, '½', 0.5, 'cup'), line(salt, 'a pinch')],
        steps=[{'text': 'Boil it all.', 'input_lines': [0, 1, 2], 'duration_s': 600}],
    )
    sponge = made.recipe(
        'sponge',
        'Sample sponge',
        region='us',
        yield_quantity=1,
        yield_unit='layer',
        extra_yields=[{'quantity': 5, 'unit': 'cupcakes', 'note': 'to share', 'tin': 'muffin tin'}],
        measured_weight_g=400,
        tin_size='20 cm round',
        servings_low=3,
        servings_high=4,
        lines=[
            line(flour, '120', 120, 'g', prep_note='sifted'),
            line(egg, '2 large', 2, None, item_size='l'),
            line(powder, '1', 1, 'tsp'),
            line(milk, '100', 100, 'ml'),
            line(butter, '80', 80, 'g'),
        ],
        steps=[
            {
                'text': 'Whisk the eggs with half the flour.',
                'input_lines': [0, 1],
                'portions': [{'line': 0, 'text': '½'}, {'line': 1, 'text': '1 egg'}],
            },
            {
                'text': 'Fold in the rest and bake.',
                'input_lines': [0, 1, 2, 3, 4],
                'input_steps': [0],
                'temperature': 180,
                'temperature_unit': 'C',
                'duration_s': 1500,
            },
        ],
    )
    made.names[added_line := new_id()] = 'oily/added-line'
    oily = made.variant(
        'oily',
        sponge,
        'Oily',
        {'op': 'replace_line', 'line_id': sponge['lines'][4]['id'], 'line': line(oil, '50', 50, 'ml')},
        {
            'op': 'add_line',
            'after_line_id': sponge['lines'][0]['id'],
            'line': line(nuts, '10', 10, 'g', id=added_line),
        },
    )
    layers = made.recipe(
        'layers',
        'Sample layer cake',
        aliases=['Sample gateau'],
        description='Two layers and jam.',
        region='eu',
        yield_quantity=12,
        yield_unit='slices',
        work_time_s=1800,
        total_time_s=5400,
        complexity=3,
        servings_low=6,
        source='Invented for tests',
        notes='Keeps two days.',
        tags=[{'name': 'Sample cake', 'kind': 'type'}],
        lines=[
            {'group_label': 'Base', 'sub_recipe_id': sponge['id'], 'quantity': 2, 'unit': 'x'},
            {'group_label': 'Base', 'sub_recipe_id': jam['id'], 'quantity': 100, 'unit': 'g'},
            line(egg, '3 large', 3, None, item_size='l'),
            line(beans, '2 cans', 2, 'cans'),
            line(lemon, '1', 1),
            line(salt, 'to taste'),
            line(nuts, '20-30', 30, 'g', optional=True),
            {'sub_recipe_id': jam['id'], 'quantity_text': 'as needed'},
        ],
        steps=[
            {
                'text': 'Fill the layers with half the jam.',
                'input_lines': [0, 1],
                'portions': [{'line': 0, 'text': '½'}, {'line': 1, 'text': '½'}],
            },
            {
                'text': 'Top with some of it.',
                'input_lines': [2, 3, 4, 5, 6, 7],
                'input_steps': [0],
                'portions': [{'step': 0, 'text': '1/3'}, {'line': 6, 'text': '10 g'}],
            },
        ],
    )
    party = made.variant(
        'party',
        layers,
        'Party',
        {'op': 'switch_sub_variant', 'line_id': layers['lines'][0]['id'], 'variant_id': oily['id']},
        {'op': 'rescale_line', 'line_id': layers['lines'][2]['id'], 'factor': 2},
        {'op': 'remove_line', 'line_id': layers['lines'][3]['id']},
    )
    flan = made.recipe(
        'flan',
        'Sample flan',
        lines=[
            line(egg, '2 large', 2, None, item_size='l'),
            line(lemon, '1', 1),
            line(beans, '2', 2, 'cans'),
            line(salt, 'a pinch'),
            line(powder, '½', 0.5, 'tsp'),
        ],
    )
    path = f'/api/recipes/{layers["id"]}'
    assert client.put(f'{path}/photo', files=photo()).status_code == 200
    added = client.post(f'{path}/steps/{layers["steps"][0]["id"]}/photos', files=photo(), data={'caption': 'Filled'})
    assert added.status_code == 201, added.text
    made.names[added.json()['steps'][0]['photos'][0]['id']] = 'layers/filled-photo'
    assert client.put('/api/settings/kitchen-region', json={'region': 'eu'}).status_code == 200
    made.recipes = {'jam': jam, 'sponge': sponge, 'layers': layers, 'flan': flan}
    made.variants = {'oily': oily, 'party': party}
    return made


def take_butter_out_of_the_sponge(library):
    """Edit the sponge so that its Oily variant, which replaces the butter, needs review."""
    stored = library.client.get(f'/api/recipes/{library.recipes["sponge"]["id"]}').json()
    lines = [{key: value for key, value in found.items() if key not in READ_ONLY} for found in stored['lines'][:4]]
    left_out = ('id', 'photo_url', 'revision', 'warnings', 'created_at', 'updated_at', 'extra_yields', 'aliases')
    body = {key: value for key, value in stored.items() if key not in left_out}
    response = library.client.put(f'/api/recipes/{stored["id"]}', json=body | {'lines': lines, 'steps': [], 'tags': []})
    assert response.status_code == 200, response.text


WIDTH = 116


def laid_out(value, indent=0, used=0):
    """`value` as JSON text for a reader: what fits on a line stays on it, short fields share one."""
    whole = json.dumps(value, ensure_ascii=False)
    if not isinstance(value, dict | list) or indent + used + len(whole) <= WIDTH:
        return whole
    keyed = isinstance(value, dict)
    items = [(f'{json.dumps(key)}: ', item) for key, item in value.items()] if keyed else [('', item) for item in value]
    rows, row = [], ''
    for index, (key, item) in enumerate(items):
        comma = ',' if index < len(items) - 1 else ''
        text = f'{key}{json.dumps(item, ensure_ascii=False)}{comma}'
        plain = not isinstance(item, dict | list) or not item
        if row and not (plain and indent + 2 + len(row) + len(text) + 1 <= WIDTH):
            rows.append(row)
            row = ''
        if plain:
            row = f'{row} {text}' if row else text
        else:
            rows.append(f'{key}{laid_out(item, indent + 2, len(key))}{comma}')
    if row:
        rows.append(row)
    start, end = '{}' if keyed else '[]'
    pad = ' ' * (indent + 2)
    return '\n'.join([start, *(pad + text for text in rows), ' ' * indent + end])


def check(library, response, name):
    """The reply is the expected file's JSON, its key order and number types included."""
    path = EXPECTED / f'{name}.json'
    found = json.loads(library.readable(response))
    if REWRITE:
        path.write_text(laid_out(found) + '\n', encoding='utf-8', newline='\n')
        pytest.fail(f'rewrote {path.name}, checked nothing: read its diff, then run without REWRITE_SHOWN_PAGES')
    expected = json.loads(path.read_text(encoding='utf-8'))
    assert found == expected
    assert json.dumps(found) == json.dumps(expected)


SCALES = {
    'metric-weight': {},
    'as-entered-by-factor': {'units': 'as_entered', 'factor': 1.5},
    'imperial-to-a-yield': {'units': 'imperial', 'yield_amount': 24},
    'metric-volume-halved': {'units': 'metric_volume', 'factor': 0.5},
}


@pytest.mark.parametrize('scale', SCALES)
def test_a_recipe_view(library, scale):
    response = library.client.get(f'/api/recipes/{library.recipes["layers"]["id"]}/view', params=SCALES[scale])
    check(library, response, f'view-{scale}')


def test_a_recipe_view_scaled_to_a_weight(library):
    # 1 kg of a sponge that weighs 400 g: 2.5 times.
    params = {'yield_amount': 1, 'yield_unit': 'kg'}
    response = library.client.get(f'/api/recipes/{library.recipes["sponge"]["id"]}/view', params=params)
    check(library, response, 'view-to-a-weight')


def test_a_variant_view(library):
    path = f'/api/recipes/{library.recipes["layers"]["id"]}/variants/{library.variants["party"]["id"]}/view'
    check(library, library.client.get(path, params={'factor': 2}), 'view-variant')


def test_a_variant_view_that_needs_review(library):
    take_butter_out_of_the_sponge(library)
    path = f'/api/recipes/{library.recipes["sponge"]["id"]}/variants/{library.variants["oily"]["id"]}/view'
    check(library, library.client.get(path), 'view-needs-review')


@pytest.mark.parametrize('scale', SCALES)
def test_a_shopping_list(library, scale):
    path = f'/api/recipes/{library.recipes["layers"]["id"]}/shopping-list'
    check(library, library.client.get(path, params=SCALES[scale]), f'list-{scale}')


def test_a_variants_shopping_list_that_needs_review(library):
    take_butter_out_of_the_sponge(library)
    path = f'/api/recipes/{library.recipes["layers"]["id"]}/variants/{library.variants["party"]["id"]}/shopping-list'
    check(library, library.client.get(path), 'list-variant-needs-review')


@pytest.mark.parametrize('units', ['metric_weight', 'as_entered'])
def test_a_shopping_list_for_several_recipes(library, units):
    chosen = [
        {'recipe_id': library.recipes['layers']['id'], 'yield_amount': 6},
        {'recipe_id': library.recipes['sponge']['id'], 'variant_id': library.variants['oily']['id'], 'factor': 2},
        {'recipe_id': library.recipes['flan']['id']},
    ]
    response = library.client.post('/api/shopping-list', json={'recipes': chosen, 'units': units})
    check(library, response, f'list-several-{units.replace("_", "-")}')
