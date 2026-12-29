"""Edit a recipe while it is saved elsewhere → the conflict screen lists what differs → save mine over it (#304).

The other save changes only an egg's size, which variant of the sponge a line uses, how much of a line a step uses, and
the order of the ingredients (#313). The conflict screen used to list none of these, so "Save mine over it" undid them
without a word.
"""

import re

from playwright.sync_api import Page, expect

ID = '[0-9a-f-]{36}'
RECIPE_PAGE = re.compile(rf'/recipes/{ID}(\?.*)?$')


def created(server, path: str, body: dict) -> dict:
    response = server.api.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_a_conflict_lists_a_changed_size_variant_portion_and_order(page: Page, server):
    egg = created(server, '/api/ingredients', {'name': 'Test egg'})
    sponge = created(server, '/api/recipes', {'title': 'Invented sponge', 'yield_quantity': 1, 'yield_unit': 'cake'})
    lime, plum = (
        created(server, f'/api/recipes/{sponge["id"]}/variants', {'name': name, 'operations': []})
        for name in ('Lime', 'Plum')
    )
    trifle = created(
        server,
        '/api/recipes',
        {
            'title': 'Invented trifle',
            'lines': [
                {'quantity_text': '3', 'item_size': 'm', 'ingredient_id': egg['id']},
                {'quantity_text': '1', 'sub_recipe_id': sponge['id'], 'sub_recipe_variant_id': lime['id']},
            ],
            'steps': [{'text': 'Make the custard.', 'input_lines': [0]}, {'text': 'Layer it all.', 'input_steps': [0]}],
        },
    )
    recipe_url = f'/api/recipes/{trifle["id"]}'

    page.goto(f'{server.url}/recipes/{trifle["id"]}/edit')
    page.get_by_label('Title').fill('Invented party trifle')

    # Meanwhile, in another tab: large eggs, the Plum sponge, half of the eggs in the custard, sponge first.
    other = page.context.new_page()
    other.goto(page.url)
    other.get_by_role('button', name='More for line 1').click()
    other.get_by_role('listitem', name='Ingredient 1').get_by_label('Size').select_option('large')
    other.get_by_label('Variant of Invented sponge').select_option('Plum')
    custard = other.get_by_role('listitem', name='Step 1')
    custard.get_by_text('Uses (1)').click()  # closed at first, its count shown (#576)
    custard.get_by_label('How much of 3 Test egg').fill('1/2')
    other.get_by_role('button', name='Move line 1 down').click()
    other.get_by_role('button', name='Save changes').click()
    other.wait_for_url(RECIPE_PAGE)
    other.close()
    elsewhere = server.api.get(recipe_url).json()
    assert [line['item_size'] for line in elsewhere['lines']] == [None, 'l']
    assert [line['sub_recipe_variant_id'] for line in elsewhere['lines']] == [plum['id'], None]
    egg_line = trifle['lines'][0]['id']
    assert elsewhere['steps'][0]['portions'][egg_line]['value'] == 0.5

    page.get_by_role('button', name='Save changes').click()
    expect(page.get_by_role('heading', name='Invented trifle changed while you were editing')).to_be_visible()
    changes = page.locator('.conflict-field')
    expect(changes.get_by_role('heading')).to_have_text(
        [
            'Title',
            'Ingredient: Test egg',
            'Ingredient: Invented sponge',
            'Order of the ingredients',
            'Step: Make the custard.',
        ]
    )
    # When you started, your edit, now on the server.
    expect(changes.nth(1).get_by_role('definition')).to_have_text(
        ['3 Test egg (size medium)', '3 Test egg (size medium)', '3 Test egg (size large) (changed)']
    )
    expect(changes.nth(2).get_by_role('definition')).to_have_text(
        [
            '1 x Invented sponge (variant Lime)',
            '1 x Invented sponge (variant Lime)',
            '1 x Invented sponge (variant Plum) (changed)',
        ]
    )
    expect(changes.nth(3).get_by_role('definition')).to_have_text(['As it was', 'As it was', 'Changed (changed)'])
    expect(changes.nth(4).get_by_role('definition')).to_have_text(
        [
            'Make the custard. Uses: 3 Test egg (size medium)',
            'Make the custard. Uses: 3 Test egg (size medium)',
            re.compile(r'^Make the custard\. Uses: (½|1/2) of 3 Test egg \(size large\) \(changed\)$'),
        ]
    )

    # Told what it undoes, the cook saves their own version: all of it, as it was typed.
    page.get_by_role('button', name='Save mine over it').click()
    page.wait_for_url(RECIPE_PAGE)
    expect(page.get_by_role('heading', name='Invented party trifle')).to_be_visible()
    stored = server.api.get(recipe_url).json()
    assert stored['title'] == 'Invented party trifle'
    assert [line['item_size'] for line in stored['lines']] == ['m', None]
    assert [line['sub_recipe_variant_id'] for line in stored['lines']] == [None, lime['id']]
    assert [(step['input_line_ids'], step['portions']) for step in stored['steps']] == [
        ([egg_line], {}),
        ([], {}),
    ]
