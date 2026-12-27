"""POST /api/ingredient-lines/read (#426): pasted lines read and matched as an import reads them, nothing stored.

Invented lines; the ingredients they match are made by the tests, with names no seeded ingredient has.
"""

from helpers import post

from recipeasy.domain.pasted_lines import MAX_PASTED_CHARS


def read(client, text):
    response = client.post('/api/ingredient-lines/read', json={'text': text})
    assert response.status_code == 200, response.text
    return response.json()['lines']


def test_lines_are_read_matched_and_named_by_the_catalogue(client):
    sugar = post(client, '/api/ingredients', {'name': 'Test moon sugar', 'aliases': ['Test lunar sugar']})['id']
    recipes_before = client.get('/api/recipes').json()

    lines = read(client, '120 g test lunar sugar, sifted\n\n1 tsp test glimmer extract\n')

    assert [(line['line']['text'], line['line']['ingredient_id'], line['ingredient_name']) for line in lines] == [
        ('120 g test lunar sugar, sifted', sugar, 'Test moon sugar'),
        ('1 tsp test glimmer extract', None, None),
    ]
    first, second = (line['line'] for line in lines)
    assert (first['quantity_text'], first['quantity'], first['unit'], first['prep_note']) == (
        '120 g',
        120,
        'g',
        'sifted',
    )
    assert (second['quantity_text'], second['quantity'], second['unit']) == ('1 tsp', 1, 'us_tsp')
    assert second['new_ingredient_name'] == 'Test glimmer extract'
    # Reading stores nothing: no ingredient for the unmatched line, no recipe.
    assert [i['name'] for i in client.get('/api/ingredients').json() if 'glimmer' in i['name'].casefold()] == []
    assert client.get('/api/recipes').json() == recipes_before


def test_a_bracketed_amount_is_served_as_an_import_serves_it(client):
    # "1/2 tsp (3g)": the import keeps the bracket's 3 g, and says so, so the form shows 3 g in its place.
    (line,) = read(client, '1/2 tsp (3g) test glimmer salt')

    assert (line['line']['quantity'], line['line']['unit'], line['line']['amount_in_brackets']) == (3, 'g', True)


def test_blank_text_reads_no_lines(client):
    assert read(client, '  \n ') == []


def test_too_much_text_is_refused(client):
    response = client.post('/api/ingredient-lines/read', json={'text': 'x' * (MAX_PASTED_CHARS + 1)})

    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'text']


def test_too_many_lines_are_refused_on_the_text(client):
    response = client.post('/api/ingredient-lines/read', json={'text': '2 eggs\n' * 101})

    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'text']
    assert response.json()['detail'][0]['msg'] == 'At most 100 lines can be read at once.'


def test_a_bulleted_list_with_a_heading_reads_its_group(client):
    sugar = post(client, '/api/ingredients', {'name': 'Test moon sugar'})['id']

    lines = read(client, 'For the test icing:\n• 120 g test moon sugar')

    assert [(line['heading'], line['line']['text'], line['line']['group_label']) for line in lines] == [
        ('For the test icing', 'For the test icing:', None),
        (None, '120 g test moon sugar', 'For the test icing'),
    ]
    assert lines[0]['ingredient_name'] is None
    assert (lines[1]['line']['ingredient_id'], lines[1]['ingredient_name']) == (sugar, 'Test moon sugar')
