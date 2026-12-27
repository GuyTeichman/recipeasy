"""A photo file gone from disk → export refused, naming each recipe and variant → fixed → export (#358).

The export stays all or nothing (an export without a file its JSON names could not be imported), so the refusal
must tell the cook which recipes to fix, every one of them rather than the first few, and how. The library is built
through the API; the files are deleted on disk, as a lost or hand-removed file would be.
"""

import io
import json
import sqlite3
import zipfile

from flows import get, ok, post
from images import encode
from PIL import Image

from recipeasy import db


def jpeg(color: str) -> bytes:
    return encode(Image.new('RGB', (40, 30), color), 'JPEG')


def upload(client, path: str, color: str, method: str = 'put', status: int = 200) -> dict:
    send = client.put if method == 'put' else client.post
    return ok(send(path, files={'file': (f'{color}.jpg', jpeg(color), 'image/jpeg')}), status)


def stored(data_dir, query: str, *args) -> str:
    conn = sqlite3.connect(data_dir / db.DATABASE_FILENAME)
    try:
        return conn.execute(query, args).fetchone()[0]
    finally:
        conn.close()


def test_a_missing_photo_refuses_the_export_naming_each_recipe_and_variant_until_it_is_fixed(client, data_dir):
    # Three recipes and a variant, four photos: a recipe photo, a step photo, a recipe photo and a variant photo.
    drizzle = post(client, '/api/recipes', {'title': 'Invented lemon drizzle'})
    loaf = post(client, '/api/recipes', {'title': 'Invented rye loaf', 'steps': [{'text': 'Shape the loaf.'}]})
    tart = post(client, '/api/recipes', {'title': 'Invented plum tart'})
    almond = post(client, f'/api/recipes/{tart["id"]}/variants', {'name': 'Almond', 'operations': []})
    upload(client, f'/api/recipes/{drizzle["id"]}/photo', 'yellow')
    step_photos = f'/api/recipes/{loaf["id"]}/steps/{loaf["steps"][0]["id"]}/photos'
    step_photo = upload(client, step_photos, 'brown', method='post', status=201)['steps'][0]['photos'][0]
    upload(client, f'/api/recipes/{tart["id"]}/photo', 'purple')
    variant_photo = f'/api/recipes/{tart["id"]}/variants/{almond["id"]}/photo'
    upload(client, variant_photo, 'white')
    assert client.get('/api/export').status_code == 200  # all four files there: the export works

    # All four files are lost from disk. One more than a message names by default (3), so each must still be named.
    lost = {
        stored(data_dir, 'SELECT photo FROM recipe WHERE id = ?', drizzle['id']): (
            f'the photo of recipe "Invented lemon drizzle" ({drizzle["id"]})'
        ),
        stored(data_dir, 'SELECT path FROM step_photo WHERE id = ?', step_photo['id']): (
            f'a step photo of recipe "Invented rye loaf" ({loaf["id"]})'
        ),
        stored(data_dir, 'SELECT photo FROM recipe WHERE id = ?', tart['id']): (
            f'the photo of recipe "Invented plum tart" ({tart["id"]})'
        ),
        stored(data_dir, 'SELECT photo FROM variant WHERE id = ?', almond['id']): (
            f'the photo of variant "Invented plum tart: Almond" ({almond["id"]})'
        ),
    }
    for path in lost:
        (data_dir / path).unlink()

    refused = client.get('/api/export')
    assert refused.status_code == 500
    named = '; '.join(f'{path}, {owner}' for path, owner in sorted(lost.items()))
    assert refused.json() == {
        'detail': f'4 files are missing from the data folder: {named}. An export without them could not be imported. '
        'Copy them back from a backup, upload each photo again or remove it, then export again.'
    }
    assert list((data_dir / 'exports').iterdir()) == []  # no partial export left behind

    # The cook fixes each one: a new drizzle photo, the step photo and the tart photo removed, a new variant photo.
    upload(client, f'/api/recipes/{drizzle["id"]}/photo', 'orange')
    assert client.delete(f'{step_photos}/{step_photo["id"]}').status_code == 204
    assert client.delete(f'/api/recipes/{tart["id"]}/photo').status_code == 204
    upload(client, variant_photo, 'pink')

    exported = client.get('/api/export')
    assert exported.status_code == 200, exported.text
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        document = json.loads(archive.read('recipeasy.json'))
        recipes = {recipe['title']: recipe for recipe in document['recipes']}
        drizzle_path = recipes['Invented lemon drizzle']['photo']
        variant_path = document['variants'][0]['photo']
        # The two new photos, nothing of the two removed.
        assert recipes['Invented plum tart']['photo'] is None
        assert recipes['Invented rye loaf']['steps'][0]['photos'] == []
        assert sorted(document['files']) == sorted([drizzle_path, variant_path])
        assert archive.read(drizzle_path) == client.get(f'/api/recipes/{drizzle["id"]}/photo').content
        assert archive.read(variant_path) == client.get(variant_photo).content
    # And the library reads back as fixed.
    assert get(client, f'/api/recipes/{tart["id"]}')['photo_url'] is None
