"""Picking a category fills in the flags it implies (#233): from the ingredient form, through the save, read back.

The curated Dairy category implies dairy and animal-derived yes, and no for meat, fish, shellfish, egg, alcohol,
not kosher and not halal (`CATEGORY_FLAGS['dairy']`, under best-case semantics). The form fills those in where still
unknown, for the cook to check; the cook's own choice is kept, and the server stores exactly what the form sent.
"""

from playwright.sync_api import Page, expect

DAIRY = {
    'dairy': True,
    'animal_derived': True,
    'meat': False,
    'fish': False,
    'shellfish': False,
    'egg': False,
    'alcohol': False,
    'not_kosher': False,
    'not_halal': False,
}


def test_picking_dairy_fills_its_flags_and_the_save_stores_them(page: Page, server):
    page.goto(f'{server.url}/ingredients/new')
    page.get_by_role('textbox', name='Name', exact=True).fill('Test kefir')
    # The cook says gluten is no, and sets alcohol back to unknown on purpose: the category changes neither.
    flag = lambda name, value: page.get_by_role('group', name=name, exact=True).get_by_role(  # noqa: E731
        'radio', name=value, exact=True
    )
    flag('Gluten', 'No').check()
    flag('Alcohol', 'Yes').check()
    flag('Alcohol', 'Unknown').check()
    page.get_by_label('Category').select_option(label='Dairy')
    expect(page.get_by_text('Filled in from the category: check and change if needed.')).to_be_visible()
    expect(flag('Dairy', 'Yes')).to_be_checked()
    expect(flag('Meat', 'No')).to_be_checked()
    expect(flag('Alcohol', 'Unknown')).to_be_checked()
    page.get_by_role('button', name='Create ingredient').click()
    expect(page.get_by_text('Ingredient created.')).to_be_visible()

    found = server.api.get('/api/ingredients/lookup', params={'name': 'Test kefir'}).json()
    assert found['flags'] == {key: value for key, value in DAIRY.items() if key != 'alcohol'} | {'gluten': False}
    dairy = next(c for c in server.api.get('/api/ingredient-categories').json() if c['name'] == 'Dairy')
    assert found['category_id'] == dairy['id']
