"""Create a recipe → add a variant in the app → the Recipes page lists both → open the variant → its own name (#283).

The variant is made through its form, as the cook makes one, so the list reads the resolved row that save wrote. The
list must show the variant under its own name with "Variant of" its base, and its page must head itself with that
name alone, linking back to the base.
"""

import re

from playwright.sync_api import Page, expect

ID = '[0-9a-f-]{36}'
VARIANT_PAGE = re.compile(rf'/recipes/{ID}/variants/{ID}(\?.*)?$')


def test_a_new_variant_is_listed_beside_its_base_and_its_page_goes_by_its_own_name(page: Page, server):
    created = server.api.post(
        '/api/recipes', json={'title': 'Invented vanilla ice cream', 'lines': [], 'steps': [{'text': 'Churn.'}]}
    )
    assert created.status_code == 201, created.text
    base = created.json()

    page.goto(f'{server.url}/recipes/{base["id"]}/variants/new')
    page.get_by_label('Variant name').fill('Invented pandan ice cream')
    page.get_by_role('button', name='Save variant').click()
    page.wait_for_url(VARIANT_PAGE)
    variant_path = page.url.removeprefix(server.url).split('?')[0]

    page.get_by_role('link', name='Recipes', exact=True).click()
    # The List view (Shelves is the default since #285).
    page.get_by_role('navigation', name='View').get_by_role('link', name='List').click()
    entries = page.locator('.recipe-list > li')
    # By name: "Invented pandan …" before "Invented vanilla …", the variant beside the recipes, not under its base.
    expect(entries).to_have_count(2)
    expect(entries.nth(0)).to_contain_text('Invented pandan ice cream')
    expect(entries.nth(0)).to_contain_text('Variant of Invented vanilla ice cream')
    expect(entries.nth(1)).to_contain_text('Invented vanilla ice cream')
    expect(entries.nth(1)).not_to_contain_text('Variant of')

    entries.nth(0).get_by_role('link').click()
    page.wait_for_url(VARIANT_PAGE)
    assert page.url.removeprefix(server.url).split('?')[0] == variant_path
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented pandan ice cream')
    variant_of = page.get_by_role('navigation', name='Base recipe and variants')
    expect(variant_of).to_contain_text('a variant of Invented vanilla ice cream')
    variant_of.get_by_role('link', name='Invented vanilla ice cream').click()
    page.wait_for_url(f'{server.url}/recipes/{base["id"]}')
    # A title and a step alone: no card about it, empty but for its heading.
    expect(page.get_by_role('region', name='Method')).to_be_visible()
    expect(page.get_by_role('heading', name='About this recipe')).to_have_count(0)
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented vanilla ice cream')
