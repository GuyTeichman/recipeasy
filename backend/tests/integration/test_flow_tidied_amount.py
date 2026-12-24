"""An amount typed with its unit is tidied by the form to the number alone: "175 g" in g becomes "175".

The form (web/src/recipe-form/amountText.ts, `tidyAmount`) does so only where nothing changes by it. The table
`fixtures/amounts/tidied.json` holds both sides to that: here each amount under "same" is saved both ways and must be
stored, shown and exported alike; one under "differs" is written otherwise in an export, so the form leaves it.
"""

import io
import json
import zipfile
from pathlib import Path

import pytest
from flows import get, ingredient, post

TABLE = json.loads((Path(__file__).parent.parent / 'fixtures' / 'amounts' / 'tidied.json').read_text(encoding='utf-8'))
UNITS = ('as_entered', 'metric_weight', 'metric_volume', 'imperial')


def ids(cases):
    return [case['text'] for case in cases]


@pytest.fixture
def saved(client):
    """Saves a recipe of one line and gives all that is stored of its amount, shown and exported."""
    food = ingredient(client, 'Test clove', density_g_per_ml=0.8)['id']

    def save(quantity_text, unit, **line):
        body = {'ingredient_id': food, 'quantity_text': quantity_text, 'unit': unit, **line}
        recipe = post(client, '/api/recipes', {'title': 'Invented bake', 'lines': [body]})
        path = f'/api/recipes/{recipe["id"]}'
        views = [get(client, f'{path}/view', units=units, factor=factor) for units in UNITS for factor in (1, 1.5)]
        lists = [get(client, f'{path}/shopping-list', units=units) for units in UNITS]
        with zipfile.ZipFile(io.BytesIO(client.get('/api/export').content)) as archive:
            [name] = [name for name in archive.namelist() if name.endswith('.md') and 'bake' in name]
            markdown = archive.read(name).decode()
        assert client.delete(path).status_code == 204
        stored = recipe['lines'][0]
        number = [stored[field] for field in ('quantity', 'unit', 'item_size', 'normalised_quantity')]
        shown = [
            (view['lines'][0]['text'], view['lines'][0]['weight_text'], view['region_suggestion']) for view in views
        ]
        totals = [[total['text'] for total in found['items'][0]['required']['totals']] for found in lists]
        return (number, recipe['region'], shown, totals), next(
            line for line in markdown.splitlines() if line.startswith('- ') and 'clove' in line
        )

    return save


@pytest.mark.parametrize('case', TABLE['same'], ids=ids(TABLE['same']))
def test_a_tidied_amount_is_stored_shown_and_exported_as_before(saved, case):
    assert saved(case['number'], case['unit']) == saved(case['text'], case['unit'])


@pytest.mark.parametrize('case', TABLE['differs'], ids=ids(TABLE['differs']))
def test_an_amount_left_as_typed_is_written_otherwise_in_an_export(saved, case):
    (typed, line), (tidied, other) = saved(case['text'], case['unit']), saved(case['number'], case['unit'])
    assert typed[0] == tidied[0]
    assert line != other


def test_a_size_word_is_left_as_typed_for_an_export_says_it_otherwise(saved):
    (_, line), (_, other) = saved('3 medium', None, item_size='m'), saved('3', None, item_size='m')
    assert (line, other) == ('- 3 medium medium test cloves', '- 3 medium test cloves')
