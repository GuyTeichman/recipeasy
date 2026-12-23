"""What saving an import with its variants stores, for the same choices: pinned on the pages before #378, which took
five stages and three save buttons, and kept through the one page that replaced them.

Only the `Cook` below knows the screens. The page is `pages/sponge-card.html`; the model is mocked at the `Extractor`
(`serve_app.InventedModel`). Every recipe is invented, and nothing is sent anywhere.
"""

import json
import re

import pytest
from playwright.sync_api import Locator, Page, expect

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


class Cook:
    """The choices a cook makes for the import, on the screens there are."""

    def __init__(self, page: Page):
        self.page = page
        self.url = page.url
        self.variants = page.get_by_role('region', name='Its variations')

    def card(self, title: str) -> Locator:
        return self.variants.locator('.variation-checklist > li').filter(
            has=self.page.get_by_role('checkbox', name=title)
        )

    def _changes(self, card: Locator) -> None:
        summary = card.locator('summary', has_text='Its changes')
        if summary.locator('..').get_attribute('open') is None:
            summary.click()

    def _edit(self, ingredient: int, amount: str) -> None:
        line = self.page.get_by_role('listitem', name=f'Ingredient {ingredient}')
        line.get_by_role('textbox', name='Amount').fill(amount)
        self.page.get_by_role('button', name='Save progress').click()

    def edit_base(self, ingredient: int, amount: str) -> None:
        self._edit(ingredient, amount)
        self.page.get_by_role('link', name='Next: its variations').click()

    def edit_variant(self, title: str, ingredient: int, amount: str) -> None:
        self.variants.get_by_role('link', name=f'Open its review ({title})').click()
        expect(self.page.get_by_label('Title', exact=True)).to_have_value(title)
        self._edit(ingredient, amount)
        self.page.get_by_role('link', name=re.compile('^Back to')).click()

    def untick(self, title: str) -> None:
        self.variants.get_by_role('checkbox', name=title).uncheck()

    def answer(self, title: str, instead: bool) -> None:
        """The one guess of this variant: its ingredient is instead of the vanilla, or as well as it."""
        card = self.card(title)
        self._changes(card)
        guess = card.locator('.proposal-row').filter(has_text='a guess: check it')
        choice = '1 tsp Vanilla extract' if instead else 'Nothing in the base: a new one'
        guess.get_by_label('In the base, this ingredient is').select_option(label=choice)
        answered = card.locator('.proposal-row').filter(has_text='2 tsp Almond extract')
        expect(answered).to_contain_text('paired by you' if instead else 'Added')

    def accept_words(self, title: str) -> None:
        """The changes the page states in words were checked against those shown."""
        card = self.card(title)
        self._changes(card)
        card.get_by_label('I have checked these: save the variant as proposed').check()

    def save(self, variants: int) -> None:
        # With none ticked, only "Save recipe" at the end of the form is left.
        if variants == 0:
            name = 'Save recipe'
        else:
            name = 'Save base + all variations' if variants == 2 else 'Save base + 1 variation'
        self.page.get_by_role('button', name=name, exact=True).click()
        self.page.wait_for_url(re.compile(rf'/recipes/{ID}(\?.*)?$'))


@pytest.fixture
def imported(page: Page, start, tmp_path):
    """A base read with two variants beside it, on its page: the cook and the server."""
    reply = tmp_path / 'reply.json'
    reply.write_text(json.dumps({'recipes': [SPONGE, COCOA, ALMOND]}), encoding='utf-8')
    server = start(model_reply=reply)
    job = server.api.post('/api/imports/url', json={'url': 'https://recipes.example/sponge-card'}).json()
    read = server.api.post(f'/api/imports/{job["id"]}/extract?replace=true')
    assert read.status_code == 200, read.text
    page.goto(f'{server.url}/imports/{job["id"]}')
    cook = Cook(page)
    expect(cook.variants.get_by_role('checkbox')).to_have_count(2)
    return cook, server


def saved(server) -> dict:
    """What is stored: the base's lines and steps, each variant's patch (its own ids named by place) and what it
    resolves to, and the titles still in review."""
    [recipe] = server.api.get('/api/recipes').json()
    recipe = server.api.get(f'/api/recipes/{recipe["id"]}').json()
    names = dict(zip([line['id'] for line in recipe['lines']], ('flour', 'butter', 'sugar', 'vanilla'), strict=True))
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
    'operations': [{'op': 'replace_line', 'line_id': 'vanilla', 'line': ALMOND_LINE}],
    'lines': [FLOUR, BUTTER, SUGAR, (2, 'us_tsp', 'Almond extract')],
    'steps': SPONGE['steps'],
}
ALMOND_AS_WELL = {
    'operations': [{'op': 'add_line', 'after_line_id': 'vanilla', 'line': {'id': 'added 0', **ALMOND_LINE}}],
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
    cook.edit_variant(COCOA_NAME, 2, '40 g')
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
