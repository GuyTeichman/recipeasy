"""Insert a step between steps of a recipe, and before the first step of a variant (#278).

Both through the forms. On a recipe the step goes into the saved list at its place; on a variant the editor turns
it into an `add_step` whose `after_step_id` places it (null: first), which the server resolves into the variant's
method while the base's own method stays as it was.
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
