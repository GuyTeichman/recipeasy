"""Scale through a sub-recipe, search, and export → import into a fresh library, in the browser (#222).

The library is set up through the API (setting it up is not the flow under test). Each flow is then driven through
the pages a cook uses, and checked by what the page shows. Expected amounts are worked out by hand in comments.
"""

import re

from playwright.sync_api import Page, expect

ID = '[0-9a-f-]{36}'


def layer_cake(api) -> dict:
    """Invented layer cake: 2 x genoise + 300 g of chantilly.

    Genoise (makes 1 sponge): flour 200 g, 4 duck eggs. Chantilly (makes 600 g): cream 500 g, icing sugar 100 g.
    """

    def ingredient(name, **fields):
        response = api.post('/api/ingredients', json={'name': name, **fields})
        assert response.status_code == 201, response.text
        return response.json()['id']

    def recipe(body):
        response = api.post('/api/recipes', json=body)
        assert response.status_code == 201, response.text
        return response.json()

    flour, egg = ingredient('Test cake flour'), ingredient('Test duck egg', measured_as='count')
    cream, sugar = ingredient('Test double cream'), ingredient('Test icing sugar', aliases=['zuckerstaub'])
    genoise = recipe(
        {
            'title': 'Invented genoise',
            'yield_quantity': 1,
            'yield_unit': 'sponge',
            'lines': [
                {'ingredient_id': flour, 'quantity_text': '200 g', 'unit': 'g'},
                {'ingredient_id': egg, 'quantity_text': '4', 'unit': None},
            ],
        }
    )
    chantilly = recipe(
        {
            'title': 'Invented chantilly',
            'yield_quantity': 600,
            'yield_unit': 'g',
            'lines': [
                {'ingredient_id': cream, 'quantity_text': '500 g', 'unit': 'g'},
                {'ingredient_id': sugar, 'quantity_text': '100 g', 'unit': 'g'},
            ],
        }
    )
    layer = recipe(
        {
            'title': 'Invented layer cake',
            'lines': [
                {'sub_recipe_id': genoise['id'], 'quantity_text': '2', 'unit': 'x'},
                {'sub_recipe_id': chantilly['id'], 'quantity_text': '300 g', 'unit': 'g'},
            ],
        }
    )
    return {'layer': layer, 'genoise': genoise, 'chantilly': chantilly}


def amounts(scope) -> list[str]:
    return scope.locator('li.line .amount').all_inner_texts()


def test_scaling_a_layer_cake_scales_inside_its_sub_recipes(page: Page, server):
    cake = layer_cake(server.api)
    page.goto(f'{server.url}/recipes/{cake["layer"]["id"]}')
    page.get_by_label('As entered').check()
    ingredients = page.locator('section.ingredients')
    expect(ingredients.locator('li.line .amount').first).to_have_text('2×')

    page.get_by_role('button', name='3×').click()

    # x3: 2× genoise → 6×; 300 g of chantilly → 900 g.
    expect(ingredients.locator('li.line .amount').first).to_have_text('6×')
    expect(ingredients.locator('li.line .amount').nth(1)).to_have_text('900 g')
    page.get_by_role('button', name='Show Invented genoise').click()
    page.get_by_role('button', name='Show Invented chantilly').click()
    # Inside: 6 sponges → flour 200 g x 6 = 1200 g, shown as 1.2 kg; eggs 4 x 6 = 24. 900 g of a 600 g chantilly is
    # 1.5 of it → cream 500 g x 1.5 = 750 g, sugar 100 g x 1.5 = 150 g.
    nested = ingredients.locator('li.line li.line')
    expect(nested).to_have_text(
        ['1.2 kg test cake flour', '24 test duck eggs', '750 g test double cream', '150 g test icing sugar']
    )
    expect(ingredients).to_contain_text('Makes 6 sponge · 6× the recipe')
    expect(ingredients).to_contain_text('Makes 900 g · 1.5× the recipe')
    # The scale is the page's: the stored recipes are untouched.
    stored = server.api.get(f'/api/recipes/{cake["genoise"]["id"]}').json()
    assert [line['quantity'] for line in stored['lines']] == [200, 4]


def test_search_finds_a_recipe_through_its_sub_recipes_ingredient_alias(page: Page, server):
    layer_cake(server.api)
    page.goto(f'{server.url}/search')
    page.get_by_placeholder('Search recipes, ingredients, steps…').fill('zuckerstaub')
    # The alias of the icing sugar: the chantilly holds it, and the layer cake through the chantilly.
    results = page.get_by_role('link', name=re.compile('^Invented'))
    expect(results).to_have_count(2)
    assert sorted(results.all_inner_texts()) == ['Invented chantilly', 'Invented layer cake']
    page.get_by_role('link', name='Invented layer cake').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented layer cake')


def test_an_export_imported_into_a_fresh_library_reads_and_scales_as_before(page: Page, start, tmp_path):
    first = start('first')
    cake = layer_cake(first.api)
    page.goto(f'{first.url}/settings')
    with page.expect_download() as download:
        page.get_by_role('link', name='Export everything').click()
    exported = tmp_path / 'export.zip'
    download.value.save_as(exported)

    fresh = start('fresh')
    page.goto(f'{fresh.url}/settings')
    page.once('dialog', lambda dialog: dialog.accept())
    page.locator('input[type=file][accept*="zip"]').set_input_files(exported)
    # Three recipes; the three of the seed's ingredients are counted with the catalogue, so only the start is checked.
    expect(page.get_by_role('status').filter(has_text='Imported')).to_contain_text('Imported 3 recipes, 0 variants')

    page.goto(f'{fresh.url}/recipes/{cake["layer"]["id"]}')
    page.get_by_label('As entered').check()
    page.get_by_role('button', name='2×').click()
    ingredients = page.locator('section.ingredients')
    # x2: 2× → 4×; 300 g → 600 g, the whole chantilly.
    expect(ingredients.locator('li.line .amount').first).to_have_text('4×')
    expect(ingredients.locator('li.line .amount').nth(1)).to_have_text('600 g')
    page.get_by_role('button', name='Show Invented chantilly').click()
    expect(ingredients.locator('li.line li.line')).to_have_text(['500 g test double cream', '100 g test icing sugar'])
