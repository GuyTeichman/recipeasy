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


def test_amounts_in_brackets_and_bare_hebrew_units_are_saved_as_read(client):
    # #438, one line of each kind. A US cup is 237 ml and an Israeli one 240, so neither is the 200 ml beside it.
    lines = [
        'שמנת מתוקה (200 מ"ל)',  # the line's only amount
        'sour cream (200 ml)',
        '200 מל חלב',  # no gershayim
        'כוס יוגורט (200 מ"ל)',  # a cup the bracket contradicts
        '1 can soft cheese (200 ml), drained',  # what one can holds
        '3 ⅓ cups flour (14.6 oz / 423g)',  # one amount in two units
    ]
    text = '\n'.join(['Invented cream tart', 'Ingredients', *lines, 'Method', 'Mix it all and bake it for an hour.'])
    job = post(client, '/api/imports/text', {'text': text})
    draft = get(client, f'/api/imports/{job["id"]}')['draft']
    assert [line['text'] for line in draft['lines']] == lines
    read = [(li['name'], li['quantity_text'], li['quantity'], li['unit'], li['prep_note']) for li in draft['lines']]
    assert read == [
        ('שמנת מתוקה', '200 מ"ל', 200, 'ml', None),
        ('sour cream', '200 ml', 200, 'ml', None),
        ('חלב', '200 מל', 200, 'ml', None),
        ('יוגורט', 'כוס (200 מ"ל)', 200, 'ml', None),
        ('soft cheese', '1 can (200 ml)', 200, 'ml', 'drained'),
        ('flour', '3 ⅓ cups (423g)', 423, 'g', None),
    ]
    # What was assumed is served, for the review to mark; what the line plainly says is not.
    both = ['quantity', 'unit']
    assert [line['assumed'] for line in draft['lines']] == [both, both, [], both, both, []]

    body = review_body(draft, [form_line(line, ingredient_id=FLOUR) for line in draft['lines']])
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)
    saved = get(client, f'/api/recipes/{recipe["id"]}')['lines']
    # Beside its cup or can the form shows the number alone, the unit being in its menu.
    assert [(line['quantity_text'], line['quantity'], line['unit'], line['prep_note']) for line in saved] == [
        ('200 מ"ל', 200, 'ml', None),
        ('200 ml', 200, 'ml', None),
        ('200 מל', 200, 'ml', None),
        ('200', 200, 'ml', None),
        ('200', 200, 'ml', 'drained'),
        ('423', 423, 'g', None),
    ]

    # Typed again as the draft's text has it, cup and all, the server reads the same amounts.
    retyped = [form_line(line, ingredient_id=FLOUR) for line in draft['lines']]
    for sent, line in zip(retyped, draft['lines'], strict=True):
        sent.pop('quantity', None)
        sent['quantity_text'] = line['quantity_text']
    saved = post(client, '/api/recipes', body | {'title': 'Invented cream tart, again', 'lines': retyped})['lines']
    assert [(line['quantity_text'], line['quantity'], line['unit']) for line in saved] == [
        ('200 מ"ל', 200, 'ml'),
        ('200 ml', 200, 'ml'),
        ('200 מל', 200, 'ml'),
        ('כוס (200 מ"ל)', 200, 'ml'),
        ('1 can (200 ml)', 200, 'ml'),
        ('3 ⅓ cups (423g)', 423, 'g'),
    ]


@pytest.mark.parametrize(
    ('ingredients', 'steps'),
    [
        (
            ['200 g flour', 'thick sour cream (200 ml)', '2 eggs'],
            ['Dust with flour (20 g)', 'Brush with milk (30 ml)', 'Bake for an hour until golden'],
        ),
        (
            ['200 גרם קמח', 'שמנת חמוצה (200 מ"ל)', '2 ביצים'],
            ['מוסיפים חמאה מומסת (50 גרם)', 'יוצקים שמנת מתוקה (200 מ"ל)', 'אופים את העוגה כחצי שעה.'],
        ),
        # A list of nothing but bracketed amounts.
        (['cream (200 ml)', 'flour (300 g)'], ['Mix it all and bake it for an hour.']),
    ],
    ids=['english', 'hebrew', 'only brackets'],
)
def test_a_bracketed_amount_in_a_step_leaves_it_a_step(client, ingredients, steps):
    # No heading for the method: only the text tells where the list ends.
    text = '\n'.join(['Invented tart', 'Ingredients', *ingredients, '', *steps])
    job = post(client, '/api/imports/text', {'text': text})
    draft = get(client, f'/api/imports/{job["id"]}')['draft']
    assert [line['text'] for line in draft['lines']] == ingredients
    assert [step['text'] for step in draft['steps']] == steps

    lines = [form_line(line, ingredient_id=FLOUR) for line in draft['lines']]
    recipe = post(client, f'/api/imports/{job["id"]}/save', review_body(draft, lines))
    saved = get(client, f'/api/recipes/{recipe["id"]}')
    assert ([step['text'] for step in saved['steps']], len(saved['lines'])) == (steps, len(ingredients))


def test_equipment_with_its_size_in_a_bracket_is_no_ingredient(client):
    text = 'Tart\nEquipment:\nLoaf tin (900 g)\nSaucepan (2 l)\n\nIngredients:\n200 g flour\n2 eggs\nMethod:\nMix it.'
    draft = post(client, '/api/imports/text', {'text': text})['draft']
    assert [line['text'] for line in draft['lines']] == ['200 g flour', '2 eggs']


@pytest.mark.parametrize(
    'step',
    [
        'Season with salt (5 g)',
        'Dissolve fresh yeast (7 g) in water (50 ml)',
        'Chop onions finely (200 g)',
        'Grease with soft butter (20 g)',
        'מתבלים במלח ופלפל (5 גרם)',
        'הוסיפו חמאה מומסת (50 גרם)',
        'להוסיף חמאה מומסת (50 גרם)',
        'ומוסיפים סוכר (50 גרם)',
        'יש להוסיף סוכר לבן (50 גרם)',
        'שוברים שוקולד מריר (100 גרם)',
    ],
)
def test_a_first_step_right_under_the_list_is_no_ingredient(client, step):
    # Neither a blank line nor a method heading ends the list: only the step's verb does.
    text = f'Invented tart\nIngredients\n200 g flour\n2 eggs\n{step}\nBake it all for an hour.'
    draft = post(client, '/api/imports/text', {'text': text})['draft']
    assert [line['text'] for line in draft['lines']] == ['200 g flour', '2 eggs']
    assert [line['text'] for line in draft['steps']] == [step, 'Bake it all for an hour.']


@pytest.mark.parametrize(
    'line', ['Glaze for the cake', 'Grease and flour', 'Chop suey mix for serving', 'Crush nuts for the top']
)
def test_a_line_with_no_amount_that_starts_like_a_step_stays_in_the_list(client, line):
    # The verbs that tell a step with a bracketed amount do not end a list where there is none.
    text = f'Invented cake\nIngredients\n200 g flour\n2 eggs\n{line}\nsalt\n\nBake it all for an hour.'
    draft = post(client, '/api/imports/text', {'text': text})['draft']
    assert [read['text'] for read in draft['lines']] == ['200 g flour', '2 eggs', line, 'salt']
    assert [step['text'] for step in draft['steps']] == ['Bake it all for an hour.']
