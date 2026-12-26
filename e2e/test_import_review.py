"""Import a page → review → edit an amount → save → the recipe page shows that amount (#222).

On the way the amount is saved as a draft, read back after a reload, and a slip after it discarded (#485).

The flow behind #222: the parser, the review form and the read endpoint each passed their own tests while an edited
amount could save a different number. Here the real form reads the real draft, and the cook's typing goes to the
real server. The page is `pages/almond-shortcake.html`, served by `serve_app.py` in place of the internet.
"""

import re

from playwright.sync_api import Page, expect

from import_review import edit_line, line
from recipe_page import set_units

ID = '[0-9a-f-]{36}'


def test_an_amount_edited_in_review_is_the_amount_the_recipe_page_shows(page: Page, server):
    page.goto(f'{server.url}/imports')
    page.get_by_label('Address of the page').fill('https://recipes.example/almond-shortcake')
    page.get_by_role('button', name='Import', exact=True).click()

    # The review: three lines read from the page, each matched in the seeded catalogue.
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    expect(line(page, 1)).to_contain_text('225 g')
    expect(line(page, 3)).to_contain_text('250 g')
    butter = edit_line(page, 1)
    expect(butter.get_by_label('Amount')).to_have_value('225 g')
    # The cook reads 240 g of butter on the page, not 225 g: an amount no other line has.
    butter.get_by_label('Amount').fill('240 g')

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

    # A slip after it, discarded once confirmed: the form is the draft as saved again.
    line(page, 1).get_by_label('Amount').fill('2400 g')
    page.get_by_label('Title').fill('Invented almond slip')
    questions = []
    page.on('dialog', lambda dialog: (questions.append(dialog.message), dialog.accept()))
    more.click()
    discard.click()
    expect(page.get_by_label('Title')).to_have_value('Invented almond shortcake')
    expect(edit_line(page, 1).get_by_label('Amount')).to_have_value('240 g')
    more.click()
    expect(discard).to_have_attribute('aria-disabled', 'true')
    page.keyboard.press('Escape')
    assert questions == ['Discard your changes? The review goes back to the draft as last saved.']
    page.get_by_role('button', name='Save recipe').click()

    # The recipe page: 240 g butter, the eggs and flour as read.
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented almond shortcake')
    set_units(page, 'As entered')
    lines = page.locator('section.ingredients li.line')
    expect(lines).to_have_count(3)
    expect(lines.nth(0)).to_contain_text('240 g')
    expect(lines.nth(0)).to_contain_text('butter', ignore_case=True)
    expect(lines.nth(2)).to_contain_text('250 g')

    # And the server stored what the page shows: 240 g, read from the typed text.
    recipe_id = page.url.rsplit('/', 1)[-1].split('?')[0]
    stored = server.api.get(f'/api/recipes/{recipe_id}').json()
    assert [(line['quantity_text'], line['quantity'], line['unit']) for line in stored['lines']] == [
        ('240 g', 240, 'g'),
        ('3', 3, None),
        ('250 g', 250, 'g'),
    ]
