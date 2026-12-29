"""The curated catalogue's migration and the import's catch-up (#233): what they add, and that they agree.

A pre-curated database is one migrated up to the migration before the curated one, changed the way the cook would
have changed it then (through the repository). Expected values come from the curated module, which is the reviewed
data, and from the rules stated in the plan on #233, not from the migration's output.
"""

import io
import json
import shutil
import uuid
import zipfile
from dataclasses import replace

from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.curated_catalogue import CATEGORIES, INGREDIENTS, SEEDED_EARLIER
from recipeasy.domain.catalogue import Ingredient, IngredientCategory
from recipeasy.main import create_app
from recipeasy.repositories import catalogue as repo
from recipeasy.services import curated_seed

DARK_CHOCOLATE = '8cc60d06-7b86-49c3-a76c-fb9ab1f95107'
SALT = 'be21422c-776d-4669-9c6b-7eebef36f62b'
MINT_EXTRACT = '75faf705-8690-4b0a-80db-f9e63ece518f'
SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'
ANIMAL = ('meat', 'fish', 'shellfish', 'slaughter_byproduct', 'dairy', 'egg')
BY_NAME = {entry.name: entry for entry in INGREDIENTS}


def pre_curated(path):
    """A database at the version before the curated migration, and the directory of its migrations."""
    shipped = path / 'migrations-before-curated'
    shipped.mkdir(parents=True)
    for found in db.MIGRATIONS_DIR.glob('*.sql'):
        if int(found.name[:4]) < curated_seed.MIGRATION:
            shutil.copy(found, shipped / found.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    db.migrate(conn, shipped)
    return conn


def the_cooks_changes(conn):
    """What a cook might have done before the curated catalogue: each one a case the rules name."""
    edit = lambda ingredient_id, **changes: repo.update_ingredient(  # noqa: E731
        conn, replace(repo.get_ingredient(conn, ingredient_id), **changes)
    )
    edit(DARK_CHOCOLATE, flags={'dairy': True})  # their brand: kept
    edit(SALT, name='Smoked salt')  # renamed: gets nothing
    edit(SUGAR, flags={'animal_derived': True})  # bone char, as they know it: no animal flag filled no
    repo.delete_ingredient(conn, MINT_EXTRACT)  # deleted: never added back
    repo.create_ingredient(conn, Ingredient(str(uuid.uuid4()), 'Tahini', flags={'sesame': True}))  # a collision
    repo.create_ingredient(conn, Ingredient(str(uuid.uuid4()), 'My lemons', aliases=('לימון',)))  # an alias one
    repo.create_category(conn, IngredientCategory(str(uuid.uuid4()), 'Vegetables', None))  # reused by name


def snapshot(conn) -> dict:
    """The catalogue's rows, without timestamps, as sorted tuples."""
    rows = {
        'categories': conn.execute('SELECT id, name, name_key, parent_id FROM ingredient_category').fetchall(),
        'ingredients': conn.execute(
            'SELECT id, name, name_key, category_id, density_g_per_ml, default_item_size, leavening, '
            'measured_as, plural_name FROM ingredient'
        ).fetchall(),
        'aliases': conn.execute('SELECT alias_key, alias, ingredient_id FROM ingredient_alias').fetchall(),
        'flags': conn.execute('SELECT ingredient_id, flag, value FROM ingredient_flag').fetchall(),
    }
    return {key: sorted(tuple(row) for row in found) for key, found in rows.items()}


# ---- a fresh install ----


def test_a_fresh_install_has_every_curated_ingredient_as_listed(conn):
    category_ids = {key: category.id for key, category in CATEGORIES.items()}
    for entry in INGREDIENTS:
        stored = repo.get_ingredient(conn, entry.id)
        assert stored.name == entry.name
        assert stored.category_id == category_ids.get(entry.category)
        assert set(stored.aliases) == set(entry.aliases), entry.name
        assert dict(stored.flags) == dict(entry.flags), entry.name
    assert conn.execute('SELECT count(*) FROM ingredient').fetchone()[0] == len(INGREDIENTS)
    for category in CATEGORIES.values():
        assert repo.get_category(conn, category.id).name == category.name
    # New ingredients are weighed, with no density or weights: out of scope (#233).
    tahini = repo.get_ingredient(conn, BY_NAME['Tahini'].id)
    assert (tahini.density_g_per_ml, tahini.item_weights, tahini.measured_as.value) == (None, {}, 'weigh')


# ---- upgrading a cook's database ----


def test_the_migration_keeps_the_cooks_values_and_skips_collisions(tmp_path):
    conn = pre_curated(tmp_path)
    the_cooks_changes(conn)
    theirs = {row['name']: row['id'] for row in conn.execute('SELECT id, name FROM ingredient')}
    assert db.migrate(conn) == list(range(curated_seed.MIGRATION, 1 + db.load_migrations()[-1].version))

    chocolate = dict(repo.get_ingredient(conn, DARK_CHOCOLATE).flags)
    assert chocolate['dairy'] is True and chocolate['animal_derived'] is True  # the cook's, and its save rule
    assert chocolate['soy'] is False  # unknown before: filled
    assert dict(repo.get_ingredient(conn, SALT).flags) == {}  # renamed: nothing
    # The cook's animal_derived = yes on sugar stands against the catalogue's no: no animal flag is filled no
    # (a recipe would then read vegetarian), every other one is.
    sugar = dict(repo.get_ingredient(conn, SUGAR).flags)
    assert sugar == {key: value for key, value in BY_NAME['Granulated sugar'].flags.items() if key not in ANIMAL} | {
        'animal_derived': True
    }
    assert conn.execute('SELECT 1 FROM ingredient WHERE id = ?', (MINT_EXTRACT,)).fetchone() is None
    # The cook's Tahini is untouched, and the curated one is not added.
    assert dict(repo.get_ingredient(conn, theirs['Tahini']).flags) == {'sesame': True}
    assert conn.execute('SELECT 1 FROM ingredient WHERE id = ?', (BY_NAME['Tahini'].id,)).fetchone() is None
    # Lemon's alias לימון is the cook's: Lemon is skipped whole; Lime goes in.
    assert repo.find_ingredient(conn, 'לימון').id == theirs['My lemons']
    assert conn.execute('SELECT 1 FROM ingredient WHERE id = ?', (BY_NAME['Lemon'].id,)).fetchone() is None
    assert repo.find_ingredient(conn, 'Lime').id == BY_NAME['Lime'].id
    # The cook's Vegetables is used; the curated one is not added beside it.
    carrot = repo.find_ingredient(conn, 'Carrot')
    assert repo.get_category(conn, carrot.category_id).name == 'Vegetables'
    assert carrot.category_id != CATEGORIES['vegetables'].id
    # Derived tags are rebuilt on the next start-up.
    assert conn.execute('SELECT build_version FROM resolved_meta').fetchone()[0] == 0
    conn.close()


def test_the_import_catch_up_does_exactly_what_the_migration_does(tmp_path):
    conn = pre_curated(tmp_path / 'a')
    the_cooks_changes(conn)
    conn.close()
    # The same starting state, byte for byte.
    (tmp_path / 'b').mkdir()
    shutil.copy(tmp_path / 'a' / db.DATABASE_FILENAME, tmp_path / 'b' / db.DATABASE_FILENAME)
    migrated = db.connect(tmp_path / 'a' / db.DATABASE_FILENAME)
    caught_up = db.connect(tmp_path / 'b' / db.DATABASE_FILENAME)
    assert snapshot(migrated) == snapshot(caught_up)

    db.migrate(migrated)
    curated_seed.seed_curated(caught_up)
    # The migrations after 0026 run too; 0036 then marks some nos 'depends' (#234), which its own test compares with
    # its catch-up step (tests/test_flag_depends_migration.py). Read as 0026 left them, they agree.
    as_0026_left_them = snapshot(migrated)
    as_0026_left_them['flags'] = sorted((i, f, 'no' if v == 'depends' else v) for i, f, v in as_0026_left_them['flags'])
    assert as_0026_left_them == snapshot(caught_up)
    migrated.close()
    caught_up.close()


# ---- an export from before the curated catalogue ----


def test_an_older_export_imports_with_the_curated_catalogue_and_its_own_values_kept(tmp_path):
    before = pre_curated(tmp_path / 'before')
    earlier = {
        row['id']: (
            {
                f['flag']: f['value'] == 'yes'
                for f in before.execute('SELECT flag, value FROM ingredient_flag WHERE ingredient_id = ?', (row['id'],))
            },
            [
                a['alias']
                for a in before.execute('SELECT alias FROM ingredient_alias WHERE ingredient_id = ?', (row['id'],))
            ],
        )
        for row in before.execute('SELECT id FROM ingredient')
    }
    before.close()
    with TestClient(create_app(data_dir=tmp_path / 'source')) as source:
        data = source.get('/api/export').content
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {info.filename: archive.read(info) for info in archive.infolist()}
    doc = json.loads(files['recipeasy.json'])
    # What the version before exported: the earlier seed only, with its flags and aliases, and the cook's own.
    doc['schema_version'] = curated_seed.MIGRATION - 1
    new_categories = {c.id for c in CATEGORIES.values() if c.new}
    doc['categories'] = [c for c in doc['categories'] if c['id'] not in new_categories]
    doc['ingredients'] = [i for i in doc['ingredients'] if i['id'] in SEEDED_EARLIER]
    for ingredient in doc['ingredients']:
        flags, ingredient['aliases'] = earlier[ingredient['id']]
        ingredient['flags'] = {key: 'yes' if value else 'no' for key, value in flags.items()}
    chocolate = next(i for i in doc['ingredients'] if i['id'] == DARK_CHOCOLATE)
    chocolate['flags'] = {'dairy': 'yes', 'animal_derived': 'yes'}  # the cook's brand
    own = json.loads(json.dumps(chocolate)) | {'id': str(uuid.uuid4()), 'name': 'Tahini', 'aliases': []}
    own['flags'] = {'sesame': 'yes'}
    doc['ingredients'].append(own)
    files['recipeasy.json'] = json.dumps(doc).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, body in files.items():
            archive.writestr(name, body)

    with TestClient(create_app(data_dir=tmp_path / 'target')) as target:
        response = target.post('/api/export/import', files={'file': ('e.zip', buffer.getvalue(), 'application/zip')})
        assert response.status_code == 201, response.text
        tahini = target.get('/api/ingredients/lookup', params={'name': 'Tahini'}).json()
        assert (tahini['id'], tahini['flags']) == (own['id'], {'sesame': True})  # the cook's, never merged
        dark = target.get(f'/api/ingredients/{DARK_CHOCOLATE}').json()
        assert dark['flags']['dairy'] is True and dark['flags']['soy'] is False
        halva = target.get('/api/ingredients/lookup', params={'name': 'Halva'}).json()
        assert halva['id'] == BY_NAME['Halva'].id
        assert halva['flags'] == dict(BY_NAME['Halva'].flags)
        butter = target.get('/api/ingredients/lookup', params={'name': 'Butter'}).json()
        assert butter['flags'] == dict(BY_NAME['Butter'].flags)
        assert 'שמנת חמוצה' in target.get('/api/ingredients/lookup', params={'name': 'Sour cream'}).json()['aliases']


def test_a_current_export_gets_no_curated_catch_up(tmp_path, monkeypatch):
    from recipeasy.services import library_import

    ran = []
    steps = [
        (version, (lambda conn: ran.append(conn)) if version == curated_seed.MIGRATION else step)
        for version, step in library_import.SEED_CATCH_UP
    ]
    monkeypatch.setattr(library_import, 'SEED_CATCH_UP', steps)
    with TestClient(create_app(data_dir=tmp_path / 'source')) as source:
        data = source.get('/api/export').content
    with TestClient(create_app(data_dir=tmp_path / 'target')) as target:
        assert target.post('/api/export/import', files={'file': ('e.zip', data, 'application/zip')}).status_code == 201
    assert ran == []
