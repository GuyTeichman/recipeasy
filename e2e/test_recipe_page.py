"""The recipe page on a phone (#374, #338, #345): the ingredients near the top, and everything else still in reach.

A cake with a photo, eggs and two variants, one of which swaps its butter for oil: open its photo, go to that
variant and back, scale it to a typed factor and to a yield, change the units, and read its diet card.
"""

import re

from playwright.sync_api import Page, expect
from recipeasy.domain.derived_tags import FLAG_KEYS
from recipeasy.seed_data import loaf_photo

from recipe_page import open_version, set_scale, set_units


def make_cake(api) -> dict:
    """The invented cake: every ingredient's flags recorded, so nothing about it is unknown."""

    def ingredient(name: str, *flags: str, **fields) -> str:
        body = {'name': name, 'flags': {key: key in flags for key in FLAG_KEYS}, **fields}
        response = api.post('/api/ingredients', json=body)
        assert response.status_code == 201, response.text
        return response.json()['id']

    def line(ingredient_id: str, quantity: float, unit: str | None, **fields) -> dict:
        text = f'{quantity:g} {unit}' if unit else f'{quantity:g}'
        return {
            'ingredient_id': ingredient_id,
            'quantity': quantity,
            'unit': unit,
            'quantity_text': text,
            **fields,
        }

    butter = ingredient('Test butter', 'dairy', 'animal_derived')
    oil = ingredient('Test oil')
    egg = ingredient(
        'Test egg',
        'egg',
        'animal_derived',
        measured_as='count',
        default_item_size='l',
        regional_item_weights={'eu': {'l': {'weight_g': 60}}, 'us': {'l': {'weight_g': 50}}},
    )
    flour = ingredient('Test plain flour', 'gluten', 'chametz')
    response = api.post(
        '/api/recipes',
        json={
            'title': 'Invented brown butter pound cake',
            'description': 'Close-crumbed and nutty.',
            'region': 'eu',
            'yield_quantity': 12,
            'yield_unit': 'slices',
            'total_time_s': 4800,
            'lines': [line(butter, 200, 'g'), line(egg, 4, None, item_size='l'), line(flour, 240, 'g')],
            'steps': [{'text': 'Mix.'}, {'text': 'Bake.'}],
        },
    )
    assert response.status_code == 201, response.text
    cake = response.json()
    photo = api.put(f'/api/recipes/{cake["id"]}/photo', files={'file': ('p.jpg', loaf_photo(), 'image/jpeg')})
    assert photo.status_code == 200, photo.text
    butter_line, _, flour_line = (item['id'] for item in cake['lines'])
    for name, operation in (
        ('With oil', {'op': 'replace_line', 'line_id': butter_line, 'line': line(oil, 160, 'g')}),
        ('Less flour', {'op': 'rescale_line', 'line_id': flour_line, 'factor': 0.75}),
    ):
        created = api.post(f'/api/recipes/{cake["id"]}/variants', json={'name': name, 'operations': [operation]})
        assert created.status_code == 201, created.text
    return cake


def test_cooking_from_a_phone(page: Page, server):
    cake = make_cake(server.api)
    page.goto(f'{server.url}/recipes/{cake["id"]}')
    amounts = page.locator('section.ingredients li.line .amount')
    expect(amounts).to_have_text(['200 g', '4', '240 g'])
    card = page.get_by_role('region', name='Diet and allergens')
    contains = card.locator('p').filter(has_text='Contains:')
    expect(contains).to_have_text('Contains: gluten, dairy, egg')
    # The first ingredient is within the first 1¼ screens (it was two screens down).
    assert amounts.first.bounding_box()['y'] < 1.25 * 844
    assert page.evaluate('document.documentElement.scrollWidth') == 390  # no sideways scroll

    expect(page.get_by_role('region', name='About this recipe')).to_contain_text('Egg sizes read as EU/UK.')

    # The photo, large and back: focus returns to the thumbnail, in a real browser too.
    thumbnail = page.get_by_role('button', name=re.compile('^Enlarge'))
    thumbnail.click()
    photo = page.get_by_role('dialog', name=re.compile('^Photo of'))
    expect(photo.get_by_role('button', name='Close')).to_be_focused()
    page.keyboard.press('Escape')
    expect(photo).to_have_count(0)
    expect(thumbnail).to_be_focused()

    # The variant with oil says what it changes, and its tags are its own: no dairy (#338).
    variants = page.get_by_role('navigation', name='Original and variants')
    variants.get_by_role('button', name='2 variants').click()
    expect(variants.get_by_role('listitem').filter(has_text='With oil')).to_contain_text('Dairy free · 1 change')
    variants.get_by_role('link', name='With oil', exact=True).click()
    expect(page.get_by_role('heading', level=1)).to_have_text('With oil')
    expect(amounts).to_have_text(['160 g', '4', '240 g'])
    expect(contains).to_have_text('Contains: gluten, egg')
    open_version(page, 'Original')
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented brown butter pound cake')
    expect(contains).to_have_text('Contains: gluten, dairy, egg')

    # 0.75 of it: 150 g butter, 3 eggs, 180 g flour. Focus stays where the cook types.
    set_scale(page, 'Other…')
    factor = page.get_by_role('textbox', name='Factor')
    expect(factor).to_be_focused()
    factor.fill('0.75')
    expect(amounts).to_have_text(['150 g', '3', '180 g'])
    expect(factor).to_be_focused()
    page.get_by_role('button', name='Done').click()
    expect(page.get_by_role('button', name='Scale: 0.75×')).to_be_focused()

    # To 18 of its 12 slices, 1½ times: 300 g butter, 6 eggs, 360 g flour.
    set_scale(page, 'To a yield…')
    page.get_by_role('textbox', name='Makes').fill('18')
    expect(amounts).to_have_text(['300 g', '6', '360 g'])
    expect(page.get_by_role('button', name='Scale: to 18 slices')).to_be_visible()
    page.keyboard.press('Enter')
    expect(page).to_have_url(re.compile(r'\?yield=18$'))

    # Imperial: 300 g / 28.35 = 10.6 oz.
    set_units(page, 'Imperial')
    expect(amounts.first).to_contain_text('oz')

    # Every tag with its state, the ones the short card leaves out too.
    card.get_by_role('button', name='Details').click()
    tags = card.get_by_role('list', name='Diet and allergen tags')
    expect(tags.get_by_text(re.compile('^. ?Pescatarian'))).to_contain_text('yes')
    expect(tags.get_by_text(re.compile('^. ?Vegan'))).to_contain_text('no')

    # The ingredients' own pages are in the settings, no longer in the top bar.
    expect(page.get_by_role('banner').get_by_role('link', name='Ingredients')).to_have_count(0)
    page.get_by_role('button', name='Settings', exact=True).click()
    page.get_by_role('menuitem', name='Settings').click()
    page.get_by_role('link', name='Open the ingredients').click()
    expect(page.get_by_role('heading', level=1)).to_have_text('Ingredients')


def test_what_the_recipe_says_of_an_egg_translated_for_the_kitchen_by_tap_and_keyboard(page: Page, server):
    """A US recipe's 6 large eggs in an EU kitchen (#345): 6 x 50 g = 300 g, which is 5 EU large of 60 g exactly.

    Shown as the kitchen's own in the flow chart, and what the recipe says is a tap (or Enter) away, not a hover.
    """
    api = server.api
    egg = api.post(
        '/api/ingredients',
        json={
            'name': 'Test egg',
            'measured_as': 'count',
            'default_item_size': 'l',
            'regional_item_weights': {'eu': {'l': {'weight_g': 60}}, 'us': {'l': {'weight_g': 50}}},
        },
    )
    assert egg.status_code == 201, egg.text
    line = {'ingredient_id': egg.json()['id'], 'quantity': 6, 'unit': None, 'quantity_text': '6', 'item_size': 'l'}
    response = api.post(
        '/api/recipes',
        json={
            'title': 'Invented six-egg custard',
            'region': 'us',
            'lines': [line],
            'steps': [{'text': 'Whisk the eggs.', 'input_lines': [0]}],
        },
    )
    assert response.status_code == 201, response.text
    assert api.put('/api/settings/kitchen-region', json={'region': 'eu'}).status_code == 200

    page.goto(f'{server.url}/recipes/{response.json()["id"]}?view=chart')
    row = page.get_by_role('rowheader')
    expect(row).to_have_text('≈ 5 large test eggs (300 g)')
    amount = row.get_by_role('button', name='≈ 5 large')
    expect(amount).to_have_attribute('aria-expanded', 'false')
    amount.click()  # a tap: a phone has no hover
    expect(row).to_contain_text('Recipe says: 6 large (US) test eggs')
    # And by keyboard: Enter on the focused amount folds it away again.
    amount.focus()
    page.keyboard.press('Enter')
    expect(amount).to_have_attribute('aria-expanded', 'false')
    expect(row).not_to_contain_text('Recipe says')
