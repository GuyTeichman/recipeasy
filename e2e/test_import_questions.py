"""Import a recipe a model reads → the review asks of three lines, and shows the others read → one is answered with one
tap, one by hand through its own inputs, one by setting an amount; a plain line is edited too → nothing is left to
answer → the original opens beside it as a sheet on a phone → save → the recipe page and the server hold what the cook
left (#376).

Every recipe is invented; the model is mocked at the `Extractor` (`serve_app.InventedModel`).
"""

import json
import re

from playwright.sync_api import Page, expect

from import_review import edit_line, line
from recipe_page import set_units

ID = '[0-9a-f-]{36}'
LINES = [
    '500 g zorbleberries',
    '300 g granulated sugar',
    '2-3 tbsp cornstarch',
    '100 g rolled oats',
    'lemon juice, half a cup',  # an amount that is there, and is not read as the line's
    '1 tsp vanilla extract',
    'salt',  # none is there: nothing to ask
]
TEXT = '\n'.join(['Invented berry slump', '', 'Ingredients', *LINES, '', 'Method', 'Simmer the berries, then bake.'])
SLUMP = {
    'kind': 'recipe',
    'variant_of': None,
    'title': 'Invented berry slump',
    'description': None,
    'yield_text': None,
    'servings_text': None,
    'work_time_min': None,
    'total_time_min': None,
    'tin_size': None,
    'ingredient_groups': [{'label': None, 'lines': LINES}],
    'steps': ['Simmer the berries, then bake.'],
    'notes': None,
    'changes': [],
    'starts_before_document': False,
    'continues_after_document': False,
    'unsure': [],
    'step_uses': [],
}


def test_a_cook_answers_what_the_review_asks_and_saves_what_it_shows(page: Page, start, tmp_path):
    reply = tmp_path / 'reply.json'
    reply.write_text(json.dumps({'recipes': [SLUMP], 'source_language': None}), encoding='utf-8')
    server = start(model_reply=reply)
    page.goto(f'{server.url}/imports')
    page.get_by_label('Typed text').check()
    page.get_by_label('The recipe').fill(TEXT)
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    page.once('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='Read again with the local model').click()

    # Three of the seven lines are asked about. A model's draft is medium throughout: that alone marks nothing.
    summary = page.get_by_role('region', name='What needs you')
    count = summary.get_by_role('status')
    expect(summary).to_contain_text(
        'Read by qwen2.5vl:7b on this PC: compare the rest with the original.', timeout=20_000
    )
    expect(count).to_have_text('3 things need you')
    expect(summary.get_by_role('link')).to_have_text(
        [
            '1 ingredient to pick: zorbleberries',
            '1 amount to check: Cornstarch',
            '1 line with an unread amount: Lemon juice',
        ]
    )
    expect(page.get_by_role('img', name='Worth a look')).to_have_count(0)
    for number, read in ((2, '300 gGranulated sugar'), (4, '100 gRolled oats'), (6, '1 tspVanilla extract')):
        expect(line(page, number)).to_contain_text(read)
    expect(line(page, 7).get_by_role('button')).to_have_text(['Edit'])

    # A link leads to its line; the range is answered with one tap.
    address = page.url
    summary.get_by_role('link', name='Cornstarch').click()
    starch = line(page, 3)
    expect(starch).to_be_focused()
    expect(starch).to_be_in_viewport()
    assert page.url == address
    expect(starch).to_contain_text('The original says 2-3 tbsp cornstarch.')
    starch.get_by_role('button', name='Use 2').click()
    expect(starch).to_contain_text('2 tbspCornstarch')
    expect(starch.get_by_role('button', name='Edit line 3: Cornstarch')).to_be_focused()
    expect(count).to_have_text('2 things need you')

    # None of the answers offered is right for the berries: the cook reads the original and types it.
    berries = edit_line(page, 1)
    expect(berries.get_by_role('combobox', name='Ingredient')).to_be_focused()
    expect(berries.get_by_role('group', name='The original').locator('mark')).to_have_text('500 g zorbleberries')
    berries.get_by_role('combobox', name='Ingredient').fill('Invented zorbleberry')
    berries.get_by_role('option', name='Create “Invented zorbleberry” as a new ingredient').click()
    berries.get_by_label('Amount').fill('450 g')
    berries.get_by_role('button', name='Done with line 1').click()
    expect(berries).to_contain_text('450 gInvented zorbleberry')
    expect(count).to_have_text('1 thing needs you')

    # A plain line, by the same inputs: changed and done with, put back as it was read, and changed for good.
    oats = edit_line(page, 4)
    oats.get_by_label('Amount').fill('999 g')
    oats.get_by_role('button', name='Done with line 4').click()
    expect(oats).to_contain_text('999 gRolled oats')
    edit_line(page, 4).get_by_role('button', name='Back to what was read').click()
    expect(oats).to_contain_text('100 gRolled oats')
    edit_line(page, 4).get_by_label('Amount').fill('120 g')
    oats.get_by_role('button', name='Done with line 4').click()
    expect(oats).to_contain_text('120 gRolled oats')

    lemon = line(page, 5)
    lemon.get_by_role('button', name='Set an amount').click()
    expect(lemon.get_by_label('Amount')).to_be_focused()

    # The original over the page, at the line being worked on; nothing typed is lost by looking.
    place = page.evaluate('[scrollY, document.body.getBoundingClientRect().width]')

    # As a finger does: `click()` scrolls first, and the bar the button is in stays put however far that goes.
    # "Show source" is in "More actions" (#485); moving in it with the keys scrolls nothing either.
    def tap(target):
        box = target.bounding_box()
        page.mouse.click(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)

    tap(page.get_by_role('button', name='More actions'))
    for key in ('ArrowDown', 'End', 'Home', 'ArrowUp'):
        page.keyboard.press(key)
    assert page.evaluate('[scrollY, document.body.getBoundingClientRect().width]') == place
    tap(page.get_by_role('menuitem', name='Show source'))
    sheet = page.get_by_role('dialog', name='Original')
    expect(sheet.get_by_role('button', name='Close')).to_be_focused()
    expect(sheet.locator('mark')).to_have_text('lemon juice, half a cup')
    expect(sheet.locator('mark')).to_be_in_viewport()
    # The page behind stays where it is, however the sheet's own end is scrolled past.
    page.mouse.move(195, 40)
    page.mouse.wheel(0, 600)
    # On purpose a fixed wait: what is checked is that the page does not scroll, and what did not scroll gives no sign
    # to wait for (`mouse.wheel` does not wait for the scroll it causes, which follows within a few frames).
    page.wait_for_timeout(300)
    assert page.evaluate('[scrollY, document.body.getBoundingClientRect().width]') == place
    page.keyboard.press('Escape')
    expect(sheet).to_have_count(0)
    assert page.evaluate('[scrollY, document.body.getBoundingClientRect().width]') == place
    expect(page.get_by_role('button', name='More actions')).to_be_focused()

    lemon.get_by_label('Amount').fill('30 ml')
    lemon.get_by_role('button', name='Done with line 5').click()
    expect(count).to_have_text('Nothing left to answer')
    assert page.evaluate('document.documentElement.scrollWidth') == 390

    page.get_by_role('button', name='Save recipe').click()
    # The zorbleberry was created here: its details are offered, and left for later (#532).
    page.get_by_role('button', name='Skip, open the recipe').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented berry slump')
    set_units(page, 'As entered')
    shown = page.locator('section.ingredients li.line')
    expect(shown).to_have_count(7)
    for index, (amount, name) in enumerate(
        [
            ('450 g', 'zorbleberry'),
            ('300 g', 'sugar'),
            ('2 tbsp', 'cornstarch'),
            ('120 g', 'oats'),
            ('30 ml', 'lemon juice'),
            ('1 tsp', 'vanilla'),
            ('', 'salt'),
        ]
    ):
        expect(shown.nth(index)).to_contain_text(amount)
        expect(shown.nth(index)).to_contain_text(name, ignore_case=True)

    recipe_id = page.url.rsplit('/', 1)[-1].split('?')[0]
    stored = server.api.get(f'/api/recipes/{recipe_id}').json()['lines']
    # An unqualified spoon is the US one, in the unit table and so here.
    assert [(item['quantity'], item['unit']) for item in stored] == [
        (450, 'g'),
        (300, 'g'),
        (2, 'us_tbsp'),
        (120, 'g'),
        (30, 'ml'),
        (1, 'us_tsp'),
        (None, None),
    ]
    named = {item['id']: item['name'] for item in server.api.get('/api/ingredients').json()}
    assert named[stored[0]['ingredient_id']] == 'Invented zorbleberry'
    assert server.api.get('/api/imports').json() == []


def test_what_was_kept_as_it_is_is_not_asked_again_and_save_still_refuses_what_was_not_read(page: Page, server):
    page.goto(f'{server.url}/imports')
    page.get_by_label('Typed text').check()
    page.get_by_label('The recipe').fill(TEXT.replace('\n\nMethod', '\n1 cup plus 2 tbsp whole milk\n\nMethod'))
    page.get_by_role('button', name='Import', exact=True).click()
    count = page.get_by_role('region', name='What needs you').get_by_role('status')
    expect(count).to_have_text('4 things need you')
    # Our rules read loose text by its looks: that much is said, never that all of it is as written.
    expect(page.get_by_role('region', name='What needs you')).to_contain_text(
        'Read from the text by rules: compare the rest with the original.'
    )

    # Nothing is saved while a line has no ingredient; focus goes to why.
    page.get_by_role('button', name='Save recipe').click()
    why = line(page, 1).get_by_text('Choose an ingredient or recipe.')
    expect(why).to_be_focused()

    line(page, 3).get_by_role('button', name='Keep the range').click()
    line(page, 5).get_by_role('button', name='Leave it without an amount').click()
    # Not read at all: once its ingredient is picked, what is left is an amount with no text to keep.
    milk = line(page, 8)
    milk.get_by_role('button', name='Fill it in').click()
    milk.get_by_role('combobox', name='Ingredient').fill('whole milk')
    milk.get_by_role('option', name='Whole milk').first.click()
    milk.get_by_role('button', name='Done with line 8').click()
    expect(milk).to_contain_text('Left as it is, it is saved with no amount.')
    milk.get_by_role('button', name='Leave it without an amount').click()
    expect(count).to_have_text('1 thing needs you')
    page.get_by_role('button', name='Save draft').click()
    expect(page.get_by_text('Draft saved')).to_be_visible()
    page.reload()
    expect(count).to_have_text('1 thing needs you')

    line(page, 1).get_by_role('button', name='Create “Zorbleberries”…').click()
    line(page, 1).get_by_role('button', name='Create', exact=True).click()
    expect(count).to_have_text('Nothing left to answer')
    page.get_by_role('button', name='Save recipe').click()
    page.get_by_role('button', name='Skip, open the recipe').click()
    expect(page.get_by_role('heading', level=1, name='Invented berry slump')).to_be_visible()
    [summary] = server.api.get('/api/recipes').json()
    stored = server.api.get(f'/api/recipes/{summary["id"]}').json()['lines']
    # The range is kept as written, counted at its high end; the lines left without an amount have none.
    assert (stored[2]['quantity_text'], stored[2]['quantity']) == ('2-3 tbsp', 3)
    assert (stored[4]['quantity_text'], stored[4]['quantity']) == (None, None)
    assert (stored[7]['quantity_text'], stored[7]['quantity']) == (None, None)


def test_a_new_ingredient_is_created_by_the_name_the_cook_sees_without_its_measure(page: Page, server):
    # A line whose measure the rules cannot read keeps it in its name (#384): the name proposed leaves it out, and
    # nothing is created until the cook has seen that name and confirmed it. With a number, "heaped" is read past.
    page.goto(f'{server.url}/imports')
    page.get_by_label('Typed text').check()
    page.get_by_label('The recipe').fill(
        'Invented glimmer biscuits\n\nIngredients\nHeaped tbsp glimmer sugar\n1 heaped tbsp rolled oats'
        '\n\nMethod\nBake.'
    )
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    sugar = line(page, 1)
    expect(sugar).to_contain_text('matches nothing in your ingredients')
    before = {item['name'] for item in server.api.get('/api/ingredients').json()}

    sugar.get_by_role('button', name='Create “Glimmer sugar”…').click()
    name = sugar.get_by_role('textbox', name='New ingredient’s name')
    expect(name).to_be_focused()
    expect(name).to_have_value('Glimmer sugar')
    name.press('Escape')
    expect(name).to_have_count(0)
    expect(sugar.get_by_role('button', name='Create “Glimmer sugar”…')).to_be_focused()
    assert {item['name'] for item in server.api.get('/api/ingredients').json()} == before

    sugar.get_by_role('button', name='Create “Glimmer sugar”…').click()
    name.press('Enter')  # as proposed
    expect(sugar).not_to_contain_text('matches nothing in your ingredients')
    page.get_by_role('button', name='Save recipe').click()

    # Saved, and the review goes on to its one new ingredient (#532): nothing is known of it yet.
    page.wait_for_url(re.compile(rf'/imports/{ID}/new-ingredients$'))
    expect(page.get_by_role('heading', level=1)).to_have_text('New ingredients')
    expect(page.get_by_text(re.compile('^Saved as'))).to_have_text(
        'Saved as Invented glimmer biscuits. Filling this in is optional. '
        'Left empty, the recipe’s diet tags read “unknown”.'
    )
    created = [item for item in server.api.get('/api/ingredients').json() if item['name'] not in before]
    assert [(item['name'], item['aliases']) for item in created] == [('Glimmer sugar', [])]
    card = page.get_by_role('listitem', name=re.compile('^Glimmer sugar'))
    # Category first; the sugars fill in their seven animal and religious flags no (curated_catalogue.py).
    card.get_by_label('Category').select_option(label='Sugars and syrups')
    expect(card.get_by_text('Filled in from the category: check and change if needed.')).to_be_visible()
    expect(card.locator('summary')).to_have_text('14 more flags · 7 filled in, 7 unknown')
    for flag in ('Gluten', 'Dairy', 'Egg'):
        group = card.get_by_role('group', name=flag, exact=True)
        expect(group.get_by_role('radio', name='Unknown')).to_be_checked()
        group.get_by_role('radio', name='No', exact=True).check()
    page.get_by_role('button', name='Save details').click()

    # The recipe page, its diet tags worked out again from what was recorded: no meat, fish, dairy or egg in the
    # sugar or the oats, so vegetarian, dairy free and egg free. Whether the sugar is animal-derived (bone char) was
    # left unknown, so vegan stays unknown (rule 7).
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    expect(page.get_by_role('heading', level=1, name='Invented glimmer biscuits')).to_be_visible()
    diet = page.get_by_role('region', name='Diet and allergens')
    diet.get_by_role('button', name='Details').click()
    tags = diet.get_by_role('list', name='Diet and allergen tags')
    for tag, value in (('Vegetarian', 'yes'), ('Dairy free', 'yes'), ('Egg free', 'yes'), ('Vegan', 'unknown')):
        expect(tags.get_by_text(re.compile(f'^. ?{tag}'))).to_contain_text(value)
    stored_sugar = server.api.get(f'/api/ingredients/{created[0]["id"]}').json()
    assert stored_sugar['category_id'] == 'ffef0445-c881-4c02-87a3-36cfda93b6dc'
    filled = ('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'alcohol', 'not_kosher', 'not_halal')
    assert stored_sugar['flags'] == dict.fromkeys((*filled, 'gluten', 'dairy', 'egg'), False)

    [summary] = server.api.get('/api/recipes').json()
    stored = server.api.get(f'/api/recipes/{summary["id"]}').json()['lines']
    assert stored[0]['ingredient_id'] == created[0]['id']
    oats = stored[1]
    assert (oats['quantity_text'], oats['quantity'], oats['unit'], oats['prep_note']) == (
        '1 tbsp',
        1,
        'us_tbsp',
        'heaped',
    )
    assert named_ingredient(server, oats['ingredient_id']) == 'Rolled oats'


def named_ingredient(server, ingredient_id: str) -> str:
    return {item['id']: item['name'] for item in server.api.get('/api/ingredients').json()}[ingredient_id]
