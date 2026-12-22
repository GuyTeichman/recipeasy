"""Create base → add a variant with a source → edit the base → read back → export → import → read back (#286).

The variant's source is its own: no base edit moves it, its base's source stays the base's, and both survive a move to
another install. Everything is invented.
"""

import io
import json
import zipfile

from fastapi.testclient import TestClient
from flows import FLOUR, edit_line, get, post, put, replace_body, texts

from recipeasy.main import create_app


def test_a_variants_source_survives_base_edits_and_a_move_to_another_install(client, tmp_path):
    base = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented flatbread',
            'source': 'https://bakes.example/flatbread',
            'lines': [{'ingredient_id': FLOUR, 'quantity_text': '200 g', 'unit': 'g'}],
        },
    )
    line = base['lines'][0]['id']
    variant = post(
        client,
        f'/api/recipes/{base["id"]}/variants',
        {
            'name': 'Invented big flatbread',
            'operations': [{'op': 'rescale_line', 'line_id': line, 'factor': 1.5}],
            'source': 'Dana Sample',
        },
    )
    path = f'/api/recipes/{base["id"]}/variants/{variant["id"]}/view'

    # The base is edited: more flour, and a source of its own that is no longer the page.
    base = put(client, f'/api/recipes/{base["id"]}', edit_line(base, line, quantity_text='300 g'))
    put(client, f'/api/recipes/{base["id"]}', replace_body(base, source='Invented Baking Book'))

    def check(on):
        view = get(on, path, units='as_entered')
        assert texts(view) == [('All-purpose flour', '450 g')]  # 300 × 1.5
        assert view['variant'] == {
            'id': variant['id'],
            'name': 'Invented big flatbread',
            'status': 'ok',
            'source': 'Dana Sample',
        }
        assert view['source'] == 'Invented Baking Book'
        assert get(on, f'/api/recipes/{base["id"]}')['source'] == 'Invented Baking Book'

    check(client)
    exported = client.get('/api/export').content
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        doc = json.loads(archive.read('recipeasy.json'))
    assert [(v['name'], v['source']) for v in doc['variants']] == [('Invented big flatbread', 'Dana Sample')]
    with TestClient(create_app(data_dir=tmp_path / 'fresh')) as other:
        response = other.post('/api/export/import', files={'file': ('export.zip', exported, 'application/zip')})
        assert response.status_code == 201, response.text
        check(other)
