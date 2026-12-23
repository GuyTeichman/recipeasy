"""Create a base → a variant swapping an ingredient → edit the base's notes, add a line and a step (#281).

All in one browser session, moving by the app's own links as a cook does, so the app's query cache holds the
variant as it was before the base edit. The variant editor used to fill its form from that cached answer and work
the patch out against the refreshed base: saving was refused for notes the cook never touched, and the base's new
line and step were saved as removed. Here the new line and step show as inherited, and the variant saves unchanged.
The variant's own source (#286), typed as it is created, stays beside its base's through all of it.
"""

import re

from playwright.sync_api import Page, expect

ID = '[0-9a-f-]{36}'
RECIPE_PAGE = re.compile(rf'/recipes/{ID}(\?.*)?$')
VARIANT_PAGE = re.compile(rf'/recipes/{ID}/variants/{ID}(\?.*)?$')
VARIANT_EDIT = re.compile(rf'/recipes/{ID}/variants/{ID}/edit$')


def lines_of(page: Page):
    return page.locator('section.ingredients li.line')


def steps_of(page: Page):
    return page.locator('section.steps li.step')


def pick_ingredient(page: Page, line: int, name: str) -> None:
    item = page.get_by_role('listitem', name=f'Ingredient {line}')
    item.get_by_placeholder('Search ingredients').fill(name)
    page.get_by_role('list', name=f'Matches for line {line}').get_by_role('button', name=name, exact=True).click()


def add_line(page: Page, line: int, amount: str, name: str) -> None:
    page.get_by_role('button', name='Add ingredient').click()
    item = page.get_by_role('listitem', name=f'Ingredient {line}')
    item.get_by_label('Amount').fill(amount)
    item.get_by_label('Unit').select_option('g')
    pick_ingredient(page, line, name)


def expect_variant(page: Page) -> None:
    """The variant's page: the swap, and the base's new line and step inherited, nothing marked removed."""
    expect(lines_of(page)).to_have_count(3)
    expect(lines_of(page).nth(0)).to_contain_text('200 g')
    expect(lines_of(page).nth(1)).to_contain_text('test coconut oil')
    expect(lines_of(page).nth(1)).to_contain_text('Changed')
    expect(lines_of(page).nth(2)).to_contain_text('2 g')
    expect(lines_of(page).nth(2)).to_contain_text('test flaky salt')
    expect(steps_of(page)).to_have_count(2)
    expect(steps_of(page).nth(1)).to_contain_text('Sprinkle with the salt.')
    expect(page.locator('.mark-badge-removed')).to_have_count(0)
    expect(page.get_by_text('Rest the dough overnight.')).to_be_visible()
    expect(page.get_by_text('needs review')).to_have_count(0)
    credit = page.locator('.variant-of')
    expect(credit).to_have_text(
        'Variant by: https://coconut.example/shortbread · based on Invented spelt shortbread (source: Dana Sample)'
    )
    link = credit.get_by_role('link', name='https://coconut.example/shortbread')
    expect(link).to_have_attribute('href', 'https://coconut.example/shortbread')
    expect(link).to_have_attribute('rel', 'noopener noreferrer')


def test_a_variant_inherits_a_later_base_edit_and_saves_after_it(page: Page, server):
    for name in ('Test spelt flour', 'Test butter', 'Test coconut oil', 'Test flaky salt'):
        assert server.api.post('/api/ingredients', json={'name': name}).status_code == 201

    # The base: flour 200 g, butter 100 g, one step.
    page.goto(f'{server.url}/recipes/new')
    page.get_by_label('Title').fill('Invented spelt shortbread')
    add_line(page, 1, '200', 'Test spelt flour')
    add_line(page, 2, '100', 'Test butter')
    page.get_by_role('button', name='Add step').click()
    page.keyboard.type('Rub the butter into the flour.')
    page.get_by_label('Source', exact=True).fill('Dana Sample')
    page.get_by_role('button', name='Create recipe').click()
    page.wait_for_url(RECIPE_PAGE)

    # The variant swaps the butter for coconut oil.
    page.get_by_role('link', name='New variant').click()
    page.get_by_label('Variant name').fill('Coconut')
    page.get_by_label('Variant source').fill('https://coconut.example/shortbread')
    page.get_by_role('button', name=re.compile('^Change 100 g')).click()
    page.get_by_role('listitem', name='Ingredient 2').get_by_role(
        'button', name=re.compile('^Change the ingredient')
    ).click()
    pick_ingredient(page, 2, 'Test coconut oil')
    page.get_by_role('button', name='Save variant').click()
    page.wait_for_url(VARIANT_PAGE)
    expect(lines_of(page).nth(1)).to_contain_text('test coconut oil')

    # The cook opens the variant's editor and leaves it: the app now holds the variant as it resolves today.
    page.get_by_role('link', name='Edit variant').click()
    page.wait_for_url(VARIANT_EDIT)
    expect(page.get_by_label('Variant name')).to_have_value('Coconut')
    expect(page.get_by_label('Variant source')).to_have_value('https://coconut.example/shortbread')
    page.get_by_role('link', name='Cancel').click()
    page.wait_for_url(VARIANT_PAGE)

    # The base is edited: notes, a salt line and a step that uses it.
    page.get_by_role('link', name='Invented spelt shortbread', exact=True).click()
    page.wait_for_url(RECIPE_PAGE)
    page.get_by_role('link', name='Edit', exact=True).click()
    page.get_by_role('textbox', name='Notes').fill('Rest the dough overnight.')
    add_line(page, 3, '2', 'Test flaky salt')
    page.get_by_role('button', name='Add step').click()
    page.keyboard.type('Sprinkle with the salt.')
    page.get_by_role('button', name='Save changes').click()
    page.wait_for_url(RECIPE_PAGE)
    expect(lines_of(page)).to_have_count(3)

    # The variant, opened by its link: the salt and the new step are inherited, not removed.
    nav = page.get_by_role('navigation', name='Base recipe and variants')
    nav.get_by_role('link', name='Coconut').click()
    page.wait_for_url(VARIANT_PAGE)
    expect_variant(page)

    # Edited and saved with no change: no refusal over the notes, and no removal of what the base added.
    page.get_by_role('link', name='Edit variant').click()
    page.wait_for_url(VARIANT_EDIT)
    expect(page.get_by_role('listitem', name='Ingredient 3')).to_contain_text('2 g Test flaky salt')
    expect(page.get_by_text('Left out', exact=True)).to_have_count(0)
    page.get_by_role('button', name='Save variant').click()
    page.wait_for_url(VARIANT_PAGE)
    expect_variant(page)

    # Read back fresh from the server: the stored patch still only swaps the butter.
    page.reload()
    expect_variant(page)
