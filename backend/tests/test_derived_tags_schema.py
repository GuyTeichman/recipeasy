"""Migration 0011 (#35): flag keys, seeded flag values, the setting table and the derived-tag columns.

Version 10's data is written in plain SQL, as version 10 stored it, with invented sample recipes.
"""

import shutil
import sqlite3
import uuid

import pytest
from before_curated import migrated_before_curated

from recipeasy import db
from recipeasy.domain.derived_tags import FLAG_KEYS
from recipeasy.repositories import resolved
from recipeasy.services import curated_seed


def new_id() -> str:
    return str(uuid.uuid4())


BUTTER = '0a74503f-86fa-47f7-8a36-a621bb45d106'
SALTED_BUTTER = '1e322354-efc1-43c6-aff9-a8c6cbcea0fc'
FLOUR = '6739b077-67da-449a-8c97-5a0254029b13'
EGG = 'a3a6b963-6907-4629-95a0-320bde2fd067'
CORNSTARCH = 'f530a322-7bd0-4051-a45b-de8dcb1c78e8'
SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'
WALNUTS = 'fd25fab1-6671-481d-b14c-6d033075afe1'


def flags_of(conn, ingredient_id) -> dict[str, str]:
    rows = conn.execute('SELECT flag, value FROM ingredient_flag WHERE ingredient_id = ?', (ingredient_id,))
    return {row['flag']: row['value'] for row in rows}


def migrated_to_version_10(path) -> sqlite3.Connection:
    """A database at `path`/recipeasy.db migrated with only the migrations that had shipped by version 10."""
    shipped = path / 'migrations-v10'
    shipped.mkdir(parents=True)
    for path_ in sorted(p for p in db.MIGRATIONS_DIR.glob('*.sql') if int(p.name[:4]) <= 10):
        shutil.copy(path_, shipped / path_.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    return conn


# ---- a fresh database ----


def test_the_seventeen_flags_are_defined_with_labels(conn):
    rows = {row['key']: row['label'] for row in conn.execute('SELECT key, label FROM flag')}
    assert set(rows) == set(FLAG_KEYS)
    assert rows['slaughter_byproduct'] == 'Slaughter by-product'
    assert rows['tree_nut'] == 'Tree nut'
    assert rows['not_kosher'] == 'Not kosher'
    assert rows['kitniyot'] == 'Kitniyot'


def test_the_kitniyot_setting_starts_on(conn):
    assert [tuple(row) for row in conn.execute('SELECT key, value FROM setting')] == [('kitniyot', 'on')]


def test_only_certain_yes_values_are_seeded(tmp_path):
    # 0011's seed, as it stood until the curated catalogue (#233) recorded every flag for the best case.
    conn = migrated_before_curated(tmp_path)
    assert flags_of(conn, BUTTER) == {'dairy': 'yes', 'animal_derived': 'yes'}
    assert flags_of(conn, FLOUR) == {'gluten': 'yes', 'chametz': 'yes'}
    assert flags_of(conn, EGG) == {'egg': 'yes', 'animal_derived': 'yes'}
    assert flags_of(conn, CORNSTARCH) == {'kitniyot': 'yes'}
    assert flags_of(conn, WALNUTS) == {'tree_nut': 'yes'}
    assert flags_of(conn, SUGAR) == {}  # nothing certain enough
    # Never a seeded no: a no is for the cook to record.
    assert conn.execute("SELECT count(*) FROM ingredient_flag WHERE value = 'no'").fetchone()[0] == 0


def test_every_seeded_animal_flag_comes_with_animal_derived(conn):
    # The save rule (an animal flag yes means animal_derived yes) holds for the seed too.
    missing = conn.execute(
        "SELECT ingredient_id FROM ingredient_flag WHERE value = 'yes' AND flag IN "
        "('meat','fish','shellfish','slaughter_byproduct','dairy','egg') AND ingredient_id NOT IN "
        "(SELECT ingredient_id FROM ingredient_flag WHERE flag = 'animal_derived' AND value = 'yes')"
    ).fetchall()
    assert missing == []


def test_a_derived_tag_value_is_yes_no_or_unknown_and_only_a_no_is_optional_only(conn):
    recipe_id = new_id()
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Scone')", (recipe_id,))
    resolved_id = conn.execute(
        "INSERT INTO resolved_recipe (recipe_id, title, derived_tags_hidden, kosher_label) VALUES (?, 'Scone', 0, "
        "'dairy')",
        (recipe_id,),
    ).lastrowid
    insert = 'INSERT INTO resolved_derived_tag (resolved_id, tag, value, optional_only) VALUES (?, ?, ?, ?)'
    conn.execute(insert, (resolved_id, 'vegan', 'no', 1))
    conn.execute(insert, (resolved_id, 'halal', 'unknown', 0))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, (resolved_id, 'kosher', 'maybe', 0))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(insert, (resolved_id, 'gluten_free', 'yes', 1))


@pytest.mark.parametrize(('hidden', 'label'), [(0, None), (1, 'parve'), (0, 'kosher')])
def test_a_kosher_label_is_stored_exactly_when_derived_tags_show(conn, hidden, label):
    recipe_id = new_id()
    conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Scone')", (recipe_id,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            'INSERT INTO resolved_recipe (recipe_id, title, derived_tags_hidden, kosher_label) '
            "VALUES (?, 'Scone', ?, ?)",
            (recipe_id, hidden, label),
        )


# ---- an upgrade from version 10 ----


def insert_version_10_data(conn) -> dict[str, str]:
    """A shortbread of butter and flour, a seeded butter the cook renamed, and a version 10 resolved row."""
    ids = {name: new_id() for name in ('shortbread', 'l1', 'l2')}
    conn.execute('INSERT INTO recipe (id, title) VALUES (?, ?)', (ids['shortbread'], 'Shortbread'))
    conn.executemany(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, unit, ingredient_id) '
        'VALUES (?, ?, ?, ?, ?, ?, ?)',
        [
            (ids['l1'], ids['shortbread'], 0, '100 g', 100, 'g', BUTTER),
            (ids['l2'], ids['shortbread'], 1, '150 g', 150, 'g', FLOUR),
        ],
    )
    # The cook turned the seeded salted butter into a margarine: it must not be seeded as dairy.
    conn.execute("UPDATE ingredient SET name = 'Margarine', name_key = 'margarine' WHERE id = ?", (SALTED_BUTTER,))
    # The cook deleted the seeded egg.
    conn.execute('DELETE FROM ingredient WHERE id = ?', (EGG,))
    # A row as version 10's start-up built it: no kosher label, derived tags shown, with its ingredients and tags.
    resolved_id = conn.execute(
        "INSERT INTO resolved_recipe (recipe_id, title, derived_tags_hidden) VALUES (?, 'Shortbread', 0)",
        (ids['shortbread'],),
    ).lastrowid
    conn.executemany(
        'INSERT INTO resolved_ingredient (resolved_id, ingredient_id, optional) VALUES (?, ?, 0)',
        [(resolved_id, BUTTER), (resolved_id, FLOUR)],
    )
    ids['tag'] = new_id()
    conn.execute("INSERT INTO tag (id, name, name_key, kind) VALUES (?, 'Biscuit', 'biscuit', 'type')", (ids['tag'],))
    conn.execute('INSERT INTO recipe_tag (recipe_id, tag_id) VALUES (?, ?)', (ids['shortbread'], ids['tag']))
    conn.execute('INSERT INTO resolved_tag (resolved_id, tag_id) VALUES (?, ?)', (resolved_id, ids['tag']))
    conn.execute('UPDATE resolved_meta SET build_version = 1')
    return ids


def test_0011_upgrades_a_version_10_database_and_keeps_its_data(tmp_path):
    conn = migrated_to_version_10(tmp_path)
    ids = insert_version_10_data(conn)

    # Up to the curated catalogue (#233), which records the best case for every flag (tests/test_curated_migration.py):
    # what 0011 seeded and how the start-up builds the tags from it is what is checked here.
    before_curated = tmp_path / 'migrations-before-curated'
    before_curated.mkdir()
    for found in db.MIGRATIONS_DIR.glob('*.sql'):
        if int(found.name[:4]) < curated_seed.MIGRATION:
            shutil.copy(found, before_curated / found.name)
    assert db.migrate(conn, before_curated)[0] == 11  # later migrations may follow
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    assert conn.execute('SELECT count(*) FROM recipe').fetchone()[0] == 1
    assert conn.execute('SELECT count(*) FROM ingredient_line').fetchone()[0] == 2
    assert conn.execute('SELECT name FROM ingredient WHERE id = ?', (SALTED_BUTTER,)).fetchone()[0] == 'Margarine'
    assert flags_of(conn, BUTTER) == {'dairy': 'yes', 'animal_derived': 'yes'}
    assert flags_of(conn, SALTED_BUTTER) == {}  # renamed: no longer the seeded ingredient
    assert flags_of(conn, EGG) == {}  # deleted, and not brought back
    assert conn.execute('SELECT count(*) FROM ingredient WHERE id = ?', (EGG,)).fetchone()[0] == 0
    assert [tuple(row) for row in conn.execute('SELECT key, value FROM setting')] == [('kitniyot', 'on')]
    # The derived rows are cleared for the start-up to build again (the kosher label is new).
    for table in ('resolved_recipe', 'resolved_ingredient', 'resolved_tag'):
        assert conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] == 0, table
    assert conn.execute('SELECT count(*) FROM recipe_tag').fetchone()[0] == 1  # the cook's own tag stays
    assert conn.execute('SELECT build_version FROM resolved_meta').fetchone()[0] == 0

    # The start-up is today's code, so it needs today's whole schema. The curated catalogue on the way there records
    # more flags; put the flags back as 0011 seeded them, since the tags below are worked out from those.
    seeded = [tuple(row) for row in conn.execute('SELECT ingredient_id, flag, value FROM ingredient_flag')]
    db.migrate(conn)
    conn.execute('DELETE FROM ingredient_flag')
    conn.executemany('INSERT INTO ingredient_flag (ingredient_id, flag, value) VALUES (?, ?, ?)', seeded)
    assert resolved.ensure_current(conn)  # what the start-up does
    assert resolved.stored_build_version(conn) == resolved.BUILD_VERSION
    row = conn.execute('SELECT * FROM resolved_recipe WHERE recipe_id = ?', (ids['shortbread'],)).fetchone()
    # Butter (dairy, animal_derived yes; the rest unknown) and flour (gluten, chametz yes; the rest unknown):
    # fails vegan, dairy free, gluten free, Kosher for Passover; nothing else is recorded, so unknown.
    tags = {
        r['tag']: (r['value'], r['optional_only'])
        for r in conn.execute('SELECT * FROM resolved_derived_tag WHERE resolved_id = ?', (row['id'],))
    }
    assert tags == {
        'vegetarian': ('unknown', 0),
        'pescatarian': ('unknown', 0),
        'vegan': ('no', 0),
        'gluten_free': ('no', 0),
        'dairy_free': ('no', 0),
        'egg_free': ('unknown', 0),
        'peanut_free': ('unknown', 0),
        'tree_nut_free': ('unknown', 0),
        'soy_free': ('unknown', 0),
        'sesame_free': ('unknown', 0),
        'fish_free': ('unknown', 0),
        'shellfish_free': ('unknown', 0),
        'alcohol_free': ('unknown', 0),
        'kosher': ('unknown', 0),
        'kosher_for_passover': ('no', 0),
        'halal': ('unknown', 0),
    }
    assert row['kosher_label'] == 'unknown'  # dairy, but the meat of neither is recorded no
    ingredients = conn.execute('SELECT ingredient_id FROM resolved_ingredient WHERE resolved_id = ?', (row['id'],))
    assert {r[0] for r in ingredients} == {BUTTER, FLOUR}
    tags = conn.execute('SELECT tag_id FROM resolved_tag WHERE resolved_id = ?', (row['id'],))
    assert [r[0] for r in tags] == [ids['tag']]
    conn.close()
