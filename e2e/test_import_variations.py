"""Import a page holding a base and two variations → review them in the order the page says (#323) → "Save base + all
variations" → the base recipe shows both variants, each resolved to the page's changes (#290).

The page is `pages/sponge-card.html`; the model is mocked at the `Extractor` (`serve_app.InventedModel`), answering
with three recipes as a real model is told to: the base whole, each variation as its changes only. Every recipe is
invented, and nothing is sent anywhere.
"""

import json
import re

from playwright.sync_api import Page, expect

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


def test_a_base_and_its_variations_are_reviewed_in_order_and_saved_together(page: Page, start, tmp_path):
    reply = tmp_path / 'reply.json'
    reply.write_text(json.dumps({'recipes': [SPONGE, LEMON, COCOA]}), encoding='utf-8')
    server = start(model_reply=reply)

    page.goto(f'{server.url}/imports')
    page.get_by_label('Address of the page').fill('https://recipes.example/sponge-card')
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    # The page has no recipe data, so the import drafted it from its text alone; the model reads it again.
    page.once('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='Read again with the local model').click()
    expect(page.get_by_label('Title', exact=True)).to_have_value('Invented sponge', timeout=20_000)

    # The base first: an edit, kept with "Save progress", which points to the variations.
    base_url = page.url
    variations = page.get_by_role('region', name='Its variations')
    expect(variations).to_contain_text('Check this recipe and save progress, then open each variation')
    sugar = page.get_by_role('listitem', name='Ingredient 3').get_by_role('textbox', name='Amount')
    sugar.fill('160 g')
    page.get_by_role('button', name='Save progress').click()
    page.get_by_role('link', name='Next: its variations').click()
    expect(variations.get_by_role('heading', name='Its variations')).to_be_in_viewport()

    # Then the cocoa sponge, from its link in sight: its cocoa is wrong, fixed and kept, and back to the base.
    variations.get_by_role('link', name='Open its review (Invented cocoa sponge)').click()
    expect(page.get_by_label('Title', exact=True)).to_have_value('Invented cocoa sponge')
    expect(page.get_by_text('A variation of Invented sponge')).to_be_in_viewport()
    page.get_by_role('listitem', name='Ingredient 2').get_by_role('textbox', name='Amount').fill('40 g')
    page.get_by_role('button', name='Save progress').click()
    page.get_by_role('link', name='Back to Invented sponge').click()
    page.wait_for_url(f'{base_url}#variant-save')
    expect(page.get_by_label('Title', exact=True)).to_have_value('Invented sponge')
    expect(variations.get_by_role('heading', name='Its variations')).to_be_in_viewport()

    # Then the lemon sponge: its zest step is the base's first one, and the variant has a name of its own. Both are
    # chosen before its title is edited, and must outlast "Save progress" and the way back.
    variations.get_by_role('link', name='Open its review (Invented lemon sponge)').click()
    expect(page.get_by_label('Title', exact=True)).to_have_value('Invented lemon sponge')
    save_as = page.locator('#variant-save')
    zest = save_as.locator('.proposal-row').filter(has_text='Grate the lemon zest')
    zest.get_by_label('In the base, this step is').select_option(label='Step 1: Cream the butter and sugar until pale.')
    expect(zest).to_contain_text('paired by you')
    save_as.get_by_label('Variant name').fill('Lemon zest sponge')
    page.get_by_role('listitem', name='Ingredient 1').get_by_role('textbox', name='Amount').fill('2')
    page.get_by_role('button', name='Save progress').click()
    back = page.get_by_role('link', name='Back to Invented sponge')
    expect(back).to_be_visible()
    expect(zest).to_contain_text('paired by you')
    expect(save_as.get_by_label('Variant name')).to_have_value('Lemon zest sponge')
    back.click()
    page.wait_for_url(f'{base_url}#variant-save')

    # The base's page lists the two variations read beside it, both ticked, each proposed against this draft.
    lemon = variations.get_by_role('checkbox', name='Invented lemon sponge')
    cocoa = variations.get_by_role('checkbox', name='Invented cocoa sponge')
    expect(lemon).to_be_checked()
    expect(cocoa).to_be_checked()
    # The lemon is added after the base's last line, a guess (no line of its own before it); the cocoa sponge
    # changes the flour (×1.25) and adds the cocoa.
    lemon_item = variations.locator('.variation-checklist > li').filter(
        has=page.get_by_role('checkbox', name='Invented lemon sponge')
    )
    # Each states its changes in words: for the cook to check against the proposal, before anything can be saved.
    expect(lemon_item).to_contain_text('Still to do: check 1 point in “Its changes”. Or untick it.')
    expect(lemon_item).to_contain_text('Add the zest of 1 lemon.')
    save = variations.get_by_role('button', name='Save base + all variations')
    expect(save).to_be_disabled()
    checked = 'I have checked these: save the variant as proposed'
    lemon_item.get_by_text('Its changes', exact=True).click()
    expect(lemon_item.get_by_text('To be saved as “Lemon zest sponge”.')).to_be_visible()
    expect(lemon_item.get_by_label('Variant name')).to_have_value('Lemon zest sponge')
    lemon_item.get_by_label(checked).check()
    expect(lemon_item).to_contain_text('Ready. Changes 1 ingredient and 1 step.')
    cocoa_item = variations.locator('.variation-checklist > li').filter(
        has=page.get_by_role('checkbox', name='Invented cocoa sponge')
    )
    cocoa_item.get_by_text('Its changes', exact=True).click()
    expect(cocoa_item.locator('.proposal-row').first).to_contain_text('Amount changed (×1.25)')
    cocoa_item.get_by_label(checked).check()
    expect(cocoa_item).to_contain_text('Ready. Changes 2 ingredients.')

    save.click()

    # The base recipe, with both variants.
    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    expect(page.get_by_role('heading', level=1)).to_have_text('Invented sponge')
    switcher = page.get_by_role('navigation', name='Base recipe and variants')
    expect(switcher.get_by_role('link', name='Lemon zest sponge')).to_be_visible()
    expect(switcher.get_by_role('link', name='Invented cocoa sponge')).to_be_visible()
    page.get_by_label('As entered').check()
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
    page.get_by_role('navigation', name='Base recipe and variants').get_by_role(
        'link', name='Lemon zest sponge'
    ).click()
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
    """The variation replaces the one base ingredient no catalogue has (#318): seen at once, paired once created."""
    reply = tmp_path / 'reply.json'
    reply.write_text(json.dumps({'recipes': [PLUM, PLAIN]}), encoding='utf-8')
    server = start(model_reply=reply)
    page.goto(f'{server.url}/imports')
    page.get_by_label('Address of the page').fill('https://recipes.example/sponge-card')
    page.get_by_role('button', name='Import', exact=True).click()
    page.wait_for_url(re.compile(rf'/imports/{ID}$'))
    page.once('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='Read again with the local model').click()
    expect(page.get_by_label('Title', exact=True)).to_have_value('Invented plum cake', timeout=20_000)
    base_url = page.url
    variations = page.get_by_role('region', name='Its variations')
    variations.get_by_text('Its changes', exact=True).click()
    expect(variations.locator('.change-unread')).to_contain_text('Not matched to your catalogue yet')
    expect(variations.get_by_role('button', name='Save base + all variations')).to_be_disabled()

    # The variation's page shows the puree in its place, and won't save; its link leads to the base.
    variations.get_by_role('link', name='Open its review (Invented plain cake)').click()
    expect(page.get_by_label('Title', exact=True)).to_have_value('Invented plain cake')
    save_as = page.locator('#variant-save')
    rows = save_as.locator('.proposal-row')
    unmatched = save_as.locator('.change-unread')
    expect(unmatched).to_have_text('Not matched to your catalogue yet120 g invented plum puree')
    expect(rows.filter(has_text='110 ml Water')).to_contain_text('Added')
    checked = save_as.get_by_label('I have checked these: save the variant as proposed')
    checked.check()
    save = save_as.get_by_role('button', name='Save base and this variant')
    expect(save).to_be_disabled()
    expect(save_as).to_contain_text('Invented plum cake: 1 ingredient to pick or create.')
    save_as.get_by_role('link', name='the review of Invented plum cake').click()
    page.wait_for_url(base_url)

    # Resolved in the base's review.
    puree = page.get_by_role('listitem', name='Ingredient 2')
    puree.get_by_role('button', name='Create', exact=True).click()
    expect(puree.get_by_label('Or create a new ingredient')).to_have_count(0)
    page.get_by_role('button', name='Save progress').click()
    page.get_by_role('link', name='Next: its variations').click()
    variations.get_by_role('link', name='Open its review (Invented plain cake)').click()

    # Now it can be paired, and what is shown is what is saved.
    water = rows.filter(has_text='110 ml Water')
    expect(water).to_contain_text('Added')
    expect(unmatched).to_have_count(0)
    water.get_by_label('In the base, this ingredient is').select_option(label='120 g Invented plum puree')
    expect(water).to_contain_text('Replaced')
    expect(water).to_contain_text('paired by you')
    checked.check()
    save.click()

    page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))
    [recipe] = server.api.get('/api/recipes').json()
    [variant] = server.api.get(f'/api/recipes/{recipe["id"]}/variants').json()
    assert (recipe['title'], variant['name']) == ('Invented plum cake', 'Invented plain cake')
    page.goto(f'{server.url}/recipes/{recipe["id"]}/variants/{variant["id"]}')
    page.get_by_label('As entered').check()
    lines = page.locator('section.ingredients li.line')
    expect(lines).to_have_count(3)
    expect(lines.nth(0)).to_contain_text('200 g')
    expect(lines.nth(1)).to_contain_text('110 ml')
    expect(lines.nth(1)).to_contain_text('water', ignore_case=True)
    expect(lines.nth(2)).to_contain_text('150 g')
    page.goto(f'{server.url}/recipes/{recipe["id"]}')
    page.get_by_label('As entered').check()
    expect(lines).to_have_count(3)
    expect(lines.nth(1)).to_contain_text('120 g')
    expect(lines.nth(1)).to_contain_text('invented plum puree', ignore_case=True)
