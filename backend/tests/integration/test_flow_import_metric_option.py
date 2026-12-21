"""Import a page with a metric option -> review -> save -> read back (#222's golden path for the metric option).

The invented page is shaped like a WP Recipe Maker one: its JSON-LD lists the site's default US amounts, and its
recipe script gives each ingredient's metric amount. The draft takes the metric one; the cook saves the draft as the
review form sends it (`flows.form_line`), and the stored recipe, its view and its scaled view read in grams.
"""

import json

import pytest
from flows import FLOUR, form_line, get, post, review_body, serve_page

LD = {
    '@context': 'https://schema.org',
    '@type': 'Recipe',
    'name': 'Invented pandan dumplings',
    'recipeIngredient': ['8 oz all-purpose flour', '1 pinch salt'],
    'recipeInstructions': ['Knead, fill and boil.'],
}
WPRM = {
    'recipe-9001': {
        'name': 'Invented pandan dumplings',
        'originalSystem': 1,
        'ingredients': [
            # The site's own metric amount for 8 oz of flour is 250 g (its rounding: 8 x 28.35 = 226.8).
            {'amount': '8', 'unit': 'oz', 'name': 'all-purpose flour', 'notes': '', 'type': 'ingredient',
             'converted': {'2': {'amount': '250', 'unit': 'g', 'unit_id': 1}}},
            {'amount': '1', 'unit': 'pinch', 'name': 'salt', 'notes': '', 'type': 'ingredient'},
        ],
    }
}  # fmt: skip
PAGE = (
    '<!doctype html><html><head>'
    f'<script type="application/ld+json">{json.dumps(LD)}</script></head><body>'
    '<button class="wprm-unit-conversion" data-system="1" aria-label="Change unit system to US Customary">US</button>'
    '<button class="wprm-unit-conversion" data-system="2" aria-label="Change unit system to Metric">Metric</button>'
    f'<script>window.wprm_recipes = {json.dumps(WPRM)}</script>'
    '</body></html>'
).encode()


@pytest.fixture
def job(app, client):
    """The dumplings imported from their URL, in review."""
    app.state.fetch_page = serve_page(PAGE)
    return post(client, '/api/imports/url', {'url': 'https://example.com/pandan-dumplings'})


def test_a_page_with_a_metric_option_is_saved_and_read_back_in_its_metric_amounts(client, job):
    draft = job['draft']
    flour, salt = draft['lines']
    # In review: the flour in the site's grams, its line as written beside it; the salt has no conversion.
    assert (flour['text'], flour['quantity_text'], flour['quantity'], flour['unit']) == (
        '8 oz all-purpose flour',
        '250 g',
        250,
        'g',
    )
    assert flour['ingredient_id'] == FLOUR  # the catalogue's own name: matched
    assert (salt['text'], salt['quantity_text'], salt['quantity'], salt['unit']) == (
        '1 pinch salt',
        '1 pinch',
        1,
        'pinch',
    )
    assert "Metric amounts were taken from the site's metric option" in draft['notes']

    salt_id = post(client, '/api/ingredients', {'name': 'Invented flaky salt'})['id']
    body = review_body(draft, [form_line(flour, ingredient_id=FLOUR), form_line(salt, ingredient_id=salt_id)])
    assert body['lines'][0]['quantity'] == 250  # the amount text left as read: the import's number goes along
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)

    stored = get(client, f'/api/recipes/{recipe["id"]}')
    assert [
        (line['quantity_text'], line['quantity'], line['unit'], line['ingredient_id']) for line in stored['lines']
    ] == [
        ('250 g', 250, 'g', FLOUR),
        ('1 pinch', 1, 'pinch', salt_id),
    ]
    assert "Metric amounts were taken from the site's metric option" in stored['notes']
    # Viewed as entered: 250 g; doubled: 250 g x 2 = 500 g, 1 pinch x 2 = 2 pinches.
    view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered')
    assert view['lines'][0]['text'] == '250 g'
    scaled = get(client, f'/api/recipes/{recipe["id"]}/scaled', factor=2)
    assert [line['quantity'] for line in scaled['recipe']['lines']] == [500, 2]
