"""What saving an import with its variants stores, for the same choices: pinned on the pages before #378, which took
five stages and three save buttons, and kept through the one page that replaced them.

Only the `Cook` below knows the screens. The page is `pages/sponge-card.html`; the model is mocked at the `Extractor`
(`serve_app.InventedModel`). Every recipe is invented, and nothing is sent anywhere.
"""

import json
import re

import pytest
from playwright.sync_api import Locator, Page, expect

from import_review import edit_line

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
    'ingredient_groups': [
        {
            'label': None,
            'lines': ['200 g all-purpose flour', '100 g butter', '150 g sugar', '1 tsp vanilla extract'],
        }
    ],
    'steps': ['Cream the butter and sugar until pale.', 'Fold in the flour and bake for 30 minutes.'],
    'notes': None,
    'changes': [],
    'starts_before_document': False,
    'continues_after_document': False,
    'unsure': [],
    'step_uses': [],
}
COCOA = SPONGE | {
    'kind': 'variant',
    'variant_of': 0,
    'title': 'Invented cocoa sponge',
    'ingredient_groups': [{'label': None, 'lines': ['250 g all-purpose flour', '30 g cocoa powder']}],
    'steps': [],
    'changes': ['Use 250 g flour and add 30 g cocoa powder.'],
}
# The almond extract is in the vanilla's category, so the proposal guesses that it replaces it.
ALMOND = COCOA | {
    'title': 'Invented almond sponge',
    'ingredient_groups': [{'label': None, 'lines': ['2 tsp almond extract']}],
    'changes': ['Use 2 tsp of almond extract.'],
}


# Written out in full, so what it does not list, the vanilla, is left out.
PLAIN = COCOA | {
    'title': 'Invented plain sponge',
    'complete': True,
    'ingredient_groups': [{'label': None, 'lines': ['300 g all-purpose flour', '100 g butter', '150 g sugar']}],
    'steps': SPONGE['steps'],
    'changes': [],
}


class Cook:
    """The choices a cook makes for the import, on the screens there are."""

    def __init__(self, page: Page):
        self.page = page

    def card(self, title: str) -> Locator:
        return self.page.get_by_role('listitem', name=title)

    def edit_base(self, ingredient: int, amount: str) -> None:
        self.page.get_by_role('link', name='Review the recipe').click()
        line = edit_line(self.page, ingredient)
        line.get_by_role('textbox', name='Amount').fill(amount)
        self.page.get_by_role('button', name='Done', exact=True).click()

    def take_out_of_base(self, ingredient: int) -> None:
        self.page.get_by_role('link', name='Review the recipe').click()
        edit_line(self.page, ingredient)
        self.page.get_by_role('button', name=f'More for line {ingredient}').click()
        self.page.get_by_role('button', name=f'Remove line {ingredient}').click()
        self.page.get_by_role('button', name='Done', exact=True).click()

    def edit_variant(self, title: str, words: str, amount: str) -> None:
        card = self.card(title)
        card.get_by_role('button', name='Edit this variant').click()
        card.get_by_role('button', name=f'Change {words}').click()
        card.get_by_role('textbox', name='Amount').fill(amount)
        card.get_by_role('button', name='Done editing').click()

    def untick(self, title: str) -> None:
        self.card(title).get_by_role('checkbox', name=title).uncheck()

    def answer(self, title: str, instead: bool) -> None:
        """The one guess of this variant: its ingredient is instead of the vanilla, or as well as it."""
        choice = self.card(title).get_by_role('button', name='Instead of' if instead else 'As well')
        choice.click()
        expect(choice).to_have_attribute('aria-pressed', 'true')

    def accept_words(self, title: str) -> None:
        """The changes the page states in words were checked against those shown."""
        self.card(title).get_by_label('The changes shown do all of this').check()

    def save(self, variants: int) -> None:
        name = ('Save recipe', 'Save recipe and 1 variant', 'Save recipe and 2 variants')[variants]
        self.page.get_by_role('button', name=name, exact=True).click()
        self.page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))


@pytest.fixture
def imported(page: Page, start, tmp_path):
    """A base read with two variants beside it, on its page: the cook and the server."""
    return import_and_read(page, start, tmp_path, SPONGE, COCOA, ALMOND)


def import_and_read(page: Page, start, tmp_path, *recipes: dict):
    reply = tmp_path / 'reply.json'
    reply.write_text(json.dumps({'recipes': recipes}), encoding='utf-8')
    server = start(model_reply=reply)
    job = server.api.post('/api/imports/url', json={'url': 'https://recipes.example/sponge-card'}).json()
    read = server.api.post(f'/api/imports/{job["id"]}/extract?reader=ollama&replace=true')
    assert read.status_code == 200, read.text
    page.goto(f'{server.url}/imports/{job["id"]}')
    cook = Cook(page)
    expect(page.get_by_role('heading', name=f'Variants found with it ({len(recipes) - 1})')).to_be_visible()
    return cook, server


def saved(server) -> dict:
    """What is stored: the base's lines and steps, each variant's patch (its own ids named by place) and what it
    resolves to, and the titles still in review."""
    [recipe] = server.api.get('/api/recipes').json()
    recipe = server.api.get(f'/api/recipes/{recipe["id"]}').json()
    names = {line['id']: line['ingredient_name'].split()[-1].lower() for line in recipe['lines']}
    names |= {recipe['id']: 'base'}
    variants = {}
    for variant in server.api.get(f'/api/recipes/{recipe["id"]}/variants').json():
        path = f'/api/recipes/{recipe["id"]}/variants/{variant["id"]}'
        operations = server.api.get(path).json()['operations']
        added = [op['line']['id'] for op in operations if op['op'] == 'add_line']
        text = json.dumps(operations)
        for at, id_ in enumerate(added):
            text = text.replace(id_, f'added {at}')
        for id_, name in names.items():
            text = text.replace(id_, name)
        resolved = server.api.get(f'{path}/resolved').json()
        variants[variant['name']] = {
            'operations': [
                {key: without_ingredient(value) if key == 'line' else value for key, value in op.items()}
                for op in json.loads(text)
            ],
            'lines': lines(resolved),
            'steps': [step['text'] for step in resolved['steps']],
        }
    return {
        'title': recipe['title'],
        'lines': lines(recipe),
        'steps': [step['text'] for step in recipe['steps']],
        'variants': variants,
        'waiting': [item['title'] for item in server.api.get('/api/imports').json()],
    }


def without_ingredient(line: dict) -> dict:
    return {key: value for key, value in line.items() if key != 'ingredient_id' and value not in (None, False)}


def lines(recipe: dict) -> list[tuple]:
    return [(line['quantity'], line['unit'], line['ingredient_name']) for line in recipe['lines']]


FLOUR, BUTTER, SUGAR, VANILLA = (
    (200, 'g', 'All-purpose flour'),
    (100, 'g', 'Butter'),
    (150, 'g', 'Granulated sugar'),
    (1, 'us_tsp', 'Vanilla extract'),
)
BASE = {'title': 'Invented sponge', 'lines': [FLOUR, BUTTER, SUGAR, VANILLA], 'steps': SPONGE['steps']}


def cocoa(grams: int = 30, sugar=SUGAR) -> dict:
    """250 g of flour is 1.25 times the base's; the cocoa goes after it, and all else is the base's."""
    return {
        'operations': [
            {'op': 'rescale_line', 'line_id': 'flour', 'factor': 1.25},
            {
                'op': 'add_line',
                'after_line_id': 'flour',
                'line': {'id': 'added 0', 'quantity_text': f'{grams} g', 'quantity': grams, 'unit': 'g'},
            },
        ],
        'lines': [(250, 'g', 'All-purpose flour'), (grams, 'g', 'Cocoa powder'), BUTTER, sugar, VANILLA],
        'steps': SPONGE['steps'],
    }


ALMOND_LINE = {'quantity_text': '2 tsp', 'quantity': 2, 'unit': 'us_tsp'}
ALMOND_INSTEAD = {
    'operations': [{'op': 'replace_line', 'line_id': 'extract', 'line': ALMOND_LINE}],
    'lines': [FLOUR, BUTTER, SUGAR, (2, 'us_tsp', 'Almond extract')],
    'steps': SPONGE['steps'],
}
ALMOND_AS_WELL = {
    'operations': [{'op': 'add_line', 'after_line_id': 'extract', 'line': {'id': 'added 0', **ALMOND_LINE}}],
    'lines': [FLOUR, BUTTER, SUGAR, VANILLA, (2, 'us_tsp', 'Almond extract')],
    'steps': SPONGE['steps'],
}
COCOA_NAME, ALMOND_NAME = 'Invented cocoa sponge', 'Invented almond sponge'


def test_both_variants_the_guess_answered_instead(imported):
    cook, server = imported
    cook.accept_words(COCOA_NAME)
    cook.answer(ALMOND_NAME, instead=True)
    cook.accept_words(ALMOND_NAME)
    cook.save(2)
    assert saved(server) == BASE | {'variants': {COCOA_NAME: cocoa(), ALMOND_NAME: ALMOND_INSTEAD}, 'waiting': []}


def test_both_variants_the_guess_answered_as_well(imported):
    cook, server = imported
    cook.accept_words(COCOA_NAME)
    cook.answer(ALMOND_NAME, instead=False)
    cook.accept_words(ALMOND_NAME)
    cook.save(2)
    assert saved(server) == BASE | {'variants': {COCOA_NAME: cocoa(), ALMOND_NAME: ALMOND_AS_WELL}, 'waiting': []}


def test_a_variant_unticked_stays_in_review(imported):
    cook, server = imported
    cook.accept_words(COCOA_NAME)
    cook.untick(ALMOND_NAME)
    cook.save(1)
    assert saved(server) == BASE | {'variants': {COCOA_NAME: cocoa()}, 'waiting': [ALMOND_NAME]}


def test_no_variant_ticked_saves_the_recipe_alone(imported):
    cook, server = imported
    cook.untick(COCOA_NAME)
    cook.untick(ALMOND_NAME)
    cook.save(0)
    got = saved(server)
    assert sorted(got.pop('waiting')) == [ALMOND_NAME, COCOA_NAME]
    assert got == BASE | {'variants': {}}


def test_a_variant_edited_before_saving(imported):
    cook, server = imported
    cook.edit_variant(COCOA_NAME, '30 g Cocoa powder', '40 g')
    cook.accept_words(COCOA_NAME)
    cook.untick(ALMOND_NAME)
    cook.save(1)
    assert saved(server) == BASE | {'variants': {COCOA_NAME: cocoa(grams=40)}, 'waiting': [ALMOND_NAME]}


def test_the_base_edited_in_its_review_first(imported):
    cook, server = imported
    cook.edit_base(3, '160 g')
    cook.accept_words(COCOA_NAME)
    cook.untick(ALMOND_NAME)
    cook.save(1)
    sugar = (160, 'g', 'Granulated sugar')
    assert saved(server) == {
        'title': 'Invented sponge',
        'lines': [FLOUR, BUTTER, sugar, VANILLA],
        'steps': SPONGE['steps'],
        'variants': {COCOA_NAME: cocoa(sugar=sugar)},
        'waiting': [ALMOND_NAME],
    }


def test_an_answer_changed_afterwards_is_the_one_saved(imported):
    cook, server = imported
    cook.untick(COCOA_NAME)
    cook.answer(ALMOND_NAME, instead=True)
    cook.accept_words(ALMOND_NAME)
    cook.answer(ALMOND_NAME, instead=False)
    cook.accept_words(ALMOND_NAME)  # the tick was for the other answer
    cook.save(1)
    assert saved(server) == BASE | {'variants': {ALMOND_NAME: ALMOND_AS_WELL}, 'waiting': [COCOA_NAME]}


def test_a_variant_edited_then_unticked_keeps_its_edit_in_review(imported):
    cook, server = imported
    cook.edit_variant(COCOA_NAME, '30 g Cocoa powder', '40 g')
    cook.untick(COCOA_NAME)
    cook.answer(ALMOND_NAME, instead=True)
    cook.accept_words(ALMOND_NAME)
    cook.save(1)
    assert saved(server) == BASE | {'variants': {ALMOND_NAME: ALMOND_INSTEAD}, 'waiting': [COCOA_NAME]}
    [waiting] = server.api.get('/api/imports').json()
    draft = server.api.get(f'/api/imports/{waiting["id"]}').json()['draft']
    assert [line['quantity_text'] for line in draft['lines']] == ['250 g', '40 g']


def test_a_variant_written_out_in_full_leaves_out_what_it_does_not_list(page: Page, start, tmp_path):
    cook, server = import_and_read(page, start, tmp_path, SPONGE, PLAIN)
    cook.save(1)  # nothing is a guess, and nothing is said in words: nothing to answer
    plain = {
        'operations': [
            {'op': 'rescale_line', 'line_id': 'flour', 'factor': 1.5},  # 300 / 200
            {'op': 'remove_line', 'line_id': 'extract'},
        ],
        'lines': [(300, 'g', 'All-purpose flour'), BUTTER, SUGAR],
        'steps': SPONGE['steps'],
    }
    assert saved(server) == BASE | {'variants': {'Invented plain sponge': plain}, 'waiting': []}


def test_a_line_taken_out_of_the_base_is_added_by_the_variant_that_changed_it(imported):
    cook, server = imported
    cook.take_out_of_base(1)
    cook.accept_words(COCOA_NAME)
    cook.untick(ALMOND_NAME)
    cook.save(1)
    flour, powder = ({'quantity_text': f'{g} g', 'quantity': g, 'unit': 'g'} for g in (250, 30))
    # With no line of the base's before them, both go after its last, in their own order.
    assert saved(server) == {
        'title': 'Invented sponge',
        'lines': [BUTTER, SUGAR, VANILLA],
        'steps': SPONGE['steps'],
        'variants': {
            COCOA_NAME: {
                'operations': [
                    {'op': 'add_line', 'after_line_id': 'extract', 'line': {'id': 'added 0', **flour}},
                    {'op': 'add_line', 'after_line_id': 'added 0', 'line': {'id': 'added 1', **powder}},
                ],
                'lines': [BUTTER, SUGAR, VANILLA, (250, 'g', 'All-purpose flour'), (30, 'g', 'Cocoa powder')],
                'steps': SPONGE['steps'],
            }
        },
        'waiting': [ALMOND_NAME],
    }


def test_the_guess_says_which_group_the_line_is_in(page: Page, start, tmp_path):
    """A base in two groups: the question names the group of the line it asks about (#471)."""
    grouped = SPONGE | {
        'ingredient_groups': [
            {'label': None, 'lines': SPONGE['ingredient_groups'][0]['lines'][:3]},
            {'label': 'Flavour', 'lines': SPONGE['ingredient_groups'][0]['lines'][3:]},
        ]
    }
    cook, server = import_and_read(page, start, tmp_path, grouped, ALMOND)
    question = cook.card(ALMOND_NAME).get_by_role('group').filter(has_text='One change is a guess')
    expect(question).to_contain_text('instead of the 1 tsp Vanilla extract in Flavour, or as well?')
    cook.answer(ALMOND_NAME, instead=True)
    cook.accept_words(ALMOND_NAME)
    cook.save(1)
    # The almond extract takes the vanilla's place, in its group.
    instead = [{'op': 'replace_line', 'line_id': 'extract', 'line': ALMOND_LINE | {'group_label': 'Flavour'}}]
    assert saved(server)['variants'] == {ALMOND_NAME: ALMOND_INSTEAD | {'operations': instead}}
