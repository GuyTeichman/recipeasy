"""Suggesting type tags for the Untagged shelf (#288): a golden path through the real app, the model faked.

The cook has five invented recipes. Three have no type tag, so they are on the Untagged shelf (a cuisine tag does not
take one off it): by title, "Invented lemon curd", "Invented mystery" and "Invented vanilla SMBC". The cook asks what it
would cost, has them read in one call, accepts the curd's suggestion, changes the mystery's, skips the SMBC's, and
finds the recipes on their shelves.
"""

import json
import sqlite3

import httpx
import pytest
from flows import get, ingredient, post, put, replace_body
from model_fakes import FakeExtractor, OnlyReader
from model_fakes import ok as reply

from recipeasy.domain import tag_suggestion
from recipeasy.providers.ollama import OllamaExtractor
from recipeasy.starter_tags import STARTER_TAGS

STARTER = {tag.name: tag.id for tag in STARTER_TAGS}


@pytest.fixture
def model(app):
    fake = FakeExtractor(input_tokens=2_000)  # $1 in / $5 out per million tokens
    app.state.readers = OnlyReader(fake)
    return fake


def answer(sent, by_title):
    """The model's reply giving these tags, by name, to these recipes, by title: with the numbers it was sent."""
    body = json.loads(sent.text.removeprefix('<document>\n').removesuffix('\n</document>'))
    tag = {name: n for n, name, _ in body['tags']}
    recipe = {title: n for n, title, _ in body['recipes']}
    return json.dumps(
        {'suggestions': [{'recipe': recipe[t], 'tags': [tag[name] for name in names]} for t, names in by_title.items()]}
    )


def ledger(data_dir):
    with sqlite3.connect(data_dir / 'recipeasy.db') as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute('SELECT * FROM model_usage')]


def tag_names(client, recipe_id):
    return sorted(tag['name'] for tag in get(client, f'/api/recipes/{recipe_id}')['tags'])


def under(client, tag):
    return sorted(hit['title'] for hit in get(client, '/api/search', tag=[STARTER[tag]]))


def test_untagged_recipes_are_read_reviewed_and_shelved(client, model, data_dir):
    lemon = ingredient(client, 'Invented lemon')
    white = ingredient(client, 'Invented egg white')
    butter = ingredient(client, 'Invented butter')

    def make(title, *ingredients, tags=(), **fields):
        lines = [{'ingredient_id': i['id'], 'quantity': 100, 'unit': 'g', 'prep_note': 'PRIVATE'} for i in ingredients]
        body = {'title': title, 'lines': lines, 'steps': [{'text': 'PRIVATE method'}], 'tags': list(tags)}
        return post(client, '/api/recipes', body | fields)

    smbc = make('Invented vanilla SMBC', white, butter, notes='PRIVATE', source='PRIVATE')
    curd = make('Invented lemon curd', lemon, butter, tags=[{'name': 'French', 'kind': 'cuisine'}])
    sponge = make('Invented sponge', butter, tags=[{'name': 'Sponge cakes', 'kind': 'type'}])
    make('Invented crumble', butter, tags=[{'name': 'Cakes', 'kind': 'type'}])

    # Made of an ingredient and another recipe, whose name says more than the title does.
    lines = [
        {'ingredient_id': lemon['id'], 'quantity': 100, 'unit': 'g'},
        {'sub_recipe_id': sponge['id'], 'quantity': 2, 'unit': 'batch'},
    ]
    mystery = make('Invented mystery', lines=lines)

    # Nothing is sent to ask the cost: three recipes, in one call.
    estimate = get(client, '/api/tag-suggestions/estimate')
    assert (estimate['provider'], estimate['model'], estimate['local']) == ('anthropic', 'invented-model', False)
    [batch] = estimate['batches']
    assert batch['recipe_ids'] == [curd['id'], mystery['id'], smbc['id']]
    assert estimate['type_tags'] == len(STARTER_TAGS)
    assert (estimate['month_spent_usd'], estimate['monthly_cap_usd'], estimate['over_cap']) == (0, 20, False)
    # The likely reply is 500 + 3 x 20 = 560 tokens, $0.0028; the input, worked out here, is the rest.
    assert 0.0028 < estimate['likely_usd'] < 0.01
    assert model.sent == model.counted == []

    # Read: the curd is a curd; for the mystery the model says it is a bread; the SMBC gets the specific tag and one
    # above it, which is dropped.
    model.replies = [None]
    model_extract = model.extract

    def extract(document):
        model.replies = [
            reply(
                answer(
                    document,
                    {
                        'Invented lemon curd': ['Curds'],
                        'Invented mystery': ['Breads'],
                        'Invented vanilla SMBC': ['Frostings', 'Swiss meringue buttercream'],
                    },
                ),
                input_tokens=2_000,
                output_tokens=300,
            )
        ]
        return model_extract(document)

    model.extract = extract
    suggested = post(
        client, '/api/tag-suggestions', {'recipe_ids': batch['recipe_ids'], 'reader': estimate['provider']}, 200
    )
    assert suggested == {
        'suggestions': [
            {'recipe_id': curd['id'], 'title': 'Invented lemon curd', 'revision': 1, 'tag_ids': [STARTER['Curds']]},
            {'recipe_id': mystery['id'], 'title': 'Invented mystery', 'revision': 1, 'tag_ids': [STARTER['Breads']]},
            {
                'recipe_id': smbc['id'],
                'title': 'Invented vanilla SMBC',
                'revision': 1,
                'tag_ids': [STARTER['Swiss meringue buttercream']],
            },
        ],
        'skipped': [],
    }
    [document] = model.sent
    assert document.task == tag_suggestion.TASK
    assert model.counted == [document]
    assert 'PRIVATE' not in document.text and curd['id'] not in document.text
    assert json.loads(document.text.split('\n')[1])['recipes'] == [
        [1, 'Invented lemon curd', ['Invented lemon', 'Invented butter']],
        [2, 'Invented mystery', ['Invented lemon', 'Invented sponge']],
        [3, 'Invented vanilla SMBC', ['Invented egg white', 'Invented butter']],
    ]

    # The call is in the ledger, about no import: 2 000 x $1 + 4 000 x $5 a million reserved, 2 000 + 300 x 5 spent.
    [row] = ledger(data_dir)
    assert row['import_job_id'] is None
    assert (row['provider'], row['model'], row['outcome']) == ('anthropic', 'invented-model', 'ok')
    assert (row['reserved_microusd'], row['cost_microusd']) == (22_000, 3_500)
    assert (row['input_tokens'], row['output_tokens']) == (2_000, 300)
    assert get(client, '/api/model-usage')['month_spent_usd'] == 0.0035

    # Nothing is stored yet.
    assert tag_names(client, curd['id']) == ['French']
    assert tag_names(client, mystery['id']) == tag_names(client, smbc['id']) == []

    # Accept the curd as suggested, make the mystery a sauce and a filling instead, skip the SMBC.
    curd_before = get(client, f'/api/recipes/{curd["id"]}')
    accepted = post(
        client,
        '/api/tag-suggestions/accept',
        {
            'recipes': [
                {'recipe_id': curd['id'], 'revision': 1, 'tag_ids': [STARTER['Curds']]},
                {'recipe_id': mystery['id'], 'revision': 1, 'tag_ids': [STARTER['Sauces'], STARTER['Fillings']]},
            ]
        },
        200,
    )
    assert accepted == {
        'results': [{'recipe_id': curd['id'], 'status': 'added'}, {'recipe_id': mystery['id'], 'status': 'added'}]
    }

    # The curd keeps its cuisine and everything else; only its tags and revision differ. Not its time of change:
    # tagging a hundred old recipes must not put them first on the newest-first shelves.
    after = get(client, f'/api/recipes/{curd["id"]}')
    assert sorted(tag['name'] for tag in after['tags']) == ['Curds', 'French']
    assert after['revision'] == 2
    changed = {key for key in after if after[key] != curd_before[key]}
    assert changed == {'tags', 'revision'}
    assert tag_names(client, mystery['id']) == ['Fillings', 'Sauces']
    assert tag_names(client, smbc['id']) == []
    assert get(client, f'/api/recipes/{smbc["id"]}')['revision'] == 1

    # The shelves: Curds is under Fillings, so both are there; the SMBC is all that is left untagged.
    assert under(client, 'Fillings') == ['Invented lemon curd', 'Invented mystery']
    assert under(client, 'Sauces') == ['Invented mystery']
    assert under(client, 'Breads') == under(client, 'Frostings') == []
    [left] = get(client, '/api/tag-suggestions/estimate')['batches']
    assert left['recipe_ids'] == [smbc['id']]
    # And a later edit in the form goes on from the new revision.
    body = replace_body(after, title='Invented sharp curd', expected_revision=2)
    assert put(client, f'/api/recipes/{curd["id"]}', body)['revision'] == 3


def test_an_invented_crumble_is_offered_crumbles_and_cobblers_and_lands_under_fruit_desserts(client, model):
    # The second starter batch (#497) is among the type tags the model is sent: Crumbles & cobblers, under Fruit
    # desserts, each by its number. The model is faked: it answers with the number the call gave that name.
    apple = ingredient(client, 'Invented apple')
    oats = ingredient(client, 'Invented oats')
    lines = [{'ingredient_id': i['id'], 'quantity': 200, 'unit': 'g'} for i in (apple, oats)]
    crumble = post(client, '/api/recipes', {'title': 'Invented apple crumble', 'lines': lines, 'steps': []})

    [batch] = get(client, '/api/tag-suggestions/estimate')['batches']
    assert batch['recipe_ids'] == [crumble['id']]
    model_extract = model.extract

    def extract(document):
        body = json.loads(document.text.removeprefix('<document>\n').removesuffix('\n</document>'))
        number = {name: n for n, name, _ in body['tags']}
        listed = {name: above for _, name, above in body['tags']}
        # Offered with its parent, as the model is told the tree.
        assert listed['Crumbles & cobblers'] == [number['Fruit desserts']]
        assert listed['Fruit desserts'] == []
        model.replies = [reply(answer(document, {'Invented apple crumble': ['Crumbles & cobblers']}))]
        return model_extract(document)

    model.extract = extract
    suggested = post(client, '/api/tag-suggestions', {'recipe_ids': batch['recipe_ids'], 'reader': 'anthropic'}, 200)
    assert suggested['suggestions'] == [
        {
            'recipe_id': crumble['id'],
            'title': 'Invented apple crumble',
            'revision': 1,
            'tag_ids': [STARTER['Crumbles & cobblers']],
        }
    ]

    body = {'recipes': [{'recipe_id': crumble['id'], 'revision': 1, 'tag_ids': [STARTER['Crumbles & cobblers']]}]}
    assert post(client, '/api/tag-suggestions/accept', body, 200)['results'] == [
        {'recipe_id': crumble['id'], 'status': 'added'}
    ]
    assert tag_names(client, crumble['id']) == ['Crumbles & cobblers']
    # On the Fruit desserts shelf, by the hierarchy; on no shelf of the first batch.
    assert under(client, 'Fruit desserts') == ['Invented apple crumble']
    assert under(client, 'Cakes') == []


class Ollama:
    """Ollama's chat endpoint as the app sees it, for the tag task: each loaf a bread, each curd a curd, by the numbers
    the call gave them. It answers as a local model often writes JSON: two spaces deep, a few characters at a time."""

    def __init__(self):
        self.asked: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.asked.append(body)
        sent = body['messages'][1]['content'].split('<document>\n')[1].split('\n</document>')[0]
        document = json.loads(sent)
        tag = {name: n for n, name, _ in document['tags']}
        suggestions = [
            {'recipe': n, 'tags': [tag['Breads' if 'loaf' in title else 'Curds']]}
            for n, title, _ in document['recipes']
        ]
        text = json.dumps({'suggestions': suggestions}, indent=2)
        chunks = [{'message': {'content': text[at : at + 8]}, 'done': False} for at in range(0, len(text), 8)]
        chunks.append({'done': True, 'done_reason': 'stop', 'prompt_eval_count': 3_000, 'eval_count': 700})
        return httpx.Response(200, content='\n'.join(json.dumps(chunk) for chunk in chunks).encode())


def test_a_full_batch_is_tagged_on_this_pc_for_nothing(client, app, data_dir):
    # The cook's reader is the model on this PC; the real local provider runs, over a mock transport standing in for
    # Ollama. Thirty untagged recipes are one full batch, whose right answer is thirty entries alike but for their
    # numbers: it must be read, not taken for a model stuck repeating itself.
    ollama = Ollama()
    http = httpx.Client(transport=httpx.MockTransport(ollama))
    app.state.readers = OnlyReader(
        OllamaExtractor(
            model='invented-eyes', text_model='invented-words', host='http://127.0.0.1:11434', timeout_s=120,
            http_client=http,
        )
    )  # fmt: skip
    butter = ingredient(client, 'Invented butter')
    titles = [f'Invented {"loaf" if n % 2 else "curd"} {n:02}' for n in range(1, 31)]
    made = [
        post(
            client, '/api/recipes',
            {'title': title, 'lines': [{'ingredient_id': butter['id'], 'quantity': 50, 'unit': 'g'}], 'steps': []},
        )
        for title in titles
    ]  # fmt: skip
    ids = [recipe['id'] for recipe in made]

    # On this PC: nothing to pay, no cap, one call for all thirty.
    estimate = get(client, '/api/tag-suggestions/estimate', reader='ollama')
    assert (estimate['provider'], estimate['model'], estimate['local']) == ('ollama', 'invented-words', True)
    assert (estimate['likely_usd'], estimate['month_spent_usd'], estimate['monthly_cap_usd']) == (None, None, None)
    assert estimate['over_cap'] is False
    [batch] = estimate['batches']
    assert sorted(batch['recipe_ids']) == sorted(ids)
    assert batch['likely_usd'] is None
    assert ollama.asked == []

    suggested = post(client, '/api/tag-suggestions', {'recipe_ids': batch['recipe_ids'], 'reader': 'ollama'}, 200)
    [asked] = ollama.asked
    assert asked['model'] == 'invented-words'
    assert asked['format'] == tag_suggestion.TASK.schema
    assert asked['options']['num_predict'] == 1_700  # its reply limit on this PC: 200 + 30 x 50
    by_title = {s['title']: s['tag_ids'] for s in suggested['suggestions']}
    assert by_title == {
        title: [STARTER['Breads' if 'loaf' in title else 'Curds']] for title in titles
    }  # 15 loaves, 15 curds
    assert suggested['skipped'] == []
    # Free and on this PC: no row in the cost ledger.
    assert ledger(data_dir) == []

    accepted = post(
        client,
        '/api/tag-suggestions/accept',
        {
            'recipes': [
                {'recipe_id': s['recipe_id'], 'revision': s['revision'], 'tag_ids': s['tag_ids']}
                for s in suggested['suggestions']
            ]
        },
        200,
    )
    assert [r['status'] for r in accepted['results']] == ['added'] * 30
    assert tag_names(client, ids[0]) == ['Breads']  # Invented loaf 01
    assert tag_names(client, ids[1]) == ['Curds']  # Invented curd 02
    assert len(under(client, 'Breads')) == 15
    assert len(under(client, 'Fillings')) == 15  # Curds is under Fillings
    assert get(client, '/api/tag-suggestions/estimate', reader='ollama')['batches'] == []
