"""Migration 0019 (#181): Hebrew names for common baking ingredients, potato starch and date syrup.

Version 18's data is written in plain SQL, as version 18 stored it, with invented ingredients. Expected matches are
the seed's own ingredient names.
"""

import io
import json
import shutil
import sqlite3
import uuid
import zipfile

import pytest
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.domain.ingredient_matching import IngredientIndex
from recipeasy.domain.ingredient_parser import Confidence, parse_ingredient_line
from recipeasy.domain.names import name_key
from recipeasy.main import create_app
from recipeasy.repositories import catalogue as repo
from recipeasy.services.library_import import HEBREW_ALIASES_0019, HEBREW_INGREDIENTS_0019

POTATO_STARCH = '28628765-bcab-4414-aad0-59ab7c007279'
DATE_SYRUP = '5137d2df-0924-4e03-b812-c40ec5708ecb'

EXPECTED = {
    'ביצה': 'Egg',
    'ביצים': 'Egg',
    'חלבון': 'Egg white',
    'חלבונים': 'Egg white',
    'חלמון': 'Egg yolk',
    'חלמונים': 'Egg yolk',
    'סוכר': 'Granulated sugar',
    'סוכר לבן': 'Granulated sugar',
    'אבקת סוכר': 'Powdered sugar',
    'קמח': 'All-purpose flour',
    'קמח לבן': 'All-purpose flour',
    'קורנפלור': 'Cornstarch',
    'עמילן תירס': 'Cornstarch',
    'קמח תפו"א': 'Potato starch',
    'קמח תפו״א': 'Potato starch',
    'קמח תפוחי אדמה': 'Potato starch',
    'עמילן תפוחי אדמה': 'Potato starch',
    'שמנת מתוקה': 'Heavy cream',
    'שמנת להקצפה': 'Heavy cream',
    'חמאה': 'Butter',
    'חלב': 'Whole milk',
    'מים': 'Water',
    'שוקולד מריר': 'Dark chocolate',
    'אבקת אפייה': 'Baking powder',
    'אבקת אפיה': 'Baking powder',
    'סודה לשתייה': 'Baking soda',
    'סודה לשתיה': 'Baking soda',
    'מלח': 'Salt',
    'תמצית וניל': 'Vanilla extract',
    'מיץ לימון': 'Lemon juice',
    'דבש': 'Honey',
    'סילאן': 'Date syrup',
    'סילן': 'Date syrup',
    'silan': 'Date syrup',
}


def aliases(conn) -> dict[str, str]:
    """Each alias key, by the name of the ingredient it belongs to."""
    rows = conn.execute(
        'SELECT a.alias_key, i.name FROM ingredient_alias a JOIN ingredient i ON i.id = a.ingredient_id'
    )
    return {key: name for key, name in rows}


def test_a_fresh_database_seeds_the_hebrew_names(conn):
    found = aliases(conn)
    assert {alias: found.get(alias) for alias in EXPECTED} == EXPECTED


def test_potato_starch_and_date_syrup_are_seeded_with_no_density(conn):
    rows = {
        row['id']: tuple(row)[1:]
        for row in conn.execute(
            'SELECT i.id, i.name, c.name, i.density_g_per_ml, i.density_source, i.measured_as'
            ' FROM ingredient i LEFT JOIN ingredient_category c ON c.id = i.category_id WHERE i.id IN (?, ?)',
            (POTATO_STARCH, DATE_SYRUP),
        )
    }
    # No cited source gives a volume portion for either: the density stays unknown, never guessed.
    assert rows == {
        POTATO_STARCH: ('Potato starch', 'Flours and starches', None, None, 'weigh'),
        DATE_SYRUP: ('Date syrup', 'Sugars and syrups', None, None, 'weigh'),
    }
    # No flag rows: diet and allergen tags of either read unknown.
    assert (
        conn.execute(
            'SELECT count(*) FROM ingredient_flag WHERE ingredient_id IN (?, ?)', (POTATO_STARCH, DATE_SYRUP)
        ).fetchone()[0]
        == 0
    )


def test_the_stored_keys_are_the_domain_name_keys(conn):
    for alias, key in conn.execute('SELECT alias, alias_key FROM ingredient_alias'):
        assert key == name_key(alias)


def test_the_import_catch_up_seeds_what_the_migration_seeds(conn):
    # The two lists are kept by hand in step: the catch-up must add exactly the migration's rows.
    seeded = {
        (alias, owner)
        for alias, owner in conn.execute('SELECT alias, ingredient_id FROM ingredient_alias')
        if alias in EXPECTED
    }
    assert set(HEBREW_ALIASES_0019) == seeded
    names = dict(conn.execute('SELECT id, name FROM ingredient WHERE id IN (?, ?)', (POTATO_STARCH, DATE_SYRUP)))
    assert {(id_, name) for id_, name, *_ in HEBREW_INGREDIENTS_0019} == set(names.items())


@pytest.mark.parametrize(
    ('line', 'expected'),
    [
        ('4 חלבונים', 'Egg white'),
        ('2 חלמונים', 'Egg yolk'),
        ('3 ביצים', 'Egg'),
        ('1 כוס סוכר', 'Granulated sugar'),
        ('2 כוסות קמח', 'All-purpose flour'),
        ('1 כף קורנפלור או קמח תפו"א (לא חובה)', 'Cornstarch'),  # the alternative goes in the note
        ('2 כפיות קמח תפו״א', 'Potato starch'),  # the Hebrew gershayim, folded as the ASCII one
        ('200 מ"ל שמנת מתוקה', 'Heavy cream'),
        ("100 ג' חמאה", 'Butter'),
        ('200 גרם שוקולד מריר', 'Dark chocolate'),
        ('כפית אבקת אפייה', 'Baking powder'),
        ('חצי כפית סודה לשתייה', 'Baking soda'),
        ('קורט מלח', 'Salt'),
        ('כפית תמצית וניל', 'Vanilla extract'),
        ('2 כפות מיץ לימון', 'Lemon juice'),
        ('רבע כוס דבש', 'Honey'),
        ('חצי כוס סילאן', 'Date syrup'),
    ],
)
def test_a_parsed_hebrew_line_matches_the_catalogue(conn, line, expected):
    index = IngredientIndex(repo.catalogue_entries(conn))
    parsed = parse_ingredient_line(line)
    match = index.match(parsed.name)
    assert match.ingredient_id is not None, parsed.name
    assert repo.get_ingredient(conn, match.ingredient_id).name == expected
    assert match.confidence is Confidence.HIGH


# ---- upgrading a version 18 database ----


def migrated_to_version_18(path) -> sqlite3.Connection:
    shipped = path / 'migrations-v18'
    shipped.mkdir(parents=True)
    for found in sorted(p for p in db.MIGRATIONS_DIR.glob('*.sql') if int(p.name[:4]) <= 18):
        shutil.copy(found, shipped / found.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, 19))
    return conn


def insert_ingredient(conn, name, *, aliases=(), plural=None) -> str:
    ingredient_id = str(uuid.uuid4())
    conn.execute(
        'INSERT INTO ingredient (id, name, name_key, plural_name) VALUES (?, ?, ?, ?)',
        (ingredient_id, name, name_key(name), plural),
    )
    conn.executemany(
        'INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES (?, ?, ?)',
        [(name_key(alias), alias, ingredient_id) for alias in aliases],
    )
    return ingredient_id


def test_0019_yields_to_the_users_own_entries(tmp_path):
    conn = migrated_to_version_18(tmp_path)
    # The cook's own: a sugar of their own called סוכר, a potato starch of their own, and an alias on it.
    raw = insert_ingredient(conn, 'Raw sugar', aliases=('סוכר',))
    starch = insert_ingredient(conn, 'Potato starch', aliases=('קמח תפו"א',))
    kept = insert_ingredient(conn, 'Silan syrup', aliases=('סילן',))
    plural = insert_ingredient(conn, 'Egg white powder', plural='חלבונים')
    conn.commit()
    conn.close()

    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    assert db.migrate(conn) == [*range(19, 1 + db.load_migrations()[-1].version)]
    found = dict(conn.execute('SELECT alias_key, ingredient_id FROM ingredient_alias'))
    assert found['סוכר'] == raw  # taken: kept as the cook's
    assert found['קמח תפו"א'] == starch
    # Their Potato starch stands; the seeded one, and its other aliases, are not added.
    assert conn.execute("SELECT count(*) FROM ingredient WHERE name_key = 'potato starch'").fetchone()[0] == 1
    assert conn.execute('SELECT 1 FROM ingredient WHERE id = ?', (POTATO_STARCH,)).fetchone() is None
    assert 'קמח תפוחי אדמה' not in found
    # Date syrup's alias סילן is taken, so it is skipped altogether.
    assert found['סילן'] == kept
    assert conn.execute('SELECT 1 FROM ingredient WHERE id = ?', (DATE_SYRUP,)).fetchone() is None
    # A stored plural is never also another ingredient's alias.
    assert 'חלבונים' not in found
    assert conn.execute('SELECT plural_name FROM ingredient WHERE id = ?', (plural,)).fetchone()[0] == 'חלבונים'
    # The rest are added as usual.
    assert found['חלבון'] == 'e8683088-8ea9-43c2-8126-c70777236012'
    conn.close()


# ---- the import's seed catch-up ----


def test_an_export_from_before_0019_gets_the_hebrew_names_on_import(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as source:
        data = source.get('/api/export').content

    def as_version_18(doc):
        # What version 18 exported: no Hebrew names, no potato starch or date syrup.
        doc['schema_version'] = 18
        doc['ingredients'] = [i for i in doc['ingredients'] if i['id'] not in (POTATO_STARCH, DATE_SYRUP)]
        for ingredient in doc['ingredients']:
            ingredient['aliases'] = [a for a in ingredient['aliases'] if a not in EXPECTED]

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {info.filename: archive.read(info) for info in archive.infolist()}
    doc = json.loads(files['recipeasy.json'])
    as_version_18(doc)
    files['recipeasy.json'] = json.dumps(doc).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, body in files.items():
            archive.writestr(name, body)

    with TestClient(create_app(data_dir=tmp_path / 'target')) as target:
        response = target.post('/api/export/import', files={'file': ('e.zip', buffer.getvalue(), 'application/zip')})
        assert response.status_code == 201, response.text
    conn = db.connect(tmp_path / 'target' / db.DATABASE_FILENAME)
    try:
        found = aliases(conn)
        assert {alias: found.get(alias) for alias in EXPECTED} == EXPECTED
    finally:
        conn.close()
