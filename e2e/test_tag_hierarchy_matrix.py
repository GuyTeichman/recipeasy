"""The recipe matrix takes in the tags under a chosen one (#272): from a recipe saved over the API to the chart.

A fresh install has the starter taxonomy, where Swiss meringue buttercream sits under Meringue buttercreams, under
Buttercreams, under Frostings. A recipe tagged Swiss meringue buttercream must be offered under Frostings in the
matrix's tag filter, and choosing Frostings must keep it and drop a recipe tagged only Cookies.
"""

from playwright.sync_api import Page, expect


def make(server, title, tag, complexity, total_time_s):
    body = {
        'title': title,
        'complexity': complexity,
        'total_time_s': total_time_s,
        'tags': [{'name': tag, 'kind': 'type'}],
    }
    response = server.api.post('/api/recipes', json=body)
    assert response.status_code == 201, response.text
    return response.json()['id']


def test_choosing_frostings_in_the_matrix_keeps_a_swiss_meringue_buttercream(page: Page, server):
    smbc = make(server, 'Invented vanilla SMBC', 'Swiss meringue buttercream', 4, 3600)
    cookies = make(server, 'Invented oat cookies', 'Cookies', 2, 1500)
    page.goto(f'{server.url}/matrix')
    chart = page.get_by_role('group', name='Recipe scatter plot', exact=False)
    expect(chart.get_by_role('link')).to_have_count(2)

    # Frostings is offered though no recipe carries it: one carries a tag under it.
    # A click, not check(): the box is ticked once the address holds the tag, a render after the click.
    frostings = page.get_by_role('checkbox', name='Frostings', exact=True)
    frostings.click()
    expect(frostings).to_be_checked()

    expect(page.get_by_role('status')).to_have_text('1 of 2 recipes')
    expect(chart.get_by_role('link')).to_have_count(1)
    [point] = chart.get_by_role('link').all()
    expect(point).to_have_attribute('href', f'/recipes/{smbc}')
    expect(point).to_have_accessible_name('Invented vanilla SMBC, complexity 4, total 1 h')
    expect(chart.locator(f'a[href="/recipes/{cookies}"]')).to_have_count(0)
