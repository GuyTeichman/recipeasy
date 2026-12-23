"""Give a recipe another yield in the form, then read and scale it on the recipe page, in the browser (#258).

The cake is set up through the API (setting it up is not the flow under test). Expected amounts are worked out by
hand in comments.
"""

from playwright.sync_api import Page, expect

from recipe_page import set_scale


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
