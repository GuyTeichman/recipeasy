"""The variant page warns when the original changes a detail the variant set for itself (#287 Q4, option A).

Create a base → a variant with its own notes and yield → edit the base's notes → the variant's page shows the banner,
comparing the variant's notes with the base's then and now → "Keep mine" clears it, and a reload keeps it cleared →
edit the base's notes and yield again → the banner lists both → "Use the original's" on the notes: the page shows the
base's notes, the yield is still the variant's own and still warned, and a reload shows the same → "Use the original's"
on the yield: the banner goes, the page makes the base's 3 layers, and the variant's patch is empty.
"""

import re

from playwright.sync_api import Locator, Page, expect
from recipeasy.api.recipe_requests import RecipeReplace


def edit_base(server, recipe_id: str, **changes) -> None:
    """Save the base as stored with `changes`, as its editor would."""
    base = server.api.get(f'/api/recipes/{recipe_id}').json()
    body = {name: value for name, value in base.items() if name in RecipeReplace.model_fields}
    edited = server.api.put(f'/api/recipes/{recipe_id}', json=body | changes)
    assert edited.status_code == 200, edited.text


def banner(page: Page, details: str) -> Locator:
    return page.get_by_role('region', name=f'Invented lemon sponge changed {details} you set for this variant')


def detail(page: Page, name: str) -> Locator:
    return page.locator('section.base-changed details').filter(has=page.locator('summary', has_text=name))


def compared(page: Page, name: str) -> list[str]:
    """Yours, the original then, the original now: each as the banner shows it."""
    return detail(page, name).locator('dd').all_inner_texts()


def test_the_original_changing_a_variants_own_notes_is_warned_kept_and_given_back(page: Page, server):
    created = server.api.post(
        '/api/recipes',
        json={
            'title': 'Invented lemon sponge',
            'notes': 'Cool in the tin.',
            'yield_quantity': 2,
            'yield_unit': 'layers',
        },
    )
    assert created.status_code == 201, created.text
    base_id = created.json()['id']
    own = {
        'op': 'set_meta',
        'notes': 'Cool on a wire rack.',
        'yield_quantity': 24,
        'yield_unit': 'cupcakes',
        'yield_label': None,
        'extra_yields': [],
    }
    created = server.api.post(f'/api/recipes/{base_id}/variants', json={'name': 'Cupcakes', 'operations': [own]})
    assert created.status_code == 201, created.text
    variant = f'/recipes/{base_id}/variants/{created.json()["id"]}'

    # Nothing changed on the base yet: no warning.
    page.goto(f'{server.url}{variant}')
    expect(page.get_by_role('heading', level=1, name='Cupcakes')).to_be_visible()
    expect(page.locator('section.base-changed')).to_have_count(0)

    edit_base(server, base_id, notes='Cool in the tin for 15 minutes.')
    page.reload()
    expect(banner(page, '1 detail')).to_be_visible()
    assert compared(page, 'Notes') == ['Cool on a wire rack.', 'Cool in the tin.', 'Cool in the tin for 15 minutes.']
    # The page itself still shows the variant's own notes.
    expect(page.locator('p.notes')).to_have_text('Cool on a wire rack.')

    detail(page, 'Notes').get_by_role('button', name='Keep mine').click()
    expect(page.locator('section.base-changed')).to_have_count(0)
    expect(page.get_by_role('heading', level=1, name='Cupcakes')).to_be_focused()
    # Kept: the record is now the base's notes as they are; the variant's own value is unchanged.
    stored = server.api.get(f'/api{variant}').json()['operations']
    assert stored == [
        own
        | {
            'base_was': {
                'notes': 'Cool in the tin for 15 minutes.',
                'main_yield': {'quantity': 2, 'unit': 'layers', 'label': None},
                'extra_yields': [],
            }
        }
    ]
    page.reload()
    expect(page.get_by_role('heading', level=1, name='Cupcakes')).to_be_visible()
    expect(page.locator('section.base-changed')).to_have_count(0)
    expect(page.locator('p.notes')).to_have_text('Cool on a wire rack.')

    edit_base(server, base_id, notes='Cool in the tin for 20 minutes.', yield_quantity=3)
    page.reload()
    expect(banner(page, '2 details')).to_be_visible()
    assert compared(page, 'Notes') == [
        'Cool on a wire rack.',
        'Cool in the tin for 15 minutes.',
        'Cool in the tin for 20 minutes.',
    ]
    detail(page, 'Yield').locator('summary').click()
    assert compared(page, 'Yield') == ['24 cupcakes', '2 layers', '3 layers']

    detail(page, 'Notes').get_by_role('button', name='Use the original’s').click()
    expect(banner(page, '1 detail')).to_be_visible()
    expect(page.locator('p.notes')).to_have_text('Cool in the tin for 20 minutes.')
    # Focus moves on to the detail left.
    expect(detail(page, 'Yield').locator('summary')).to_be_focused()
    # The notes are the base's again: gone from the patch with their record; the yield is the variant's own still.
    stored = server.api.get(f'/api{variant}').json()['operations']
    assert stored == [
        {
            'op': 'set_meta',
            'yield_quantity': 24,
            'yield_unit': 'cupcakes',
            'yield_label': None,
            'extra_yields': [],
            'base_was': {'main_yield': {'quantity': 2, 'unit': 'layers', 'label': None}, 'extra_yields': []},
        }
    ]

    page.reload()
    expect(banner(page, '1 detail')).to_be_visible()
    expect(page.locator('section.base-changed summary')).to_have_text(['Yield'])
    expect(page.locator('p.notes')).to_have_text('Cool in the tin for 20 minutes.')
    expect(page.locator('.recipe-meta')).to_contain_text(re.compile(r'^24 cupcakes'))

    # The yield given back too (open, the first listed): its set_meta then sets nothing, so the patch has no
    # operation left.
    detail(page, 'Yield').get_by_role('button', name='Use the original’s').click()
    expect(page.locator('section.base-changed')).to_have_count(0)
    expect(page.get_by_role('heading', level=1, name='Cupcakes')).to_be_focused()
    expect(page.locator('.recipe-meta')).to_contain_text(re.compile(r'^3 layers'))
    assert server.api.get(f'/api{variant}').json()['operations'] == []
    page.reload()
    expect(page.get_by_role('heading', level=1, name='Cupcakes')).to_be_visible()
    expect(page.locator('section.base-changed')).to_have_count(0)
