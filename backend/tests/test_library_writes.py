"""Library writes (#366): one rebuild of the resolved rows per write, of exactly what it can have changed.

State is built through the repositories on a really migrated database, with invented recipes: a shortbread and a
jam, a jam tart using the jam, and a picnic box using the tart. Which rows a write rebuilt is seen by marking every
stored row by hand first: a rebuilt row loses the mark. Expected sets are worked out by hand from who uses whom.
"""

from collections.abc import Callable
from dataclasses import replace

import pytest
from helpers import new_id
from resolved_freshness import assert_fresh

from recipeasy import db
from recipeasy.domain.catalogue import Ingredient, Tag
from recipeasy.domain.errors import IdTakenError
from recipeasy.domain.patch import AddLine, SwitchSubVariant
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, library_writes, lines, resolved, tags
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import variants as variant_repo

MARK = 'not rebuilt'


def grams(quantity, ingredient: Ingredient) -> IngredientLine:
    return IngredientLine(id=new_id(), position=0, quantity=quantity, unit='g', ingredient_id=ingredient.id)


def batches(sub: Recipe) -> IngredientLine:
    return IngredientLine(id=new_id(), position=0, quantity=1, unit='x', sub_recipe_id=sub.id)


def create(conn, title, lines_=()) -> Recipe:
    recipe = Recipe(id=new_id(), title=title, lines=tuple(lines_))
    return recipe_repo.create_recipe(conn, recipe, minted_ids={line.id for line in recipe.lines})


def variant(conn, base: Recipe, name, operations=()) -> Variant:
    return variant_repo.create_variant(
        conn, Variant(id=new_id(), base_recipe_id=base.id, name=name, operations=tuple(operations))
    )


class Pantry:
    """Shortbread (flour); jam (plums) with a 'Spiced' variant; tart (jam); picnic box (tart)."""

    def __init__(self, conn):
        self.flour = catalogue.create_ingredient(conn, Ingredient(new_id(), 'Invented biscuit flour'))
        self.plums = catalogue.create_ingredient(conn, Ingredient(new_id(), 'Invented damson plums'))
        self.shortbread = create(conn, 'Invented shortbread', [grams(200, self.flour)])
        self.jam = create(conn, 'Invented damson jam', [grams(500, self.plums)])
        self.spiced = variant(conn, self.jam, 'Spiced')
        self.tart = create(conn, 'Invented jam tart', [batches(self.jam)])
        self.box = create(conn, 'Invented picnic box', [batches(self.tart)])


@pytest.fixture
def pantry(conn) -> Pantry:
    return Pantry(conn)


def not_rebuilt(conn) -> Callable[[], set[tuple[str, str | None]]]:
    """Mark every stored row; return what gives the (recipe id, variant id) of the rows still marked."""
    conn.execute('UPDATE resolved_recipe SET search_steps = ?', (MARK,))

    def still() -> set[tuple[str, str | None]]:
        rows = conn.execute('SELECT recipe_id, variant_id FROM resolved_recipe WHERE search_steps = ?', (MARK,))
        return {(row[0], row[1]) for row in rows}

    return still


def every_row(pantry: Pantry) -> set[tuple[str, str | None]]:
    p = pantry
    return {(p.shortbread.id, None), (p.jam.id, None), (p.jam.id, p.spiced.id), (p.tart.id, None), (p.box.id, None)}


def test_a_recipe_save_rebuilds_it_and_every_recipe_using_it_at_any_depth(conn, pantry):
    still = not_rebuilt(conn)
    recipe_repo.update_recipe(conn, replace(pantry.jam, title='Invented plum jam'), minted_ids=())
    # The jam's own row and its variant's, the tart using it, and the box using the tart: not the shortbread.
    assert still() == {(pantry.shortbread.id, None)}


def test_a_recipe_nobody_uses_rebuilds_only_its_own_rows(conn, pantry):
    still = not_rebuilt(conn)
    recipe_repo.update_recipe(conn, replace(pantry.box, title='Invented hamper'), minted_ids=())
    assert still() == every_row(pantry) - {(pantry.box.id, None)}


def test_a_variant_save_rebuilds_its_base_and_the_recipes_using_the_base(conn, pantry):
    still = not_rebuilt(conn)
    variant_repo.update_variant(conn, replace(pantry.spiced, name='Spiced plum'))
    # A line may choose the variant, so the tart and the box are rebuilt with the jam; the shortbread is not.
    assert still() == {(pantry.shortbread.id, None)}


def test_a_patch_switching_to_or_adding_a_recipe_makes_its_base_a_user(conn, pantry):
    tart_line = pantry.tart.lines[0].id
    switch = SwitchSubVariant(op='switch_sub_variant', line_id=tart_line, variant_id=pantry.spiced.id)
    variant(conn, pantry.tart, 'Spiced tart', [switch])
    added = AddLine.model_validate(
        {
            'op': 'add_line',
            'after_line_id': None,
            'line': {'id': new_id(), 'quantity_text': '1', 'unit': 'x', 'sub_recipe_id': pantry.shortbread.id},
        }
    )
    with_base = variant(conn, pantry.jam, 'With a base', [added])
    still = not_rebuilt(conn)
    recipe_repo.update_recipe(conn, replace(pantry.shortbread, title='Invented sablé'), minted_ids=())
    # The jam's variant adds the shortbread, so the jam is a user of it, and with it the tart and the box.
    assert still() == set()
    assert (pantry.jam.id, with_base.id) in resolved_keys(conn)
    assert_fresh(conn)


def resolved_keys(conn) -> set[tuple[str, str | None]]:
    return {(row[0], row[1]) for row in conn.execute('SELECT recipe_id, variant_id FROM resolved_recipe')}


def test_writes_inside_one_library_write_rebuild_once_at_its_end(conn, pantry, monkeypatch):
    calls: list[str] = []
    real_rebuild, real_all = resolved.rebuild, resolved.rebuild_all
    monkeypatch.setattr(resolved, 'rebuild', lambda c, ids: calls.append('some') or real_rebuild(c, ids))
    monkeypatch.setattr(resolved, 'rebuild_all', lambda c: calls.append('all') or real_all(c))
    with library_writes.library_write(conn) as write:
        write.no_rows()
        lemon = create(conn, 'Invented lemon curd')
        create(conn, 'Invented curd tart', [batches(lemon)])
        variant_repo.update_variant(conn, replace(pantry.spiced, name='Spiced damson'))
        assert calls == []  # nothing yet: the outermost write rebuilds
    assert calls == ['some']
    assert_fresh(conn)


def test_a_write_saying_nothing_that_changed_rows_rebuilds_everything(conn, pantry):
    still = not_rebuilt(conn)
    with library_writes.library_write(conn):
        conn.execute("UPDATE recipe SET notes = 'Invented: keep cool' WHERE id = ?", (pantry.shortbread.id,))
    assert still() == set()


def test_a_write_that_changed_nothing_rebuilds_nothing(conn, pantry, library_write_guard):
    still = not_rebuilt(conn)
    with library_writes.library_write(conn):
        conn.execute("UPDATE recipe SET notes = 'x' WHERE id = 'no such recipe'")
    tags.store_tag(conn, Tag(new_id(), 'Invented teatime', 'occasion'))  # a new tag, on no recipe yet
    assert still() == every_row(pantry)
    library_write_guard.violations.clear()  # the guard sees the rows marked by hand as stale, which they are


def test_a_refused_nested_write_counts_for_nothing(conn, pantry):
    still = not_rebuilt(conn)
    with library_writes.library_write(conn) as write:
        write.no_rows()
        with pytest.raises(IdTakenError):
            recipe_repo.create_recipe(conn, replace(pantry.shortbread, lines=()), minted_ids=())
    assert still() == every_row(pantry)


def test_a_refused_write_rolls_its_rebuild_back_with_it(conn, pantry):
    before = resolved_keys(conn)
    with pytest.raises(RuntimeError), db.transaction(conn):
        create(conn, 'Invented scone')
        raise RuntimeError('a later step of the same request fails')
    assert resolved_keys(conn) == before
    assert_fresh(conn)


def test_rows_built_by_another_version_are_all_rebuilt_by_any_write(conn, pantry):
    still = not_rebuilt(conn)
    conn.execute('UPDATE resolved_meta SET build_version = 0')
    recipe_repo.update_recipe(conn, replace(pantry.box, title='Invented hamper'), minted_ids=())
    assert still() == set()
    assert resolved.stored_build_version(conn) == resolved.BUILD_VERSION


def test_an_ingredient_save_rebuilds_the_recipes_with_it_and_their_users(conn, pantry):
    still = not_rebuilt(conn)
    catalogue.update_ingredient(conn, replace(pantry.plums, aliases=('Invented bullace',)))
    # The jam has the plums; the tart and the box have them through it.
    assert still() == {(pantry.shortbread.id, None)}


def test_the_guard_catches_a_repository_writing_outside_a_library_write(conn, pantry, library_write_guard):
    # `renormalise_lines` belongs inside the ingredient save's library write; called on its own, it writes lines.
    lines.renormalise_lines(conn, catalogue.get_ingredient(conn, pantry.flour.id))
    [found] = library_write_guard.violations
    assert found.startswith('repositories/lines.py:') and found.endswith(': UPDATE ingredient_line')
    library_write_guard.violations.clear()


def test_the_guard_lets_a_tests_own_sql_through(conn, pantry, library_write_guard):
    conn.execute("UPDATE recipe SET notes = 'Invented' WHERE id = ?", (pantry.box.id,))
    assert library_write_guard.violations == []


def test_the_guard_checks_a_statement_again_once_the_library_write_is_closed(conn, pantry, library_write_guard):
    flour = catalogue.get_ingredient(conn, pantry.flour.id)
    with library_writes.library_write(conn):
        lines.renormalise_lines(conn, flour)  # prepared inside: allowed
    assert library_write_guard.violations == []
    lines.renormalise_lines(conn, flour)  # the same statement, run outside
    assert len(library_write_guard.violations) == 1
    library_write_guard.violations.clear()


def test_every_connection_the_app_opens_is_guarded(tmp_path, library_write_guard):
    other = db.open_database(tmp_path / 'other')
    try:
        flour = catalogue.create_ingredient(other, Ingredient(new_id(), 'Invented rye flour'))
        create(other, 'Invented rye crackers', [grams(100, flour)])
        lines.renormalise_lines(other, flour)
    finally:
        other.close()
    assert len(library_write_guard.violations) == 1
    library_write_guard.violations.clear()


def test_the_guard_catches_a_row_feeding_write_hidden_behind_no_rows(conn, pantry, library_write_guard):
    # `no_rows` turns off the fallback for a write saying nothing: a statement beside it that feeds a row goes unbuilt.
    with library_writes.library_write(conn) as write:
        write.no_rows()
        conn.execute("UPDATE recipe SET title = 'Invented rogue title' WHERE id = ?", (pantry.box.id,))
    [found] = library_write_guard.violations
    assert found.startswith('stale after a library write saying no_rows: rows ')
    assert pantry.box.id in found
    library_write_guard.violations.clear()


def test_the_guard_catches_it_in_a_no_rows_write_nested_in_one_naming_recipes(conn, pantry, library_write_guard):
    with library_writes.library_write(conn) as outer:
        outer.recipes(pantry.shortbread.id)
        with library_writes.library_write(conn) as inner:
            inner.no_rows()
            conn.execute("UPDATE recipe SET title = 'Invented rogue title' WHERE id = ?", (pantry.box.id,))
    [found] = library_write_guard.violations
    assert found.startswith('stale after a library write saying no_rows: ')
    library_write_guard.violations.clear()


def test_the_guard_is_quiet_when_a_no_rows_write_is_true_to_its_word(conn, pantry, library_write_guard):
    catalogue.create_ingredient(conn, Ingredient(new_id(), 'Invented sloes'))
    tags.store_tag(conn, Tag(new_id(), 'Invented harvest', 'occasion'))
    assert library_write_guard.violations == []
