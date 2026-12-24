"""Create a base → add a variant → edit the base → the variant resolves (#222).

All three through the forms. The variant editor turns the cook's changes to the base's form into a patch
(web/src/variant/patch.ts), and the server applies that patch to whatever the base later becomes. A mistake on
either side shows here as the wrong amount on the variant's page.
"""

import re

from playwright.sync_api import Page, expect

from recipe_page import choose, set_units

ID = '[0-9a-f-]{36}'
RECIPE_PAGE = re.compile(rf'/recipes/{ID}(\?.*)?$')
VARIANT_PAGE = re.compile(rf'/recipes/{ID}/variants/{ID}(\?.*)?$')


def lines_of(page: Page):
    return page.locator('section.ingredients li.line')


def pick_ingredient(page: Page, line: int, name: str) -> None:
    item = page.get_by_role('listitem', name=f'Ingredient {line}')
    item.get_by_placeholder('Search ingredients').fill(name)
    page.get_by_role('listbox', name=f'Matches for line {line}').get_by_role('option', name=name, exact=True).click()


def test_a_variant_made_in_its_editor_follows_a_later_base_edit(page: Page, server):
    for name in ('Test spelt flour', 'Test caster sugar'):
        assert server.api.post('/api/ingredients', json={'name': name}).status_code == 201

    # The base: flour 200 g, sugar 150 g.
    page.goto(f'{server.url}/recipes/new')
    page.get_by_label('Title').fill('Invented spelt biscuits')
    page.get_by_role('button', name='Add ingredient').click()
    first = page.get_by_role('listitem', name='Ingredient 1')
    first.get_by_label('Amount').fill('200')
    first.get_by_label('Unit').select_option('g')
    pick_ingredient(page, 1, 'Test spelt flour')
    page.get_by_role('button', name='Add ingredient').click()
    second = page.get_by_role('listitem', name='Ingredient 2')
    second.get_by_label('Amount').fill('150')
    second.get_by_label('Unit').select_option('g')
    pick_ingredient(page, 2, 'Test caster sugar')
    page.get_by_role('button', name='Create recipe').click()
    page.wait_for_url(RECIPE_PAGE)
    base_url = page.url.split('?')[0]
    set_units(page, 'As entered')
    expect(lines_of(page)).to_have_count(2)
    expect(lines_of(page).nth(0)).to_contain_text('200 g')
    expect(lines_of(page).nth(1)).to_contain_text('150 g')

    # The variant: half the sugar, 150 g → 75 g, typed into the base's line.
    choose(page, 'New variant')
    page.get_by_label('Variant name').fill('Less sweet')
    page.get_by_role('button', name=re.compile('^Change 150 g')).click()
    page.get_by_role('listitem', name='Ingredient 2').get_by_label('Amount').fill('75')
    page.get_by_role('button', name='Save variant').click()
    page.wait_for_url(VARIANT_PAGE)
    variant_url = page.url.split('?')[0]
    expect(lines_of(page).nth(0)).to_contain_text('200 g')
    expect(lines_of(page).nth(1)).to_contain_text('75 g')

    # The base is edited: flour 200 g → 250 g.
    page.goto(f'{base_url}/edit')
    page.get_by_role('listitem', name='Ingredient 1').get_by_label('Amount').fill('250')
    page.get_by_role('button', name='Save changes').click()
    page.wait_for_url(RECIPE_PAGE)
    expect(lines_of(page).nth(0)).to_contain_text('250 g')
    expect(lines_of(page).nth(1)).to_contain_text('150 g')

    # The variant takes the base's new flour and keeps its own sugar: 250 g and 75 g.
    page.goto(variant_url)
    expect(lines_of(page)).to_have_count(2)
    expect(lines_of(page).nth(0)).to_contain_text('250 g')
    expect(lines_of(page).nth(1)).to_contain_text('75 g')
    expect(page.get_by_role('region', name='Needs review')).to_have_count(0)
