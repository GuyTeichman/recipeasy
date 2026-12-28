"""Resolved-recipe rows (#33) and manual tag inheritance (#34), kept current by every save.

State is built through the repositories' own operations (create ingredients, create the bases, add a
variant, edit a base) on a really migrated database, using an invented layer cake of 2x pound cake and
1x buttercream. Expected values are worked out by hand in comments, not read from the code.
"""

import json
from collections.abc import Callable
from dataclasses import replace

import pytest
from cpu_time import cpu_time_under
from helpers import new_id

from recipeasy.domain.catalogue import Ingredient, Tag
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.patch import AddTag, RemoveTag, RescaleLine, SetMeta
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, resolved
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import tags as tags_repo
from recipeasy.repositories import variants as variant_repo


def add_ingredient(conn, name) -> Ingredient:
    """The ingredient of this name: the seeded catalogue's, if it has one, else a new one."""
    return catalogue.find_ingredient(conn, name) or catalogue.create_ingredient(conn, Ingredient(new_id(), name))


def grams(quantity, ingredient: Ingredient, **fields) -> IngredientLine:
    return IngredientLine(
        id=new_id(),
        position=0,
        quantity_text=f'{quantity} g',
        quantity=quantity,
        unit='g',
        ingredient_id=ingredient.id,
        **fields,
    )


def batches(count, sub: Recipe, **fields) -> IngredientLine:
    return IngredientLine(
        id=new_id(), position=0, quantity_text=f'{count}', quantity=count, unit='x', sub_recipe_id=sub.id, **fields
    )


def create(conn, title, lines=(), **fields) -> Recipe:
    recipe = Recipe(id=new_id(), title=title, lines=tuple(lines), **fields)
    return recipe_repo.create_recipe(conn, recipe, minted_ids={item.id for item in recipe.lines})


def update(conn, recipe: Recipe, **changes) -> Recipe:
    edited = replace(recipe, **changes)
    stored_ids = {line.id for line in recipe.lines} | {step.id for step in recipe.steps}
    minted = {line.id for line in edited.lines} - stored_ids
    return recipe_repo.update_recipe(conn, edited, minted_ids=minted).recipe


def create_variant(conn, base: Recipe, name, operations=()) -> Variant:
    return variant_repo.create_variant(
        conn, Variant(id=new_id(), base_recipe_id=base.id, name=name, operations=tuple(operations))
    )


def tag(name, kind) -> Tag:
    return Tag(new_id(), name, kind)


def rows(conn) -> dict[tuple[str, str | None], dict]:
    """Every resolved row by (recipe id, variant id), with its ingredients and tag names."""
    found = {}
    for row in conn.execute('SELECT * FROM resolved_recipe'):
        ingredients = conn.execute(
            'SELECT ingredient_id, optional FROM resolved_ingredient WHERE resolved_id = ?', (row['id'],)
        ).fetchall()
        tags = conn.execute(
            'SELECT t.name FROM resolved_tag r JOIN tag t ON t.id = r.tag_id WHERE r.resolved_id = ?', (row['id'],)
        ).fetchall()
        found[(row['recipe_id'], row['variant_id'])] = {
            'title': row['title'],
            'variant_name': row['variant_name'],
            'work_time_s': row['work_time_s'],
            'total_time_s': row['total_time_s'],
            'complexity': row['complexity'],
            'derived_tags_hidden': row['derived_tags_hidden'],
            'problem': row['problem'],
            'ingredients': {i['ingredient_id']: bool(i['optional']) for i in ingredients},
            'tags': {t['name'] for t in tags},
        }
    return found


class Bakery:
    """A stored pound cake, buttercream and layer cake (2x pound cake + 1x buttercream)."""

    def __init__(self, conn):
        self.flour = add_ingredient(conn, 'Flour')
        self.butter = add_ingredient(conn, 'Butter')
        self.sugar = add_ingredient(conn, 'Rock sugar')
        self.icing = add_ingredient(conn, 'Icing sugar')
        self.hazelnut = add_ingredient(conn, 'Toasted hazelnuts')
        self.cake_tag, self.birthday = tag('Cake', 'type'), tag('Birthday', 'occasion')
        self.pound = create(
            conn,
            'Pound cake',
            [grams(225, self.flour), grams(225, self.butter), grams(225, self.sugar)],
            work_time_s=1200,
            total_time_s=4800,
            complexity=3,
            tags=(self.cake_tag,),
        )
        self.cream = create(
            conn, 'Buttercream', [grams(250, self.butter), grams(500, self.icing)], tags=(tag('Frosting', 'type'),)
        )
        self.cake = create(
            conn,
            'Layer cake',
            [batches(2, self.pound), batches(1, self.cream)],
            work_time_s=1800,
            total_time_s=9000,
            complexity=6,
            tags=(self.cake_tag, self.birthday),
        )


@pytest.fixture
def bakery(conn) -> Bakery:
    return Bakery(conn)


# ---- the rows ----


def test_each_base_gets_a_row_with_its_own_times_and_flattened_ingredients(conn, bakery):
    found = rows(conn)
    assert set(found) == {(bakery.pound.id, None), (bakery.cream.id, None), (bakery.cake.id, None)}
    cake = found[(bakery.cake.id, None)]
    # The layer cake's own times (decision 5), not 2x pound cake's plus the buttercream's.
    assert (cake['title'], cake['variant_name'], cake['work_time_s'], cake['total_time_s'], cake['complexity']) == (
        'Layer cake',
        None,
        1800,
        9000,
        6,
    )
    assert (cake['derived_tags_hidden'], cake['problem']) == (0, None)
    # Pound cake's flour, butter, sugar, then buttercream's butter (once) and icing sugar; none optional.
    b = bakery
    assert cake['ingredients'] == {b.flour.id: False, b.butter.id: False, b.sugar.id: False, b.icing.id: False}
    assert found[(bakery.cream.id, None)]['ingredients'] == {b.butter.id: False, b.icing.id: False}


def test_editing_a_sub_recipe_changes_its_parents_row(conn, bakery):
    # The issue's acceptance test: hazelnuts added to the buttercream reach the layer cake in the same save.
    assert bakery.hazelnut.id not in rows(conn)[(bakery.cake.id, None)]['ingredients']
    update(conn, bakery.cream, lines=(*bakery.cream.lines, grams(50, bakery.hazelnut, optional=True)))
    found = rows(conn)
    assert found[(bakery.cake.id, None)]['ingredients'][bakery.hazelnut.id] is True  # optional in the buttercream
    assert found[(bakery.cream.id, None)]['ingredients'][bakery.hazelnut.id] is True


def test_a_line_under_an_optional_sub_recipe_line_is_optional(conn, bakery):
    garnished = create(conn, 'Plain sponge', [grams(200, bakery.flour), batches(1, bakery.cream, optional=True)])
    b = bakery
    assert rows(conn)[(garnished.id, None)]['ingredients'] == {b.flour.id: False, b.butter.id: True, b.icing.id: True}


def test_a_variant_gets_its_own_row_and_loses_it_when_deleted(conn, bakery):
    # 3 bases + 1 variant = 4 rows.
    variant = create_variant(conn, bakery.cake, 'Quick', [SetMeta(op='set_meta', total_time_s=90 * 60)])
    found = rows(conn)
    assert len(found) == 4
    quick = found[(bakery.cake.id, variant.id)]
    # 90 minutes is 5400 s; the rest is the base's. The base row keeps its own 9000 s.
    assert (quick['title'], quick['variant_name'], quick['work_time_s'], quick['total_time_s']) == (
        'Layer cake',
        'Quick',
        1800,
        5400,
    )
    assert found[(bakery.cake.id, None)]['total_time_s'] == 9000

    variant_repo.delete_variant(conn, variant.id)
    assert set(rows(conn)) == {(bakery.pound.id, None), (bakery.cream.id, None), (bakery.cake.id, None)}


def test_renaming_a_variant_renames_its_row(conn, bakery):
    variant = create_variant(conn, bakery.cake, 'Quick')
    variant_repo.update_variant(conn, replace(variant, name='Speedy'))
    assert rows(conn)[(bakery.cake.id, variant.id)]['variant_name'] == 'Speedy'


def test_deleting_a_recipe_removes_its_row(conn, bakery):
    recipe_repo.delete_recipe(conn, bakery.cake.id)
    assert set(rows(conn)) == {(bakery.pound.id, None), (bakery.cream.id, None)}


def test_a_refused_save_leaves_the_rows_as_they_were(conn, bakery):
    before = rows(conn)
    with pytest.raises(InvalidFieldError):
        # A line naming a variant that does not exist is refused: nothing of the save, rows included, is kept.
        update(conn, bakery.cake, title='Renamed', lines=(batches(2, bakery.pound, sub_recipe_variant_id=new_id()),))
    assert rows(conn) == before


def test_a_variant_needing_review_has_derived_tags_hidden(conn, bakery):
    sugar_line = bakery.pound.lines[2]
    variant = create_variant(
        conn, bakery.pound, 'Less sweet', [RescaleLine(op='rescale_line', line_id=sugar_line.id, factor=0.5)]
    )
    assert rows(conn)[(bakery.pound.id, variant.id)]['derived_tags_hidden'] == 0
    update(conn, bakery.pound, lines=bakery.pound.lines[:2])  # the sugar line is gone: the rescale is stale
    found = rows(conn)
    assert found[(bakery.pound.id, variant.id)]['derived_tags_hidden'] == 1
    assert found[(bakery.pound.id, variant.id)]['problem'] is None
    assert found[(bakery.pound.id, None)]['derived_tags_hidden'] == 0


def test_an_unreadable_variant_keeps_a_row_with_only_its_names(conn, bakery):
    variant = create_variant(conn, bakery.cake, 'From the future', [AddTag(op='add_tag', tag_id=bakery.birthday.id)])
    # As a newer Recipeasy would write it: a patch format this version does not know.
    conn.execute(
        'UPDATE variant SET format_version = 2, operations = ? WHERE id = ?',
        (json.dumps([{'op': 'rename', 'title': 'x'}]), variant.id),
    )
    resolved.rebuild_all(conn)
    row = rows(conn)[(bakery.cake.id, variant.id)]
    assert row == {
        'title': 'Layer cake',
        'variant_name': 'From the future',
        'work_time_s': None,
        'total_time_s': None,
        'complexity': None,
        'derived_tags_hidden': 1,
        'problem': 'unreadable',
        'ingredients': {},
        'tags': set(),
    }


def test_a_tree_beyond_the_depth_limit_keeps_a_row_and_its_save_succeeds(conn, bakery):
    # 18 recipes, each holding the next: resolving the top one enters the 18th with 17 above it, past the limit
    # of 16 levels below the top. The second one down has 16 below it, which is allowed.
    chain = [create(conn, 'Level 17', [grams(10, bakery.sugar)])]
    for level in range(16, -1, -1):
        chain.append(create(conn, f'Level {level}', [batches(1, chain[-1])]))
    found = rows(conn)
    top = found[(chain[-1].id, None)]
    assert (top['title'], top['problem'], top['derived_tags_hidden'], top['ingredients']) == (
        'Level 0',
        'unresolvable',
        1,
        {},
    )
    second = found[(chain[-2].id, None)]
    assert (second['problem'], second['ingredients']) == (None, {bakery.sugar.id: False})


def test_rebuilding_twice_gives_the_same_rows(conn, bakery):
    create_variant(conn, bakery.cake, 'Quick', [SetMeta(op='set_meta', total_time_s=5400)])
    first = rows(conn)
    assert resolved.rebuild_all(conn) == 4
    assert resolved.rebuild_all(conn) == 4
    assert rows(conn) == first
    assert conn.execute('SELECT build_version FROM resolved_meta').fetchone()[0] == resolved.BUILD_VERSION


def marked(conn) -> Callable[[], set[str]]:
    """Mark every stored row by hand; return a function giving the recipes whose base row still has the mark."""
    conn.execute("UPDATE resolved_recipe SET search_steps = 'not rebuilt'")

    def still() -> set[str]:
        rows = conn.execute(
            "SELECT recipe_id FROM resolved_recipe WHERE variant_id IS NULL AND search_steps = 'not rebuilt'"
        )
        return {row[0] for row in rows}

    return still


def test_an_ingredient_save_rebuilds_the_rows_of_the_recipes_using_it(conn, bakery):
    not_rebuilt = marked(conn)
    catalogue.update_ingredient(conn, replace(bakery.icing, aliases=('Confectioners dust',)))
    # The buttercream has icing sugar, and the layer cake has it through the buttercream; the pound cake has none.
    assert not_rebuilt() == {bakery.pound.id}
    found = conn.execute('SELECT search_ingredients FROM resolved_recipe WHERE recipe_id = ?', (bakery.cake.id,))
    assert 'confectioners dust' in found.fetchone()[0]  # search text is normalised


def test_deleting_an_unused_ingredient_rebuilds_no_row(conn, bakery, library_write_guard):
    quince = catalogue.create_ingredient(conn, Ingredient(new_id(), 'Quince'))
    not_rebuilt = marked(conn)
    catalogue.delete_ingredient(conn, quince.id)
    assert not_rebuilt() == {bakery.pound.id, bakery.cream.id, bakery.cake.id}
    library_write_guard.violations.clear()  # the guard sees the rows marked by hand as stale, which they are


# ---- manual tags (#34) ----


def test_a_variant_inherits_its_bases_tags_then_adds_and_removes(conn, bakery):
    picnic = tags_repo.ensure_tag(conn, 'Picnic', 'occasion')
    variant = create_variant(
        conn,
        bakery.cake,
        'Picnic',
        [RemoveTag(op='remove_tag', tag_id=bakery.birthday.id), AddTag(op='add_tag', tag_id=picnic.id)],
    )
    found = rows(conn)
    assert found[(bakery.cake.id, None)]['tags'] == {'Cake', 'Birthday'}
    assert found[(bakery.cake.id, variant.id)]['tags'] == {'Cake', 'Picnic'}
    # The buttercream's Frosting tag does not pass up to the layer cake (decision 4).
    assert found[(bakery.cream.id, None)]['tags'] == {'Frosting'}

    # A tag the base gains later reaches the variant, which does not remove it.
    cake = recipe_repo.get_recipe(conn, bakery.cake.id)
    update(conn, cake, tags=(*cake.tags, tag('Afternoon tea', 'occasion')))
    found = rows(conn)
    assert found[(bakery.cake.id, variant.id)]['tags'] == {'Cake', 'Picnic', 'Afternoon tea'}
    assert found[(bakery.cake.id, None)]['tags'] == {'Cake', 'Birthday', 'Afternoon tea'}


def test_adding_a_tag_the_base_has_changes_nothing(conn, bakery):
    variant = create_variant(conn, bakery.cake, 'Again', [AddTag(op='add_tag', tag_id=bakery.cake_tag.id)])
    assert rows(conn)[(bakery.cake.id, variant.id)]['tags'] == {'Cake', 'Birthday'}


# ---- cost ----


def test_rebuilding_200_recipes_with_variants_reads_no_more_often_than_rebuilding_three(conn, bakery, monkeypatch):
    # Every save rebuilds everything (decision 1), so its cost must not hide a query per recipe. Seeded directly
    # through the repositories with the rebuild switched off, then one full rebuild: 200 recipes, 50 with a variant,
    # half of them assemblies using two of the others.
    def rebuild() -> tuple[int, int]:
        reads = []
        conn.set_trace_callback(lambda sql: reads.append(sql) if sql.lstrip().upper().startswith('SELECT') else None)
        try:
            return resolved.rebuild_all(conn), len(reads)
        finally:
            conn.set_trace_callback(None)

    few, reads_for_few = rebuild()
    assert few == 3
    monkeypatch.setattr(resolved, 'rebuild_all', lambda conn: 0)
    made: list[Recipe] = []
    for n in range(200):
        if n >= 20 and n % 2:
            lines = [batches(1, made[n - 7]), batches(2, made[n - 13]), grams(100, bakery.sugar)]
        else:
            lines = [grams(200, bakery.flour), grams(100, bakery.butter), grams(50, bakery.sugar)]
        made.append(create(conn, f'Sample {n}', lines, tags=(bakery.cake_tag,)))
        if n % 4 == 0:
            create_variant(conn, made[-1], 'Quick', [SetMeta(op='set_meta', total_time_s=600)])
    monkeypatch.undo()
    with cpu_time_under(5):  # and no blow-up in the work between the reads
        count, reads = rebuild()
    assert count == 3 + 200 + 50
    assert reads == reads_for_few
