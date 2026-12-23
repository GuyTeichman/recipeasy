"""An amount in two units, "1 lb 2 oz", from typing or an import to the recipe page and the shopping list.

It is one amount, their sum in the larger unit: 1 lb 2 oz = 1 2/16 = 1.125 lb = 18 oz x 28.349523125 g = 510.291416 g.
"""

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient
from flows import FLOUR, edit_line, form_line, get, ingredient, ok, post, put, replace_body, review_body, texts

from recipeasy.main import create_app

GRAMS = 510.29141625


def totals(shopping):
    return {item['name']: [total['text'] for total in item['required']['totals']] for item in shopping['items']}


def stew(ingredient_id, **line):
    return {
        'title': 'Invented barley stew',
        'yield_quantity': 1,
        'yield_unit': 'pot',
        'lines': [{'ingredient_id': ingredient_id, 'quantity_text': '1 lb 2 oz', 'unit': 'lb', **line}],
        'steps': [{'text': 'Simmer.', 'input_lines': [0], 'portions': [{'line': 0, 'text': '1/2'}]}],
    }


@pytest.fixture
def beef(client):
    return ingredient(client, 'Test beef')['id']


def test_a_typed_amount_in_two_units_is_summed_shown_scaled_and_shopped_for(client, beef):
    # What the form asks as the cook leaves the unit empty, then sets it.
    reading = get(client, '/api/quantity-text', text='1 lb 2 oz')
    assert (reading['quantity'], reading['text_unit']) == (None, 'lb')
    assert get(client, '/api/quantity-text', text='1 lb 2 oz', unit='lb')['quantity'] == 1.125

    recipe = post(client, '/api/recipes', stew(beef))
    [line] = recipe['lines']
    assert (line['quantity_text'], line['quantity'], line['unit']) == ('1 lb 2 oz', 1.125, 'lb')
    assert (line['normalised_quantity'], line['normalised_unit']) == (pytest.approx(GRAMS), 'g')

    path = f'/api/recipes/{recipe["id"]}'
    assert texts(get(client, f'{path}/view', units='as_entered')) == [('Test beef', '1 lb 2 oz')]
    assert texts(get(client, f'{path}/view', units='imperial')) == [('Test beef', '1 lb 2 oz')]
    assert texts(get(client, f'{path}/view', units='metric_weight')) == [('Test beef', '510 g')]
    # Twice 18 oz is 36 oz: 2 lb 4 oz, 1020.58 g.
    assert texts(get(client, f'{path}/view', units='as_entered', factor=2)) == [('Test beef', '2 lb 4 oz')]
    assert texts(get(client, f'{path}/view', units='metric_weight', factor=2)) == [('Test beef', '1.02 kg')]
    # Half of it: 9 oz.
    [portion] = get(client, f'{path}/view', units='as_entered')['steps'][0]['portions'].values()
    assert portion['amount_text'] == '9 oz'
    for units, total in (('metric_weight', '510 g'), ('as_entered', '1 lb 2 oz'), ('imperial', '1 lb 2 oz')):
        assert totals(get(client, f'{path}/shopping-list', units=units)) == {'Test beef': [total]}

    # Retyped as the sum, and back, the form's save reads the text each time.
    [line_id] = [line['id'] for line in recipe['lines']]
    recipe = put(client, path, edit_line(recipe, line_id, quantity_text='2 lb 8 oz'))
    assert recipe['lines'][0]['quantity'] == 2.5


def test_a_shopping_total_of_two_unit_amounts_reads_as_the_recipe_page_shows_them(client, beef):
    def total(*lines):
        body = stew(beef) | {
            'lines': [{'ingredient_id': beef, 'quantity_text': text, 'unit': unit} for text, unit in lines],
            'steps': [],
        }
        recipe = post(client, '/api/recipes', body)
        return totals(get(client, f'/api/recipes/{recipe["id"]}/shopping-list', units='as_entered'))['Test beef']

    assert total(('10 lb 1 oz', 'lb')) == ['10 lb 1 oz']
    assert total(('0 lb 2 oz', 'lb')) == ['0 lb 2 oz']
    assert total(('0.125', 'lb')) == ['2 oz']
    assert total(('1/2 cup 2 tbsp', 'us_cup')) == ['1/2 cup 2 tbsp']
    assert total(('1 lb 2 oz', 'lb'), ('1 lb 2 oz', 'lb')) == ['2 lb 4 oz']
    assert total(('2', 'lb'), ('1 lb 3 oz', 'lb')) == ['3 lb 3 oz']


@pytest.mark.parametrize('text', ['1 lb 2 cups', '1 lb 2 oz 3 g', '1 lb 2-3 oz', '1 lb plus 2 oz'])
def test_two_amounts_that_are_no_sum_are_refused_on_the_amount(client, beef, text):
    detail = post(client, '/api/recipes', stew(beef, quantity_text=text), status=422)['detail']
    assert [error['loc'] for error in detail] == [['body', 'lines', 0, 'quantity_text']]
    assert 'holds more than one amount' in detail[0]['msg']
    assert get(client, '/api/recipes') == []


def test_an_imported_amount_in_two_units_is_saved_as_read(client):
    text = 'Invented flatbread\nIngredients\n1 lb 2 oz flour\n2 lb 4 oz (1 kg) flour\nMethod\nKnead, rest and bake it.'
    job = post(client, '/api/imports/text', {'text': text})
    read = [(line['quantity_text'], line['quantity'], line['unit']) for line in job['draft']['lines']]
    # 2.25 lb is 1020.6 g, so the bracket's 1 kg agrees, and the metric amount is the line's.
    assert read == [('1 lb 2 oz', 1.125, 'lb'), ('2 lb 4 oz (1 kg)', 1, 'kg')]

    # The first left as read; the second retyped in the review.
    first, second = job['draft']['lines']
    second = second | {'unit': 'lb', 'amount_in_brackets': False}
    lines = [form_line(first, ingredient_id=FLOUR), form_line(second, ingredient_id=FLOUR, quantity_text='2 lb 4 oz')]
    saved = post(client, f'/api/imports/{job["id"]}/save', review_body(job['draft'], lines))
    assert [(line['quantity_text'], line['quantity']) for line in saved['lines']] == [
        ('1 lb 2 oz', 1.125),
        ('2 lb 4 oz', 2.25),
    ]
    path = f'/api/recipes/{saved["id"]}'
    assert [text for _, text in texts(get(client, f'{path}/view', units='as_entered'))] == ['1 lb 2 oz', '2 lb 4 oz']
    # 1.125 + 2.25 = 3.375 lb = 1530.87 g
    assert totals(get(client, f'{path}/shopping-list', units='metric_weight')) == {'All-purpose flour': ['1.53 kg']}


@pytest.fixture
def older(client, beef, tmp_path):
    """A library as an older Recipeasy left it, brought in through its export: "1 lb 2 oz" stored as 1 lb.

    The recipe has a variant that adds a line stored the same way.
    """
    recipe = post(client, '/api/recipes', stew(beef))
    line_id = '0b7e3d1c-5a52-4c55-9f4e-2a7f0e8c6d11'
    added = {'id': line_id, 'ingredient_id': beef, 'quantity_text': '1 lb 2 oz', 'unit': 'lb'}
    operation = {'op': 'add_line', 'after_line_id': None, 'line': added}
    variant = post(client, f'/api/recipes/{recipe["id"]}/variants', {'name': 'Double', 'operations': [operation]})
    exported = client.get('/api/export')
    assert exported.status_code == 200
    changed = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(exported.content)) as old, zipfile.ZipFile(changed, 'w') as new:
        for name in old.namelist():
            data = old.read(name)
            if name == 'recipeasy.json':
                document = json.loads(data)
                document['recipes'][0]['lines'][0]['quantity'] = 1
                document['variants'][0]['operations'][0]['line']['quantity'] = 1
                data = json.dumps(document).encode()
            new.writestr(name, data)
    with TestClient(create_app(data_dir=tmp_path / 'older')) as other:
        ok(other.post('/api/export/import', files={'file': ('export.zip', changed.getvalue(), 'application/zip')}), 201)
        yield other, f'/api/recipes/{recipe["id"]}', variant['id']


def test_an_amount_stored_before_it_was_summed_still_loads_and_saves_untouched(older):
    client, path, variant_id = older
    recipe = get(client, path)
    assert (recipe['lines'][0]['quantity_text'], recipe['lines'][0]['quantity']) == ('1 lb 2 oz', 1)
    # The page shows what is stored, which the text does not say.
    assert texts(get(client, f'{path}/view', units='as_entered')) == [('Test beef', '1 lb')]
    # A new title, the line as it was.
    recipe = put(client, path, replace_body(recipe, title='Invented barley stew, thick'))
    assert (recipe['title'], recipe['lines'][0]['quantity']) == ('Invented barley stew, thick', 1)

    variant = get(client, f'{path}/variants/{variant_id}')
    assert variant['operations'][0]['line']['quantity'] == 1
    body = {'name': 'Twice as much', 'operations': variant['operations']}
    renamed = put(client, f'{path}/variants/{variant_id}', body)
    assert (renamed['name'], renamed['operations']) == ('Twice as much', variant['operations'])

    # The variant's own line, edited in anything but its amount: sent as the form sends it, with the number it knows.
    [added] = renamed['operations']
    noted = added | {'line': added['line'] | {'prep_note': 'in cubes'}}
    renamed = put(client, f'{path}/variants/{variant_id}', body | {'operations': [noted]})
    assert (renamed['operations'][0]['line']['prep_note'], renamed['operations'][0]['line']['quantity']) == (
        'in cubes',
        1,
    )

    # A new variant that changes only the old line's note, or what it uses: its amount is the base's, as stored.
    line = recipe['lines'][0]
    other = ingredient(client, 'Test lamb')['id']
    for name, change in (('Noted', {'prep_note': 'diced'}), ('Lamb', {'ingredient_id': other})):
        kept = {'quantity_text': '1 lb 2 oz', 'quantity': 1, 'unit': 'lb', 'ingredient_id': line['ingredient_id']}
        operation = {'op': 'replace_line', 'line_id': line['id'], 'line': kept | change}
        new = post(client, f'{path}/variants', {'name': name, 'operations': [operation]})
        assert new['operations'][0]['line']['quantity'] == 1
        # And that stored replacement, edited again, or its amount typed again: the text alone.
        again = operation | {'line': operation['line'] | {'prep_note': 'very finely diced'}}
        saved = put(client, f'{path}/variants/{new["id"]}', {'name': name, 'operations': [again]})
        assert (
            saved['operations'][0]['line'] | {'quantity': 1, 'prep_note': 'very finely diced'}
            == (saved['operations'][0]['line'])
        )
        del again['line']['quantity']
        saved = put(client, f'{path}/variants/{new["id"]}', {'name': name, 'operations': [again]})
        assert saved['operations'][0]['line']['quantity'] == 1.125

    # An amount that is no stored one must still agree with its text.
    wrong = {'op': 'replace_line', 'line_id': line['id'], 'line': kept | {'quantity': 2}}
    body = {'name': 'Wrong', 'operations': [wrong]}
    assert post(client, f'{path}/variants', body, status=422)['detail'][0]['loc'][-1] == 'quantity_text'

    # Typed again on the recipe's page, the form sends the text alone (`toRequest`, LinesSection), read as the sum.
    recipe = put(client, path, edit_line(recipe, line['id'], quantity_text='1 lb 2 oz'))
    assert recipe['lines'][0]['quantity'] == 1.125
    body = edit_line(recipe, line['id'], quantity=1)
    detail = put(client, path, body, status=422)['detail']
    assert detail[0]['loc'] == ['body', 'lines', 0, 'quantity_text']


def test_an_import_drafted_before_the_sum_is_saved_once_its_amount_is_read_again(client, beef):
    """A draft an older Recipeasy read and stored: "1 lb 14.5 oz" as 1 lb. 14.5 / 16 = 0.90625."""
    job = post(client, '/api/imports/text', {'text': 'Stew\nIngredients\n2 lb beef\nMethod\nSimmer it for a while.'})
    draft = job['draft']
    draft['lines'][0] |= {'quantity_text': '1 lb 14.5 oz', 'quantity': 1, 'unit': 'lb'}
    job = put(client, f'/api/imports/{job["id"]}/draft', draft)
    [line] = job['draft']['lines']
    assert (line['quantity_text'], line['quantity']) == ('1 lb 14.5 oz', 1)  # kept as it was read

    # As the form sends it untouched: refused on the amount rather than saved short.
    known = review_body(job['draft'], [form_line(line, ingredient_id=beef)])
    detail = post(client, f'/api/imports/{job["id"]}/save', known, status=422)['detail']
    assert detail[0]['loc'] == ['body', 'lines', 0, 'quantity_text']
    # The note's button, or typing, leaves the number out.
    [sent] = known['lines']
    retyped = known | {'lines': [{key: value for key, value in sent.items() if key != 'quantity'}]}
    saved = post(client, f'/api/imports/{job["id"]}/save', retyped)
    assert saved['lines'][0]['quantity'] == 1.90625
