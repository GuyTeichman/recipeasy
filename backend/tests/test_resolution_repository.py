"""Resolving and scaling stored recipes and variants, through `recipeasy.repositories.resolution`.

State is built through the repositories' own operations (create ingredients, create the base recipes,
then their variants, then edit a base) on a really migrated database, using an invented layer cake.
Expected values are worked out by hand in comments, not read from the code.
"""

import json
from dataclasses import replace

import pytest
from helpers import new_id

from recipeasy import db
from recipeasy.domain.catalogue import Ingredient, Tag
from recipeasy.domain.errors import NotFoundError
from recipeasy.domain.patch import (
    AddLine,
    AddTag,
    RemoveLine,
    ReplaceLine,
    StaleOperation,
    StaleReason,
    SwitchSubVariant,
)
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.scaling import SubRecipeCycleError
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import resolution as repo
from recipeasy.repositories import variants as variant_repo


def approx(value):
    return pytest.approx(value, rel=1e-12)


def add_ingredient(conn, name, **fields) -> Ingredient:
    """The ingredient of this name: the seeded catalogue's, if it has one, else a new one."""
    found = catalogue.find_ingredient(conn, name)
    return found or catalogue.create_ingredient(conn, Ingredient(id=new_id(), name=name, **fields))


def line(quantity, unit, **fields) -> IngredientLine:
    text = f'{quantity:g}' if unit in (None, 'x') else f'{quantity:g} {unit}'
    return IngredientLine(id=new_id(), position=0, quantity_text=text, quantity=quantity, unit=unit, **fields)


def create(conn, title, lines, **fields) -> Recipe:
    recipe = Recipe(id=new_id(), title=title, lines=tuple(lines), **fields)
    return recipe_repo.create_recipe(conn, recipe, minted_ids={item.id for item in recipe.lines})


def create_variant(conn, base: Recipe, name, operations) -> Variant:
    return variant_repo.create_variant(
        conn, Variant(id=new_id(), base_recipe_id=base.id, name=name, operations=tuple(operations))
    )


def replace_with(line_id, quantity, unit, ingredient: Ingredient) -> ReplaceLine:
    body = {'quantity_text': f'{quantity:g} {unit}', 'quantity': quantity, 'unit': unit, 'ingredient_id': ingredient.id}
    return ReplaceLine.model_validate({'op': 'replace_line', 'line_id': line_id, 'line': body})


class Bakery:
    """The stored layer cake (2x sponge + 400 g buttercream) and its vegan variants."""

    def __init__(self, conn):
        flour = add_ingredient(conn, 'Flour')
        butter = add_ingredient(conn, 'Butter', density_g_per_ml=0.911)
        self.icing = icing = add_ingredient(conn, 'Icing sugar')
        self.oil = add_ingredient(conn, 'Sunflower oil', density_g_per_ml=0.92)
        self.vegan_butter = add_ingredient(conn, 'Vegan butter')
        self.sponge = create(
            conn,
            'Sponge',
            [line(200, 'g', ingredient_id=flour.id), line(200, 'g', ingredient_id=butter.id)],
            yield_quantity=1,
            yield_unit='cake',
        )
        self.cream = create(
            conn,
            'Buttercream',
            [line(250, 'g', ingredient_id=butter.id), line(250, 'g', ingredient_id=icing.id)],
            yield_quantity=500,
            yield_unit='g',
        )
        self.cake = create(
            conn,
            'Layer cake',
            [line(2, 'x', sub_recipe_id=self.sponge.id), line(400, 'g', sub_recipe_id=self.cream.id)],
        )
        self.sponge_butter, self.cream_butter = self.sponge.lines[1].id, self.cream.lines[0].id
        self.cake_sponge, self.cake_cream = (stored.id for stored in self.cake.lines)
        self.vegan_sponge = create_variant(
            conn, self.sponge, 'Vegan', [replace_with(self.sponge_butter, 1, 'cup', self.oil)]
        )
        self.vegan_cream = create_variant(
            conn, self.cream, 'Vegan', [replace_with(self.cream_butter, 250, 'g', self.vegan_butter)]
        )
        self.vegan_tag = Tag(new_id(), 'Plant-based', 'type')
        # A tag is stored with the first recipe naming it; a variant then adds it by id.
        create(conn, 'Tag holder', [], tags=(self.vegan_tag,))
        self.vegan_cake = create_variant(
            conn,
            self.cake,
            'Vegan',
            [
                SwitchSubVariant(op='switch_sub_variant', line_id=self.cake_sponge, variant_id=self.vegan_sponge.id),
                SwitchSubVariant(op='switch_sub_variant', line_id=self.cake_cream, variant_id=self.vegan_cream.id),
                AddTag(op='add_tag', tag_id=self.vegan_tag.id),
            ],
        )


@pytest.fixture
def bakery(conn) -> Bakery:
    return Bakery(conn)


def test_vegan_layer_cake_is_vegan_sponge_plus_vegan_buttercream(conn, bakery):
    tree = repo.resolve_recipe(conn, bakery.cake.id, bakery.vegan_cake.id)
    assert (tree.recipe.id, tree.variant_id) == (bakery.cake.id, bakery.vegan_cake.id)
    assert [tag.name for tag in tree.recipe.tags] == ['Plant-based']
    sponge, cream = tree.sub_recipes
    assert (sponge.line_id, sponge.variant_id) == (bakery.cake_sponge, bakery.vegan_sponge.id)
    flour, oil = sponge.recipe.lines
    assert (flour.ingredient_name, flour.normalised_quantity) == ('Flour', 200)
    # 1 US cup = 236.5882365 ml.
    assert (oil.ingredient_name, oil.quantity, oil.unit) == ('Sunflower oil', 1, 'cup')
    assert (oil.normalised_quantity, oil.normalised_unit) == (approx(236.5882365), 'ml')
    assert (cream.line_id, cream.variant_id) == (bakery.cake_cream, bakery.vegan_cream.id)
    assert [(item.ingredient_name, item.quantity) for item in cream.recipe.lines] == [
        ('Vegan butter', 250),
        (bakery.icing.name, 250),  # the seeded catalogue may know it by another name
    ]
    assert tree.stale_by_variant() == {bakery.vegan_cake.id: (), bakery.vegan_sponge.id: (), bakery.vegan_cream.id: ()}


def test_the_base_resolves_with_its_sub_recipes_as_stored(conn, bakery):
    tree = repo.resolve_recipe(conn, bakery.cake.id)
    assert tree.recipe == recipe_repo.get_recipe(conn, bakery.cake.id)
    assert tree.variant_id is None
    assert [node.recipe for node in tree.sub_recipes] == [
        recipe_repo.get_recipe(conn, bakery.sponge.id),
        recipe_repo.get_recipe(conn, bakery.cream.id),
    ]


def test_scaling_a_variant_scales_its_sub_variants(conn, bakery):
    tree = repo.scale_loaded(conn, bakery.cake, 1.5, variant=bakery.vegan_cake)
    assert tree.variant_id == bakery.vegan_cake.id
    sponge, cream = tree.sub_recipes
    # 1.5 x 2 = 3 sponges, so 3 cups of oil; 1.5 x 400 g = 600 g of a 500 g batch = 1.2, so 300 g vegan butter.
    assert (sponge.variant_id, sponge.factor, sponge.recipe.lines[1].quantity) == (
        bakery.vegan_sponge.id,
        approx(3),
        approx(3),
    )
    assert (cream.variant_id, cream.factor, cream.recipe.lines[0].quantity) == (
        bakery.vegan_cream.id,
        approx(1.2),
        approx(300),
    )


def test_scaling_a_recipe_honours_the_variant_its_line_names(conn, bakery):
    party = create(conn, 'Party cake', [line(1, 'x', sub_recipe_id=bakery.sponge.id, sub_recipe_variant_id=None)])
    vegan_line = line(1, 'x', sub_recipe_id=bakery.sponge.id, sub_recipe_variant_id=bakery.vegan_sponge.id)
    vegan_party = create(conn, 'Vegan party cake', [vegan_line])
    assert repo.scale_recipe(conn, party.id, 2).sub_recipes[0].recipe.lines[1].ingredient_name == 'Butter'
    (sponge,) = repo.scale_recipe(conn, vegan_party.id, 2).sub_recipes
    assert (sponge.variant_id, sponge.recipe.lines[1].ingredient_name, sponge.recipe.lines[1].quantity) == (
        bakery.vegan_sponge.id,
        'Sunflower oil',
        approx(2),  # 1 cup x 2
    )


def test_a_base_edit_that_removes_a_targeted_line_makes_the_operation_stale(conn, bakery):
    # The base drops its butter line; the vegan sponge's replacement of it can no longer apply.
    sponge = recipe_repo.get_recipe(conn, bakery.sponge.id)
    recipe_repo.update_recipe(conn, replace(sponge, lines=sponge.lines[:1]), minted_ids=())
    tree = repo.resolve_recipe(conn, bakery.cake.id, bakery.vegan_cake.id)
    (operation,) = bakery.vegan_sponge.operations
    assert tree.stale_by_variant() == {
        bakery.vegan_cake.id: (),
        bakery.vegan_sponge.id: (StaleOperation(0, operation, bakery.sponge_butter, StaleReason.MISSING),),
        bakery.vegan_cream.id: (),
    }
    assert [item.ingredient_name for item in tree.sub_recipes[0].recipe.lines] == ['Flour']
    # The base edit recorded it (#29); the cake and cream variants are untouched.
    assert [variant_repo.get_variant(conn, v.id).status for v in (bakery.vegan_sponge, bakery.vegan_cake)] == [
        'needs_review',
        'ok',
    ]


def test_a_patch_naming_a_deleted_ingredient_reports_it_stale(conn, bakery):
    margarine = add_ingredient(conn, 'Invented margarine')
    swap = replace_with(bakery.cream_butter, 250, 'g', margarine)
    # A second operation stale from the start: only a database written past the save's checks holds one.
    variant = insert_unchecked(conn, bakery.cream, 'Margarine', [swap, RemoveLine(op='remove_line', line_id=new_id())])
    # Deleting it is refused now that a patch uses it; a database from before that check can still lack it.
    conn.execute('DELETE FROM ingredient WHERE id = ?', (margarine.id,))
    tree = repo.resolve_recipe(conn, bakery.cream.id, variant.id)
    assert tree.stale[0] == StaleOperation(0, swap, margarine.id, StaleReason.MISSING)
    assert tree.recipe.lines[0].ingredient_name == 'Butter'  # left as the base has it


def test_a_patch_naming_a_deleted_sub_recipe_reports_it_stale(conn, bakery):
    crumble = create(conn, 'Crumble', [], yield_quantity=300, yield_unit='g')
    added = {'id': new_id(), 'quantity_text': '1', 'quantity': 1, 'unit': 'x', 'sub_recipe_id': crumble.id}
    add = AddLine.model_validate({'op': 'add_line', 'after_line_id': None, 'line': added})
    variant = create_variant(conn, bakery.sponge, 'Crumble top', [add])
    # As above: written straight to the table, as a database from before deletes checked patches could be.
    conn.execute('DELETE FROM recipe WHERE id = ?', (crumble.id,))
    tree = repo.resolve_recipe(conn, bakery.sponge.id, variant.id)
    assert tree.stale == (StaleOperation(0, add, crumble.id, StaleReason.MISSING),)
    assert tree.sub_recipes == ()


def insert_unchecked(conn, base: Recipe, name, operations) -> Variant:
    """Write a variant straight to the table, past the repository's save-time checks."""
    variant_id = new_id()
    stored = json.dumps([op.model_dump(mode='json', exclude_unset=True) for op in operations])
    conn.execute(
        'INSERT INTO variant (id, base_recipe_id, name, name_key, format_version, operations, status) '
        "VALUES (?, ?, ?, ?, 1, ?, 'ok')",
        (variant_id, base.id, name, name.casefold(), stored),
    )
    return variant_repo.get_variant(conn, variant_id)


def test_a_cycle_through_a_selected_variant_is_refused(conn, bakery):
    # Saving refuses both of these variants now; a database from before those checks can still hold
    # them, and resolution must refuse the cycle whatever the variant repository lets through.
    added = {'id': new_id(), 'quantity_text': '1', 'quantity': 1, 'unit': 'x', 'sub_recipe_id': bakery.cake.id}
    add = AddLine.model_validate({'op': 'add_line', 'after_line_id': None, 'line': added})
    looping = insert_unchecked(conn, bakery.cream, 'Looping', [add])
    switch = SwitchSubVariant(op='switch_sub_variant', line_id=bakery.cake_cream, variant_id=looping.id)
    chooser = insert_unchecked(conn, bakery.cake, 'Chooser', [switch])
    with pytest.raises(SubRecipeCycleError):
        repo.resolve_recipe(conn, bakery.cake.id, chooser.id)


def test_a_resolve_reads_one_snapshot_of_the_database(conn, bakery, tmp_path, monkeypatch):
    # Another connection deletes the vegan sponge after the resolve has listed the variants but before
    # it reads that one. One snapshot means the resolve still sees the database as it was when it began.
    other = db.open_database(tmp_path / 'db')
    real_get_recipe = recipe_repo.get_recipe

    def get_recipe_while_another_deletes(connection, recipe_id):
        if recipe_id == bakery.sponge.id:
            other.execute('DELETE FROM variant WHERE id = ?', (bakery.vegan_sponge.id,))
        return real_get_recipe(connection, recipe_id)

    monkeypatch.setattr(recipe_repo, 'get_recipe', get_recipe_while_another_deletes)
    # The cake variant's switch still points at it, so only the patch refers to it: nothing stops the delete.
    tree = repo.resolve_recipe(conn, bakery.cake.id, bakery.vegan_cake.id)
    assert tree.sub_recipes[0].variant_id == bakery.vegan_sponge.id
    assert not conn.in_transaction
    other.close()


def test_a_resolve_inside_a_transaction_joins_it(conn, bakery):
    with db.transaction(conn):
        tree = repo.scale_loaded(conn, bakery.cake, 1, variant=bakery.vegan_cake)
        assert conn.in_transaction
    assert tree.sub_recipes[0].variant_id == bakery.vegan_sponge.id


def test_unknown_recipe_or_variant_is_not_found(conn, bakery):
    with pytest.raises(NotFoundError):
        repo.resolve_recipe(conn, new_id())
    with pytest.raises(NotFoundError):
        repo.resolve_recipe(conn, bakery.cake.id, new_id())


def test_a_variant_of_another_recipe_is_refused(conn, bakery):
    with pytest.raises(ValueError, match='not a variant of'):
        repo.resolve_recipe(conn, bakery.cake.id, bakery.vegan_sponge.id)
