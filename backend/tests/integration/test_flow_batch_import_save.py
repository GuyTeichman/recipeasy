"""Batch import from the terminal → review in the app → save (#222, inventory #7).

`recipeasy-batch-import` captures and drafts a folder while the app is not looking. Its jobs must then be the
app's own: listed for review, saved as recipes, and their originals removed with the recipe. The CLI runs against
the same data dir the app serves, the model is a `FakeExtractor` and pages come from the real fetcher over a mock
transport.
"""

import io

from fastapi.testclient import TestClient
from flows import EGG, FLOUR, get, post, serve_page
from model_fakes import FakeExtractor
from test_batch_gather import tiny_pdf

from recipeasy import batch_cli, db
from recipeasy.main import create_app

PAGE = (
    b'<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"Recipe",'
    b'"name":"Invented oat biscuits","recipeIngredient":["150 g flour","1 egg"],'
    b'"recipeInstructions":["Mix.","Bake for 12 minutes."]}</script></head><body></body></html>'
)


def run_batch(data_dir, model, *args):
    """`recipeasy-batch-import ARGS --extract` over the real database, with the fake model and the invented site."""

    def factory(conn, data_dir, settings, *, extract):
        return batch_cli.DatabaseLibrary(
            conn, data_dir, settings, extract=extract, extractor=model, fetch_page=serve_page(PAGE), sleep=[].append
        )

    out = io.StringIO()
    code = batch_cli.main([*args, '--extract', '--data-dir', str(data_dir)], out=out, library_factory=factory)
    assert code == 0, out.getvalue()
    return out.getvalue()


def test_a_folder_and_a_url_list_batched_from_the_terminal_are_reviewed_and_saved_in_the_app(data_dir, tmp_path):
    db.open_database(data_dir).close()  # the server has started there once
    cards = tmp_path / 'cards'
    cards.mkdir()
    (cards / 'honey-cake.pdf').write_bytes(tiny_pdf(1))
    urls = tmp_path / 'urls.txt'
    urls.write_text('https://biscuits.example/oat\n', encoding='utf-8')
    model = FakeExtractor()  # answers the invented honey cake card

    run_batch(data_dir, model, '--folder', str(cards))
    run_batch(data_dir, model, '--urls', str(urls))

    # Only the PDF went to the model: the page had schema.org data.
    assert [document.kind for document in model.sent] == ['pdf']
    with TestClient(create_app(data_dir=data_dir)) as client:
        listed = {item['title']: item for item in get(client, '/api/imports')}
        assert sorted(listed) == ['Invented honey cake', 'Invented oat biscuits']
        biscuits_job = get(client, f'/api/imports/{listed["Invented oat biscuits"]["id"]}')
        assert [(line['quantity_text'], line['quantity']) for line in biscuits_job['draft']['lines']] == [
            ('150 g', 150),
            ('1', 1),
        ]
        # The cook saves the biscuits with a quarter more flour: 150 → 190 g.
        biscuits = post(
            client,
            f'/api/imports/{biscuits_job["id"]}/save',
            {
                'title': 'Invented oat biscuits',
                'source': biscuits_job['draft']['source'],
                'lines': [
                    {'quantity_text': '190 g', 'unit': 'g', 'ingredient_id': FLOUR},
                    {'quantity_text': '1', 'quantity': 1, 'unit': None, 'ingredient_id': EGG},
                ],
                'steps': [{'text': 'Mix.'}, {'text': 'Bake for 12 minutes.'}],
            },
        )
        # Doubled: 380 g flour, 2 eggs.
        view = get(client, f'/api/recipes/{biscuits["id"]}/view', units='as_entered', factor=2)
        assert [line['text'] for line in view['lines']] == ['380 g', '2']
        assert view['source'] == 'https://biscuits.example/oat'
        # The honey cake waits in review; the biscuits left the list.
        assert [item['title'] for item in get(client, '/api/imports')] == ['Invented honey cake']
        # Deleting the recipe removes its import and the page kept as its original.
        assert client.delete(f'/api/recipes/{biscuits["id"]}').status_code == 204
        assert client.get(f'/api/imports/{biscuits_job["id"]}').status_code == 404

    # A later run imports nothing twice: both items are already the app's.
    model.sent.clear()
    out = run_batch(data_dir, model, '--folder', str(cards))
    assert model.sent == []
    assert 'Skipped, already imported: 1' in out
