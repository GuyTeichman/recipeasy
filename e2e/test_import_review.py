"""Import a page → review → edit an amount → accept a step's inputs → save → the recipe page shows both (#222, #484).

The cook also takes the article's introduction for the description, over the recipe data's own (#311).

On the way the amount is saved as a draft, read back after a reload, and a slip after it discarded (#485).

The flow behind #222: the parser, the review form and the read endpoint each passed their own tests while an edited
amount could save a different number. Here the real form reads the real draft, and the cook's typing goes to the
real server. The step inputs the rules suggest (#484) are used only once the cook accepts them, with one press. The
page is `pages/almond-shortcake.html`, served by `serve_app.py` in place of the internet.
"""

import re

from playwright.sync_api import Page, expect

from import_review import edit_line, line
from recipe_page import set_units

ID = '[0-9a-f-]{36}'
# The article's introduction on the page, its two paragraphs.
INTRO_FIRST = (
    'This shortcake began as a way to use up a bag of ground almonds, and has been on our table every Sunday since.'
)
INTRO_SECOND = 'It keeps for four days in a tin, and the almond flavour deepens by the second.'


def test_an_amount_edited_in_review_is_the_amount_the_recipe_page_shows(page: Page, server):
    page.goto(f'{server.url}/imports')
    page.get_by_label('Address of the page').fill('https://recipes.example/almond-shortcake')
    page.get_by_role('button', name='Import', exact=True).click()

    # The review: three lines read from the page, each matched in the seeded catalogue.
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    expect(line(page, 1)).to_contain_text('225 g')
    expect(line(page, 3)).to_contain_text('250 g')
    # The recipe data's description, with the article's introduction offered beside it: its byline and
    # newsletter prompt left out. Taken, it is the description, and the data's is offered back.
    description = page.get_by_label('Description')
    expect(description).to_have_value('A buttery almond shortcake.')
    page.get_by_role('button', name='Use the article’s introduction').click()
    expect(description).to_have_value(f'{INTRO_FIRST}\n\n{INTRO_SECOND}')
    expect(page.get_by_role('button', name='Use the recipe data’s description')).to_be_visible()
    butter = edit_line(page, 1)
    expect(butter.get_by_label('Amount')).to_have_value('225 g')
    # The cook reads 240 g of butter on the page, not 225 g: an amount no other line has.
    butter.get_by_label('Amount').fill('240 g')

    # Step 1 creams the butter and beats in the eggs: both suggested, ticked but not used until accepted.
    # Above the method, the counter names every ingredient no step uses yet: all three.
    counter = page.locator('.unused-inputs')
    expect(counter).to_contain_text('3 ingredients no step uses yet')
    step1 = page.get_by_role('listitem', name='Step 1', exact=True)
    suggested = step1.get_by_role('group', name=re.compile('^Suggested'))
    expect(suggested.get_by_role('checkbox')).to_have_count(2)
    step1.get_by_role('button', name='Accept 2 suggestions for step 1').click()
    expect(suggested).to_have_count(0)
    own = step1.get_by_role('group', name='In this step')
    expect(own.get_by_role('checkbox', checked=True)).to_have_count(2)
    # The flour is left: step 2's suggestions are never accepted, so it uses nothing.
    expect(counter).to_contain_text('1 ingredient no step uses yet')
    expect(counter).to_contain_text('flour', ignore_case=True)

    # Saved as a draft (#485): nothing is left unsaved, and it is there after a reload.
    more = page.get_by_role('button', name='More actions')
    discard = page.get_by_role('menuitem', name=re.compile('^Discard changes'))
    more.click()
    expect(discard).to_have_attribute('aria-disabled', 'false')
    page.keyboard.press('Escape')
    expect(more).to_be_focused()
    page.get_by_role('button', name='Save draft').click()
    expect(page.get_by_text('Draft saved')).to_be_visible()
    more.click()
    expect(discard).to_have_attribute('aria-disabled', 'true')
    page.keyboard.press('Escape')
    page.reload()
    expect(edit_line(page, 1).get_by_label('Amount')).to_have_value('240 g')
    # The draft now holds the introduction; the recipe data's description is still offered back (#311).
    expect(description).to_have_value(f'{INTRO_FIRST}\n\n{INTRO_SECOND}')
    expect(page.get_by_role('button', name='Use the recipe data’s description')).to_be_visible()

    # A slip after it, discarded once confirmed: the form is the draft as saved again.
    line(page, 1).get_by_label('Amount').fill('2400 g')
    page.get_by_label('Title').fill('Invented almond slip')
    questions = []
    page.on('dialog', lambda dialog: (questions.append(dialog.message), dialog.accept()))
    more.click()
    discard.click()
    expect(page.get_by_label('Title')).to_have_value('Invented almond shortcake')
    expect(description).to_have_value(f'{INTRO_FIRST}\n\n{INTRO_SECOND}')
    expect(edit_line(page, 1).get_by_label('Amount')).to_have_value('240 g')
    more.click()
    expect(discard).to_have_attribute('aria-disabled', 'true')
    page.keyboard.press('Escape')
    assert questions == ['Discard your changes? The review goes back to the draft as last saved.']
    page.get_by_role('button', name='Save recipe').click()

    # The recipe page: 240 g butter, the eggs and flour as read.
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented almond shortcake')
    expect(page.locator('p.description')).to_have_text(f'{INTRO_FIRST}\n\n{INTRO_SECOND}')
    set_units(page, 'As entered')
    lines = page.locator('section.ingredients li.line')
    expect(lines).to_have_count(3)
    expect(lines.nth(0)).to_contain_text('240 g')
    expect(lines.nth(0)).to_contain_text('butter', ignore_case=True)
    expect(lines.nth(2)).to_contain_text('250 g')

    # And the server stored what the page shows: 240 g, read from the typed text.
    recipe_id = page.url.rsplit('/', 1)[-1].split('?')[0]
    stored = server.api.get(f'/api/recipes/{recipe_id}').json()
    assert stored['description'] == f'{INTRO_FIRST}\n\n{INTRO_SECOND}'
    assert [(line['quantity_text'], line['quantity'], line['unit']) for line in stored['lines']] == [
        ('240 g', 240, 'g'),
        ('3', 3, None),
        ('250 g', 250, 'g'),
    ]
    # Step 1 uses the butter and the eggs, as accepted; step 2's suggestions, never accepted, are not saved.
    butter_id, eggs_id, _ = (line['id'] for line in stored['lines'])
    assert [(sorted(step['input_line_ids']), step['input_step_ids']) for step in stored['steps']] == [
        (sorted([butter_id, eggs_id]), []),
        ([], []),
    ]
    # And the recipe page shows it: in the flow chart, step 1 spans the butter and eggs rows.
    page.goto(f'{page.url.split("?")[0]}?view=chart')
    step_cell = page.locator('td.flow-step', has_text='Cream the butter')
    expect(step_cell).to_have_attribute('rowspan', '2')
