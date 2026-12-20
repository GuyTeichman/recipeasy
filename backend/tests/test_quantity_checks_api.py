"""POST /api/quantity-checks (#143): hints on unusual amounts, weighed with the catalogue's own densities.

Expected values are worked by hand from the seeded USDA densities: all-purpose flour 0.528 g/ml, baking
soda 0.933 g/ml; a US cup is 236.588 ml, a tbsp 14.7868 ml, a tsp 4.92892 ml. Recipes are invented.
"""

import pytest
from fastapi.testclient import TestClient

from recipeasy.domain.quantity_checks import BAKING_SODA, RANGES, SALT, YEAST
from recipeasy.main import create_app

ALL_PURPOSE = '6739b077-67da-449a-8c97-5a0254029b13'
RYE = '5dc57c83-4634-488d-a54e-8c8124b04bd3'


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as test_client:
        yield test_client


def nothing(flour_g=None, checked=(), not_checked_reason=None, unweighed=()):
    """A response with no hints."""
    return {
        'flour_g': flour_g,
        'checked': list(checked),
        'not_checked_reason': not_checked_reason,
        'hints': [],
        'unweighed': list(unweighed),
    }


def check(client, lines, region='us'):
    response = client.post('/api/quantity-checks', json={'region': region, 'lines': lines})
    assert response.status_code == 200, response.text
    return response.json()


def test_two_cups_of_flour_and_a_tablespoon_of_soda(client):
    # 2 cups flour: 473.176 ml x 0.528 = 249.84 g. 1 tbsp soda: 13.796 g, 5.52 %; as 1 tsp 4.5987 g, 1.84 %.
    body = check(
        client,
        [
            {'key': 'l1', 'ingredient_id': ALL_PURPOSE, 'quantity': 2, 'unit': 'us_cup', 'item_size': None},
            {'key': 'l2', 'ingredient_id': BAKING_SODA, 'quantity': 1, 'unit': 'tbsp', 'item_size': None},
        ],
    )
    assert body['flour_g'] == pytest.approx(249.84, abs=0.01)
    assert body['checked'] == ['l2']
    assert body['not_checked_reason'] is None
    assert len(body['hints']) == 1
    hint = body['hints'][0]
    assert hint['keys'] == ['l2']
    assert hint['ingredient_id'] == BAKING_SODA
    assert hint['share'] == pytest.approx(0.05522, abs=1e-4)
    assert hint['typical_low'] == 0.009
    assert hint['typical_high'] == 0.018
    assert hint['source'] == RANGES[BAKING_SODA].source
    assert hint['suggestion']['quantity'] == 1
    assert hint['suggestion']['unit'] == 'us_tsp'
    assert hint['suggestion']['share'] == pytest.approx(0.01841, abs=1e-4)


def test_an_edited_density_is_the_one_used(client):
    # The cook sets soda to 0.5 g/ml: 1 tbsp is then 7.393 g, 2.96 % of 249.84 g, under the 3.6 % that is a hint.
    soda = client.get(f'/api/ingredients/{BAKING_SODA}').json()
    del soda['id']
    soda['density_g_per_ml'] = 0.5
    response = client.put(f'/api/ingredients/{BAKING_SODA}', json=soda)
    assert response.status_code == 200, response.text
    body = check(
        client,
        [
            {'key': 'l1', 'ingredient_id': ALL_PURPOSE, 'quantity': 2, 'unit': 'us_cup'},
            {'key': 'l2', 'ingredient_id': BAKING_SODA, 'quantity': 1, 'unit': 'us_tbsp'},
        ],
    )
    assert body['checked'] == ['l2']
    assert body['hints'] == []


def test_flour_in_a_free_text_unit_leaves_the_amounts_unchecked(client):
    body = check(
        client,
        [
            {'key': 'l1', 'ingredient_id': ALL_PURPOSE, 'quantity': 1, 'unit': 'bag'},
            {'key': 'l2', 'ingredient_id': BAKING_SODA, 'quantity': 3, 'unit': 'us_tbsp'},
        ],
    )
    assert body == {
        'flour_g': None,
        'checked': [],
        'not_checked_reason': 'flour_weight_unknown',
        'hints': [],
        'unweighed': [],
    }


def test_no_flour_says_so(client):
    body = check(client, [{'key': 'l2', 'ingredient_id': BAKING_SODA, 'quantity': 1, 'unit': 'us_tsp'}])
    assert body == nothing(flour_g=None, checked=[], not_checked_reason='no_flour', unweighed=[])


def test_lines_with_nothing_to_weigh_are_skipped(client):
    # Flour for dusting (no amount), a line with no ingredient, and an id no ingredient has: all are skipped.
    body = check(
        client,
        [
            {'key': 'l1', 'ingredient_id': ALL_PURPOSE, 'quantity': 250, 'unit': 'g'},
            {'key': 'dust', 'ingredient_id': ALL_PURPOSE, 'quantity': None, 'unit': None},
            {'key': 'free', 'ingredient_id': None, 'quantity': 2, 'unit': 'us_tbsp'},
            {'key': 'gone', 'ingredient_id': 'no-such-ingredient', 'quantity': 2, 'unit': 'us_tbsp'},
            {'key': 'soda', 'ingredient_id': BAKING_SODA, 'quantity': 0.75, 'unit': 'us_tsp'},
        ],
    )
    assert body == nothing(flour_g=250, checked=['soda'], not_checked_reason=None, unweighed=[])


def test_a_retyped_amount_is_read_as_saving_reads_it(client):
    # The cook retyped "1" as "1/3": the form sends the text with no quantity. 1/3 tbsp is 1 tsp, 4.5987 g, 1.84 %.
    lines = [
        {'key': 'l1', 'ingredient_id': ALL_PURPOSE, 'quantity': 250, 'unit': 'g'},
        {'key': 'soda', 'ingredient_id': BAKING_SODA, 'quantity': None, 'quantity_text': '1/3', 'unit': 'us_tbsp'},
    ]
    assert check(client, lines) == {
        'flour_g': 250,
        'checked': ['soda'],
        'not_checked_reason': None,
        'hints': [],
        'unweighed': [],
    }
    # "2-3" reads as its high end, 3 tbsp: 41.388 g, 16.6 %, a hint.
    lines[1]['quantity_text'] = '2-3'
    hint = check(client, lines)['hints'][0]
    assert hint['share'] == pytest.approx(0.16555, abs=1e-4)
    # Text with no number, or one that can't be decided, is not checked.
    for text in ('a pinch', '1,000'):
        lines[1]['quantity_text'] = text
        assert check(client, lines)['checked'] == [], text


def test_a_soda_line_in_an_unknown_unit_is_not_checked(client):
    body = check(
        client,
        [
            {'key': 'l1', 'ingredient_id': ALL_PURPOSE, 'quantity': 250, 'unit': 'g'},
            {'key': 'soda', 'ingredient_id': BAKING_SODA, 'quantity': 1, 'unit': 'box'},
        ],
    )
    assert body == nothing(flour_g=250, checked=[], not_checked_reason=None, unweighed=['soda'])


def test_flour_whose_amount_cannot_be_read_leaves_the_amounts_unchecked(client):
    # Left out, "2 to about 3" cups would leave 50 g of rye as the whole flour and salt at 24 %: a false hint.
    for text in ('2 to about 3', '1,000'):
        body = check(
            client,
            [
                {'key': 'l1', 'ingredient_id': ALL_PURPOSE, 'quantity': None, 'quantity_text': text, 'unit': 'us_cup'},
                {'key': 'l2', 'ingredient_id': RYE, 'quantity': 50, 'unit': 'g'},
                {'key': 'yeast', 'ingredient_id': YEAST, 'quantity': 1, 'unit': 'us_tsp'},
                {'key': 'salt', 'ingredient_id': SALT, 'quantity': 2, 'unit': 'us_tsp'},
            ],
        )
        assert body['not_checked_reason'] == 'flour_weight_unknown', text
        assert body['hints'] == []


def test_a_deleted_ingredient_is_skipped(client):
    assert client.delete(f'/api/ingredients/{BAKING_SODA}').status_code == 204
    body = check(
        client,
        [
            {'key': 'l1', 'ingredient_id': ALL_PURPOSE, 'quantity': 250, 'unit': 'g'},
            {'key': 'soda', 'ingredient_id': BAKING_SODA, 'quantity': 3, 'unit': 'us_tbsp'},
        ],
    )
    assert body == nothing(flour_g=None, checked=[], not_checked_reason=None, unweighed=[])


def test_more_than_500_lines_is_refused(client):
    lines = [{'key': f'l{i}', 'ingredient_id': None, 'quantity': 1, 'unit': 'g'} for i in range(501)]
    response = client.post('/api/quantity-checks', json={'lines': lines})
    assert response.status_code == 422


def test_a_negative_or_infinite_quantity_is_refused(client):
    for quantity in (-1, 'Infinity'):
        response = client.post(
            '/api/quantity-checks',
            json={'lines': [{'key': 'l1', 'ingredient_id': BAKING_SODA, 'quantity': quantity, 'unit': 'g'}]},
        )
        assert response.status_code == 422, quantity


def test_a_hint_never_changes_what_saving_an_import_stores(client):
    """Rule 7: an import saved with an amount the check flags keeps the amount and grams as typed."""
    text = 'Sample soda bread\n\nIngredients\n250 g all-purpose flour\n1 tbsp baking soda\n\nMethod\nMix and bake.\n'
    job = client.post('/api/imports/text', json={'text': text})
    assert job.status_code == 201, job.text
    draft_lines = job.json()['draft']['lines']
    assert [(d['quantity'], d['unit'], d['ingredient_id']) for d in draft_lines] == [
        (250, 'g', ALL_PURPOSE),
        (1, 'us_tbsp', BAKING_SODA),
    ]
    body = check(client, [{'key': str(i), **{k: d[k] for k in ('ingredient_id', 'quantity', 'unit')}}
                          for i, d in enumerate(draft_lines)])  # fmt: skip
    assert len(body['hints']) == 1
    lines = [{k: d[k] for k in ('quantity_text', 'quantity', 'unit', 'ingredient_id')} for d in draft_lines]
    response = client.post(f'/api/imports/{job.json()["id"]}/save', json={'title': 'Sample soda bread', 'lines': lines})
    assert response.status_code == 201, response.text
    soda = response.json()['lines'][1]
    assert (soda['quantity'], soda['unit']) == (1, 'us_tbsp')
    # 1 tbsp is 14.7868 ml: what saving stores, untouched by the check.
    assert (soda['normalised_quantity'], soda['normalised_unit']) == (pytest.approx(14.7868, abs=1e-4), 'ml')
