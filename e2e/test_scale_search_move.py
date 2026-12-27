"""Scale through a sub-recipe, search, and export → import into a fresh library, in the browser (#222); an export
refused for a missing photo (#358).

The library is set up through the API (setting it up is not the flow under test). Each flow is then driven through
the pages a cook uses, and checked by what the page shows. Expected amounts are worked out by hand in comments.
"""

import io
import re
import sqlite3

from PIL import Image
from playwright.sync_api import Page, expect

from recipe_page import set_scale, set_units

ID = '[0-9a-f-]{36}'


def layer_cake(api) -> dict:
    """Invented layer cake: 2 x genoise + 300 g of chantilly.

    Genoise (makes 1 sponge, in a tin): flour 200 g, 4 duck eggs; a step with nothing to check, then a timed one.
    Chantilly (makes 600 g): cream 500 g, icing sugar 100 g; one step with nothing to check.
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
            'tin_size': '20 cm round',
            'lines': [
                {'ingredient_id': flour, 'quantity_text': '200 g', 'unit': 'g'},
                {'ingredient_id': egg, 'quantity_text': '4', 'unit': None},
            ],
            'steps': [{'text': 'Fold the flour into the eggs.'}, {'text': 'Bake for twenty minutes.'}],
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
            'steps': [{'text': 'Whip to soft peaks.'}],
        }
    )
    layer = recipe(
        {
            'title': 'Invented layer cake',
            'lines': [
                {'sub_recipe_id': genoise['id'], 'quantity_text': '2', 'unit': 'x'},
                {'sub_recipe_id': chantilly['id'], 'quantity_text': '300 g', 'unit': 'g'},
            ],
            'steps': [{'text': 'Stack the sponges with the cream.'}, {'text': 'Chill overnight.'}],
        }
    )
    return {'layer': layer, 'genoise': genoise, 'chantilly': chantilly}


def amounts(scope) -> list[str]:
    return scope.locator('li.line .amount').all_inner_texts()


def test_scaling_a_layer_cake_scales_inside_its_sub_recipes(page: Page, server):
    cake = layer_cake(server.api)
    page.goto(f'{server.url}/recipes/{cake["layer"]["id"]}')
    set_units(page, 'As entered')
    ingredients = page.locator('section.ingredients')
    expect(ingredients.locator('li.line .amount').first).to_have_text('2×')

    set_scale(page, '3×')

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


def test_scaling_warns_only_where_there_is_something_to_check(page: Page, server):
    cake = layer_cake(server.api)
    page.goto(f'{server.url}/recipes/{cake["layer"]["id"]}')
    lines = page.locator('section.ingredients li.line:not(li.line li.line)')
    steps = page.locator('section.steps > ol > li')
    issue = 'Invented genoise: check the tin size and step 2 (times, heat or amounts)'
    # Unscaled, the cake is as written and so are its steps. It takes 2 genoises, whose tin and baking time are for 1;
    # and half a chantilly, whose one step reads the same at any scale.
    expect(lines.nth(0)).to_contain_text(issue)
    expect(lines.nth(1).locator('.flag')).to_have_count(0)
    expect(steps.locator('.flag')).to_have_count(0)
    expect(page.locator('.scaled-banner')).to_have_count(0)

    set_scale(page, '3×')

    expect(page.locator('.scaled-banner')).to_have_text(
        'Scaled to 3×: times, amounts and tin sizes written in the steps are not scaled.'
    )
    expect(steps.nth(0).locator('.flag')).to_have_count(0)
    expect(steps.nth(1).locator('.flag')).to_contain_text('Check times, heat and any amounts in this step')
    expect(lines.nth(0)).to_contain_text(issue)
    expect(lines.nth(1).locator('.flag')).to_have_count(0)

    # The issue leads to the genoise at the scale it is made here (3 x 2 = 6), with the same two things flagged.
    lines.nth(0).locator('.flag').get_by_role('link', name='Invented genoise').click()
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented genoise')
    expect(page.get_by_role('button', name='Scale: 6×')).to_be_visible()
    expect(page.locator('section.ingredients li.line .amount')).to_have_text(['1.2 kg', '24'])
    expect(page.locator('.scaled-banner .flag')).to_contain_text('Check the tin size for the new amount')
    expect(steps.nth(0).locator('.flag')).to_have_count(0)
    expect(steps.nth(1).locator('.flag')).to_have_count(1)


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
    # Three recipes and no variants (the ingredient count includes the seeded catalogue, so it is not checked).
    expect(page.get_by_role('status').filter(has_text='Imported')).to_contain_text('Imported 3 recipes, 0 variants')

    page.goto(f'{fresh.url}/recipes/{cake["layer"]["id"]}')
    set_units(page, 'As entered')
    set_scale(page, '2×')
    ingredients = page.locator('section.ingredients')
    # x2: 2× → 4×; 300 g → 600 g, the whole chantilly.
    expect(ingredients.locator('li.line .amount').first).to_have_text('4×')
    expect(ingredients.locator('li.line .amount').nth(1)).to_have_text('600 g')
    page.get_by_role('button', name='Show Invented chantilly').click()
    expect(ingredients.locator('li.line li.line')).to_have_text(['500 g test double cream', '100 g test icing sugar'])


def test_an_export_with_a_photo_missing_names_its_recipe_on_the_page_until_it_is_fixed(page: Page, server):
    # #358: the refusal is shown beside the button, not left on a raw error page or in the downloads list.
    tart = server.api.post('/api/recipes', json={'title': 'Invented plum tart'}).json()
    picture = io.BytesIO()
    Image.new('RGB', (60, 40), (120, 40, 90)).save(picture, 'PNG')
    stored = server.api.put(f'/api/recipes/{tart["id"]}/photo', files={'file': ('tart.png', picture.getvalue())})
    assert stored.status_code == 200, stored.text
    conn = sqlite3.connect(server.data_dir / 'recipeasy.db')
    try:
        path = conn.execute('SELECT photo FROM recipe WHERE id = ?', (tart['id'],)).fetchone()[0]
    finally:
        conn.close()
    (server.data_dir / path).unlink()  # lost from disk

    downloads = []
    page.on('download', downloads.append)
    page.goto(f'{server.url}/settings')
    page.get_by_role('link', name='Export everything').click()
    refusal = page.locator('.settings-row').filter(has_text='Export and import').get_by_role('alert')
    expect(refusal).to_contain_text(
        'Could not export: a photo is missing from the data folder, and an export without it could not be imported.'
    )
    expect(refusal.get_by_role('listitem')).to_have_text(['"Invented plum tart": the photo'])
    expect(refusal).to_contain_text('Copy it back from a backup, upload the photo again, or remove it')
    assert downloads == []

    # The line opens the recipe to fix; with its photo removed, the export downloads.
    refusal.get_by_role('link', name='"Invented plum tart": the photo').click()
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented plum tart')
    assert server.api.delete(f'/api/recipes/{tart["id"]}/photo').status_code == 204
    page.goto(f'{server.url}/settings')
    with page.expect_download() as download:
        page.get_by_role('link', name='Export everything').click()
    assert download.value.suggested_filename.startswith('recipeasy-export-')
    expect(page.get_by_role('alert')).to_have_count(0)
