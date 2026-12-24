"""Import → review → set a line to a sub-recipe's variant → save → read back (#343, #425).

The recipe page must name the variant ("Invented ganache (Vegan ganache)") and show its contents, not the plain
recipe's; so must the shopping list. Once in the ordinary review, and once in an import's variant, whose choice is
saved as a change to its base.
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
    """A draft line as "Keep for later" stores it once the cook picked the vegan ganache: the pick is theirs."""
    return with_vegan(draft_line, ganache) | {'checked': ['ingredient']}


def test_a_variant_set_in_review_is_named_and_used_by_the_recipe_page_and_the_list(client, job, ganache):
    recipe, vegan = ganache
    draft = job['draft']
    # "Keep for later" first: the choice is in the draft when the review is opened again.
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
