"""Step input portions in the recipe repository (#76): stored with each input, kept or changed by an edit.

State is built through the repositories' own operations (create an ingredient, create a recipe, edit it) on a
really migrated database, using invented recipes and ingredients.
"""

import uuid
from dataclasses import replace

import pytest

from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.recipe import IngredientLine, Portion, Recipe, Step
from recipeasy.repositories import catalogue
from recipeasy.repositories import recipes as repo

HALF = Portion('fraction', 0.5)


def new_id() -> str:
    return str(uuid.uuid4())


def create_slice(conn, portions_spread=(), portions_top=()) -> Recipe:
    """A slice with 300 g jam and 200 g oats; step 1 spreads jam and oats, step 2 tops with jam and step 1."""
    jam = catalogue.create_ingredient(conn, Ingredient(id=new_id(), name='Apricot jam'))
    jam_line = IngredientLine(
        id=new_id(), position=0, quantity_text='300 g', quantity=300, unit='g', ingredient_id=jam.id
    )
    oats_line = IngredientLine(
        id=new_id(), position=1, quantity_text='200', quantity=200, unit='g', ingredient_id=jam.id
    )
    spread_id, top_id = new_id(), new_id()

    def by_role(portions):
        ids = {'jam': jam_line.id, 'oats': oats_line.id, 'spread': spread_id}
        return tuple((ids[role], portion) for role, portion in portions)

    steps = (
        Step(
            id=spread_id,
            position=0,
            text='Spread half the jam over the oats.',
            input_line_ids=(jam_line.id, oats_line.id),
            portions=by_role(portions_spread),
        ),
        Step(
            id=top_id,
            position=1,
            text='Top with the rest.',
            input_line_ids=(jam_line.id,),
            input_step_ids=(spread_id,),
            portions=by_role(portions_top),
        ),
    )
    recipe = Recipe(id=new_id(), title='Apricot slice', lines=(jam_line, oats_line), steps=steps)
    return repo.create_recipe(conn, recipe, minted_ids={jam_line.id, oats_line.id, spread_id, top_id})


def test_portions_are_stored_with_their_inputs_in_input_order(conn):
    stored = create_slice(
        conn,
        portions_spread=[('oats', Portion('amount', 120.0)), ('jam', HALF)],
        portions_top=[('spread', Portion('fraction', 1.0))],
    )
    jam, oats = stored.lines[0].id, stored.lines[1].id
    loaded = repo.get_recipe(conn, stored.id)
    assert loaded == stored
    # Read back in the inputs' own order (lines, then steps), whatever order they were given in.
    assert loaded.steps[0].portions == ((jam, HALF), (oats, Portion('amount', 120.0)))
    assert loaded.steps[1].portions == ((loaded.steps[0].id, Portion('fraction', 1.0)),)
    assert loaded.steps[0].input_line_ids == (jam, oats)


def test_an_input_with_no_portion_stores_none(conn):
    stored = create_slice(conn, portions_spread=[('jam', HALF)])
    rows = conn.execute(
        'SELECT line_id, from_step_id, portion_kind, portion_value FROM step_input WHERE recipe_id = ? ORDER BY rowid',
        (stored.id,),
    ).fetchall()
    jam, oats, spread = stored.lines[0].id, stored.lines[1].id, stored.steps[0].id
    assert [tuple(row) for row in rows] == [
        (jam, None, 'fraction', 0.5),
        (oats, None, None, None),
        (jam, None, None, None),
        (None, spread, None, None),
    ]


def test_an_edit_changes_and_clears_portions(conn):
    stored = create_slice(conn, portions_spread=[('jam', HALF)])
    jam = stored.lines[0].id
    spread, top = stored.steps
    edited = replace(
        stored,
        steps=(replace(spread, portions=()), replace(top, portions=((jam, Portion('amount', 150.0)),))),
    )
    saved = repo.update_recipe(conn, edited, minted_ids=()).recipe
    assert saved.steps[0].portions == ()
    assert saved.steps[1].portions == ((jam, Portion('amount', 150.0)),)
    assert repo.get_recipe(conn, stored.id) == saved


def test_a_portion_that_breaks_a_rule_is_refused_before_anything_is_written(conn):
    stored = create_slice(conn)
    spread, top = stored.steps
    bad = replace(stored, steps=(spread, replace(top, portions=((spread.id, Portion('amount', 10.0)),))))
    with pytest.raises(InvalidFieldError) as caught:
        repo.update_recipe(conn, bad, minted_ids=())
    assert caught.value.loc == ('steps', 1, 'portions', 0, 'kind')
    assert repo.get_recipe(conn, stored.id) == stored


def test_overused_portions_are_saved(conn):
    # ½ + 200 g of 300 g = 0.5 + 0.667 = 1.17: past the whole, but saved; it is flagged, not refused.
    stored = create_slice(conn, portions_spread=[('jam', HALF)], portions_top=[('jam', Portion('amount', 200.0))])
    loaded = repo.get_recipe(conn, stored.id)
    assert loaded.steps[1].portions == ((loaded.lines[0].id, Portion('amount', 200.0)),)
