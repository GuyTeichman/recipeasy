"""The variant editor marks what a variant changes, in place on its base's lines and steps (#377).

Create a base → add a variant (one amount changed, one ingredient with a prep note swapped, one line left out, one
added) → its page shows the result → its editor, opened again, shows the four marks → undo one, save, and the page
and the stored patch no longer have it. Undoing leaves nothing behind: the line follows the base again.
"""

import re

from playwright.sync_api import Locator, Page, expect
from recipeasy.api.recipe_requests import RecipeReplace

from recipe_page import choose, set_units

ID = '[0-9a-f-]{36}'
VARIANT_PAGE = re.compile(rf'/recipes/{ID}/variants/{ID}(\?.*)?$')
VARIANT_EDIT = re.compile(rf'/recipes/{ID}/variants/{ID}/edit$')


def lines_of(page: Page) -> Locator:
    return page.locator('section.ingredients li.line')


def pick(row: Locator, line: int, name: str, match: str | None = None) -> None:
    """Search for `name` and pick the match shown as `match` (by default, as `name`)."""
    row.get_by_placeholder('Search ingredients').fill(name)
    matches = row.get_by_role('listbox', name=f'Matches for line {line}')
    matches.get_by_role('option', name=match or name, exact=True).click()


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
    choose(page, 'New variant')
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
    set_units(page, 'As entered')
    changed = lines_of(page).filter(has_text='Changed')
    expect(changed).to_have_count(2)
    expect(changed.nth(0)).to_contain_text('110 g test oil, melted')
    expect(changed.nth(1)).to_contain_text('60 g test sugar')
    expect(lines_of(page).filter(has_text='Removed')).to_contain_text('test cinnamon')
    expect(lines_of(page).filter(has_text='Added')).to_contain_text('20 g test cocoa')

    # The editor again: the four marks, and what each line was.
    choose(page, 'Edit variant')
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


def test_a_sub_recipes_variant_is_found_by_its_name_and_a_recipe_by_another_name(page: Page, server):
    """A cake of sub-recipes: its variant takes the vegan ganache, found by that name, and a buttercream found by its
    other name; the page shows what is in them. Then the variant, and the cake itself, are edited the same way."""

    def post(path: str, body: dict) -> dict:
        created = server.api.post(path, json=body)
        assert created.status_code == 201, created.text
        return created.json()

    names = ('Test cream', 'Test coconut milk', 'Test rum', 'Test butter', 'Test flour', 'Test jam')
    ids = {name: post('/api/ingredients', {'name': name})['id'] for name in names}

    def line(name: str, amount: str) -> dict:
        return {'quantity_text': amount, 'unit': 'g', 'ingredient_id': ids[name]}

    def once(recipe: dict) -> dict:
        return {'quantity_text': '1', 'unit': 'x', 'sub_recipe_id': recipe['id']}

    ganache = post(
        '/api/recipes',
        {
            'title': 'Invented ganache',
            'yield_quantity': 200,
            'yield_unit': 'g',
            'lines': [line('Test cream', '200')],
        },
    )
    cream = ganache['lines'][0]['id']

    def ganache_with(name: str, ingredient: str) -> str:
        swap = {'op': 'replace_line', 'line_id': cream, 'line': line(ingredient, '200')}
        return post(f'/api/recipes/{ganache["id"]}/variants', {'name': name, 'operations': [swap]})['id']

    vegan, rum = ganache_with('Vegan ganache', 'Test coconut milk'), ganache_with('With rum', 'Test rum')
    buttercream = post(
        '/api/recipes',
        {
            'title': 'Invented buttercream',
            'aliases': ['Test SMBC'],
            'yield_quantity': 500,
            'yield_unit': 'g',
            'lines': [line('Test butter', '250')],
        },
    )
    sponge = post('/api/recipes', {'title': 'Invented sponge', 'lines': [line('Test flour', '100')]})
    cake = post(
        '/api/recipes', {'title': 'Invented layer cake', 'lines': [once(sponge), once(ganache), line('Test jam', '50')]}
    )
    ganache_line, jam_line = cake['lines'][1]['id'], cake['lines'][2]['id']

    def search(row: Locator, number: int, typed: str) -> Locator:
        row.get_by_role('button', name=re.compile('^Change the ingredient')).click()
        row.get_by_placeholder('Search ingredients').fill(typed)
        return row.get_by_role('listbox', name=f'Matches for line {number}').get_by_role('option')

    page.goto(f'{server.url}/recipes/{cake["id"]}')
    choose(page, 'New variant')
    page.get_by_label('Variant name').fill('Vegan ganache cake')
    page.get_by_role('button', name='Change 1 × Invented ganache').click()
    ganache_row = page.get_by_role('listitem', name='Ingredient 2')
    matches = search(ganache_row, 2, 'vegan ganache')
    expect(matches).to_have_text(['Invented ganache (Vegan ganache)', 'Create “vegan ganache” as a new ingredient'])
    ganache_row.get_by_role('option', name='Invented ganache (Vegan ganache)', exact=True).click()
    expect(ganache_row.get_by_label('Variant of Invented ganache on line 2')).to_have_value(vegan)
    expect(ganache_row.get_by_text('Was: 1 × Invented ganache', exact=True)).to_be_visible()
    # The jam becomes a buttercream, found by its other name.
    page.get_by_role('button', name='Change 50 g Test jam').click()
    matches = search(page.get_by_role('listitem', name='Ingredient 3'), 3, 'smbc')
    expect(matches).to_have_text(
        ['Invented buttercream (recipe) · also Test SMBC', 'Create “smbc” as a new ingredient']
    )
    matches.first.click()
    page.get_by_role('button', name='Save variant · 2 changes').click()
    page.wait_for_url(VARIANT_PAGE)

    # The page: the ganache in the cake is made with coconut milk, and 50 g of buttercream replaces the jam.
    changed = lines_of(page).filter(has_text='Changed')
    expect(changed).to_have_count(2)
    changed.nth(0).get_by_text('Show').click()
    expect(changed.nth(0)).to_contain_text('test coconut milk')
    expect(changed.nth(0)).not_to_contain_text('test cream')
    expect(changed.nth(1)).to_contain_text('50 g Invented buttercream')

    variant = f'/recipes/{cake["id"]}/variants/{page.url.split("?")[0].rsplit("/", 1)[1]}'
    stored = server.api.get(f'/api{variant}').json()['operations']
    assert stored[0] == {'op': 'switch_sub_variant', 'line_id': ganache_line, 'variant_id': vegan}
    assert [(op['op'], op['line_id']) for op in stored[1:]] == [('replace_line', jam_line)]
    assert stored[1]['line']['sub_recipe_id'] == buttercream['id']

    # Edited: another variant of the ganache it has, picked beside the ganache itself, takes over.
    choose(page, 'Edit variant')
    page.wait_for_url(VARIANT_EDIT)
    matches = search(ganache_row, 2, 'invented ganache')
    # As shown, not only as in the page's source: a flex box drops the space before what follows a name.
    assert ganache_row.get_by_role('button', name=re.compile('^Keep')).inner_text() == 'Keep Invented ganache'
    assert matches.first.inner_text() == 'Invented ganache (recipe)'
    expect(matches).to_have_text(
        [
            'Invented ganache (recipe)',
            'Invented ganache (Vegan ganache)',
            'Invented ganache (With rum)',
            'Create “invented ganache” as a new ingredient',
        ]
    )
    matches.nth(2).click()
    # A variant is found by its name for a line of something else too, and for a new line.
    search(page.get_by_role('listitem', name='Ingredient 3'), 3, 'vegan ganache').first.click()
    page.get_by_role('button', name='Add an ingredient').click()
    added = page.get_by_role('listitem', name='Ingredient 4')
    added.get_by_label('Amount').fill('2')
    pick(added, 4, 'With rum', 'Invented ganache (With rum)')
    page.get_by_role('button', name='Save variant · 3 changes').click()
    page.wait_for_url(VARIANT_PAGE)
    stored = server.api.get(f'/api{variant}').json()['operations']
    assert stored[0] == {'op': 'switch_sub_variant', 'line_id': ganache_line, 'variant_id': rum}
    # Replacing or adding a line sets the sub-recipe; which variant of it is an operation of its own, after it.
    replace, choose_vegan, add, choose_rum = stored[1:]
    assert (replace['op'], replace['line_id']) == ('replace_line', jam_line)
    assert replace['line']['sub_recipe_id'] == ganache['id']
    assert choose_vegan == {'op': 'switch_sub_variant', 'line_id': jam_line, 'variant_id': vegan}
    assert (add['op'], add['after_line_id']) == ('add_line', jam_line)
    assert add['line']['sub_recipe_id'] == ganache['id']
    assert choose_rum == {'op': 'switch_sub_variant', 'line_id': add['line']['id'], 'variant_id': rum}
    # The page: 50 g of a 200 g batch made with 200 g of coconut milk has 50 g of it; two batches with rum, 400 g.
    set_units(page, 'As entered')
    replaced = lines_of(page).filter(has_text='Changed').nth(1)
    replaced.get_by_text('Show').click()
    expect(replaced).to_contain_text('50 g test coconut milk')
    new = lines_of(page).filter(has_text='Added')
    new.get_by_text('Show').click()
    expect(new).to_contain_text('400 g test rum')

    # The cake's own form finds it too, but never the cake's own variant.
    page.goto(f'{server.url}/recipes/{cake["id"]}/edit')
    matches = search(ganache_row, 2, 'vegan ganache')
    expect(matches).to_have_text(['Invented ganache (Vegan ganache)', 'Create “vegan ganache” as a new ingredient'])
    matches.first.click()
    page.get_by_role('button', name='Save changes').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    lines = server.api.get(f'/api/recipes/{cake["id"]}').json()['lines']
    assert [line['sub_recipe_variant_id'] for line in lines] == [None, vegan, None]

    # The ganache itself, picked beside its variants, is the ganache without one.
    page.goto(f'{server.url}/recipes/{cake["id"]}/edit')
    expect(ganache_row.get_by_label('Variant of Invented ganache on line 2')).to_have_value(vegan)
    search(ganache_row, 2, 'invented ganache').first.click()
    expect(ganache_row.get_by_label('Variant of Invented ganache on line 2')).to_have_value('')
    page.get_by_role('button', name='Save changes').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    lines = server.api.get(f'/api/recipes/{cake["id"]}').json()['lines']
    assert [line['sub_recipe_variant_id'] for line in lines] == [None, None, None]


def test_a_variants_own_notes_survive_an_edit_of_its_time_in_the_editor(page: Page, server):
    """A variant's own notes (patch format v2, #287), which the editor cannot edit yet, are kept when its time is."""
    created = server.api.post(
        '/api/recipes',
        json={'title': 'Invented rye loaf', 'work_time_s': 1200, 'notes': 'Cool on the tray.'},
    )
    assert created.status_code == 201, created.text
    base = created.json()
    own = {'op': 'set_meta', 'notes': 'Cool on a wire rack.'}
    created = server.api.post(f'/api/recipes/{base["id"]}/variants', json={'name': 'Racked', 'operations': [own]})
    assert created.status_code == 201, created.text
    variant = f'/recipes/{base["id"]}/variants/{created.json()["id"]}'
    # The base's notes change after the variant set its own: the server's record of what they were (#287 Q4) must
    # survive the editor's save too, so the variant's warning is not silenced by an unrelated edit.
    body = {name: value for name, value in base.items() if name in RecipeReplace.model_fields}
    edited = server.api.put(f'/api/recipes/{base["id"]}', json=body | {'notes': 'Cool on the tray for an hour.'})
    assert edited.status_code == 200, edited.text

    page.goto(f'{server.url}{variant}/edit')
    page.get_by_label('Work time (min)').fill('25')
    page.get_by_role('button', name=re.compile(r'^Save variant')).click()
    page.wait_for_url(VARIANT_PAGE)
    # 25 min: 1500 s, beside the notes as they were, and what the base said when they were set.
    assert server.api.get(f'/api{variant}').json()['operations'] == [
        own | {'work_time_s': 1500, 'base_was': {'notes': 'Cool on the tray.'}}
    ]
    changes = server.api.get(f'/api{variant}/view').json()['base_changes']
    assert changes == [
        {
            'field': 'notes',
            'base_then': 'Cool on the tray.',
            'base_now': 'Cool on the tray for an hour.',
            'own_shown': ['Cool on a wire rack.'],
            'then_shown': ['Cool on the tray.'],
            'now_shown': ['Cool on the tray for an hour.'],
        }
    ]
    # The page shows the variant's own notes; the original's, then and now, only in the warning above (#287 Q4).
    expect(page.locator('p.notes')).to_have_text('Cool on a wire rack.')
    expect(page.get_by_role('region', name=re.compile('you set for this variant'))).to_be_visible()
    # Nowhere else on the page: the base's old text is shown only in the warning's comparison.
    outside = page.evaluate(
        "() => { const page = document.body.cloneNode(true); page.querySelector('section.base-changed')?.remove();"
        ' return page.textContent; }'
    )
    assert 'Cool on the tray.' not in outside
    assert 'Cool on a wire rack.' in outside
