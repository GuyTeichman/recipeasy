"""Give a recipe another yield in the form, then read and scale it and its shopping lists, in the browser (#258, #342).

The cake is set up through the API (setting it up is not the flow under test). Expected amounts are worked out by
hand in comments.
"""

from playwright.sync_api import Page, expect

from recipe_page import add_to_list, choose, open_list, set_scale


def test_another_yield_is_added_in_the_form_shown_and_scaled(page: Page, server):
    flour = server.api.post('/api/ingredients', json={'name': 'Test cake flour'}).json()['id']
    response = server.api.post(
        '/api/recipes',
        json={
            'title': 'Invented brown-butter cake',
            'yield_quantity': 2,
            'yield_unit': 'layers',
            'tin_size': '8″ round',
            'lines': [{'ingredient_id': flour, 'quantity_text': '300 g', 'unit': 'g'}],
        },
    )
    assert response.status_code == 201, response.text
    cake = response.json()

    page.goto(f'{server.url}/recipes/{cake["id"]}/edit')
    page.get_by_role('button', name='+ another yield').click()
    row = page.get_by_role('group', name='Other yield 1')
    row.get_by_label('Or makes').fill('18')
    row.get_by_label('Unit').fill('cupcakes')
    row.get_by_label('Tin (optional)').fill('muffin tin')
    page.get_by_role('button', name='Save changes').click()

    makes = page.locator('.yields')
    expect(makes).to_have_text('2 layers (8″ round) · or 18 cupcakes (muffin tin)')

    # To 36 cupcakes: 36 / 18 = 2× the batch, so 4 layers and 300 g x 2 = 600 g of flour.
    set_scale(page, 'To a yield…')
    page.get_by_role('combobox', name='Yield unit').select_option(label='cupcakes')
    page.get_by_role('textbox', name='Makes').fill('36')
    expect(page).to_have_url(f'{server.url}/recipes/{cake["id"]}?yield=36&yield_unit=cupcakes')
    expect(makes.locator('.yield').first).to_contain_text('4 layers (8″ round)')
    expect(makes.locator('.yield').nth(1)).to_contain_text('or 36 cupcakes (muffin tin)')
    expect(page.locator('section.ingredients li.line .amount').first).to_have_text('600 g')
    # Both tins are to check at a new size; 36 is a whole number of cupcakes.
    expect(makes.locator('.yield').nth(1)).to_contain_text('Check the tin size for the new amount')
    expect(makes.locator('.yield').nth(1)).not_to_contain_text('Not a whole number')

    # Its shopping list opens at the same target, with the same yields to choose from: 600 g of flour again.
    choose(page, 'Shopping list for this recipe')
    flour_row = page.locator('.shopping-row label', has_text='Test cake flour')
    expect(flour_row).to_contain_text('600 g')
    page.get_by_text('Scale and units').click()
    yield_unit = page.get_by_role('combobox', name='Yield unit')
    expect(yield_unit.locator('option')).to_have_text(['layers', 'cupcakes'])
    expect(yield_unit.locator('option:checked')).to_have_text('cupcakes')
    # 45 cupcakes are 45 / 18 = 2.5x the batch: 300 g x 2.5 = 750 g, on the list and on the recipe page alike.
    page.get_by_role('textbox', name='Makes').fill('45')
    expect(flour_row).to_contain_text('750 g')
    page.get_by_role('link', name='Back to the recipe').click()
    expect(page.locator('section.ingredients li.line .amount').first).to_have_text('750 g')

    # Onto the list across recipes at that target, where 9 cupcakes are half a batch: 150 g, there after a reload too.
    add_to_list(page)
    open_list(page)
    expect(flour_row).to_contain_text('750 g')
    page.get_by_text('Recipes, scales and units').click()
    page.get_by_text('Scale: makes 45 cupcakes (2.5×)').click()
    page.get_by_role('textbox', name='Makes').fill('9')
    expect(flour_row).to_contain_text('150 g')
    page.reload()
    expect(flour_row).to_contain_text('150 g')
    page.get_by_text('Recipes, scales and units').click()
    expect(page.get_by_text('Scale: makes 9 cupcakes (0.5×)')).to_be_visible()
