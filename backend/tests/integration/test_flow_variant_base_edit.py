"""Create base → add variant → edit base → the variant resolves (#222, inventory #2).

A variant is a patch on its base, so every edit of the base reaches it. Here one base edit is followed into every
place a cook reads the variant: its view, scaled view, resolved recipe, shopping list, search row and derived tags.
State is built through the API in the order a cook works: catalogue, base, variant, then base edits.
"""

import pytest
from flows import edit_line, get, ingredient, post, put, replace_body, search, tags_of, texts

from recipeasy.domain.derived_tags import FLAG_KEYS


def flagged(client, name, *yes):
    """An ingredient with every flag recorded: the named ones yes, the rest no."""
    return ingredient(client, name, flags={key: key in yes for key in FLAG_KEYS})


@pytest.fixture
def cake(client):
    """Invented pound cake (flour 200 g, butter 200 g, sugar 150 g) and its "Vegan cocoa" variant.

    The variant replaces the butter with 180 g of oil, halves the sugar, and adds 30 g of cocoa after the flour.
    """
    flour = flagged(client, 'Test spelt flour', 'gluten')
    butter = flagged(client, 'Test butter', 'dairy', 'animal_derived')
    sugar = flagged(client, 'Test caster sugar')
    oil = flagged(client, 'Test sunflower oil')
    cocoa = flagged(client, 'Test cocoa powder')
    base = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented pound cake',
            'yield_quantity': 1,
            'yield_unit': 'cake',
            'lines': [
                {'ingredient_id': flour['id'], 'quantity_text': '200 g', 'unit': 'g'},
                {'ingredient_id': butter['id'], 'quantity_text': '200 g', 'unit': 'g'},
                {'ingredient_id': sugar['id'], 'quantity_text': '150 g', 'unit': 'g'},
            ],
            'steps': [
                {'text': 'Cream the butter and sugar.', 'input_lines': [1, 2]},
                {'text': 'Fold in the flour; bake 50 min.', 'input_lines': [0], 'input_steps': [0]},
            ],
        },
    )
    flour_line, butter_line, sugar_line = (line['id'] for line in base['lines'])
    cocoa_line = '0b7e3d1c-5a52-4c55-9f4e-2a7f0e8c6d11'
    variant = post(
        client,
        f'/api/recipes/{base["id"]}/variants',
        {
            'name': 'Vegan cocoa',
            'operations': [
                {
                    'op': 'replace_line',
                    'line_id': butter_line,
                    'line': {'ingredient_id': oil['id'], 'quantity': 180, 'unit': 'g'},
                },
                {'op': 'rescale_line', 'line_id': sugar_line, 'factor': 0.5},
                {
                    'op': 'add_line',
                    'after_line_id': flour_line,
                    'line': {'id': cocoa_line, 'ingredient_id': cocoa['id'], 'quantity': 30, 'unit': 'g'},
                },
            ],
        },
    )
    return {'base': base, 'variant': variant, 'lines': (flour_line, butter_line, sugar_line, cocoa_line)}


def variant_path(cake):
    return f'/api/recipes/{cake["base"]["id"]}/variants/{cake["variant"]["id"]}'


def edit_base(client, cake, body):
    base = put(client, f'/api/recipes/{cake["base"]["id"]}', body)
    cake['base'] = base
    return base


def test_before_any_edit_the_variant_resolves_from_the_base_as_created(client, cake):
    view = get(client, f'{variant_path(cake)}/view', units='as_entered')
    # Flour 200 g, cocoa 30 g after it, oil 180 g for the butter, sugar 150 g x 0.5 = 75 g.
    assert texts(view) == [
        ('Test spelt flour', '200 g'),
        ('Test cocoa powder', '30 g'),
        ('Test sunflower oil', '180 g'),
        ('Test caster sugar', '75 g'),
    ]


def test_an_amount_edit_on_the_base_reaches_every_reading_of_the_variant(client, cake):
    flour_line, butter_line, sugar_line, cocoa_line = cake['lines']
    # The base: flour 200 → 250 g (a line the patch leaves alone), butter 200 → 220 g (a line it replaces), sugar
    # 150 → 160 g (a line it rescales). Three edits, one save each, as the form saves them.
    edit_base(client, cake, edit_line(cake['base'], flour_line, quantity_text='250 g'))
    edit_base(client, cake, edit_line(cake['base'], butter_line, quantity_text='220 g'))
    edit_base(client, cake, edit_line(cake['base'], sugar_line, quantity_text='160 g'))

    # The base itself: 250, 220, 160.
    assert texts(get(client, f'/api/recipes/{cake["base"]["id"]}/view', units='as_entered')) == [
        ('Test spelt flour', '250 g'),
        ('Test butter', '220 g'),
        ('Test caster sugar', '160 g'),
    ]
    # The variant follows: flour 250 g (from the base), oil still 180 g (the butter's new amount stays replaced),
    # sugar 160 g x 0.5 = 80 g. Nothing went stale.
    view = get(client, f'{variant_path(cake)}/view', units='as_entered')
    assert texts(view) == [
        ('Test spelt flour', '250 g'),
        ('Test cocoa powder', '30 g'),
        ('Test sunflower oil', '180 g'),
        ('Test caster sugar', '80 g'),
    ]
    assert view['variant']['status'] == 'ok'
    assert view['stale_operations'] == []
    # Doubled: 500, 60, 360, 160.
    doubled = get(client, f'{variant_path(cake)}/view', units='as_entered', factor=2)
    assert [line['text'] for line in doubled['lines']] == ['500 g', '60 g', '360 g', '160 g']
    # The resolved recipe, as stored lines: the patch's lines keep their ids (the oil line takes the butter's).
    resolved = get(client, f'{variant_path(cake)}/resolved')
    assert [(line['id'], line['quantity']) for line in resolved['lines']] == [
        (flour_line, 250),
        (cocoa_line, 30),
        (butter_line, 180),
        (sugar_line, 80),
    ]
    # The shopping list for two cakes: the same doubled amounts, by ingredient name.
    shopping = get(client, f'{variant_path(cake)}/shopping-list', factor=2, units='as_entered')
    totals = {item['name']: [t['text'] for t in item['required']['totals']] for item in shopping['items']}
    assert totals == {
        'Test caster sugar': ['160 g'],
        'Test cocoa powder': ['60 g'],
        'Test spelt flour': ['500 g'],
        'Test sunflower oil': ['360 g'],
    }


def test_the_variants_search_row_and_derived_tags_follow_the_base(client, cake):
    # Before: found by the cocoa only its patch adds; the base is not.
    assert search(client, 'cocoa') == [('Invented pound cake', 'Vegan cocoa')]
    # Butter (dairy, animal-derived) makes the base no; the variant swaps it for oil: vegan and dairy free yes.
    # Flour has gluten in both.
    base_tags = tags_of(get(client, f'/api/recipes/{cake["base"]["id"]}/view')['derived_tags'])
    variant_derived = get(client, f'{variant_path(cake)}/view')['derived_tags']
    assert (base_tags['vegan'], base_tags['dairy_free'], base_tags['gluten_free']) == ('no', 'no', 'no')
    assert tags_of(variant_derived)['vegan'] == 'yes'
    assert tags_of(variant_derived)['dairy_free'] == 'yes'
    assert tags_of(variant_derived)['gluten_free'] == 'no'
    assert variant_derived['kosher_label'] == 'parve'
    assert search(client, derived=['vegan']) == [('Invented pound cake', 'Vegan cocoa')]

    # The base is renamed: the variant's row takes the new title.
    edit_base(client, cake, replace_body(cake['base'], title='Invented spelt cake'))
    # Both rows match the title; their order is search's ranking, not what this flow checks.
    assert sorted(search(client, 'spelt cake'), key=lambda hit: hit[1] or '') == [
        ('Invented spelt cake', None),
        ('Invented spelt cake', 'Vegan cocoa'),
    ]
    assert search(client, 'pound') == []

    # The base adds an egg: the variant inherits it, so neither is vegan any more.
    egg = flagged(client, 'Test hen egg', 'egg', 'animal_derived')
    body = replace_body(cake['base'])
    # A new line as the form sends one: no id, every field fresh, the text alone for the server to read.
    body['lines'].append(
        {
            'group_label': None,
            'quantity_text': '2',
            'unit': None,
            'item_size': None,
            'ingredient_id': egg['id'],
            'sub_recipe_id': None,
            'sub_recipe_variant_id': None,
            'optional': False,
            'prep_note': None,
        }
    )
    edit_base(client, cake, body)
    variant_view = get(client, f'{variant_path(cake)}/view', units='as_entered')
    assert texts(variant_view)[-1] == ('Test hen egg', '2')
    assert tags_of(variant_view['derived_tags'])['vegan'] == 'no'
    assert tags_of(variant_view['derived_tags'])['egg_free'] == 'no'
    assert search(client, derived=['vegan']) == []


def test_removing_a_line_the_patch_uses_marks_the_variant_for_review_and_claims_nothing(client, cake):
    flour_line, butter_line, sugar_line, cocoa_line = cake['lines']
    body = replace_body(cake['base'])
    body['lines'] = [line for line in body['lines'] if line['id'] != sugar_line]
    # The step that took the sugar keeps only the butter: index 1 in the new list.
    body['steps'][0]['input_lines'] = [1]
    edit_base(client, cake, body)

    view = get(client, f'{variant_path(cake)}/view', units='as_entered')
    assert view['variant']['status'] == 'needs_review'
    assert [(s['index'], s['missing_id'], s['reason']) for s in view['stale_operations']] == [
        (1, sugar_line, 'missing')
    ]
    # The rest still applies: flour 200 g, cocoa 30 g, oil 180 g.
    assert texts(view) == [
        ('Test spelt flour', '200 g'),
        ('Test cocoa powder', '30 g'),
        ('Test sunflower oil', '180 g'),
    ]
    # Rule 7: a variant needing review shows no derived tags, and no tag filter finds it.
    assert view['derived_tags'] is None
    assert search(client, derived=['vegan']) == []
    [hit] = [h for h in get(client, '/api/search', q='cocoa') if h['variant_id'] == cake['variant']['id']]
    assert hit['derived_tags'] is None
    # The list of variants says so too.
    [summary] = get(client, f'/api/recipes/{cake["base"]["id"]}/variants')
    assert summary['status'] == 'needs_review'


def add_to_base(client, cake, *, notes, line, step):
    """One base save as the form sends it: new notes, a line and a step appended (no ids: the server mints them)."""
    body = replace_body(cake['base'], notes=notes)
    body['lines'].append(
        {
            'group_label': None,
            'quantity_text': line['text'],
            'unit': line['unit'],
            'item_size': None,
            'ingredient_id': line['ingredient_id'],
            'sub_recipe_id': None,
            'sub_recipe_variant_id': None,
            'optional': False,
            'prep_note': None,
        }
    )
    body['steps'].append(
        {
            'text': step,
            'duration_s': None,
            'temperature': None,
            'temperature_unit': None,
            'input_lines': [len(body['lines']) - 1],
            'input_steps': [1],
            'portions': [],
        }
    )
    return edit_base(client, cake, body)


def test_after_a_base_edit_of_notes_a_line_and_a_step_the_variant_inherits_them_and_saves_unchanged(client, cake):
    """#281: a later base edit must leave nothing for the variant to undo; its stored patch saves back as it is."""
    salt = flagged(client, 'Test flaky salt')
    base = add_to_base(
        client,
        cake,
        notes='Invented note: rest the batter.',
        line={'text': '2 g', 'unit': 'g', 'ingredient_id': salt['id']},
        step='Sprinkle with the salt.',
    )
    salt_line = base['lines'][-1]['id']
    salt_step = base['steps'][-1]['id']

    # The variant holds no operation for what the base added, so it inherits all three as the base has them.
    stored = get(client, variant_path(cake))
    assert [op['op'] for op in stored['operations']] == ['replace_line', 'rescale_line', 'add_line']
    resolved = get(client, f'{variant_path(cake)}/resolved')
    assert resolved['notes'] == 'Invented note: rest the batter.'
    assert resolved['lines'][-1]['id'] == salt_line
    assert resolved['lines'][-1]['quantity'] == 2
    assert [step['id'] for step in resolved['steps']][-1] == salt_step
    view = get(client, f'{variant_path(cake)}/view', units='as_entered')
    assert texts(view)[-1] == ('Test flaky salt', '2 g')
    assert view['steps'][-1]['text'] == 'Sprinkle with the salt.'
    assert view['notes'] == 'Invented note: rest the batter.'
    assert view['variant']['status'] == 'ok'

    # Saved back unchanged (what the editor sends when the cook changes nothing): accepted, nothing new stored.
    saved = put(client, variant_path(cake), {'name': 'Vegan cocoa', 'operations': stored['operations']})
    assert saved['operations'] == stored['operations']
    assert saved['status'] == 'ok'
    after = get(client, f'{variant_path(cake)}/view', units='as_entered')
    # Flour 200 g, cocoa 30 g, oil 180 g, sugar 75 g, salt 2 g: the swap is still there and the salt inherited.
    assert texts(after) == [
        ('Test spelt flour', '200 g'),
        ('Test cocoa powder', '30 g'),
        ('Test sunflower oil', '180 g'),
        ('Test caster sugar', '75 g'),
        ('Test flaky salt', '2 g'),
    ]


def test_a_variant_saved_with_a_removal_of_a_later_base_line_gets_it_back_once_the_removal_goes(client, cake):
    """#281: a variant saved by the stale editor holds a real remove_line / remove_step; dropping them restores both."""
    salt = flagged(client, 'Test flaky salt')
    base = add_to_base(
        client,
        cake,
        notes=None,
        line={'text': '2 g', 'unit': 'g', 'ingredient_id': salt['id']},
        step='Sprinkle with the salt.',
    )
    salt_line = base['lines'][-1]['id']
    salt_step = base['steps'][-1]['id']
    stored = get(client, variant_path(cake))['operations']

    # What the stale editor saved: the patch plus a removal of the line and step it never showed.
    wrong = [*stored, {'op': 'remove_line', 'line_id': salt_line}, {'op': 'remove_step', 'step_id': salt_step}]
    put(client, variant_path(cake), {'name': 'Vegan cocoa', 'operations': wrong})
    view = get(client, f'{variant_path(cake)}/view', units='as_entered')
    assert 'Test flaky salt' not in [name for name, _ in texts(view)]
    assert 'Sprinkle with the salt.' not in [step['text'] for step in view['steps']]

    # Restored: the editor saves the patch without those two removals.
    restored = put(client, variant_path(cake), {'name': 'Vegan cocoa', 'operations': stored})
    assert restored['operations'] == stored
    view = get(client, f'{variant_path(cake)}/view', units='as_entered')
    assert texts(view)[-1] == ('Test flaky salt', '2 g')
    assert view['steps'][-1]['text'] == 'Sprinkle with the salt.'
    assert view['steps'][-1]['input_line_ids'] == [salt_line]
    assert view['variant']['status'] == 'ok'
