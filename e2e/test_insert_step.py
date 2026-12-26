"""Insert a step between steps of a recipe, and before the first step of a variant (#278); and a line (#483).

Both through the forms. On a recipe the step goes into the saved list at its place; on a variant the editor turns
it into an `add_step` whose `after_step_id` places it (null: first), which the server resolves into the variant's
method while the base's own method stays as it was. A line goes in from the "⋯" of the line it goes next to: on a
variant, as an `add_line` whose `after_line_id` places it.
"""

import re

from playwright.sync_api import Page, expect

from recipe_page import choose

ID = '[0-9a-f-]{36}'
RECIPE_PAGE = re.compile(rf'/recipes/{ID}(\?.*)?$')
VARIANT_PAGE = re.compile(rf'/recipes/{ID}/variants/{ID}(\?.*)?$')


def steps_of(page: Page):
    return page.locator('section.steps li.step')


def expect_steps(page: Page, texts: list[str]) -> None:
    expect(steps_of(page)).to_have_count(len(texts))
    for index, text in enumerate(texts):
        expect(steps_of(page).nth(index).locator('p').first).to_contain_text(text)


def test_insert_a_step_between_steps_and_before_a_variants_first(page: Page, server):
    # The base, written step by step at the end: three steps.
    page.goto(f'{server.url}/recipes/new')
    page.get_by_label('Title').fill('Invented oat crumble')
    for text in ('Heat the oven.', 'Rub in the butter.', 'Bake until golden.'):
        page.get_by_role('button', name='Add step').click()
        # "Add step" puts the cursor in the new step's text.
        page.keyboard.type(text)

    # A step between steps 1 and 2, typed where the cursor lands.
    page.get_by_role('button', name='Insert step before step 2').click()
    expect(page.get_by_role('textbox', name='Step 2', exact=True)).to_be_focused()
    page.keyboard.type('Toast the oats.')
    page.get_by_role('button', name='Create recipe').click()
    page.wait_for_url(RECIPE_PAGE)
    base_url = page.url.split('?')[0]
    base_method = ['Heat the oven.', 'Toast the oats.', 'Rub in the butter.', 'Bake until golden.']
    expect_steps(page, base_method)

    # The variant: a step before the base's first.
    choose(page, 'New variant')
    page.get_by_label('Variant name').fill('Overnight')
    page.get_by_role('button', name='Insert step before step 1').click()
    expect(page.get_by_role('textbox', name='Step 1', exact=True)).to_be_focused()
    page.keyboard.type('Soak the oats overnight.')
    page.get_by_role('button', name='Save variant').click()
    page.wait_for_url(VARIANT_PAGE)
    expect_steps(page, ['Soak the oats overnight.', *base_method])
    expect(page.get_by_role('region', name='Needs review')).to_have_count(0)

    # The base's own method is as it was.
    page.goto(base_url)
    expect_steps(page, base_method)


def card(page: Page, number: int):
    return page.get_by_role('listitem', name=f'Ingredient {number}', exact=True)


def enter_line(page: Page, number: int, amount: str, name: str) -> None:
    """Type an amount where the cursor is, then pick `name` for line `number` from its matches."""
    page.keyboard.type(amount)
    card(page, number).get_by_label('Ingredient', exact=True).fill(name.lower())
    page.get_by_role('listbox', name=f'Matches for line {number}').get_by_role('option', name=name).click()


def shown_lines(page: Page) -> list[str]:
    texts = page.locator('section.ingredients li.line .line-main').all_text_contents()
    return [' '.join(text.split()) for text in texts]


def test_insert_a_line_between_lines_and_above_a_variants_first(page: Page, server):
    # Lines are placed by hand (#483): "Add a line below / above" behind a line's "⋯", by keyboard.
    for name in ('Test rolled oats', 'Test butter', 'Test demerara', 'Test cinnamon'):
        assert server.api.post('/api/ingredients', json={'name': name, 'aliases': []}).status_code == 201
    page.goto(f'{server.url}/recipes/new')
    page.get_by_label('Title').fill('Invented oat bars')
    page.get_by_role('button', name='Add ingredient').click()
    enter_line(page, 1, '200 g', 'Test rolled oats')
    page.get_by_role('button', name='Add ingredient').click()
    enter_line(page, 2, '100 g', 'Test butter')

    # A line between them: behind line 1's "⋯", the cursor lands in the new line 2's amount.
    card(page, 1).get_by_role('button', name='More for line 1').press('Enter')
    card(page, 1).get_by_role('button', name='Add a line below line 1').press('Enter')
    expect(card(page, 2).get_by_label('Amount')).to_be_focused()
    enter_line(page, 2, '50 g', 'Test demerara')
    expect(card(page, 3).get_by_label('Amount')).to_have_value('100')
    page.get_by_role('button', name='Create recipe').click()
    page.wait_for_url(RECIPE_PAGE)
    base_url = page.url.split('?')[0]
    base_lines = ['200 g test rolled oats', '50 g test demerara', '100 g test butter']
    expect(page.locator('section.ingredients li.line')).to_have_count(3)
    assert shown_lines(page) == base_lines

    # The variant: a line above the base's first, from that line's "⋯" once it is open to change.
    choose(page, 'New variant')
    page.get_by_label('Variant name').fill('Spiced')
    page.get_by_role('button', name='Change 200 g Test rolled oats').click()
    card(page, 1).get_by_role('button', name='More for line 1').press('Enter')
    card(page, 1).get_by_role('button', name='Add a line above line 1').press('Enter')
    expect(card(page, 1).get_by_label('Amount')).to_be_focused()
    enter_line(page, 1, '1 tsp', 'Test cinnamon')
    page.get_by_role('button', name='Save variant').click()
    page.wait_for_url(VARIANT_PAGE)
    expect(page.locator('section.ingredients li.line')).to_have_count(4)
    # First, marked as the variant's own; then the base's three in their order.
    first, *rest = shown_lines(page)
    assert first.startswith('1 tsp test cinnamon')
    assert rest == base_lines
    expect(page.get_by_role('region', name='Needs review')).to_have_count(0)

    # The base's own lines are as they were.
    page.goto(base_url)
    expect(page.locator('section.ingredients li.line')).to_have_count(3)
    assert shown_lines(page) == base_lines
