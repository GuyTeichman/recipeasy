"""Import refusals (#49): an export that is invalid, unsafe or aimed at a library with recipes changes nothing.

Each refused file is a real export of the invented library (`export_library`), changed in one way. Every test
checks the target's database and photo folder are exactly as before. The zip is untrusted (AGENTS.md rule 8).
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
from recipeasy.starter_tags import STARTER_TAGS

STARTER = {tag.key: tag.id for tag in STARTER_TAGS}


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
    assert '1 tag(s)' in refused(client, data_dir, export, 409)


def test_a_library_with_a_starter_tag_renamed_or_relinked_is_refused(client, data_dir, export):
    # The starter tags a fresh install holds (#272) do not count while as seeded; changed, they are the cook's.
    curds = STARTER['curds']
    assert client.put(f'/api/tags/{curds}', json={'name': 'Lemon curds', 'kind': 'type'}).status_code == 200
    assert '1 tag(s)' in refused(client, data_dir, export, 409)
    body = {'name': 'Curds', 'kind': 'type', 'parents': [STARTER['glazes_syrups']]}
    assert client.put(f'/api/tags/{curds}', json=body).status_code == 200
    assert '1 tag(s)' in refused(client, data_dir, export, 409)


def test_a_fresh_install_with_its_starter_tags_as_seeded_is_not_refused(client, data_dir, export):
    response = post(client, export)
    assert response.status_code == 201, response.text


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


def pound_cake(doc) -> int:
    return next(i for i, r in enumerate(doc['recipes']) if r['title'] == 'Pound cake')


def spice(doc) -> int:
    return next(i for i, ingredient in enumerate(doc['ingredients']) if ingredient['name'] == 'Mystery spice')


@pytest.mark.parametrize(
    'where',
    [
        lambda doc: (doc['settings'], 'kitchen_region', 'settings.kitchen_region'),
        lambda doc: (doc['recipes'][pound_cake(doc)], 'region', f'recipes.{pound_cake(doc)}.region'),
        lambda doc: (
            next(w for w in doc['ingredients'][spice(doc)]['item_weights'] if w['region'] == 'eu'),
            'region',
            f'ingredients.{spice(doc)}.item_weights.',
        ),
    ],
    ids=['kitchen region', 'recipe region', 'item weight region'],
)
def test_a_region_no_version_has_known_is_refused_at_its_path(client, data_dir, export, where):
    # Every export has only ever written 'us', 'eu' or null (#67), so anything else is a damaged or foreign file:
    # refused whole, naming the field, as before the domain typed regions as that literal (#531), and never a crash.
    _, _, at = where(document(export))

    def change(doc):
        target, key, _ = where(doc)
        target[key] = 'uk'

    message = refused(client, data_dir, with_document(export, change))
    assert message.startswith(at) and "region: Input should be 'us' or 'eu'" in message


def test_nan_is_refused(client, data_dir, export):
    files = entries(export)
    files['recipeasy.json'] = files['recipeasy.json'].replace(
        b'"measured_weight_g": null', b'"measured_weight_g": NaN', 1
    )
    assert 'NaN is not a JSON number' in refused(client, data_dir, rezip(files))


@pytest.mark.parametrize('literal', [b'1e999', b'-1e999'])
@pytest.mark.parametrize(('field', 'at'), [('quantity', ('line', 'quantity')), ('note', ('note', 0, 'deep'))])
def test_a_number_too_large_for_a_float_in_a_patch_is_refused_at_its_path(client, data_dir, export, literal, field, at):
    # JSON's own number, but infinity once read. A patch that cannot be read is kept as stored, so it reached SQLite,
    # which refuses it: a 500 (#327). The second place is one no patch format has.
    def change(doc):
        op = {'op': 'add_line', 'line': {'id': str(uuid.uuid4()), 'ingredient_id': BUTTER, 'quantity': 1}}
        if field == 'quantity':
            op['line']['quantity'] = 123454321
        else:
            op['note'] = [{'deep': 123454321}]
        doc['variants'][0]['operations'] = [op]

    files = entries(with_document(export, change))
    assert files['recipeasy.json'].count(b'123454321') == 1
    files['recipeasy.json'] = files['recipeasy.json'].replace(b'123454321', literal)
    path = '.'.join(str(part) for part in ('variants', 0, 'operations', 0, *at))
    assert refused(client, data_dir, rezip(files)) == f'{path}: the number is too large; it must be finite'


@pytest.mark.parametrize(
    ('own', 'at', 'says'),
    [
        # Extra yields need a main yield: the variant clears its base's and keeps cups.
        (
            {
                'yield_quantity': None,
                'yield_unit': None,
                'yield_label': None,
                'extra_yields': [{'quantity': 6, 'unit': 'cups'}],
            },
            ('extra_yields',),
            'need a main yield',
        ),
        # No extra yield in a multiple's word.
        ({'extra_yields': [{'quantity': 2, 'unit': 'batches'}]}, ('extra_yields', 0, 'unit'), 'multiple'),
    ],
)
def test_a_variants_own_yields_breaking_the_recipes_yield_rules_are_refused_at_the_operation(
    client, data_dir, export, own, at, says
):
    # Patch format v2 (#287): the variant as resolved obeys the recipe's yield rules, as a save checks them.
    def change(doc):
        doc['variants'][0]['format_version'] = 2
        doc['variants'][0]['operations'] = [{'op': 'set_meta', **own}]

    message = refused(client, data_dir, with_document(export, change))
    path = '.'.join(str(part) for part in ('variants', 0, 'operations', 0, *at))
    assert message.startswith(f'{path}: ') and says in message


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


def test_a_zip_whose_end_record_understates_its_entries_is_still_refused(client, data_dir, export, monkeypatch):
    # ZipFile parses the central directory by its size, not by the count the end record gives.
    end = export.rindex(b'PK\x05\x06')
    lying = export[: end + 8] + (1).to_bytes(2, 'little') * 2 + export[end + 12 :]
    monkeypatch.setattr(library_import, 'MAX_ENTRIES', 3)
    assert 'more than 3 entries' in refused(client, data_dir, lying, 413)


def test_a_zip_directory_past_its_byte_limit_is_refused_before_it_is_read(client, data_dir, export, monkeypatch):
    monkeypatch.setattr(library_import, 'MAX_DIRECTORY_BYTES', 100)
    assert 'zip directory is larger than 100 bytes' in refused(client, data_dir, export, 413)


def test_a_library_with_recipes_is_refused_before_the_file_is_read(client, data_dir):
    assert client.post('/api/recipes', json={'title': 'Invented toast'}).status_code == 201
    assert refused(client, data_dir, b'not even a zip', 409).startswith('the library already holds 1 recipe(s)')


@pytest.mark.parametrize(
    ('path', 'value', 'message'),
    [
        (('servings_low',), 10_001, 'servings_low: Input should be less than or equal to 10000'),
        (('work_time_s',), 366 * 86400 + 1, 'work_time_s: Input should be less than or equal to 31622400'),
        (('steps', 0, 'duration_s'), 2**40, 'steps.0.duration_s: Input should be less than or equal to 31622400'),
        (('lines', 0, 'quantity_text'), '1' * 201, 'lines.0.quantity_text: String should have at most 200 characters'),
        (('created_at',), '\u0662\u0660\u0662\u0666-01-01T00:00:00Z', 'created_at: String should match pattern'),
    ],
)
def test_a_value_past_what_a_save_allows_is_refused(client, data_dir, export, path, value, message):
    def change(doc):
        target = next(r for r in doc['recipes'] if r['title'] == 'Pound cake')
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value

    found = refused(client, data_dir, with_document(export, change))
    assert found.startswith('recipes.') and message in found


@pytest.mark.parametrize('bad', [[], {}, 7])
def test_a_patch_id_that_is_not_a_string_is_refused_not_a_crash(client, data_dir, export, bad):
    def change(doc):
        doc['variants'][0]['operations'].append(
            {'op': 'add_line', 'after_line_id': None, 'line': {'id': str(uuid.uuid4()), 'sub_recipe_id': bad}}
        )

    assert refused(client, data_dir, with_document(export, change)) == (
        'variants.0.operations.2.line.sub_recipe_id: names no recipe in the export'
    )


def test_json_nested_deeper_than_python_recurses_is_refused(client, data_dir, export):
    def nest(doc):
        # In a patch, which the document's model holds as any JSON for the patch format to read.
        doc['variants'][0]['operations'].append(json.loads('[' * 950 + ']' * 950))

    assert refused(client, data_dir, with_document(export, nest)) == (
        'recipeasy.json nests deeper than any Recipeasy export'
    )


def test_a_photo_whose_body_does_not_decode_is_refused(client, data_dir, export):
    name = photo_name(export)
    cut = png('olive', (64, 64))[:-30]  # the signature and header intact, the image data cut short

    def swap(doc):
        doc['files'][name] = {'sha256': hashlib.sha256(cut).hexdigest(), 'size': len(cut)}
        return {name: cut}

    assert refused(client, data_dir, with_document(export, swap)) == (
        f'files.{name}: the file is not a readable JPEG, PNG or WebP image'
    )


def test_an_unused_file_is_refused(client, data_dir, export):
    extra = 'photos/' + 'a' * 32 + '.png'

    def add(doc):
        doc['files'][extra] = {'sha256': '0' * 64, 'size': 1}
        return {extra: b'x'}

    message = refused(client, data_dir, with_document(export, add))
    assert message == f'files.{extra}: no recipe, variant or step uses this file'


def test_photos_written_before_a_late_refusal_are_deleted(client, data_dir, export, monkeypatch):
    # Every check passes; the write itself fails, after the photos are on disk.
    def fail(*_):
        raise sqlite3.IntegrityError('invented failure')

    monkeypatch.setattr(library_import.recipes, 'restore_line_variants', fail)
    before = state(data_dir)
    with pytest.raises(sqlite3.IntegrityError):
        post(client, export)
    assert state(data_dir) == before


# ---- plural names (#124) ----


def test_a_plural_that_is_another_ingredients_name_is_refused(client, data_dir, export):
    def clash(doc):
        doc['ingredients'][1]['plural_name'] = doc['ingredients'][0]['name'].lower()

    message = refused(client, data_dir, with_document(export, clash))
    assert message.startswith('ingredients.1.plural_name: ')
    assert message.endswith('is the name or an alias of the ingredient at ingredients.0')


def test_a_plural_that_is_another_ingredients_alias_is_refused(client, data_dir, export):
    def clash(doc):
        owner = next(i for i, ingredient in enumerate(doc['ingredients']) if ingredient['aliases'])
        other = 0 if owner else 1
        doc['ingredients'][other]['plural_name'] = doc['ingredients'][owner]['aliases'][0]

    message = refused(client, data_dir, with_document(export, clash))
    assert '.plural_name: ' in message
    assert 'is the name or an alias of the ingredient at ingredients.' in message


def test_a_blank_or_overlong_plural_is_refused(client, data_dir, export):
    for plural in ('  ', 'x' * 201):

        def set_plural(doc, plural=plural):
            doc['ingredients'][0]['plural_name'] = plural

        message = refused(client, data_dir, with_document(export, set_plural))
        assert message.startswith('ingredients.0.plural_name')


def test_a_plural_may_be_its_own_name_or_alias(client, data_dir, export):
    # As in the catalogue: only another ingredient's name or alias is taken ("sheep" and "sheep").
    def own(doc):
        doc['ingredients'][0]['plural_name'] = doc['ingredients'][0]['name']

    response = post(client, with_document(export, own))
    assert response.status_code == 201, response.text


def test_a_revision_past_2_to_the_53_is_refused():
    # Past 2**53 a revision could no longer be counted exactly (by SQLite's REAL past 2**63, or a client's number).
    from recipeasy.domain.export_format import RecipeDoc

    fields = {'id': '3f2b8c1e-7d4a-4e9b-a6c2-5b1d0e8f9a47', 'title': 'Scone'}
    stamps = {'created_at': '2026-01-01T00:00:00.000Z', 'updated_at': '2026-01-01T00:00:00.000Z'}
    assert RecipeDoc(**fields, **stamps, revision=2**53).revision == 2**53
    with pytest.raises(ValueError):
        RecipeDoc(**fields, **stamps, revision=2**53 + 1)


# ---- an older export reads as it always did (the unit check on amount text is for new saves only) ----


def test_a_patch_line_without_a_quantity_imports_as_it_always_did(client, data_dir, export):
    # A hand-made or older export's variant adds "1/2 cup" of butter in g with no quantity. A new save refuses
    # that text (cup is not g); an export still imports, its quantity read from the text as it always was: 0.5.
    line = {'id': str(uuid.uuid4()), 'ingredient_id': BUTTER, 'quantity_text': '1/2 cup', 'unit': 'g'}

    def add_line(doc):
        hazelnut = next(v for v in doc['variants'] if v['name'] == 'Hazelnut')
        hazelnut['operations'].append({'op': 'add_line', 'after_line_id': None, 'line': line})

    response = post(client, with_document(export, add_line))
    assert response.status_code == 201, response.text
    conn = sqlite3.connect(data_dir / db.DATABASE_FILENAME)
    try:
        [operations] = conn.execute("SELECT operations FROM variant WHERE name = 'Hazelnut'").fetchone()
    finally:
        conn.close()
    assert [op['line'] for op in json.loads(operations) if op['op'] == 'add_line'] == [line | {'quantity': 0.5}]


# ---- names the unit table learned since (#296): data valid when it was exported still imports ----


def test_yields_and_brackets_in_units_learned_since_still_import(client, export):
    # Before #296, "pièces", "cs", "c. à soupe" and "gr" were free text: measures of their own beside "piece", "cups",
    # "ml" and "g", and no bracket to compare with the line. An export saved then imports, unchanged.
    layer = {}
    pairs = [('piece', 'pièces'), ('cups', 'cs'), ('ml', 'c. à soupe'), ('g', 'gr')]
    extras = [{'quantity': 2, 'unit': unit, 'note': None, 'tin': None} for _, unit in pairs]

    def older(doc):
        recipe = next(r for r in doc['recipes'] if r['lines'] and r['lines'][0]['ingredient_id'])
        recipe.update(
            yield_quantity=12, yield_unit='piece', yield_label=None, extra_yields=extras, measured_weight_g=900
        )
        recipe['extra_yields'] = [*extras, {'quantity': 3, 'unit': 'cups', 'note': None, 'tin': None}]
        recipe['lines'][0].update(quantity=1, quantity_text='1 (2 pièces)', unit=None)
        layer.update(recipe)

    response = post(client, with_document(export, older))
    assert response.status_code == 201, response.text
    got = client.get(f'/api/recipes/{layer["id"]}').json()
    assert (got['yield_quantity'], got['yield_unit'], got['measured_weight_g']) == (12, 'piece', 900)
    assert [(e['quantity'], e['unit']) for e in got['extra_yields']] == [
        (2, 'pièces'),
        (2, 'cs'),
        (2, 'c. à soupe'),
        (2, 'gr'),
        (3, 'cups'),
    ]
    assert (got['lines'][0]['quantity_text'], got['lines'][0]['quantity']) == ('1 (2 pièces)', 1)
    # It opens and scales: 24 pieces are twice 12.
    view = client.get(f'/api/recipes/{layer["id"]}/view', params={'yield_quantity': 24})
    assert view.status_code == 200, view.text


def test_a_patch_line_with_a_bracket_in_a_unit_learned_since_still_imports(client, export):
    line = {'id': str(uuid.uuid4()), 'ingredient_id': BUTTER, 'quantity_text': '1 (2 pièces)', 'quantity': 1}

    def add_line(doc):
        hazelnut = next(v for v in doc['variants'] if v['name'] == 'Hazelnut')
        hazelnut['operations'].append({'op': 'add_line', 'after_line_id': None, 'line': line})

    response = post(client, with_document(export, add_line))
    assert response.status_code == 201, response.text
