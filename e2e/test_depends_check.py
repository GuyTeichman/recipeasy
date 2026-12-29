"""Record a flag as Depends in the ingredient form → a recipe using it through a sub-recipe names it to check on the
label → search names it under a diet filter, and not without one → saving the ingredient again keeps it (#234).

Invented ingredients, every flag recorded no, so each tag the cake reads is yes and only the chocolate's dairy rests
on the product. Worked out by hand: Dairy free reads dairy, Vegan reads dairy too, and the parve label needs dairy
no, so each holds only with a suitable chocolate; the line names it once, with its one flag.
"""

import re

from playwright.sync_api import Page, expect

CHECK_LINE = 'Check the label: Test dark chocolate (dairy)'


def all_no(api) -> dict[str, bool]:
    return {flag['key']: False for flag in api.get('/api/derived-tags').json()['flags']}


def create(api, path: str, body: dict) -> dict:
    response = api.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def flag(page: Page, name: str, value: str):
    return page.get_by_role('group', name=name, exact=True).get_by_role('radio', name=value, exact=True)


def test_depends_set_in_the_form_names_the_ingredient_to_check_and_survives_another_save(page: Page, server):
    api = server.api
    chocolate = create(api, '/api/ingredients', {'name': 'Test dark chocolate', 'flags': all_no(api)})
    sugar = create(api, '/api/ingredients', {'name': 'Test cane sugar', 'flags': all_no(api)})

    # The cook says the chocolate's dairy depends on the brand.
    page.goto(f'{server.url}/ingredients/{chocolate["id"]}')
    expect(flag(page, 'Dairy', 'No')).to_be_checked()
    flag(page, 'Dairy', 'Depends').check()
    expect(page.get_by_text('Counts as no; recipes using it may say to check the label.')).to_be_visible()
    page.get_by_role('button', name='Save changes').click()
    expect(page.get_by_text('Saved.', exact=True)).to_be_visible()
    stored = api.get(f'/api/ingredients/{chocolate["id"]}').json()
    assert (stored['flags']['dairy'], stored['depends']) == (False, ['dairy'])

    # A ganache of the chocolate alone, and a cake that uses it as a sub-recipe beside sugar.
    ganache = create(
        api,
        '/api/recipes',
        {'title': 'Invented ganache', 'lines': [{'ingredient_id': chocolate['id'], 'quantity': 100, 'unit': 'g'}]},
    )
    cake = create(
        api,
        '/api/recipes',
        {
            'title': 'Invented glazed cake',
            'lines': [
                {'ingredient_id': sugar['id'], 'quantity': 200, 'unit': 'g'},
                {'sub_recipe_id': ganache['id'], 'quantity_text': '1', 'unit': 'x'},
            ],
        },
    )

    # The recipe page: the tags as before, and one line naming what to check.
    page.goto(f'{server.url}/recipes/{cake["id"]}')
    card = page.get_by_role('region', name='Diet and allergens')
    expect(card.locator('.check-line')).to_have_text(CHECK_LINE)
    card.get_by_role('button', name=re.compile('^Details')).click()
    expect(card.get_by_text(re.compile('^Meat, dairy or parve'))).to_have_text(
        'Meat, dairy or parve: parve (check: Test dark chocolate)'
    )
    expect(card.get_by_role('list', name='To check on the label').get_by_role('listitem')).to_have_text(
        ['Test dark chocolate: dairy — for Vegan, Dairy free, parve']
    )

    # Search: under a Dairy free filter the cake's card names the chocolate; without the filter, no card does.
    def cake_card():
        return page.get_by_role('article').filter(has=page.get_by_role('heading', name='Invented glazed cake'))

    page.goto(f'{server.url}/search?q=invented&derived=dairy_free')
    expect(cake_card().locator('.result-check')).to_have_text('Dairy free · check: Test dark chocolate')
    page.get_by_role('button', name='Remove filter: Can be Dairy free').click()
    expect(page.locator('.search-count')).to_have_text('2 results')
    expect(cake_card()).to_have_count(1)
    expect(page.locator('.result-check')).to_have_count(0)

    # The cook edits the chocolate again (another name) and saves: its dairy is still Depends.
    page.goto(f'{server.url}/ingredients/{chocolate["id"]}')
    expect(flag(page, 'Dairy', 'Depends')).to_be_checked()
    page.get_by_role('button', name='Add another name').click()
    page.get_by_role('textbox', name='Other name 1', exact=True).fill('Test bittersweet chocolate')
    page.get_by_role('button', name='Save changes').click()
    expect(page.get_by_text('Saved.', exact=True)).to_be_visible()
    stored = api.get(f'/api/ingredients/{chocolate["id"]}').json()
    assert (stored['aliases'], stored['flags']['dairy'], stored['depends']) == (
        ['Test bittersweet chocolate'],
        False,
        ['dairy'],
    )
    page.reload()
    expect(flag(page, 'Dairy', 'Depends')).to_be_checked()
    page.goto(f'{server.url}/recipes/{cake["id"]}')
    expect(page.locator('.diet-card .check-line')).to_have_text(CHECK_LINE)
