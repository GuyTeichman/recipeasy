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
from recipeasy.domain.scaling import scale_resolved, scale_to_yield, sub_recipe_factor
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

SPONGE_YIELDS_WAS = {
    'main_yield': {'quantity': 2, 'unit': 'layers', 'label': None},
    'extra_yields': [{'quantity': 18, 'unit': 'cupcakes', 'note': None, 'tin': 'muffin tin'}],
}
"""What a save records the sponge's yields were (`set_meta.base_was`, #287 Q4) beside a variant's own."""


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
    assert repo.get_variant(conn, cupcakes.id).operations == ops(CUPCAKES | {'base_was': SPONGE_YIELDS_WAS})
    # 36 cupcakes still holds 12 of them: the count is the cook's to change.
    more = CUPCAKES | {'yield_quantity': 36}
    assert repo.update_variant(conn, replace(cupcakes, operations=ops(more))).operations == ops(
        more | {'base_was': SPONGE_YIELDS_WAS}
    )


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
    assert variant(conn, base, 'Weighed', fine).operations == ops(
        fine | {'base_was': {'extra_yields': SPONGE_YIELDS_WAS['extra_yields']}}
    )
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
    assert str(error.value) == (
        "variant 'Weighed cupcakes' of 'Vanilla sponge' has its own extra yield of 850 g, a weight, and an amount by "
        'weight would be taken from the measured weight this edit gives it instead. Change the variant first, or '
        'leave this recipe as it was'
    )
    assert recipe_repo.get_recipe(conn, base.id).measured_weight_g is None
    # A variant giving only its own extra yields needs the base's main yield: clearing it is refused too.
    frosted = variant(conn, base, 'Frosted', {'op': 'set_meta', 'extra_yields': [{'quantity': 6, 'unit': 'cups'}]})
    with pytest.raises(InUseError) as error:
        recipe_repo.update_recipe(
            conn, replace(base, yield_quantity=None, yield_unit=None, extra_yields=()), minted_ids=()
        )
    assert str(error.value) == (
        "variant 'Frosted' of 'Vanilla sponge' gives extra yields of its own beside the main yield it keeps from this "
        'recipe, which this edit takes away. Change the variant first, or leave this recipe as it was'
    )
    # Its own 6 cups beside a base now yielding 1.5 l, the same measure: refused too.
    with pytest.raises(InUseError) as error:
        recipe_repo.update_recipe(
            conn, replace(base, yield_quantity=1.5, yield_unit='l', extra_yields=()), minted_ids=()
        )
    assert str(error.value) == (
        "variant 'Frosted' of 'Vanilla sponge' has its own extra yield of 6 cups, which this edit's yield measures "
        'too, so an amount in it could be taken from either. Change the variant first, or leave this recipe as it was'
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
    assert json.loads(row['operations']) == [CUPCAKES | {'base_was': SPONGE_YIELDS_WAS}]


# ---- a line a patch puts in or switches, taken against the variant it ends up choosing (#287 review) ----


def double(conn, base, unit='batches') -> Variant:
    """A variant of `base` making 2 `unit` and listing no extra yields."""
    return variant(conn, base, 'Double', CUPCAKES | {'yield_quantity': 2, 'yield_unit': unit})


def body(sub_recipe_id, quantity_text, unit, quantity=None):
    line_id = new_id()
    quantity = float(quantity_text.split()[0]) if quantity is None else quantity
    line = {'id': line_id, 'quantity_text': quantity_text, 'quantity': quantity, 'unit': unit}
    return line_id, {'op': 'add_line', 'after_line_id': None, 'line': line | {'sub_recipe_id': sub_recipe_id}}


def node_factor(conn, recipe_id, variant_id):
    tree = resolution.resolve_recipe(conn, recipe_id, variant_id)
    (node,) = scale_resolved(tree, 1.0, leavening_ingredient_ids=()).sub_recipes
    return node.factor


def test_a_line_the_patch_adds_and_switches_is_checked_against_the_variant_switched_to(conn):
    # Sponge: 2 layers or 18 cupcakes. 12 cupcakes cannot be taken from Double's 2 batches; of the 24-cupcake variant
    # they are half of it.
    base = sponge(conn)
    doubled = double(conn, base)
    cupcakes = variant(conn, base, 'Vanilla cupcakes', CUPCAKES)
    tower = create_with_line(conn, 'Tower', line_of(base.id, 1, 'x'))
    line_id, add = body(base.id, '12 cupcakes', 'cupcakes')
    with pytest.raises(InvalidFieldError, match='2 batches') as error:
        variant(
            conn, tower, 'With sponge', add, {'op': 'switch_sub_variant', 'line_id': line_id, 'variant_id': doubled.id}
        )
    assert error.value.loc == ('operations', 1, 'variant_id')
    with_cupcakes = variant(
        conn, tower, 'With cupcakes', add, {'op': 'switch_sub_variant', 'line_id': line_id, 'variant_id': cupcakes.id}
    )
    tree = resolution.resolve_recipe(conn, tower.id, with_cupcakes.id)
    factors = [node.factor for node in scale_resolved(tree, 1.0, leavening_ingredient_ids=()).sub_recipes]
    assert factors == [pytest.approx(1 / 2), 1]  # 12 of the 24 cupcakes (added first), then the tower's 1 x sponge
    # Back to 2 layers, the cupcakes would strand the patch's line: refused, naming the patch.
    layers = CUPCAKES | {'yield_quantity': 2, 'yield_unit': 'layers'}
    with pytest.raises(InUseError, match="variant 'With cupcakes' of 'Tower' takes an amount of variant 'Vanilla"):
        repo.update_variant(conn, replace(cupcakes, operations=ops(layers)))


def test_a_stored_line_switched_to_a_variant_making_2_batches_takes_half_of_it(conn):
    # The base makes 1 cake, so "1 batch" of it is one whole sponge, stored as a multiple. Switched to Double, which
    # makes 2 batches, the typed "batch" is Double's own yield unit: half of it, as a line choosing Double saved now
    # is (stored as a share of Double's yield, "batch").
    base = recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Vanilla sponge', yield_quantity=1, yield_unit='cake'), minted_ids=()
    )
    doubled = double(conn, base)
    line = line_of(base.id, 1, 'batch')
    trifle = create_with_line(conn, 'Trifle', line)
    assert stored_line(conn, trifle.id).unit == 'x'
    big = variant(conn, trifle, 'Big', {'op': 'switch_sub_variant', 'line_id': line.id, 'variant_id': doubled.id})
    assert node_factor(conn, trifle.id, big.id) == pytest.approx(1 / 2)
    # Chosen directly and saved now, the same.
    direct = create_with_line(conn, 'Direct trifle', line_of(base.id, 1, 'batch', doubled.id))
    (node,) = resolution.scale_recipe(conn, direct.id, 1.0).sub_recipes
    assert node.factor == pytest.approx(1 / 2)
    # Double making 24 cupcakes instead would read "1 batch" as one whole sponge again: refused, naming the patch.
    with pytest.raises(InUseError, match="variant 'Big' of 'Trifle'"):
        repo.update_variant(conn, replace(doubled, operations=ops(CUPCAKES)))


def test_a_line_the_patch_adds_as_one_batch_and_switches_to_a_variant_making_2_batches_takes_half_of_it(conn):
    base = recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Vanilla sponge', yield_quantity=1, yield_unit='cake'), minted_ids=()
    )
    doubled = double(conn, base)
    pudding = recipe_repo.create_recipe(conn, Recipe(id=new_id(), title='Pudding'), minted_ids=())
    line_id, add = body(base.id, '1 batch', 'batch')
    layered = variant(
        conn, pudding, 'Layered', add, {'op': 'switch_sub_variant', 'line_id': line_id, 'variant_id': doubled.id}
    )
    # Stored against the base's 1 cake as a multiple, its typed word kept; read against Double's 2 batches, half.
    assert layered.operations[0].line.unit == 'x'
    assert node_factor(conn, pudding.id, layered.id) == pytest.approx(1 / 2)
    # Double dropping its own yields would make the added "1 batch" a whole 1-cake sponge again. Refused; the line's
    # amount is the patch's own, so the hint says to give it there.
    with pytest.raises(InUseError, match="variant 'Layered' of 'Pudding'") as refused:
        repo.update_variant(conn, replace(doubled, operations=ops({'op': 'set_meta', 'complexity': 2})))
    assert str(refused.value).endswith(
        '(a typed "batch" is read against a variant\'s own yield unit: give the amount in the patch, as a multiple '
        'such as "1 x" or a share such as "½ batch")'
    )


def test_a_v1_switch_to_a_variant_with_no_yield_of_its_own_reads_as_before(conn):
    # A variant setting no yield unit leaves a switched multiple alone: "1 batch" of a 1-cake sponge stays one whole.
    base = recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Vanilla sponge', yield_quantity=1, yield_unit='cake'), minted_ids=()
    )
    tagged = variant(conn, base, 'Tagged', {'op': 'set_meta', 'complexity': 2})
    line = line_of(base.id, 1, 'batch')
    trifle = create_with_line(conn, 'Trifle', line)
    plain = variant(conn, trifle, 'Plain', {'op': 'switch_sub_variant', 'line_id': line.id, 'variant_id': tagged.id})
    assert conn.execute('SELECT format_version FROM variant WHERE id = ?', (plain.id,)).fetchone()[0] == 1
    assert node_factor(conn, trifle.id, plain.id) == 1


def one_cake_sponge(conn) -> Recipe:
    return recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Vanilla sponge', yield_quantity=1, yield_unit='cake'), minted_ids=()
    )


def test_a_variant_taking_the_base_yield_as_its_own_is_refused_where_a_switched_one_batch_would_halve(conn):
    # Sponge makes 1 cake; Tagged (v1) sets no yield. Trifle's "1 batch" of the sponge is stored as a multiple: one
    # whole sponge. Plain (v1) switches it to Tagged, and Direct chooses Tagged on its own line, saved now.
    base = one_cake_sponge(conn)
    tagged = variant(conn, base, 'Tagged', {'op': 'set_meta', 'complexity': 2})
    line = line_of(base.id, 1, 'batch')
    trifle = create_with_line(conn, 'Trifle', line)
    plain = variant(conn, trifle, 'Plain', {'op': 'switch_sub_variant', 'line_id': line.id, 'variant_id': tagged.id})
    direct = create_with_line(conn, 'Direct', line_of(base.id, 1, 'batch', tagged.id))
    assert stored_line(conn, direct.id).unit == 'x'
    # The base now makes 2 batches: a multiple works with any yield, so both lines still take one whole sponge.
    recipe_repo.update_recipe(
        conn, replace(recipe_repo.get_recipe(conn, base.id), yield_quantity=2, yield_unit='batches'), minted_ids=()
    )
    assert node_factor(conn, trifle.id, plain.id) == 1
    # Tagged taking 2 batches as its own yield makes the same yields, but a patch's "1 batch" switched to a variant
    # with its own yield unit is read by its word: half of Tagged. Refused, naming Plain, as a yield change is.
    own = CUPCAKES | {'yield_quantity': 2, 'yield_unit': 'batches'}
    with pytest.raises(
        InUseError, match="variant 'Plain' of 'Trifle' takes an amount of variant 'Tagged'.*new yield"
    ) as refused:
        repo.update_variant(conn, replace(tagged, operations=ops({'op': 'set_meta', 'complexity': 2}, own)))
    # The word, not the yield, makes the difference: the hint says how to type the amount instead. Plain only switches
    # the stored line, so it holds no amount to retype until it replaces the line.
    assert str(refused.value).endswith(
        '(a typed "batch" is read against a variant\'s own yield unit: have the patch replace the line with its own '
        'amount, as a multiple such as "1 x" or a share such as "½ batch")'
    )
    assert node_factor(conn, trifle.id, plain.id) == 1
    # The stored line choosing Tagged is no reason to refuse: it was saved as a multiple, and reads so whatever the
    # variant's yields. Once Plain no longer switches the line, the edit is taken and Direct still takes one sponge.
    repo.update_variant(conn, replace(plain, operations=ops({'op': 'set_meta', 'complexity': 1})))
    repo.update_variant(conn, replace(tagged, operations=ops({'op': 'set_meta', 'complexity': 2}, own)))
    (node,) = resolution.scale_recipe(conn, direct.id, 1.0).sub_recipes
    assert node.factor == 1
    # A line choosing Tagged saved from now on is read against Tagged's 2 batches when saved: half of it.
    later = create_with_line(conn, 'Later', line_of(base.id, 1, 'batch', tagged.id))
    assert stored_line(conn, later.id).unit == 'batch'
    (node,) = resolution.scale_recipe(conn, later.id, 1.0).sub_recipes
    assert node.factor == pytest.approx(1 / 2)


def test_a_variant_dropping_its_own_yield_unit_is_refused_where_a_switched_one_batch_would_double(conn):
    # Sponge makes 1 cake; Own (v2) makes 2 batches of its own. Trifle's "1 batch" is stored as a multiple; Big
    # switches it to Own, where the typed word is Own's yield unit: half of Own.
    base = one_cake_sponge(conn)
    own = variant(conn, base, 'Own', CUPCAKES | {'yield_quantity': 2, 'yield_unit': 'batches'})
    line = line_of(base.id, 1, 'batch')
    trifle = create_with_line(conn, 'Trifle', line)
    big = variant(conn, trifle, 'Big', {'op': 'switch_sub_variant', 'line_id': line.id, 'variant_id': own.id})
    assert node_factor(conn, trifle.id, big.id) == pytest.approx(1 / 2)
    # The base now makes 2 batches too; Own's own yield is unchanged, so Big's line still takes half.
    recipe_repo.update_recipe(
        conn, replace(recipe_repo.get_recipe(conn, base.id), yield_quantity=2, yield_unit='batches'), minted_ids=()
    )
    assert node_factor(conn, trifle.id, big.id) == pytest.approx(1 / 2)
    # Own dropping its yields leaves the same 2 batches, the base's, but no own yield unit to read "batch" against:
    # the multiple would take one whole sponge, twice as much. Refused, naming Big.
    with pytest.raises(InUseError, match="variant 'Big' of 'Trifle' takes an amount of variant 'Own'.*new yield"):
        repo.update_variant(conn, replace(own, operations=ops({'op': 'set_meta', 'complexity': 2})))
    assert node_factor(conn, trifle.id, big.id) == pytest.approx(1 / 2)


def test_a_stored_line_switched_and_then_replaced_is_checked_against_the_variant_it_keeps(conn):
    # The replaced line keeps the variant the switch before it chose. 12 cupcakes cannot be taken from Double's 2
    # batches; of the 24-cupcake variant they are half of it.
    base = sponge(conn)
    doubled = double(conn, base)
    cupcakes = variant(conn, base, 'Vanilla cupcakes', CUPCAKES)
    line = line_of(base.id, 1, 'x')
    tower = create_with_line(conn, 'Tower', line)

    def switch_then_replace(to):
        cups = {'quantity_text': '12 cupcakes', 'quantity': 12, 'unit': 'cupcakes', 'sub_recipe_id': base.id}
        return (
            {'op': 'switch_sub_variant', 'line_id': line.id, 'variant_id': to.id},
            {'op': 'replace_line', 'line_id': line.id, 'line': cups},
        )

    with pytest.raises(InvalidFieldError, match='2 batches') as error:
        variant(conn, tower, 'Odd', *switch_then_replace(doubled))
    assert error.value.loc == ('operations', 0, 'variant_id')
    taken = variant(conn, tower, 'Cupcake tower', *switch_then_replace(cupcakes))
    assert node_factor(conn, tower.id, taken.id) == pytest.approx(1 / 2)
    # The cupcakes back to 2 layers would strand the replaced line: refused, naming the patch.
    layers = CUPCAKES | {'yield_quantity': 2, 'yield_unit': 'layers'}
    with pytest.raises(InUseError, match="variant 'Cupcake tower' of 'Tower'"):
        repo.update_variant(conn, replace(cupcakes, operations=ops(layers)))


def test_a_line_the_patch_adds_switches_and_removes_asks_for_nothing(conn):
    # 12 cupcakes switched to Double could not be taken, but the line is gone once the patch is applied.
    base = sponge(conn)
    doubled = double(conn, base)
    cupcakes = variant(conn, base, 'Vanilla cupcakes', CUPCAKES)
    tower = create_with_line(conn, 'Tower', line_of(base.id, 1, 'x'))
    line_id, add = body(base.id, '12 cupcakes', 'cupcakes')
    remove = {'op': 'remove_line', 'line_id': line_id}
    variant(
        conn, tower, 'Gone', add, {'op': 'switch_sub_variant', 'line_id': line_id, 'variant_id': doubled.id}, remove
    )
    switched = variant(
        conn,
        tower,
        'Gone too',
        add,
        {'op': 'switch_sub_variant', 'line_id': line_id, 'variant_id': cupcakes.id},
        remove,
    )
    # Nor does it hold the cupcakes' yields in place: 2 layers would leave no line of the patch without a factor.
    repo.update_variant(
        conn, replace(cupcakes, operations=ops(CUPCAKES | {'yield_quantity': 2, 'yield_unit': 'layers'}))
    )
    assert node_factor(conn, tower.id, switched.id) == 1  # the tower's own 1 x sponge


def retyped(conn, recipe_id, text):
    """The recipe saved with its one line's text retyped, its number and unit as the cook sent them."""
    recipe = recipe_repo.get_recipe(conn, recipe_id)
    (line,) = recipe.lines
    return recipe_repo.update_recipe(conn, replace(recipe, lines=(replace(line, quantity_text=text),)), minted_ids=())


def switched_trifle(conn, text, target):
    """Trifle with one line of `text` of the 1-cake sponge (stored as a multiple), and Big switching it to `target`."""
    base_id = conn.execute('SELECT base_recipe_id FROM variant WHERE id = ?', (target.id,)).fetchone()[0]
    line = replace(line_of(base_id, 1, 'x'), quantity_text=text)
    trifle = create_with_line(conn, 'Trifle', line)
    assert stored_line(conn, trifle.id).unit == 'x'
    big = variant(conn, trifle, 'Big', {'op': 'switch_sub_variant', 'line_id': line.id, 'variant_id': target.id})
    return trifle, big


def test_retyping_a_switched_line_as_one_batch_is_refused_where_the_patch_would_take_half(conn):
    # Of the 1-cake sponge, "1 x" and "1 batch" are both one whole sponge, stored the same. Big switches the line to
    # Double (2 batches of its own), where "1 batch" would be a share: half. Refused, naming Big; nothing changes.
    doubled = double(conn, one_cake_sponge(conn))
    trifle, big = switched_trifle(conn, '1 x', doubled)
    assert node_factor(conn, trifle.id, big.id) == 1
    with pytest.raises(InUseError) as refused:
        retyped(conn, trifle.id, '1 batch')
    assert str(refused.value) == (
        "variant 'Big' of 'Trifle' switches the line '1 x' to variant 'Double' of 'Vanilla sponge', making 2 batches: "
        "there '1 x' is a multiple of it, and '1 batch' is a share of its yield. Keep the text, or have the patch "
        'replace the line with its own amount (a multiple, such as "1 x", or a share, such as "½ batch")'
    )
    assert stored_line(conn, trifle.id).quantity_text == '1 x'
    assert node_factor(conn, trifle.id, big.id) == 1


def test_retyping_a_switched_one_batch_as_one_x_is_refused_where_the_patch_would_take_twice_as_much(conn):
    doubled = double(conn, one_cake_sponge(conn))
    trifle, big = switched_trifle(conn, '1 batch', doubled)
    assert node_factor(conn, trifle.id, big.id) == pytest.approx(1 / 2)
    with pytest.raises(InUseError, match="variant 'Big' of 'Trifle' switches the line '1 batch'.*'1 x' is a multiple"):
        retyped(conn, trifle.id, '1 x')
    assert node_factor(conn, trifle.id, big.id) == pytest.approx(1 / 2)


def test_retyping_a_switched_line_that_reads_the_same_is_taken(conn):
    # "1 batch" to "1 batches" is still Double's yield unit (half), "1 x" to "1" still a multiple (one whole); and a
    # variant setting no yield unit of its own reads the line as stored, whatever its text.
    base = one_cake_sponge(conn)
    doubled = double(conn, base)
    trifle, big = switched_trifle(conn, '1 batch', doubled)
    retyped(conn, trifle.id, '1 batches')
    assert node_factor(conn, trifle.id, big.id) == pytest.approx(1 / 2)
    tower, tall = switched_trifle(conn, '1 x', doubled)
    retyped(conn, tower.id, '1')
    assert node_factor(conn, tower.id, tall.id) == 1
    tagged = variant(conn, base, 'Tagged', {'op': 'set_meta', 'complexity': 2})
    plain, kept = switched_trifle(conn, '1 x', tagged)
    retyped(conn, plain.id, '1 batch')
    assert stored_line(conn, plain.id).quantity_text == '1 batch'
    assert node_factor(conn, plain.id, kept.id) == 1
