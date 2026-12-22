"""GET /api/units: the unit table for the web app's unit picker, so it never hard-codes the list."""

import pytest
from fastapi.testclient import TestClient

from recipeasy.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def units_by_name(client):
    response = client.get('/api/units')
    assert response.status_code == 200, response.text
    return {unit['name']: unit for unit in response.json()}


def test_lists_every_unit_of_the_table_in_table_order(client):
    response = client.get('/api/units')

    names = [unit['name'] for unit in response.json()]
    assert names == [
        'g',
        'kg',
        'lb',
        'oz',
        'mg',
        'ml',
        'l',
        'dl',
        'cl',
        'us_tsp',
        'us_tbsp',
        'us_fl_oz',
        'us_cup',
        'us_pint',
        'us_quart',
        'us_gallon',
        'uk_fl_oz',
        'uk_cup',
        'uk_pint',
        'uk_quart',
        'uk_gallon',
        'il_tsp',
        'il_tbsp',
        'il_cup',
        'piece',
        'clove',
        'egg',
        'stick',
    ]


def test_us_and_uk_cups_pints_and_fluid_ounces_are_distinct_and_labelled(client):
    units = units_by_name(client)

    assert units['us_cup'] | {'aliases': None} == {
        'name': 'us_cup',
        'label': 'cup (US)',
        'system': 'us',
        'dimension': 'volume',
        'aliases': None,
    }
    assert (units['uk_cup']['label'], units['uk_cup']['system']) == ('cup (UK)', 'uk')
    assert (units['us_pint']['label'], units['uk_pint']['label']) == ('pint (US)', 'pint (UK)')
    assert (units['us_fl_oz']['label'], units['uk_fl_oz']['label']) == ('fl oz (US)', 'fl oz (UK)')
    assert (units['us_tsp']['label'], units['us_tbsp']['label']) == ('tsp (US)', 'tbsp (US)')


def test_unqualified_aliases_belong_to_the_us_units(client):
    units = units_by_name(client)

    # An unqualified "cup", "pint" or "fl oz" means the US unit; the UK one must be named as such.
    assert 'cup' in units['us_cup']['aliases']
    assert 'pint' in units['us_pint']['aliases']
    assert 'fl oz' in units['us_fl_oz']['aliases']
    assert 'cup' not in units['uk_cup']['aliases']
    assert 'uk cup' in units['uk_cup']['aliases']


def test_metric_and_counted_units_carry_their_plain_name_and_dimension(client):
    units = units_by_name(client)

    assert (units['g']['label'], units['g']['system'], units['g']['dimension']) == ('g', 'metric', 'mass')
    assert (units['l']['label'], units['l']['system'], units['l']['dimension']) == ('l', 'metric', 'volume')
    # A pound and an ounce weigh the same in the US and the UK: no system to tell apart.
    assert (units['lb']['label'], units['lb']['system']) == ('lb', None)
    assert (units['egg']['label'], units['egg']['system'], units['egg']['dimension']) == ('egg', None, 'count')


def test_the_israeli_cup_and_spoons_are_named_by_their_hebrew_words_only(client):
    units = units_by_name(client)

    assert units['il_cup'] == {
        'name': 'il_cup',
        'label': 'cup (IL)',
        'system': 'il',
        'dimension': 'volume',
        'aliases': ['כוס', 'כוסות'],
    }
    assert (units['il_tbsp']['label'], units['il_tsp']['label']) == ('tbsp (15 ml)', 'tsp (5 ml)')
    assert 'cup' not in units['il_cup']['aliases']
