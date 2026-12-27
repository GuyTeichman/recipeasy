"""Tidy a tag on the Categories and tags page → its recipe follows it on the Recipes page (#317, #499).

A fresh install has the starter taxonomy, where Curds sits under Fillings. A recipe's new type tag, Possets, starts as
a shelf of its own. On a phone the cook finds it in the folded outline, opens its page, renames it, and moves it under
Curds and Sauces: the recipe moves to the Fillings and Sauces shelves without a reload, its page says so, and the
tag there opens its shelf. The rules the server keeps are shown on the tag's page. Then the tag is merged into
another, Syllabubs, which takes its recipe and its place, and Syllabubs is deleted: its recipes lose it, and the page
goes to the tag it sat under.
"""

from playwright.sync_api import Page, expect

POSSET = 'Invented lemon posset'
SYLLABUB = 'Invented sherry syllabub'


def make(server, title, tag):
    body = {'title': title, 'steps': [{'text': 'Mix.'}], 'tags': [{'name': tag, 'kind': 'type'}]}
    response = server.api.post('/api/recipes', json=body)
    assert response.status_code == 201, response.text
    return response.json()['id']


def open_categories_and_tags(page: Page):
    """Through the app's own links, so what it read before is still cached."""
    # Settings, from the header's gear (#388).
    page.get_by_role('button', name='Settings', exact=True).click()
    page.get_by_role('menuitem', name='Settings').click()
    page.get_by_role('link', name='Open the ingredients').click()
    page.get_by_role('link', name='Categories and tags').click()
    # The ingredients page opens its Ingredient categories tab.
    expect(page.get_by_role('region', name='All ingredient categories')).to_be_visible()
    page.get_by_role('navigation', name='Categories and tags').get_by_role('link', name='Recipe tags').click()


def test_a_tag_renamed_moved_merged_and_deleted_from_its_page(page: Page, server):
    posset = make(server, POSSET, 'Possets')
    make(server, SYLLABUB, 'Syllabubs')
    questions = []
    page.on('dialog', lambda dialog: (questions.append(dialog.message), dialog.accept()))

    page.goto(f'{server.url}/')
    shelves = page.locator('section.shelf')
    expect(shelves.locator('h2')).to_have_text(['Possets 1', 'Syllabubs 1'])

    open_categories_and_tags(page)
    outline = page.get_by_role('region', name='All recipe tags')
    # Folded: Curds, inside Fillings, is not shown until Fillings is opened.
    expect(outline.get_by_role('link', name='Fillings', exact=True)).to_be_visible()
    expect(outline.get_by_role('link', name='Curds', exact=True)).to_have_count(0)
    outline.get_by_label('Find a tag').fill('posset')
    outline.get_by_role('link', name='Possets', exact=True).click()

    # On a phone the tag's page stands in for the outline.
    tag_page = page.get_by_role('region', name='Possets', exact=True)
    expect(tag_page.get_by_role('heading', name='Possets', exact=True)).to_be_focused()
    expect(outline).to_be_hidden()
    # Back to the outline, at the tag's row, then on to its page again.
    page.go_back()
    expect(outline.get_by_role('link', name='Possets', exact=True)).to_be_focused()
    outline.get_by_role('link', name='Possets', exact=True).click()
    expect(tag_page.get_by_role('list', name='Recipes tagged Possets').get_by_role('link')).to_have_text([POSSET])

    tag_page.get_by_role('button', name='Rename').click()
    tag_page.get_by_label('Name', exact=True).fill('Lemon possets')
    tag_page.get_by_role('button', name='Save').click()
    tag_page = page.get_by_role('region', name='Lemon possets', exact=True)
    expect(tag_page.get_by_role('heading', name='Lemon possets', exact=True)).to_be_visible()

    tag_page.get_by_role('button', name='Move…').click()
    expect(tag_page.get_by_text('it is a shelf of its own')).to_be_visible()
    # Belongs to (#388): typed to find, each match saying where it sits, the chosen ones chips.
    find = tag_page.get_by_role('combobox', name='Add a tag it belongs to')
    expect(find).to_be_focused()
    find.press_sequentially('curd')
    tag_page.get_by_role('option', name='Curds · in Fillings').click()
    expect(find).to_be_focused()
    find.press_sequentially('sauc')
    find.press('Enter')
    belongs = tag_page.get_by_role('group', name='Belongs to').get_by_role('listitem')
    expect(belongs).to_have_text(['Curds×', 'Sauces×'])
    tag_page.get_by_role('button', name='Save').click()
    crumbs = tag_page.get_by_role('navigation', name='Breadcrumb').get_by_role('link')
    expect(crumbs).to_have_text(['Recipe tags', 'Fillings', 'Curds'])
    expect(tag_page.get_by_text('Also under Sauces')).to_be_visible()

    # Fillings under Lemon possets is not offered (a loop); its kind cannot change while it is linked, and the server
    # says so.
    crumbs.filter(has_text='Fillings').click()
    fillings = page.get_by_role('region', name='Fillings', exact=True)
    fillings.get_by_role('button', name='Move…').click()
    fillings.get_by_role('combobox', name='Add a tag it belongs to').fill('possets')
    expect(fillings.get_by_text('Nothing matches.')).to_be_visible()
    expect(fillings.get_by_role('option')).to_have_count(0)
    fillings.get_by_role('button', name='Cancel').click()
    fillings.get_by_role('button', name='Change kind').click()
    fillings.get_by_label('Kind', exact=True).select_option('Other')
    fillings.get_by_role('button', name='Save').click()
    expect(fillings.get_by_role('alert')).to_contain_text('only type tags have tags under them; move those first')

    page.get_by_role('link', name='Recipes').click()
    expect(shelves.locator('h2')).to_have_text(['Fillings 1', 'Sauces 1', 'Syllabubs 1'])
    expect(shelves.locator('.shelf-card-title')).to_have_text([POSSET, POSSET, SYLLABUB])
    shelves.locator('.shelf-card').first.click()
    expect(page.get_by_role('list', name='Tags').get_by_role('listitem')).to_have_text(
        ['Lemon possets under Fillings, Sauces']
    )
    # The tag on the recipe page opens its shelf: the recipes with that tag (#388).
    page.get_by_role('list', name='Tags').get_by_role('link', name='Lemon possets', exact=True).click()
    expect(page.get_by_role('heading', level=1)).to_have_text('Lemon possets')
    expect(page.locator('section.shelf .shelf-card-title')).to_have_text([POSSET])

    # Merged into Syllabubs, which takes its recipe and its place under Curds and Sauces.
    open_categories_and_tags(page)
    outline.get_by_label('Find a tag').fill('lemon')
    outline.get_by_role('link', name='Lemon possets', exact=True).first.click()
    tag_page = page.get_by_role('region', name='Lemon possets', exact=True)
    tag_page.get_by_role('button', name='Merge…').click()
    tag_page.get_by_label('Merge into', exact=True).select_option('Syllabubs')
    tag_page.get_by_role('button', name='Merge', exact=True).click()
    syllabubs = page.get_by_role('region', name='Syllabubs', exact=True)
    expect(syllabubs.get_by_role('list', name='Recipes tagged Syllabubs').get_by_role('link')).to_have_text(
        [POSSET, SYLLABUB]
    )
    expect(syllabubs.get_by_role('navigation', name='Breadcrumb').get_by_role('link')).to_have_text(
        ['Recipe tags', 'Fillings', 'Curds']
    )
    assert questions[-1].startswith('Merge Lemon possets into Syllabubs?')

    # Deleted: it comes off both recipes, and the page goes to the tag it sat under.
    syllabubs.get_by_role('button', name='Delete').click()
    expect(
        page.get_by_role('region', name='Curds', exact=True).get_by_role('heading', name='Curds', exact=True)
    ).to_be_visible()
    assert questions[-1] == (
        'Delete the tag Syllabubs? 2 recipes use it; it comes off all of them. This cannot be undone.'
    )

    tags = {tag['name']: tag for tag in server.api.get('/api/tags').json()}
    assert {'Possets', 'Lemon possets', 'Syllabubs'} & tags.keys() == set()
    assert tags['Fillings']['kind'] == 'type'
    assert server.api.get(f'/api/recipes/{posset}').json()['tags'] == []
