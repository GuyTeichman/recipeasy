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
    # Three recipes and a variant, six photos: the drizzle's, the loaf's and its two step photos, the tart's, and the
    # Almond variant's.
    drizzle = post(client, '/api/recipes', {'title': 'Invented lemon drizzle'})
    loaf = post(
        client,
        '/api/recipes',
        {'title': 'Invented rye loaf', 'steps': [{'text': 'Shape the loaf.'}, {'text': 'Score and bake.'}]},
    )
    tart = post(client, '/api/recipes', {'title': 'Invented plum tart'})
    almond = post(client, f'/api/recipes/{tart["id"]}/variants', {'name': 'Almond', 'operations': []})
    upload(client, f'/api/recipes/{drizzle["id"]}/photo', 'yellow')
    upload(client, f'/api/recipes/{loaf["id"]}/photo', 'tan')
    step_photos = [f'/api/recipes/{loaf["id"]}/steps/{step["id"]}/photos' for step in loaf['steps']]
    shaped = upload(client, step_photos[0], 'brown', method='post', status=201)['steps'][0]['photos'][0]
    scored = upload(client, step_photos[1], 'black', method='post', status=201)['steps'][1]['photos'][0]
    upload(client, f'/api/recipes/{tart["id"]}/photo', 'purple')
    variant_photo = f'/api/recipes/{tart["id"]}/variants/{almond["id"]}/photo'
    upload(client, variant_photo, 'white')
    assert get(client, '/api/export/check') == {'missing': []}
    assert client.get('/api/export').status_code == 200  # all six files there: the export works

    # All six files are lost from disk.
    for path in (
        stored(data_dir, 'SELECT photo FROM recipe WHERE id = ?', drizzle['id']),
        stored(data_dir, 'SELECT photo FROM recipe WHERE id = ?', loaf['id']),
        stored(data_dir, 'SELECT path FROM step_photo WHERE id = ?', shaped['id']),
        stored(data_dir, 'SELECT path FROM step_photo WHERE id = ?', scored['id']),
        stored(data_dir, 'SELECT photo FROM recipe WHERE id = ?', tart['id']),
        stored(data_dir, 'SELECT photo FROM variant WHERE id = ?', almond['id']),
    ):
        (data_dir / path).unlink()

    # One line for each recipe and variant, by title, with every one of its photos: none left out as "and N more".
    assert get(client, '/api/export/check') == {
        'missing': [
            {
                'recipe_id': drizzle['id'],
                'variant_id': None,
                'photo': True,
                'step_photos': 0,
                'text': '"Invented lemon drizzle": the photo',
            },
            {
                'recipe_id': tart['id'],
                'variant_id': None,
                'photo': True,
                'step_photos': 0,
                'text': '"Invented plum tart": the photo',
            },
            {
                'recipe_id': tart['id'],
                'variant_id': almond['id'],
                'photo': True,
                'step_photos': 0,
                'text': '"Invented plum tart", variant "Almond": the photo',
            },
            {
                'recipe_id': loaf['id'],
                'variant_id': None,
                'photo': True,
                'step_photos': 2,
                'text': '"Invented rye loaf": the photo and 2 step photos',
            },
        ]
    }
    refused = client.get('/api/export')
    assert refused.status_code == 500
    assert refused.json() == {
        'detail': '6 photos are missing from the data folder, and an export without them could not be imported:\n'
        '- "Invented lemon drizzle": the photo\n'
        '- "Invented plum tart": the photo\n'
        '- "Invented plum tart", variant "Almond": the photo\n'
        '- "Invented rye loaf": the photo and 2 step photos\n'
        'Copy them back from a backup, upload each photo again or remove it, then export again.'
    }
    assert list((data_dir / 'exports').iterdir()) == []  # no partial export left behind

    # The cook fixes some: a new drizzle photo, the tart photo removed, a new variant photo, one step photo removed.
    upload(client, f'/api/recipes/{drizzle["id"]}/photo', 'orange')
    assert client.delete(f'/api/recipes/{tart["id"]}/photo').status_code == 204
    upload(client, variant_photo, 'pink')
    assert client.delete(f'{step_photos[0]}/{shaped["id"]}').status_code == 204
    # The loaf's photo and one step photo are still gone, so the export is still refused, naming just those.
    assert get(client, '/api/export/check') == {
        'missing': [
            {
                'recipe_id': loaf['id'],
                'variant_id': None,
                'photo': True,
                'step_photos': 1,
                'text': '"Invented rye loaf": the photo and a step photo',
            },
        ]
    }
    assert client.get('/api/export').json() == {
        'detail': '2 photos are missing from the data folder, and an export without them could not be imported:\n'
        '- "Invented rye loaf": the photo and a step photo\n'
        'Copy them back from a backup, upload each photo again or remove it, then export again.'
    }

    # Then the rest: the loaf's photo uploaded again, the other step photo removed.
    upload(client, f'/api/recipes/{loaf["id"]}/photo', 'beige')
    assert client.delete(f'{step_photos[1]}/{scored["id"]}').status_code == 204
    assert get(client, '/api/export/check') == {'missing': []}
    exported = client.get('/api/export')
    assert exported.status_code == 200, exported.text
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        document = json.loads(archive.read('recipeasy.json'))
        recipes = {recipe['title']: recipe for recipe in document['recipes']}
        drizzle_path = recipes['Invented lemon drizzle']['photo']
        loaf_path = recipes['Invented rye loaf']['photo']
        variant_path = document['variants'][0]['photo']
        # The three new photos, nothing of the three removed.
        assert recipes['Invented plum tart']['photo'] is None
        assert [step['photos'] for step in recipes['Invented rye loaf']['steps']] == [[], []]
        assert sorted(document['files']) == sorted([drizzle_path, loaf_path, variant_path])
        assert archive.read(drizzle_path) == client.get(f'/api/recipes/{drizzle["id"]}/photo').content
        assert archive.read(loaf_path) == client.get(f'/api/recipes/{loaf["id"]}/photo').content
        assert archive.read(variant_path) == client.get(variant_photo).content
    # And the library reads back as fixed.
    assert get(client, f'/api/recipes/{tart["id"]}')['photo_url'] is None


def test_one_missing_photo_is_worded_as_one(client, data_dir):
    toast = post(client, '/api/recipes', {'title': 'Invented toast'})
    upload(client, f'/api/recipes/{toast["id"]}/photo', 'gold')
    (data_dir / stored(data_dir, 'SELECT photo FROM recipe WHERE id = ?', toast['id'])).unlink()
    assert client.get('/api/export').json() == {
        'detail': 'A photo is missing from the data folder, and an export without it could not be imported:\n'
        '- "Invented toast": the photo\n'
        'Copy it back from a backup, upload the photo again, or remove it, then export again.'
    }
