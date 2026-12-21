"""An amount typed with its unit on a line left with no unit (#228, found by this suite for #222).

The cook types "200 g" in Amount and leaves Unit at "No unit". The recipe must never say something other than what
was typed: either the save is refused and says why, or the line is stored in grams. Today it is stored as a count of
200, and the page reads "200 test spelt flours".
"""

import pytest
from playwright.sync_api import Page, expect


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='#228: "200 g" with no unit saves as a bare count of 200')
def test_an_amount_typed_with_a_unit_is_never_saved_as_a_bare_count(page: Page, server):
    assert server.api.post('/api/ingredients', json={'name': 'Test spelt flour'}).status_code == 201
    page.goto(f'{server.url}/recipes/new')
    page.get_by_label('Title').fill('Invented spelt porridge')
    page.get_by_role('button', name='Add ingredient').click()
    line = page.get_by_role('listitem', name='Ingredient 1')
    line.get_by_label('Amount').fill('200 g')
    line.get_by_placeholder('Search ingredients').fill('Test spelt flour')
    page.get_by_role('list', name='Matches for line 1').get_by_role('button', name='Test spelt flour').click()
    page.get_by_role('button', name='Create recipe').click()

    # Either the form stays, saying why, or the recipe page opens and the recipe holds 200 grams.
    refused = page.get_by_role('alert')
    expect(refused.or_(page.get_by_role('heading', level=1, name='Invented spelt porridge'))).not_to_have_count(0)
    if refused.count() > 0:
        assert server.api.get('/api/recipes').json() == []
        return
    [summary] = server.api.get('/api/recipes').json()
    [saved] = server.api.get(f'/api/recipes/{summary["id"]}').json()['lines']
    assert (saved['quantity'], saved['unit']) == (200, 'g')
