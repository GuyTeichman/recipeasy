"""Migration 0036 and the import's catch-up (#234): flag values that hold only with a suitable product, "Depends".

A pre-0036 database is one migrated up to the migration before it, changed the way the cook would have changed it
then (through the repository). Expected values are counted by hand from the list the author approved on #234 (the
plan's first tier, white vinegar and the stocks), not read from the migration's output.
"""

import io
import json
import shutil
import sqlite3
import uuid
import zipfile
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.curated_catalogue import INGREDIENTS
from recipeasy.domain.catalogue import Ingredient
from recipeasy.main import create_app
from recipeasy.repositories import catalogue as repo
from recipeasy.repositories import resolved
from recipeasy.services import curated_seed

BY_NAME = {entry.name: entry for entry in INGREDIENTS}
DARK_CHOCOLATE = BY_NAME['Dark chocolate'].id
CHIPS = BY_NAME['Chocolate chips'].id
POWDERED_SUGAR = BY_NAME['Powdered sugar'].id
MARGARINE = BY_NAME['Margarine'].id
# Every (ingredient, flag) the author approved, by hand: 4 + 4 for the chocolates, 1 + 1 for powdered sugar and baking
# powder, 2 margarine, 2 tamari, 1 each for three cheeses, 4 each for two wines, 2 beer; 1 vinegar, 4 + 6 stocks.
APPROVED_COUNT = 38


def pre_depends(path):
    """A database at the version before migration 0036, and nothing else changed."""
    shipped = path / 'migrations-before-depends'
    shipped.mkdir(parents=True)
    for found in db.MIGRATIONS_DIR.glob('*.sql'):
        if int(found.name[:4]) < curated_seed.DEPENDS_MIGRATION:
            shutil.copy(found, shipped / found.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    db.migrate(conn, shipped)
    return conn


def the_cooks_changes(conn):
    """What a cook might have done before 0036: each one a case the rules name."""
    edit = lambda ingredient_id, **changes: repo.update_ingredient(  # noqa: E731
        conn, replace(repo.get_ingredient(conn, ingredient_id), **changes)
    )
    chocolate = repo.get_ingredient(conn, DARK_CHOCOLATE)
    edit(DARK_CHOCOLATE, flags=dict(chocolate.flags) | {'dairy': True, 'animal_derived': True})  # their brand: kept
    edit(CHIPS, name='Test bittersweet chips')  # renamed: gets nothing
    sugar = repo.get_ingredient(conn, POWDERED_SUGAR)
    edit(POWDERED_SUGAR, flags={k: v for k, v in sugar.flags.items() if k != 'kitniyot'})  # unknown: stays unknown
    # The cook's own margarine, under another name: never touched.
    repo.create_ingredient(conn, Ingredient(str(uuid.uuid4()), 'Test spread', flags={'dairy': False}))


def depends_rows(conn) -> set[tuple[str, str]]:
    rows = conn.execute("SELECT ingredient_id, flag FROM ingredient_flag WHERE value = 'depends'").fetchall()
    return {tuple(row) for row in rows}


def flag_rows(conn) -> list[tuple[str, str, str]]:
    return sorted(tuple(row) for row in conn.execute('SELECT ingredient_id, flag, value FROM ingredient_flag'))


def test_a_fresh_install_records_exactly_the_approved_depends(conn):
    expected = {(entry.id, flag) for entry in INGREDIENTS for flag in entry.depends}
    assert len(expected) == APPROVED_COUNT
    assert depends_rows(conn) == expected
    chocolate = repo.get_ingredient(conn, DARK_CHOCOLATE)
    assert chocolate.depends == {'dairy', 'animal_derived', 'soy', 'kitniyot'}
    assert (chocolate.flags['dairy'], chocolate.flags['gluten']) == (False, False)


def test_the_migration_converts_only_curated_nos_still_under_their_seeded_name(tmp_path):
    conn = pre_depends(tmp_path)
    the_cooks_changes(conn)
    before = flag_rows(conn)
    assert db.migrate(conn) == list(range(curated_seed.DEPENDS_MIGRATION, 1 + db.load_migrations()[-1].version))

    # The cook's dark chocolate keeps its dairy yes (and animal_derived); its soy and kitniyot become depends.
    chocolate = repo.get_ingredient(conn, DARK_CHOCOLATE)
    assert (chocolate.flags['dairy'], chocolate.flags['animal_derived']) == (True, True)
    assert chocolate.depends == {'soy', 'kitniyot'}
    assert repo.get_ingredient(conn, CHIPS).depends == frozenset()  # renamed: nothing
    sugar = repo.get_ingredient(conn, POWDERED_SUGAR)
    assert 'kitniyot' not in sugar.flags and sugar.depends == frozenset()  # unknown stays unknown
    assert repo.find_ingredient(conn, 'Test spread').depends == frozenset()
    assert repo.get_ingredient(conn, MARGARINE).depends == {'dairy', 'animal_derived'}
    # 38 less the chocolate's dairy and animal_derived, the chips' four and the sugar's one.
    assert len(depends_rows(conn)) == APPROVED_COUNT - 2 - 4 - 1
    # Nothing else changed: each row is the same but for no becoming depends.
    after = flag_rows(conn)
    assert [(i, f, 'no' if v == 'depends' else v) for i, f, v in after] == before
    # Derived tags are rebuilt on the next start-up.
    assert resolved.stored_build_version(conn) == 0
    resolved.ensure_current(conn)
    assert resolved.stored_build_version(conn) == resolved.BUILD_VERSION == 9
    conn.close()


def test_the_import_catch_up_does_exactly_what_the_migration_does(tmp_path):
    conn = pre_depends(tmp_path / 'a')
    the_cooks_changes(conn)
    conn.close()
    (tmp_path / 'b').mkdir()
    shutil.copy(tmp_path / 'a' / db.DATABASE_FILENAME, tmp_path / 'b' / db.DATABASE_FILENAME)
    migrated = db.connect(tmp_path / 'a' / db.DATABASE_FILENAME)
    caught_up = db.connect(tmp_path / 'b' / db.DATABASE_FILENAME)

    db.migrate(migrated)
    # The catch-up runs on a database already at the current schema (an import's target), so the value is allowed.
    db.migrate(caught_up)
    caught_up.execute("UPDATE ingredient_flag SET value = 'no' WHERE value = 'depends'")
    curated_seed.mark_depends(caught_up)
    assert flag_rows(migrated) == flag_rows(caught_up)
    migrated.close()
    caught_up.close()


def test_an_export_from_before_0036_imports_with_its_curated_nos_as_depends(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as source:
        chocolate = source.get(f'/api/ingredients/{DARK_CHOCOLATE}').json()
        body = {k: v for k, v in chocolate.items() if k not in ('id', 'depends')}
        source.put(f'/api/ingredients/{DARK_CHOCOLATE}', json=body)  # every no plain, as before 0036
        assert source.get(f'/api/ingredients/{DARK_CHOCOLATE}').json()['depends'] == []
        data = source.get('/api/export').content
    archive = _with_schema(data, curated_seed.DEPENDS_MIGRATION - 1)
    with TestClient(create_app(data_dir=tmp_path / 'target')) as target:
        response = target.post('/api/export/import', files={'file': ('e.zip', archive, 'application/zip')})
        assert response.status_code == 201, response.text
        dark = target.get(f'/api/ingredients/{DARK_CHOCOLATE}').json()
        assert dark['depends'] == ['animal_derived', 'dairy', 'soy', 'kitniyot']
        assert dark['flags']['dairy'] is False


def test_a_current_export_keeps_a_plain_no_the_cook_chose(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / 'source')) as source:
        chocolate = source.get(f'/api/ingredients/{DARK_CHOCOLATE}').json()
        source.put(
            f'/api/ingredients/{DARK_CHOCOLATE}',
            json={k: v for k, v in chocolate.items() if k != 'id'} | {'depends': ['soy']},
        )
        data = source.get('/api/export').content
    with TestClient(create_app(data_dir=tmp_path / 'target')) as target:
        assert target.post('/api/export/import', files={'file': ('e.zip', data, 'application/zip')}).status_code == 201
        assert target.get(f'/api/ingredients/{DARK_CHOCOLATE}').json()['depends'] == ['soy']


def _with_schema(data: bytes, schema_version: int) -> bytes:
    """The export archive with its `schema_version` set back, as an older Recipeasy wrote it."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {info.filename: archive.read(info) for info in archive.infolist()}
    doc = json.loads(files['recipeasy.json'])
    doc['schema_version'] = schema_version
    files['recipeasy.json'] = json.dumps(doc).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return buffer.getvalue()


def test_the_rebuilt_flag_table_keeps_its_keys_and_is_strict_without_rowid(conn):
    foreign = sorted(
        (row['from'], row['table'], row['to'], row['on_delete'])
        for row in conn.execute('PRAGMA foreign_key_list(ingredient_flag)')
    )
    assert foreign == [('flag', 'flag', 'key', 'NO ACTION'), ('ingredient_id', 'ingredient', 'id', 'CASCADE')]
    primary = sorted(
        (row['pk'], row['name']) for row in conn.execute('PRAGMA table_info(ingredient_flag)') if row['pk']
    )
    assert primary == [(1, 'ingredient_id'), (2, 'flag')]
    listed = conn.execute("SELECT strict, wr FROM pragma_table_list WHERE name = 'ingredient_flag'").fetchone()
    assert (listed['strict'], listed['wr']) == (1, 1)
    # And the value is checked: a fourth value is refused.
    with pytest.raises(sqlite3.IntegrityError, match='CHECK'):
        conn.execute(
            "UPDATE ingredient_flag SET value = 'maybe' WHERE ingredient_id = ? AND flag = 'dairy'", (DARK_CHOCOLATE,)
        )
