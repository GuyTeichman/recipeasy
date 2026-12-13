"""Stale-patch detection (#29): a base edit that breaks a variant's patch marks the variant "needs review".

State is built through the repositories' own operations (create ingredients, create the base, add
variants, edit the base, fix the patch) on a really migrated database, using an invented sponge.
Expected values are worked out by hand in comments, not read from the code.
"""

import uuid
from dataclasses import replace

import pytest

from recipeasy import db
from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.errors import NotFoundError
from recipeasy.domain.patch import RemoveStep, ReplaceLine, ReplaceStep, RescaleLine, StaleOperation, StaleReason
from recipeasy.domain.recipe import IngredientLine, Recipe, Step
from recipeasy.domain.variant import Variant, VariantReview
from recipeasy.repositories import catalogue, variant_review
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import variants as variant_repo

BACKDATED = '2000-01-01T00:00:00.000Z'


def new_id() -> str:
    return str(uuid.uuid4())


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
        flour, butter, sugar = (add_ingredient(conn, name) for name in ('Flour', 'Butter', 'Caster sugar'))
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
    return recipe_repo.update_recipe(conn, edited, minted_ids=())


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
    assert review.derived_tags_hidden is True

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
    other_base = Recipe(id=new_id(), title='Shortbread', lines=(grams(100, sponge.oil),))
    other_base = recipe_repo.create_recipe(conn, other_base, minted_ids={other_base.lines[0].id})
    elsewhere = create_variant(
        conn, other_base, 'Gone', (RemoveStep(op='remove_step', step_id=new_id()),)
    )  # stale from the start; another recipe's edit must not touch it
    drop_butter_and_creaming(conn, sponge)
    assert variant_review.get_review(conn, sponge.less_sugar.id).status == 'ok'
    assert variant_repo.get_variant(conn, sponge.less_sugar.id).status == 'ok'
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
    assert (review.status, review.broken, review.derived_tags_hidden) == ('ok', (), False)


def test_a_saved_status_comes_from_the_patch_not_the_caller(conn, sponge):
    drop_butter_and_creaming(conn, sponge)
    broken = variant_repo.get_variant(conn, sponge.oil_sponge.id)
    # Claiming 'ok' does not clear a patch that still has stale operations ...
    assert variant_repo.update_variant(conn, replace(broken, status='ok')).status == 'needs_review'
    # ... and claiming 'needs_review' does not mark a clean one.
    clean = variant_repo.get_variant(conn, sponge.less_sugar.id)
    assert variant_repo.update_variant(conn, replace(clean, status='needs_review')).status == 'ok'


def test_a_new_variant_targeting_what_the_base_lacks_needs_review_at_once(conn, sponge):
    gone = new_id()
    remove = RemoveStep(op='remove_step', step_id=gone)
    created = variant_repo.create_variant(
        conn,
        Variant(id=new_id(), base_recipe_id=sponge.recipe.id, name='Odd', operations=(remove,), status='ok'),
    )
    assert created.status == 'needs_review'
    assert variant_review.get_review(conn, created.id).broken == (StaleOperation(0, remove, gone, StaleReason.MISSING),)


def test_the_review_of_an_unknown_variant_is_not_found(conn):
    with pytest.raises(NotFoundError):
        variant_review.get_review(conn, new_id())
