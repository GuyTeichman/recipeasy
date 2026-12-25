"""Batch import from the terminal → review in the app → save (#222, inventory #7).

`recipeasy-batch-import` captures and drafts a folder while the app is not looking. Its jobs must then be the
app's own: listed for review, saved as recipes, and their originals removed with the recipe. The CLI runs against
the same data dir the app serves, the model is a `FakeExtractor` and pages come from the real fetcher over a mock
transport.
"""

import io

from fastapi.testclient import TestClient
from flows import EGG, FLOUR, form_line, get, post, review_body, serve_image, serve_page
from images import encode
from model_fakes import FakeExtractor
from PIL import Image
from test_batch_gather import tiny_pdf

from recipeasy import batch_cli, db
from recipeasy.main import create_app

# The page names its dish photo (#220), which the batch offers in review as the app's own import does (#250).
PAGE = (
    b'<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"Recipe",'
    b'"image":"https://cdn.biscuits.example/oat.jpg","name":"Invented oat biscuits",'
    b'"recipeIngredient":["150 g flour","1 egg"],'
    b'"recipeInstructions":["Mix.","Bake for 12 minutes."]}</script></head><body></body></html>'
)


def run_batch(data_dir, model, *args):
    """`recipeasy-batch-import ARGS --extract` over the real database, with the fake model and the invented site."""

    def factory(conn, data_dir, settings, *, extract, reader):
        return batch_cli.DatabaseLibrary(
            conn,
            data_dir,
            settings,
            extract=extract,
            extractor=model,
            fetch_page=serve_page(PAGE),
            fetch_image=serve_image(encode(Image.new('RGB', (80, 50), (210, 170, 110)), 'JPEG')),
            sleep=[].append,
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
        # The page's own photo is offered, never applied; the cook takes it.
        assert biscuits_job['draft']['image_url'] == 'https://cdn.biscuits.example/oat.jpg'
        assert biscuits_job['photo_url'] is None and biscuits_job['suggested_photo_note'] is None
        offered = biscuits_job['suggested_photo_url']
        assert client.get(offered).status_code == 200
        version = offered.rsplit('v=', 1)[1]
        accepted = post(client, f'/api/imports/{biscuits_job["id"]}/suggested-photo/accept', None, status=200)
        assert accepted['photo_url'] == f'/api/imports/{biscuits_job["id"]}/photo?v={version}'
        # The cook saves the biscuits with a quarter more flour: 150 → 190 g.
        flour, egg = biscuits_job['draft']['lines']
        lines = [form_line(flour, ingredient_id=FLOUR, quantity_text='190 g'), form_line(egg, ingredient_id=EGG)]
        biscuits = post(client, f'/api/imports/{biscuits_job["id"]}/save', review_body(biscuits_job['draft'], lines))
        # Doubled: 380 g flour, 2 eggs.
        view = get(client, f'/api/recipes/{biscuits["id"]}/view', units='as_entered', factor=2)
        assert [line['text'] for line in view['lines']] == ['380 g', '2']
        assert view['source'] == 'https://biscuits.example/oat'
        assert biscuits['photo_url'] == f'/api/recipes/{biscuits["id"]}/photo?v={version}'
        with Image.open(io.BytesIO(client.get(biscuits['photo_url']).content)) as saved:
            assert saved.size == (80, 50)
        # The honey cake waits in review; the biscuits left the list.
        assert [item['title'] for item in get(client, '/api/imports')] == ['Invented honey cake']
        # Deleting the recipe removes its import and the page kept as its original.
        assert client.delete(f'/api/recipes/{biscuits["id"]}').status_code == 204
        assert client.get(f'/api/imports/{biscuits_job["id"]}').status_code == 404

    # A later run of the folder imports nothing twice: the PDF is already the app's, still in review.
    model.sent.clear()
    run_batch(data_dir, model, '--folder', str(cards))
    assert model.sent == []
    with TestClient(create_app(data_dir=data_dir)) as client:
        assert [item['title'] for item in get(client, '/api/imports')] == ['Invented honey cake']
