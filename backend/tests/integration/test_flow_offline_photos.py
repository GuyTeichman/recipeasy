"""Golden path (#412): the cook adds photos, a device reads the list of photos to keep offline, the cook replaces and
removes photos, and the device's next refresh learns exactly what to download and what to delete.

The device's side is what the offline photo store will do with the list: keep the listed URLs, fetch each, and on the
next refresh diff its cached URLs against the list. Every recipe is invented; images are made with Pillow.
"""

from fastapi.testclient import TestClient
from flows import get, ok, post
from images import encode
from PIL import Image


def jpeg(color: str) -> bytes:
    return encode(Image.new('RGB', (40, 30), color), 'JPEG')


def upload(client: TestClient, method: str, path: str, color: str, status: int = 200) -> dict:
    return ok(client.request(method, path, files={'file': ('p.jpg', jpeg(color), 'image/jpeg')}), status)


def test_a_device_keeps_the_listed_photos_and_follows_each_change(client):
    # The cook writes two recipes and photographs them: a dish photo each, one variant's own, one step photo.
    tart = post(client, '/api/recipes', {'title': 'Test rhubarb tart', 'steps': [{'text': 'Bake the case.'}]})
    buns = post(client, '/api/recipes', {'title': 'Test cardamom buns', 'steps': [{'text': 'Knead.'}]})
    upload(client, 'PUT', f'/api/recipes/{tart["id"]}/photo', 'pink')
    upload(client, 'POST', f'/api/recipes/{tart["id"]}/steps/{tart["steps"][0]["id"]}/photos', 'white', 201)
    variant = post(client, f'/api/recipes/{tart["id"]}/variants', {'name': 'Strawberry'})
    variant_url = upload(client, 'PUT', f'/api/recipes/{tart["id"]}/variants/{variant["id"]}/photo', 'red')['photo_url']
    buns_url = upload(client, 'PUT', f'/api/recipes/{buns["id"]}/photo', 'brown')['photo_url']

    # The device reads the list: the same URLs the recipe pages link, the buns (changed last) first.
    tart_page = get(client, f'/api/recipes/{tart["id"]}')
    tart_step_url = tart_page['steps'][0]['photos'][0]['url']
    first = client.get('/api/photos')
    listed = ok(first)
    urls = [entry['url'] for entry in listed['photos']]
    assert urls == [buns_url, tart_page['photo_url'], variant_url, tart_step_url]
    assert [entry['kind'] for entry in listed['photos']] == ['dish', 'dish', 'dish', 'step']

    # It downloads each one; the sizes it was told add up to what it actually received.
    kept = {url: client.get(url).content for url in urls}
    assert [entry['bytes'] for entry in listed['photos']] == [len(kept[url]) for url in urls]
    assert listed['total_bytes'] == sum(len(content) for content in kept.values())

    # Nothing changed: the next refresh costs an empty 304.
    etag = first.headers['etag']
    assert client.get('/api/photos', headers={'If-None-Match': etag}).status_code == 304

    # The cook replaces the tart's photo and removes the step photo.
    new_tart_url = upload(client, 'PUT', f'/api/recipes/{tart["id"]}/photo', 'purple')['photo_url']
    step_photo_id = tart_page['steps'][0]['photos'][0]['id']
    ok(client.delete(f'/api/recipes/{tart["id"]}/steps/{tart["steps"][0]["id"]}/photos/{step_photo_id}'), 204)

    # The next refresh gets a new list; diffing it against what the device keeps says exactly what to do.
    second = client.get('/api/photos', headers={'If-None-Match': etag})
    assert second.status_code == 200
    now = [entry['url'] for entry in second.json()['photos']]
    assert set(kept) - set(now) == {tart_page['photo_url'], tart_step_url}  # to delete
    assert set(now) - set(kept) == {new_tart_url}  # to download
    # The tart changed last now, so it leads; its variant's photo is untouched.
    assert now == [new_tart_url, variant_url, buns_url]
    new_size = len(client.get(new_tart_url).content)
    assert second.json()['total_bytes'] == new_size + len(kept[variant_url]) + len(kept[buns_url])
