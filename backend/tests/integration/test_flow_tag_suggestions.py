"""Suggesting type tags for the Untagged shelf (#288): a golden path through the real app, the model faked.

The cook has five invented recipes. Three have no type tag, so they are on the Untagged shelf (a cuisine tag does not
take one off it): by title, "Invented lemon curd", "Invented mystery" and "Invented vanilla SMBC". The cook asks what it
would cost, has them read in one call, accepts the curd's suggestion, changes the mystery's, skips the SMBC's, and
finds the recipes on their shelves.
"""

import json
import sqlite3
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from flows import get, ingredient, post, put, replace_body
from model_fakes import FakeExtractor, OnlyReader, TagModel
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


def suggested_in_a_run(client, app, recipe_ids, reader):
    """Ask about one batch in a run (#584), as the page does, and wait for it: its suggestions as they wait, and how
    many recipes it skipped."""
    started = post(client, '/api/tag-suggestions/runs', {'reader': reader, 'batches': [recipe_ids]}, 202)
    assert started['batches'] == 1
    assert app.state.tag_runs.wait(10), 'the run did not end'
    ended = get(client, '/api/tag-suggestions/run')
    assert (ended['state'], ended['batches_done'], ended['failures']) == ('done', 1, [])
    waiting = get(client, '/api/tag-suggestions')['suggestions']
    keys = ('recipe_id', 'title', 'revision', 'tag_ids')
    assert not any(s['changed'] or s['lost'] for s in waiting)
    return {'suggestions': [{key: s[key] for key in keys} for s in waiting], 'skipped': ended['skipped']}


def tag_names(client, recipe_id):
    return sorted(tag['name'] for tag in get(client, f'/api/recipes/{recipe_id}')['tags'])


def under(client, tag):
    return sorted(hit['title'] for hit in get(client, '/api/search', tag=[STARTER[tag]]))


def test_untagged_recipes_are_read_reviewed_and_shelved(client, app, model, data_dir):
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
    suggested = suggested_in_a_run(client, app, batch['recipe_ids'], estimate['provider'])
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
        'skipped': 0,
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

    # Nothing is added to a recipe yet: the suggestions wait for the cook.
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
    # Accepting let their suggestions go; skipping lets the SMBC's go, adding nothing.
    assert [w['recipe_id'] for w in get(client, '/api/tag-suggestions')['suggestions']] == [smbc['id']]
    assert client.delete(f'/api/tag-suggestions/{smbc["id"]}').status_code == 204
    assert get(client, '/api/tag-suggestions')['suggestions'] == []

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


def test_an_invented_crumble_is_offered_crumbles_and_cobblers_and_lands_under_fruit_desserts(client, app, model):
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
    suggested = suggested_in_a_run(client, app, batch['recipe_ids'], 'anthropic')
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
    app.state.readers = OnlyReader(
        OllamaExtractor(
            model='invented-eyes', text_model='invented-words', host='http://127.0.0.1:11434', timeout_s=120,
            transport=httpx.MockTransport(ollama),  # a run's call has a client of its own, over it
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

    suggested = suggested_in_a_run(client, app, batch['recipe_ids'], 'ollama')
    [asked] = ollama.asked
    assert asked['model'] == 'invented-words'
    assert asked['format'] == tag_suggestion.TASK.schema
    assert asked['options']['num_predict'] == 1_700  # its reply limit on this PC: 200 + 30 x 50
    by_title = {s['title']: s['tag_ids'] for s in suggested['suggestions']}
    assert by_title == {
        title: [STARTER['Breads' if 'loaf' in title else 'Curds']] for title in titles
    }  # 15 loaves, 15 curds
    assert suggested['skipped'] == 0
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


# ---- as a run in the background (#584) ----


def until(check, what, wait_s=10):
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        if found := check():
            return found
        time.sleep(0.02)
    raise AssertionError(f'never: {what}')


def test_a_run_goes_on_without_the_page_and_its_suggestions_wait_to_be_reviewed(app, data_dir):
    """The cook starts a run of two calls and leaves; another device finds it going on and the first call's
    suggestions waiting. The cook edits one recipe meanwhile, then accepts two suggestions, skips one and clears the
    rest; the recipes carry exactly the accepted tags, and what is left to ask about is only what was never asked."""
    model = TagModel(
        input_tokens=2_000,
        output_tokens=300,
        tags={
            'Invented apple cake': ['Cakes'],
            'Invented lemon curd': ['Curds'],
            'Invented rye loaf': ['Breads'],
            'Invented tomato sauce': ['Sauces'],
            'Invented mystery': [],
        },
    )
    app.state.readers = OnlyReader(model)
    second = model.holds[2] = threading.Event()
    with TestClient(app) as phone:
        butter = ingredient(phone, 'Invented butter')

        def make(title):
            line = {'ingredient_id': butter['id'], 'quantity': 100, 'unit': 'g'}
            return post(phone, '/api/recipes', {'title': title, 'lines': [line], 'steps': []})

        cake, curd, loaf, sauce, mystery = (
            make(t)
            for t in (
                'Invented apple cake',
                'Invented lemon curd',
                'Invented rye loaf',
                'Invented tomato sauce',
                'Invented mystery',
            )
        )
        never = make('Invented zucchini fritters')
        ids = {r['title']: r['id'] for r in (cake, curd, loaf, sauce, mystery, never)}

        # The estimate is of all six, by title, in one call; the cook asks about them in the two calls the page shows.
        [planned] = get(phone, '/api/tag-suggestions/estimate')['batches']
        assert planned['recipe_ids'] == [ids[t] for t in sorted(ids)]  # by title: apple, lemon, mystery, rye, ...
        first_call = [ids['Invented apple cake'], ids['Invented lemon curd'], ids['Invented mystery']]
        second_call = [ids['Invented rye loaf'], ids['Invented tomato sauce']]
        started = post(
            phone, '/api/tag-suggestions/runs', {'reader': 'anthropic', 'batches': [first_call, second_call]}, 202
        )
        assert (started['batches'], started['recipes'], started['local']) == (2, 5, False)
        assert model.reach(2).wait(10)
        # The phone's page is closed here: it polls no more. Another device opens the page, the run still going on.
        laptop = TestClient(app)
        going = get(laptop, '/api/tag-suggestions/run')
        assert (going['id'], going['state'], going['batches_done'], going['asking']) == (started['id'], 'running', 1, 2)
        waiting = get(laptop, '/api/tag-suggestions')['suggestions']
        assert [(s['title'], s['tag_ids'], s['changed']) for s in waiting] == [
            ('Invented apple cake', [STARTER['Cakes']], False),
            ('Invented lemon curd', [STARTER['Curds']], False),
            ('Invented mystery', [], False),
        ]
        # The curd is saved again meanwhile: its suggestion was for the recipe as it was.
        curd_now = get(laptop, f'/api/recipes/{ids["Invented lemon curd"]}')
        put(
            laptop,
            f'/api/recipes/{curd_now["id"]}',
            replace_body(curd_now, notes='Invented: less sugar', expected_revision=1),
        )

        second.set()
        ended = until(lambda: (r := get(laptop, '/api/tag-suggestions/run'))['state'] != 'running' and r, 'run ends')
        assert (ended['state'], ended['batches_done'], ended['asking'], ended['failures']) == ('done', 2, None, [])
        # Each call is in the ledger: 2 000 x $1 + 4 000 x $5 a million reserved, 2 000 + 300 x 5 spent.
        assert [(r['outcome'], r['reserved_microusd'], r['cost_microusd']) for r in ledger(data_dir)] == [
            ('ok', 22_000, 3_500),
            ('ok', 22_000, 3_500),
        ]

        waiting = {s['title']: s for s in get(laptop, '/api/tag-suggestions')['suggestions']}
        assert list(waiting) == [
            'Invented apple cake',
            'Invented lemon curd',
            'Invented mystery',
            'Invented rye loaf',
            'Invented tomato sauce',
        ]
        assert waiting['Invented lemon curd']['changed'] is True
        assert waiting['Invented rye loaf']['tag_ids'] == [STARTER['Breads']]

        # Accept the cake and the loaf, and the curd too: that one is refused, as it changed.
        accepted = post(
            laptop,
            '/api/tag-suggestions/accept',
            {
                'recipes': [
                    {'recipe_id': s['recipe_id'], 'revision': s['revision'], 'tag_ids': s['tag_ids']}
                    for s in (
                        waiting['Invented apple cake'],
                        waiting['Invented rye loaf'],
                        waiting['Invented lemon curd'],
                    )
                ]
            },
            200,
        )
        assert [r['status'] for r in accepted['results']] == ['added', 'added', 'changed']
        # Skip the sauce; clear the rest (the curd and the mystery).
        assert laptop.delete(f'/api/tag-suggestions/{ids["Invented tomato sauce"]}').status_code == 204
        assert [s['title'] for s in get(laptop, '/api/tag-suggestions')['suggestions']] == [
            'Invented lemon curd',
            'Invented mystery',
        ]
        assert laptop.delete('/api/tag-suggestions').status_code == 204
        assert get(laptop, '/api/tag-suggestions')['suggestions'] == []

        # Read back: exactly the accepted tags, on their shelves; nothing on the others.
        assert tag_names(laptop, ids['Invented apple cake']) == ['Cakes']
        assert tag_names(laptop, ids['Invented rye loaf']) == ['Breads']
        for title in ('Invented lemon curd', 'Invented tomato sauce', 'Invented mystery', 'Invented zucchini fritters'):
            assert tag_names(laptop, ids[title]) == []
        assert under(laptop, 'Cakes') == ['Invented apple cake']
        assert under(laptop, 'Breads') == ['Invented rye loaf']
        # Left to ask about: the four untagged, the skipped and cleared ones among them, in one call.
        [left] = get(laptop, '/api/tag-suggestions/estimate')['batches']
        assert left['recipe_ids'] == [
            ids[t]
            for t in ('Invented lemon curd', 'Invented mystery', 'Invented tomato sauce', 'Invented zucchini fritters')
        ]


def test_a_run_on_this_pc_is_stopped_mid_call_and_keeps_only_what_came_before(app, data_dir):
    """The real local provider over a mock Ollama: the first call answers, the second never does until the cook stops
    it; Stop cuts it off at once. Nothing of the second is kept, and nothing is in the ledger."""
    ollama = Ollama()
    stuck = threading.Event()
    asked_second = threading.Event()

    def chat(request):
        if len(ollama.asked) == 1:  # the second call: Ollama still reading the prompt
            ollama.asked.append(json.loads(request.content))
            asked_second.set()
            assert stuck.wait(10), 'the call was never cut off'
            raise httpx.ReadError('connection closed', request=request)
        return ollama(request)

    class Transport(httpx.MockTransport):
        def close(self):  # a call's own client closed: by Stop, while the second call waits, its connection goes
            if asked_second.is_set():
                stuck.set()

    local = OllamaExtractor(
        model='invented-eyes',
        text_model='invented-words',
        host='http://127.0.0.1:11434',
        timeout_s=120,
        transport=Transport(chat),
    )
    app.state.readers = OnlyReader(local)
    with TestClient(app) as client:
        butter = ingredient(client, 'Invented butter')
        line = {'ingredient_id': butter['id'], 'quantity': 50, 'unit': 'g'}
        loaf = post(client, '/api/recipes', {'title': 'Invented loaf 01', 'lines': [line], 'steps': []})
        curd = post(client, '/api/recipes', {'title': 'Invented curd 02', 'lines': [line], 'steps': []})
        post(client, '/api/tag-suggestions/runs', {'reader': 'ollama', 'batches': [[loaf['id']], [curd['id']]]}, 202)
        assert asked_second.wait(10)
        stopping = post(client, '/api/tag-suggestions/run/stop', {}, 200)
        assert (stopping['local'], stopping['stop_requested']) == (True, True)
        ended = until(lambda: (r := get(client, '/api/tag-suggestions/run'))['state'] != 'running' and r, 'run ends')
        assert (ended['state'], ended['batches_done'], ended['error']) == ('stopped', 1, None)
        assert [(s['title'], s['tag_ids']) for s in get(client, '/api/tag-suggestions')['suggestions']] == [
            ('Invented loaf 01', [STARTER['Breads']])
        ]
        assert ledger(data_dir) == []
        assert [asked['model'] for asked in ollama.asked] == ['invented-words', 'invented-words']
