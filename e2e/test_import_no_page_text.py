"""Import a page with no readable text → the review opens and says so (#241).

Its recipe is all in schema.org data: no title, an empty body. Its text is empty, which the web client once read as
`{}`, and rendering that object crashed the whole review page. The page is `pages/lentil-soup-no-text.html`, served
by `serve_app.py` in place of the internet.
"""

import re

from playwright.sync_api import Page, expect

from import_review import edit_line

ID = '[0-9a-f-]{36}'


def test_a_page_with_no_text_still_opens_its_review(page: Page, server):
    errors: list[str] = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(f'{server.url}/imports')
    page.get_by_label('Address of the page').fill('https://recipes.example/lentil-soup-no-text')
    page.get_by_role('button', name='Import', exact=True).click()

    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    # The server's text is empty, and the review says so instead of failing.
    job_id = page.url.rsplit('/', 1)[-1]
    served = server.api.get(f'/api/imports/{job_id}/text')
    assert (served.status_code, served.text) == (200, '')
    page.get_by_role('button', name='More actions').click()
    page.get_by_role('menuitem', name='Show source').click()
    original = page.get_by_role('dialog', name='Original')
    expect(original.get_by_text('No readable text on this page.')).to_be_visible()
    expect(page.get_by_label('The original’s text')).to_have_count(0)
    page.keyboard.press('Escape')
    # The draft read from the page's data is all there to review.
    expect(page.get_by_label('Title')).to_have_value('Invented lentil soup')
    expect(edit_line(page, 1).get_by_label('Amount')).to_have_value('200 g')
    expect(edit_line(page, 2).get_by_label('Amount')).to_have_value('1 l')
    assert errors == []
