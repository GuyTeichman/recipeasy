"""A scanned Hebrew recipe (PDF) read on this PC (#442): its page as a picture, copied, translated, checked, saved;
and the same card as a long screenshot a browser saved as a PDF, its pages pictures of pieces of it (#578); and as a
scan of 12 pages, more than the local model takes, read by its first 10 with a note saying so (#585).

The real local provider runs, over a mock transport standing in for Ollama: the image model copies the invented card in
Hebrew, then the text model translates the pieces it is sent. One translation changes an amount, as a small model does:
that line must reach the review in its own words, marked. Nothing is sent anywhere and no Ollama is needed.
"""

import base64
import io
import json

import httpx
import pytest
from flows import EGG, FLOUR, form_line, get, post, review_body
from invented_pdfs import screenshot_pages
from model_fakes import OnlyReader
from PIL import Image
from reading import read as read_import

from recipeasy.domain import step_input_reading
from recipeasy.providers.ollama import OllamaExtractor

# The invented card: 2 cups flour, 3 eggs, 200 g chocolate 70%, ½ tsp salt; bake 40 minutes at 180 degrees.
CARD = {
    'kind': 'recipe',
    'variant_of': None,
    'title': 'עוגת שוקולד מומצאת',
    'description': None,
    'yield_text': None,
    'servings_text': None,
    'work_time_min': None,
    'total_time_min': 60,
    'tin_size': None,
    'equipment': None,
    'ingredient_groups': [
        {'label': None, 'lines': ['2 כוסות קמח', '3 ביצים', '200 גרם שוקולד 70%', '½ כפית מלח']},
    ],
    'steps': ['לאפות 40 דקות ב-180 מעלות.'],
    'notes': None,
    'changes': [],
}
# What the text model answers for each piece; the chocolate comes back with another number.
ENGLISH = {
    'עוגת שוקולד מומצאת': 'Invented chocolate cake',
    'קמח': 'all-purpose flour',
    'ביצים': 'eggs',
    'שוקולד 70%': 'chocolate 60%',
    'מלח': 'salt',
    'לאפות 40 דקות ב-180 מעלות.': 'Bake for 40 minutes at 180 degrees.',
}


class Ollama:
    """Ollama's chat endpoint as the app sees it: it answers by the model named, and keeps what it was sent."""

    def __init__(self):
        self.asked: list[dict] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.asked.append(body)
        if body['model'] == 'invented-eyes':
            answer = {'recipes': [CARD], 'source_language': 'Hebrew'}
        elif body['messages'][0]['content'] == step_input_reading.SYSTEM_PROMPT:
            # Which lines and steps each step uses (#484), over the draft read: the one step bakes them all.
            uses = [{'id': f'L{n}', 'fraction': None, 'evidence': ''} for n in range(1, 5)]
            answer = {'steps': [{'step': 'S1', 'starts_new': False, 'uses': uses}], 'unused': []}
        else:
            document = body['messages'][1]['content'].split('<document>\n')[1].split('\n</document>')[0]
            pieces = dict(line.split(': ', 1) for line in document.splitlines())
            # Each line under its number, repeating how it starts, as it is asked to.
            answer = {
                'lines': [
                    {'n': int(n), 'starts': ' '.join(text.split()[:3]), 'english': ENGLISH[text]}
                    for n, text in pieces.items()
                ]
            }
        text = json.dumps(answer, ensure_ascii=False)
        chunks = [{'message': {'content': part}, 'done': False} for part in (text[:50], text[50:])]
        chunks.append({'done': True, 'done_reason': 'stop', 'prompt_eval_count': 3_000, 'eval_count': 400})
        return httpx.Response(200, content='\n'.join(json.dumps(chunk) for chunk in chunks).encode())


@pytest.fixture
def ollama(app):
    server = Ollama()
    model = OllamaExtractor(
        model='invented-eyes',
        text_model='invented-words',
        host='http://127.0.0.1:11434',
        timeout_s=60,
        http_client=httpx.Client(transport=httpx.MockTransport(server)),
    )
    app.state.readers = OnlyReader(model)
    return server


def scan(pages: int = 1) -> bytes:
    """A scan: each page a picture of it, over all of it; page n is 600 + n - 1 wide, to tell them apart."""
    first, *rest = [Image.new('RGB', (600 + n, 800), (250, 240, 230)) for n in range(pages)]
    out = io.BytesIO()
    first.save(out, 'PDF', resolution=72, save_all=True, append_images=rest)
    return out.getvalue()


# What the draft says of a scan cut to the 10 pages the local model takes (#585).
FIRST_TEN = (
    'Only pages 1–10 of 12 were read: the recipe may go on after page 10, so check it against the original, or read it '
    'with Claude.'
)


@pytest.mark.parametrize(
    ('pdf', 'sizes', 'pages', 'note'),
    [
        (scan, [(600, 800)], 1, None),
        # A long screenshot of the card a browser saved as a PDF: letter pages each drawing a piece of it, the last
        # only its tail, 0.178 of the page and no other ink. Every page is read as the picture it is (#578).
        (lambda: screenshot_pages(745, 745, 150), [(576, 745), (576, 745), (576, 150)], 3, None),
        # 12 scanned pages: the first 10 are sent, in order, and the draft says the last two were not read (#585).
        (lambda: scan(12), [(600 + n, 800) for n in range(10)], 12, FIRST_TEN),
    ],
    ids=['scan', 'screenshot', 'twelve-page scan'],
)
def test_a_hebrew_scan_read_on_this_pc_saves_as_the_english_recipe_with_its_own_amounts(
    client, ollama, pdf, sizes, pages, note
):
    response = client.post('/api/imports/file', files={'file': ('invented.pdf', pdf(), 'application/pdf')})
    assert response.status_code == 201, response.text
    job = response.json()
    assert job['extraction']['local'] is True

    assert job['read_by'] is None
    read = read_import(client, f'/api/imports/{job["id"]}/extract?reader=anthropic')
    draft = read['draft']
    # Each model for what it did (#462): the one read the scan, the other translated it.
    assert read['read_by'] == {'provider': 'ollama', 'model': 'invented-eyes', 'translated_by': ['invented-words']}

    reading, translating, again, steps = ollama.asked
    assert '<document>\n1: שוקולד 70%\n</document>' in again['messages'][1]['content']  # only what was refused
    pictures = reading['messages'][1]['images']
    assert [Image.open(io.BytesIO(base64.b64decode(picture))).size for picture in pictures] == sizes  # its own
    # The review's Original (#344) shows each page as the same picture.
    # Every page, those past the 10 read too, for the cook to check the draft against.
    original = get(client, f'/api/imports/{job["id"]}/pages')['pages']
    assert [page['kind'] for page in original] == ['scan'] * pages
    assert client.get(original[-1]['picture_url']).status_code == 200
    # What was left out is said beside the draft (after what the translation says), and is still there when the review
    # is opened again. A PDF read whole says nothing of pages.
    for problem in (read['draft_problem'], get(client, f'/api/imports/{job["id"]}')['draft_problem']):
        assert problem.startswith('1 of 6 texts were left in Hebrew')
        assert problem.endswith(note) if note else 'Only pages' not in problem
    assert (reading['model'], translating['model']) == ('invented-eyes', 'invented-words')
    assert 'images' not in translating['messages'][1]
    # Then the text model is asked what each step uses, over the draft read (#484): its lines and steps by id.
    assert steps['model'] == 'invented-words' and 'images' not in steps['messages'][1]
    assert '<document>\nINGREDIENT LINES\nL1: ' in steps['messages'][1]['content']

    assert (draft['title'], draft['source_language']) == ('Invented chocolate cake', 'Hebrew')
    # An Israeli cup stays one, and the chocolate keeps its own words: 70% never becomes 60%.
    assert [(line['quantity'], line['name']) for line in draft['lines']] == [
        (2, 'all-purpose flour'),
        (3, 'eggs'),
        (200, 'שוקולד 70%'),
        (0.5, 'salt'),
    ]
    assert draft['lines'][0]['unit'] == 'il_cup'
    # Marked for the cook: the kept line, and the ½ a small model may have misread. The rest are not.
    assert ['low' in line['confidence'].values() for line in draft['lines']] == [False, False, True, True]
    assert [step['text'] for step in draft['steps']] == ['Bake for 40 minutes at 180 degrees.']
    # The words name no line, so the rules offer none; the model's reading offers all four, only offered (rule 7).
    assert [(s['lines'], s['confidence'], s['reason']) for s in draft['steps'][0]['suggested_inputs']] == [
        ([n], 'medium', "the model's reading") for n in range(4)
    ]
    assert draft['steps'][0]['input_lines'] == []

    flour, eggs, chocolate, salt = draft['lines']
    chocolate_id = post(client, '/api/ingredients', {'name': 'Test dark chocolate'})['id']
    salt_id = post(client, '/api/ingredients', {'name': 'Test fine salt'})['id']
    body = review_body(
        draft,
        [
            form_line(flour, ingredient_id=FLOUR),
            form_line(eggs, ingredient_id=EGG),
            form_line(chocolate, ingredient_id=chocolate_id),
            form_line(salt, ingredient_id=salt_id),
        ],
    )
    recipe = post(client, f'/api/imports/{job["id"]}/save', body)

    view = get(client, f'/api/recipes/{recipe["id"]}/view', units='as_entered')
    assert view['title'] == 'Invented chocolate cake'
    assert [step['text'] for step in view['steps']] == ['Bake for 40 minutes at 180 degrees.']
    saved = get(client, f'/api/recipes/{recipe["id"]}')
    assert [(line['quantity'], line['unit']) for line in saved['lines']] == [
        (2, 'il_cup'),
        (3, None),
        (200, 'g'),
        (0.5, 'il_tsp'),
    ]
