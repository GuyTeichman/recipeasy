"""Import → review → set a line to a sub-recipe's variant → save → read back (#343, #425).

The recipe page must name the variant ("Invented ganache (Vegan ganache)") and show its contents, not the plain
recipe's; so must the shopping list. Once in the ordinary review, and once in an import's variant, whose choice is
saved as a change to its base. A recipe used on two lines, in two variants, is told apart by them (#446).
"""

import pytest
from flows import FLOUR, form_line, get, ingredient, post, put, review_body, serve_page

TORTE_PAGE = (
    b'<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"Recipe",'
    b'"name":"Invented torte","recipeIngredient":["200 g flour","1 ganache"],'
    b'"recipeInstructions":["Bake, then cover."]}</script></head><body></body></html>'
)


@pytest.fixture
def ganache(client):
    """Ganache: 200 g of cream; its vegan variant has 150 g of coconut milk for it."""
    cream = ingredient(client, 'Invented cream')['id']
    coconut = ingredient(client, 'Invented coconut milk')['id']
    recipe = post(
        client,
        '/api/recipes',
        {'title': 'Invented ganache', 'lines': [{'quantity_text': '200', 'unit': 'g', 'ingredient_id': cream}]},
    )
    swap = {
        'op': 'replace_line',
        'line_id': recipe['lines'][0]['id'],
        'line': {'quantity_text': '150', 'unit': 'g', 'ingredient_id': coconut},
    }
    path = f'/api/recipes/{recipe["id"]}/variants'
    return recipe, post(client, path, {'name': 'Vegan ganache', 'operations': [swap]})


@pytest.fixture
def job(app, client):
    """The torte imported from its page, in review."""
    app.state.fetch_page = serve_page(TORTE_PAGE)
    return post(client, '/api/imports/url', {'url': 'https://example.com/torte'})


def with_vegan(line, ganache):
    recipe, vegan = ganache
    return line | {'ingredient_id': None, 'sub_recipe_id': recipe['id'], 'sub_recipe_variant_id': vegan['id']}


def picked(draft_line, ganache):
    """A draft line as "Save draft" stores it once the cook picked the vegan ganache: the pick is theirs."""
    return with_vegan(draft_line, ganache) | {'checked': ['ingredient']}


def test_a_variant_set_in_review_is_named_and_used_by_the_recipe_page_and_the_list(client, job, ganache):
    recipe, vegan = ganache
    draft = job['draft']
    # "Save draft" first: the choice is in the draft when the review is opened again.
    kept = draft | {'lines': [draft['lines'][0], picked(draft['lines'][1], ganache)]}
    put(client, f'/api/imports/{job["id"]}/draft', kept)
    draft = get(client, f'/api/imports/{job["id"]}')['draft']
    flour, covering = draft['lines']
    assert (covering['sub_recipe_id'], covering['sub_recipe_variant_id']) == (recipe['id'], vegan['id'])

    lines = [form_line(flour, ingredient_id=FLOUR), with_vegan(form_line(covering), ganache)]
    torte = post(client, f'/api/imports/{job["id"]}/save', review_body(draft, lines))

    line = get(client, f'/api/recipes/{torte["id"]}/view')['lines'][1]
    assert (line['text'], line['display_name']) == ('1×', 'Invented ganache (Vegan ganache)')
    assert line['sub_recipe']['variant'] == {'id': vegan['id'], 'name': 'Vegan ganache'}
    contents = [(inner['text'], inner['name']) for inner in line['sub_recipe']['lines']]
    assert contents == [('150 g', 'Invented coconut milk')]
    items = [item['name'] for item in get(client, f'/api/recipes/{torte["id"]}/shopping-list')['items']]
    assert 'Invented coconut milk' in items and 'Invented cream' not in items


def test_a_variant_set_in_an_imported_variant_is_saved_as_a_change_to_its_base(client, job, ganache):
    recipe, vegan = ganache
    draft = job['draft']
    flour, covering = draft['lines']
    plain = form_line(covering, sub_recipe_id=recipe['id'])
    lines = [form_line(flour, ingredient_id=FLOUR), plain]
    torte = post(client, f'/api/imports/{job["id"]}/save', review_body(draft, lines))
    # A second reading of the page, its one change the ganache: saved as a variant of the torte.
    again = post(client, '/api/imports/url', {'url': 'https://example.com/torte'})
    changed = again['draft'] | {'title': 'Vegan torte', 'lines': [picked(again['draft']['lines'][1], ganache)]}
    put(client, f'/api/imports/{again["id"]}/draft', changed | {'steps': []})

    asked = {'base_recipe_id': torte['id'], 'draft_holds': 'changes_only'}
    proposal = post(client, f'/api/imports/{again["id"]}/variant-proposal', asked, 200)
    switch = {'op': 'switch_sub_variant', 'line_id': torte['lines'][1]['id'], 'variant_id': vegan['id']}
    assert proposal['operations'] == [switch]
    body = {
        'base_recipe_id': torte['id'],
        'name': 'Vegan torte',
        'operations': proposal['operations'],
        'updated_at': proposal['draft_updated_at'],
    }
    variant = post(client, f'/api/imports/{again["id"]}/save-as-variant', body)

    view = get(client, f'/api/recipes/{torte["id"]}/variants/{variant["id"]}/view')
    line = view['lines'][1]
    assert line['display_name'] == 'Invented ganache (Vegan ganache)'
    assert [inner['name'] for inner in line['sub_recipe']['lines']] == ['Invented coconut milk']
    # The torte itself still has the plain one.
    base = get(client, f'/api/recipes/{torte["id"]}/view')['lines'][1]
    assert (base['display_name'], base['sub_recipe']['variant']) == ('Invented ganache', None)
    assert [inner['name'] for inner in base['sub_recipe']['lines']] == ['Invented cream']


def test_a_ganache_used_twice_is_paired_by_its_variant(client, job, ganache):
    """A torte with 1 plain and 1 vegan ganache; its imported variant has the vegan one alone, twice as much (#446)."""
    recipe, vegan = ganache
    draft = job['draft']
    flour, covering = draft['lines']
    plain = form_line(covering, sub_recipe_id=recipe['id'])
    lines = [form_line(flour, ingredient_id=FLOUR), plain, with_vegan(form_line(covering), ganache)]
    torte = post(client, f'/api/imports/{job["id"]}/save', review_body(draft, lines))
    again = post(client, '/api/imports/url', {'url': 'https://example.com/torte'})
    flour, covering = again['draft']['lines']
    double = picked(covering, ganache) | {'quantity_text': '2', 'quantity': 2}
    changed = {
        'title': 'All vegan torte',
        'lines': [flour | {'ingredient_id': FLOUR, 'checked': ['ingredient']}, double],
    }
    put(client, f'/api/imports/{again["id"]}/draft', again['draft'] | changed)

    proposal = post(client, f'/api/imports/{again["id"]}/variant-proposal', {'base_recipe_id': torte['id']}, 200)
    _, plain_id, vegan_id = (line['id'] for line in torte['lines'])
    assert proposal['operations'] == [
        {'op': 'rescale_line', 'line_id': vegan_id, 'factor': 2},
        {'op': 'remove_line', 'line_id': plain_id},
    ]
    assert [(p['base_line_id'], p['change'], p['certain']) for p in proposal['lines'][1:]] == [
        (vegan_id, 'rescale', True),
        (plain_id, 'remove', True),
    ]
    body = {
        'base_recipe_id': torte['id'],
        'name': 'All vegan torte',
        'operations': proposal['operations'],
        'updated_at': proposal['draft_updated_at'],
    }
    variant = post(client, f'/api/imports/{again["id"]}/save-as-variant', body)

    _, only = get(client, f'/api/recipes/{torte["id"]}/variants/{variant["id"]}/view')['lines']
    assert (only['text'], only['display_name']) == ('2×', 'Invented ganache (Vegan ganache)')
    # 2 × 150 g of coconut milk, and none of the plain ganache's cream.
    contents = [(inner['text'], inner['name']) for inner in only['sub_recipe']['lines']]
    assert contents == [('300 g', 'Invented coconut milk')]


@pytest.mark.parametrize('holds', ['changes_only', 'whole_recipe'])
def test_a_vegan_topping_is_found_from_a_line_that_names_no_group(client, job, ganache, holds):
    """A torte with 1 plain ganache and, as its topping, 1 vegan one; the import says "2 vegan ganache" (#446)."""
    recipe, vegan = ganache
    draft = job['draft']
    flour, covering = draft['lines']
    topping = with_vegan(form_line(covering), ganache) | {'group_label': 'Topping'}
    lines = [form_line(flour, ingredient_id=FLOUR), form_line(covering, sub_recipe_id=recipe['id']), topping]
    torte = post(client, f'/api/imports/{job["id"]}/save', review_body(draft, lines))
    _, plain_id, topping_id = (line['id'] for line in torte['lines'])
    again = post(client, '/api/imports/url', {'url': 'https://example.com/torte'})
    double = picked(again['draft']['lines'][1], ganache) | {'quantity_text': '2', 'quantity': 2}
    put(client, f'/api/imports/{again["id"]}/draft', again['draft'] | {'title': 'Rich torte', 'lines': [double]})

    asked = {'base_recipe_id': torte['id'], 'draft_holds': holds}
    proposal = post(client, f'/api/imports/{again["id"]}/variant-proposal', asked, 200)
    ganaches = [
        (p['base_line_id'], p['change'], p['certain'])
        for p in proposal['lines']
        if p['base_line_id'] in (plain_id, topping_id)
    ]
    if holds == 'whole_recipe':  # switched and the topping gone, or the topping moved: both rows are asked about
        assert ganaches == [(plain_id, 'rescale', False), (topping_id, 'remove', False)]
        return
    assert ganaches == [(topping_id, 'rescale', False), (plain_id, 'kept', True)]
    body = {
        'base_recipe_id': torte['id'],
        'name': 'Rich torte',
        'operations': proposal['operations'],
        'updated_at': proposal['draft_updated_at'],
    }
    variant = post(client, f'/api/imports/{again["id"]}/save-as-variant', body)

    view = get(client, f'/api/recipes/{torte["id"]}/variants/{variant["id"]}/view')['lines'][1:]
    # 1 × 200 g of cream as before, and 2 × 150 g of coconut milk on top.
    assert [(line['group_label'], line['text'], line['display_name']) for line in view] == [
        (None, '1×', 'Invented ganache'),
        ('Topping', '2×', 'Invented ganache (Vegan ganache)'),
    ]
    contents = [[(inner['text'], inner['name']) for inner in line['sub_recipe']['lines']] for line in view]
    assert contents == [[('200 g', 'Invented cream')], [('300 g', 'Invented coconut milk')]]


def test_a_vegan_ganache_in_two_groups_is_offered_before_the_plain_one(client, job, ganache):
    """Plain ganache in no group, vegan in "Topping" and in "Side"; the import says "2 vegan ganache" (#471).

    The guess the cook is asked about is one of the vegan lines, never the plain one switched; they answer by pairing
    it with the other one, and the variant saves that.
    """
    recipe, vegan = ganache
    draft = job['draft']
    flour, covering = draft['lines']
    plain = form_line(covering, sub_recipe_id=recipe['id'])
    topping = with_vegan(form_line(covering), ganache) | {'group_label': 'Topping'}
    side = with_vegan(form_line(covering), ganache) | {'group_label': 'Side'}
    lines = [form_line(flour, ingredient_id=FLOUR), plain, topping, side]
    torte = post(client, f'/api/imports/{job["id"]}/save', review_body(draft, lines))
    _, plain_id, topping_id, side_id = (line['id'] for line in torte['lines'])
    again = post(client, '/api/imports/url', {'url': 'https://example.com/torte'})
    double = picked(again['draft']['lines'][1], ganache) | {'quantity_text': '2', 'quantity': 2}
    put(client, f'/api/imports/{again["id"]}/draft', again['draft'] | {'title': 'Rich torte', 'lines': [double]})

    asked = {'base_recipe_id': torte['id'], 'draft_holds': 'changes_only'}
    proposal = post(client, f'/api/imports/{again["id"]}/variant-proposal', asked, 200)
    ganaches = [
        (p['base_line_id'], p['change'], p['certain'])
        for p in proposal['lines']
        if p['base_line_id'] in (plain_id, topping_id, side_id)
    ]
    assert ganaches == [(topping_id, 'rescale', False), (plain_id, 'kept', True), (side_id, 'kept', True)]
    # Each base line says its group, for the review to tell the question's lines apart.
    groups = {line['id']: line['group_label'] for line in proposal['base_lines']}
    assert [groups[i] for i in (plain_id, topping_id, side_id)] == [None, 'Topping', 'Side']

    # The cook says it is the side's.
    asked |= {'line_pairs': [{'draft_line': 0, 'base_line_id': side_id}]}
    proposal = post(client, f'/api/imports/{again["id"]}/variant-proposal', asked, 200)
    assert proposal['operations'] == [{'op': 'rescale_line', 'line_id': side_id, 'factor': 2}]
    body = {
        'base_recipe_id': torte['id'],
        'name': 'Rich torte',
        'operations': proposal['operations'],
        'updated_at': proposal['draft_updated_at'],
    }
    variant = post(client, f'/api/imports/{again["id"]}/save-as-variant', body)

    view = get(client, f'/api/recipes/{torte["id"]}/variants/{variant["id"]}/view')['lines'][1:]
    assert [(line['group_label'], line['text'], line['display_name']) for line in view] == [
        (None, '1×', 'Invented ganache'),
        ('Topping', '1×', 'Invented ganache (Vegan ganache)'),
        ('Side', '2×', 'Invented ganache (Vegan ganache)'),
    ]
    contents = [[(inner['text'], inner['name']) for inner in line['sub_recipe']['lines']] for line in view]
    assert contents == [
        [('200 g', 'Invented cream')],
        [('150 g', 'Invented coconut milk')],
        [('300 g', 'Invented coconut milk')],
    ]
