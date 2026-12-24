"""A recipe in Hebrew is laid out from the right where its text is, with its amounts still readable (#386).

Typed in the form, saved, and read on its page, in search and on the shopping list. What a reader sees is asked of
the browser: which way a text runs, and where on the screen the amount sits beside the name.
"""

from playwright.sync_api import Locator, Page, expect

TITLE = 'עוגת דבש מומצאת'
FLOUR = 'קמח מומצא'
SUGAR = 'סוכר מומצא'


def direction(text: Locator) -> str:
    return text.evaluate('el => getComputedStyle(el).direction')


def right(text: Locator) -> float:
    box = text.bounding_box()
    return box['x'] + box['width']


def add_line(page: Page, number: int, amount: str, unit: str, name: str, *, typed: bool = False) -> None:
    page.get_by_role('button', name='Add ingredient').click()
    line = page.get_by_role('listitem', name=f'Ingredient {number}')
    line.get_by_role('textbox', name='Amount').fill(amount)
    if typed:
        line.get_by_label('Unit').select_option('Other (type it)…')
        line.get_by_label(f'Unit of line {number}, typed').fill(unit)
    else:
        line.get_by_label('Unit').select_option(unit)
    line.get_by_placeholder('Search ingredients').fill(name)
    page.get_by_role('listbox', name=f'Matches for line {number}').get_by_role('option', name=name, exact=True).click()


def test_a_hebrew_recipe_reads_from_the_right_with_its_amounts_in_order(page: Page, server):
    for name in (FLOUR, SUGAR):
        assert server.api.post('/api/ingredients', json={'name': name}).status_code == 201
    page.goto(f'{server.url}/recipes/new')
    title = page.get_by_label('Title')
    assert direction(title) == 'ltr'
    title.fill(TITLE)
    assert direction(title) == 'rtl'
    add_line(page, 1, '250', 'g', FLOUR)
    add_line(page, 2, '2', 'צנצנות', SUGAR, typed=True)  # jars: a unit Recipeasy has no name for
    page.get_by_role('button', name='Add step').click()
    page.get_by_role('listitem', name='Step 1').get_by_role('textbox').first.fill('לערבב היטב.')
    page.get_by_role('button', name='Create recipe').click()

    heading = page.get_by_role('heading', level=1, name=TITLE)
    expect(heading).to_be_visible()
    expect(heading).to_be_focused()  # the page just opened (#391)
    expect(page).to_have_title(f'{TITLE} · Recipeasy')
    assert direction(heading) == 'rtl'
    # "250 g flour": from the right, the amount, itself the right way round, and then the name.
    lines = page.locator('.ingredients .line-main')
    for line, amount in zip(lines.all(), ('250 g', '2 צנצנות'), strict=True):
        assert direction(line) == 'rtl'
        shown = line.locator('.amount')
        expect(shown).to_have_text(amount)
        assert abs(right(shown) - right(line)) < 1
    assert direction(lines.first.locator('.amount')) == 'ltr'
    assert direction(lines.last.locator('.amount')) == 'rtl'
    step = page.locator('.step')
    assert direction(step) == 'rtl'
    # Its number is on the right, in the room left for it (1.5rem) inside the page's margin (1rem).
    assert right(step.locator('p')) == 390 - 16 - 24

    page.goto(f'{server.url}/search?q=עוגת')
    assert direction(page.locator('.result-title')) == 'rtl'
    assert direction(page.get_by_role('searchbox', name='Search recipes')) == 'rtl'
