"""Import → review → a line set to a sub-recipe's variant → save → a recipe page that names the variant and shows
what is in it (#343, #425): in the ordinary review, and in the changes of a variant that came with its recipe.

Every recipe is invented; the pages are `pages/ganache-torte.html` and `pages/sponge-card.html`.
"""

import re

from playwright.sync_api import Page, expect

from import_review import edit_line, line
from recipe_page import open_version
from test_import_with_variants import COCOA, SPONGE, WORDS_CHECKED, card, import_and_read

ID = '[0-9a-f-]{36}'
VEGAN = 'Invented ganache (Vegan ganache)'


def make_ganache(server) -> tuple[str, str]:
    """A ganache of cream and its vegan variant, of coconut milk; their ids."""

    def post(path: str, body: dict) -> dict:
        created = server.api.post(path, json=body)
        assert created.status_code == 201, created.text
        return created.json()

    def of(name: str) -> dict:
        made = post('/api/ingredients', {'name': name})
        return {'quantity_text': '200', 'unit': 'g', 'ingredient_id': made['id']}

    body = {'title': 'Invented ganache', 'yield_quantity': 200, 'yield_unit': 'g', 'lines': [of('Test cream')]}
    ganache = post('/api/recipes', body)
    swap = {'op': 'replace_line', 'line_id': ganache['lines'][0]['id'], 'line': of('Test coconut milk')}
    path = f'/api/recipes/{ganache["id"]}/variants'
    return ganache['id'], post(path, {'name': 'Vegan ganache', 'operations': [swap]})['id']


def expect_vegan_ganache(page: Page, amount: str, ganache: str, vegan: str) -> None:
    """The page's ganache line names the variant, opens on what is in it, and leads to it."""
    shown = page.locator('section.ingredients li.line').filter(has_text='Invented ganache')
    expect(shown).to_contain_text(f'{amount} {VEGAN}')
    shown.get_by_role('button', name=f'Show {VEGAN}').click()
    expect(shown).to_contain_text('test coconut milk')
    expect(shown).not_to_contain_text('test cream')
    page.get_by_role('link', name=VEGAN, exact=True).click()
    page.wait_for_url(re.compile(rf'/recipes/{ganache}/variants/{vegan}'))
    expect(page.get_by_role('heading', level=1)).to_have_text('Vegan ganache')


def test_a_variant_chosen_in_review_is_the_one_the_recipe_page_names_and_shows(page: Page, server):
    ganache, vegan = make_ganache(server)
    page.goto(f'{server.url}/imports')
    page.get_by_label('Address of the page').fill('https://recipes.example/ganache-torte')
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))

    # The recipe itself first, then its variant under it.
    covering = edit_line(page, 2)
    covering.get_by_placeholder('Search ingredients').fill('invented ganache')
    covering.get_by_role('option', name='Invented ganache (recipe)').click()
    covering.get_by_label('Variant of Invented ganache on line 2').select_option(label='Vegan ganache')
    covering.get_by_role('button', name='Done with line 2').click()
    expect(line(page, 2)).to_contain_text(VEGAN)
    # Kept for later, it is as it was left.
    page.get_by_role('button', name='Keep for later').click()
    expect(page.get_by_text('Progress saved')).to_be_visible()
    page.reload()
    expect(line(page, 2)).to_contain_text(VEGAN)
    page.get_by_role('button', name='Save recipe').click()

    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    expect_vegan_ganache(page, '1×', ganache, vegan)


def test_a_variant_chosen_in_an_imported_variants_changes_is_named_on_its_page(page: Page, start, tmp_path):
    server = import_and_read(page, start, tmp_path, SPONGE, COCOA)
    ganache, vegan = make_ganache(server)
    page.reload()  # the library's lists were read before the ganache was in it

    cocoa = card(page, 'Invented cocoa sponge')
    cocoa.get_by_role('button', name='Edit this variant').click()
    # The recipe's butter becomes the vegan ganache, found by the variant's name.
    cocoa.get_by_role('button', name=re.compile('^Change 100 g butter', re.IGNORECASE)).click()
    cocoa.get_by_role('button', name=re.compile('^Change the ingredient')).click()
    cocoa.get_by_placeholder('Search ingredients').fill('vegan ganache')
    cocoa.get_by_role('option', name=VEGAN, exact=True).click()
    expect(cocoa.get_by_label(re.compile('^Variant of Invented ganache'))).to_have_value(vegan)
    cocoa.get_by_role('button', name='Done editing').click()
    expect(cocoa).to_contain_text(f'Now: 100 g {VEGAN}')

    cocoa.get_by_label(WORDS_CHECKED).check()
    page.get_by_role('button', name='Save recipe and 1 variant').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    expect(page.locator('section.ingredients')).not_to_contain_text('Invented ganache')
    open_version(page, 'Invented cocoa sponge')
    expect_vegan_ganache(page, '100 g', ganache, vegan)
