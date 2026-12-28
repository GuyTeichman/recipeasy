"""What a variant's patch refers to, as every check that asks it sees it (#367).

Deleting an ingredient, recipe or variant, the cycle check and the sub-recipe amount check each ask which variants'
patches refer to something. These tests pin their answers for each kind of reference a patch holds, including a
patch this version cannot read (a newer format version), so the four modules can share one reading of a patch.

State is built through the repositories on a really migrated database, with invented recipes; expected values are
worked out by hand.
"""

import json
from dataclasses import replace

import pytest
from helpers import new_id

from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.errors import CycleError, InUseError, UnreadableError
from recipeasy.domain.patch import parse_operations
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, resolved
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import variants as variant_repo


def create_recipe(conn, title, lines=(), **fields) -> Recipe:
    recipe = Recipe(id=new_id(), title=title, lines=tuple(lines), **fields)
    return recipe_repo.create_recipe(conn, recipe, minted_ids={line.id for line in lines})


def create_variant(conn, base: Recipe, name, *raw_ops) -> Variant:
    operations = parse_operations(list(raw_ops), 1)
    return variant_repo.create_variant(
        conn, Variant(id=new_id(), base_recipe_id=base.id, name=name, operations=operations)
    )


def sub_line(sub_recipe_id, variant_id=None, quantity=1.0, unit='x') -> IngredientLine:
    return IngredientLine(
        id=new_id(),
        position=0,
        quantity=quantity,
        unit=unit,
        sub_recipe_id=sub_recipe_id,
        sub_recipe_variant_id=variant_id,
    )


def ingredient_line(ingredient_id) -> IngredientLine:
    return IngredientLine(id=new_id(), position=0, quantity=100, unit='g', ingredient_id=ingredient_id)


def add_line(**line):
    return {'op': 'add_line', 'after_line_id': None, 'line': {'id': new_id(), **line}}


def replace_line(line_id, **line):
    return {'op': 'replace_line', 'line_id': line_id, 'line': line}


def switch(line_id, variant_id):
    return {'op': 'switch_sub_variant', 'line_id': line_id, 'variant_id': variant_id}


def from_the_future(conn, variant: Variant, *raw_ops) -> None:
    """Store `raw_ops` (shaped like v1) as format version 99, which this version cannot read."""
    conn.execute(
        'UPDATE variant SET format_version = 99, operations = ? WHERE id = ?', (json.dumps(list(raw_ops)), variant.id)
    )
    resolved.rebuild_all(conn)  # its rows as `recipeasy-rebuild` would leave them: written past the app, never rebuilt


def status(conn, variant: Variant) -> str:
    return conn.execute('SELECT status FROM variant WHERE id = ?', (variant.id,)).fetchone()[0]


@pytest.fixture
def mahlab(conn) -> Ingredient:
    return catalogue.create_ingredient(conn, Ingredient(id=new_id(), name='Ground mahlab'))


@pytest.fixture
def flour(conn) -> Ingredient:
    return catalogue.create_ingredient(conn, Ingredient(id=new_id(), name='Invented flour'))


# ---- an ingredient a patch's line body names ----


def test_deleting_an_ingredient_names_every_variant_adding_or_putting_it_in_a_line(conn, mahlab, flour):
    sponge = create_recipe(conn, 'Sponge')
    bun = create_recipe(conn, 'Bun', [ingredient_line(flour.id)])
    create_variant(conn, sponge, 'Spiced', add_line(quantity=1, unit='g', ingredient_id=mahlab.id))
    create_variant(conn, bun, 'Bold', replace_line(bun.lines[0].id, quantity=2, unit='g', ingredient_id=mahlab.id))
    create_variant(conn, bun, 'Plain', add_line(quantity=5, unit='g', ingredient_id=flour.id))
    with pytest.raises(InUseError) as error:
        catalogue.delete_ingredient(conn, mahlab.id)
    # Ordered by base title, then variant name: Bun before Sponge. 'Plain' adds flour, not mahlab.
    assert str(error.value) == (
        "ingredient 'Ground mahlab' is used by variants 'Bold' of 'Bun', 'Spiced' of 'Sponge'; "
        'remove it from them first'
    )


def test_a_variant_naming_an_ingredient_twice_is_named_once(conn, mahlab):
    sponge = create_recipe(conn, 'Sponge')
    create_variant(
        conn,
        sponge,
        'Spiced',
        add_line(quantity=1, unit='g', ingredient_id=mahlab.id),
        add_line(quantity=2, unit='g', ingredient_id=mahlab.id),
    )
    with pytest.raises(InUseError) as error:
        catalogue.delete_ingredient(conn, mahlab.id)
    assert str(error.value) == (
        "ingredient 'Ground mahlab' is used by variant 'Spiced' of 'Sponge'; remove it from that variant first"
    )


def test_an_unreadable_patch_naming_an_ingredient_in_a_line_body_still_blocks_its_delete(conn, mahlab):
    sponge = create_recipe(conn, 'Sponge')
    future = create_variant(conn, sponge, 'Future')
    from_the_future(conn, future, add_line(quantity=1, unit='g', ingredient_id=mahlab.id))
    with pytest.raises(InUseError) as error:
        catalogue.delete_ingredient(conn, mahlab.id)
    assert str(error.value) == (
        "ingredient 'Ground mahlab' is used by variant 'Future' of 'Sponge'; remove it from that variant first"
    )


def test_an_unreadable_patch_not_naming_an_ingredient_does_not_block_its_delete(conn, mahlab, flour):
    sponge = create_recipe(conn, 'Sponge')
    future = create_variant(conn, sponge, 'Future')
    from_the_future(conn, future, add_line(quantity=1, unit='g', ingredient_id=flour.id))
    catalogue.delete_ingredient(conn, mahlab.id)
    with pytest.raises(Exception):  # noqa: B017 - gone, whichever error get_ingredient raises
        catalogue.get_ingredient(conn, mahlab.id)


# ---- a sub-recipe a patch's line body names ----


def test_deleting_a_recipe_names_every_variant_adding_or_putting_it_in_a_line(conn):
    curd = create_recipe(conn, 'Lemon curd')
    jam = create_recipe(conn, 'Jam')
    sponge = create_recipe(conn, 'Sponge')
    bun = create_recipe(conn, 'Bun', [sub_line(jam.id)])
    create_variant(conn, sponge, 'Lemon', add_line(quantity=1, unit='x', sub_recipe_id=curd.id))
    create_variant(conn, bun, 'Curdy', replace_line(bun.lines[0].id, quantity=1, unit='x', sub_recipe_id=curd.id))
    create_variant(conn, sponge, 'Jammy', add_line(quantity=1, unit='x', sub_recipe_id=jam.id))
    with pytest.raises(InUseError) as error:
        recipe_repo.delete_recipe(conn, curd.id)
    assert str(error.value) == (
        "recipe 'Lemon curd' is used by variants 'Curdy' of 'Bun', 'Lemon' of 'Sponge'; remove it from them first"
    )


def test_an_unreadable_patch_naming_a_sub_recipe_in_a_line_body_still_blocks_its_delete(conn):
    curd = create_recipe(conn, 'Lemon curd')
    sponge = create_recipe(conn, 'Sponge')
    future = create_variant(conn, sponge, 'Future')
    from_the_future(conn, future, add_line(quantity=1, unit='x', sub_recipe_id=curd.id))
    with pytest.raises(InUseError) as error:
        recipe_repo.delete_recipe(conn, curd.id)
    assert str(error.value) == (
        "recipe 'Lemon curd' is used by variant 'Future' of 'Sponge'; remove it from that variant first"
    )


# ---- a variant a patch switches to ----


class Jammed:
    """Jam, with a variant Raspberry; Sponge and Bun each take 1x jam. Rasp (of the sponge) and Berry (of the bun)
    switch their jam line to Raspberry; Back (of the sponge) switches it to the jam itself."""

    def __init__(self, conn):
        self.jam = create_recipe(conn, 'Jam')
        self.raspberry = create_variant(conn, self.jam, 'Raspberry')
        self.sponge = create_recipe(conn, 'Sponge', [sub_line(self.jam.id)])
        self.bun = create_recipe(conn, 'Bun', [sub_line(self.jam.id)])
        self.rasp = create_variant(conn, self.sponge, 'Rasp', switch(self.sponge.lines[0].id, self.raspberry.id))
        self.berry = create_variant(conn, self.bun, 'Berry', switch(self.bun.lines[0].id, self.raspberry.id))
        self.back = create_variant(conn, self.sponge, 'Back', switch(self.sponge.lines[0].id, None))


def test_deleting_a_variant_names_every_variant_switching_to_it(conn):
    jammed = Jammed(conn)
    with pytest.raises(InUseError) as error:
        variant_repo.delete_variant(conn, jammed.raspberry.id)
    assert str(error.value) == (
        "variant 'Raspberry' of 'Jam' is used by variants 'Berry' of 'Bun', 'Rasp' of 'Sponge'; remove it from them "
        'first'
    )


def test_deleting_an_unreadable_variant_marks_the_variants_switching_to_it(conn):
    jammed = Jammed(conn)
    from_the_future(conn, jammed.raspberry)
    assert [status(conn, v) for v in (jammed.rasp, jammed.berry, jammed.back)] == ['ok', 'ok', 'ok']
    variant_repo.delete_variant(conn, jammed.raspberry.id)
    # Their switch target is gone; Back switches to the jam itself, which is still there.
    assert [status(conn, v) for v in (jammed.rasp, jammed.berry, jammed.back)] == [
        'needs_review',
        'needs_review',
        'ok',
    ]


def test_an_unreadable_patch_switching_to_a_variant_still_blocks_its_delete(conn):
    jammed = Jammed(conn)
    variant_repo.update_variant(conn, replace(jammed.berry, operations=()))
    from_the_future(conn, jammed.rasp, switch(jammed.sponge.lines[0].id, jammed.raspberry.id))
    with pytest.raises(InUseError) as error:
        variant_repo.delete_variant(conn, jammed.raspberry.id)
    assert str(error.value) == (
        "variant 'Raspberry' of 'Jam' is used by variant 'Rasp' of 'Sponge'; remove it from that variant first"
    )


# ---- cycles through what a patch adds ----


def test_a_variant_replacing_a_line_with_a_recipe_containing_its_base_is_refused(conn):
    jam = create_recipe(conn, 'Jam')
    sponge = create_recipe(conn, 'Sponge', [sub_line(jam.id)])
    cake = create_recipe(conn, 'Layer cake', [sub_line(sponge.id)])
    with pytest.raises(CycleError, match='Layer cake'):
        create_variant(
            conn, sponge, 'Caked', replace_line(sponge.lines[0].id, quantity=1, unit='x', sub_recipe_id=cake.id)
        )


def test_choosing_a_variant_whose_replaced_line_takes_this_recipe_is_refused(conn):
    jam = create_recipe(conn, 'Jam')
    sponge = create_recipe(conn, 'Sponge', [sub_line(jam.id)])
    trifle = create_recipe(conn, 'Trifle')
    v = create_variant(
        conn, sponge, 'Trifle sponge', replace_line(sponge.lines[0].id, quantity=1, unit='x', sub_recipe_id=trifle.id)
    )
    with pytest.raises(CycleError, match='Trifle'):
        line = sub_line(sponge.id, v.id)
        recipe_repo.update_recipe(conn, replace(trifle, lines=(line,)), minted_ids={line.id})


def test_choosing_a_variant_whose_unreadable_patch_takes_this_recipe_is_refused(conn):
    sponge = create_recipe(conn, 'Sponge')
    trifle = create_recipe(conn, 'Trifle')
    future = create_variant(conn, sponge, 'Future')
    from_the_future(conn, future, add_line(quantity=1, unit='x', sub_recipe_id=trifle.id))
    line = sub_line(sponge.id, future.id)
    with pytest.raises(CycleError, match='Trifle'):
        recipe_repo.update_recipe(conn, replace(trifle, lines=(line,)), minted_ids={line.id})


def test_a_variant_switching_to_a_variant_whose_unreadable_patch_takes_its_base_is_refused(conn):
    # The curd's Future (unreadable) adds the sponge; a sponge variant switching its curd line to Future would
    # contain itself.
    curd = create_recipe(conn, 'Lemon curd')
    sponge = create_recipe(conn, 'Sponge', [sub_line(curd.id)])
    future = create_variant(conn, curd, 'Future')
    from_the_future(conn, future, add_line(quantity=1, unit='x', sub_recipe_id=sponge.id))
    with pytest.raises(CycleError):
        create_variant(conn, sponge, 'Curdy', switch(sponge.lines[0].id, future.id))


# ---- amounts a patch asks of a sub-recipe ----


def grams_curd(conn) -> Recipe:
    return create_recipe(conn, 'Lemon curd', yield_quantity=500, yield_unit='g')


def test_a_yield_change_stranding_a_replaced_amount_line_is_refused_naming_the_variant(conn):
    # Curdy puts 200 g of a 500 g curd in the bun's jam line; as 4 pieces the curd takes no grams.
    curd, jam = grams_curd(conn), create_recipe(conn, 'Jam')
    bun = create_recipe(conn, 'Bun', [sub_line(jam.id)])
    create_variant(
        conn,
        bun,
        'Curdy',
        replace_line(bun.lines[0].id, quantity_text='200', quantity=200, unit='g', sub_recipe_id=curd.id),
    )
    with pytest.raises(InUseError) as error:
        recipe_repo.update_recipe(conn, replace(curd, yield_quantity=4, yield_unit='pieces'), minted_ids=())
    assert "variant 'Curdy' of 'Bun'" in str(error.value)


def test_a_yield_change_stranding_a_line_a_patch_switches_back_to_the_recipe_itself_names_the_variant(conn):
    # The bun takes 200 g of Curd's Heavy variant, weighed at 400 g; Light switches the line back to the curd
    # itself (500 g). As 4 pieces with no measured weight, the curd takes no grams: both the bun's own line and
    # Light's switched one are stranded.
    curd = grams_curd(conn)
    heavy = variant_repo.create_variant(
        conn,
        Variant(
            id=new_id(),
            base_recipe_id=curd.id,
            name='Heavy',
            operations=parse_operations([{'op': 'set_meta', 'measured_weight_g': 400}], 1),
        ),
    )
    line = replace(sub_line(curd.id, heavy.id, quantity=200, unit='g'), quantity_text='200')
    bun = create_recipe(conn, 'Bun', [line])
    create_variant(conn, bun, 'Light', switch(bun.lines[0].id, None))
    with pytest.raises(InUseError) as error:
        recipe_repo.update_recipe(conn, replace(curd, yield_quantity=4, yield_unit='pieces'), minted_ids=())
    assert "variant 'Light' of 'Bun'" in str(error.value)


def test_a_weight_change_stranding_a_patch_switching_to_the_variant_names_it(conn):
    # Curd's Weighed variant is weighed at 400 g, its base yields 4 pieces. The bun switches its 200 g curd line
    # to Weighed; clearing Weighed's measured weight leaves no way to take grams of it.
    curd = create_recipe(conn, 'Lemon curd', yield_quantity=4, yield_unit='pieces', measured_weight_g=600)
    weighed = variant_repo.create_variant(
        conn,
        Variant(
            id=new_id(),
            base_recipe_id=curd.id,
            name='Weighed',
            operations=parse_operations([{'op': 'set_meta', 'measured_weight_g': 400}], 1),
        ),
    )
    line = replace(sub_line(curd.id, quantity=200, unit='g'), quantity_text='200')
    bun = create_recipe(conn, 'Bun', [line])
    create_variant(conn, bun, 'Switched', switch(bun.lines[0].id, weighed.id))
    cleared = parse_operations([{'op': 'set_meta', 'measured_weight_g': None}], 1)
    with pytest.raises(InUseError) as error:
        variant_repo.update_variant(conn, replace(weighed, operations=cleared))
    assert "variant 'Switched' of 'Bun'" in str(error.value)


def test_a_yield_change_of_a_recipe_a_patch_of_a_newer_format_names_is_refused(conn):
    # The SQL read a newer format's operations as if they were v1's and refused this change for a v1-shaped line of
    # 200 g. `patch_refs` reads only what this version can, so it cannot tell whether the amount still converts: any
    # change to the yields is refused, as a tag merge is (the author's call on #519). The curd's yields are kept.
    curd = grams_curd(conn)
    sponge = create_recipe(conn, 'Sponge')
    future = create_variant(conn, sponge, 'Future')
    from_the_future(conn, future, add_line(quantity_text='200', quantity=200, unit='g', sub_recipe_id=curd.id))
    with pytest.raises(UnreadableError) as error:
        recipe_repo.update_recipe(conn, replace(curd, yield_quantity=1, yield_unit='kg'), minted_ids=())
    assert str(error.value) == (
        "recipe 'Lemon curd' may be used by variant 'Future' of 'Sponge', which this version cannot read"
    )
    assert (recipe_repo.get_recipe(conn, curd.id).yield_quantity, recipe_repo.get_recipe(conn, curd.id).yield_unit) == (
        500,
        'g',
    )


def test_a_yield_change_of_a_recipe_a_corrupt_v1_operation_names_is_refused(conn):
    # One element misspells `sub_recipe_id`, so it cannot be read; the readable one beside it stays readable.
    curd = grams_curd(conn)
    sponge = create_recipe(conn, 'Sponge')
    junk = create_variant(conn, sponge, 'Junk')
    corrupt = add_line(quantity_text='200', quantity=200, unit='g', sub_recipe=curd.id)
    conn.execute(
        'UPDATE variant SET operations = ? WHERE id = ?',
        (json.dumps([corrupt, {'op': 'set_meta', 'work_time_s': 60}]), junk.id),
    )
    with pytest.raises(UnreadableError) as error:
        recipe_repo.update_recipe(conn, replace(curd, yield_quantity=4, yield_unit='pieces'), minted_ids=())
    assert str(error.value) == (
        "recipe 'Lemon curd' may be used by variant 'Junk' of 'Sponge', which this version cannot read"
    )


def test_a_yield_change_is_saved_when_the_unreadable_patches_name_another_recipe(conn):
    curd, jam = grams_curd(conn), create_recipe(conn, 'Jam')
    sponge = create_recipe(conn, 'Sponge')
    future = create_variant(conn, sponge, 'Future')
    from_the_future(conn, future, add_line(quantity=1, unit='x', sub_recipe_id=jam.id))
    saved = recipe_repo.update_recipe(conn, replace(curd, yield_quantity=1, yield_unit='kg'), minted_ids=()).recipe
    assert (saved.yield_quantity, saved.yield_unit) == (1, 'kg')


def test_a_variant_weight_change_a_patch_of_a_newer_format_may_switch_to_is_refused(conn):
    curd = create_recipe(conn, 'Lemon curd', yield_quantity=4, yield_unit='pieces', measured_weight_g=600)
    weighed = variant_repo.create_variant(
        conn,
        Variant(
            id=new_id(),
            base_recipe_id=curd.id,
            name='Weighed',
            operations=parse_operations([{'op': 'set_meta', 'measured_weight_g': 400}], 1),
        ),
    )
    line = replace(sub_line(curd.id, quantity=200, unit='g'), quantity_text='200')
    bun = create_recipe(conn, 'Bun', [line])
    future = create_variant(conn, bun, 'Future')
    from_the_future(conn, future, switch(bun.lines[0].id, weighed.id))
    heavier = parse_operations([{'op': 'set_meta', 'measured_weight_g': 500}], 1)
    with pytest.raises(UnreadableError) as error:
        variant_repo.update_variant(conn, replace(weighed, operations=heavier))
    assert str(error.value) == (
        "variant 'Weighed' of 'Lemon curd' may be used by variant 'Future' of 'Bun', which this version cannot read"
    )
