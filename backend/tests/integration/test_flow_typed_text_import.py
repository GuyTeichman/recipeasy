"""Typed text → import → review: every ingredient line the cook typed is in the draft, read or not.

The review shows the draft beside the original; a line the reader cannot split into parts must still be there, for the
cook to fix or remove, never missing without a word. Every recipe here is invented.
"""

import pytest
from flows import FLOUR, form_line, get, post, put, review_body

INGREDIENTS = [
    '200 g pearl barley',
    '1 cup plus 2 tbsp olive oil',  # two amounts added: unparsed
    '1 lb 2 oz tomatoes',  # one amount in two units
    'salt',  # two lines in a row with no amount
    'black pepper',
    '2 eggs',
    'a pinch of sugar',
    '2 or 3 radishes',  # a range the reader cannot read
    'salt, to taste',
    'juice of half a lemon',  # the last line, with no amount
]
STEPS = ['Boil the barley until it is tender.', 'Stir in everything else and serve it cold.']


@pytest.mark.parametrize(
    'text',
    [
        '\n'.join(['Lemon barley salad', 'Serves 6', '', 'Ingredients', *INGREDIENTS, '', 'Method', *STEPS]),
        # No heading for the method: a blank line ends the ingredients.
        '\n'.join(['Lemon barley salad', '', 'Ingredients', *INGREDIENTS, '', *STEPS]),
        # Not even a blank line: the first sentence ends them.
        '\n'.join(['Lemon barley salad', 'Ingredients:', *INGREDIENTS, *STEPS]),
        # Windows line endings, as a paste may have.
        '\r\n'.join(['Lemon barley salad', '', 'Ingredients', '', *INGREDIENTS, '', 'Method', '', *STEPS]),
    ],
    ids=['headed', 'blank line', 'unbroken', 'crlf'],
)
def test_every_typed_ingredient_line_reaches_the_review(client, text):
    job = post(client, '/api/imports/text', {'text': text})
    draft = get(client, f'/api/imports/{job["id"]}')['draft']
    assert [line['text'] for line in draft['lines']] == INGREDIENTS
    unread = [line['text'] for line in draft['lines'] if line['status'] == 'unparsed']
    assert unread == ['1 cup plus 2 tbsp olive oil', '2 or 3 radishes']
    tomatoes = draft['lines'][2]
    assert (tomatoes['quantity_text'], tomatoes['quantity'], tomatoes['unit']) == ('1 lb 2 oz', 1.125, 'lb')
    lemon = draft['lines'][-1]
    # Read as a name with no amount, and marked so: nothing is claimed about how much.
    assert (lemon['name'], lemon['quantity_text'], lemon['quantity']) == ('juice of half a lemon', None, None)
    assert lemon['confidence']['quantity'] == 'medium'
    assert draft['title'] == 'Lemon barley salad'
    assert [step['text'] for step in draft['steps']] == STEPS


def test_a_typed_list_with_no_heading_at_all_loses_no_line(client):
    lines = ['juice of half a lemon', '2 eggs', '200 g flour', '100 g sugar', '1 tsp salt', 'vanilla']
    text = '\n'.join(['Lemon biscuits', '', *lines, '', *STEPS])
    draft = post(client, '/api/imports/text', {'text': text})['draft']
    assert [line['text'] for line in draft['lines']] == lines
    assert draft['title'] == 'Lemon biscuits'
    assert [step['text'] for step in draft['steps']] == STEPS


def test_typed_lines_the_draft_leaves_out_are_named_in_the_review(client):
    text = 'Lemon soup\nServes 6\nIngredients\n1 l stock\n2 onions\n\nMix it\nMethod: see below'
    job = post(client, '/api/imports/text', {'text': text})
    review = get(client, f'/api/imports/{job["id"]}')
    assert [line['text'] for line in review['draft']['lines']] == ['1 l stock', '2 onions']
    # Shown above the form, as any note beside a draft is.
    assert review['draft_problem'] == (
        '3 lines of the text were not used: “Serves 6”; “Mix it”; “Method: see below”. '
        'Add what is missing from the original'
    )
    # Saving progress keeps it: the lines are still missing.
    put(client, f'/api/imports/{job["id"]}/draft', review['draft'] | {'title': 'Lemon soup, thick'})
    back = get(client, f'/api/imports/{job["id"]}')
    assert (back['draft']['title'], back['draft_problem']) == ('Lemon soup, thick', review['draft_problem'])


def test_a_draft_that_used_every_line_has_nothing_to_say(client):
    text = 'Lemon soup\nIngredients\n1 l stock\nsalt\nMethod\nBoil it all for an hour.'
    assert post(client, '/api/imports/text', {'text': text})['draft_problem'] is None


def test_the_count_of_sized_items_can_be_edited_in_review_and_saved(client):
    # "2 (6 oz)" is two items of 6 oz each, so the line has no unit; the cook makes it three.
    text = 'Baked rolls\nIngredients\n2 (6 oz) dough balls\nMethod\nBake them until they are golden.'
    job = post(client, '/api/imports/text', {'text': text})
    (rolls,) = job['draft']['lines']
    assert (rolls['quantity_text'], rolls['quantity'], rolls['unit']) == ('2 (6 oz)', 2, None)
    body = review_body(job['draft'], [form_line(rolls, ingredient_id=FLOUR, quantity_text='3 (6 oz)')])
    assert 'quantity' not in body['lines'][0]  # edited: only the text is sent
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)
    (line,) = get(client, f'/api/recipes/{recipe["id"]}')['lines']
    assert (line['quantity_text'], line['quantity'], line['unit']) == ('3 (6 oz)', 3, None)
