"""Making an import's draft a variant (#275): /api/imports/{id}/variant-proposal, save-as-variant and save-with-base.

Every test drives a real app over a really migrated database and builds its state through the API: a typed-text
import whose draft the cook then saves as reviewed (`PUT /draft`), and a base recipe saved the way the review saves
one. The recipes are an invented vanilla sponge and its chocolate variant, over the seeded catalogue. Expected values
are worked out by hand in the comments.
"""

import io
import sqlite3

import pytest
from fastapi.testclient import TestClient
from images import encode
from PIL import Image

from recipeasy import db
from recipeasy.main import create_app
from recipeasy.services.variant_import import stand_in_id

# Seeded by migrations 0003 and 0004; their names are the catalogue's own.
FLOUR = '6739b077-67da-449a-8c97-5a0254029b13'  # All-purpose flour
BUTTER = '0a74503f-86fa-47f7-8a36-a621bb45d106'  # Butter
OIL = '8fd7c384-8f5c-4aef-939c-f0816e0c8739'  # Sunflower oil
SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'  # Granulated sugar
EGG = 'a3a6b963-6907-4629-95a0-320bde2fd067'  # Egg
COCOA = '3658df1c-294a-4954-a574-a00dcc23c717'  # Cocoa powder
UNKNOWN = '00000000-0000-4000-8000-000000000000'


@pytest.fixture
def client(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as test_client:
        yield test_client


def answer(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def line(text, quantity, unit, ingredient_id, **fields):
    amount = text.rsplit(' ', 1)[0]
    found = {'text': text, 'quantity_text': amount, 'quantity': quantity, 'unit': unit, 'ingredient_id': ingredient_id}
    return found | fields


SPONGE_LINES = [
    line('200 g flour', 200, 'g', FLOUR),
    line('100 g butter', 100, 'g', BUTTER),
    line('150 g sugar', 150, 'g', SUGAR),
]
SPONGE_STEPS = [
    {'text': 'Cream the butter and sugar until pale.', 'input_lines': [1, 2]},
    {'text': 'Fold in the flour and bake for 30 minutes.', 'duration_s': 1800, 'input_lines': [0]},
]
# The chocolate sponge: cocoa added first, 50 g more flour (×1.25), oil for the butter.
CHOCOLATE_LINES = [
    line('30 g cocoa', 30, 'g', COCOA),
    line('250 g flour', 250, 'g', FLOUR),
    line('90 g oil', 90, 'g', OIL),
    line('150 g sugar', 150, 'g', SUGAR),
]
CHOCOLATE_STEPS = [
    {'text': 'Whisk the oil and sugar until pale.'},
    {'text': 'Fold in the flour and cocoa and bake for 30 minutes.', 'duration_s': 1800, 'input_lines': [1, 0]},
]


def new_import(client, draft: dict) -> dict:
    """A typed-text import whose draft the cook has saved as reviewed."""
    job = answer(client.post('/api/imports/text', json={'text': 'Invented cake\n\n100 g flour\n\nMix and bake.'}), 201)
    return answer(client.put(f'/api/imports/{job["id"]}/draft', json=draft))


def sponge_draft(**changes) -> dict:
    return {'title': 'Invented vanilla sponge', 'lines': SPONGE_LINES, 'steps': SPONGE_STEPS} | changes


def chocolate_draft(**changes) -> dict:
    return {'title': 'Invented chocolate sponge', 'lines': CHOCOLATE_LINES, 'steps': CHOCOLATE_STEPS} | changes


@pytest.fixture
def sponge(client):
    """The vanilla sponge, saved as a recipe the way the review saves it."""
    body = {
        'title': 'Invented vanilla sponge',
        'lines': [
            {'quantity_text': '200 g', 'unit': 'g', 'ingredient_id': FLOUR},
            {'quantity_text': '100 g', 'unit': 'g', 'ingredient_id': BUTTER},
            {'quantity_text': '150 g', 'unit': 'g', 'ingredient_id': SUGAR},
        ],
        'steps': [
            {'text': 'Cream the butter and sugar until pale.', 'input_lines': [1, 2]},
            {'text': 'Fold in the flour and bake for 30 minutes.', 'duration_s': 1800, 'input_lines': [0]},
        ],
    }
    return answer(client.post('/api/recipes', json=body), 201)


def propose(client, job_id, body, status=200):
    return answer(client.post(f'/api/imports/{job_id}/variant-proposal', json=body), status)


def jpeg(color='red') -> bytes:
    return encode(Image.new('RGB', (64, 48), color), 'JPEG')


def colour_of(content: bytes) -> tuple[int, int, int]:
    with Image.open(io.BytesIO(content)) as image:
        return image.convert('RGB').getpixel((5, 5))


def job_row(data_dir, job_id):
    conn = db.connect(data_dir / db.DATABASE_FILENAME)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute('SELECT status, recipe_id, draft, photo FROM import_job WHERE id = ?', (job_id,)).fetchone()
    finally:
        conn.close()


# ---- proposing ----


def test_a_proposal_against_a_saved_recipe_pairs_its_lines_and_writes_nothing(client, sponge):
    job = new_import(client, chocolate_draft())
    flour, butter, sugar = (line['id'] for line in sponge['lines'])
    cream, bake = (step['id'] for step in sponge['steps'])

    proposal = propose(client, job['id'], {'base_recipe_id': sponge['id']})

    assert proposal['base'] == {
        'kind': 'recipe',
        'recipe_id': sponge['id'],
        'title': 'Invented vanilla sponge',
        'import_id': None,
        'import_updated_at': None,
        'problems': [],
        'unread_lines': [],
    }
    assert proposal['draft_holds'] == 'whole_recipe'
    assert proposal['name'] == 'Invented chocolate sponge'
    assert (proposal['complete'], proposal['problems'], proposal['not_expressed']) == (True, [], [])
    cocoa = proposal['operations'][0]['line']['id']
    # Cocoa first; flour ×1.25; the oil swapped in where the butter was (a guess: neither the ingredient
    # nor its category is the butter's, only its place); the cream step's text changed in place, its inputs kept;
    # the bake step's text and inputs changed.
    assert proposal['operations'] == [
        {
            'op': 'add_line',
            'after_line_id': None,
            'line': {'id': cocoa, 'quantity_text': '30 g', 'quantity': 30, 'unit': 'g', 'ingredient_id': COCOA},
        },
        {'op': 'rescale_line', 'line_id': flour, 'factor': 1.25},
        {
            'op': 'replace_line',
            'line_id': butter,
            'line': {'quantity_text': '90 g', 'quantity': 90, 'unit': 'g', 'ingredient_id': OIL},
        },
        {
            'op': 'replace_step',
            'step_id': cream,
            'step': {'text': 'Whisk the oil and sugar until pale.', 'input_line_ids': [butter, sugar]},
        },
        {
            'op': 'replace_step',
            'step_id': bake,
            'step': {
                'text': 'Fold in the flour and cocoa and bake for 30 minutes.',
                'duration_s': 1800,
                'input_line_ids': [flour, cocoa],
            },
        },
    ]
    assert [(p['base_line_id'], p['draft_line'], p['change'], p['certain'], p['basis']) for p in proposal['lines']] == [
        (None, 0, 'add', True, None),
        (flour, 1, 'rescale', True, 'ingredient'),
        (butter, 2, 'swap', False, 'place'),
        (sugar, 3, 'same', True, 'ingredient'),
    ]
    # Nothing was written: the import is still in review, and the sponge has no variants.
    assert answer(client.get(f'/api/imports/{job["id"]}'))['status'] == 'review'
    assert answer(client.get(f'/api/recipes/{sponge["id"]}/variants')) == []


def test_a_proposal_reports_an_unmatched_line_and_is_not_complete(client, sponge):
    caster = {'text': '150 g caster sugar', 'quantity_text': '150 g', 'quantity': 150, 'unit': 'g'}
    lines = [*CHOCOLATE_LINES[:3], caster | {'name': 'caster sugar', 'confidence': {'ingredient': 'low'}}]
    job = new_import(client, chocolate_draft(lines=lines, steps=[]))

    proposal = propose(client, job['id'], {'base_recipe_id': sponge['id']})

    assert proposal['complete'] is False
    assert [(p['part'], p['index'], p['reason']) for p in proposal['problems']] == [('line', 3, 'no_ingredient')]
    assert all(p['draft_line'] != 3 for p in proposal['lines'])


@pytest.mark.parametrize(
    ('body', 'status'),
    [
        ({}, 422),  # no base given, and the draft names none
        ({'base_recipe_id': UNKNOWN}, 422),
        ({'base_import_id': UNKNOWN}, 422),
        ({'base_recipe_id': UNKNOWN, 'base_import_id': UNKNOWN}, 422),
        ({'draft_holds': 'some'}, 422),
    ],
)
def test_a_proposal_needs_one_base_that_exists(client, body, status):
    job = new_import(client, chocolate_draft())
    propose(client, job['id'], body, status)


def test_a_proposal_for_an_unknown_or_saved_import_is_refused(client, sponge):
    propose(client, UNKNOWN, {'base_recipe_id': sponge['id']}, 404)
    job = new_import(client, chocolate_draft())
    answer(
        client.post(
            f'/api/imports/{job["id"]}/save-as-variant',
            json={'base_recipe_id': sponge['id'], 'name': 'Invented chocolate sponge', 'operations': []},
        ),
        201,
    )
    propose(client, job['id'], {'base_recipe_id': sponge['id']}, 409)


def test_an_import_cannot_be_its_own_base(client):
    job = new_import(client, chocolate_draft())
    propose(client, job['id'], {'base_import_id': job['id']}, 422)


def test_a_proposal_against_a_base_still_in_review_uses_its_stand_in_ids(client):
    base = new_import(client, sponge_draft())
    job = new_import(client, chocolate_draft())

    proposal = propose(client, job['id'], {'base_import_id': base['id']})

    assert proposal['base'] == {
        'kind': 'import',
        'recipe_id': stand_in_id(base['id'], 'recipe', 0),
        'title': 'Invented vanilla sponge',
        'import_id': base['id'],
        'import_updated_at': base['updated_at'],
        'problems': [],
        'unread_lines': [],
    }
    # The stand-in's flour is the base draft's line 0, under the id it keeps when saved with its variant.
    assert proposal['operations'][1] == {
        'op': 'rescale_line',
        'line_id': stand_in_id(base['id'], 'line', 0),
        'factor': 1.25,
    }


BUTTER_UNPICKED = {'text': '100 g butter', 'quantity_text': '100 g', 'quantity': 100, 'unit': 'g'}


@pytest.mark.parametrize(
    ('changes', 'expected'),
    [
        # Two parts the draft leaves unread, and the servings read low and not checked: each is named.
        (
            {
                'lines': [SPONGE_LINES[0], BUTTER_UNPICKED],
                'steps': [{'text': ''}],
                'servings_low': 8,
                'servings_high': 8,
                'confidence': {'servings_low': 'low'},
            },
            [('line', 1, 'no_ingredient'), ('step', 0, 'no_text'), ('recipe', None, 'unsure')],
        ),
        # All read, but a rule of every recipe refuses it: 20 minutes in all with 30 of work.
        ({'work_time_s': 1800, 'total_time_s': 1200}, [('recipe', None, 'refused')]),
        # An ingredient there no longer is: the draft is read without it.
        ({'lines': [SPONGE_LINES[0], line('9 g dust', 9, 'g', UNKNOWN)], 'steps': []}, [('line', 1, 'no_ingredient')]),
        ({}, []),
    ],
)
def test_a_proposal_says_what_would_refuse_its_base_and_the_save_agrees(client, changes, expected):
    base = new_import(client, sponge_draft(**changes))
    job = new_import(client, chocolate_draft())

    proposal = propose(client, job['id'], {'base_import_id': base['id']})

    assert [(p['part'], p['index'], p['reason']) for p in proposal['base']['problems']] == expected
    body = {
        'variations': [{'import_id': job['id'], 'operations': []}],
        'base_updated_at': proposal['base']['import_updated_at'],
    }
    saved = client.post(f'/api/imports/{base["id"]}/save-with-variations', json=body)
    assert saved.status_code == (422 if expected else 201), saved.text


CREAM_CHEESE = '0c5a3c41-f678-4307-abc6-422b00cad81b'  # Cream cheese (dairy, as butter is)
RICOTTA = '4005b596-c40a-41fd-a0d7-d0c0bd977f92'  # Ricotta (dairy)


@pytest.mark.parametrize(
    ('resolved', 'base_line', 'change', 'basis'),
    [
        (RICOTTA, None, 'add', None),  # butter and ricotta are both dairy: a tie, never chosen for the cook
        (EGG, 1, 'swap', 'category'),  # the butter is then the one dairy line: a guess again
    ],
)
def test_a_swap_is_guessed_only_once_every_base_line_is_resolved(client, resolved, base_line, change, basis):
    unresolved = {'text': '120 g invented ricotta', 'quantity_text': '120 g', 'quantity': 120, 'unit': 'g'}
    base_draft = sponge_draft(lines=[*SPONGE_LINES[:2], unresolved, SPONGE_LINES[2]])
    base = new_import(client, base_draft)
    job = new_import(
        client, {'title': 'Invented cheese sponge', 'lines': [line('100 g cheese', 100, 'g', CREAM_CHEESE)]}
    )
    body = {'base_import_id': base['id'], 'draft_holds': 'changes_only'}

    held = propose(client, job['id'], body)

    assert [line['text'] for line in held['base']['unread_lines']] == ['120 g invented ricotta']
    assert held['lines'][0] == {
        'base_line_id': None,
        'draft_line': 0,
        'change': 'add',
        'certain': False,  # where it goes, with no line before it
        'basis': None,
    }
    assert [p['change'] for p in held['lines'][1:]] == ['kept'] * 3  # flour, butter, sugar

    base_draft['lines'][2] = unresolved | {'ingredient_id': resolved}
    answer(client.put(f'/api/imports/{base["id"]}/draft', json=base_draft))
    proposal = propose(client, job['id'], body)

    assert (proposal['base']['unread_lines'], proposal['base']['problems']) == ([], [])
    assert proposal['lines'][0] == {
        'base_line_id': None if base_line is None else proposal['base_lines'][base_line]['id'],
        'draft_line': 0,
        'change': change,
        'certain': False,
        'basis': basis,
    }


def test_a_draft_a_model_read_as_a_variant_defaults_to_its_base_and_to_changes_only(client, sponge, data_dir):
    # The base import, saved as the sponge: a sibling's `variant_of_import` names it. Its draft lists only the
    # changes (more flour, cocoa), so nothing it leaves out is removed.
    base = new_import(client, sponge_draft())
    saved = answer(client.post(f'/api/imports/{base["id"]}/save', json={
        'title': 'Invented vanilla sponge',
        'lines': [{'quantity_text': '200 g', 'unit': 'g', 'ingredient_id': FLOUR}],
    }), 201)  # fmt: skip
    job = new_import(
        client,
        chocolate_draft(lines=[CHOCOLATE_LINES[1], CHOCOLATE_LINES[0]], steps=[], variant_of_import=base['id']),
    )

    proposal = propose(client, job['id'], {})

    assert proposal['base']['kind'] == 'recipe' and proposal['base']['recipe_id'] == saved['id']
    assert proposal['draft_holds'] == 'changes_only'
    [flour] = saved['lines']
    assert [op['op'] for op in proposal['operations']] == ['rescale_line', 'add_line']
    assert proposal['operations'][0] == {'op': 'rescale_line', 'line_id': flour['id'], 'factor': 1.25}


def test_a_variant_of_a_base_still_in_review_defaults_to_its_stand_in(client):
    base = new_import(client, sponge_draft())
    job = new_import(client, chocolate_draft(variant_of_import=base['id']))

    proposal = propose(client, job['id'], {'draft_holds': 'whole_recipe'})

    assert proposal['base']['kind'] == 'import' and proposal['base']['import_id'] == base['id']
    assert proposal['draft_holds'] == 'whole_recipe'


def test_a_base_line_is_named_with_the_sub_recipe_variant_it_uses(client):
    icing = answer(
        client.post('/api/recipes', json={'title': 'Invented icing', 'measured_weight_g': 600, 'lines': []}), 201
    )
    path = f'/api/recipes/{icing["id"]}/variants'
    names = ('Plain', 'Dark', 'White')
    plain, dark, white = (answer(client.post(path, json={'name': name}), 201) for name in names)
    iced = {'quantity_text': '1', 'sub_recipe_id': icing['id']}
    lines = [iced | {'sub_recipe_variant_id': plain['id']}, iced | {'group_label': 'Top', 'prep_note': 'warm'}]
    # Its unit only in the unit field: said with the amount, before the variant (#429).
    by_weight = {'quantity_text': '300', 'unit': 'g', 'sub_recipe_id': icing['id'], 'group_label': 'Side'}
    lines.append(by_weight | {'sub_recipe_variant_id': dark['id']})
    base = answer(client.post('/api/recipes', json={'title': 'Invented bun', 'lines': lines}), 201)
    # The draft takes a white icing where the base has the plain one.
    drafted = {'text': '1 icing', 'quantity_text': '1', 'quantity': 1, 'sub_recipe_id': icing['id']}
    job = new_import(client, {'title': 'White bun', 'lines': [drafted | {'sub_recipe_variant_id': white['id']}]})

    proposal = propose(client, job['id'], {'base_recipe_id': base['id'], 'draft_holds': 'changes_only'})

    texts = [line['text'] for line in proposal['base_lines']]
    assert texts == ['1 Invented icing (Plain)', '1 Invented icing, warm', '300 g Invented icing (Dark)']
    switched = base['lines'][0]['id']
    assert proposal['operations'] == [{'op': 'switch_sub_variant', 'line_id': switched, 'variant_id': white['id']}]


def test_a_drafted_sub_recipe_variant_since_deleted_is_a_problem_not_a_variant_that_changes_nothing(client):
    icing = answer(client.post('/api/recipes', json={'title': 'Invented icing', 'lines': []}), 201)
    path = f'/api/recipes/{icing["id"]}/variants'
    dark = answer(client.post(path, json={'name': 'Dark'}), 201)
    iced = {'quantity_text': '1', 'sub_recipe_id': icing['id']}
    base = answer(client.post('/api/recipes', json={'title': 'Invented bun', 'lines': [iced]}), 201)
    drafted = {'text': '1 icing', 'quantity_text': '1', 'quantity': 1, 'sub_recipe_id': icing['id']}
    drafted |= {'sub_recipe_variant_id': dark['id'], 'checked': ['ingredient']}
    job = new_import(client, {'title': 'Dark bun', 'lines': [drafted]})
    asked = {'base_recipe_id': base['id'], 'draft_holds': 'changes_only'}
    assert propose(client, job['id'], asked)['complete'] is True

    assert client.delete(f'{path}/{dark["id"]}').status_code == 204

    proposal = propose(client, job['id'], asked)
    assert (proposal['complete'], proposal['operations']) == (False, [])
    problems = [(p['part'], p['index'], p['reason'], p['field']) for p in proposal['problems']]
    assert problems == [('line', 0, 'unsure', 'ingredient')]


# ---- saving as a variant of a saved recipe ----


def test_save_as_variant_saves_the_cooks_operations_and_marks_the_import_saved(client, sponge, data_dir):
    job = new_import(client, chocolate_draft())
    answer(client.put(f'/api/imports/{job["id"]}/photo', files={'file': ('p.jpg', jpeg('blue'), 'image/jpeg')}))
    proposal = propose(client, job['id'], {'base_recipe_id': sponge['id']})

    variant = answer(
        client.post(
            f'/api/imports/{job["id"]}/save-as-variant',
            json={
                'base_recipe_id': sponge['id'],
                'name': 'Invented chocolate sponge',
                'operations': proposal['operations'],
            },
        ),
        201,
    )

    assert (variant['name'], variant['status'], variant['base_recipe_id']) == (
        'Invented chocolate sponge',
        'ok',
        sponge['id'],
    )
    assert variant['operations'] == proposal['operations']
    # The import is saved, linked to the base (the recipe it was saved under), its draft and photo cleared.
    row = job_row(data_dir, job['id'])
    assert (row['status'], row['recipe_id'], row['draft'], row['photo']) == ('saved', sponge['id'], None, None)
    # The review photo became the variant's own.
    assert variant['photo_url'] is not None
    assert colour_of(answer_bytes(client.get(variant['photo_url']))) == pytest.approx((0, 0, 254), abs=3)
    # Resolved, the variant is the draft: 250 g flour, 30 g cocoa, 90 g oil, 150 g sugar.
    view = answer(
        client.get(f'/api/recipes/{sponge["id"]}/variants/{variant["id"]}/view', params={'units': 'as_entered'})
    )
    assert [(line['name'], line['text']) for line in view['lines']] == [
        ('Cocoa powder', '30 g'),
        ('All-purpose flour', '250 g'),
        ('Sunflower oil', '90 g'),
        ('Granulated sugar', '150 g'),
    ]


def answer_bytes(response):
    assert response.status_code == 200, response.text
    return response.content


def test_save_as_variant_refuses_a_broken_operation_and_leaves_the_import_in_review(client, sponge, data_dir):
    job = new_import(client, chocolate_draft())
    body = {
        'base_recipe_id': sponge['id'],
        'name': 'Invented chocolate sponge',
        'operations': [{'op': 'remove_line', 'line_id': UNKNOWN}],  # the base has no such line
    }

    error = answer(client.post(f'/api/imports/{job["id"]}/save-as-variant', json=body), 422)

    assert error['detail'][0]['loc'][-3:] == ['operations', 0, 'line_id']
    assert job_row(data_dir, job['id'])['status'] == 'review'
    assert answer(client.get(f'/api/recipes/{sponge["id"]}/variants')) == []


def test_save_as_variant_refuses_a_taken_name_an_unknown_base_and_a_second_save(client, sponge):
    first, second = new_import(client, chocolate_draft()), new_import(client, chocolate_draft())
    body = {'base_recipe_id': sponge['id'], 'name': 'Invented chocolate sponge', 'operations': []}
    answer(client.post(f'/api/imports/{first["id"]}/save-as-variant', json=body), 201)

    answer(client.post(f'/api/imports/{second["id"]}/save-as-variant', json=body), 409)  # the name is taken
    answer(client.post(f'/api/imports/{first["id"]}/save-as-variant', json=body | {'name': 'Other'}), 409)  # saved
    unknown = body | {'base_recipe_id': UNKNOWN, 'name': 'Other'}
    answer(client.post(f'/api/imports/{second["id"]}/save-as-variant', json=unknown), 404)
    answer(client.post(f'/api/imports/{UNKNOWN}/save-as-variant', json=body | {'name': 'Other'}), 404)


# ---- saving with its base ----


def test_save_with_base_saves_both_and_the_variant_resolves_to_the_draft(client, data_dir):
    base = new_import(client, sponge_draft())
    job = new_import(client, chocolate_draft())

    saved = answer(client.post(f'/api/imports/{job["id"]}/save-with-base', json={'base_import_id': base['id']}), 201)

    recipe, variant = saved['recipe'], saved['variant']
    # Each is described in full, as reading it back describes it.
    assert recipe == answer(client.get(f'/api/recipes/{recipe["id"]}'))
    assert variant == answer(client.get(f'/api/recipes/{recipe["id"]}/variants/{variant["id"]}'))
    assert recipe['id'] == stand_in_id(base['id'], 'recipe', 0)
    assert recipe['title'] == 'Invented vanilla sponge'
    assert [line['id'] for line in recipe['lines']] == [stand_in_id(base['id'], 'line', i) for i in range(3)]
    assert (variant['name'], variant['status'], variant['base_recipe_id']) == (
        'Invented chocolate sponge',
        'ok',
        recipe['id'],
    )
    # Both imports are saved, each linked to the base recipe.
    assert job_row(data_dir, base['id'])['recipe_id'] == recipe['id']
    assert job_row(data_dir, job['id'])['recipe_id'] == recipe['id']
    view = answer(
        client.get(f'/api/recipes/{recipe["id"]}/variants/{variant["id"]}/view', params={'units': 'as_entered'})
    )
    assert [(line['name'], line['text']) for line in view['lines']] == [
        ('Cocoa powder', '30 g'),
        ('All-purpose flour', '250 g'),
        ('Sunflower oil', '90 g'),
        ('Granulated sugar', '150 g'),
    ]
    assert [step['text'] for step in view['steps']] == [
        'Whisk the oil and sugar until pale.',
        'Fold in the flour and cocoa and bake for 30 minutes.',
    ]


def test_save_with_base_takes_the_cooks_operations_proposed_against_the_stand_in(client):
    base = new_import(client, sponge_draft())
    job = new_import(client, chocolate_draft())
    proposal = propose(client, job['id'], {'base_import_id': base['id']})
    # The cook keeps only the flour's rescale.
    body = {
        'base_import_id': base['id'],
        'name': 'Invented floury sponge',
        'operations': [op for op in proposal['operations'] if op['op'] == 'rescale_line'],
        'base_updated_at': proposal['base']['import_updated_at'],
    }

    saved = answer(client.post(f'/api/imports/{job["id"]}/save-with-base', json=body), 201)

    assert saved['variant']['operations'] == [
        {'op': 'rescale_line', 'line_id': stand_in_id(base['id'], 'line', 0), 'factor': 1.25}
    ]
    assert saved['variant']['name'] == 'Invented floury sponge'


def test_save_with_base_refuses_operations_against_a_base_draft_changed_since(client, data_dir):
    base = new_import(client, sponge_draft())
    job = new_import(client, chocolate_draft())
    proposal = propose(client, job['id'], {'base_import_id': base['id']})
    # The cook moves the base's butter first: line 0 is no longer the flour.
    answer(client.put(f'/api/imports/{base["id"]}/draft', json=sponge_draft(lines=SPONGE_LINES[::-1], steps=[])))
    body = {
        'base_import_id': base['id'],
        'operations': proposal['operations'],
        'base_updated_at': proposal['base']['import_updated_at'],
    }

    answer(client.post(f'/api/imports/{job["id"]}/save-with-base', json=body), 409)
    del body['base_updated_at']
    answer(client.post(f'/api/imports/{job["id"]}/save-with-base', json=body), 422)

    assert job_row(data_dir, base['id'])['status'] == job_row(data_dir, job['id'])['status'] == 'review'


def test_save_with_base_saves_neither_when_the_variant_fails(client, data_dir):
    base = new_import(client, sponge_draft())
    job = new_import(client, chocolate_draft())
    body = {
        'base_import_id': base['id'],
        'operations': [{'op': 'remove_line', 'line_id': UNKNOWN}],
        'base_updated_at': base['updated_at'],
    }

    answer(client.post(f'/api/imports/{job["id"]}/save-with-base', json=body), 422)

    assert job_row(data_dir, base['id'])['status'] == job_row(data_dir, job['id'])['status'] == 'review'
    assert answer(client.get('/api/recipes')) == []


def test_save_with_base_saves_neither_when_the_base_cannot_be_saved(client, data_dir):
    # The base draft's butter names no ingredient: a recipe cannot hold it, so nothing is saved.
    lines = [SPONGE_LINES[0], {'text': '100 g butter', 'quantity_text': '100 g', 'quantity': 100, 'unit': 'g'}]
    base = new_import(client, sponge_draft(lines=lines, steps=[]))
    job = new_import(client, chocolate_draft())

    error = answer(client.post(f'/api/imports/{job["id"]}/save-with-base', json={'base_import_id': base['id']}), 422)

    assert error['detail'][0]['loc'][-3:] == ['base_import', 'lines', 1]
    assert job_row(data_dir, base['id'])['status'] == job_row(data_dir, job['id'])['status'] == 'review'
    assert answer(client.get('/api/recipes')) == []


def test_save_with_base_refuses_a_proposal_with_problems_unless_the_cook_sends_operations(client, data_dir):
    base = new_import(client, sponge_draft())
    lines = [
        *CHOCOLATE_LINES[:3],
        {'text': '150 g caster sugar', 'quantity_text': '150 g', 'quantity': 150, 'unit': 'g'},
    ]
    job = new_import(client, chocolate_draft(lines=lines, steps=[]))

    error = answer(client.post(f'/api/imports/{job["id"]}/save-with-base', json={'base_import_id': base['id']}), 422)

    assert error['detail'][0]['loc'][-3:] == ['proposal', 'lines', 3]
    assert job_row(data_dir, base['id'])['status'] == 'review'


def test_save_with_base_refuses_a_saved_base_or_itself(client, sponge):
    base = new_import(client, sponge_draft())
    job = new_import(client, chocolate_draft())
    answer(client.post(f'/api/imports/{job["id"]}/save-with-base', json={'base_import_id': job['id']}), 422)
    answer(client.post(f'/api/imports/{job["id"]}/save-with-base', json={'base_import_id': UNKNOWN}), 422)
    answer(client.post(f'/api/imports/{base["id"]}/save', json={'title': 'Invented vanilla sponge'}), 201)
    answer(client.post(f'/api/imports/{job["id"]}/save-with-base', json={'base_import_id': base['id']}), 409)


# ---- the review page's needs (#290): the base's lines, the cook's pairings, a base with its variations ----


def test_the_import_list_names_the_import_a_variation_was_read_beside(client):
    base = new_import(client, sponge_draft())
    job = new_import(client, chocolate_draft(variant_of_import=base['id']))

    listed = {item['id']: item['variant_of_import'] for item in answer(client.get('/api/imports'))}

    assert listed == {base['id']: None, job['id']: base['id']}


def test_a_proposal_shows_the_base_lines_and_steps_by_id(client, sponge):
    job = new_import(client, chocolate_draft())
    flour, butter, sugar = (line['id'] for line in sponge['lines'])
    cream, bake = (step['id'] for step in sponge['steps'])

    proposal = propose(client, job['id'], {'base_recipe_id': sponge['id']})

    # Each line's amount as typed and its ingredient's catalogue name.
    assert proposal['base_lines'] == [
        {
            'id': flour,
            'text': '200 g All-purpose flour',
            'group_label': None,
            'ingredient_id': FLOUR,
            'sub_recipe_id': None,
        },
        {'id': butter, 'text': '100 g Butter', 'group_label': None, 'ingredient_id': BUTTER, 'sub_recipe_id': None},
        {
            'id': sugar,
            'text': '150 g Granulated sugar',
            'group_label': None,
            'ingredient_id': SUGAR,
            'sub_recipe_id': None,
        },
    ]
    assert proposal['base_steps'] == [
        {'id': cream, 'text': 'Cream the butter and sugar until pale.'},
        {'id': bake, 'text': 'Fold in the flour and bake for 30 minutes.'},
    ]


def test_a_stand_in_base_shows_its_lines_under_their_stand_in_ids(client):
    base = new_import(client, sponge_draft(lines=SPONGE_LINES[:2], steps=SPONGE_STEPS[1:]))
    job = new_import(client, chocolate_draft())

    proposal = propose(client, job['id'], {'base_import_id': base['id']})

    assert proposal['base_lines'] == [
        {
            'id': stand_in_id(base['id'], 'line', 0),
            'text': '200 g All-purpose flour',
            'group_label': None,
            'ingredient_id': FLOUR,
            'sub_recipe_id': None,
        },
        {
            'id': stand_in_id(base['id'], 'line', 1),
            'text': '100 g Butter',
            'group_label': None,
            'ingredient_id': BUTTER,
            'sub_recipe_id': None,
        },
    ]
    assert proposal['base_steps'] == [
        {'id': stand_in_id(base['id'], 'step', 0), 'text': 'Fold in the flour and bake for 30 minutes.'}
    ]


def test_the_cook_unpairing_a_guessed_swap_adds_the_line_and_removes_the_base_one(client, sponge):
    # Unpaired, the oil swapped in for the butter by its place (a guess, see above). The cook says the oil is
    # not the butter: it is added after the flour (the draft line before it), and the butter, now paired with
    # nothing in a whole draft, is removed. No steps in the draft: both of the base's are removed.
    job = new_import(client, chocolate_draft(steps=[]))
    flour, butter, sugar = (line['id'] for line in sponge['lines'])
    cream, bake = (step['id'] for step in sponge['steps'])

    proposal = propose(
        client, job['id'], {'base_recipe_id': sponge['id'], 'line_pairs': [{'draft_line': 2, 'base_line_id': None}]}
    )

    cocoa, oil = (op['line']['id'] for op in proposal['operations'] if op['op'] == 'add_line')
    assert proposal['operations'] == [
        {
            'op': 'add_line',
            'after_line_id': None,
            'line': {'id': cocoa, 'quantity_text': '30 g', 'quantity': 30, 'unit': 'g', 'ingredient_id': COCOA},
        },
        {'op': 'rescale_line', 'line_id': flour, 'factor': 1.25},
        {
            'op': 'add_line',
            'after_line_id': flour,
            'line': {'id': oil, 'quantity_text': '90 g', 'quantity': 90, 'unit': 'g', 'ingredient_id': OIL},
        },
        {'op': 'remove_line', 'line_id': butter},
        {'op': 'remove_step', 'step_id': cream},
        {'op': 'remove_step', 'step_id': bake},
    ]
    assert [(p['base_line_id'], p['draft_line'], p['change'], p['certain'], p['basis']) for p in proposal['lines']] == [
        (None, 0, 'add', True, None),
        (flour, 1, 'rescale', True, 'ingredient'),
        (None, 2, 'add', True, None),
        (sugar, 3, 'same', True, 'ingredient'),
        (butter, None, 'remove', True, None),
    ]
    assert proposal['complete'] is True


def test_the_cook_pairing_lines_and_steps_proposes_with_that_pairing(client, sponge):
    # The cook says the cocoa takes the butter's place: a swap, certain. The oil, with no base line left to pair,
    # is added after the flour. The draft's one step is the bake step: its text replaced, its inputs the draft's
    # (the flour and the cocoa, which is the butter's line now); the cream step, paired with nothing, is removed.
    steps = [{'text': 'Fold everything together and bake.', 'duration_s': 1800, 'input_lines': [1, 0]}]
    job = new_import(client, chocolate_draft(steps=steps))
    flour, butter, sugar = (line['id'] for line in sponge['lines'])
    cream, bake = (step['id'] for step in sponge['steps'])

    proposal = propose(
        client,
        job['id'],
        {
            'base_recipe_id': sponge['id'],
            'line_pairs': [{'draft_line': 0, 'base_line_id': butter}],
            'step_pairs': [{'draft_step': 0, 'base_step_id': bake}],
        },
    )

    [oil] = (op['line']['id'] for op in proposal['operations'] if op['op'] == 'add_line')
    assert proposal['operations'] == [
        {
            'op': 'replace_line',
            'line_id': butter,
            'line': {'quantity_text': '30 g', 'quantity': 30, 'unit': 'g', 'ingredient_id': COCOA},
        },
        {'op': 'rescale_line', 'line_id': flour, 'factor': 1.25},
        {
            'op': 'add_line',
            'after_line_id': flour,
            'line': {'id': oil, 'quantity_text': '90 g', 'quantity': 90, 'unit': 'g', 'ingredient_id': OIL},
        },
        {
            'op': 'replace_step',
            'step_id': bake,
            'step': {
                'text': 'Fold everything together and bake.',
                'duration_s': 1800,
                'input_line_ids': [flour, butter],
            },
        },
        {'op': 'remove_step', 'step_id': cream},
    ]
    assert [(p['base_line_id'], p['draft_line'], p['change'], p['certain'], p['basis']) for p in proposal['lines']] == [
        (butter, 0, 'swap', True, 'cook'),
        (flour, 1, 'rescale', True, 'ingredient'),
        (None, 2, 'add', True, None),
        (sugar, 3, 'same', True, 'ingredient'),
    ]
    assert [(p['base_step_id'], p['draft_step'], p['change'], p['certain'], p['basis']) for p in proposal['steps']] == [
        (bake, 0, 'replace', True, 'cook'),
        (cream, None, 'remove', True, None),
    ]


@pytest.mark.parametrize(
    ('pairs', 'loc'),
    [
        ({'line_pairs': [{'draft_line': 4, 'base_line_id': None}]}, ['line_pairs', 0, 'draft_line']),
        ({'line_pairs': [{'draft_line': 0, 'base_line_id': UNKNOWN}]}, ['line_pairs', 0, 'base_line_id']),
        (
            {'line_pairs': [{'draft_line': 0, 'base_line_id': None}, {'draft_line': 0, 'base_line_id': None}]},
            ['line_pairs', 1, 'draft_line'],
        ),
        ({'step_pairs': [{'draft_step': 0, 'base_step_id': UNKNOWN}]}, ['step_pairs', 0, 'base_step_id']),
    ],
)
def test_a_pairing_must_name_a_draft_line_and_a_base_line_there_are_once(client, sponge, pairs, loc):
    job = new_import(client, chocolate_draft())

    error = propose(client, job['id'], {'base_recipe_id': sponge['id']} | pairs, 422)

    assert error['detail'][0]['loc'][-3:] == loc


def test_a_base_line_cannot_be_paired_twice(client, sponge):
    job = new_import(client, chocolate_draft())
    butter = sponge['lines'][1]['id']
    pairs = [{'draft_line': 0, 'base_line_id': butter}, {'draft_line': 2, 'base_line_id': butter}]

    error = propose(client, job['id'], {'base_recipe_id': sponge['id'], 'line_pairs': pairs}, 422)

    assert error['detail'][0]['loc'][-3:] == ['line_pairs', 1, 'base_line_id']


# The cocoa sponge and the oil sponge, each read as its changes only beside the vanilla sponge.
COCOA_CHANGES = {
    'title': 'Invented cocoa sponge',
    'lines': [line('250 g flour', 250, 'g', FLOUR), line('30 g cocoa', 30, 'g', COCOA)],
    'steps': [],
}
OIL_CHANGES = {'title': 'Invented oil sponge', 'lines': [line('90 g oil', 90, 'g', OIL)], 'steps': []}


def variations(client):
    base = new_import(client, sponge_draft())
    cocoa = new_import(client, COCOA_CHANGES | {'variant_of_import': base['id']})
    oil = new_import(client, OIL_CHANGES | {'variant_of_import': base['id']})
    return base, cocoa, oil


def save_with_variations(client, base_id, body, status=201):
    return answer(client.post(f'/api/imports/{base_id}/save-with-variations', json=body), status)


def test_save_with_variations_saves_the_base_and_each_variation_on_it(client, data_dir):
    base, cocoa, oil = variations(client)
    answer(client.put(f'/api/imports/{oil["id"]}/photo', files={'file': ('p.jpg', jpeg('blue'), 'image/jpeg')}))
    cocoa_proposal = propose(client, cocoa['id'], {})
    # The oil is a new line to a changes-only draft (none of the base's is oil, or in its category): the cook
    # pairs it with the butter instead, so the oil sponge has oil for butter.
    butter = stand_in_id(base['id'], 'line', 1)
    oil_proposal = propose(client, oil['id'], {'line_pairs': [{'draft_line': 0, 'base_line_id': butter}]})
    assert oil_proposal['operations'] == [
        {
            'op': 'replace_line',
            'line_id': butter,
            'line': {'quantity_text': '90 g', 'quantity': 90, 'unit': 'g', 'ingredient_id': OIL},
        }
    ]

    saved = save_with_variations(
        client,
        base['id'],
        {
            'variations': [
                {'import_id': cocoa['id'], 'operations': cocoa_proposal['operations']},
                {'import_id': oil['id'], 'name': 'Invented oily sponge', 'operations': oil_proposal['operations']},
            ],
            'base_updated_at': cocoa_proposal['base']['import_updated_at'],
        },
    )

    recipe = saved['recipe']
    assert recipe == answer(client.get(f'/api/recipes/{recipe["id"]}'))
    assert recipe['id'] == stand_in_id(base['id'], 'recipe', 0)
    assert [(v['name'], v['status'], v['base_recipe_id']) for v in saved['variants']] == [
        ('Invented cocoa sponge', 'ok', recipe['id']),
        ('Invented oily sponge', 'ok', recipe['id']),
    ]
    # Each described in full, as reading it back describes it.
    for variant in saved['variants']:
        assert variant == answer(client.get(f'/api/recipes/{recipe["id"]}/variants/{variant["id"]}'))
    # Every import saved, each linked to the base recipe; the oil sponge's photo is its variant's own.
    for job in (base, cocoa, oil):
        assert (job_row(data_dir, job['id'])['status'], job_row(data_dir, job['id'])['recipe_id']) == (
            'saved',
            recipe['id'],
        )
    cocoa_variant, oil_variant = saved['variants']
    assert oil_variant['photo_url'] is not None and cocoa_variant['photo_url'] is None
    assert colour_of(answer_bytes(client.get(oil_variant['photo_url']))) == pytest.approx((0, 0, 254), abs=3)

    def lines(variant):
        path = f'/api/recipes/{recipe["id"]}/variants/{variant["id"]}/view'
        view = answer(client.get(path, params={'units': 'as_entered'}))
        return [(line['name'], line['text']) for line in view['lines']]

    # 250 / 200 = ×1.25 flour, the cocoa after it, the base's butter and sugar kept.
    assert lines(cocoa_variant) == [
        ('All-purpose flour', '250 g'),
        ('Cocoa powder', '30 g'),
        ('Butter', '100 g'),
        ('Granulated sugar', '150 g'),
    ]
    assert lines(oil_variant) == [
        ('All-purpose flour', '200 g'),
        ('Sunflower oil', '90 g'),
        ('Granulated sugar', '150 g'),
    ]


@pytest.mark.parametrize(
    ('complete', 'holds', 'expected'),
    [
        # Written out in full: oil in the butter's place, and the egg it leaves out removed.
        (
            {'variant_complete': True},
            'whole_recipe',
            [('All-purpose flour', '200 g'), ('Sunflower oil', '90 g'), ('Granulated sugar', '150 g')],
        ),
        # The same lines read as changes only (a draft from before the field): the oil added, nothing removed.
        (
            {},
            'changes_only',
            [
                ('All-purpose flour', '200 g'),
                ('Sunflower oil', '90 g'),
                ('Butter', '100 g'),
                ('Granulated sugar', '150 g'),
                ('Egg', '2'),
            ],
        ),
    ],
)
def test_a_complete_variant_drops_what_it_leaves_out_and_a_partial_one_keeps_it(client, complete, holds, expected):
    base = new_import(client, sponge_draft(lines=[*SPONGE_LINES, line('2 eggs', 2, None, EGG)]))
    lines = [SPONGE_LINES[0], CHOCOLATE_LINES[2], SPONGE_LINES[2]]
    vegan = new_import(
        client,
        {'title': 'Invented vegan sponge', 'lines': lines, 'steps': SPONGE_STEPS, 'variant_of_import': base['id']}
        | complete,
    )
    proposal = propose(client, vegan['id'], {})
    assert proposal['draft_holds'] == holds

    # No operations: the group save makes the proposal itself, and must read the draft the same way.
    body = {'variations': [{'import_id': vegan['id']}]}
    if holds == 'changes_only':
        # It says nothing of the eggs it would keep, so the cook checks the proposal and sends it.
        assert [problem['reason'] for problem in proposal['problems']] == ['kept_unsaid']
        save_with_variations(client, base['id'], body, 422)
        body['variations'][0]['operations'] = proposal['operations']
        body['base_updated_at'] = base['updated_at']
    saved = save_with_variations(client, base['id'], body)

    path = f'/api/recipes/{saved["recipe"]["id"]}/variants/{saved["variants"][0]["id"]}/view'
    view = answer(client.get(path, params={'units': 'as_entered'}))
    assert [(line['name'], line['text']) for line in view['lines']] == expected


@pytest.mark.parametrize(
    'cut',
    [{'variant_cut_off': True}, {'steps': []}, {'variant_changes': ['Leave out the eggs.']}],
)
def test_a_complete_variant_that_may_not_be_whole_is_never_saved_unseen(client, cut):
    base = new_import(client, sponge_draft())
    whole = {'title': 'Invented vegan sponge', 'lines': SPONGE_LINES, 'steps': SPONGE_STEPS}
    vegan = new_import(client, whole | {'variant_of_import': base['id'], 'variant_complete': True} | cut)
    assert propose(client, vegan['id'], {})['complete'] is False
    save_with_variations(client, base['id'], {'variations': [{'import_id': vegan['id']}]}, 422)


def test_an_unlinked_draft_with_changes_in_words_holds_only_its_changes(client):
    # Its base was itself a variant, so the link was dropped: the few lines it has are still only its changes.
    base = new_import(client, sponge_draft())
    lime = new_import(client, COCOA_CHANGES | {'variant_changes': ['Add 30 g cocoa.']})
    body = {'base_import_id': base['id']}
    assert propose(client, lime['id'], body)['draft_holds'] == 'changes_only'
    whole = new_import(client, COCOA_CHANGES | {'variant_changes': ['Add 30 g cocoa.'], 'variant_complete': True})
    assert propose(client, whole['id'], body)['draft_holds'] == 'whole_recipe'


def test_save_with_variations_saves_nothing_when_one_variation_fails(client, data_dir):
    base, cocoa, oil = variations(client)
    body = {
        'variations': [
            {'import_id': cocoa['id'], 'name': 'Invented sponge two', 'operations': []},
            {'import_id': oil['id'], 'name': 'Invented sponge two', 'operations': []},
        ],
        'base_updated_at': base['updated_at'],
    }

    save_with_variations(client, base['id'], body, 409)  # the second name is the first's

    for job in (base, cocoa, oil):
        assert job_row(data_dir, job['id'])['status'] == 'review'
    assert answer(client.get('/api/recipes')) == []


def test_save_with_variations_refuses_a_variation_whose_proposal_has_problems_at_its_place(client, data_dir):
    # The cocoa sponge's draft holds the card's change in words: a problem for the cook to check, so a proposal made
    # now is refused; the oil sponge, sent with its operations, is not the one refused.
    base, cocoa, oil = variations(client)
    answer(client.put(f'/api/imports/{cocoa["id"]}/draft', json=COCOA_CHANGES | {
        'variant_of_import': base['id'], 'variant_changes': ['Add 30 g cocoa.'],
    }))  # fmt: skip
    body = {
        'variations': [{'import_id': oil['id'], 'operations': []}, {'import_id': cocoa['id']}],
        'base_updated_at': base['updated_at'],
    }

    error = save_with_variations(client, base['id'], body, 422)

    assert error['detail'][0]['loc'][-3:] == ['variations', 1, 'proposal']
    assert job_row(data_dir, base['id'])['status'] == 'review'


def test_save_with_variations_refuses_a_changed_base_the_base_itself_or_one_twice(client, data_dir):
    base, cocoa, oil = variations(client)
    stale = {'variations': [{'import_id': cocoa['id'], 'operations': []}], 'base_updated_at': 'then'}
    save_with_variations(client, base['id'], stale, 409)
    no_time = {'variations': [{'import_id': cocoa['id'], 'operations': []}]}
    assert save_with_variations(client, base['id'], no_time, 422)['detail'][0]['loc'][-1] == 'base_updated_at'
    itself = {'variations': [{'import_id': base['id']}]}
    assert save_with_variations(client, base['id'], itself, 422)['detail'][0]['loc'][-3:] == [
        'variations',
        0,
        'import_id',
    ]
    twice = {'variations': [{'import_id': oil['id']}, {'import_id': oil['id']}]}
    assert save_with_variations(client, base['id'], twice, 422)['detail'][0]['loc'][-3:] == [
        'variations',
        1,
        'import_id',
    ]
    unknown = {'variations': [{'import_id': UNKNOWN}]}
    assert save_with_variations(client, base['id'], unknown, 422)['detail'][0]['loc'][-3:] == [
        'variations',
        0,
        'import_id',
    ]
    save_with_variations(client, base['id'], {'variations': []}, 422)
    save_with_variations(client, UNKNOWN, {'variations': [{'import_id': oil['id']}]}, 422)
    for job in (base, cocoa, oil):
        assert job_row(data_dir, job['id'])['status'] == 'review'


def test_a_line_the_cook_pairs_with_none_does_not_stand_in_the_way_of_another(client, sponge):
    # Two flour lines, each in a group the base's flour is not in: two candidates, so neither pairs. Once the cook
    # says the dusting flour is new, the cake flour is the one candidate left: paired across groups, a guess.
    lines = [
        line('200 g flour', 200, 'g', FLOUR, group_label='Cake'),
        line('50 g flour', 50, 'g', FLOUR, group_label='Dusting'),
    ]
    job = new_import(client, chocolate_draft(lines=lines, steps=[]))
    flour, butter, sugar = (line['id'] for line in sponge['lines'])
    before = propose(client, job['id'], {'base_recipe_id': sponge['id']})
    assert [p['base_line_id'] for p in before['lines'] if p['draft_line'] is not None] == [None, None]

    proposal = propose(
        client, job['id'], {'base_recipe_id': sponge['id'], 'line_pairs': [{'draft_line': 1, 'base_line_id': None}]}
    )

    assert [(p['base_line_id'], p['draft_line'], p['change'], p['certain'], p['basis']) for p in proposal['lines']] == [
        (flour, 0, 'replace', False, 'ingredient_other_group'),
        (None, 1, 'add', True, None),
        (butter, None, 'remove', True, None),
        (sugar, None, 'remove', True, None),
    ]


def test_a_proposal_names_the_draft_it_was_made_from_and_a_save_refuses_one_edited_since(client, data_dir):
    base, cocoa, oil = variations(client)
    proposal = propose(client, cocoa['id'], {})
    assert proposal['draft_updated_at'] == cocoa['updated_at']
    # The cook edits the cocoa sponge after the proposal: its operations no longer say what its draft does.
    edited = answer(
        client.put(f'/api/imports/{cocoa["id"]}/draft', json=COCOA_CHANGES | {'title': 'Invented dark sponge'})
    )
    assert edited['updated_at'] != cocoa['updated_at']
    body = {
        'variations': [
            {'import_id': cocoa['id'], 'operations': proposal['operations'], 'updated_at': proposal['draft_updated_at']}
        ],
        'base_updated_at': proposal['base']['import_updated_at'],
    }

    save_with_variations(client, base['id'], body, 409)
    with_base = {
        'base_import_id': base['id'],
        'operations': proposal['operations'],
        'base_updated_at': proposal['base']['import_updated_at'],
        'updated_at': proposal['draft_updated_at'],
    }
    answer(client.post(f'/api/imports/{cocoa["id"]}/save-with-base', json=with_base), 409)

    for job in (base, cocoa, oil):
        assert job_row(data_dir, job['id'])['status'] == 'review'


def test_save_as_variant_refuses_a_draft_edited_since_its_proposal(client, sponge, data_dir):
    job = new_import(client, chocolate_draft())
    proposal = propose(client, job['id'], {'base_recipe_id': sponge['id']})
    answer(client.put(f'/api/imports/{job["id"]}/draft', json=chocolate_draft(title='Invented dark sponge')))
    body = {
        'base_recipe_id': sponge['id'],
        'name': 'Invented chocolate sponge',
        'operations': proposal['operations'],
        'updated_at': proposal['draft_updated_at'],
    }

    answer(client.post(f'/api/imports/{job["id"]}/save-as-variant', json=body), 409)

    assert job_row(data_dir, job['id'])['status'] == 'review'


# ---- tags the cook asked to create (#448) ----

PARTY = {'name': 'Invented party', 'kind': 'occasion'}


def tag_names(client) -> list[str]:
    return [tag['name'] for tag in answer(client.get('/api/tags'))]


def variant_tags(client, recipe_id, variant_id) -> list[tuple[str, str]]:
    view = answer(client.get(f'/api/recipes/{recipe_id}/variants/{variant_id}/view'))
    return [(tag['name'], tag['kind']) for tag in view['tags']]


def test_a_tag_the_cook_asked_for_is_created_with_the_variant_and_not_before(client, sponge):
    job = new_import(client, chocolate_draft(tags=[PARTY]))
    asked = {'base_recipe_id': sponge['id'], 'create_tags': ['invented party']}

    unasked = propose(client, job['id'], {'base_recipe_id': sponge['id']})
    proposal = propose(client, job['id'], asked)

    assert (unasked['new_tags'], unasked['complete']) == ([], False)
    assert (proposal['new_tags'], proposal['problems'], proposal['complete']) == (['Invented party'], [], True)
    assert 'Invented party' not in tag_names(client)

    body = {
        'base_recipe_id': sponge['id'],
        'name': 'Chocolate',
        'operations': proposal['operations'],
        'updated_at': proposal['draft_updated_at'],
        'create_tags': proposal['new_tags'],
    }
    variant = answer(client.post(f'/api/imports/{job["id"]}/save-as-variant', json=body), 201)

    assert tag_names(client).count('Invented party') == 1
    assert variant_tags(client, sponge['id'], variant['id']) == [('Invented party', 'occasion')]
    assert answer(client.get(f'/api/recipes/{sponge["id"]}'))['tags'] == []  # the original recipe has none of it


def test_a_tag_is_not_created_when_the_variant_is_refused(client, sponge):
    job = new_import(client, chocolate_draft(tags=[PARTY]))
    broken = {'op': 'remove_line', 'line_id': UNKNOWN}
    body = {
        'base_recipe_id': sponge['id'],
        'name': 'Chocolate',
        'operations': [broken],
        'create_tags': ['Invented party'],
    }

    answer(client.post(f'/api/imports/{job["id"]}/save-as-variant', json=body), 422)

    assert 'Invented party' not in tag_names(client)


def test_a_tag_the_draft_does_not_have_is_never_created(client, sponge):
    job = new_import(client, chocolate_draft(tags=[PARTY]))
    body = {'base_recipe_id': sponge['id'], 'name': 'Chocolate', 'operations': []}

    path = f'/api/imports/{job["id"]}/save-as-variant'
    refused = answer(client.post(path, json=body | {'create_tags': ['Invented party', 'Invented feast']}), 422)

    assert refused['detail'][0]['loc'] == ['body', 'create_tags', 1]
    assert not {'Invented party', 'Invented feast'} & set(tag_names(client))


def test_a_tag_created_elsewhere_since_the_proposal_is_used_as_it_is(client, sponge):
    job = new_import(client, chocolate_draft(tags=[PARTY]))
    proposal = propose(client, job['id'], {'base_recipe_id': sponge['id'], 'create_tags': ['Invented party']})
    answer(client.post('/api/tags', json={'name': 'INVENTED PARTY', 'kind': 'other'}))
    body = {
        'base_recipe_id': sponge['id'],
        'name': 'Chocolate',
        'operations': proposal['operations'],
        'create_tags': proposal['new_tags'],
    }

    variant = answer(client.post(f'/api/imports/{job["id"]}/save-as-variant', json=body), 201)

    assert variant_tags(client, sponge['id'], variant['id']) == [('INVENTED PARTY', 'other')]


def test_variants_saved_with_their_base_share_a_tag_created_for_both(client):
    base = new_import(client, sponge_draft())
    cocoa = new_import(client, chocolate_draft(tags=[PARTY]))
    oil = new_import(client, sponge_draft(title='Invented oil sponge', tags=[PARTY]))
    proposal = propose(client, cocoa['id'], {'base_import_id': base['id'], 'create_tags': ['Invented party']})
    refused = {'variations': [{'import_id': oil['id'], 'create_tags': ['Invented party', 'Invented feast']}]}
    loc = save_with_variations(client, base['id'], refused, 422)['detail'][0]['loc']
    assert loc[-4:] == ['variations', 0, 'create_tags', 1]
    body = {
        'base_updated_at': proposal['base']['import_updated_at'],
        'variations': [
            {
                'import_id': cocoa['id'],
                'operations': proposal['operations'],
                'updated_at': proposal['draft_updated_at'],
                'create_tags': proposal['new_tags'],
            },
            # Proposed as it is saved: nothing is left for the cook to check.
            {'import_id': oil['id'], 'create_tags': ['Invented party']},
        ],
    }

    saved = save_with_variations(client, base['id'], body)

    assert tag_names(client).count('Invented party') == 1
    for variant in saved['variants']:
        assert variant_tags(client, saved['recipe']['id'], variant['id']) == [('Invented party', 'occasion')]


def test_save_with_base_creates_the_tag_asked_for_unless_the_base_has_it(client):
    base = new_import(client, sponge_draft(tags=[PARTY]))
    job = new_import(client, chocolate_draft(tags=[PARTY, {'name': 'Invented picnic', 'kind': 'occasion'}]))
    body = {'base_import_id': base['id'], 'create_tags': ['Invented party', 'Invented picnic']}

    saved = answer(client.post(f'/api/imports/{job["id"]}/save-with-base', json=body), 201)

    # The party tag is the original recipe's, which saving it created: the variant has only the picnic of its own.
    assert [op['op'] for op in saved['variant']['operations']].count('add_tag') == 1
    assert sorted(variant_tags(client, saved['recipe']['id'], saved['variant']['id'])) == [
        ('Invented party', 'occasion'),
        ('Invented picnic', 'occasion'),
    ]
