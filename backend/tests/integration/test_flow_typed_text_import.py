"""Typed text → import → review: every ingredient line the cook typed is in the draft, read or not.

The review shows the draft beside the original; a line the reader cannot split into parts must still be there, for the
cook to fix or remove, never missing without a word. Every recipe here is invented.
"""

import pytest
from flows import get, post

INGREDIENTS = [
    '200 g pearl barley',
    '1 cup plus 2 tbsp olive oil',  # two amounts added: unparsed
    '1 lb 2 oz tomatoes',  # likewise, with no word between them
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
    assert unread == ['1 cup plus 2 tbsp olive oil', '1 lb 2 oz tomatoes', '2 or 3 radishes']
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
