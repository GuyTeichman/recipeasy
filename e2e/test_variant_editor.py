"""The variant editor marks what a variant changes, in place on its base's lines and steps (#377).

Create a base → add a variant (one amount changed, one ingredient with a prep note swapped, one line left out, one
added) → its page shows the result → its editor, opened again, shows the four marks → undo one, save, and the page
and the stored patch no longer have it. Undoing leaves nothing behind: the line follows the base again.
"""

import re

from playwright.sync_api import Locator, Page, expect

ID = '[0-9a-f-]{36}'
VARIANT_PAGE = re.compile(rf'/recipes/{ID}/variants/{ID}(\?.*)?$')
VARIANT_EDIT = re.compile(rf'/recipes/{ID}/variants/{ID}/edit$')


def lines_of(page: Page) -> Locator:
    return page.locator('section.ingredients li.line')


def pick(row: Locator, line: int, name: str) -> None:
    row.get_by_placeholder('Search ingredients').fill(name)
    row.get_by_role('list', name=f'Matches for line {line}').get_by_role('button', name=name, exact=True).click()


def test_a_variant_is_made_marked_and_partly_undone_in_its_editor(page: Page, server):
    names = ('Test oats', 'Test butter', 'Test sugar', 'Test cinnamon', 'Test oil', 'Test cocoa')
    ids = {}
    for name in names:
        created = server.api.post('/api/ingredients', json={'name': name})
        assert created.status_code == 201, created.text
        ids[name] = created.json()['id']

    def line(name: str, amount: str, **fields) -> dict:
        return {'quantity_text': amount, 'unit': 'g', 'ingredient_id': ids[name], **fields}

    created = server.api.post(
        '/api/recipes',
        json={
            'title': 'Invented oat biscuits',
            'yield_quantity': 12,
            'yield_unit': 'biscuits',
            'lines': [
                line('Test oats', '200'),
                line('Test butter', '110', prep_note='melted'),
                line('Test sugar', '90'),
                line('Test cinnamon', '2'),
            ],
            'steps': [{'text': 'Heat the oven.'}, {'text': 'Stir it all together.', 'input_lines': [0, 1, 2, 3]}],
        },
    )
    assert created.status_code == 201, created.text
    base = created.json()

    page.goto(f'{server.url}/recipes/{base["id"]}')
    page.get_by_role('link', name='New variant').click()
    page.get_by_label('Variant name').fill('Invented oil biscuits')
    # One amount changed: 90 g of sugar to 60 g.
    page.get_by_role('button', name='Change 90 g Test sugar').click()
    expect(page.get_by_role('listitem', name='Ingredient 3').get_by_label('Amount')).to_be_focused()
    page.keyboard.press('Control+A')
    page.keyboard.type('60')
    # The melted butter swapped for oil.
    page.get_by_role('button', name='Change 110 g Test butter, melted').click()
    butter = page.get_by_role('listitem', name='Ingredient 2')
    butter.get_by_role('button', name=re.compile('^Change the ingredient')).click()
    pick(butter, 2, 'Test oil')
    expect(butter.get_by_text('Was: 110 g Test butter, melted')).to_be_visible()
    # The cinnamon left out.
    page.get_by_role('button', name='Leave out 2 g Test cinnamon').click()
    expect(page.get_by_role('button', name='Restore 2 g Test cinnamon')).to_be_focused()
    # Cocoa added.
    page.get_by_role('button', name='Add an ingredient').click()
    cocoa = page.get_by_role('listitem', name='Ingredient 4')
    cocoa.get_by_label('Amount').fill('20')
    cocoa.get_by_label('Unit').select_option('g')
    pick(cocoa, 4, 'Test cocoa')
    page.get_by_role('button', name='Save variant · 4 changes').click()
    page.wait_for_url(VARIANT_PAGE)

    # Its page: the oil keeps the butter's prep note, the cinnamon is struck through and the cocoa is there.
    page.get_by_label('As entered').check()
    changed = lines_of(page).filter(has_text='Changed')
    expect(changed).to_have_count(2)
    expect(changed.nth(0)).to_contain_text('110 g test oil, melted')
    expect(changed.nth(1)).to_contain_text('60 g test sugar')
    expect(lines_of(page).filter(has_text='Removed')).to_contain_text('test cinnamon')
    expect(lines_of(page).filter(has_text='Added')).to_contain_text('20 g test cocoa')

    # The editor again: the four marks, and what each line was.
    page.get_by_role('link', name='Edit variant').click()
    page.wait_for_url(VARIANT_EDIT)
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented oil biscuits')
    rows = page.get_by_role('region', name='Ingredients')
    expect(rows.get_by_text('Changed', exact=True)).to_have_count(2)
    expect(rows.get_by_text('Left out', exact=True)).to_have_count(1)
    expect(rows.get_by_text('Added', exact=True)).to_have_count(1)
    expect(rows.get_by_text('Was: 110 g Test butter, melted')).to_be_visible()
    expect(rows.get_by_text('Was: 90 g Test sugar')).to_be_visible()
    expect(page.get_by_text('Makes: 12 biscuits')).to_be_visible()

    # The sugar goes back to the base's.
    page.get_by_role('button', name='Undo the change to 60 g Test sugar').click()
    expect(page.get_by_role('button', name='Change 90 g Test sugar')).to_be_focused()
    page.get_by_role('button', name='Save variant · 3 changes').click()
    page.wait_for_url(VARIANT_PAGE)
    expect(lines_of(page).filter(has_text='Changed')).to_have_count(1)
    expect(lines_of(page).filter(has_text='test sugar')).to_contain_text('90 g')

    # Stored: no operation names the sugar, so it follows the base from now on.
    variant_id = page.url.split('?')[0].rsplit('/', 1)[1]
    stored = server.api.get(f'/api/recipes/{base["id"]}/variants/{variant_id}').json()['operations']
    oats, butter_id, sugar, cinnamon = (item['id'] for item in base['lines'])
    assert sorted(op['op'] for op in stored) == ['add_line', 'remove_line', 'replace_line']
    by_op = {op['op']: op for op in stored}
    assert by_op['remove_line']['line_id'] == cinnamon
    assert by_op['replace_line']['line_id'] == butter_id
    assert by_op['replace_line']['line']['prep_note'] == 'melted'
    assert by_op['replace_line']['line']['ingredient_id'] == ids['Test oil']
    assert by_op['add_line']['line']['ingredient_id'] == ids['Test cocoa']
    assert not {oats, sugar} & {op.get('line_id') for op in stored}


def test_a_step_under_a_rescaled_line_follows_the_base_once_undone(page: Page, server):
    """The variant halves the oats, of which a base step takes 100 g: undoing an edit of that step stores nothing."""
    created = server.api.post('/api/ingredients', json={'name': 'Test oats'})
    assert created.status_code == 201, created.text
    created = server.api.post(
        '/api/recipes',
        json={
            'title': 'Invented toasted oats',
            'lines': [{'quantity_text': '200', 'unit': 'g', 'ingredient_id': created.json()['id']}],
            'steps': [
                {'text': 'Heat the oven.'},
                {'text': 'Toast some.', 'input_lines': [0], 'portions': [{'line': 0, 'text': '100 g'}]},
                {'text': 'Stir in the rest.'},
            ],
        },
    )
    assert created.status_code == 201, created.text
    base = created.json()
    half = {'op': 'rescale_line', 'line_id': base['lines'][0]['id'], 'factor': 0.5}
    created = server.api.post(f'/api/recipes/{base["id"]}/variants', json={'name': 'Half oats', 'operations': [half]})
    assert created.status_code == 201, created.text
    variant = f'/recipes/{base["id"]}/variants/{created.json()["id"]}'

    page.goto(f'{server.url}{variant}/edit')
    page.get_by_role('button', name='Change step 2').click()
    toast = page.get_by_role('listitem', name='Step 2')
    expect(toast.get_by_label('How much of')).to_have_value('50 g')

    # On this phone-sized page the sticky Save bar never hides what the keyboard is on.
    page.get_by_label('Variant name').focus()
    seen = 0
    while not page.evaluate("document.activeElement.closest('.form-actions') !== null"):
        hidden = page.evaluate(
            """() => {
                const bar = document.querySelector('.variant-form .form-actions').getBoundingClientRect();
                const on = document.activeElement.getBoundingClientRect();
                return on.bottom > bar.top ? [on.top, on.bottom, bar.top, document.activeElement.outerHTML] : null;
            }"""
        )
        assert hidden is None, hidden
        page.keyboard.press('Tab')
        seen += 1
        assert seen < 200
    assert seen > 20

    toast.get_by_role('textbox', name='Step 2').fill('Toast some, well.')
    expect(toast.get_by_text('Changed', exact=True)).to_be_visible()
    page.get_by_role('button', name='Undo the change to step 2').click()
    page.get_by_role('button', name='Save variant · 1 change', exact=True).click()
    page.wait_for_url(VARIANT_PAGE)
    assert server.api.get(f'/api{variant}').json()['operations'] == [half]
    step = server.api.get(f'/api{variant}/resolved').json()['steps'][1]
    assert step['text'] == 'Toast some.'
    assert [portion['text'] for portion in step['portions'].values()] == ['50 g']


def test_a_step_shows_the_amount_the_server_resolves_under_a_rescale(page: Page, server):
    """What the open step says it takes of a rescaled line, just before saving, is what the server resolves."""
    created = server.api.post('/api/ingredients', json={'name': 'Test oats'})
    assert created.status_code == 201, created.text
    created = server.api.post(
        '/api/recipes',
        json={
            'title': 'Invented toasted oats',
            'lines': [{'quantity_text': '200', 'unit': 'g', 'ingredient_id': created.json()['id']}],
            'steps': [
                {'text': 'Heat the oven.'},
                {'text': 'Toast some.', 'input_lines': [0], 'portions': [{'line': 0, 'text': '101 g'}]},
            ],
        },
    )
    assert created.status_code == 201, created.text
    base = created.json()
    oats, toast = base['lines'][0]['id'], base['steps'][1]['id']
    pinned = {
        'op': 'replace_step',
        'step_id': toast,
        'step': {'text': 'Toast well.', 'input_line_ids': [oats], 'portions': {oats: {'text': '40 g'}}},
    }
    removed = {'op': 'remove_step', 'step_id': toast}
    step = page.get_by_role('listitem', name='Step 2')
    amount = page.get_by_role('listitem', name='Ingredient 1').get_by_label('Amount')

    def undo() -> None:
        page.get_by_role('button', name='Undo the change to step 2').click()
        page.get_by_role('button', name='Change step 2').click()

    def undo_and_edit() -> None:
        undo()
        step.get_by_role('textbox', name='Step 2').fill('Toast slowly.')

    def restore() -> None:
        page.get_by_role('button', name=re.compile('^Restore the step')).click()
        page.get_by_role('button', name='Change step 2').click()

    def retype() -> None:
        page.get_by_role('button', name='Change step 2').click()
        amount.fill('150')

    def retype_and_back() -> None:
        retype()
        amount.fill('200')

    # By hand: 101 g of the base's oats, times the factor while the line is rescaled. The digits are the server's:
    # 101 × 0.35 is 35.349999999999994 as floats, and 101 × 0.375 is 37.875, written with a zero more.
    cases = [
        ('undone', 0.35, [pinned], undo, '35.349999999999994 g'),
        ('undone, three decimals', 0.375, [pinned], undo, '37.8750 g'),
        ('undone, a fraction', 0.5, [pinned], undo, '50½ g'),
        ('undone and edited', 0.35, [pinned], undo_and_edit, '35.349999999999994 g'),
        ('restored', 0.35, [removed], restore, '35.349999999999994 g'),
        ('line retyped', 0.35, [], retype, '101 g'),
        ('line typed back', 0.35, [], retype_and_back, '35.349999999999994 g'),
    ]
    for name, factor, operations, edit, taken in cases:
        rescale = {'op': 'rescale_line', 'line_id': oats, 'factor': factor}
        created = server.api.post(
            f'/api/recipes/{base["id"]}/variants', json={'name': name, 'operations': [rescale, *operations]}
        )
        assert created.status_code == 201, created.text
        variant = f'/recipes/{base["id"]}/variants/{created.json()["id"]}'
        page.goto(f'{server.url}{variant}/edit')
        expect(page.get_by_label('Variant name')).to_have_value(name)
        edit()
        assert step.get_by_label('How much of').input_value() == taken, name
        page.get_by_role('button', name=re.compile('^Save variant')).click()
        page.wait_for_url(VARIANT_PAGE)
        resolved = server.api.get(f'/api{variant}/resolved').json()['steps'][1]
        assert [portion['text'] for portion in resolved['portions'].values()] == [taken], name
