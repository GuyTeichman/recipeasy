"""Stale-patch detection (#29): a base edit that breaks a variant's patch marks the variant "needs review".

State is built through the repositories' own operations (create ingredients, create the base, add
variants, edit the base, fix the patch) on a really migrated database, using an invented sponge.
Expected values are worked out by hand in comments, not read from the code.
"""

import json
from dataclasses import replace

import pytest
from helpers import new_id

from recipeasy import db
from recipeasy.domain.catalogue import Ingredient, ItemSize, ItemWeight
from recipeasy.domain.errors import InUseError, InvalidFieldError, NotFoundError
from recipeasy.domain.patch import (
    AddLine,
    RemoveStep,
    ReplaceLine,
    ReplaceStep,
    RescaleLine,
    StaleOperation,
    StaleReason,
    SwitchSubVariant,
)
from recipeasy.domain.recipe import IngredientLine, Recipe, Step
from recipeasy.domain.variant import Variant, VariantReview
from recipeasy.repositories import catalogue, variant_review
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import variants as variant_repo

BACKDATED = '2000-01-01T00:00:00.000Z'


def add_ingredient(conn, name) -> Ingredient:
    found = catalogue.find_ingredient(conn, name)
    return found or catalogue.create_ingredient(conn, Ingredient(id=new_id(), name=name))


def grams(quantity, ingredient: Ingredient) -> IngredientLine:
    return IngredientLine(
        id=new_id(), position=0, quantity_text=f'{quantity} g', quantity=quantity, unit='g', ingredient_id=ingredient.id
    )


class Sponge:
    """A stored sponge (flour, butter, sugar; cream, fold, bake) and an oil variant that targets its butter."""

    def __init__(self, conn):
        flour, butter, sugar = (add_ingredient(conn, name) for name in ('Flour', 'Butter', 'Rock sugar'))
        self.oil = add_ingredient(conn, 'Sunflower oil')
        self.flour, self.butter, self.sugar = grams(200, flour), grams(200, butter), grams(180, sugar)
        self.cream = Step(id=new_id(), position=0, text='Cream the butter and sugar.')
        self.fold = Step(id=new_id(), position=1, text='Fold in the flour.')
        self.bake = Step(id=new_id(), position=2, text='Bake for 25 minutes.')
        recipe = Recipe(
            id=new_id(),
            title='Sponge',
            lines=(self.flour, self.butter, self.sugar),
            steps=(self.cream, self.fold, self.bake),
        )
        ids = {item.id for item in (*recipe.lines, *recipe.steps)}
        self.recipe = recipe_repo.create_recipe(conn, recipe, minted_ids=ids)
        self.swap_butter = ReplaceLine.model_validate(
            {
                'op': 'replace_line',
                'line_id': self.butter.id,
                'line': {'quantity_text': '1 cup', 'quantity': 1, 'unit': 'cup', 'ingredient_id': self.oil.id},
            }
        )
        self.whisk = ReplaceStep.model_validate(
            {'op': 'replace_step', 'step_id': self.cream.id, 'step': {'text': 'Whisk the oil and sugar.'}}
        )
        self.more_flour = RescaleLine(op='rescale_line', line_id=self.flour.id, factor=1.1)
        self.oil_sponge = create_variant(conn, self.recipe, 'Oil', (self.swap_butter, self.whisk, self.more_flour))
        # Touches only the sugar and the bake step, which the edits below keep.
        self.less_sugar = create_variant(
            conn, self.recipe, 'Less sugar', (RescaleLine(op='rescale_line', line_id=self.sugar.id, factor=0.5),)
        )


def create_variant(conn, base: Recipe, name, operations) -> Variant:
    return variant_repo.create_variant(
        conn, Variant(id=new_id(), base_recipe_id=base.id, name=name, operations=tuple(operations))
    )


def backdate(conn, variant: Variant) -> None:
    # So a bump of updated_at shows even within one millisecond.
    conn.execute('UPDATE variant SET updated_at = ? WHERE id = ?', (BACKDATED, variant.id))


def drop_butter_and_creaming(conn, sponge: Sponge) -> Recipe:
    """Edit the base: no butter line, no creaming step (the oil variant's operations 0 and 1 target them)."""
    stored = recipe_repo.get_recipe(conn, sponge.recipe.id)
    edited = replace(
        stored,
        lines=tuple(line for line in stored.lines if line.id != sponge.butter.id),
        steps=tuple(step for step in stored.steps if step.id != sponge.cream.id),
    )
    return recipe_repo.update_recipe(conn, edited, minted_ids=()).recipe


@pytest.fixture
def sponge(conn) -> Sponge:
    return Sponge(conn)


def test_new_variants_whose_targets_all_exist_are_ok(conn, sponge):
    for variant in (sponge.oil_sponge, sponge.less_sugar):
        assert variant.status == 'ok'
        assert variant_review.get_review(conn, variant.id) == VariantReview(
            variant_id=variant.id, status='ok', broken=()
        )


def test_removing_a_targeted_line_and_step_marks_the_variant_needs_review_with_the_broken_operations(conn, sponge):
    backdate(conn, sponge.oil_sponge)
    drop_butter_and_creaming(conn, sponge)

    review = variant_review.get_review(conn, sponge.oil_sponge.id)
    # Operation 0 replaced the butter line, operation 1 the creaming step; operation 2 (flour) still applies.
    assert review == VariantReview(
        variant_id=sponge.oil_sponge.id,
        status='needs_review',
        broken=(
            StaleOperation(0, sponge.swap_butter, sponge.butter.id, StaleReason.MISSING),
            StaleOperation(1, sponge.whisk, sponge.cream.id, StaleReason.MISSING),
        ),
    )

    stored = variant_repo.get_variant(conn, sponge.oil_sponge.id)
    assert stored.status == 'needs_review'
    # Only the status changes: the patch is kept as written, for the cook to fix, and it was not edited.
    assert (stored.name, stored.operations, stored.created_at, stored.updated_at) == (
        'Oil',
        (sponge.swap_butter, sponge.whisk, sponge.more_flour),
        sponge.oil_sponge.created_at,
        BACKDATED,
    )


def test_a_variant_whose_targets_survive_the_base_edit_stays_ok(conn, sponge):
    bake = Step(id=new_id(), position=0, text='Bake until pale.')
    other_base = Recipe(id=new_id(), title='Shortbread', lines=(grams(100, sponge.oil),), steps=(bake,))
    other_base = recipe_repo.create_recipe(conn, other_base, minted_ids={other_base.lines[0].id, bake.id})
    elsewhere = create_variant(conn, other_base, 'Gone', (RemoveStep(op='remove_step', step_id=bake.id),))
    # Its own base loses the step it removes: stale, and another recipe's edit must not touch it.
    recipe_repo.update_recipe(conn, replace(other_base, steps=()), minted_ids=())
    assert variant_repo.get_variant(conn, elsewhere.id).status == 'needs_review'
    backdate(conn, sponge.less_sugar)
    before = variant_repo.get_variant(conn, sponge.less_sugar.id)
    drop_butter_and_creaming(conn, sponge)
    assert variant_review.get_review(conn, sponge.less_sugar.id).status == 'ok'
    # Nothing about it changes, its updated_at included.
    assert variant_repo.get_variant(conn, sponge.less_sugar.id) == before
    assert before.updated_at == BACKDATED
    assert variant_repo.get_variant(conn, elsewhere.id).status == 'needs_review'


def test_the_status_is_written_in_the_base_edits_transaction(conn, sponge):
    with pytest.raises(RuntimeError), db.transaction(conn):
        drop_butter_and_creaming(conn, sponge)
        assert variant_repo.get_variant(conn, sponge.oil_sponge.id).status == 'needs_review'
        raise RuntimeError('a later step of the same save fails')
    # Rolled back together: the base keeps its butter, so the variant is ok again.
    assert [line.id for line in recipe_repo.get_recipe(conn, sponge.recipe.id).lines] == [
        sponge.flour.id,
        sponge.butter.id,
        sponge.sugar.id,
    ]
    assert variant_repo.get_variant(conn, sponge.oil_sponge.id).status == 'ok'


def test_fixing_the_patch_clears_the_status(conn, sponge):
    drop_butter_and_creaming(conn, sponge)
    broken = variant_repo.get_variant(conn, sponge.oil_sponge.id)

    # Dropping only the line swap leaves the step replacement broken, now at index 0.
    partly = variant_repo.update_variant(conn, replace(broken, operations=(sponge.whisk, sponge.more_flour)))
    assert partly.status == 'needs_review'
    assert variant_review.get_review(conn, broken.id).broken == (
        StaleOperation(0, sponge.whisk, sponge.cream.id, StaleReason.MISSING),
    )

    backdate(conn, partly)
    fixed = variant_repo.update_variant(conn, replace(partly, operations=(sponge.more_flour,)))
    assert (fixed.status, fixed.operations, fixed.name) == ('ok', (sponge.more_flour,), 'Oil')
    assert fixed.updated_at > BACKDATED
    assert variant_repo.get_variant(conn, broken.id) == fixed
    review = variant_review.get_review(conn, broken.id)
    assert (review.status, review.broken) == ('ok', ())


def test_a_saved_status_comes_from_the_patch_not_the_caller(conn, sponge):
    drop_butter_and_creaming(conn, sponge)
    broken = variant_repo.get_variant(conn, sponge.oil_sponge.id)
    # Claiming 'ok' does not clear a patch that still has stale operations ...
    assert variant_repo.update_variant(conn, replace(broken, status='ok')).status == 'needs_review'
    # ... and claiming 'needs_review' does not mark a clean one.
    clean = variant_repo.get_variant(conn, sponge.less_sugar.id)
    assert variant_repo.update_variant(conn, replace(clean, status='needs_review')).status == 'ok'


def test_a_new_variant_targeting_what_the_base_lacks_is_refused_by_the_save_itself(conn, sponge):
    # The repository's own save refuses it (#366), not only the routes calling it: nothing is stored.
    remove = RemoveStep(op='remove_step', step_id=new_id())
    with pytest.raises(InvalidFieldError) as error:
        variant_repo.create_variant(
            conn,
            Variant(id=new_id(), base_recipe_id=sponge.recipe.id, name='Odd', operations=(remove,), status='ok'),
        )
    assert error.value.loc == ('operations', 0, 'step_id')
    assert [v.name for v in variant_repo.list_variants(conn, sponge.recipe.id)] == ['Less sugar', 'Oil']


def test_an_update_newly_breaking_an_operation_is_refused_by_the_save_itself(conn, sponge):
    before = variant_repo.get_variant(conn, sponge.less_sugar.id)
    remove = RemoveStep(op='remove_step', step_id=new_id())
    with pytest.raises(InvalidFieldError) as error:
        variant_repo.update_variant(conn, replace(before, operations=(*before.operations, remove)))
    assert error.value.loc == ('operations', 1, 'step_id')
    assert variant_repo.get_variant(conn, sponge.less_sugar.id) == before


def test_the_review_of_an_unknown_variant_is_not_found(conn):
    with pytest.raises(NotFoundError):
        variant_review.get_review(conn, new_id())


# ---- sub-recipe variants: switching to one, deleting one, and derived tags across the tree ----


class JamSponge:
    """A jam sponge (2x jam) with a raspberry variant of the jam, and a variant of the sponge switching to it."""

    def __init__(self, conn):
        self.jam = recipe_repo.create_recipe(conn, Recipe(id=new_id(), title='Jam'), minted_ids=())
        self.raspberry = create_variant(conn, self.jam, 'Raspberry', ())
        jam_line = IngredientLine(
            id=new_id(), position=0, quantity_text='2', quantity=2, unit='x', sub_recipe_id=self.jam.id
        )
        recipe = Recipe(id=new_id(), title='Jam sponge', lines=(jam_line,))
        self.recipe = recipe_repo.create_recipe(conn, recipe, minted_ids={jam_line.id})
        self.jam_line = self.recipe.lines[0]
        self.switch = SwitchSubVariant(op='switch_sub_variant', line_id=self.jam_line.id, variant_id=self.raspberry.id)
        self.raspberry_sponge = create_variant(conn, self.recipe, 'Raspberry', (self.switch,))


def test_a_base_edit_that_lets_the_patch_apply_again_clears_needs_review(conn):
    jammy = JamSponge(conn)
    sugar = add_ingredient(conn, 'Rock sugar')
    # The jam line becomes plain sugar: switching its sub-recipe's variant no longer makes sense.
    as_sugar = replace(
        jammy.jam_line, sub_recipe_id=None, ingredient_id=sugar.id, quantity_text='400 g', quantity=400, unit='g'
    )
    recipe_repo.update_recipe(conn, replace(jammy.recipe, lines=(as_sugar,)), minted_ids=())
    assert variant_review.get_review(conn, jammy.raspberry_sponge.id) == VariantReview(
        variant_id=jammy.raspberry_sponge.id,
        status='needs_review',
        broken=(StaleOperation(0, jammy.switch, jammy.jam_line.id, StaleReason.NOT_A_SUB_RECIPE_LINE),),
    )
    assert variant_repo.get_variant(conn, jammy.raspberry_sponge.id).status == 'needs_review'
    # Putting the jam back (same line id) lets the switch apply again: the next base edit clears it.
    recipe_repo.update_recipe(conn, replace(jammy.recipe, lines=(jammy.jam_line,)), minted_ids=())
    assert variant_repo.get_variant(conn, jammy.raspberry_sponge.id).status == 'ok'
    assert variant_review.get_review(conn, jammy.raspberry_sponge.id).broken == ()


def test_deleting_a_variant_another_variant_switches_to_is_refused_naming_it(conn):
    jammy = JamSponge(conn)
    with pytest.raises(InUseError, match="variant 'Raspberry' of 'Jam'.*'Raspberry' of 'Jam sponge'"):
        variant_repo.delete_variant(conn, jammy.raspberry.id)
    assert variant_repo.get_variant(conn, jammy.raspberry.id) == jammy.raspberry
    assert variant_repo.get_variant(conn, jammy.raspberry_sponge.id).status == 'ok'
    # Once the switch is gone from the patch, the delete goes through.
    variant_repo.update_variant(conn, replace(jammy.raspberry_sponge, operations=()))
    variant_repo.delete_variant(conn, jammy.raspberry.id)
    with pytest.raises(NotFoundError):
        variant_repo.get_variant(conn, jammy.raspberry.id)


def test_the_switch_check_reads_past_operations_that_are_not_objects(conn):
    jammy = JamSponge(conn)
    # Corrupt rows (a scalar, a list) beside a real switch must neither raise nor hide the use.
    junk = json.dumps(
        [1, ['x'], {'op': 'switch_sub_variant', 'line_id': jammy.jam_line.id, 'variant_id': jammy.raspberry.id}]
    )
    conn.execute('UPDATE variant SET operations = ? WHERE id = ?', (junk, jammy.raspberry_sponge.id))
    with pytest.raises(InUseError, match="'Raspberry' of 'Jam sponge'"):
        variant_repo.delete_variant(conn, jammy.raspberry.id)


def test_derived_tags_hide_for_any_recipe_whose_tree_has_a_variant_needing_review(conn):
    jammy = JamSponge(conn)
    berries = add_ingredient(conn, 'Invented raspberries')
    fruit = grams(300, berries)
    jam = recipe_repo.update_recipe(conn, replace(jammy.jam, lines=(fruit,)), minted_ids={fruit.id}).recipe
    more_fruit = RescaleLine(op='rescale_line', line_id=fruit.id, factor=1.5)
    variant_repo.update_variant(conn, replace(jammy.raspberry, operations=(more_fruit,)))
    plain_jam_sponge = Recipe(id=new_id(), title='Plain jam sponge', lines=(replace(jammy.jam_line, id=new_id()),))
    plain = recipe_repo.create_recipe(conn, plain_jam_sponge, minted_ids={plain_jam_sponge.lines[0].id})
    raspberry_line = replace(jammy.jam_line, id=new_id(), sub_recipe_variant_id=jammy.raspberry.id)
    named = Recipe(id=new_id(), title='Raspberry jam sponge', lines=(raspberry_line,))
    named = recipe_repo.create_recipe(conn, named, minted_ids={raspberry_line.id})
    everything = [(jammy.recipe.id, jammy.raspberry_sponge.id), (named.id, None), (jam.id, jammy.raspberry.id)]
    assert [variant_review.derived_tags_hidden(conn, *pair) for pair in everything] == [False, False, False]

    # The jam loses the fruit line the raspberry variant rescales: it needs review ...
    recipe_repo.update_recipe(conn, replace(jam, lines=()), minted_ids=())
    assert variant_repo.get_variant(conn, jammy.raspberry.id).status == 'needs_review'
    # ... and every recipe resolving it hides derived tags: the variant itself, a variant switching to
    # it (whose own patch is clean, so it stays ok), and a base whose line names it.
    assert variant_repo.get_variant(conn, jammy.raspberry_sponge.id).status == 'ok'
    assert [variant_review.derived_tags_hidden(conn, *pair) for pair in everything] == [True, True, True]
    # The bases that use the jam itself, not the variant, still show them.
    assert variant_review.derived_tags_hidden(conn, jammy.recipe.id) is False
    assert variant_review.derived_tags_hidden(conn, plain.id) is False


# ---- unreadable patches, and ingredient changes ----


def test_a_base_edit_marks_a_variant_whose_operations_cannot_be_read_and_still_saves(conn, sponge):
    # A row a future version wrote (an op this version does not know) must not block editing its base.
    conn.execute(
        'UPDATE variant SET operations = ? WHERE id = ?',
        (json.dumps([{'op': 'from_the_future'}]), sponge.oil_sponge.id),
    )
    stored = recipe_repo.get_recipe(conn, sponge.recipe.id)
    assert recipe_repo.update_recipe(conn, replace(stored, title='Sponge 2'), minted_ids=()).recipe.title == 'Sponge 2'
    statuses = dict(conn.execute('SELECT name, status FROM variant WHERE base_recipe_id = ?', (sponge.recipe.id,)))
    assert statuses == {'Oil': 'needs_review', 'Less sugar': 'ok'}


def huge_egg_line(egg: Ingredient) -> IngredientLine:
    # 1e305 eggs: with no weight per egg their grams are unknown; at 1000 g each they are 1e308 g, still
    # a float, but x1000 (1e311 g) is not.
    return IngredientLine(
        id=new_id(), position=0, quantity_text='1' + '0' * 305, quantity=1e305, unit=None, ingredient_id=egg.id
    )


def test_an_ingredient_change_that_makes_a_rescale_overflow_marks_the_variants(conn, sponge):
    egg = add_ingredient(conn, 'Invented giant egg')
    big = huge_egg_line(egg)
    base = recipe_repo.create_recipe(conn, Recipe(id=new_id(), title='Egg cake', lines=(big,)), minted_ids={big.id})
    rescale = RescaleLine(op='rescale_line', line_id=big.id, factor=1000)
    on_base = create_variant(conn, base, 'Very big', (rescale,))
    # A variant of another recipe whose own patch adds the eggs, then rescales them.
    added = huge_egg_line(egg)
    add = AddLine.model_validate(
        {
            'op': 'add_line',
            'after_line_id': None,
            'line': {
                'id': added.id,
                'quantity': 1e305,
                'ingredient_id': egg.id,
            },
        }
    )
    grow = RescaleLine(op='rescale_line', line_id=added.id, factor=1000)
    in_patch = create_variant(conn, sponge.recipe, 'Egg heavy', (add, grow))
    assert (on_base.status, in_patch.status, variant_repo.get_variant(conn, sponge.less_sugar.id).status) == (
        'ok',
        'ok',
        'ok',
    )

    backdate(conn, sponge.less_sugar)
    weighed = replace(catalogue.get_ingredient(conn, egg.id), item_weights={ItemSize.EACH: ItemWeight(1000.0)})
    catalogue.update_ingredient(conn, weighed)
    assert variant_review.get_review(conn, on_base.id).broken == (
        StaleOperation(0, rescale, big.id, StaleReason.OUT_OF_RANGE),
    )
    assert variant_review.get_review(conn, in_patch.id).broken == (
        StaleOperation(1, grow, added.id, StaleReason.OUT_OF_RANGE),
    )
    assert variant_repo.get_variant(conn, on_base.id).status == 'needs_review'
    assert variant_repo.get_variant(conn, in_patch.id).status == 'needs_review'
    # A variant that uses no such egg is untouched.
    untouched = variant_repo.get_variant(conn, sponge.less_sugar.id)
    assert (untouched.status, untouched.updated_at) == ('ok', BACKDATED)
