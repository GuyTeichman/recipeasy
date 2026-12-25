"""A PDF holding a base and its variant → two drafts → propose the variant → save both → resolve and search (#275).

The model is `model_fakes.FakeExtractor` at the provider interface, answering in the shape `model_draft.OUTPUT_SCHEMA`
asks for. As a real model is told to, it transcribes the variant as its changes only: the lines and steps it adds or
replaces. The cook picks each line's ingredient in the review and saves progress; the variant is then proposed
against its base, still in review, and both are saved in one step. Nothing is sent anywhere; every recipe is invented.
"""

import pytest
from flows import EGG, FLOUR, get, post, put, search, serve_page, texts
from model_fakes import CARD, FakeExtractor, OnlyReader, ok, recipes

BUTTER = '0a74503f-86fa-47f7-8a36-a621bb45d106'  # Butter, seeded
SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'  # Granulated sugar, seeded
OIL = '8fd7c384-8f5c-4aef-939c-f0816e0c8739'  # Sunflower oil, seeded
COCOA = '3658df1c-294a-4954-a574-a00dcc23c717'  # Cocoa powder, seeded
PDF = b'%PDF-1.7\n% an invented card holding a sponge and its chocolate variant\n'

SPONGE = CARD | {
    'title': 'Invented vanilla sponge',
    'servings_text': None,
    'work_time_min': None,
    'total_time_min': None,
    'ingredient_groups': [{'label': None, 'lines': ['200 g flour', '100 g butter', '150 g sugar']}],
    'steps': ['Cream the butter and sugar until pale.', 'Fold in the flour and bake for 30 minutes.'],
    'unsure': [],
}
CHOCOLATE = SPONGE | {
    'kind': 'variant',
    'variant_of': 0,
    'title': 'Invented chocolate sponge',
    'ingredient_groups': [{'label': None, 'lines': ['250 g flour', '30 g cocoa powder']}],
    'steps': ['Sift the cocoa with the flour before folding it in.'],
    'changes': ['Use 250 g flour and add 30 g cocoa powder.'],
}


@pytest.fixture
def extractor(app):
    fake = FakeExtractor()
    app.state.readers = OnlyReader(fake)
    return fake


def reviewed(draft: dict, ingredients: list[str | None]) -> dict:
    """The draft as the cook saves progress after picking each line's ingredient (a pick is checked)."""
    lines = [
        line | {'ingredient_id': ingredient, 'checked': sorted({*line['checked'], 'ingredient'})}
        for line, ingredient in zip(draft['lines'], ingredients, strict=True)
    ]
    return draft | {'lines': [{k: v for k, v in line.items() if k != 'amount_in_brackets'} for line in lines]}


def test_a_variant_read_beside_its_base_saves_as_a_variant_and_both_are_found(client, extractor, data_dir):
    extractor.replies = [ok(recipes(SPONGE, CHOCOLATE))]
    response = client.post('/api/imports/file', files={'file': ('card.pdf', PDF, 'application/pdf')})
    assert response.status_code == 201, response.text
    base_job = response.json()
    base_draft = post(client, f'/api/imports/{base_job["id"]}/extract?reader=anthropic', None, status=200)['draft']
    [variant_item] = [item for item in get(client, '/api/imports') if item['id'] != base_job['id']]
    variant_draft = get(client, f'/api/imports/{variant_item["id"]}')['draft']
    # The model read the second recipe as a variant of the first, and only its changes.
    assert variant_draft['variant_of_import'] == base_job['id']
    assert [line['text'] for line in variant_draft['lines']] == ['250 g flour', '30 g cocoa powder']

    # The cook picks each line's ingredient and saves progress on both.
    base_job = put(client, f'/api/imports/{base_job["id"]}/draft', reviewed(base_draft, [FLOUR, BUTTER, SUGAR]))
    put(client, f'/api/imports/{variant_item["id"]}/draft', reviewed(variant_draft, [FLOUR, COCOA]))

    # No base given: the draft's own (its import, still in review), its changes only.
    proposal = post(client, f'/api/imports/{variant_item["id"]}/variant-proposal', {}, status=200)
    assert proposal['base']['kind'] == 'import' and proposal['base']['import_id'] == base_job['id']
    assert proposal['draft_holds'] == 'changes_only'
    assert proposal['name'] == 'Invented chocolate sponge'
    # The card's change in words is for the cook to check against the proposal (a changes-only draft keeps what it
    # leaves out, so a removal said only in words would be lost): not complete until the cook sends the operations.
    assert proposal['complete'] is False
    assert [(p['reason'], p['field']) for p in proposal['problems']] == [('changes_text', 'variant_changes')]
    no_operations = {'base_import_id': base_job['id']}
    post(client, f'/api/imports/{variant_item["id"]}/save-with-base', no_operations, status=422)
    # 250 / 200 = 1.25 more flour; the cocoa after the flour; the new step last (no draft step before it: a guess).
    assert [op['op'] for op in proposal['operations']] == ['rescale_line', 'add_line', 'add_step']
    assert proposal['operations'][0]['factor'] == 1.25
    assert [(p['change'], p['certain']) for p in proposal['lines']] == [
        ('rescale', True),
        ('add', True),
        ('kept', True),  # the butter and sugar the draft does not list
        ('kept', True),
    ]
    assert [(p['change'], p['certain']) for p in proposal['steps']] == [('add', False), ('kept', True), ('kept', True)]

    saved = post(
        client,
        f'/api/imports/{variant_item["id"]}/save-with-base',
        {
            'base_import_id': base_job['id'],
            'operations': proposal['operations'],
            'base_updated_at': proposal['base']['import_updated_at'],
        },
    )
    recipe, variant = saved['recipe'], saved['variant']
    assert recipe['id'] == proposal['base']['recipe_id']
    assert (variant['name'], variant['status']) == ('Invented chocolate sponge', 'ok')
    assert get(client, '/api/imports') == []  # both saved

    # The variant resolves to the base with its changes: 250 g flour, 30 g cocoa, then the base's butter and sugar.
    view = get(client, f'/api/recipes/{recipe["id"]}/variants/{variant["id"]}/view', units='as_entered')
    assert texts(view) == [
        ('All-purpose flour', '250 g'),
        ('Cocoa powder', '30 g'),
        ('Butter', '100 g'),
        ('Granulated sugar', '150 g'),
    ]
    assert [step['text'] for step in view['steps']] == [
        'Cream the butter and sugar until pale.',
        'Fold in the flour and bake for 30 minutes.',
        'Sift the cocoa with the flour before folding it in.',
    ]
    # The base is unchanged.
    assert texts(get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered')) == [
        ('All-purpose flour', '200 g'),
        ('Butter', '100 g'),
        ('Granulated sugar', '150 g'),
    ]
    # Search finds both, and only the variant has cocoa.
    assert sorted(search(client, 'sponge'), key=str) == sorted(
        [('Invented vanilla sponge', None), ('Invented vanilla sponge', 'Invented chocolate sponge')], key=str
    )
    assert search(client, 'cocoa') == [('Invented vanilla sponge', 'Invented chocolate sponge')]

    # Deleting the recipe takes both imports with it, and so their one original: neither keeps it for the other.
    originals = [path for path in data_dir.rglob('*') if path.is_file() and path.read_bytes() == PDF]
    assert len(originals) == 1
    response = client.delete(f'/api/recipes/{recipe["id"]}/variants/{variant["id"]}')
    assert response.status_code == 204, response.text
    assert originals[0].exists()  # the imports went with the base, not the variant
    asked = get(client, f'/api/recipes/{recipe["id"]}/deletion')
    assert (len(asked['imports']), asked['originals'], asked['originals_kept']) == (2, 1, 0)
    response = client.delete(f'/api/recipes/{recipe["id"]}')
    assert response.status_code == 204, response.text
    assert not originals[0].exists()


def test_a_tag_created_in_a_variants_review_is_created_and_added_when_both_are_saved(client, extractor):
    """The cook presses "Create tag" for one new tag of the variant, and not for the other (#448)."""
    extractor.replies = [ok(recipes(SPONGE, CHOCOLATE))]
    base = client.post('/api/imports/file', files={'file': ('card.pdf', PDF, 'application/pdf')}).json()['id']
    base_draft = post(client, f'/api/imports/{base}/extract?reader=anthropic', None, status=200)['draft']
    [variation] = [item['id'] for item in get(client, '/api/imports') if item['id'] != base]
    draft = get(client, f'/api/imports/{variation}')['draft']
    put(client, f'/api/imports/{base}/draft', reviewed(base_draft, [FLOUR, BUTTER, SUGAR]))
    tags = [{'name': 'Invented picnic', 'kind': 'occasion'}, {'name': 'Invented party', 'kind': 'occasion'}]
    put(client, f'/api/imports/{variation}/draft', reviewed(draft, [FLOUR, COCOA]) | {'tags': tags})

    asked = {'base_import_id': base, 'create_tags': ['Invented picnic']}
    proposal = post(client, f'/api/imports/{variation}/variant-proposal', asked, status=200)
    assert proposal['new_tags'] == ['Invented picnic']
    assert [(p['reason'], p['field']) for p in proposal['problems']] == [
        ('new_tag', 'Invented party'),
        ('changes_text', 'variant_changes'),
    ]
    saved = post(
        client,
        f'/api/imports/{base}/save-with-variations',
        {
            'base_updated_at': proposal['base']['import_updated_at'],
            'variations': [
                {
                    'import_id': variation,
                    'operations': proposal['operations'],
                    'updated_at': proposal['draft_updated_at'],
                    'create_tags': proposal['new_tags'],
                }
            ],
        },
    )

    [picnic] = [tag for tag in get(client, '/api/tags') if tag['name'].startswith('Invented')]
    assert (picnic['name'], picnic['kind']) == ('Invented picnic', 'occasion')
    recipe, variant = saved['recipe']['id'], saved['variants'][0]['id']
    view = get(client, f'/api/recipes/{recipe}/variants/{variant}/view')
    assert [tag['name'] for tag in view['tags']] == ['Invented picnic']
    assert get(client, f'/api/recipes/{recipe}')['tags'] == []


SPONGE_PAGE = (
    b'<html><head><title>Invented vanilla sponge</title><script type="application/ld+json">'
    b'{"@context":"https://schema.org","@type":"Recipe","name":"Invented vanilla sponge",'
    b'"recipeIngredient":["200 g flour","100 g butter","150 g sugar"],'
    b'"recipeInstructions":["Cream the butter and sugar.","Fold in the flour and bake."]}'
    b'</script></head><body><p>For chocolate, use 250 g flour and add 30 g cocoa powder.</p></body></html>'
)
WORDS_PAGE = b'<html><body><p>My sponge is flour, butter and sugar. For chocolate, add cocoa powder.</p></body></html>'
ADDRESS = 'https://bakes.example/sponge'


@pytest.mark.parametrize(
    ('page', 'typed', 'source'),
    [
        (SPONGE_PAGE, None, ADDRESS),
        (SPONGE_PAGE, 'Dana Sample', 'Dana Sample'),
        (SPONGE_PAGE, ' \u200b', ADDRESS),
        (WORDS_PAGE, None, ADDRESS),
    ],
    ids=['as imported', 'typed by the cook', 'blank', 'no draft before'],
)
def test_a_web_page_read_by_the_model_keeps_its_source_on_the_recipe_and_its_variant(
    app, client, extractor, page, typed, source
):
    app.state.fetch_page = serve_page(page)
    job = post(client, '/api/imports/url', {'url': ADDRESS})
    assert (job['draft'] is None) == (page == WORDS_PAGE)
    if typed is not None:
        put(client, f'/api/imports/{job["id"]}/draft', job['draft'] | {'source': typed})
    extractor.replies = [ok(recipes(SPONGE, CHOCOLATE))]

    base_draft = post(client, f'/api/imports/{job["id"]}/extract?reader=anthropic&replace=true', None, status=200)[
        'draft'
    ]

    [variant_item] = [item for item in get(client, '/api/imports') if item['id'] != job['id']]
    variant_draft = get(client, f'/api/imports/{variant_item["id"]}')['draft']
    assert (base_draft['source'], variant_draft['source']) == (source, source)

    put(client, f'/api/imports/{job["id"]}/draft', reviewed(base_draft, [FLOUR, BUTTER, SUGAR]))
    put(client, f'/api/imports/{variant_item["id"]}/draft', reviewed(variant_draft, [FLOUR, COCOA]))
    proposal = post(client, f'/api/imports/{variant_item["id"]}/variant-proposal', {}, status=200)
    saved = post(
        client,
        f'/api/imports/{variant_item["id"]}/save-with-base',
        {
            'base_import_id': job['id'],
            'operations': proposal['operations'],
            'base_updated_at': proposal['base']['import_updated_at'],
        },
    )
    recipe, variant = saved['recipe']['id'], saved['variant']['id']
    assert get(client, f'/api/recipes/{recipe}')['source'] == source
    assert get(client, f'/api/recipes/{recipe}/variants/{variant}')['source'] == source


def test_a_source_typed_for_one_recipe_never_goes_to_another_of_the_same_original(client, extractor):
    scone = SPONGE | {'title': 'Invented scone'}
    chocolate = CHOCOLATE | {'title': 'Invented chocolate sponge'}
    renamed = [SPONGE | {'title': 'Invented plain cake'}, scone]
    extractor.replies = [
        ok(recipes(SPONGE, scone)),
        ok(recipes(scone, SPONGE, chocolate | {'variant_of': 1})),  # another order, and a variant found this time
        ok(recipes(*renamed)),
    ]
    job = client.post('/api/imports/file', files={'file': ('card.pdf', PDF, 'application/pdf')}).json()['id']

    def read_again():
        post(client, f'/api/imports/{job}/extract?reader=anthropic&replace=true', None, status=200)
        drafts = [get(client, f'/api/imports/{item["id"]}')['draft'] for item in get(client, '/api/imports')]
        return {draft['title']: draft['source'] for draft in drafts}

    assert read_again() == {'Invented vanilla sponge': None, 'Invented scone': None}
    draft = get(client, f'/api/imports/{job}')['draft']
    put(client, f'/api/imports/{job}/draft', draft | {'source': 'Dana Sample'})

    assert read_again() == {
        'Invented scone': None,
        'Invented vanilla sponge': 'Dana Sample',
        'Invented chocolate sponge': 'Dana Sample',
    }

    # Two recipes, neither under the title it was typed for: whose it is can't be known.
    draft = get(client, f'/api/imports/{job}')['draft']
    put(client, f'/api/imports/{job}/draft', draft | {'title': 'Invented bun', 'source': 'Dana Sample'})
    assert read_again() == {'Invented plain cake': None, 'Invented scone': None}


def test_reading_the_card_again_drafts_no_second_copy_of_a_variant_already_saved(client, extractor):
    # The variant is saved as a variant of a sponge already in the library; its import records that base, not the
    # variant, so reading the card again must still know the chocolate sponge is saved.
    extractor.replies = [ok(recipes(SPONGE, CHOCOLATE)), ok(recipes(SPONGE, CHOCOLATE))]
    response = client.post('/api/imports/file', files={'file': ('card.pdf', PDF, 'application/pdf')})
    assert response.status_code == 201, response.text
    base_job = response.json()
    post(client, f'/api/imports/{base_job["id"]}/extract?reader=anthropic', None, status=200)
    [variant_item] = [item for item in get(client, '/api/imports') if item['id'] != base_job['id']]
    variant_draft = get(client, f'/api/imports/{variant_item["id"]}')['draft']
    put(client, f'/api/imports/{variant_item["id"]}/draft', reviewed(variant_draft, [FLOUR, COCOA]))
    sponge = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented vanilla sponge',
            'lines': [
                {'quantity_text': '200 g', 'unit': 'g', 'ingredient_id': FLOUR},
                {'quantity_text': '100 g', 'unit': 'g', 'ingredient_id': BUTTER},
            ],
            'steps': [{'text': 'Mix and bake.'}],
        },
    )
    proposal = post(
        client, f'/api/imports/{variant_item["id"]}/variant-proposal', {'base_recipe_id': sponge['id']}, status=200
    )
    post(
        client,
        f'/api/imports/{variant_item["id"]}/save-as-variant',
        {'base_recipe_id': sponge['id'], 'name': proposal['name'], 'operations': proposal['operations']},
    )

    post(client, f'/api/imports/{base_job["id"]}/extract?reader=anthropic&replace=true', None, status=200)

    assert [item['id'] for item in get(client, '/api/imports')] == [base_job['id']]


LOAF = SPONGE | {
    'title': 'Invented loaf',
    'ingredient_groups': [{'label': None, 'lines': ['200 g flour', '100 g butter', '150 g sugar', '3 eggs']}],
    'steps': ['Cream the butter and sugar until pale.', 'Beat in the eggs.', 'Fold in the flour and bake.'],
}
VEGAN_LOAF = LOAF | {
    'kind': 'variant',
    'variant_of': 0,
    'complete': True,
    'title': 'Invented vegan loaf',
    'ingredient_groups': [{'label': None, 'lines': ['200 g flour', '90 g sunflower oil', '150 g sugar']}],
    'steps': ['Whisk the oil and sugar until smooth.', 'Fold in the flour and bake.'],
}


def test_a_version_written_out_in_full_saves_as_a_variant_without_what_it_leaves_out(client, extractor):
    extractor.replies = [ok(recipes(LOAF, VEGAN_LOAF))]
    base_job = client.post('/api/imports/file', files={'file': ('card.pdf', PDF, 'application/pdf')}).json()
    base_draft = post(client, f'/api/imports/{base_job["id"]}/extract?reader=anthropic', None, status=200)['draft']
    [vegan] = [item['id'] for item in get(client, '/api/imports') if item['id'] != base_job['id']]
    vegan_job = get(client, f'/api/imports/{vegan}')
    assert vegan_job['draft_problem'] == (
        'A complete version of Invented loaf: save it as its variant, or as a recipe of its own.'
    )
    assert vegan_job['draft']['variant_of_import'] == base_job['id']
    put(client, f'/api/imports/{base_job["id"]}/draft', reviewed(base_draft, [FLOUR, BUTTER, SUGAR, EGG]))
    # Saving progress keeps what the model said the draft is.
    kept = put(client, f'/api/imports/{vegan}/draft', reviewed(vegan_job['draft'], [FLOUR, OIL, SUGAR]))
    assert kept['draft']['variant_complete'] is True

    proposal = post(client, f'/api/imports/{vegan}/variant-proposal', {}, status=200)
    assert (proposal['draft_holds'], proposal['problems']) == ('whole_recipe', [])
    variation = {'import_id': vegan, 'operations': proposal['operations']}
    saved = post(
        client,
        f'/api/imports/{base_job["id"]}/save-with-variations',
        {'variations': [variation], 'base_updated_at': proposal['base']['import_updated_at']},
    )

    recipe, [variant] = saved['recipe'], saved['variants']
    assert (variant['name'], variant['status']) == ('Invented vegan loaf', 'ok')
    view = get(client, f'/api/recipes/{recipe["id"]}/variants/{variant["id"]}/view', units='as_entered')
    assert texts(view) == [('All-purpose flour', '200 g'), ('Sunflower oil', '90 g'), ('Granulated sugar', '150 g')]
    assert [step['text'] for step in view['steps']] == [
        'Whisk the oil and sugar until smooth.',
        'Fold in the flour and bake.',
    ]
    # The base keeps its eggs.
    base_view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered')
    assert texts(base_view) == [
        ('All-purpose flour', '200 g'),
        ('Butter', '100 g'),
        ('Granulated sugar', '150 g'),
        ('Egg', '3'),
    ]


WATER = '68240a52-bc2b-42e9-83c8-fc5e202c614a'  # Water, seeded
PLUM = SPONGE | {
    'title': 'Invented plum cake',
    'ingredient_groups': [{'label': None, 'lines': ['200 g flour', '120 g plum puree', '150 g sugar']}],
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


def test_a_base_ingredient_not_matched_to_the_catalogue_is_shown_until_resolved_then_replaced(client, extractor):
    """The base's puree is in no catalogue: shown, not compared, and nothing saves until it is resolved (#318)."""
    extractor.replies = [ok(recipes(PLUM, PLAIN))]
    base = client.post('/api/imports/file', files={'file': ('card.pdf', PDF, 'application/pdf')}).json()['id']
    base_draft = post(client, f'/api/imports/{base}/extract?reader=anthropic', None, status=200)['draft']
    [plain] = [item['id'] for item in get(client, '/api/imports') if item['id'] != base]
    plain_draft = get(client, f'/api/imports/{plain}')['draft']
    base_draft = put(client, f'/api/imports/{base}/draft', reviewed(base_draft, [FLOUR, None, SUGAR]))['draft']
    put(client, f'/api/imports/{plain}/draft', reviewed(plain_draft, [WATER]))

    proposal = post(client, f'/api/imports/{plain}/variant-proposal', {}, status=200)

    flour, sugar = proposal['base_lines']
    assert (flour['text'], sugar['text']) == ('200 g All-purpose flour', '150 g Granulated sugar')
    assert proposal['base']['unread_lines'] == [
        {'index': 1, 'text': '120 g plum puree', 'reason': 'no_ingredient', 'after_line_id': flour['id']}
    ]
    assert [(p['part'], p['index'], p['reason']) for p in proposal['base']['problems']] == [
        ('line', 1, 'no_ingredient')
    ]
    # The water is added, not guessed to replace the flour or the sugar.
    assert [(p['base_line_id'], p['draft_line'], p['change']) for p in proposal['lines']] == [
        (None, 0, 'add'),
        (flour['id'], None, 'kept'),
        (sugar['id'], None, 'kept'),
    ]
    refused = {
        'base_import_id': base,
        'operations': proposal['operations'],
        'base_updated_at': proposal['base']['import_updated_at'],
    }
    post(client, f'/api/imports/{plain}/save-with-base', refused, status=422)
    assert get(client, '/api/recipes') == []

    # The cook creates the puree in the base's review, saves progress, and pairs the water with it.
    puree = post(client, '/api/ingredients', {'name': 'Invented plum puree'})['id']
    put(client, f'/api/imports/{base}/draft', reviewed(base_draft, [FLOUR, puree, SUGAR]))
    proposal = post(client, f'/api/imports/{plain}/variant-proposal', {}, status=200)
    assert (proposal['base']['unread_lines'], proposal['base']['problems']) == ([], [])
    assert [line['text'] for line in proposal['base_lines']] == [
        '200 g All-purpose flour',
        '120 g Invented plum puree',
        '150 g Granulated sugar',
    ]
    pair = {'draft_line': 0, 'base_line_id': proposal['base_lines'][1]['id']}
    proposal = post(client, f'/api/imports/{plain}/variant-proposal', {'line_pairs': [pair]}, status=200)
    assert [op['op'] for op in proposal['operations']] == ['replace_line']
    saved = post(
        client,
        f'/api/imports/{plain}/save-with-base',
        {
            'base_import_id': base,
            'operations': proposal['operations'],
            'base_updated_at': proposal['base']['import_updated_at'],
        },
    )

    # The variant has the water where the base has the puree; the base is as its card says.
    recipe, variant = saved['recipe']['id'], saved['variant']['id']
    assert (saved['variant']['name'], saved['variant']['status']) == ('Invented plain cake', 'ok')
    view = get(client, f'/api/recipes/{recipe}/variants/{variant}/view', units='as_entered')
    assert texts(view) == [('All-purpose flour', '200 g'), ('Water', '110 ml'), ('Granulated sugar', '150 g')]
    assert texts(get(client, f'/api/recipes/{recipe}/view', units='as_entered')) == [
        ('All-purpose flour', '200 g'),
        ('Invented plum puree', '120 g'),
        ('Granulated sugar', '150 g'),
    ]
    assert get(client, '/api/imports') == []


def in_review(client, draft):
    """A typed import whose draft the cook has kept as reviewed."""
    job = post(client, '/api/imports/text', {'text': 'Invented bake\n\n100 g flour\n\nMix and bake.'})
    return put(client, f'/api/imports/{job["id"]}/draft', draft)


def test_amounts_kept_with_their_original_text_save_and_read_as_the_review_shows_them(client):
    # The unit is only in its field on the flour, only in brackets on the butter: "1 stick (113g)" kept as 113 g.
    flour = {'text': '175 g flour', 'quantity_text': '175', 'quantity': 175, 'unit': 'g', 'ingredient_id': FLOUR}
    butter = {
        'text': '1 stick (113g) butter',
        'quantity_text': '1 stick (113g)',
        'quantity': 113,
        'unit': 'g',
        'ingredient_id': BUTTER,
    }
    cocoa = {
        'text': '1/2 tsp (3g) cocoa',
        'quantity_text': '1/2 tsp (3g)',
        'quantity': 3,
        'unit': 'g',
        'ingredient_id': COCOA,
    }
    steps = [{'text': 'Rub the butter into the flour and bake.'}]
    base = in_review(client, {'title': 'Invented shortcrust', 'lines': [flour, butter], 'steps': steps})
    dark = in_review(client, {'title': 'Invented dark shortcrust', 'lines': [flour, butter, cocoa], 'steps': steps})
    assert base['draft']['lines'][1]['quantity_text'] == '1 stick (113g)'  # what the review shows as the original

    proposal = post(client, f'/api/imports/{dark["id"]}/variant-proposal', {'base_import_id': base['id']}, status=200)
    assert [line['text'] for line in proposal['base_lines']] == ['175 g All-purpose flour', '113 g Butter']

    variation = {'import_id': dark['id'], 'name': 'Dark'}
    saved = post(client, f'/api/imports/{base["id"]}/save-with-variations', {'variations': [variation]})
    recipe, [variant] = saved['recipe'], saved['variants']
    assert [(line['quantity_text'], line['quantity'], line['unit']) for line in recipe['lines']] == [
        ('175', 175, 'g'),
        ('113', 113, 'g'),
    ]
    [added] = variant['operations']
    line = added['line']
    assert (added['op'], line['quantity_text'], line['quantity'], line['unit']) == ('add_line', '3', 3, 'g')
    view = get(client, f'/api/recipes/{recipe["id"]}/variants/{variant["id"]}/view', units='as_entered')
    assert texts(view) == [('All-purpose flour', '175 g'), ('Butter', '113 g'), ('Cocoa powder', '3 g')]
