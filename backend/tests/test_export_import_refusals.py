"""Import refusals (#49): an export that is invalid, unsafe or aimed at a library with recipes changes nothing.

Each refused file is a real export of the invented library (`export_library`), changed in one way. Every test
checks the target's database and photo folder are exactly as before. The zip is untrusted (CLAUDE.md rule 8).
"""

import copy
import hashlib
import io
import json
import sqlite3
import uuid
import zipfile

import pytest
from export_library import BUTTER, build_library, png
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.domain import export_format
from recipeasy.main import create_app
from recipeasy.services import library_import


@pytest.fixture(scope='module')
def export(tmp_path_factory) -> bytes:
    with TestClient(create_app(data_dir=tmp_path_factory.mktemp('source'))) as client:
        build_library(client)
        response = client.get('/api/export')
        assert response.status_code == 200, response.text
        return response.content


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / 'target'


@pytest.fixture
def client(data_dir):
    with TestClient(create_app(data_dir=data_dir)) as test_client:
        yield test_client


def entries(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


def document(data: bytes) -> dict:
    return json.loads(entries(data)['recipeasy.json'])


def rezip(files: dict[str, bytes], *, compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', compression) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def with_document(data: bytes, change) -> bytes:
    """The export with its recipeasy.json changed by `change(doc)` (which may also return extra entries)."""
    files = entries(data)
    doc = json.loads(files['recipeasy.json'])
    extra = change(doc) or {}
    files['recipeasy.json'] = json.dumps(doc).encode()
    return rezip(files | extra)


def post(client, data: bytes):
    return client.post('/api/export/import', files={'file': ('export.zip', data, 'application/zip')})


def state(data_dir) -> tuple:
    """Everything an import could change: every table the cook's data lives in, and the photo folder."""
    conn = sqlite3.connect(data_dir / db.DATABASE_FILENAME)
    try:
        tables = (
            'recipe', 'ingredient_line', 'step', 'step_photo', 'tag', 'variant', 'ingredient', 'ingredient_alias',
            'ingredient_flag', 'ingredient_item_weight', 'ingredient_category', 'setting', 'resolved_recipe',
        )  # fmt: skip
        rows = tuple(sorted(map(tuple, conn.execute(f'SELECT * FROM {table}'))) for table in tables)
    finally:
        conn.close()
    folder = data_dir / 'photos'
    return rows, sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def refused(client, data_dir, data: bytes, status: int = 422) -> str:
    """Post `data`, check it is refused with `status` and nothing changed; return the message."""
    before = state(data_dir)
    response = post(client, data)
    assert response.status_code == status, response.text
    assert state(data_dir) == before
    detail = response.json()['detail']
    return detail if isinstance(detail, str) else detail[0]['msg']


# ---- the target ----


def test_a_library_with_a_recipe_is_refused(client, data_dir, export):
    assert client.post('/api/recipes', json={'title': 'Invented toast'}).status_code == 201
    message = refused(client, data_dir, export, 409)
    assert message.startswith('the library already holds 1 recipe(s)')


def test_a_library_with_only_a_tag_is_refused(client, data_dir, export):
    assert client.post('/api/tags', json={'name': 'Brunch', 'kind': 'occasion'}).status_code == 200
    assert 'tag(s)' in refused(client, data_dir, export, 409)


def test_a_library_with_an_import_job_is_refused(client, data_dir, export):
    assert client.post('/api/imports/text', json={'text': 'Invented soup'}).status_code == 201
    assert 'import job(s)' in refused(client, data_dir, export, 409)


# ---- the format ----


def test_a_newer_format_version_is_refused(client, data_dir, export):
    message = refused(client, data_dir, with_document(export, lambda doc: doc.update(format_version=2)))
    assert message == (
        'format_version: export format version 2 is newer than this Recipeasy reads (1); upgrade Recipeasy to import it'
    )


def test_something_other_than_an_export_is_refused(client, data_dir, export):
    assert 'not a zip archive' in refused(client, data_dir, b'%PDF-1.7 invented')
    assert 'has no recipeasy.json' in refused(client, data_dir, rezip({'notes.txt': b'hello'}))
    not_ours = rezip({'recipeasy.json': json.dumps({'format': 'something-else'}).encode()})
    assert refused(client, data_dir, not_ours) == "format: is not 'recipeasy-export', so this is not a Recipeasy export"
    assert 'not valid JSON' in refused(client, data_dir, rezip({'recipeasy.json': b'{"format": '}))


def test_an_unknown_field_is_refused_not_dropped(client, data_dir, export):
    def add_field(doc):
        doc['recipes'][0]['plural'] = 'cakes'

    assert refused(client, data_dir, with_document(export, add_field)) == (
        'recipes.0.plural: Extra inputs are not permitted'
    )


def test_nan_is_refused(client, data_dir, export):
    files = entries(export)
    files['recipeasy.json'] = files['recipeasy.json'].replace(
        b'"measured_weight_g": null', b'"measured_weight_g": NaN', 1
    )
    assert 'NaN is not a JSON number' in refused(client, data_dir, rezip(files))


def test_a_lone_surrogate_is_refused(client, data_dir, export):
    def surrogate(doc):
        doc['recipes'][0]['notes'] = '\ud800'

    files = entries(with_document(export, surrogate))
    assert b'\\ud800' in files['recipeasy.json']
    assert refused(client, data_dir, rezip(files)) == 'recipes.0.notes: holds a lone surrogate, which is not text'


# ---- references and names ----


def test_a_line_naming_a_missing_ingredient_is_refused_at_its_path(client, data_dir, export):
    doc = document(export)
    r, n = next(
        (r, n)
        for r, recipe in enumerate(doc['recipes'])
        for n, line in enumerate(recipe['lines'])
        if line['ingredient_id'] == BUTTER
    )
    missing = str(uuid.uuid4())

    def change(doc):
        doc['recipes'][r]['lines'][n]['ingredient_id'] = missing

    assert refused(client, data_dir, with_document(export, change)) == (
        f'recipes.{r}.lines.{n}.ingredient_id: names no ingredient in the export'
    )


def test_two_ingredients_sharing_a_name_key_are_refused(client, data_dir, export):
    def clash(doc):
        names = [i['name'] for i in doc['ingredients']]
        doc['ingredients'][1]['name'] = f'  {names[0].upper()} '

    message = refused(client, data_dir, with_document(export, clash))
    assert message.startswith('ingredients.1.name: ingredient name or alias ')
    assert message.endswith('has the same name key as the one at ingredients.0.name')


def test_a_recipe_that_contains_itself_is_refused(client, data_dir, export):
    def loop(doc):
        recipes = {r['title']: r for r in doc['recipes']}
        pound, layer = recipes['Pound cake'], recipes['Layer cake']
        line = copy.deepcopy(layer['lines'][0]) | {'id': str(uuid.uuid4()), 'position': len(pound['lines'])}
        pound['lines'].append(line | {'sub_recipe_id': layer['id']})

    assert 'contains itself' in refused(client, data_dir, with_document(export, loop))


def test_a_recipe_breaking_a_save_rule_is_refused_at_its_path(client, data_dir, export):
    def stale_text(doc):
        recipes = {r['title']: (i, r) for i, r in enumerate(doc['recipes'])}
        index, pound = recipes['Pound cake']
        pound['lines'][0]['quantity'] = 3.0  # its typed text still says 1

    message = refused(client, data_dir, with_document(export, stale_text))
    assert message.startswith(
        f'recipes.{[r["title"] for r in document(export)["recipes"]].index("Pound cake")}.lines.0.'
    )


# ---- photos ----


def photo_name(export: bytes) -> str:
    return next(name for name in document(export)['files'] if name.endswith('.png'))


def test_a_listed_entry_outside_photos_is_refused(client, data_dir, export):
    def escape(doc):
        name = photo_name(export)
        doc['files']['../x.png'] = doc['files'].pop(name)
        for recipe in doc['recipes']:
            if recipe['photo'] == name:
                recipe['photo'] = '../x.png'
            for step in recipe['steps']:
                for photo in step['photos']:
                    if photo['path'] == name:
                        photo['path'] = '../x.png'
        return {'../x.png': entries(export)[name]}

    message = refused(client, data_dir, with_document(export, escape))
    assert message.startswith('files.../x.png: is not a photo name Recipeasy writes')
    assert not (data_dir.parent / 'x.png').exists()


def test_a_photo_whose_bytes_are_a_pdf_is_refused(client, data_dir, export):
    name = photo_name(export)
    pdf = b'%PDF-1.7\n% invented\n'

    def swap(doc):
        doc['files'][name] = {'sha256': hashlib.sha256(pdf).hexdigest(), 'size': len(pdf)}
        return {name: pdf}

    assert refused(client, data_dir, with_document(export, swap)) == (
        f'files.{name}: the file is not a JPEG, PNG or WebP image'
    )


def test_a_photo_whose_sha256_does_not_match_is_refused(client, data_dir, export):
    name = photo_name(export)
    other = png('green')

    def swap(doc):
        doc['files'][name]['size'] = len(other)
        return {name: other}

    assert refused(client, data_dir, with_document(export, swap)) == (
        f"files.{name}: the entry's sha256 does not match the one declared"
    )


def test_an_entry_inflating_past_its_declared_size_stops_at_the_cap(client, data_dir, export):
    name = photo_name(export)
    bomb = b'\0' * 1_000_000  # deflates about 1000:1

    def swap(doc):
        doc['files'][name]['size'] = 10_000
        return {name: bomb}

    data = with_document(export, swap)
    assert len(data) < 100_000
    assert refused(client, data_dir, data) == f'files.{name}: the entry holds more bytes than declared'


def test_an_oversized_recipeasy_json_is_refused_with_413(client, data_dir, export, monkeypatch):
    monkeypatch.setattr(export_format, 'MAX_JSON_BYTES', 1000)
    assert 'larger than 1,000 bytes' in refused(client, data_dir, export, 413)


def test_a_zip_listing_too_many_entries_is_refused_before_reading_them(client, data_dir, export, monkeypatch):
    monkeypatch.setattr(library_import, 'MAX_ENTRIES', 3)
    assert 'more than 3 entries' in refused(client, data_dir, export, 413)


def test_an_unused_file_is_refused(client, data_dir, export):
    extra = 'photos/' + 'a' * 32 + '.png'

    def add(doc):
        doc['files'][extra] = {'sha256': '0' * 64, 'size': 1}
        return {extra: b'x'}

    assert refused(client, data_dir, with_document(export, add)) == f'files.{extra}: no recipe or step uses this file'


def test_photos_written_before_a_late_refusal_are_deleted(client, data_dir, export, monkeypatch):
    # Every check passes; the write itself fails, after the photos are on disk.
    def fail(*_):
        raise sqlite3.IntegrityError('invented failure')

    monkeypatch.setattr(library_import.recipes, 'restore_line_variants', fail)
    before = state(data_dir)
    with pytest.raises(sqlite3.IntegrityError):
        post(client, export)
    assert state(data_dir) == before
