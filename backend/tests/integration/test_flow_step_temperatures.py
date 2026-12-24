"""Save a recipe with °F in its steps → read it in each units setting → edit it and see what was written (#455).

The temperatures a cook reads follow the units chosen, in the step's text and beside it; everything that holds or
compares the recipe keeps them as written. By hand: 350 °F = 176.7 → 175 °C, 325 °F = 162.8 → 165 °C, 240 °F =
115.6 → 116 °C (sugar, to the degree), 180 °C = 356 → 355 °F, 160 °C = 320 °F.
"""

import io
import zipfile

import pytest
from flows import get, ingredient, post, put, replace_body

BAKE = 'Bake at 350°F, then at 325 to 350°F until set.'
BAKE_C = 'Bake at 175°C, then at 165 to 175°C until set.'
SYRUP = 'Boil the syrup to 240°F.'


@pytest.fixture
def library(client):
    """An invented syrup in °F, a tart in °F that uses it, and the tart's "Low oven" variant, with a step in °C."""
    sugar = ingredient(client, 'Test sugar')['id']
    syrup = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented syrup',
            'yield_quantity': 200,
            'yield_unit': 'g',
            'lines': [{'ingredient_id': sugar, 'quantity_text': '200 g', 'unit': 'g'}],
            'steps': [{'text': SYRUP, 'temperature': 240, 'temperature_unit': 'F'}],
        },
    )
    tart = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented tart',
            'yield_quantity': 1,
            'yield_unit': 'tart',
            'lines': [{'sub_recipe_id': syrup['id'], 'quantity': 0.5, 'unit': 'x'}],
            'steps': [
                {'text': BAKE, 'temperature': 350, 'temperature_unit': 'F'},
                {'text': 'Or bake at 350°F (180°C).', 'temperature': 350, 'temperature_unit': 'F'},
                {'text': 'Cool it by 10 °F, 2 c at a time.'},
            ],
        },
    )
    variant = post(
        client,
        f'/api/recipes/{tart["id"]}/variants',
        {
            'name': 'Low oven',
            'operations': [
                {
                    'op': 'replace_step',
                    'step_id': tart['steps'][0]['id'],
                    'step': {'text': 'Bake at 160 °C.', 'temperature': 160, 'temperature_unit': 'C'},
                }
            ],
        },
    )
    return {'syrup': syrup, 'tart': tart, 'variant': variant}


def shown(view):
    """Each step as the page shows it: its text, and the temperature beside it."""
    return [(step['text'], step['temperature'], step['temperature_unit']) for step in view['steps']]


def test_steps_are_read_in_the_chosen_units_and_kept_as_written(client, library):
    tart, variant = library['tart'], library['variant']
    path = f'/api/recipes/{tart["id"]}'
    difference = ('Cool it by 10 °F, 2 c at a time.', None, None)

    # Both Metric modes, and the default, which is Metric. The second step gives its own °C, which the field repeats.
    celsius = [(BAKE_C, 175, 'C'), ('Or bake at 350°F (180°C).', 180, 'C'), difference]
    for units in ({}, {'units': 'metric_weight'}, {'units': 'metric_volume'}):
        view = get(client, f'{path}/view', **units)
        assert shown(view) == celsius
        assert shown(view['lines'][0]['sub_recipe']) == [('Boil the syrup to 116°C.', 116, 'C')]

    # Imperial shows °F, which this recipe is written in; As entered changes nothing.
    fahrenheit = [(BAKE, 350, 'F'), ('Or bake at 350°F (180°C).', 350, 'F'), difference]
    for units in ('imperial', 'as_entered'):
        view = get(client, f'{path}/view', units=units)
        assert shown(view) == fahrenheit
        assert shown(view['lines'][0]['sub_recipe']) == [(SYRUP, 240, 'F')]

    # The variant's own step is in °C: °F in imperial, and as written otherwise.
    varied = f'{path}/variants/{variant["id"]}'
    assert shown(get(client, f'{varied}/view', units='imperial'))[0] == ('Bake at 320 °F.', 320, 'F')
    assert shown(get(client, f'{varied}/view', units='as_entered'))[0] == ('Bake at 160 °C.', 160, 'C')
    assert shown(get(client, f'{varied}/view')) == [('Bake at 160 °C.', 160, 'C'), *celsius[1:]]

    # What the edit form, the variant editor and its patch hold.
    stored = get(client, path)
    assert shown(stored) == fahrenheit
    # The region is still read from the °F written, whatever a cook reads.
    assert get(client, f'{path}/view')['region_suggestion'] == {
        'region': 'us',
        'clues': [{'region': 'us', 'text': '°F', 'weak': False}],
    }
    assert shown(get(client, f'{varied}/resolved')) == [('Bake at 160 °C.', 160, 'C'), *fahrenheit[1:]]
    assert get(client, varied)['operations'] == variant['operations']

    # Saved again unchanged but for one step, the rest is still as written.
    body = replace_body(stored)
    body['steps'][2]['text'] = 'Cool it, then chill at 40°F.'
    assert shown(put(client, path, body))[:2] == fahrenheit[:2]
    # 40 °F = 4.4 -> 4 °C
    assert shown(get(client, f'{path}/view'))[2] == ('Cool it, then chill at 4°C.', None, None)

    # The export keeps what was written.
    exported = client.get('/api/export')
    assert exported.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        files = {name: archive.read(name).decode() for name in archive.namelist() if name.endswith(('.json', '.md'))}
    assert any(BAKE in content for content in files.values())
    assert not any('175°C' in content for content in files.values())
