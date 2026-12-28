"""A variant's own yields (patch format v2, #287): what amounts of it are taken against, and the save rules on them.

The base is an invented Vanilla sponge making 2 layers, with an extra yield of 18 cupcakes; its variant Vanilla
cupcakes makes 24 cupcakes. State is built through the repositories' own operations on a migrated database. Expected
values are worked out by hand from the plan on #287 (section 6, "Amounts and scaling").
"""

import json
from dataclasses import replace

import pytest
from helpers import new_id

from recipeasy.domain.errors import InUseError, InvalidFieldError
from recipeasy.domain.patch import parse_operations
from recipeasy.domain.recipe import ExtraYield, IngredientLine, Recipe
from recipeasy.domain.scaling import scale_to_yield, sub_recipe_factor
from recipeasy.domain.variant import Variant
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import resolution
from recipeasy.repositories import variants as repo

CUPCAKES = {
    'op': 'set_meta',
    'yield_quantity': 24,
    'yield_unit': 'cupcakes',
    'yield_label': None,
    'extra_yields': [],
}


def ops(*raw):
    return parse_operations(list(raw), 2)


def sponge(conn, **fields) -> Recipe:
    recipe = Recipe(
        id=new_id(),
        title='Vanilla sponge',
        yield_quantity=2,
        yield_unit='layers',
        extra_yields=(ExtraYield(quantity=18, unit='cupcakes', tin='muffin tin'),),
        **fields,
    )
    return recipe_repo.create_recipe(conn, recipe, minted_ids=())


def variant(conn, base, name, *raw) -> Variant:
    return repo.create_variant(conn, Variant(id=new_id(), base_recipe_id=base.id, name=name, operations=ops(*raw)))


def line_of(sub_recipe_id, quantity, unit, variant_id=None) -> IngredientLine:
    return IngredientLine(
        id=new_id(),
        position=0,
        quantity_text=f'{quantity:g} {unit}',
        quantity=quantity,
        unit=unit,
        sub_recipe_id=sub_recipe_id,
        sub_recipe_variant_id=variant_id,
    )


def create_with_line(conn, title, line) -> Recipe:
    return recipe_repo.create_recipe(conn, Recipe(id=new_id(), title=title, lines=(line,)), minted_ids={line.id})


def factor(line: IngredientLine) -> float:
    """The line's factor against the yields it is read with, as scaling and the recipe page take it."""
    assert line.quantity is not None
    return sub_recipe_factor(
        line.quantity,
        line.unit,
        yield_quantity=line.sub_recipe_yield_quantity,
        yield_unit=line.sub_recipe_yield_unit,
        measured_weight_g=line.sub_recipe_measured_weight_g,
        extra_yields=line.sub_recipe_extra_yields,
    )


def stored_line(conn, recipe_id) -> IngredientLine:
    (line,) = recipe_repo.get_recipe(conn, recipe_id).lines
    return line


# ---- what a line choosing the variant is taken against ----


def test_twelve_cupcakes_of_the_base_are_two_thirds_and_of_the_variant_a_half(conn):
    base = sponge(conn)
    cupcakes = variant(conn, base, 'Vanilla cupcakes', CUPCAKES)
    of_base = create_with_line(conn, 'Layer cake', line_of(base.id, 12, 'cupcakes'))
    of_variant = create_with_line(conn, 'Cupcake tower', line_of(base.id, 12, 'cupcakes', cupcakes.id))

    # 12 of the base's 18 cupcakes (its extra yield): 2/3 of a batch.
    line = stored_line(conn, of_base.id)
    assert (line.sub_recipe_yield_quantity, line.sub_recipe_yield_unit) == (2, 'layers')
    assert line.sub_recipe_extra_yields == ((18, 'cupcakes'),)
    assert factor(line) == pytest.approx(2 / 3)
    # 12 of the variant's own 24 cupcakes, its main yield, with no extra yields: half a batch.
    line = stored_line(conn, of_variant.id)
    assert (line.sub_recipe_yield_quantity, line.sub_recipe_yield_unit) == (24, 'cupcakes')
    assert line.sub_recipe_extra_yields == ()
    assert line.sub_recipe_measured_weight_g is None
    assert factor(line) == pytest.approx(1 / 2)


def test_the_scaled_tree_takes_the_line_against_the_variants_yield(conn):
    base = sponge(conn)
    cupcakes = variant(conn, base, 'Vanilla cupcakes', CUPCAKES)
    tower = create_with_line(conn, 'Cupcake tower', line_of(base.id, 12, 'cupcakes', cupcakes.id))
    (node,) = resolution.scale_recipe(conn, tower.id, 1.0).sub_recipes
    assert node.factor == pytest.approx(1 / 2)
    assert (node.recipe.yield_quantity, node.recipe.yield_unit) == (12, 'cupcakes')


def test_one_batch_of_a_variant_making_two_batches_is_a_half(conn):
    # The base makes 2 layers, so "1 batch" of it would be one whole recipe; the variant makes 2 batches, so "1 batch"
    # names its own yield unit and asks for half of it. Saving keeps the unit, not the multiple's 'x'.
    base = sponge(conn)
    doubled = variant(conn, base, 'Double batch', CUPCAKES | {'yield_quantity': 2, 'yield_unit': 'batches'})
    trifle = create_with_line(conn, 'Trifle', line_of(base.id, 1, 'batch', doubled.id))
    line = stored_line(conn, trifle.id)
    assert line.unit == 'batch'
    assert factor(line) == pytest.approx(1 / 2)
    # Of the base, the same line is one whole sponge, stored as a multiple.
    whole = create_with_line(conn, 'Plain trifle', line_of(base.id, 1, 'batch'))
    line = stored_line(conn, whole.id)
    assert line.unit == 'x'
    assert factor(line) == 1


def test_an_amount_the_variants_yields_cannot_take_is_refused_on_the_line(conn):
    # "1 layer" converts to the base's 2 layers, but not to the variant's 24 cupcakes.
    base = sponge(conn)
    cupcakes = variant(conn, base, 'Vanilla cupcakes', CUPCAKES)
    create_with_line(conn, 'Layer cake', line_of(base.id, 1, 'layer'))
    with pytest.raises(InvalidFieldError, match='24 cupcakes') as error:
        create_with_line(conn, 'Odd cake', line_of(base.id, 1, 'layer', cupcakes.id))
    assert error.value.loc == ('lines', 0, 'unit')


def test_a_switch_to_the_variant_is_checked_against_its_yields(conn):
    base = sponge(conn)
    cupcakes = variant(conn, base, 'Vanilla cupcakes', CUPCAKES)
    tall = variant(
        conn,
        base,
        'Tall cake',
        {**CUPCAKES, 'yield_quantity': None, 'yield_unit': None, 'yield_label': 'one tall cake'},
    )
    line = line_of(base.id, 12, 'cupcakes')
    box = create_with_line(conn, 'Party box', line)
    # 12 cupcakes of the variant's 24: fine.
    switch = {'op': 'switch_sub_variant', 'line_id': line.id, 'variant_id': cupcakes.id}
    assert variant(conn, box, 'Cupcake box', switch).operations == ops(switch)
    # A variant with a label for its yield has no quantity to take 12 cupcakes from.
    with pytest.raises(InvalidFieldError, match='no yield quantity') as error:
        variant(conn, box, 'Tall box', {**switch, 'variant_id': tall.id})
    assert error.value.loc == ('operations', 0, 'variant_id')


# ---- changing the variant's yields, or the base's ----


def test_saving_the_variant_back_to_two_layers_is_refused_naming_the_line(conn):
    base = sponge(conn)
    cupcakes = variant(conn, base, 'Vanilla cupcakes', CUPCAKES)
    create_with_line(conn, 'Layer cake', line_of(base.id, 12, 'cupcakes', cupcakes.id))
    layers = CUPCAKES | {'yield_quantity': 2, 'yield_unit': 'layers'}
    with pytest.raises(InUseError) as error:
        repo.update_variant(conn, replace(cupcakes, operations=ops(layers)))
    message = str(error.value)
    assert message.startswith("'Layer cake' takes an amount of variant 'Vanilla cupcakes' of 'Vanilla sponge'")
    assert 'its new yield cannot be converted' in message
    assert repo.get_variant(conn, cupcakes.id).operations == ops(CUPCAKES)
    # 36 cupcakes still holds 12 of them: the count is the cook's to change.
    more = ops(CUPCAKES | {'yield_quantity': 36})
    assert repo.update_variant(conn, replace(cupcakes, operations=more)).operations == more


def test_a_variant_yield_change_turning_a_share_into_a_multiple_is_refused(conn):
    base = sponge(conn)
    doubled = variant(conn, base, 'Double batch', CUPCAKES | {'yield_quantity': 2, 'yield_unit': 'batches'})
    create_with_line(conn, 'Trifle', line_of(base.id, 1, 'batch', doubled.id))
    # As 24 cupcakes, "1 batch" would be one whole recipe, not half: refused.
    with pytest.raises(InUseError, match="'Trifle' takes an amount of variant 'Double batch'"):
        repo.update_variant(conn, replace(doubled, operations=ops(CUPCAKES)))


def test_a_base_yield_change_leaves_a_line_choosing_the_variant_alone(conn):
    base = sponge(conn)
    cupcakes = variant(conn, base, 'Vanilla cupcakes', CUPCAKES)
    tower = create_with_line(conn, 'Cupcake tower', line_of(base.id, 12, 'cupcakes', cupcakes.id))
    # The base's extra yield becomes 20 cupcakes: the line choosing the variant is still 12 of 24.
    twenty = (ExtraYield(quantity=20, unit='cupcakes', tin='muffin tin'),)
    base = recipe_repo.update_recipe(conn, replace(base, extra_yields=twenty), minted_ids=()).recipe
    assert factor(stored_line(conn, tower.id)) == pytest.approx(1 / 2)
    # Taking the base's cupcakes away would strand a line of the base itself, but not one of the variant.
    recipe_repo.update_recipe(conn, replace(base, extra_yields=()), minted_ids=())
    assert factor(stored_line(conn, tower.id)) == pytest.approx(1 / 2)


def test_a_base_yield_change_still_concerns_a_variant_that_keeps_the_bases_main_yield(conn):
    # The variant gives only its own extra yields, so its main yield is still the base's 2 layers.
    base = sponge(conn)
    frosted = variant(conn, base, 'Frosted', {'op': 'set_meta', 'extra_yields': [{'quantity': 6, 'unit': 'cups'}]})
    create_with_line(conn, 'Layer cake', line_of(base.id, 1, 'layer', frosted.id))
    with pytest.raises(InUseError, match="'Layer cake' takes an amount of 'Vanilla sponge'"):
        recipe_repo.update_recipe(
            conn, replace(base, yield_quantity=1, yield_unit='kg', extra_yields=()), minted_ids=()
        )


def test_scaling_the_variant_to_36_cupcakes_is_one_and_a_half_times(conn):
    base = sponge(conn)
    cupcakes = variant(conn, base, 'Vanilla cupcakes', CUPCAKES)
    resolved = resolution.resolve_recipe(conn, base.id, cupcakes.id).recipe
    assert scale_to_yield(resolved, 36, 'cupcakes', leavening_ingredient_ids=()).factor == pytest.approx(1.5)
    # The base, by its extra yield of 18 cupcakes: twice.
    assert scale_to_yield(base, 36, 'cupcakes', leavening_ingredient_ids=()).factor == pytest.approx(2)


# ---- the recipe's yield rules, on the variant as resolved ----


def test_the_variants_own_yields_obey_the_recipes_rules_at_the_operation(conn):
    base = sponge(conn, measured_weight_g=900.0)
    # An extra yield by weight beside the base's measured weight (900 g), which a weight is taken from.
    with pytest.raises(InvalidFieldError, match='is a weight') as error:
        variant(
            conn,
            base,
            'Weighed',
            {'op': 'set_meta', 'complexity': 2},
            {'op': 'set_meta', 'extra_yields': [{'quantity': 850, 'unit': 'g'}]},
        )
    assert error.value.loc == ('operations', 1, 'extra_yields', 0, 'unit')
    # Clearing the measured weight beside it is fine.
    fine = {'op': 'set_meta', 'measured_weight_g': None, 'extra_yields': [{'quantity': 850, 'unit': 'g'}]}
    assert variant(conn, base, 'Weighed', fine).operations == ops(fine)
    # Extra yields need a main yield.
    none = {**CUPCAKES, 'yield_quantity': None, 'yield_unit': None, 'extra_yields': [{'quantity': 6, 'unit': 'cups'}]}
    with pytest.raises(InvalidFieldError, match='need a main yield') as error:
        variant(conn, base, 'Bare', none)
    assert error.value.loc == ('operations', 0, 'extra_yields')
    # Two yields in one measure.
    twice = CUPCAKES | {'extra_yields': [{'quantity': 12, 'unit': 'cupcake'}]}
    with pytest.raises(InvalidFieldError, match='another of its yields') as error:
        variant(conn, base, 'Twice', twice)
    assert error.value.loc == ('operations', 0, 'extra_yields', 0, 'unit')
    # An extra yield in batches.
    with pytest.raises(InvalidFieldError, match='multiple') as error:
        variant(conn, base, 'Batches', {'op': 'set_meta', 'extra_yields': [{'quantity': 2, 'unit': 'batches'}]})
    assert error.value.loc == ('operations', 0, 'extra_yields', 0, 'unit')


def test_a_variant_setting_only_a_measured_weight_keeps_the_bases_extra_yield_by_weight_beside_it(conn):
    # As before v2 (#407): a v1 variant's own weight beside its base's extra yield by weight is taken first, not
    # refused. A variant giving its own extra yield by weight beside its own weight is.
    base = recipe_repo.create_recipe(
        conn,
        Recipe(
            id=new_id(),
            title='Vanilla sponge',
            yield_quantity=2,
            yield_unit='layers',
            extra_yields=(ExtraYield(quantity=900, unit='g'),),
        ),
        minted_ids=(),
    )
    weighed = variant(conn, base, 'Weighed', {'op': 'set_meta', 'measured_weight_g': 950.0})
    assert conn.execute('SELECT format_version FROM variant WHERE id = ?', (weighed.id,)).fetchone()[0] == 1
    own = {'op': 'set_meta', 'measured_weight_g': 950.0, 'extra_yields': [{'quantity': 900, 'unit': 'g'}]}
    with pytest.raises(InvalidFieldError, match='is a weight') as error:
        variant(conn, base, 'Own weight', own)
    assert error.value.loc == ('operations', 0, 'extra_yields', 0, 'unit')


def test_a_variants_yield_unit_and_label_have_the_recipes_cap(conn):
    base = sponge(conn)
    with pytest.raises(InvalidFieldError, match='at most 200 characters for the yield unit') as error:
        variant(conn, base, 'Long', CUPCAKES | {'yield_unit': 'c' * 201})
    assert error.value.loc == ('operations', 0, 'yield_unit')
    label = {**CUPCAKES, 'yield_quantity': None, 'yield_unit': None, 'yield_label': 'l' * 201}
    with pytest.raises(InvalidFieldError, match='the yield label') as error:
        variant(conn, base, 'Long', label)
    assert error.value.loc == ('operations', 0, 'yield_label')
    assert variant(conn, base, 'Long', CUPCAKES | {'yield_unit': 'c' * 200}).operations[0].yield_unit == 'c' * 200


def test_a_base_edit_that_would_break_a_variants_own_yields_is_refused_naming_it(conn):
    # The variant has its own extra yield by weight; the base gaining a measured weight would put the two side by side.
    base = sponge(conn)
    variant(conn, base, 'Weighed cupcakes', CUPCAKES | {'extra_yields': [{'quantity': 850, 'unit': 'g'}]})
    with pytest.raises(InUseError) as error:
        recipe_repo.update_recipe(conn, replace(base, measured_weight_g=900.0), minted_ids=())
    assert "variant 'Weighed cupcakes'" in str(error.value)
    assert 'is a weight' in str(error.value)
    assert recipe_repo.get_recipe(conn, base.id).measured_weight_g is None
    # A variant giving only its own extra yields needs the base's main yield: clearing it is refused too.
    frosted = variant(conn, base, 'Frosted', {'op': 'set_meta', 'extra_yields': [{'quantity': 6, 'unit': 'cups'}]})
    with pytest.raises(InUseError, match="variant 'Frosted'"):
        recipe_repo.update_recipe(
            conn, replace(base, yield_quantity=None, yield_unit=None, extra_yields=()), minted_ids=()
        )
    # Any other base edit is fine.
    repo.delete_variant(conn, frosted.id)
    saved = recipe_repo.update_recipe(conn, replace(base, notes='Bake 25 minutes.'), minted_ids=()).recipe
    assert saved.notes == 'Bake 25 minutes.'


def test_a_stored_variant_with_its_own_yields_writes_version_2(conn):
    base = sponge(conn)
    cupcakes = variant(conn, base, 'Vanilla cupcakes', CUPCAKES)
    row = conn.execute('SELECT format_version, operations FROM variant WHERE id = ?', (cupcakes.id,)).fetchone()
    assert row['format_version'] == 2
    assert json.loads(row['operations']) == [CUPCAKES]
