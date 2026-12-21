"""Migration 0013 (#67, PR 2): regions, recipe.region, regional item weights, and a version-12 upgrade.

Expected weights are worked out by hand from the plan's table (#67), not read back from the migration:
- US, USDA FoodData Central SR Legacy (unchanged from 0003): egg S/M/L/XL 38/44/50/56 g, white L 33 g, yolk L 17 g.
- EU, Reg. (EU) 2023/2465 Art. 5(1) bands in shell, midpoint x 0.88 edible share (SR Legacy 12 % shell refuse):
  M 53-63 g -> 58 x 0.88 = 51.04 -> 51 g; L 63-73 g -> 68 x 0.88 = 59.84 -> 60 g. S and XL are open-ended: no row.
- EU white and yolk, derived from the EU egg with the USDA large proportions (white 33/50, yolk 17/50):
  white L 60 x 33/50 = 39.6 -> 40 g, M 51 x 33/50 = 33.66 -> 34 g; yolk L 60 x 17/50 = 20.4 -> 20 g, M 51 x 17/50 =
  17.34 -> 17 g.

The upgrade's starting state is written with plain SQL, as version 12 wrote it: the repositories now read
columns a version-12 database does not have yet. Only invented sample recipes.
"""

import shutil
import sqlite3
import uuid

import pytest
from before_curated import migrations_before_curated

from recipeasy import db
from recipeasy.domain.catalogue import REGIONS, ItemSize, ItemWeight
from recipeasy.domain.units import UNITS, Dimension
from recipeasy.repositories import catalogue
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.services.library_import import HEBREW_ALIASES_0019, HEBREW_INGREDIENTS_0019

EGG = 'a3a6b963-6907-4629-95a0-320bde2fd067'
WHITE = 'e8683088-8ea9-43c2-8126-c70777236012'
YOLK = '2a3ae74a-bfd0-4927-b3a9-64ab6458da4b'
BUTTER = '0a74503f-86fa-47f7-8a36-a621bb45d106'
L, M, S, XL = ItemSize.L, ItemSize.M, ItemSize.S, ItemSize.XL

US_EGG = 'USDA FoodData Central, SR Legacy FDC ID 171287 (Egg, whole, raw, fresh): '
US_WEIGHTS = {
    (ItemSize.S, 'us'): ItemWeight(38.0, US_EGG + '1 small = 38 g'),
    (ItemSize.M, 'us'): ItemWeight(44.0, US_EGG + '1 medium = 44 g'),
    (ItemSize.L, 'us'): ItemWeight(50.0, US_EGG + '1 large = 50 g'),
    (ItemSize.XL, 'us'): ItemWeight(56.0, US_EGG + '1 extra large = 56 g'),
}


def new_id() -> str:
    return str(uuid.uuid4())


def grams(weights) -> dict:
    return {key: w.weight_g for key, w in weights.items()}


def migrated_to_version_12(tmp_path) -> sqlite3.Connection:
    """A database migrated with only the migrations that had shipped by version 12, seed included."""
    shipped = tmp_path / 'migrations-v12'
    shipped.mkdir()
    for path in sorted(p for p in db.MIGRATIONS_DIR.glob('*.sql') if int(p.name[:4]) <= 12):
        shutil.copy(path, shipped / path.name)
    conn = db.connect(tmp_path / 'v12.db')
    assert db.migrate(conn, shipped) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    return conn


def insert_recipe(conn, title: str) -> str:
    recipe_id = new_id()
    conn.execute('INSERT INTO recipe (id, title) VALUES (?, ?)', (recipe_id, title))
    return recipe_id


def insert_line(conn, recipe_id, position, ingredient_id, quantity, unit, item_size, grams_, unit_out='g') -> str:
    """A line as version 12 stored it, with the grams version 12 worked out (region-free weights only)."""
    line_id = new_id()
    conn.execute(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity_text, quantity, unit, item_size, '
        'normalised_quantity, normalised_unit, ingredient_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (
            line_id,
            recipe_id,
            position,
            f'{quantity:g}',
            quantity,
            unit,
            item_size,
            grams_,
            unit_out if grams_ is not None else None,
            ingredient_id,
        ),
    )
    return line_id


def stored_line(conn, line_id) -> tuple:
    row = conn.execute(
        'SELECT quantity_text, quantity, unit, item_size, normalised_quantity, normalised_unit, ingredient_id '
        'FROM ingredient_line WHERE id = ?',
        (line_id,),
    ).fetchone()
    return tuple(row)


# ---- a fresh database ----


def test_regions_are_us_and_eu_uk_and_match_the_domain(conn):
    rows = conn.execute('SELECT key, label FROM region ORDER BY key').fetchall()
    assert [tuple(r) for r in rows] == [('eu', 'EU/UK'), ('us', 'US')]
    assert {r['key'] for r in rows} == REGIONS


def test_fresh_egg_has_us_sizes_and_eu_medium_and_large(conn):
    egg = catalogue.get_ingredient(conn, EGG)
    assert grams(egg.item_weights) == {
        (S, 'us'): 38.0,
        (M, 'us'): 44.0,
        (L, 'us'): 50.0,
        (XL, 'us'): 56.0,
        (M, 'eu'): 51.0,
        (L, 'eu'): 60.0,
    }
    assert {k: v for k, v in egg.item_weights.items() if k[1] == 'us'} == US_WEIGHTS
    assert egg.default_item_size is L


def test_eu_egg_sources_name_the_regulation_band_and_the_shell_share(conn):
    egg = catalogue.get_ingredient(conn, EGG)
    medium, large = egg.item_weights[M, 'eu'].source, egg.item_weights[L, 'eu'].source
    for source in (medium, large):
        assert 'Regulation (EU) 2023/2465' in source
        assert 'USDA FoodData Central, SR Legacy FDC ID 171287' in source
        assert '12 %' in source
    assert '53 g to under 63 g' in medium and '58 g x 0.88 = 51.04 g, rounded to 51 g' in medium
    assert '63 g to under 73 g' in large and '68 g x 0.88 = 59.84 g, rounded to 60 g' in large


def test_fresh_egg_white_and_yolk_have_a_us_large_and_derived_eu_medium_and_large(conn):
    white, yolk = catalogue.get_ingredient(conn, WHITE), catalogue.get_ingredient(conn, YOLK)
    assert grams(white.item_weights) == {(L, 'us'): 33.0, (L, 'eu'): 40.0, (M, 'eu'): 34.0}
    assert grams(yolk.item_weights) == {(L, 'us'): 17.0, (L, 'eu'): 20.0, (M, 'eu'): 17.0}
    # The method is written in the source: derived, never presented as measured.
    assert 'Derived' in white.item_weights[L, 'eu'].source
    assert '60 g x 33/50 = 39.6 g, rounded to 40 g' in white.item_weights[L, 'eu'].source
    assert '51 g x 33/50 = 33.66 g, rounded to 34 g' in white.item_weights[M, 'eu'].source
    assert '60 g x 17/50 = 20.4 g, rounded to 20 g' in yolk.item_weights[L, 'eu'].source
    assert '51 g x 17/50 = 17.34 g, rounded to 17 g' in yolk.item_weights[M, 'eu'].source


def test_other_seeded_weights_stay_region_free(conn):
    butter = catalogue.get_ingredient(conn, BUTTER)
    assert grams(butter.item_weights) == {(ItemSize.EACH, None): 113.0}


def test_a_size_has_one_region_free_row_and_one_row_per_region(conn):
    ingredient_id = new_id()
    conn.execute("INSERT INTO ingredient (id, name, name_key) VALUES (?, 'Duck egg', 'duck egg')", (ingredient_id,))
    insert = 'INSERT INTO ingredient_item_weight (ingredient_id, size, region, weight_g) VALUES (?, ?, ?, ?)'
    conn.execute(insert, (ingredient_id, 'l', None, 70))
    conn.execute(insert, (ingredient_id, 'l', 'us', 71))
    conn.execute(insert, (ingredient_id, 'l', 'eu', 72))
    # A NULL region is one row too: a second region-free large would make the weight ambiguous.
    with pytest.raises(sqlite3.IntegrityError, match='UNIQUE'):
        conn.execute(insert, (ingredient_id, 'l', None, 73))
    with pytest.raises(sqlite3.IntegrityError, match='UNIQUE'):
        conn.execute(insert, (ingredient_id, 'l', 'eu', 73))
    with pytest.raises(sqlite3.IntegrityError, match='FOREIGN KEY'):
        conn.execute(insert, (ingredient_id, 'm', 'uk', 73))


def test_recipe_region_must_be_a_known_region_and_is_unknown_by_default(conn):
    recipe_id = insert_recipe(conn, 'Plain scones')
    row = conn.execute('SELECT region, region_inferred FROM recipe WHERE id = ?', (recipe_id,)).fetchone()
    assert tuple(row) == (None, 0)
    conn.execute("UPDATE recipe SET region = 'eu', region_inferred = 1 WHERE id = ?", (recipe_id,))
    with pytest.raises(sqlite3.IntegrityError, match='FOREIGN KEY'):
        conn.execute("UPDATE recipe SET region = 'uk' WHERE id = ?", (recipe_id,))
    with pytest.raises(sqlite3.IntegrityError, match='CHECK'):
        conn.execute('UPDATE recipe SET region_inferred = 2 WHERE id = ?', (recipe_id,))


# ---- upgrading a version-12 database ----


def test_0013_upgrades_untouched_seed_rows_to_us_and_adds_eu_rows(tmp_path):
    conn = migrated_to_version_12(tmp_path)
    recipe_id = insert_recipe(conn, 'Sponge fingers')

    assert db.migrate(conn)[:1] == [13]

    assert db.schema_version(conn) == len(db.load_migrations())
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    egg = catalogue.get_ingredient(conn, EGG)
    assert {k: v for k, v in egg.item_weights.items() if k[1] == 'us'} == US_WEIGHTS
    assert grams({k: v for k, v in egg.item_weights.items() if k[1] != 'us'}) == {(M, 'eu'): 51.0, (L, 'eu'): 60.0}
    assert grams(catalogue.get_ingredient(conn, WHITE).item_weights) == {
        (L, 'us'): 33.0,
        (L, 'eu'): 40.0,
        (M, 'eu'): 34.0,
    }
    assert grams(catalogue.get_ingredient(conn, YOLK).item_weights) == {
        (L, 'us'): 17.0,
        (L, 'eu'): 20.0,
        (M, 'eu'): 17.0,
    }
    assert grams(catalogue.get_ingredient(conn, BUTTER).item_weights) == {(ItemSize.EACH, None): 113.0}
    # Existing recipes stay region unknown (decision A), marked as not inferred.
    recipe = recipe_repo.get_recipe(conn, recipe_id)
    assert (recipe.region, recipe.region_inferred) == (None, False)
    conn.close()


def test_0013_clears_grams_only_on_lines_that_count_a_now_regional_size(tmp_path):
    conn = migrated_to_version_12(tmp_path)
    recipe_id = insert_recipe(conn, 'Sponge fingers')
    # Grams as version 12 stored them, from the region-free (then US) weights.
    two_large = insert_line(conn, recipe_id, 0, EGG, 2, None, 'l', 100.0)  # 2 x 50 g
    three_eggs = insert_line(conn, recipe_id, 1, EGG, 3, 'eggs', None, 150.0)  # default size L
    four_whites = insert_line(conn, recipe_id, 2, WHITE, 4, None, None, 132.0)  # 4 x 33 g
    hundred_g = insert_line(conn, recipe_id, 3, EGG, 100, 'g', None, 100.0)
    stick = insert_line(conn, recipe_id, 4, BUTTER, 1, 'stick', None, 113.0)
    cup_egg = insert_line(conn, recipe_id, 5, EGG, 0.5, 'cup', None, 118.29, 'ml')

    db.migrate(conn)

    assert stored_line(conn, two_large) == ('2', 2.0, None, 'l', None, None, EGG)
    assert stored_line(conn, three_eggs) == ('3', 3.0, 'eggs', None, None, None, EGG)
    assert stored_line(conn, four_whites) == ('4', 4.0, None, None, None, None, WHITE)
    assert stored_line(conn, hundred_g) == ('100', 100.0, 'g', None, 100.0, 'g', EGG)
    assert stored_line(conn, stick) == ('1', 1.0, 'stick', None, 113.0, 'g', BUTTER)
    assert stored_line(conn, cup_egg) == ('0.5', 0.5, 'cup', None, 118.29, 'ml', EGG)
    # The repository reads the upgraded lines the same way.
    lines = {line.id: line for line in recipe_repo.get_recipe(conn, recipe_id).lines}
    assert (lines[two_large].normalised_quantity, lines[two_large].normalised_unit) == (None, None)
    assert (lines[stick].normalised_quantity, lines[stick].normalised_unit) == (113.0, 'g')
    conn.close()


def test_0013_keeps_the_users_own_weights_region_free_and_adds_no_eu_row_for_them(tmp_path):
    conn = migrated_to_version_12(tmp_path)
    # Under version 12 the user weighed their own large eggs (52 g), gave egg whites a medium weight of
    # their own, and renamed Egg yolk to Duck egg yolk, keeping its seeded weight.
    conn.execute(
        "UPDATE ingredient_item_weight SET weight_g = 52, source = 'my scale' WHERE ingredient_id = ? AND size = 'l'",
        (EGG,),
    )
    conn.execute(
        "INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g, source) VALUES (?, 'm', 30, 'mine')",
        (WHITE,),
    )
    conn.execute("UPDATE ingredient SET name = 'Duck egg yolk', name_key = 'duck egg yolk' WHERE id = ?", (YOLK,))
    recipe_id = insert_recipe(conn, 'Custard tart')
    two_large = insert_line(conn, recipe_id, 0, EGG, 2, None, 'l', 104.0)  # 2 x the user's 52 g
    two_medium = insert_line(conn, recipe_id, 1, EGG, 2, 'eggs', 'm', 88.0)  # 2 x the seeded 44 g
    two_medium_whites = insert_line(conn, recipe_id, 2, WHITE, 2, None, 'm', 60.0)  # 2 x the user's 30 g

    db.migrate(conn)

    egg = catalogue.get_ingredient(conn, EGG)
    assert egg.item_weights[L, None] == ItemWeight(52.0, 'my scale')
    assert grams(egg.item_weights) == {
        (S, 'us'): 38.0,
        (M, 'us'): 44.0,
        (L, None): 52.0,  # the user's: it holds in every region, and no EU large is added beside it
        (XL, 'us'): 56.0,
        (M, 'eu'): 51.0,
    }
    white = catalogue.get_ingredient(conn, WHITE)
    assert white.item_weights[M, None] == ItemWeight(30.0, 'mine')
    assert grams(white.item_weights) == {(L, 'us'): 33.0, (M, None): 30.0, (L, 'eu'): 40.0}
    # The renamed yolk's seeded weight is still the USDA figure, so it is marked US; it gets no EU rows.
    assert grams(catalogue.get_ingredient(conn, YOLK).item_weights) == {(L, 'us'): 17.0}
    # A region-free weight still holds with the region unknown: those grams stay.
    assert stored_line(conn, two_large) == ('2', 2.0, None, 'l', 104.0, 'g', EGG)
    assert stored_line(conn, two_medium_whites) == ('2', 2.0, None, 'm', 60.0, 'g', WHITE)
    assert stored_line(conn, two_medium) == ('2', 2.0, 'eggs', 'm', None, None, EGG)
    conn.close()


def test_0013_treats_every_count_unit_spelling_as_a_count_and_no_other_unit(tmp_path):
    conn = migrated_to_version_12(tmp_path)
    recipe_id = insert_recipe(conn, 'Unit spellings')
    # The count spellings version 12 knew, pinned: the migration is frozen, while the unit table may grow.
    count_spellings = ['piece', 'pieces', 'pc', 'pcs', 'item', 'items', 'whole', 'clove', 'cloves', 'egg', 'eggs']
    count_spellings += ['stick', 'sticks']
    assert set(count_spellings) <= {
        a for u in UNITS.values() if u.dimension is Dimension.COUNT for a in (u.name, *u.aliases)
    }
    other_spellings = [a for u in UNITS.values() if u.dimension is not Dimension.COUNT for a in (u.name, *u.aliases)]
    # Spelled as typed: case, dots, underscores and spaces are ignored by unit lookup, so here too.
    count_spellings += ['', '  ', 'Eggs', 'PCS.', ' egg ', 'Sticks', 'eggs\xa0', '\tpiece\n']
    counted = [
        insert_line(conn, recipe_id, i, EGG, 1, spelling, None, 50.0) for i, spelling in enumerate(count_spellings)
    ]
    start = len(counted)
    others = [
        insert_line(conn, recipe_id, start + i, EGG, 1, spelling, None, 50.0)
        for i, spelling in enumerate(other_spellings)
    ]
    free_text = insert_line(conn, recipe_id, start + len(others), EGG, 1, 'cartons', None, None)

    db.migrate(conn)

    for line_id, spelling in zip(counted, count_spellings, strict=True):
        assert stored_line(conn, line_id)[4:6] == (None, None), spelling
    for line_id, spelling in zip(others, other_spellings, strict=True):
        assert stored_line(conn, line_id)[4:6] == (50.0, 'g'), spelling
    assert stored_line(conn, free_text)[4:6] == (None, None)
    conn.close()


def test_0013_leaves_ingredients_without_regional_weights_alone(tmp_path):
    conn = migrated_to_version_12(tmp_path)
    quail = new_id()
    conn.execute("INSERT INTO ingredient (id, name, name_key) VALUES (?, 'Quail egg', 'quail egg')", (quail,))
    conn.execute(
        "INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g, source) VALUES (?, 'each', 9, 'mine')",
        (quail,),
    )
    recipe_id = insert_recipe(conn, 'Canapés')
    line = insert_line(conn, recipe_id, 0, quail, 12, None, None, 108.0)

    db.migrate(conn)

    assert dict(catalogue.get_ingredient(conn, quail).item_weights) == {(ItemSize.EACH, None): ItemWeight(9.0, 'mine')}
    assert stored_line(conn, line) == ('12', 12.0, None, None, 108.0, 'g', quail)
    conn.close()


def test_0013_keeps_every_child_row_of_a_populated_version_12_database(tmp_path):
    # The runner migrates with foreign keys off: the weight table rebuild and the recipe columns must neither
    # lose nor orphan a child row, and the runner's foreign_key_check must pass at the end.
    conn = migrated_to_version_12(tmp_path)
    duck = new_id()
    conn.execute("INSERT INTO ingredient (id, name, name_key) VALUES (?, 'Duck egg', 'duck egg')", (duck,))
    conn.execute("INSERT INTO ingredient_alias (alias_key, alias, ingredient_id) VALUES ('duck', 'duck', ?)", (duck,))
    conn.execute(
        "INSERT INTO ingredient_item_weight (ingredient_id, size, weight_g, source) VALUES (?, 'l', 70, 'mine')",
        (duck,),
    )
    # Version 12 already defines the 'egg' flag and seeds Egg's value (0011); keep them if present.
    conn.execute("INSERT OR IGNORE INTO flag (key, label) VALUES ('egg', 'Egg')")
    conn.execute("INSERT OR IGNORE INTO ingredient_flag (ingredient_id, flag, value) VALUES (?, 'egg', 'yes')", (EGG,))
    cake = insert_recipe(conn, 'Sponge')
    custard = insert_recipe(conn, 'Custard')
    eggs = insert_line(conn, cake, 0, EGG, 3, None, 'l', 150.0)
    insert_line(conn, cake, 1, duck, 2, None, 'l', 140.0)
    conn.execute(
        'INSERT INTO ingredient_line (id, recipe_id, position, quantity, unit, sub_recipe_id) '
        "VALUES (?, ?, 2, 1, 'x', ?)",
        (new_id(), cake, custard),
    )
    insert_line(conn, custard, 0, YOLK, 4, None, None, 68.0)
    step = new_id()
    conn.execute("INSERT INTO step (id, recipe_id, position, text) VALUES (?, ?, 0, 'Whisk.')", (step, cake))
    conn.execute(
        'INSERT INTO step_input (recipe_id, step_id, line_id, portion_kind, portion_value) VALUES (?, ?, ?, ?, ?)',
        (cake, step, eggs, 'fraction', 0.5),
    )
    conn.execute(
        "INSERT INTO step_photo (id, step_id, position, path) VALUES (?, ?, 0, 'photos/whisk.jpg')", (new_id(), step)
    )
    tag = new_id()
    conn.execute("INSERT INTO tag (id, name, name_key, kind) VALUES (?, 'Cake', 'cake', 'type')", (tag,))
    conn.execute('INSERT INTO recipe_tag (recipe_id, tag_id) VALUES (?, ?)', (cake, tag))
    conn.execute(
        'INSERT INTO variant (id, base_recipe_id, name, name_key, format_version, operations) '
        "VALUES (?, ?, 'Rich', 'rich', 1, '[]')",
        (new_id(), cake),
    )
    tables = [
        'recipe', 'ingredient', 'ingredient_alias', 'ingredient_flag', 'ingredient_line', 'step', 'step_input',
        'step_photo', 'tag', 'recipe_tag', 'variant', 'ingredient_category',
    ]  # fmt: skip
    before = {table: conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in tables}
    weights_before = conn.execute('SELECT count(*) FROM ingredient_item_weight').fetchone()[0]
    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []

    # Up to before the curated catalogue (#233), whose additions tests/test_curated_migration.py checks.
    assert db.migrate(conn, migrations_before_curated(tmp_path))[:1] == [13]

    assert conn.execute('PRAGMA foreign_key_check').fetchall() == []
    # Later migrations add catalogue rows: 0019 (#181) its ingredients and Hebrew aliases.
    added = {'ingredient': len(HEBREW_INGREDIENTS_0019), 'ingredient_alias': len(HEBREW_ALIASES_0019)}
    after = {table: conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in tables}
    assert after == {table: count + added.get(table, 0) for table, count in before.items()}
    # Every old weight row is kept, plus the six EU rows (egg M and L, white and yolk M and L).
    assert conn.execute('SELECT count(*) FROM ingredient_item_weight').fetchone()[0] == weights_before + 6
    assert dict(catalogue.get_ingredient(conn, duck).item_weights) == {(L, None): ItemWeight(70.0, 'mine')}
    # Deleting an ingredient still cascades to its weights in the rebuilt table.
    conn.execute('DELETE FROM ingredient_line WHERE ingredient_id = ?', (duck,))
    conn.execute('DELETE FROM ingredient WHERE id = ?', (duck,))
    left = conn.execute('SELECT count(*) FROM ingredient_item_weight WHERE ingredient_id = ?', (duck,)).fetchone()
    assert left[0] == 0
    # Today's code reads each recipe's extra yields (#257) and aliases (#268), tables added after the curated catalogue;
    # each adds a table and changes no data, so creating them here leaves what this test checks as the migrations
    # up to 0013 left it.
    conn.executescript((db.MIGRATIONS_DIR / '0027_recipe_extra_yield.sql').read_text(encoding='utf-8'))
    conn.executescript((db.MIGRATIONS_DIR / '0028_recipe_alias.sql').read_text(encoding='utf-8'))
    loaded = recipe_repo.get_recipe(conn, cake)
    assert [line.ingredient_id for line in loaded.lines] == [EGG, None]
    assert (loaded.region, loaded.region_inferred) == (None, False)
    conn.close()
