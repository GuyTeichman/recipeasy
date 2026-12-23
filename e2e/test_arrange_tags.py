"""Move a tag under another on the Categories and tags page → its recipe is on that shelf on the Recipes page (#317).

A fresh install has the starter taxonomy, where Curds sits under Fillings. A recipe's new type tag, Possets, starts as
a shelf of its own; the cook puts it under Curds and Sauces, and the recipe moves to the Fillings and Sauces shelves
without a reload, and says so on its own page. The rules the server keeps are shown beside the tag.
"""

from playwright.sync_api import Page, expect

POSSET = 'Invented lemon posset'


def test_a_tag_put_under_others_moves_its_recipe_to_their_shelves(page: Page, server):
    body = {'title': POSSET, 'steps': [{'text': 'Mix.'}], 'tags': [{'name': 'Possets', 'kind': 'type'}]}
    response = server.api.post('/api/recipes', json=body)
    assert response.status_code == 201, response.text

    page.goto(f'{server.url}/')
    shelves = page.locator('section.shelf')
    expect(shelves.locator('h2')).to_have_text(['Possets 1'])

    # To the page through the app's own links, so what it read before is still cached.
    page.get_by_role('link', name='Settings', exact=True).click()
    page.get_by_role('link', name='Open the ingredients').click()
    page.get_by_role('link', name='Categories and tags').click()
    page.get_by_label('Find a tag').fill('posset')
    page.get_by_role('button', name='Edit Possets').click()
    expect(page.get_by_text('it is a shelf of its own')).to_be_visible()
    page.get_by_label('Sits under, tag 1').select_option('Curds (under Fillings)')
    page.get_by_label('Sits under, tag 2').select_option('Sauces')
    page.get_by_role('button', name='Save').click()
    for parent, other in (('Curds', 'Sauces'), ('Sauces', 'Curds')):
        placed = page.get_by_role('list', name=f'Under {parent}', exact=True).get_by_role('listitem', name='Possets')
        expect(placed).to_contain_text(f'also under {other}')

    # Fillings under Possets is not offered (a loop); its kind cannot change while it is linked, and the server says so.
    page.get_by_label('Find a tag').fill('fillings')
    page.get_by_role('button', name='Edit Fillings').click()
    assert 'Possets' not in page.get_by_label('Sits under, tag 1').inner_text()
    page.get_by_label('Kind').select_option('Other')
    page.get_by_role('button', name='Save').click()
    expect(page.get_by_role('alert')).to_contain_text('only type tags have tags under them; move those first')

    page.get_by_role('link', name='Recipes').click()
    expect(shelves.locator('h2')).to_have_text(['Fillings 1', 'Sauces 1'])
    expect(shelves.locator('.shelf-card-title')).to_have_text([POSSET, POSSET])

    shelves.locator('.shelf-card').first.click()
    expect(page.get_by_role('list', name='Tags').get_by_role('listitem')).to_have_text(
        ['Possets under Fillings, Sauces']
    )

    tags = {tag['name']: tag for tag in server.api.get('/api/tags').json()}
    assert sorted(tags['Possets']['parents']) == sorted([tags['Curds']['id'], tags['Sauces']['id']])
    assert tags['Fillings']['kind'] == 'type'
