"""An invented library for the export tests (#49), built through the API as a cook would build it.

Catalogue: a category "Nut pastes" under the seeded "Nuts"; the seeded Butter's density edited to 0.95; a new
"Mystery spice" (alias "spice X", tree_nut yes, gluten no, 2 g each everywhere, 3 g large in the EU); a new
"Hazelnut paste" (tree_nut yes) in "Nut pastes". Settings: kitniyot off, kitchen region EU.

Recipes:
- Pound cake, 1 kg, region US inferred from its cups and °F: 1 cup sugar, 2 cups flour, 1 cup butter, 4 large eggs.
- Buttercream, 500 g, region unknown: 250 g butter, 250 g sugar, a pinch of mystery spice; two steps, the second
  taking ½ the sugar and the first's output, with a step photo. Variant "Hazelnut": the butter replaced by 200 g
  hazelnut paste, and the tag "Picnic" added.
- Layer cake, "1 cake": 2× pound cake, and 250 g of the buttercream's Hazelnut variant; a recipe photo.

An import job waits in review, which the export leaves out.
"""

import io
from typing import Any

from PIL import Image

BUTTER = '0a74503f-86fa-47f7-8a36-a621bb45d106'  # seeded by 0003
SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'  # Granulated sugar, 0.845 g/ml
FLOUR = '6739b077-67da-449a-8c97-5a0254029b13'  # All-purpose flour, 0.528 g/ml
EGG = 'a3a6b963-6907-4629-95a0-320bde2fd067'  # US large 50 g
NUTS = '4ed081f4-7f07-4633-aa9c-5ac10935cd89'  # the seeded category


def png(color: str, size: tuple[int, int] = (24, 16)) -> bytes:
    """A small invented image."""
    buffer = io.BytesIO()
    Image.new('RGB', size, color).save(buffer, 'PNG')
    return buffer.getvalue()


def _ok(response, status: int = 201) -> Any:
    assert response.status_code == status, response.text
    return response.json()


def build_library(client) -> dict[str, Any]:
    """Build the library above through the API; return what the tests refer to, by name."""
    nut_pastes = _ok(client.post('/api/ingredient-categories', json={'name': 'Nut pastes', 'parent_id': NUTS}))
    butter = _ok(client.get(f'/api/ingredients/{BUTTER}'), 200)
    body = {key: value for key, value in butter.items() if key != 'id'} | {'density_g_per_ml': 0.95}
    _ok(client.put(f'/api/ingredients/{BUTTER}', json=body), 200)
    spice = _ok(
        client.post(
            '/api/ingredients',
            json={
                'name': 'Mystery spice',
                'aliases': ['spice X'],
                'flags': {'tree_nut': True, 'gluten': False},
                'item_weights': {'each': {'weight_g': 2}},
                'regional_item_weights': {'eu': {'l': {'weight_g': 3, 'source': 'Weighed at home'}}},
            },
        )
    )
    paste = _ok(
        client.post(
            '/api/ingredients',
            json={'name': 'Hazelnut paste', 'category_id': nut_pastes['id'], 'flags': {'tree_nut': True}},
        )
    )
    _ok(client.put('/api/settings/kitniyot', json={'on': False}), 200)
    _ok(client.put('/api/settings/kitchen-region', json={'region': 'eu'}), 200)

    pound = _ok(
        client.post(
            '/api/recipes',
            json={
                'title': 'Pound cake',
                'yield_quantity': 1,
                'yield_unit': 'kg',
                'region_inferred': True,
                'lines': [
                    {'ingredient_id': SUGAR, 'quantity_text': '1', 'quantity': 1, 'unit': 'cup'},
                    {'ingredient_id': FLOUR, 'quantity_text': '2', 'quantity': 2, 'unit': 'cups'},
                    {'ingredient_id': BUTTER, 'quantity_text': '1', 'quantity': 1, 'unit': 'cup'},
                    {'ingredient_id': EGG, 'quantity_text': '4', 'quantity': 4, 'item_size': 'l'},
                ],
                'steps': [{'text': 'Bake for an hour.', 'temperature': 350, 'temperature_unit': 'F'}],
                'tags': [{'name': 'Cake', 'kind': 'type'}],
            },
        )
    )
    cream = _ok(
        client.post(
            '/api/recipes',
            json={
                'title': 'Buttercream',
                'yield_quantity': 500,
                'yield_unit': 'g',
                'lines': [
                    {'ingredient_id': BUTTER, 'quantity': 250, 'unit': 'g', 'group_label': 'Base'},
                    {'ingredient_id': SUGAR, 'quantity': 250, 'unit': 'g'},
                    {'ingredient_id': spice['id'], 'quantity_text': 'a pinch', 'optional': True, 'prep_note': 'ground'},
                ],
                'steps': [
                    {'text': 'Beat the butter until pale.', 'input_lines': [0], 'duration_s': 300},
                    {
                        'text': 'Beat in half the sugar.',
                        'input_lines': [1],
                        'input_steps': [0],
                        'portions': [{'line': 1, 'text': '½'}],
                    },
                ],
            },
        )
    )
    beat = cream['steps'][0]['id']
    cream = _ok(
        client.post(
            f'/api/recipes/{cream["id"]}/steps/{beat}/photos',
            files={'file': ('pale.png', png('yellow'), 'image/png')},
            data={'caption': 'Pale and fluffy'},
        )
    )
    picnic = _ok(client.post('/api/tags', json={'name': 'Picnic', 'kind': 'occasion'}), 200)
    hazelnut = _ok(
        client.post(
            f'/api/recipes/{cream["id"]}/variants',
            json={
                'name': 'Hazelnut',
                'operations': [
                    {
                        'op': 'replace_line',
                        'line_id': cream['lines'][0]['id'],
                        'line': {'ingredient_id': paste['id'], 'quantity': 200, 'unit': 'g'},
                    },
                    {'op': 'add_tag', 'tag_id': picnic['id']},
                ],
            },
        )
    )
    layer = _ok(
        client.post(
            '/api/recipes',
            json={
                'title': 'Layer cake',
                'yield_label': '1 cake',
                'lines': [
                    {'sub_recipe_id': pound['id'], 'quantity_text': '2', 'quantity': 2, 'unit': 'x'},
                    {
                        'sub_recipe_id': cream['id'],
                        'sub_recipe_variant_id': hazelnut['id'],
                        'quantity_text': '250',
                        'quantity': 250,
                        'unit': 'g',
                    },
                ],
                'steps': [{'text': 'Stack the layers with the buttercream.', 'input_lines': [0, 1]}],
                'tags': [{'name': 'Cake', 'kind': 'type'}],
            },
        )
    )
    layer = _ok(
        client.put(f'/api/recipes/{layer["id"]}/photo', files={'file': ('cake.png', png('brown'), 'image/png')}),
        200,
    )
    job = _ok(client.post('/api/imports/text', json={'text': 'Invented scone recipe: flour, butter, milk.'}))
    return {
        'nut_pastes': nut_pastes,
        'spice': spice,
        'paste': paste,
        'pound': pound,
        'cream': cream,
        'hazelnut': hazelnut,
        'picnic': picnic,
        'layer': layer,
        'job': job,
    }
