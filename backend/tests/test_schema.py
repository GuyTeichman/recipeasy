"""The core schema (migration 0002) enforces what the approved plan on #14 says it does.

Every test builds its state with plain INSERTs of invented sample data against a really migrated
database (the `conn` fixture), then checks one CHECK / FOREIGN KEY / UNIQUE rule.
"""

import sqlite3
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from recipeasy import db
from recipeasy.domain.catalogue import ItemSize
from recipeasy.domain.names import name_key


@pytest.fixture
def schema_0002(tmp_path) -> Path:
    """A migrations dir holding only 0001 and 0002: these tests check 0002 itself, before any data seeds."""
    directory = tmp_path / 'migrations_to_0002'
    directory.mkdir()
    for migration in db.load_migrations()[:2]:
        (directory / f'{migration.name}.sql').write_text(migration.sql, encoding='utf-8')
    return directory


@pytest.fixture
def conn(tmp_path, schema_0002) -> Iterator[sqlite3.Connection]:
    """A fresh database migrated to schema 0002 (overrides conftest's fully migrated, seeded one)."""
    connection = db.connect(tmp_path / 'schema.db')
    db.migrate(connection, schema_0002)
    yield connection
    connection.close()


def new_id() -> str:
    return str(uuid.uuid4())


def count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0]


def add_recipe(conn, title='Pound cake', **cols) -> str:
    rid = cols.pop('id', new_id())
    cols = {'id': rid, 'title': title} | cols
    names = ', '.join(cols)
    marks = ', '.join('?' * len(cols))
    conn.execute(f'INSERT INTO recipe ({names}) VALUES ({marks})', tuple(cols.values()))
    return rid


def add_category(conn, name='Dairy', parent_id=None) -> str:
    cid = new_id()
    conn.execute(
        'INSERT INTO ingredient_category (id, name, name_key, parent_id) VALUES (?, ?, ?, ?)',
        (cid, name, name_key(name), parent_id),
    )
    return cid


def add_ingredient(conn, name='Butter', **cols) -> str:
    iid = new_id()
    cols = {'id': iid, 'name': name, 'name_key': name_key(name)} | cols
    names = ', '.join(cols)
    marks = ', '.join('?' * len(cols))
    conn.execute(f'INSERT INTO ingredient ({names}) VALUES ({marks})', tuple(cols.values()))
    return iid


def add_line(conn, recipe_id, position=1, *, ingredient_id=None, sub_recipe_id=None, **cols) -> str:
    lid = new_id()
    cols = {
        'id': lid,
        'recipe_id': recipe_id,
        'position': position,
        'ingredient_id': ingredient_id,
        'sub_recipe_id': sub_recipe_id,
    } | cols
    names = ', '.join(cols)
    marks = ', '.join('?' * len(cols))
    conn.execute(f'INSERT INTO ingredient_line ({names}) VALUES ({marks})', tuple(cols.values()))
    return lid


def add_step(conn, recipe_id, position=1, text='Cream the butter and sugar.', **cols) -> str:
    sid = new_id()
    cols = {'id': sid, 'recipe_id': recipe_id, 'position': position, 'text': text} | cols
    names = ', '.join(cols)
    marks = ', '.join('?' * len(cols))
    conn.execute(f'INSERT INTO step ({names}) VALUES ({marks})', tuple(cols.values()))
    return sid


def add_input(conn, recipe_id, step_id, *, line_id=None, from_step_id=None) -> None:
    conn.execute(
        'INSERT INTO step_input (recipe_id, step_id, line_id, from_step_id) VALUES (?, ?, ?, ?)',
        (recipe_id, step_id, line_id, from_step_id),
    )


def add_tag(conn, name='Dessert', kind='type') -> str:
    tid = new_id()
    conn.execute('INSERT INTO tag (id, name, name_key, kind) VALUES (?, ?, ?, ?)', (tid, name, name_key(name), kind))
    return tid


def rejects(conn, sql, params=()):
    """Assert the statement violates a constraint."""
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, params)


# ---- migration ----

CORE_TABLES = {
    'schema_version',
    'recipe',
    'ingredient_category',
    'ingredient',
    'ingredient_item_weight',
    'ingredient_alias',
    'flag',
    'ingredient_flag',
    'tag_kind',
    'tag',
    'recipe_tag',
    'ingredient_line',
    'step',
    'step_input',
}


def test_migrating_an_empty_database_gives_version_2_and_the_core_tables(tmp_path, schema_0002):
    conn = db.connect(tmp_path / 'fresh.db')
    assert db.migrate(conn, schema_0002) == [1, 2]
    assert db.schema_version(conn) == 2
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert tables == CORE_TABLES
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []


def test_every_core_table_is_strict(conn):
    rows = conn.execute("SELECT name, strict FROM pragma_table_list WHERE schema = 'main' AND name NOT LIKE 'sqlite_%'")
    assert {name: strict for name, strict in rows} == dict.fromkeys(CORE_TABLES, 1)


def test_tag_kinds_are_seeded(conn):
    rows = conn.execute('SELECT key, label FROM tag_kind ORDER BY key').fetchall()
    assert [tuple(r) for r in rows] == [
        ('cuisine', 'Cuisine'),
        ('occasion', 'Occasion'),
        ('other', 'Other'),
        ('type', 'Type'),
    ]


def test_no_diet_tag_kind_because_diet_tags_are_derived(conn):
    assert conn.execute("SELECT 1 FROM tag_kind WHERE key = 'diet'").fetchone() is None


# Fixed values, not uuid4(): they become test ids, which every parallel worker (pytest -n) must see the same.
BAD_IDS = ['1', 'not-a-uuid', '1b4e28ba-2fa1-41d2-883f-0016d3cca427x']

# ---- recipe ----


def test_minimal_recipe_gets_timestamps(conn):
    rid = add_recipe(conn)
    row = conn.execute('SELECT created_at, updated_at FROM recipe WHERE id = ?', (rid,)).fetchone()
    assert row['created_at'].endswith('Z') and row['created_at'] == row['updated_at']


@pytest.mark.parametrize('bad_id', BAD_IDS)
def test_id_must_be_36_characters(conn, bad_id):
    rejects(conn, "INSERT INTO recipe (id, title) VALUES (?, 'Pound cake')", (bad_id,))


@pytest.mark.parametrize('title', ['', '   '])
def test_recipe_title_must_not_be_blank(conn, title):
    rejects(conn, 'INSERT INTO recipe (id, title) VALUES (?, ?)', (new_id(), title))


@pytest.mark.parametrize('complexity', [0, 11, -1])
def test_complexity_outside_1_to_10_is_rejected(conn, complexity):
    rejects(conn, "INSERT INTO recipe (id, title, complexity) VALUES (?, 'Pound cake', ?)", (new_id(), complexity))


@pytest.mark.parametrize('complexity', [1, 4, 10])
def test_complexity_1_to_10_is_accepted(conn, complexity):
    add_recipe(conn, complexity=complexity)


def test_yield_quantity_without_unit_is_rejected(conn):
    rejects(conn, "INSERT INTO recipe (id, title, yield_quantity) VALUES (?, 'Pound cake', 1.0)", (new_id(),))


def test_yield_unit_without_quantity_is_rejected(conn):
    rejects(conn, "INSERT INTO recipe (id, title, yield_unit) VALUES (?, 'Pound cake', 'kg')", (new_id(),))


def test_yield_quantity_and_label_together_is_rejected(conn):
    rejects(
        conn,
        'INSERT INTO recipe (id, title, yield_quantity, yield_unit, yield_label) '
        "VALUES (?, 'Pound cake', 1, 'kg', 'one loaf')",
        (new_id(),),
    )


def test_yield_may_be_quantity_and_unit_or_label_or_absent(conn):
    add_recipe(conn, yield_quantity=24, yield_unit='cookie')
    add_recipe(conn, yield_label='one loaf')
    add_recipe(conn)
    assert count(conn, 'recipe') == 3


@pytest.mark.parametrize('quantity', [0, -1])
def test_yield_quantity_must_be_positive(conn, quantity):
    rejects(
        conn,
        "INSERT INTO recipe (id, title, yield_quantity, yield_unit) VALUES (?, 'Pound cake', ?, 'kg')",
        (new_id(), quantity),
    )


def test_total_time_shorter_than_work_time_is_rejected(conn):
    rejects(
        conn,
        "INSERT INTO recipe (id, title, work_time_s, total_time_s) VALUES (?, 'Pound cake', 1800, 1200)",
        (new_id(),),
    )


def test_negative_time_is_rejected(conn):
    rejects(conn, "INSERT INTO recipe (id, title, work_time_s) VALUES (?, 'Pound cake', -1)", (new_id(),))


def test_strict_rejects_text_in_a_real_column(conn):
    rejects(
        conn,
        "INSERT INTO recipe (id, title, yield_quantity, yield_unit) VALUES (?, 'Pound cake', 'a lot', 'kg')",
        (new_id(),),
    )


def test_strict_rejects_text_in_an_integer_column(conn):
    rejects(conn, "INSERT INTO recipe (id, title, complexity) VALUES (?, 'Pound cake', 'easy')", (new_id(),))


# ---- catalogue: categories, ingredients, item weights, aliases, flags ----


def test_duplicate_ingredient_name_key_is_rejected(conn):
    add_ingredient(conn, 'Crème fraîche')
    with pytest.raises(sqlite3.IntegrityError):
        add_ingredient(conn, '  CRÈME   FRAÎCHE ')


def test_duplicate_category_name_key_is_rejected(conn):
    add_category(conn, 'Nuts')
    with pytest.raises(sqlite3.IntegrityError):
        add_category(conn, 'NUTS')


def test_duplicate_tag_name_key_is_rejected(conn):
    add_tag(conn, 'Dessert')
    with pytest.raises(sqlite3.IntegrityError):
        add_tag(conn, 'dessert', kind='occasion')


def test_category_cannot_be_its_own_parent(conn):
    cid = new_id()
    rejects(
        conn,
        "INSERT INTO ingredient_category (id, name, name_key, parent_id) VALUES (?, 'Nuts', 'nuts', ?)",
        (cid, cid),
    )


def test_category_with_children_cannot_be_deleted(conn):
    nuts = add_category(conn, 'Nuts')
    add_category(conn, 'Tree nuts', parent_id=nuts)
    rejects(conn, 'DELETE FROM ingredient_category WHERE id = ?', (nuts,))
    assert count(conn, 'ingredient_category') == 2


def test_category_with_ingredients_cannot_be_deleted(conn):
    nuts = add_category(conn, 'Nuts')
    add_ingredient(conn, 'Walnut', category_id=nuts)
    rejects(conn, 'DELETE FROM ingredient_category WHERE id = ?', (nuts,))
    assert conn.execute("SELECT category_id FROM ingredient WHERE name_key = 'walnut'").fetchone()[0] == nuts


def test_ingredient_must_point_at_an_existing_category(conn):
    with pytest.raises(sqlite3.IntegrityError):
        add_ingredient(conn, 'Walnut', category_id=new_id())


def test_density_must_be_positive(conn):
    with pytest.raises(sqlite3.IntegrityError):
        add_ingredient(conn, 'Honey', density_g_per_ml=0)


@pytest.mark.parametrize('size', ['xs', 'medium', 'M', ''])
def test_item_size_outside_the_set_is_rejected_everywhere(conn, size):
    with pytest.raises(sqlite3.IntegrityError):
        add_ingredient(conn, 'Egg', default_item_size=size)
    egg = add_ingredient(conn, 'Egg')
    rejects(conn, 'INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g) VALUES (?, ?, 50)', (egg, size))
    rid = add_recipe(conn)
    with pytest.raises(sqlite3.IntegrityError):
        add_line(conn, rid, ingredient_id=egg, quantity=2, item_size=size)


def test_every_domain_item_size_is_accepted(conn):
    egg = add_ingredient(conn, 'Egg', default_item_size=ItemSize.L.value)
    for weight, size in enumerate(ItemSize, start=40):
        conn.execute(
            'INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g, source) VALUES (?, ?, ?, ?)',
            (egg, size.value, weight, 'invented'),
        )
    stored = {r[0] for r in conn.execute('SELECT size FROM ingredient_item_weight')}
    assert stored == {'each', 's', 'm', 'l', 'xl'} == {s.value for s in ItemSize}


def test_one_weight_per_ingredient_and_size(conn):
    egg = add_ingredient(conn, 'Egg')
    conn.execute("INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g) VALUES (?, 'm', 53)", (egg,))
    rejects(conn, "INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g) VALUES (?, 'm', 58)", (egg,))


def test_item_weight_must_be_positive(conn):
    egg = add_ingredient(conn, 'Egg')
    rejects(conn, "INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g) VALUES (?, 'm', 0)", (egg,))


def test_item_weights_aliases_and_flags_cascade_with_their_ingredient(conn):
    conn.execute("INSERT INTO flag (key, label) VALUES ('animal_derived', 'Animal derived')")
    egg = add_ingredient(conn, 'Egg')
    butter = add_ingredient(conn, 'Butter')
    for ing in (egg, butter):
        conn.execute(
            "INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g) VALUES (?, 'each', 50)", (ing,)
        )
        conn.execute(
            "INSERT INTO ingredient_flag (ingredient_id, flag, value) VALUES (?, 'animal_derived', 'yes')", (ing,)
        )
    conn.execute(
        "INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES ('hen egg', 'Hen egg', ?)", (egg,)
    )

    conn.execute('DELETE FROM ingredient WHERE id = ?', (egg,))

    assert count(conn, 'ingredient') == 1
    assert count(conn, 'ingredient_item_weight') == 1
    assert count(conn, 'ingredient_flag') == 1
    assert count(conn, 'ingredient_alias') == 0
    assert count(conn, 'flag') == 1  # the flag definition itself stays


def test_duplicate_alias_key_is_rejected(conn):
    egg = add_ingredient(conn, 'Egg')
    conn.execute(
        "INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES ('hen egg', 'Hen egg', ?)", (egg,)
    )
    rejects(
        conn, "INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES ('hen egg', 'HEN EGG', ?)", (egg,)
    )


@pytest.mark.parametrize('value', ['maybe', 'unknown', '', 'YES'])
def test_flag_value_other_than_yes_or_no_is_rejected(conn, value):
    conn.execute("INSERT INTO flag (key, label) VALUES ('contains_gluten', 'Contains gluten')")
    flour = add_ingredient(conn, 'Wheat flour')
    rejects(
        conn,
        "INSERT INTO ingredient_flag (ingredient_id, flag, value) VALUES (?, 'contains_gluten', ?)",
        (flour, value),
    )


def test_flag_must_be_defined(conn):
    flour = add_ingredient(conn, 'Wheat flour')
    rejects(
        conn, "INSERT INTO ingredient_flag (ingredient_id, flag, value) VALUES (?, 'contains_gluten', 'yes')", (flour,)
    )


def test_flag_in_use_cannot_be_deleted(conn):
    conn.execute("INSERT INTO flag (key, label) VALUES ('contains_gluten', 'Contains gluten')")
    flour = add_ingredient(conn, 'Wheat flour')
    conn.execute(
        "INSERT INTO ingredient_flag (ingredient_id, flag, value) VALUES (?, 'contains_gluten', 'yes')", (flour,)
    )
    rejects(conn, "DELETE FROM flag WHERE key = 'contains_gluten'")


@pytest.mark.parametrize('key', ['Contains_gluten', 'contains-gluten', '_gluten', 'gluten 2', ''])
def test_flag_key_must_be_lowercase_snake_case(conn, key):
    rejects(conn, "INSERT INTO flag (key, label) VALUES (?, 'Some flag')", (key,))


def test_new_flag_reads_unknown_for_existing_ingredients(conn):
    flour = add_ingredient(conn, 'Wheat flour')
    conn.execute("INSERT INTO flag (key, label) VALUES ('contains_gluten', 'Contains gluten')")
    # No row is the only representation of unknown: adding a flag does not invent a value.
    assert conn.execute('SELECT count(*) FROM ingredient_flag WHERE ingredient_id = ?', (flour,)).fetchone()[0] == 0


# ---- tags ----


def test_tag_kind_must_exist(conn):
    with pytest.raises(sqlite3.IntegrityError):
        add_tag(conn, 'Vegan', kind='diet')


def test_tag_kind_in_use_cannot_be_deleted(conn):
    add_tag(conn, 'Dessert', kind='type')
    rejects(conn, "DELETE FROM tag_kind WHERE key = 'type'")


def test_deleting_a_tag_removes_its_recipe_links(conn):
    rid = add_recipe(conn)
    dessert, baking = add_tag(conn, 'Dessert'), add_tag(conn, 'Baking', kind='other')
    conn.execute('INSERT INTO recipe_tag (recipe_id, tag_id) VALUES (?, ?)', (rid, dessert))
    conn.execute('INSERT INTO recipe_tag (recipe_id, tag_id) VALUES (?, ?)', (rid, baking))
    conn.execute('DELETE FROM tag WHERE id = ?', (dessert,))
    assert [r[0] for r in conn.execute('SELECT tag_id FROM recipe_tag')] == [baking]
    assert count(conn, 'recipe') == 1


def test_recipe_tag_link_is_unique(conn):
    rid, tid = add_recipe(conn), add_tag(conn)
    conn.execute('INSERT INTO recipe_tag (recipe_id, tag_id) VALUES (?, ?)', (rid, tid))
    rejects(conn, 'INSERT INTO recipe_tag (recipe_id, tag_id) VALUES (?, ?)', (rid, tid))


# ---- ingredient lines ----


def test_line_with_neither_ingredient_nor_sub_recipe_is_rejected(conn):
    rid = add_recipe(conn)
    with pytest.raises(sqlite3.IntegrityError):
        add_line(conn, rid)


def test_line_with_both_ingredient_and_sub_recipe_is_rejected(conn):
    pound_cake = add_recipe(conn, 'Pound cake')
    layer_cake = add_recipe(conn, 'Layer cake')
    butter = add_ingredient(conn, 'Butter')
    with pytest.raises(sqlite3.IntegrityError):
        add_line(conn, layer_cake, ingredient_id=butter, sub_recipe_id=pound_cake)


def test_line_may_use_a_sub_recipe(conn):
    pound_cake = add_recipe(conn, 'Pound cake', yield_quantity=1, yield_unit='kg')
    layer_cake = add_recipe(conn, 'Layer cake')
    add_line(conn, layer_cake, sub_recipe_id=pound_cake, quantity_text='2', quantity=2, unit='x')
    assert count(conn, 'ingredient_line') == 1


def test_recipe_cannot_be_its_own_sub_recipe(conn):
    rid = add_recipe(conn)
    with pytest.raises(sqlite3.IntegrityError):
        add_line(conn, rid, sub_recipe_id=rid, quantity=1, unit='x')


def test_two_lines_cannot_share_a_position(conn):
    rid, butter, sugar = add_recipe(conn), add_ingredient(conn, 'Butter'), add_ingredient(conn, 'Sugar')
    add_line(conn, rid, 1, ingredient_id=butter)
    with pytest.raises(sqlite3.IntegrityError):
        add_line(conn, rid, 1, ingredient_id=sugar)
    add_line(conn, add_recipe(conn, 'Shortbread'), 1, ingredient_id=sugar)  # same position, other recipe: fine


def test_normalised_quantity_without_unit_is_rejected(conn):
    rid, butter = add_recipe(conn), add_ingredient(conn, 'Butter')
    with pytest.raises(sqlite3.IntegrityError):
        add_line(conn, rid, ingredient_id=butter, quantity=250, unit='g', normalised_quantity=250)


def test_normalised_unit_must_be_grams_or_millilitres(conn):
    rid, butter = add_recipe(conn), add_ingredient(conn, 'Butter')
    with pytest.raises(sqlite3.IntegrityError):
        add_line(conn, rid, ingredient_id=butter, quantity=1, unit='cup', normalised_quantity=1, normalised_unit='cup')


def test_normalised_quantity_needs_a_quantity(conn):
    rid, butter = add_recipe(conn), add_ingredient(conn, 'Butter')
    with pytest.raises(sqlite3.IntegrityError):
        add_line(conn, rid, ingredient_id=butter, quantity_text='a knob', normalised_quantity=15, normalised_unit='g')


def test_line_quantity_must_be_positive(conn):
    rid, butter = add_recipe(conn), add_ingredient(conn, 'Butter')
    with pytest.raises(sqlite3.IntegrityError):
        add_line(conn, rid, ingredient_id=butter, quantity=0, unit='g')


def test_range_and_counted_lines_store(conn):
    rid, butter, egg = add_recipe(conn), add_ingredient(conn, 'Butter'), add_ingredient(conn, 'Egg')
    # A range keeps its text and stores the high end; a counted item stays a plain count.
    add_line(
        conn, rid, 1, ingredient_id=butter, quantity_text='200–250', quantity=250, unit='g',
        normalised_quantity=250, normalised_unit='g',
    )  # fmt: skip
    add_line(conn, rid, 2, ingredient_id=egg, quantity_text='3', quantity=3, item_size='l')
    rows = conn.execute(
        'SELECT quantity_text, quantity, unit, item_size, normalised_quantity, normalised_unit, optional '
        'FROM ingredient_line ORDER BY position'
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        ('200–250', 250.0, 'g', None, 250.0, 'g', 0),
        ('3', 3.0, None, 'l', None, None, 0),
    ]


def test_item_size_on_a_sub_recipe_line_is_rejected(conn):
    pound_cake, layer_cake = add_recipe(conn, 'Pound cake'), add_recipe(conn, 'Layer cake')
    with pytest.raises(sqlite3.IntegrityError):
        add_line(conn, layer_cake, sub_recipe_id=pound_cake, quantity=1, unit='x', item_size='m')


def test_optional_is_a_boolean(conn):
    rid, butter = add_recipe(conn), add_ingredient(conn, 'Butter')
    with pytest.raises(sqlite3.IntegrityError):
        add_line(conn, rid, ingredient_id=butter, optional=2)


def test_ingredient_in_use_cannot_be_deleted(conn):
    rid, butter = add_recipe(conn), add_ingredient(conn, 'Butter')
    add_line(conn, rid, ingredient_id=butter)
    rejects(conn, 'DELETE FROM ingredient WHERE id = ?', (butter,))
    assert count(conn, 'ingredient') == 1


def test_unused_ingredient_can_be_deleted(conn):
    butter = add_ingredient(conn, 'Butter')
    conn.execute('DELETE FROM ingredient WHERE id = ?', (butter,))
    assert count(conn, 'ingredient') == 0


def test_recipe_used_as_a_sub_recipe_cannot_be_deleted(conn):
    pound_cake = add_recipe(conn, 'Pound cake')
    layer_cake = add_recipe(conn, 'Layer cake')
    add_line(conn, layer_cake, sub_recipe_id=pound_cake, quantity=2, unit='x')
    rejects(conn, 'DELETE FROM recipe WHERE id = ?', (pound_cake,))
    assert count(conn, 'recipe') == 2


# ---- steps and step inputs ----


def test_temperature_needs_a_unit_of_c_or_f(conn):
    rid = add_recipe(conn)
    with pytest.raises(sqlite3.IntegrityError):
        add_step(conn, rid, temperature=180)
    with pytest.raises(sqlite3.IntegrityError):
        add_step(conn, rid, temperature=180, temperature_unit='K')
    with pytest.raises(sqlite3.IntegrityError):
        add_step(conn, rid, temperature_unit='C')
    add_step(conn, rid, text='Bake.', temperature=180, temperature_unit='C', duration_s=3000)


def test_step_text_must_not_be_blank(conn):
    rid = add_recipe(conn)
    with pytest.raises(sqlite3.IntegrityError):
        add_step(conn, rid, text='  ')


def test_two_steps_cannot_share_a_position(conn):
    rid = add_recipe(conn)
    add_step(conn, rid, 1)
    with pytest.raises(sqlite3.IntegrityError):
        add_step(conn, rid, 1, text='Fold in the flour.')


def test_step_may_take_lines_and_earlier_steps_as_inputs(conn):
    rid, butter, sugar = add_recipe(conn), add_ingredient(conn, 'Butter'), add_ingredient(conn, 'Sugar')
    l1, l2 = add_line(conn, rid, 1, ingredient_id=butter), add_line(conn, rid, 2, ingredient_id=sugar)
    s1 = add_step(conn, rid, 1)
    s2 = add_step(conn, rid, 2, text='Bake.')
    add_input(conn, rid, s1, line_id=l1)
    add_input(conn, rid, s1, line_id=l2)
    add_input(conn, rid, s2, from_step_id=s1)
    assert count(conn, 'step_input') == 3


def test_step_input_with_both_line_and_step_is_rejected(conn):
    rid, butter = add_recipe(conn), add_ingredient(conn, 'Butter')
    line = add_line(conn, rid, ingredient_id=butter)
    s1, s2 = add_step(conn, rid, 1), add_step(conn, rid, 2, text='Bake.')
    with pytest.raises(sqlite3.IntegrityError):
        add_input(conn, rid, s2, line_id=line, from_step_id=s1)


def test_step_input_with_neither_line_nor_step_is_rejected(conn):
    rid = add_recipe(conn)
    step = add_step(conn, rid)
    with pytest.raises(sqlite3.IntegrityError):
        add_input(conn, rid, step)


def test_step_input_pointing_at_a_line_of_another_recipe_is_rejected(conn):
    cake, shortbread, butter = add_recipe(conn, 'Pound cake'), add_recipe(conn, 'Shortbread'), add_ingredient(conn)
    other_line = add_line(conn, shortbread, ingredient_id=butter)
    step = add_step(conn, cake)
    with pytest.raises(sqlite3.IntegrityError):
        add_input(conn, cake, step, line_id=other_line)
    # Nor can the row claim the other recipe: then the step is the one that does not match.
    with pytest.raises(sqlite3.IntegrityError):
        add_input(conn, shortbread, step, line_id=other_line)


def test_step_input_pointing_at_a_step_of_another_recipe_is_rejected(conn):
    cake, shortbread = add_recipe(conn, 'Pound cake'), add_recipe(conn, 'Shortbread')
    other_step = add_step(conn, shortbread)
    step = add_step(conn, cake)
    with pytest.raises(sqlite3.IntegrityError):
        add_input(conn, cake, step, from_step_id=other_step)


def test_step_cannot_take_itself_as_input(conn):
    rid = add_recipe(conn)
    step = add_step(conn, rid)
    with pytest.raises(sqlite3.IntegrityError):
        add_input(conn, rid, step, from_step_id=step)


def test_duplicate_step_input_is_rejected(conn):
    rid, butter = add_recipe(conn), add_ingredient(conn, 'Butter')
    line = add_line(conn, rid, ingredient_id=butter)
    s1, s2 = add_step(conn, rid, 1), add_step(conn, rid, 2, text='Bake.')
    add_input(conn, rid, s1, line_id=line)
    with pytest.raises(sqlite3.IntegrityError):
        add_input(conn, rid, s1, line_id=line)
    add_input(conn, rid, s2, from_step_id=s1)
    with pytest.raises(sqlite3.IntegrityError):
        add_input(conn, rid, s2, from_step_id=s1)


def test_deleting_a_line_or_step_drops_inputs_pointing_at_it(conn):
    rid, butter = add_recipe(conn), add_ingredient(conn, 'Butter')
    line = add_line(conn, rid, ingredient_id=butter)
    s1, s2, s3 = add_step(conn, rid, 1), add_step(conn, rid, 2, text='Chill.'), add_step(conn, rid, 3, text='Bake.')
    add_input(conn, rid, s1, line_id=line)
    add_input(conn, rid, s3, from_step_id=s2)
    add_input(conn, rid, s3, from_step_id=s1)

    conn.execute('DELETE FROM ingredient_line WHERE id = ?', (line,))
    conn.execute('DELETE FROM step WHERE id = ?', (s2,))

    rows = conn.execute('SELECT step_id, line_id, from_step_id FROM step_input').fetchall()
    assert [tuple(r) for r in rows] == [(s3, None, s1)]
    assert count(conn, 'step') == 2


# ---- deleting a recipe ----


def test_deleting_a_recipe_cascades_to_everything_it_owns(conn):
    butter, sugar = add_ingredient(conn, 'Butter'), add_ingredient(conn, 'Sugar')
    dessert = add_tag(conn, 'Dessert')

    def build(title):
        rid = add_recipe(conn, title)
        l1, l2 = add_line(conn, rid, 1, ingredient_id=butter), add_line(conn, rid, 2, ingredient_id=sugar)
        s1, s2 = add_step(conn, rid, 1), add_step(conn, rid, 2, text='Bake.')
        add_input(conn, rid, s1, line_id=l1)
        add_input(conn, rid, s1, line_id=l2)
        add_input(conn, rid, s2, from_step_id=s1)
        conn.execute('INSERT INTO recipe_tag (recipe_id, tag_id) VALUES (?, ?)', (rid, dessert))
        return rid

    cake, shortbread = build('Pound cake'), build('Shortbread')
    before = {t: count(conn, t) for t in ('recipe', 'ingredient_line', 'step', 'step_input', 'recipe_tag')}
    assert before == {'recipe': 2, 'ingredient_line': 4, 'step': 4, 'step_input': 6, 'recipe_tag': 2}

    conn.execute('DELETE FROM recipe WHERE id = ?', (cake,))

    after = {t: count(conn, t) for t in before}
    assert after == {'recipe': 1, 'ingredient_line': 2, 'step': 2, 'step_input': 3, 'recipe_tag': 1}
    assert {r[0] for r in conn.execute('SELECT recipe_id FROM ingredient_line')} == {shortbread}
    assert {r[0] for r in conn.execute('SELECT recipe_id FROM step_input')} == {shortbread}
    # The shared catalogue is untouched.
    assert (count(conn, 'ingredient'), count(conn, 'tag')) == (2, 1)


# ---- amendment: leavening and tin size (latest comment on #14) ----


def test_ingredient_is_not_a_leavening_by_default(conn):
    flour = add_ingredient(conn, 'Wheat flour')
    assert conn.execute('SELECT leavening FROM ingredient WHERE id = ?', (flour,)).fetchone()[0] == 0


def test_ingredient_may_be_a_leavening(conn):
    soda = add_ingredient(conn, 'Baking soda', leavening=1)
    assert conn.execute('SELECT leavening FROM ingredient WHERE id = ?', (soda,)).fetchone()[0] == 1


@pytest.mark.parametrize('value', [2, -1, None])
def test_leavening_is_a_boolean(conn, value):
    with pytest.raises(sqlite3.IntegrityError):
        add_ingredient(conn, 'Baking powder', leavening=value)


@pytest.mark.parametrize('tin_size', ['', '   '])
def test_blank_tin_size_is_rejected(conn, tin_size):
    with pytest.raises(sqlite3.IntegrityError):
        add_recipe(conn, tin_size=tin_size)


def test_tin_size_is_optional_free_text(conn):
    plain = add_recipe(conn, 'Shortbread')
    round_tin = add_recipe(conn, 'Pound cake', tin_size='23 cm round')
    rows = dict(conn.execute('SELECT id, tin_size FROM recipe').fetchall())
    assert rows == {plain: None, round_tin: '23 cm round'}


# ---- constraints the first review found untested ----


def test_deleting_a_step_drops_its_own_inputs(conn):
    rid, butter, sugar = add_recipe(conn), add_ingredient(conn, 'Butter'), add_ingredient(conn, 'Sugar')
    l1, l2 = add_line(conn, rid, 1, ingredient_id=butter), add_line(conn, rid, 2, ingredient_id=sugar)
    s1, s2, s3 = add_step(conn, rid, 1), add_step(conn, rid, 2, text='Chill.'), add_step(conn, rid, 3, text='Bake.')
    add_input(conn, rid, s1, line_id=l1)
    add_input(conn, rid, s2, line_id=l2)
    add_input(conn, rid, s2, from_step_id=s1)
    add_input(conn, rid, s3, from_step_id=s1)

    # s2 takes inputs but nothing takes s2 as input: only the step_id foreign key can remove its rows.
    conn.execute('DELETE FROM step WHERE id = ?', (s2,))

    rows = conn.execute('SELECT step_id, line_id, from_step_id FROM step_input').fetchall()
    assert sorted(tuple(r) for r in rows) == sorted([(s1, l1, None), (s3, None, s1)])
    assert count(conn, 'ingredient_line') == 2  # the lines themselves stay


def test_blank_yield_label_is_rejected(conn):
    rejects(conn, "INSERT INTO recipe (id, title, yield_label) VALUES (?, 'Pound cake', '  ')", (new_id(),))


def test_negative_total_time_is_rejected(conn):
    rejects(conn, "INSERT INTO recipe (id, title, total_time_s) VALUES (?, 'Pound cake', -1)", (new_id(),))


@pytest.mark.parametrize('table', ['ingredient', 'ingredient_category'])
@pytest.mark.parametrize('name', ['', '   '])
def test_blank_catalogue_name_is_rejected(conn, table, name):
    rejects(conn, f'INSERT INTO {table} (id, name, name_key) VALUES (?, ?, ?)', (new_id(), name, f'key {table}'))


@pytest.mark.parametrize('name', ['', '   '])
def test_blank_tag_name_is_rejected(conn, name):
    rejects(conn, "INSERT INTO tag (id, name, name_key, kind) VALUES (?, ?, 'blank', 'type')", (new_id(), name))


def test_blank_alias_is_rejected(conn):
    egg = add_ingredient(conn, 'Egg')
    rejects(conn, "INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES ('blank', '  ', ?)", (egg,))


def test_negative_step_duration_is_rejected(conn):
    rid = add_recipe(conn)
    with pytest.raises(sqlite3.IntegrityError):
        add_step(conn, rid, duration_s=-1)


def test_negative_normalised_quantity_is_rejected(conn):
    rid, butter = add_recipe(conn), add_ingredient(conn, 'Butter')
    with pytest.raises(sqlite3.IntegrityError):
        add_line(conn, rid, ingredient_id=butter, quantity=1, unit='g', normalised_quantity=-1, normalised_unit='g')


def _insert_with_id(conn, table: str, row_id: str) -> None:
    """Insert one otherwise-valid row into `table` with the given id."""
    if table == 'recipe':
        conn.execute("INSERT INTO recipe (id, title) VALUES (?, 'Pound cake')", (row_id,))
    elif table in ('ingredient', 'ingredient_category'):
        conn.execute(f"INSERT INTO {table} (id, name, name_key) VALUES (?, 'Nuts', 'nuts')", (row_id,))
    elif table == 'tag':
        conn.execute("INSERT INTO tag (id, name, name_key, kind) VALUES (?, 'Dessert', 'dessert', 'type')", (row_id,))
    elif table == 'ingredient_line':
        rid, butter = add_recipe(conn), add_ingredient(conn, 'Butter')
        conn.execute(
            'INSERT INTO ingredient_line (id, recipe_id, position, ingredient_id) VALUES (?, ?, 1, ?)',
            (row_id, rid, butter),
        )
    elif table == 'step':
        rid = add_recipe(conn)
        conn.execute("INSERT INTO step (id, recipe_id, position, text) VALUES (?, ?, 1, 'Bake.')", (row_id, rid))
    else:
        raise AssertionError(table)


UUID_TABLES = ['recipe', 'ingredient_category', 'ingredient', 'tag', 'ingredient_line', 'step']


@pytest.mark.parametrize('table', UUID_TABLES)
@pytest.mark.parametrize('bad_id', BAD_IDS)
def test_every_uuid_id_must_be_36_characters(conn, table, bad_id):
    with pytest.raises(sqlite3.IntegrityError):
        _insert_with_id(conn, table, bad_id)


@pytest.mark.parametrize('table', UUID_TABLES)
def test_every_uuid_table_accepts_a_uuid(conn, table):
    _insert_with_id(conn, table, new_id())
    assert count(conn, table) == 1


# ---- amendment: blank name keys, lowercase ids, NO ACTION (latest comment on #14) ----

# SQLite's trim() strips ASCII spaces only, so these pass `trim(name) <> ''`; their name key is ''.
INVISIBLE_NAMES = ['\t', '\n', ' \t\n ', '\u00a0', '\u200b']


@pytest.mark.parametrize('name', INVISIBLE_NAMES)
def test_name_with_an_empty_name_key_is_rejected_on_every_named_table(conn, name):
    assert name_key(name) == ''
    with pytest.raises(sqlite3.IntegrityError):
        add_ingredient(conn, name)
    with pytest.raises(sqlite3.IntegrityError):
        add_category(conn, name)
    with pytest.raises(sqlite3.IntegrityError):
        add_tag(conn, name)
    egg = add_ingredient(conn, 'Egg')
    rejects(
        conn,
        'INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES (?, ?, ?)',
        (name_key(name), name, egg),
    )
    assert count(conn, 'ingredient') == 1
    assert count(conn, 'ingredient_category') + count(conn, 'tag') + count(conn, 'ingredient_alias') == 0


@pytest.mark.parametrize('table', UUID_TABLES)
def test_uppercase_uuid_id_is_rejected(conn, table):
    with pytest.raises(sqlite3.IntegrityError):
        _insert_with_id(conn, table, str(uuid.uuid4()).upper())


def test_generated_ids_are_lowercase_and_accepted(conn):
    # str(uuid4()) is lowercase; the schema relies on that so one id has only one spelling.
    rid = new_id()
    assert rid == rid.lower() and len(rid) == 36
    add_recipe(conn, id=rid)
    assert conn.execute('SELECT id FROM recipe').fetchone()[0] == rid


def test_deleting_a_recipe_together_with_the_recipe_that_uses_it_succeeds(conn):
    pound_cake = add_recipe(conn, 'Pound cake')
    layer_cake = add_recipe(conn, 'Layer cake')
    butter = add_ingredient(conn, 'Butter')
    add_line(conn, pound_cake, 1, ingredient_id=butter, quantity=250, unit='g')
    add_line(conn, layer_cake, 1, sub_recipe_id=pound_cake, quantity=2, unit='x')

    # One statement (as a wipe-and-restore import would issue): by its end nothing points at the
    # pound cake any more, so NO ACTION lets it through where RESTRICT would refuse mid-statement.
    conn.execute('DELETE FROM recipe WHERE id IN (?, ?)', (pound_cake, layer_cake))

    assert count(conn, 'recipe') == 0
    assert count(conn, 'ingredient_line') == 0
    assert count(conn, 'ingredient') == 1


def test_deleting_a_category_together_with_its_child_succeeds(conn):
    nuts = add_category(conn, 'Nuts')
    add_category(conn, 'Tree nuts', parent_id=nuts)
    conn.execute('DELETE FROM ingredient_category')
    assert count(conn, 'ingredient_category') == 0
