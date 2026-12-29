"""Import a page holding a base and two variants → one page for all of it (#378): the recipe's review and back, each
variant's changes, the cook's answers and edits in place → one save → the recipe with its variants (#290).

The page is `pages/sponge-card.html`; the model is mocked at the `Extractor` (`serve_app.InventedModel`), answering
with three recipes as a real model is told to: the base whole, each variant as its changes only. Every recipe is
invented, and nothing is sent anywhere. A scan of more pages than the local model takes is read by its first 10, and
the page says so on every card before the save (#585).
"""

import io
import json
import re

from PIL import Image
from playwright.sync_api import Locator, Page, expect

from import_review import edit_line
from recipe_page import open_version, set_units

ID = '[0-9a-f-]{36}'

# In the shape `model_draft.OUTPUT_SCHEMA` asks for.
SPONGE = {
    'kind': 'recipe',
    'variant_of': None,
    'title': 'Invented sponge',
    'description': None,
    'yield_text': None,
    'servings_text': None,
    'work_time_min': None,
    'total_time_min': None,
    'tin_size': None,
    'ingredient_groups': [{'label': None, 'lines': ['200 g all-purpose flour', '100 g butter', '150 g sugar']}],
    'steps': ['Cream the butter and sugar until pale.', 'Fold in the flour and bake for 30 minutes.'],
    'notes': None,
    'changes': [],
    'starts_before_document': False,
    'continues_after_document': False,
    'unsure': [],
    'step_uses': [],
}
LEMON = SPONGE | {
    'kind': 'variant',
    'variant_of': 0,
    'title': 'Invented lemon sponge',
    'ingredient_groups': [{'label': None, 'lines': ['1 lemon']}],
    'steps': ['Grate the lemon zest into the creamed butter.'],
    'changes': ['Add the zest of 1 lemon.'],
}
COCOA = SPONGE | {
    'kind': 'variant',
    'variant_of': 0,
    'title': 'Invented cocoa sponge',
    'ingredient_groups': [{'label': None, 'lines': ['250 g all-purpose flour', '30 g cocoa powder']}],
    'steps': [],
    'changes': ['Use 250 g flour and add 30 g cocoa powder.'],
}


# The almond extract is in the vanilla's category, so the server guesses that it replaces it.
VANILLA_SPONGE = SPONGE | {
    'ingredient_groups': [
        {'label': None, 'lines': ['200 g all-purpose flour', '100 g butter', '1 tsp vanilla extract']}
    ]
}
ALMOND = COCOA | {
    'title': 'Invented almond sponge',
    'ingredient_groups': [{'label': None, 'lines': ['2 tsp almond extract']}],
    'changes': ['Use almond extract.'],
}
WORDS_CHECKED = 'The changes shown do all of this'


def import_and_read(page: Page, start, tmp_path, *recipes: dict):
    """Import the page in the browser and have the model read it: its server, on the page of what was found."""
    reply = tmp_path / 'reply.json'
    reply.write_text(json.dumps({'recipes': recipes}), encoding='utf-8')
    server = start(model_reply=reply)
    page.goto(f'{server.url}/imports')
    page.get_by_label('Address of the page').fill('https://recipes.example/sponge-card')
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    # The page has no recipe data, so the import drafted it from its text alone; the model reads it again.
    page.once('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='Read again with the local model').click()
    # With variants found, the one page takes the review's place by itself.
    expect(page.get_by_role('heading', name=f'Variants found with it ({len(recipes) - 1})')).to_be_visible(
        timeout=20_000
    )
    return server


def card(page: Page, name: str) -> Locator:
    return page.get_by_role('listitem', name=name)


LEFT_OUT = (
    'Only pages 1–10 of 12 were read: the recipe may go on after page 10, so check it against the original, or read it '
    'with Claude.'
)


def test_a_scan_cut_to_ten_pages_says_so_on_every_card_before_the_save(page: Page, start, tmp_path):
    reply = tmp_path / 'reply.json'
    reply.write_text(json.dumps({'recipes': [SPONGE, LEMON]}), encoding='utf-8')
    server = start(model_reply=reply)
    # An invented scan of 12 pages, each a picture over all of it: the local model takes 10.
    pictures, out = [Image.new('RGB', (600, 800), (250, 240, 230)) for _ in range(12)], io.BytesIO()
    pictures[0].save(out, 'PDF', resolution=72, save_all=True, append_images=pictures[1:])
    original = tmp_path / 'sponge-scan.pdf'
    original.write_bytes(out.getvalue())
    page.goto(f'{server.url}/imports')
    page.get_by_role('radio', name='PDF or photo').check()
    page.locator('#import-file').set_input_files(original)
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    page.get_by_role('button', name='Read with the local model').click()
    expect(page.get_by_role('heading', name='Variants found with it (1)')).to_be_visible(timeout=20_000)

    # Each draft says what was left out, the recipe's and the variant's, where the cook sees it before saving.
    recipe = page.get_by_role('region', name='The recipe')
    expect(recipe.locator('.notice-warning')).to_have_text(LEFT_OUT)
    lemon = card(page, 'Invented lemon sponge')
    expect(lemon.locator('.notice-warning').filter(has_text='Only pages')).to_contain_text(LEFT_OUT)
    # And still after a reload: it is stored with each draft.
    page.reload()
    expect(page.get_by_role('region', name='The recipe').locator('.notice-warning')).to_have_text(LEFT_OUT)
    lemon = card(page, 'Invented lemon sponge')
    expect(lemon.locator('.notice-warning').filter(has_text='Only pages')).to_contain_text(LEFT_OUT)

    lemon.get_by_label(WORDS_CHECKED).check()
    page.get_by_role('button', name='Save recipe and 1 variant').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    [recipe] = server.api.get('/api/recipes').json()
    variants = server.api.get(f'/api/recipes/{recipe["id"]}/variants').json()
    assert [v['name'] for v in variants] == ['Invented lemon sponge']


def test_a_base_and_its_variants_are_reviewed_and_saved_on_one_page(page: Page, start, tmp_path):
    server = import_and_read(page, start, tmp_path, SPONGE, LEMON, COCOA)
    base_url = page.url
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented sponge')

    # The recipe's own review: an edit is kept without asking, and "Done" is back at "Review".
    page.get_by_role('link', name='Review the recipe').click()
    page.wait_for_url(f'{base_url}/recipe')
    sugar = edit_line(page, 3).get_by_role('textbox', name='Amount')
    sugar.fill('160 g')
    page.get_by_role('button', name='Done', exact=True).click()
    page.wait_for_url(f'{base_url}#the-recipe')
    expect(page.get_by_role('link', name='Review the recipe')).to_be_focused()

    # The cocoa sponge, in place: its cocoa is wrong.
    cocoa = card(page, 'Invented cocoa sponge')
    expect(cocoa).to_contain_text('Was: 200 g All-purpose flour')
    expect(cocoa).to_contain_text('Now: 250 g all-purpose flour', ignore_case=True)
    cocoa.get_by_role('button', name='Edit this variant').click()
    cocoa.get_by_role('button', name='Change 30 g Cocoa powder').click()
    cocoa.get_by_role('textbox', name='Amount').fill('40 g')
    cocoa.get_by_role('button', name='Done editing').click()
    expect(cocoa).to_contain_text('Now: 40 g Cocoa powder')
    expect(cocoa.get_by_role('button', name='Edit this variant')).to_be_focused()

    # The lemon sponge: a name of its own, and its zest step is the base's first one. Its lemon is edited after that,
    # which must not lose the pairing.
    lemon = card(page, 'Invented lemon sponge')
    lemon.get_by_role('button', name='Edit this variant').click()
    lemon.get_by_label('Variant name').fill('Lemon zest sponge')
    lemon = card(page, 'Lemon zest sponge')
    lemon.get_by_role('button', name='Change Grate the lemon zest').click()
    lemon.get_by_text('Instead of one of the recipe’s?').click()
    lemon.get_by_label('In the original recipe, this step is').select_option(
        label='Step 1: Cream the butter and sugar until pale.'
    )
    expect(lemon.get_by_text('Was: Cream the butter and sugar until pale.')).to_be_visible()
    lemon.get_by_role('button', name='Change 1 Lemon').click()
    lemon.get_by_role('textbox', name='Amount').fill('2')
    lemon.get_by_role('button', name='Done editing').click()
    expect(lemon).to_contain_text('Now: 2 Lemon')
    expect(lemon).to_contain_text('Was: Cream the butter and sugar until pale.')

    # Each states its changes in words: for the cook to check against those shown, before anything can be saved.
    save = page.get_by_role('button', name='Save recipe and 2 variants')
    expect(save).to_be_disabled()
    expect(lemon).to_contain_text('Add the zest of 1 lemon.')
    lemon.get_by_label(WORDS_CHECKED).check()
    reason = page.get_by_role('button', name='Invented cocoa sponge: check 1 point')
    reason.click()
    expect(cocoa).to_be_focused()
    cocoa.get_by_label(WORDS_CHECKED).check()
    save.click()

    # The base recipe, with both variants.
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented sponge')
    switcher = page.get_by_role('navigation', name='Original and variants')
    switcher.get_by_role('button', name='2 variants').click()
    expect(switcher.get_by_role('link', name='Lemon zest sponge')).to_be_visible()
    expect(switcher.get_by_role('link', name='Invented cocoa sponge')).to_be_visible()
    set_units(page, 'As entered')
    lines = page.locator('section.ingredients li.line')
    expect(lines).to_have_count(3)
    expect(lines.nth(0)).to_contain_text('200 g')
    expect(lines.nth(2)).to_contain_text('160 g')

    # The cocoa sponge: 250 g flour (200 × 1.25), the 40 g of cocoa set in its review, the base's butter and
    # sugar kept, the sugar as edited.
    switcher.get_by_role('link', name='Invented cocoa sponge').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}/variants/{ID}(\?.*)?$'))
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented cocoa sponge')
    lines = page.locator('section.ingredients li.line')
    expect(lines).to_have_count(4)
    expect(lines.nth(0)).to_contain_text('250 g')
    expect(lines.nth(0)).to_contain_text('flour', ignore_case=True)
    expect(lines.nth(1)).to_contain_text('40 g')
    expect(lines.nth(1)).to_contain_text('cocoa', ignore_case=True)
    expect(lines.nth(2)).to_contain_text('butter', ignore_case=True)
    expect(lines.nth(3)).to_contain_text('160 g')
    expect(lines.nth(3)).to_contain_text('sugar', ignore_case=True)

    # The lemon sponge: the base's lines with the lemon last, and the zest step in place of the base's first.
    open_version(page, 'Lemon zest sponge')
    expect(page.get_by_role('heading', level=1)).to_have_text('Lemon zest sponge')
    lines = page.locator('section.ingredients li.line')
    expect(lines).to_have_count(4)
    expect(lines.nth(0)).to_contain_text('200 g')
    expect(lines.nth(3)).to_contain_text('lemon', ignore_case=True)

    # And the server holds what the pages show: one recipe, two variants, every import saved.
    [recipe] = server.api.get('/api/recipes').json()
    variants = server.api.get(f'/api/recipes/{recipe["id"]}/variants').json()
    assert sorted(v['name'] for v in variants) == ['Invented cocoa sponge', 'Lemon zest sponge']
    assert server.api.get('/api/imports').json() == []
    lemon_variant = next(v for v in variants if v['name'] == 'Lemon zest sponge')
    view = server.api.get(f'/api/recipes/{recipe["id"]}/variants/{lemon_variant["id"]}/view').json()
    assert [step['text'] for step in view['steps']] == [
        'Grate the lemon zest into the creamed butter.',
        'Fold in the flour and bake for 30 minutes.',
    ]


def test_text_left_in_a_variants_tag_box_stops_done_and_is_no_tag(page: Page, start, tmp_path):
    """A variant reviewed beside its base is stored as it is typed, and "Done" is a link back to them (#383)."""
    server = import_and_read(page, start, tmp_path, SPONGE, LEMON)
    base_url = page.url
    jobs = [server.api.get(f'/api/imports/{job["id"]}').json() for job in server.api.get('/api/imports').json()]
    [lemon] = [job['id'] for job in jobs if job['draft']['title'] == 'Invented lemon sponge']
    page.goto(f'{server.url}/imports/{lemon}')
    page.get_by_role('button', name='Add tag').click()
    box = page.get_by_role('textbox', name='Tag 1')
    box.fill('Citrus thing')
    expect(page.get_by_text('Progress kept.')).to_be_visible()
    page.get_by_role('link', name='Done', exact=True).click()
    expect(box).to_be_focused()
    expect(box).to_have_value('Citrus thing')
    expect(box).to_have_accessible_description('Pick a tag from the list or create it, or remove this one.')
    assert page.url == f'{server.url}/imports/{lemon}'
    assert server.api.get(f'/api/imports/{lemon}').json()['draft']['tags'] == []

    # A tag there is, picked: Done goes back, and the variant adds it.
    box.fill('Sponge cak')
    page.get_by_role('button', name='Sponge cakes').click()
    page.get_by_role('link', name='Done', exact=True).click()
    page.wait_for_url(f'{base_url}#variant-{lemon}')
    expect(card(page, 'Invented lemon sponge')).to_contain_text('1 tag added, of: Sponge cakes')
    assert [tag['name'] for tag in server.api.get(f'/api/imports/{lemon}').json()['draft']['tags']] == ['Sponge cakes']


def test_a_tag_created_in_a_variants_review_is_on_the_saved_variant(page: Page, start, tmp_path):
    """Two new tags: one the cook creates in the variant's review, one only read from the source (#448)."""
    server = import_and_read(page, start, tmp_path, SPONGE, LEMON)
    base_url = page.url
    [lemon] = [job['id'] for job in server.api.get('/api/imports').json() if job['title'] == 'Invented lemon sponge']
    path = f'/api/imports/{lemon}'
    draft = server.api.get(path).json()['draft'] | {'tags': [{'name': 'Invented picnic', 'kind': 'occasion'}]}
    assert server.api.put(f'{path}/draft', json=draft).status_code == 200

    def names() -> list[str]:
        return [tag['name'] for tag in server.api.get('/api/tags').json() if tag['name'].startswith('Invented')]

    page.reload()
    card_of = card(page, 'Invented lemon sponge')
    expect(card_of).to_contain_text(
        'No tag "Invented picnic" yet: to add it, press "Create tag" under Tags in this variant\'s full review.'
    )
    card_of.get_by_role('button', name='Edit this variant').click()
    card_of.get_by_role('link', name='Open its full review').click()
    page.wait_for_url(f'{server.url}/imports/{lemon}')
    expect(page.get_by_role('button', name='Create tag “Invented picnic”')).to_be_visible()
    page.get_by_role('button', name='Add tag').click()
    page.get_by_role('textbox', name='Tag 2').fill('Invented citrus')
    page.get_by_role('button', name='Create tag “Invented citrus”').click()
    page.get_by_role('link', name='Done', exact=True).click()
    page.wait_for_url(f'{base_url}#variant-{lemon}')

    # Told apart after a reload too; nothing is created before the save.
    page.reload()
    expect(card_of).to_contain_text('1 new tag, created when this is saved: Invented citrus')
    expect(card_of).to_contain_text('No tag "Invented picnic" yet')
    expect(card_of).not_to_contain_text('No tag "Invented citrus" yet')
    assert names() == []
    card_of.get_by_label('I have checked this: save the variant as shown').check()
    page.get_by_role('button', name='Save recipe and 1 variant').click()

    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    assert names() == ['Invented citrus']
    open_version(page, 'Invented lemon sponge')
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented lemon sponge')
    expect(page.get_by_text('Invented citrus')).to_be_visible()
    [recipe] = server.api.get('/api/recipes').json()
    [variant] = server.api.get(f'/api/recipes/{recipe["id"]}/variants').json()
    view = server.api.get(f'/api/recipes/{recipe["id"]}/variants/{variant["id"]}/view').json()
    assert [tag['name'] for tag in view['tags']] == ['Invented citrus']


PLUM = SPONGE | {
    'title': 'Invented plum cake',
    'ingredient_groups': [
        {'label': None, 'lines': ['200 g all-purpose flour', '120 g invented plum puree', '150 g sugar']}
    ],
    'steps': ['Whisk everything until smooth.', 'Bake for 30 minutes.'],
}
PLAIN = PLUM | {
    'kind': 'variant',
    'variant_of': 0,
    'title': 'Invented plain cake',
    'ingredient_groups': [{'label': None, 'lines': ['110 ml water']}],
    'steps': [],
    'changes': ['Use water instead of the plum puree.'],
}


def test_a_base_ingredient_not_matched_to_the_catalogue_is_shown_then_resolved_and_paired(page: Page, start, tmp_path):
    """The variant replaces the one base ingredient no catalogue has (#318): said at once, paired once created."""
    server = import_and_read(page, start, tmp_path, PLUM, PLAIN)
    base_url = page.url
    plain = card(page, 'Invented plain cake')
    expect(plain).to_contain_text('1 ingredient of the recipe can’t be compared yet')
    save = page.get_by_role('button', name='Save recipe and 1 variant')
    expect(save).to_be_disabled()
    expect(page.get_by_text('1 thing needs you')).to_be_visible()

    # Resolved in the recipe's review, which opens at it.
    page.get_by_role('link', name='Review the recipe').click()
    puree = page.get_by_role('listitem', name='Ingredient 2')
    expect(puree).to_be_focused()
    expect(puree).to_contain_text('matches nothing in your ingredients')
    puree.get_by_role('button', name='Create “').click()
    puree.get_by_role('button', name='Create', exact=True).click()
    expect(puree).not_to_contain_text('matches nothing in your ingredients')
    page.get_by_role('button', name='Done', exact=True).click()
    page.wait_for_url(f'{base_url}#the-recipe')
    expect(page.get_by_text('1 thing needs you')).to_have_count(0)

    # Now it can be paired, and what is shown is what is saved.
    expect(plain).not_to_contain_text('compared yet')
    plain.get_by_role('button', name='Edit this variant').click()
    plain.get_by_role('button', name='Change 110 ml Water').click()
    plain.get_by_text('Instead of one of the recipe’s?').click()
    plain.get_by_label('In the original recipe, this ingredient is').select_option(label='120 g Invented plum puree')
    plain.get_by_role('button', name='Done editing').click()
    expect(plain).to_contain_text('Was: 120 g Invented plum puree')
    plain.get_by_label(WORDS_CHECKED).check()
    save.click()

    # Saved with its variant, the recipe uses the puree created here: its details are offered, and skipped (#532).
    page.wait_for_url(f'{base_url}/new-ingredients')
    expect(page.get_by_role('listitem', name=re.compile('^Invented plum puree'))).to_be_visible()
    page.get_by_role('button', name='Skip, open the recipe').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    [recipe] = server.api.get('/api/recipes').json()
    [variant] = server.api.get(f'/api/recipes/{recipe["id"]}/variants').json()
    assert (recipe['title'], variant['name']) == ('Invented plum cake', 'Invented plain cake')
    page.goto(f'{server.url}/recipes/{recipe["id"]}/variants/{variant["id"]}')
    set_units(page, 'As entered')
    lines = page.locator('section.ingredients li.line')
    expect(lines).to_have_count(3)
    expect(lines.nth(0)).to_contain_text('200 g')
    expect(lines.nth(1)).to_contain_text('110 ml')
    expect(lines.nth(1)).to_contain_text('water', ignore_case=True)
    expect(lines.nth(2)).to_contain_text('150 g')
    page.goto(f'{server.url}/recipes/{recipe["id"]}')
    set_units(page, 'As entered')
    expect(lines).to_have_count(3)
    expect(lines.nth(1)).to_contain_text('120 g')
    expect(lines.nth(1)).to_contain_text('invented plum puree', ignore_case=True)


def test_later_keeps_everything_and_a_variant_left_out_stays_in_review(page: Page, start, tmp_path):
    server = import_and_read(page, start, tmp_path, VANILLA_SPONGE, COCOA, ALMOND)
    base_url = page.url
    cocoa, almond = card(page, 'Invented cocoa sponge'), card(page, 'Invented almond sponge')

    # A guess is asked about, and holds the save until it is answered.
    almond.get_by_role('button', name='As well').click()
    almond.get_by_label(WORDS_CHECKED).check()
    # Kept both ways the cook can leave: "Later" straight after typing, with no save asked for.
    cocoa.get_by_role('button', name='Edit this variant').click()
    cocoa.get_by_role('button', name='Change 30 g Cocoa powder').click()
    cocoa.get_by_role('textbox', name='Amount').fill('45 g')
    page.get_by_role('link', name='Later').click()
    page.wait_for_url(f'{server.url}/imports')
    waiting = page.get_by_role('region', name='Waiting for review')
    base_item = waiting.get_by_role('listitem').filter(has=page.get_by_role('link', name='Invented sponge')).first
    expect(base_item.get_by_role('listitem')).to_have_count(2)

    # Another day: a new tab, opened from the list at the variant's card.
    page = page.context.new_page()
    page.goto(f'{server.url}/imports')
    page.get_by_role('link', name='Invented almond sponge').click()
    page.wait_for_url(re.compile(re.escape(base_url) + '#variant-'))
    cocoa, almond = card(page, 'Invented cocoa sponge'), card(page, 'Invented almond sponge')
    expect(almond).to_be_focused()
    expect(almond.get_by_role('button', name='As well')).to_have_attribute('aria-pressed', 'true')
    expect(almond.get_by_label(WORDS_CHECKED)).to_be_checked()
    expect(cocoa).to_contain_text('Now: 45 g Cocoa powder')

    almond.get_by_role('checkbox', name='Invented almond sponge').uncheck()
    cocoa.get_by_label(WORDS_CHECKED).check()
    page.get_by_role('button', name='Save recipe and 1 variant').click()

    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    switcher = page.get_by_role('navigation', name='Original and variants')
    expect(switcher.get_by_role('button', name='1 variant')).to_be_visible()
    open_version(page, 'Invented cocoa sponge')
    page.wait_for_url(re.compile(rf'/recipes/{ID}/variants/{ID}(\?.*)?$'))
    set_units(page, 'As entered')
    expect(page.locator('section.ingredients li.line').nth(1)).to_contain_text('45 g')

    # Only the variant left out still waits; its base is a recipe now, and it is saved on that from its own page.
    page.goto(f'{server.url}/imports')
    waiting = page.get_by_role('region', name='Waiting for review')
    expect(waiting.get_by_role('listitem')).to_have_count(1)
    waiting.get_by_role('link', name='Invented almond sponge').click()
    save_as = page.locator('#variant-save')
    expect(save_as.get_by_label('The recipe it was read beside')).to_be_checked()
    save_as.get_by_label('I have checked these: save the variant as proposed').check()
    save_as.get_by_role('button', name='Save as a variant').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    [recipe] = server.api.get('/api/recipes').json()
    names = [variant['name'] for variant in server.api.get(f'/api/recipes/{recipe["id"]}/variants').json()]
    assert sorted(names) == ['Invented almond sponge', 'Invented cocoa sponge']
    assert server.api.get('/api/imports').json() == []


def test_an_older_amount_can_be_read_again_and_a_long_name_must_be_shortened(page: Page, start, tmp_path):
    server = import_and_read(page, start, tmp_path, SPONGE, COCOA)
    # The recipe's butter and the variant's flour, as drafts stored before "1 lb 2 oz" was summed have them: the first
    # number alone.
    waiting = {job['title']: job['id'] for job in server.api.get('/api/imports').json()}
    for title, index in (('Invented sponge', 1), ('Invented cocoa sponge', 0)):
        path = f'/api/imports/{waiting[title]}'
        draft = server.api.get(path).json()['draft']
        draft['lines'][index] |= {'quantity_text': '1 lb 2 oz', 'quantity': 1, 'unit': 'lb'}
        assert server.api.put(f'{path}/draft', json=draft).status_code == 200
    page.reload()

    # The recipe cannot be saved so: its card says why, and its review offers to read the amount again.
    expect(page.get_by_text("'1 lb 2 oz' reads 1.125, but the quantity is 1.0.").first).to_be_visible()
    page.get_by_role('link', name='Review the recipe').click()
    row = page.get_by_role('listitem', name='Ingredient 2')
    expect(row.get_by_text('Read as 1 lb when it was saved.')).to_be_visible()
    row.get_by_role('button', name='Read as 1 lb 2 oz (1.125 lb)').click()
    page.get_by_role('button', name='Done', exact=True).click()

    # So does the variant's, edited in place.
    cocoa = card(page, 'Invented cocoa sponge')
    cocoa.get_by_role('button', name='Edit this variant').click()
    cocoa.get_by_role('button', name='Change 1 lb 2 oz All-purpose flour').click()
    expect(cocoa.get_by_text('Read as 1 lb when it was saved.')).to_be_visible()
    cocoa.get_by_role('button', name='Read as 1 lb 2 oz (1.125 lb)').click()
    expect(cocoa.get_by_text('= 1.125 lb')).to_be_visible()

    # Its name is too long: said beside it as it is typed, on its card, and by the button it holds.
    name = cocoa.get_by_label('Variant name')
    long = 'Invented sponge with rather too much sifted cocoa in it'  # 55
    name.fill(long)
    too_long = 'At most 50 characters, and this is 55: shorten it.'
    expect(name).to_have_accessible_description(too_long)
    cocoa = card(page, long)
    cocoa.get_by_role('button', name='Done editing').click()
    expect(cocoa).to_contain_text(too_long)
    save = page.get_by_role('button', name='Save recipe and 1 variant')
    expect(save).to_be_disabled()
    page.get_by_role('button', name='shorten its name (at most 50 characters)').click()
    expect(cocoa).to_be_focused()
    cocoa.get_by_role('button', name='Edit this variant').click()
    cocoa.get_by_label('Variant name').fill('Cocoa sponge')
    cocoa = card(page, 'Cocoa sponge')
    cocoa.get_by_role('button', name='Done editing').click()
    cocoa.get_by_label(WORDS_CHECKED).check()
    save.click()

    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    [recipe] = server.api.get('/api/recipes').json()
    path = f'/api/recipes/{recipe["id"]}'
    butter = server.api.get(path).json()['lines'][1]
    [variant] = server.api.get(f'{path}/variants').json()
    flour = server.api.get(f'{path}/variants/{variant["id"]}/resolved').json()['lines'][0]
    assert variant['name'] == 'Cocoa sponge'
    for line in (butter, flour):
        assert (line['quantity_text'], line['quantity'], line['unit']) == ('1 lb 2 oz', 1.125, 'lb')


def test_a_draft_changed_on_another_device_is_never_written_over(page: Page, browser, start, tmp_path):
    server = import_and_read(page, start, tmp_path, SPONGE, COCOA)
    waiting = {job['title']: job['id'] for job in server.api.get('/api/imports').json()}
    stored = f'/api/imports/{waiting["Invented cocoa sponge"]}'

    def amounts() -> list[str]:
        return [line['quantity_text'] for line in server.api.get(stored).json()['draft']['lines']]

    def open_cocoa(on: Page) -> Locator:
        cocoa = card(on, 'Invented cocoa sponge')
        cocoa.get_by_role('button', name='Edit this variant').click()
        cocoa.get_by_role('button', name='Change 30 g Cocoa powder').click()
        return cocoa

    # The same variant is open on a phone and on the PC. The PC changes the cocoa first.
    phone = open_cocoa(page)
    context = browser.new_context()
    context.set_default_timeout(10_000)
    pc_page = context.new_page()
    pc_page.goto(page.url)
    pc = open_cocoa(pc_page)
    pc.get_by_role('textbox', name='Amount').fill('45 g')
    pc.get_by_role('button', name='Done editing').click()
    expect(pc).to_contain_text('Now: 45 g Cocoa powder')
    context.close()
    assert amounts() == ['250 g', '45 g']

    # The phone's edit is refused, said, and still on screen; reloaded, it goes on from the PC's.
    phone.get_by_role('textbox', name='Amount').fill('35 g')
    notice = phone.get_by_role('alert').filter(has_text='This draft was changed elsewhere')
    expect(notice).to_be_visible()
    expect(phone.get_by_role('textbox', name='Amount')).to_have_value('35 g')
    assert amounts() == ['250 g', '45 g']
    notice.get_by_role('button', name='Reload').click()
    expect(notice).to_have_count(0)
    phone.get_by_role('button', name='Change 45 g Cocoa powder').click()
    phone.get_by_role('textbox', name='Amount').fill('50 g')
    phone.get_by_role('button', name='Done editing').click()
    phone.get_by_label(WORDS_CHECKED).check()
    page.get_by_role('button', name='Save recipe and 1 variant').click()
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    [recipe] = server.api.get('/api/recipes').json()
    path = f'/api/recipes/{recipe["id"]}/variants'
    [variant] = server.api.get(path).json()
    lines = server.api.get(f'{path}/{variant["id"]}/resolved').json()['lines']
    assert [line['quantity'] for line in lines] == [250, 50, 100, 150]
