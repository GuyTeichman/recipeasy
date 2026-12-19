"""Migration 0012 (#36): the search columns of a resolved recipe, and the FTS5 index over them.

Version 11's data is written in plain SQL, as version 11 stored it, with invented sample recipes.
"""

import shutil
import sqlite3
import uuid

from fastapi.testclient import TestClient

from recipeasy import db, rebuild
from recipeasy.main import create_app
from recipeasy.repositories import resolved, search


def new_id() -> str:
    return str(uuid.uuid4())


SUGAR = '62172916-e38a-4e56-a9a8-ed8184544131'  # seeded by 0003


def migrated_to_version_11(path) -> sqlite3.Connection:
    """A database at `path`/recipeasy.db migrated with only the migrations that had shipped by version 11."""
    shipped = path / 'migrations-v11'
    shipped.mkdir(parents=True)
    for path_ in sorted(db.MIGRATIONS_DIR.glob('*.sql')):
        if int(path_.name[:4]) <= 11:
            shutil.copy(path_, shipped / path_.name)
    conn = db.connect(path / db.DATABASE_FILENAME)
    assert db.migrate(conn, shipped) == list(range(1, 12))
    return conn


def insert_version_11_data(conn) -> dict[str, str]:
    """A meringue with a variant, as version 11 stored them, and the resolved rows its start-up built."""
    ids = {name: new_id() for name in ('meringue', 'line', 'step', 'variant', 'tag')}
    conn.execute(
        "INSERT INTO recipe (id, title, notes) VALUES (?, 'Crème meringue', 'Dry overnight.')", (ids['meringue'],)
    )
    conn.execute(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, unit, ingredient_id) '
        "VALUES (?, ?, 0, '200 g', 200, 'g', ?)",
        (ids['line'], ids['meringue'], SUGAR),
    )
    conn.execute(
        "INSERT INTO step (id, recipe_id, position, text) VALUES (?, ?, 0, 'Whisk to stiff peaks.')",
        (ids['step'], ids['meringue']),
    )
    conn.execute(
        'INSERT INTO variant (id, base_recipe_id, name, name_key, format_version, operations) '
        "VALUES (?, ?, 'Brown', 'brown', 1, '[]')",
        (ids['variant'], ids['meringue']),
    )
    conn.execute("INSERT INTO tag (id, name, name_key, kind) VALUES (?, 'Dessert', 'dessert', 'type')", (ids['tag'],))
    conn.execute('INSERT INTO recipe_tag (recipe_id, tag_id) VALUES (?, ?)', (ids['meringue'], ids['tag']))
    # The rows version 11's start-up built: a base and a variant, each with its ingredient, tag and derived tags.
    for variant_id, name in ((None, None), (ids['variant'], 'Brown')):
        resolved_id = conn.execute(
            'INSERT INTO resolved_recipe (recipe_id, variant_id, title, variant_name, derived_tags_hidden, '
            "kosher_label) VALUES (?, ?, 'Crème meringue', ?, 0, 'unknown')",
            (ids['meringue'], variant_id, name),
        ).lastrowid
        conn.execute(
            'INSERT INTO resolved_ingredient (resolved_id, ingredient_id, optional) VALUES (?, ?, 0)',
            (resolved_id, SUGAR),
        )
        conn.execute('INSERT INTO resolved_tag (resolved_id, tag_id) VALUES (?, ?)', (resolved_id, ids['tag']))
        conn.execute(
            'INSERT INTO resolved_derived_tag (resolved_id, tag, value, optional_only) '
            "VALUES (?, 'vegan', 'unknown', 0)",
            (resolved_id,),
        )
    conn.execute('UPDATE resolved_meta SET build_version = 2')
    return ids


def test_0012_upgrades_a_version_11_database_and_keeps_its_data(tmp_path):
    conn = migrated_to_version_11(tmp_path)
    ids = insert_version_11_data(conn)

    assert db.migrate(conn)[0] == 12  # later migrations may follow
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    # The cook's data is unchanged.
    for table, count in (('recipe', 1), ('ingredient_line', 1), ('step', 1), ('variant', 1), ('recipe_tag', 1)):
        assert conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] == count, table
    # The derived rows are cleared, children too, for the start-up to build again with their search text.
    for table in ('resolved_recipe', 'resolved_ingredient', 'resolved_tag', 'resolved_derived_tag'):
        assert conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] == 0, table
    assert resolved.stored_build_version(conn) == 0
    assert conn.execute('SELECT count(*) FROM resolved_fts').fetchone()[0] == 0
    conn.close()

    create_app(data_dir=tmp_path)

    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    assert resolved.stored_build_version(conn) == resolved.BUILD_VERSION
    rows = {
        row['variant_id']: row
        for row in conn.execute(
            'SELECT variant_id, search_title, search_tags, search_ingredients, search_notes, search_steps '
            'FROM resolved_recipe'
        )
    }
    assert set(rows) == {None, ids['variant']}
    # Normalised: lower case, the accent dropped. Sugar is the seeded "Granulated sugar", aliases "sugar" and
    # "white sugar", and (0019, a later migration) the Hebrew "סוכר" and "סוכר לבן".
    assert tuple(rows[None])[1:] == (
        'creme meringue',
        'dessert',
        'granulated sugar\nsugar\nwhite sugar\nסוכר\nסוכר לבן',
        'dry overnight.',
        'whisk to stiff peaks.',
    )
    assert rows[ids['variant']]['search_title'] == 'creme meringue\nbrown'
    conn.execute("INSERT INTO resolved_fts (resolved_fts, rank) VALUES ('integrity-check', 1)")
    assert [(hit.title, hit.variant_name) for hit in search.search(conn, 'creme')] == [
        ('Crème meringue', None),
        ('Crème meringue', 'Brown'),
    ]
    conn.close()


def test_a_tokenizer_splits_on_marks_so_normalising_first_matters(conn):
    # Why the text is normalised in Python: unicode61 cuts a vowel-pointed Hebrew word at its points.
    conn.execute("CREATE VIRTUAL TABLE scratch USING fts5(body, tokenize = 'unicode61 remove_diacritics 2')")
    conn.execute('INSERT INTO scratch (body) VALUES (?)', ('גְּבִינָה',))
    assert conn.execute('SELECT count(*) FROM scratch WHERE scratch MATCH \'"גבינה"*\'').fetchone()[0] == 0


def test_the_rebuild_command_also_rebuilds_an_index_out_of_step(tmp_path, capsys):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        client.post('/api/recipes', json={'title': 'Flapjack'})
        client.post('/api/recipes', json={'title': 'Rock cake'})
    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    conn.execute("INSERT INTO resolved_fts (resolved_fts) VALUES ('delete-all')")  # the index loses every row
    conn.commit()
    assert search.search(conn, 'flapjack') == []
    conn.close()

    assert rebuild.main(['--data-dir', str(tmp_path)]) == 0

    conn = db.connect(tmp_path / db.DATABASE_FILENAME)
    conn.execute("INSERT INTO resolved_fts (resolved_fts, rank) VALUES ('integrity-check', 1)")
    assert [hit.title for hit in search.search(conn, 'flap')] == ['Flapjack']
    assert [hit.title for hit in search.search(conn, 'rock')] == ['Rock cake']
    conn.close()
