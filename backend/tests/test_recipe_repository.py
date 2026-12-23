"""The recipe repository: recipes with their lines, steps and tags, through `recipeasy.repositories.recipes`.

State is built through the repositories' own operations (create an ingredient, create a recipe, then
update it) on a really migrated database, using invented recipes and ingredients.
Expected values are worked out by hand in comments, not read from the code.
"""

import uuid
from dataclasses import replace

import pytest

from recipeasy import db
from recipeasy.domain.catalogue import Ingredient, ItemSize, ItemWeight, Tag
from recipeasy.domain.errors import CycleError, InUseError, InvalidFieldError, NotFoundError
from recipeasy.domain.recipe import ExtraYield, IngredientLine, Recipe, Step
from recipeasy.repositories import catalogue
from recipeasy.repositories import recipe_photos as photos_repo
from recipeasy.repositories import recipes as repo


def new_id() -> str:
    return str(uuid.uuid4())


def add_ingredient(conn, name, **fields) -> Ingredient:
    return catalogue.create_ingredient(conn, Ingredient(id=new_id(), name=name, **fields))


def new_line(quantity=None, unit=None, **fields) -> IngredientLine:
    return IngredientLine(id=new_id(), position=0, quantity=quantity, unit=unit, **fields)


def new_step(text, **fields) -> Step:
    return Step(id=new_id(), position=0, text=text, **fields)


def create(conn, title='Quince tart', **fields) -> Recipe:
    """Create a recipe whose lines and steps are all new, as the API does for a POST."""
    recipe = Recipe(id=new_id(), title=title, **fields)
    minted = {item.id for item in (*recipe.lines, *recipe.steps)}
    return repo.create_recipe(conn, recipe, minted_ids=minted)


def update(conn, recipe: Recipe, *, new=()) -> Recipe:
    """Save an edited recipe; `new` are the lines and steps added in this edit."""
    return repo.update_recipe(conn, recipe, minted_ids={item.id for item in new}).recipe


@pytest.fixture
def quince(conn):
    return add_ingredient(conn, 'Quince paste', density_g_per_ml=1.3)


@pytest.fixture
def egg(conn):
    return add_ingredient(
        conn,
        'Quail egg',
        default_item_size=ItemSize.EACH,
        item_weights={ItemSize.EACH: ItemWeight(9.0)},
    )


# ---- create and read back ----


def test_created_recipe_reads_back_with_every_field(conn, quince, egg):
    paste = new_line(
        150,
        'g',
        quantity_text='150',
        ingredient_id=quince.id,
        prep_note='softened',
        group_label='Filling',
        optional=True,
    )
    eggs = new_line(4, None, quantity_text='4', ingredient_id=egg.id)
    mix = new_step('Beat the paste with the eggs.', duration_s=120, input_line_ids=(paste.id, eggs.id))
    bake = new_step('Bake.', duration_s=1500, temperature=180.0, temperature_unit='C', input_step_ids=(mix.id,))
    created = create(
        conn,
        description='A small tart.',
        yield_quantity=8,
        yield_unit='slices',
        tin_size='20 cm round',
        work_time_s=1200,
        total_time_s=3600,
        complexity=4,
        source='invented',
        notes='Best the next day.',
        lines=(paste, eggs),
        steps=(mix, bake),
        tags=(Tag(new_id(), 'Dessert', 'type'),),
    )

    stored = repo.get_recipe(conn, created.id)
    assert stored == created
    assert (stored.title, stored.description, stored.yield_quantity, stored.yield_unit) == (
        'Quince tart',
        'A small tart.',
        8,
        'slices',
    )
    assert (stored.tin_size, stored.work_time_s, stored.total_time_s, stored.complexity) == (
        '20 cm round',
        1200,
        3600,
        4,
    )
    assert (stored.source, stored.notes, stored.photo) == ('invented', 'Best the next day.', None)
    assert stored.created_at is not None and stored.created_at == stored.updated_at
    assert [line.id for line in stored.lines] == [paste.id, eggs.id]
    assert [line.position for line in stored.lines] == [0, 1]
    first = stored.lines[0]
    assert (first.quantity_text, first.quantity, first.unit, first.ingredient_id, first.ingredient_name) == (
        '150',
        150,
        'g',
        quince.id,
        'Quince paste',
    )
    assert (first.prep_note, first.group_label, first.optional) == ('softened', 'Filling', True)
    assert [step.id for step in stored.steps] == [mix.id, bake.id]
    assert stored.steps[0].input_line_ids == (paste.id, eggs.id)
    assert stored.steps[1].input_step_ids == (mix.id,)
    assert (stored.steps[1].temperature, stored.steps[1].temperature_unit, stored.steps[1].duration_s) == (
        180.0,
        'C',
        1500,
    )
    assert [(t.name, t.kind) for t in stored.tags] == [('Dessert', 'type')]


def test_normalised_quantity_is_computed_on_save(conn, quince, egg):
    garlic = add_ingredient(conn, 'Wild garlic bulb')  # no weight per item
    created = create(
        conn,
        lines=(
            new_line(0.25, 'kg', ingredient_id=quince.id),  # 0.25 kg = 250 g
            new_line(2, 'tbsp', ingredient_id=quince.id),  # 2 US tbsp = 2 * 14.78676478125 = 29.5735295625 ml
            new_line(4, None, ingredient_id=egg.id),  # 4 quail eggs * 9 g = 36 g
            new_line(2, 'cloves', ingredient_id=garlic.id),  # no weight per item: unknown
            new_line(1, 'tin', ingredient_id=quince.id),  # free-text unit: unknown
            new_line(None, None, ingredient_id=quince.id, quantity_text='to taste'),
        ),
    )
    stored = [(line.normalised_quantity, line.normalised_unit) for line in repo.get_recipe(conn, created.id).lines]
    assert stored == [
        (pytest.approx(250.0), 'g'),
        (pytest.approx(29.5735295625), 'ml'),
        (pytest.approx(36.0), 'g'),
        (None, None),
        (None, None),
        (None, None),
    ]


def test_normalised_quantity_is_recomputed_when_a_line_changes(conn, quince):
    created = create(conn, lines=(new_line(100, 'g', ingredient_id=quince.id),))
    edited = replace(created, lines=(replace(created.lines[0], quantity=1.5, unit='kg'),))
    saved = update(conn, edited)
    assert (saved.lines[0].normalised_quantity, saved.lines[0].normalised_unit) == (pytest.approx(1500.0), 'g')


def test_client_supplied_normalised_quantity_is_ignored(conn, quince):
    line = new_line(100, 'g', ingredient_id=quince.id, normalised_quantity=999.0, normalised_unit='ml')
    created = create(conn, lines=(line,))
    assert (created.lines[0].normalised_quantity, created.lines[0].normalised_unit) == (pytest.approx(100.0), 'g')


def test_get_missing_recipe_raises_not_found(conn):
    with pytest.raises(NotFoundError):
        repo.get_recipe(conn, new_id())


def test_list_recipes_orders_by_title_case_insensitively(conn):
    for title in ('rhubarb fool', 'Apple crumble', 'Medlar jelly'):
        create(conn, title)
    assert [r.title for r in repo.list_recipes(conn)] == ['Apple crumble', 'Medlar jelly', 'rhubarb fool']


# ---- update: stable ids ----


def test_update_keeps_ids_when_lines_and_steps_are_edited_and_reordered(conn, quince, egg):
    paste, eggs = new_line(150, 'g', ingredient_id=quince.id), new_line(4, None, ingredient_id=egg.id)
    mix, bake = new_step('Mix.', input_line_ids=(paste.id, eggs.id)), new_step('Bake.')
    created = create(conn, lines=(paste, eggs), steps=(mix, bake))

    edited = replace(
        created,
        lines=(replace(created.lines[1], quantity=6), replace(created.lines[0], prep_note='warmed')),
        steps=(replace(created.steps[1], text='Bake until set.'), created.steps[0]),
    )
    saved = update(conn, edited)

    assert [line.id for line in saved.lines] == [eggs.id, paste.id]
    assert [line.position for line in saved.lines] == [0, 1]
    assert (saved.lines[0].quantity, saved.lines[0].normalised_quantity) == (6, pytest.approx(54.0))  # 6 * 9 g
    assert saved.lines[1].prep_note == 'warmed'
    assert [step.id for step in saved.steps] == [bake.id, mix.id]
    assert saved.steps[0].text == 'Bake until set.'
    assert saved.steps[1].input_line_ids == (paste.id, eggs.id)  # inputs follow the ids, not positions
    assert repo.get_recipe(conn, created.id) == saved


def test_update_adds_new_lines_and_steps_and_removes_omitted_ones(conn, quince, egg):
    paste, eggs = new_line(150, 'g', ingredient_id=quince.id), new_line(4, None, ingredient_id=egg.id)
    mix = new_step('Mix.', input_line_ids=(paste.id, eggs.id))
    created = create(conn, lines=(paste, eggs), steps=(mix,))

    extra = new_line(20, 'g', ingredient_id=quince.id)
    rest = new_step('Rest.', input_step_ids=(mix.id,))
    saved = update(
        conn,
        replace(
            created,
            lines=(created.lines[0], extra),
            steps=(replace(created.steps[0], input_line_ids=(paste.id, extra.id)), rest),
        ),
        new=(extra, rest),
    )

    assert [line.id for line in saved.lines] == [paste.id, extra.id]
    assert [step.id for step in saved.steps] == [mix.id, rest.id]
    assert saved.steps[0].input_line_ids == (paste.id, extra.id)
    assert saved.steps[1].input_step_ids == (mix.id,)
    assert conn.execute('SELECT count(*) FROM ingredient_line WHERE id = ?', (eggs.id,)).fetchone()[0] == 0


def test_removing_a_line_drops_it_from_step_inputs(conn, quince, egg):
    paste, eggs = new_line(150, 'g', ingredient_id=quince.id), new_line(4, None, ingredient_id=egg.id)
    created = create(conn, lines=(paste, eggs), steps=(new_step('Mix.', input_line_ids=(paste.id, eggs.id)),))
    saved = update(
        conn,
        replace(created, lines=(created.lines[0],), steps=(replace(created.steps[0], input_line_ids=(paste.id,)),)),
    )
    assert saved.steps[0].input_line_ids == (paste.id,)


def test_line_id_of_another_recipe_is_refused(conn, quince):
    other = create(conn, 'Medlar jelly', lines=(new_line(1, 'kg', ingredient_id=quince.id),))
    mine = create(conn, lines=(new_line(100, 'g', ingredient_id=quince.id),))
    stolen = replace(other.lines[0], position=1)
    with pytest.raises(InvalidFieldError, match='another recipe') as error:
        update(conn, replace(mine, lines=(mine.lines[0], stolen)))
    assert error.value.loc == ('lines', 1, 'id')
    assert repo.get_recipe(conn, other.id) == other
    assert repo.get_recipe(conn, mine.id) == mine


def test_step_id_of_another_recipe_is_refused(conn):
    other = create(conn, 'Medlar jelly', steps=(new_step('Strain overnight.'),))
    mine = create(conn)
    with pytest.raises(InvalidFieldError, match='another recipe') as error:
        update(conn, replace(mine, steps=(other.steps[0],)))
    assert error.value.loc == ('steps', 0, 'id')
    assert repo.get_recipe(conn, other.id) == other


def test_unknown_line_id_not_minted_by_the_app_is_refused(conn, quince):
    mine = create(conn)
    with pytest.raises(InvalidFieldError, match='no line') as error:
        update(conn, replace(mine, lines=(new_line(1, 'g', ingredient_id=quince.id),)))  # not passed as new
    assert error.value.loc == ('lines', 0, 'id')


def test_repeated_line_id_is_refused(conn, quince):
    mine = create(conn, lines=(new_line(1, 'g', ingredient_id=quince.id),))
    with pytest.raises(InvalidFieldError, match='twice') as error:
        update(conn, replace(mine, lines=(mine.lines[0], mine.lines[0])))
    assert error.value.loc == ('lines', 1, 'id')


def test_update_changes_metadata_and_tags_and_bumps_updated_at(conn):
    created = create(conn, yield_label='one tart', tags=(Tag(new_id(), 'Dessert', 'type'),))
    # Back-date the stored timestamp: create and update can land in the same millisecond.
    conn.execute("UPDATE recipe SET updated_at = '2000-01-01T00:00:00.000Z' WHERE id = ?", (created.id,))
    saved = update(
        conn,
        replace(
            created,
            title='Quince and almond tart',
            yield_label=None,
            yield_quantity=500,
            yield_unit='g',
            complexity=6,
            tags=(Tag(new_id(), 'Autumn', 'occasion'),),
        ),
    )
    assert (saved.title, saved.yield_label, saved.yield_quantity, saved.yield_unit, saved.complexity) == (
        'Quince and almond tart',
        None,
        500,
        'g',
        6,
    )
    assert [(t.name, t.kind) for t in saved.tags] == [('Autumn', 'occasion')]
    assert saved.created_at == created.created_at
    assert saved.updated_at > '2000-01-01T00:00:00.000Z'


def test_update_missing_recipe_raises_not_found(conn):
    with pytest.raises(NotFoundError):
        update(conn, Recipe(id=new_id(), title='Ghost'))


def test_failed_update_changes_nothing(conn, quince):
    created = create(conn, lines=(new_line(100, 'g', ingredient_id=quince.id),))
    bad = new_line(1, 'g', ingredient_id=new_id())
    with pytest.raises(InvalidFieldError):
        update(conn, replace(created, title='Renamed', lines=(created.lines[0], bad)), new=(bad,))
    assert repo.get_recipe(conn, created.id) == created


# ---- validation ----


def test_unknown_ingredient_is_invalid(conn):
    with pytest.raises(InvalidFieldError) as error:
        create(conn, lines=(new_line(1, 'g', ingredient_id=new_id()),))
    assert error.value.loc == ('lines', 0, 'ingredient_id')


def test_unknown_sub_recipe_is_invalid(conn):
    with pytest.raises(InvalidFieldError) as error:
        create(conn, lines=(new_line(1, 'x', sub_recipe_id=new_id()),))
    assert error.value.loc == ('lines', 0, 'sub_recipe_id')


@pytest.mark.parametrize(
    ('fields', 'loc'),
    [
        ({'title': ' \t'}, ('title',)),
        ({'yield_quantity': 2, 'yield_unit': 'kg', 'yield_label': 'two tarts'}, ('yield_label',)),
        ({'yield_label': '  '}, ('yield_label',)),
        ({'yield_quantity': 2, 'yield_unit': ' '}, ('yield_unit',)),
        ({'tin_size': ''}, ('tin_size',)),
        ({'work_time_s': 600, 'total_time_s': 300}, ('total_time_s',)),
        ({'lines': (new_line(1, 'g'),)}, ('lines', 0, 'ingredient_id')),  # neither ingredient nor sub-recipe
        ({'steps': (new_step('  '),)}, ('steps', 0, 'text')),
        ({'steps': (new_step('Bake.', temperature=180.0),)}, ('steps', 0, 'temperature_unit')),
        ({'tags': (Tag(new_id(), 'Dessert', 'type'), Tag(new_id(), ' DESSERT', 'type'))}, ('tags', 1, 'name')),
    ],
)
def test_invalid_recipe_is_refused_with_the_field_path(conn, fields, loc):
    with pytest.raises(InvalidFieldError) as error:
        create(conn, **fields)
    assert error.value.loc == loc


def test_line_with_both_ingredient_and_sub_recipe_is_invalid(conn, quince):
    sponge = create(conn, 'Sponge')
    with pytest.raises(InvalidFieldError) as error:
        create(conn, lines=(new_line(1, 'x', ingredient_id=quince.id, sub_recipe_id=sponge.id),))
    assert error.value.loc == ('lines', 0, 'ingredient_id')


def test_item_size_on_a_sub_recipe_line_is_invalid(conn):
    sponge = create(conn, 'Sponge')
    with pytest.raises(InvalidFieldError) as error:
        create(conn, lines=(new_line(1, 'x', sub_recipe_id=sponge.id, item_size='l'),))
    assert error.value.loc == ('lines', 0, 'item_size')


def test_step_input_must_be_a_line_of_the_recipe(conn):
    with pytest.raises(InvalidFieldError) as error:
        create(conn, steps=(new_step('Mix.', input_line_ids=(new_id(),)),))
    assert error.value.loc == ('steps', 0, 'input_line_ids', 0)


def test_step_input_must_be_an_earlier_step(conn):
    later = new_step('Bake.')
    with pytest.raises(InvalidFieldError, match='earlier') as error:
        create(conn, steps=(new_step('Mix.', input_step_ids=(later.id,)), later))
    assert error.value.loc == ('steps', 0, 'input_step_ids', 0)


# ---- tags ----


def test_tag_is_reused_by_name_key_across_recipes(conn):
    first = create(conn, 'Quince tart', tags=(Tag(new_id(), 'Dessert', 'type'),))
    second = create(conn, 'Medlar jelly', tags=(Tag(new_id(), ' dessert ', 'type'),))
    assert second.tags == first.tags  # same id, and the name as first typed
    assert conn.execute("SELECT count(*) FROM tag WHERE name_key = 'dessert'").fetchone()[0] == 1


def test_tag_named_like_one_of_another_kind_is_invalid(conn):
    create(conn, 'Quince tart', tags=(Tag(new_id(), 'Autumn', 'occasion'),))
    with pytest.raises(InvalidFieldError, match='occasion') as error:
        create(conn, 'Medlar jelly', tags=(Tag(new_id(), 'autumn', 'cuisine'),))
    assert error.value.loc == ('tags', 0, 'kind')


# ---- sub-recipes: cycles and deletion ----


def test_recipe_cannot_be_its_own_sub_recipe(conn):
    tart = create(conn)
    itself = new_line(1, 'x', sub_recipe_id=tart.id)
    with pytest.raises(CycleError):
        update(conn, replace(tart, lines=(itself,)), new=(itself,))
    assert repo.get_recipe(conn, tart.id) == tart


def test_three_level_cycle_is_refused(conn):
    # cream <- sponge <- cake; then making cream contain cake would loop cake -> sponge -> cream -> cake.
    cream = create(conn, 'Cream')
    sponge_line = new_line(1, 'x', sub_recipe_id=cream.id)
    sponge = create(conn, 'Sponge', lines=(sponge_line,))
    cake = create(conn, 'Layer cake', lines=(new_line(2, 'x', sub_recipe_id=sponge.id),))
    loop = new_line(1, 'x', sub_recipe_id=cake.id)
    with pytest.raises(CycleError, match='Layer cake'):
        update(conn, replace(cream, lines=(loop,)), new=(loop,))
    assert repo.get_recipe(conn, cream.id) == cream


def test_sub_recipe_used_twice_without_a_cycle_is_fine(conn):
    cream = create(conn, 'Cream', yield_quantity=1, yield_unit='kg')
    sponge = create(conn, 'Sponge', lines=(new_line(1, 'x', sub_recipe_id=cream.id),))
    cake = create(
        conn,
        'Layer cake',
        lines=(new_line(2, 'x', sub_recipe_id=sponge.id), new_line(400, 'g', sub_recipe_id=cream.id)),
    )
    assert [line.sub_recipe_id for line in cake.lines] == [sponge.id, cream.id]
    assert (cake.lines[1].normalised_quantity, cake.lines[1].normalised_unit) == (pytest.approx(400.0), 'g')
    assert (cake.lines[0].normalised_quantity, cake.lines[0].normalised_unit) == (None, None)


def test_amount_of_a_sub_recipe_whose_yield_converts_is_saved_with_that_yield(conn):
    cream = create(conn, 'Cream', yield_quantity=1, yield_unit='kg')
    cake = create(conn, 'Layer cake', lines=(new_line(400, 'g', sub_recipe_id=cream.id),))
    (stored,) = repo.get_recipe(conn, cake.id).lines
    assert (stored.quantity, stored.unit, stored.sub_recipe_id) == (400, 'g', cream.id)
    # Read with the line, so a factor can be worked out: 400 g of 1 kg is 0.4 of the cream.
    assert (stored.sub_recipe_yield_quantity, stored.sub_recipe_yield_unit) == (1, 'kg')


def test_ingredient_and_multiple_lines_read_their_sub_recipe_yield_as_given(conn, quince):
    sponge = create(conn, 'Sponge', yield_quantity=24, yield_unit='slices')
    plain = create(conn, 'Plain')
    cake = create(
        conn,
        'Layer cake',
        lines=(
            new_line(2, 'x', sub_recipe_id=sponge.id),
            new_line(1, 'x', sub_recipe_id=plain.id),
            new_line(10, 'g', ingredient_id=quince.id),
        ),
    )
    yields = [(line.sub_recipe_yield_quantity, line.sub_recipe_yield_unit) for line in cake.lines]
    assert yields == [(24, 'slices'), (None, None), (None, None)]


def test_amount_the_sub_recipe_yield_cannot_convert_to_is_invalid_on_the_unit(conn, quince):
    cookies = create(conn, 'Shortbread', yield_quantity=24, yield_unit='cookies')
    with pytest.raises(InvalidFieldError, match='cookies') as error:
        create(
            conn,
            'Trifle',
            lines=(new_line(10, 'g', ingredient_id=quince.id), new_line(400, 'g', sub_recipe_id=cookies.id)),
        )
    assert error.value.loc == ('lines', 1, 'unit')
    assert repo.list_recipes(conn) == [cookies]


def test_amount_of_a_sub_recipe_without_a_yield_quantity_is_invalid(conn):
    cream = create(conn, 'Cream', yield_label='enough for one cake')
    with pytest.raises(InvalidFieldError, match='Cream') as error:
        create(conn, 'Layer cake', lines=(new_line(400, 'g', sub_recipe_id=cream.id),))
    assert error.value.loc == ('lines', 0, 'unit')


def test_counted_amount_of_a_free_text_yield_in_the_same_word_is_saved(conn):
    cookies = create(conn, 'Shortbread', yield_quantity=24, yield_unit='cookies')
    trifle = create(conn, 'Trifle', lines=(new_line(6, 'cookies', sub_recipe_id=cookies.id),))
    assert trifle.lines[0].unit == 'cookies'


def test_sub_recipe_line_without_a_quantity_is_saved_as_needed(conn):
    # An optional garnish "as needed": no amount, so no factor; scaling shows it unscaled.
    ganache = create(conn, 'Ganache', yield_quantity=300, yield_unit='g')
    cake = create(
        conn,
        'Layer cake',
        lines=(new_line(None, None, quantity_text='as needed', sub_recipe_id=ganache.id, optional=True),),
    )
    (stored,) = repo.get_recipe(conn, cake.id).lines
    assert (stored.quantity, stored.unit, stored.quantity_text, stored.optional) == (None, None, 'as needed', True)
    assert (stored.normalised_quantity, stored.normalised_unit) == (None, None)


def test_number_typed_without_a_quantity_is_invalid_on_the_quantity(conn):
    ganache = create(conn, 'Ganache', yield_quantity=300, yield_unit='g')
    with pytest.raises(InvalidFieldError, match='the quantity is missing') as error:
        create(conn, 'Layer cake', lines=(new_line(None, None, quantity_text='1/2', sub_recipe_id=ganache.id),))
    assert error.value.loc == ('lines', 0, 'quantity')
    assert 'None' not in str(error.value)


@pytest.mark.parametrize(
    ('quantity', 'unit', 'text'),
    [
        (0.5, '\u00d7', '\u00bd \u00d7'),
        (0.5, 'recipe', '1/2 recipe'),
        (1, 'Batch', '1 batch'),
        (2, 'batches', '2 batches'),
        (3, 'times', '3 times'),
        (0.5, None, '\u00bd'),  # a bare number on a sub-recipe line: half the recipe
    ],
)
def test_every_spelling_of_a_multiple_is_stored_as_x_keeping_the_typed_text(conn, quantity, unit, text):
    ganache = create(conn, 'Ganache', yield_quantity=300, yield_unit='g')
    cake = create(conn, 'Layer cake', lines=(new_line(quantity, unit, quantity_text=text, sub_recipe_id=ganache.id),))
    (stored,) = repo.get_recipe(conn, cake.id).lines
    assert (stored.quantity, stored.unit, stored.quantity_text) == (quantity, 'x', text)
    assert (stored.normalised_quantity, stored.normalised_unit) == (None, None)  # a multiple has no grams


def test_quantity_too_large_to_normalise_is_invalid_and_nothing_is_stored(conn, quince):
    # 1e308 lb x 453.59237 g/lb is beyond the largest float (about 1.8e308): it would be stored as infinity.
    with pytest.raises(InvalidFieldError, match='too large') as error:
        create(conn, lines=(new_line(1, 'g', ingredient_id=quince.id), new_line(1e308, 'lb', ingredient_id=quince.id)))
    assert error.value.loc == ('lines', 1, 'quantity')
    assert repo.list_recipes(conn) == []


def test_a_weight_per_item_that_overflows_a_line_makes_it_unknown_not_infinite(conn, egg):
    created = create(conn, lines=(new_line(1e300, None, ingredient_id=egg.id),))  # 1e300 x 9 g = 9e300 g
    assert created.lines[0].normalised_quantity == pytest.approx(9e300)
    catalogue.update_ingredient(conn, replace(egg, item_weights={ItemSize.EACH: ItemWeight(1e10)}))  # 1e310 g
    line = repo.get_recipe(conn, created.id).lines[0]
    assert (line.normalised_quantity, line.normalised_unit) == (None, None)


@pytest.mark.parametrize(
    ('yield_quantity', 'yield_unit', 'quantity', 'unit'),
    [
        (1e-300, 'cups', 1e10, 'cups'),  # 1e10 / 1e-300 = 1e310: beyond the largest float
        (1e300, 'kg', 1e-300, 'g'),  # 1e-303 kg / 1e300 kg = 1e-603: rounds to 0
    ],
)
def test_amount_whose_factor_is_out_of_range_is_invalid_on_the_quantity(
    conn, yield_quantity, yield_unit, quantity, unit
):
    sponge = create(conn, 'Sponge', yield_quantity=yield_quantity, yield_unit=yield_unit)
    with pytest.raises(InvalidFieldError, match='out of range') as error:
        create(conn, 'Layer cake', lines=(new_line(quantity, unit, sub_recipe_id=sponge.id),))
    assert error.value.loc == ('lines', 0, 'quantity')
    assert [recipe.title for recipe in repo.list_recipes(conn)] == ['Sponge']


def test_yield_change_that_puts_a_users_factor_out_of_range_is_refused(conn):
    sponge = create(conn, 'Sponge', yield_quantity=4, yield_unit='cups')
    create(conn, 'Layer cake', lines=(new_line(1e10, 'cups', sub_recipe_id=sponge.id),))  # 1e10 / 4: fine
    with pytest.raises(InUseError, match='Layer cake'):
        update(conn, replace(sponge, yield_quantity=1e-300))  # 1e10 / 1e-300 = 1e310: out of range
    assert repo.get_recipe(conn, sponge.id) == sponge


def test_dual_unit_text_is_saved_as_its_parenthesised_amount(conn, quince):
    tart = create(conn, lines=(new_line(113, 'g', quantity_text='1 stick (113g)', ingredient_id=quince.id),))
    assert (tart.lines[0].quantity_text, tart.lines[0].quantity, tart.lines[0].unit) == ('1 stick (113g)', 113, 'g')


def test_dual_unit_text_matching_neither_amount_is_invalid(conn, quince):
    # The bracket is in grams, so comparable with the line: 113 g is not 200 g.
    with pytest.raises(InvalidFieldError, match='gives 113 g in brackets, but the line is 200 g') as error:
        create(conn, lines=(new_line(200, 'g', quantity_text='1 stick (113g)', ingredient_id=quince.id),))
    assert error.value.loc == ('lines', 0, 'quantity_text')


def test_changing_a_yield_that_an_amount_line_relies_on_is_refused_naming_the_user(conn):
    cream = create(conn, 'Cream', yield_quantity=1, yield_unit='kg')
    create(conn, 'Layer cake', lines=(new_line(400, 'g', sub_recipe_id=cream.id),))
    create(conn, 'Sponge roll', lines=(new_line(1, 'x', sub_recipe_id=cream.id),))  # a multiple: any yield is fine
    for changed in (
        replace(cream, yield_quantity=24, yield_unit='rosettes'),
        replace(cream, yield_quantity=None, yield_unit=None, yield_label='one batch'),
    ):
        with pytest.raises(InUseError, match='Layer cake') as error:
            update(conn, changed)
        assert 'Sponge roll' not in str(error.value)
        # One recipe: singular grammar.
        assert "'Layer cake' takes an amount of 'Cream'" in str(error.value)
        assert 'change that recipe first' in str(error.value)
    assert repo.get_recipe(conn, cream.id) == cream


def test_refused_yield_change_names_several_users_in_the_plural(conn):
    cream = create(conn, 'Cream', yield_quantity=1, yield_unit='kg')
    create(conn, 'Layer cake', lines=(new_line(400, 'g', sub_recipe_id=cream.id),))
    create(conn, 'Trifle', lines=(new_line(200, 'g', sub_recipe_id=cream.id),))
    with pytest.raises(InUseError) as error:
        update(conn, replace(cream, yield_quantity=24, yield_unit='rosettes'))
    assert "'Layer cake', 'Trifle' take an amount of 'Cream'" in str(error.value)
    assert 'change those recipes first' in str(error.value)


def strand(conn, recipe_id, yield_quantity, yield_unit):
    """Give a stored recipe a yield its users' amounts don't convert to, as data saved before that rule could."""
    with db.transaction(conn):
        conn.execute(
            'UPDATE recipe SET yield_quantity = ?, yield_unit = ? WHERE id = ?', (yield_quantity, yield_unit, recipe_id)
        )


def test_a_stranded_amount_line_does_not_block_edits_that_keep_the_yield(conn):
    cream = create(conn, 'Cream', yield_quantity=1, yield_unit='kg')
    create(conn, 'Layer cake', lines=(new_line(400, 'g', sub_recipe_id=cream.id),))
    strand(conn, cream.id, 24, 'rosettes')
    stranded = repo.get_recipe(conn, cream.id)
    saved = update(conn, replace(stranded, notes='Chill before piping.'))
    assert (saved.notes, saved.yield_quantity, saved.yield_unit) == ('Chill before piping.', 24, 'rosettes')


def test_a_yield_change_flags_only_lines_it_strands(conn):
    cream = create(conn, 'Cream', yield_quantity=1, yield_unit='kg')
    create(conn, 'Layer cake', lines=(new_line(400, 'g', sub_recipe_id=cream.id),))
    strand(conn, cream.id, 24, 'rosettes')
    # Already unconvertible under 24 rosettes, still under 30: this change strands nothing new.
    saved = update(conn, replace(repo.get_recipe(conn, cream.id), yield_quantity=30))
    assert (saved.yield_quantity, saved.yield_unit) == (30, 'rosettes')


def test_changing_a_yield_that_amount_lines_still_convert_to_is_saved(conn):
    cream = create(conn, 'Cream', yield_quantity=1, yield_unit='kg')
    cake = create(conn, 'Layer cake', lines=(new_line(400, 'g', sub_recipe_id=cream.id),))
    update(conn, replace(cream, yield_quantity=800, yield_unit='g'))
    (stored,) = repo.get_recipe(conn, cake.id).lines
    assert (stored.sub_recipe_yield_quantity, stored.sub_recipe_yield_unit) == (800, 'g')


# "1 batch" of a recipe making 2 batches is half of it; of one making anything else, one whole recipe.


@pytest.mark.parametrize(
    'new_yield',
    [
        {'yield_quantity': 24, 'yield_unit': 'cookies'},
        {'yield_quantity': 2, 'yield_unit': 'recipes'},  # another multiple's word, not this line's
        {'yield_quantity': 1, 'yield_unit': 'kg'},
        {'yield_quantity': None, 'yield_unit': None},
    ],
)
def test_a_yield_change_that_turns_a_share_of_the_yield_into_a_multiple_is_refused(conn, new_yield):
    dough = create(conn, 'Dough', yield_quantity=2, yield_unit='batches')
    create(conn, 'Jam rounds', lines=(new_line(1, 'batch', sub_recipe_id=dough.id),))
    with pytest.raises(InUseError, match="'Jam rounds' takes an amount of 'Dough' that would not mean the same"):
        update(conn, replace(dough, **new_yield))
    assert repo.get_recipe(conn, dough.id) == dough


def test_a_yield_change_that_turns_a_multiple_into_a_share_of_the_yield_is_refused(conn):
    dough = create(conn, 'Dough', yield_quantity=2, yield_unit='batches')
    create(conn, 'Jam rounds', lines=(new_line(1, 'batch', sub_recipe_id=dough.id),))
    strand(conn, dough.id, 24, 'cookies')  # so "1 batch" is now a multiple, as an edit before this rule left it
    with pytest.raises(InUseError, match="'Jam rounds'"):
        update(conn, replace(repo.get_recipe(conn, dough.id), yield_quantity=3, yield_unit='batches'))
    # An edit under which it stays a multiple is no flip.
    assert update(conn, replace(repo.get_recipe(conn, dough.id), yield_quantity=30)).yield_quantity == 30


def test_a_refusal_names_the_lines_read_differently_with_those_that_no_longer_convert(conn):
    dough = create(
        conn, 'Dough', yield_quantity=2, yield_unit='batches', extra_yields=(ExtraYield(quantity=900, unit='g'),)
    )
    create(conn, 'Jam rounds', lines=(new_line(1, 'batch', sub_recipe_id=dough.id),))
    create(conn, 'Pie', lines=(new_line(300, 'g', sub_recipe_id=dough.id),))
    with pytest.raises(InUseError) as error:
        update(conn, replace(dough, yield_quantity=24, yield_unit='cookies', extra_yields=()))
    assert "'Jam rounds', 'Pie' take an amount of 'Dough' that would not mean the same" in str(error.value)


def test_yield_changes_that_change_no_line_s_reading_are_saved(conn):
    dough = create(conn, 'Dough', yield_quantity=2, yield_unit='batches')
    share = new_line(1, 'batch', sub_recipe_id=dough.id)
    rounds = create(conn, 'Jam rounds', lines=(share,))
    dough = update(conn, replace(dough, yield_quantity=3))
    dough = update(conn, replace(dough, yield_quantity=1, yield_unit='Batch'))  # the same word
    assert repo.get_recipe(conn, rounds.id).lines[0].unit == 'batch'

    # Multiples and lines with no amount ("as needed") read the same with any yield.
    plain = create(conn, 'Plain dough', yield_quantity=24, yield_unit='cookies')
    create(
        conn,
        'Biscuits',
        lines=(
            new_line(1, 'batch', sub_recipe_id=plain.id),  # stored as 'x'
            new_line(6, 'cookies', sub_recipe_id=plain.id),
        ),
    )
    plain = update(conn, replace(plain, yield_quantity=30))
    assert (plain.yield_quantity, plain.yield_unit) == (30, 'cookies')

    loose = create(conn, 'Loose dough', yield_quantity=2, yield_unit='batches')
    create(
        conn,
        'Scraps',
        lines=(
            new_line(None, 'batch', quantity_text='as needed', sub_recipe_id=loose.id),
            new_line(2, 'x', sub_recipe_id=loose.id),
        ),
    )
    assert update(conn, replace(loose, yield_quantity=24, yield_unit='cookies')).yield_unit == 'cookies'


def test_delete_recipe_removes_it_with_its_lines_steps_and_tag_links(conn, quince):
    paste = new_line(150, 'g', ingredient_id=quince.id)
    tart = create(
        conn,
        lines=(paste,),
        steps=(new_step('Mix.', input_line_ids=(paste.id,)),),
        tags=(Tag(new_id(), 'Tart', 'type'),),
    )
    repo.delete_recipe(conn, tart.id)
    with pytest.raises(NotFoundError):
        repo.get_recipe(conn, tart.id)
    for table in ('ingredient_line', 'step', 'step_input', 'recipe_tag'):
        assert conn.execute(f'SELECT count(*) FROM {table} WHERE recipe_id = ?', (tart.id,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM tag WHERE name = 'Tart'").fetchone()[0] == 1  # stays for reuse


def test_delete_recipe_used_as_a_sub_recipe_is_refused(conn):
    sponge = create(conn, 'Sponge')
    create(conn, 'Layer cake', lines=(new_line(2, 'x', sub_recipe_id=sponge.id),))
    with pytest.raises(InUseError, match='Layer cake') as error:
        repo.delete_recipe(conn, sponge.id)
    assert str(error.value) == "recipe 'Sponge' is a sub-recipe of 'Layer cake'; remove it from that recipe first"
    assert repo.get_recipe(conn, sponge.id) == sponge


def test_refused_delete_lists_every_recipe_using_it_once(conn):
    sponge = create(conn, 'Sponge')
    create(
        conn, 'Layer cake', lines=(new_line(2, 'x', sub_recipe_id=sponge.id), new_line(1, 'x', sub_recipe_id=sponge.id))
    )
    create(conn, 'Trifle', lines=(new_line(1, 'x', sub_recipe_id=sponge.id),))
    with pytest.raises(InUseError) as error:
        repo.delete_recipe(conn, sponge.id)
    message = str(error.value)
    assert "'Layer cake', 'Trifle'; remove it from them first" in message
    assert message.count('Layer cake') == 1


def test_delete_missing_recipe_raises_not_found(conn):
    with pytest.raises(NotFoundError):
        repo.delete_recipe(conn, new_id())


# ---- photo ----

PHOTO_A = 'photos/0123456789abcdef0123456789abcdef.jpg'
PHOTO_B = 'photos/fedcba9876543210fedcba9876543210.png'


def test_set_photo_stores_the_path_and_returns_the_previous_one(conn, quince):
    tart = create(conn, lines=(new_line(150, 'g', ingredient_id=quince.id),), notes='Best warm.')

    assert photos_repo.set_photo(conn, tart.id, PHOTO_A) is None
    assert photos_repo.set_photo(conn, tart.id, PHOTO_B) == PHOTO_A

    stored = repo.get_recipe(conn, tart.id)
    assert stored.photo == PHOTO_B
    assert photos_repo.get_photo(conn, tart.id) == PHOTO_B
    assert stored.updated_at >= tart.updated_at
    # Only the photo (and updated_at, and the revision, once a write) changed: everything else is as created.
    assert stored.revision == tart.revision + 2
    assert replace(stored, photo=None, updated_at=tart.updated_at, revision=tart.revision) == tart


def test_set_photo_to_none_clears_it(conn):
    tart = create(conn)
    photos_repo.set_photo(conn, tart.id, PHOTO_A)
    assert photos_repo.set_photo(conn, tart.id, None) == PHOTO_A
    assert repo.get_recipe(conn, tart.id).photo is None
    assert photos_repo.set_photo(conn, tart.id, None) is None  # clearing an empty photo is a no-op


def test_set_and_get_photo_of_a_missing_recipe_raise_not_found(conn):
    with pytest.raises(NotFoundError):
        photos_repo.set_photo(conn, new_id(), PHOTO_A)
    with pytest.raises(NotFoundError):
        photos_repo.get_photo(conn, new_id())


def test_updating_a_recipe_keeps_its_photo(conn):
    tart = create(conn)
    photos_repo.set_photo(conn, tart.id, PHOTO_A)
    edited = update(conn, replace(repo.get_recipe(conn, tart.id), title='Renamed tart', photo=None))
    assert edited.photo == PHOTO_A  # the body's photo is ignored: only set_photo writes it


def test_delete_recipe_returns_its_photo_path_for_the_caller_to_delete(conn):
    with_photo, without = create(conn, 'Kept'), create(conn, 'Plain')
    photos_repo.set_photo(conn, with_photo.id, PHOTO_A)
    assert repo.delete_recipe(conn, with_photo.id) == [PHOTO_A]
    assert repo.delete_recipe(conn, without.id) == []


def test_a_refused_delete_keeps_the_photo(conn):
    sponge = create(conn, 'Sponge')
    create(conn, 'Layer cake', lines=(new_line(2, 'x', sub_recipe_id=sponge.id),))
    photos_repo.set_photo(conn, sponge.id, PHOTO_A)
    with pytest.raises(InUseError):
        repo.delete_recipe(conn, sponge.id)
    assert photos_repo.get_photo(conn, sponge.id) == PHOTO_A
    assert not conn.in_transaction


# ---- quantity text agrees with quantity ----


def test_editing_the_quantity_without_its_range_text_is_refused(conn, egg):
    created = create(conn, lines=(new_line(3, None, quantity_text='2-3', ingredient_id=egg.id),))
    with pytest.raises(InvalidFieldError, match='high end 3') as error:
        update(conn, replace(created, lines=(replace(created.lines[0], quantity=4),)))
    assert error.value.loc == ('lines', 0, 'quantity_text')
    assert repo.get_recipe(conn, created.id) == created


def test_editing_the_quantity_together_with_its_text_is_saved(conn, egg):
    created = create(conn, lines=(new_line(3, None, quantity_text='2-3', ingredient_id=egg.id),))
    saved = update(conn, replace(created, lines=(replace(created.lines[0], quantity=5, quantity_text='4-5'),)))
    assert (saved.lines[0].id, saved.lines[0].quantity, saved.lines[0].quantity_text) == (created.lines[0].id, 5, '4-5')


def test_stale_plain_number_text_is_refused(conn, quince):
    created = create(conn, lines=(new_line(150, 'g', quantity_text='150 g', ingredient_id=quince.id),))
    copy = replace(created.lines[0], id=new_id(), quantity=200)  # a new line copied from the first, then edited
    with pytest.raises(InvalidFieldError, match='reads 150') as error:
        update(conn, replace(created, lines=(created.lines[0], copy)), new=(copy,))
    assert error.value.loc == ('lines', 1, 'quantity_text')


def test_free_quantity_text_is_accepted_with_any_quantity(conn, quince):
    created = create(conn, lines=(new_line(None, None, quantity_text='a pinch', ingredient_id=quince.id),))
    saved = update(conn, replace(created, lines=(replace(created.lines[0], quantity=1, unit='g'),)))
    assert (saved.lines[0].quantity_text, saved.lines[0].quantity) == ('a pinch', 1)


# ---- normalised quantities follow the ingredient ----


def test_ingredient_update_recomputes_its_lines_in_the_same_transaction(conn, egg):
    created = create(conn, lines=(new_line(4, None, ingredient_id=egg.id),))
    assert created.lines[0].normalised_quantity == pytest.approx(36.0)  # 4 quail eggs * 9 g

    with pytest.raises(RuntimeError), db.transaction(conn):
        catalogue.update_ingredient(conn, replace(egg, item_weights={}))
        raise RuntimeError('the larger change failed')
    assert repo.get_recipe(conn, created.id) == created  # rolled back together with the ingredient

    catalogue.update_ingredient(conn, replace(egg, item_weights={}))
    line = repo.get_recipe(conn, created.id).lines[0]
    assert (line.normalised_quantity, line.normalised_unit) == (None, None)


def test_photo_paths_lists_every_referenced_photo(conn):
    first, second, plain = create(conn, 'A'), create(conn, 'B'), create(conn, 'C')
    photos_repo.set_photo(conn, first.id, PHOTO_A)
    photos_repo.set_photo(conn, second.id, PHOTO_B)
    assert plain.photo is None
    assert photos_repo.photo_paths(conn) == {PHOTO_A, PHOTO_B}


@pytest.mark.parametrize('text', ['200-300 g', '200 to 300', '200 to about 300'])
def test_range_on_a_sub_recipe_line_is_invalid(conn, text):
    cream = create(conn, 'Cream', yield_quantity=1, yield_unit='kg')
    with pytest.raises(InvalidFieldError, match='single amount or multiple') as error:
        create(conn, 'Layer cake', lines=(new_line(300, 'g', quantity_text=text, sub_recipe_id=cream.id),))
    assert error.value.loc == ('lines', 0, 'quantity_text')


def test_single_typed_amount_on_a_sub_recipe_line_is_saved(conn):
    cream = create(conn, 'Cream', yield_quantity=1, yield_unit='kg')
    cake = create(conn, 'Layer cake', lines=(new_line(400, 'g', quantity_text='400 g', sub_recipe_id=cream.id),))
    assert cake.lines[0].quantity_text == '400 g'


def test_bare_sub_recipe_number_whose_text_names_a_unit_is_invalid_on_the_unit(conn):
    # "3 pieces" with no unit must not quietly become 3 whole recipes.
    ganache = create(conn, 'Ganache', yield_quantity=300, yield_unit='g')
    with pytest.raises(InvalidFieldError, match='pieces') as error:
        create(conn, 'Layer cake', lines=(new_line(3, None, quantity_text='3 pieces', sub_recipe_id=ganache.id),))
    assert error.value.loc == ('lines', 0, 'unit')
    assert [recipe.title for recipe in repo.list_recipes(conn)] == ['Ganache']


def test_bare_sub_recipe_number_with_a_multiple_word_is_stored_as_x(conn):
    ganache = create(conn, 'Ganache', yield_quantity=300, yield_unit='g')
    cake = create(
        conn, 'Layer cake', lines=(new_line(0.5, None, quantity_text='\u00bd batch', sub_recipe_id=ganache.id),)
    )
    assert (cake.lines[0].unit, cake.lines[0].quantity_text) == ('x', '\u00bd batch')


def test_batch_of_a_recipe_yielding_batches_is_stored_as_a_share_of_its_yield(conn):
    stock = create(conn, 'Stock', yield_quantity=2, yield_unit='batches')
    soup = create(conn, 'Soup', lines=(new_line(1, 'batch', quantity_text='1 batch', sub_recipe_id=stock.id),))
    assert soup.lines[0].unit == 'batch'  # not rewritten to 'x': it is 1 of the stock's 2 batches


def test_stale_bracketed_amount_is_invalid_on_the_quantity_text(conn, quince):
    with pytest.raises(InvalidFieldError, match='in brackets') as error:
        create(conn, lines=(new_line(200, 'g', quantity_text='a stick (113 g)', ingredient_id=quince.id),))
    assert error.value.loc == ('lines', 0, 'quantity_text')


# ---- servings and a measured weight (#75) ----


def test_servings_and_a_measured_weight_are_stored_and_edited(conn):
    loaf = create(conn, 'Fig loaf', servings_low=8, servings_high=10, measured_weight_g=1200)
    stored = repo.get_recipe(conn, loaf.id)
    assert (stored.servings_low, stored.servings_high, stored.measured_weight_g) == (8, 10, 1200)
    edited = update(conn, replace(stored, servings_low=6, servings_high=None, measured_weight_g=950.5))
    assert (edited.servings_low, edited.servings_high, edited.measured_weight_g) == (6, None, 950.5)
    cleared = update(conn, replace(edited, servings_low=None, measured_weight_g=None))
    assert (cleared.servings_low, cleared.servings_high, cleared.measured_weight_g) == (None, None, None)


def test_a_high_end_of_servings_without_a_low_one_is_invalid(conn):
    with pytest.raises(InvalidFieldError) as error:
        create(conn, 'Fig loaf', servings_high=10)
    assert error.value.loc == ('servings_high',)
    assert repo.list_recipes(conn) == []


def sponge_layers(conn, measured_weight_g=1200.0) -> Recipe:
    """An invented sponge yielding 2 layers, weighed at 1200 g."""
    return create(conn, 'Sponge layers', yield_quantity=2, yield_unit='layers', measured_weight_g=measured_weight_g)


def test_a_weight_of_a_sub_recipe_with_a_counted_yield_is_saved_when_it_has_a_measured_weight(conn):
    sponge = sponge_layers(conn)
    trifle = create(conn, 'Trifle', lines=(new_line(400, 'g', sub_recipe_id=sponge.id),))
    (stored,) = repo.get_recipe(conn, trifle.id).lines
    assert (stored.quantity, stored.unit) == (400, 'g')
    # Read with the line, so its factor can be worked out: 400 g of 1200 g.
    assert stored.sub_recipe_measured_weight_g == 1200


@pytest.mark.parametrize(('quantity', 'unit'), [(400, 'ml'), (3, 'pieces')])
def test_only_a_weight_amount_is_taken_from_the_measured_weight(conn, quantity, unit):
    sponge = sponge_layers(conn)
    with pytest.raises(InvalidFieldError) as error:
        create(conn, 'Trifle', lines=(new_line(quantity, unit, sub_recipe_id=sponge.id),))
    assert error.value.loc == ('lines', 0, 'unit')


def test_a_weight_of_a_recipe_with_no_yield_but_a_measured_weight_is_saved(conn):
    crumble = create(conn, 'Crumble', yield_label='a tray', measured_weight_g=600)
    tart = create(conn, 'Apple tart', lines=(new_line(150, 'g', sub_recipe_id=crumble.id),))
    assert tart.lines[0].sub_recipe_measured_weight_g == 600


def test_without_a_measured_weight_the_amount_error_says_to_weigh_the_recipe(conn):
    sponge = sponge_layers(conn, measured_weight_g=None)
    with pytest.raises(InvalidFieldError, match='measured weight') as error:
        create(conn, 'Trifle', lines=(new_line(400, 'g', sub_recipe_id=sponge.id),))
    assert error.value.loc == ('lines', 0, 'unit')


def test_removing_a_measured_weight_an_amount_line_relies_on_is_refused_naming_the_user(conn):
    sponge = sponge_layers(conn)
    create(conn, 'Trifle', lines=(new_line(400, 'g', sub_recipe_id=sponge.id),))
    create(conn, 'Cake pops', lines=(new_line(1, 'x', sub_recipe_id=sponge.id),))  # a multiple: needs no weight
    with pytest.raises(InUseError) as error:
        update(conn, replace(sponge, measured_weight_g=None))
    message = str(error.value)
    assert "'Trifle' takes an amount of 'Sponge layers' that its new measured weight cannot" in message
    assert 'Cake pops' not in message
    assert repo.get_recipe(conn, sponge.id) == sponge


def test_reweighing_a_recipe_an_amount_line_relies_on_is_saved(conn):
    sponge = sponge_layers(conn)
    trifle = create(conn, 'Trifle', lines=(new_line(400, 'g', sub_recipe_id=sponge.id),))
    update(conn, replace(sponge, measured_weight_g=1500))
    assert repo.get_recipe(conn, trifle.id).lines[0].sub_recipe_measured_weight_g == 1500


def test_a_yield_change_is_saved_when_the_measured_weight_still_converts_the_users_amount(conn):
    # 400 g of a 1 kg cream; the cream now yields 24 rosettes, but is weighed at 1 kg: 400 g still converts.
    cream = create(conn, 'Cream', yield_quantity=1, yield_unit='kg')
    create(conn, 'Layer cake', lines=(new_line(400, 'g', sub_recipe_id=cream.id),))
    saved = update(conn, replace(cream, yield_quantity=24, yield_unit='rosettes', measured_weight_g=1000))
    assert (saved.yield_quantity, saved.yield_unit, saved.measured_weight_g) == (24, 'rosettes', 1000)


def test_changing_both_the_yield_and_the_measured_weight_names_both_in_the_refusal(conn):
    sponge = sponge_layers(conn)
    create(conn, 'Trifle', lines=(new_line(400, 'g', sub_recipe_id=sponge.id),))
    with pytest.raises(InUseError, match='its new yield and measured weight cannot'):
        update(conn, replace(sponge, yield_quantity=3, measured_weight_g=None))


# ---- values out of bounds, from a caller that is not the API ----


@pytest.mark.parametrize(
    ('fields', 'loc'),
    [
        ({'complexity': 99}, ('complexity',)),
        ({'work_time_s': -5}, ('work_time_s',)),
        ({'yield_quantity': 0, 'yield_unit': 'jars'}, ('yield_quantity',)),
        ({'yield_quantity': float('inf'), 'yield_unit': 'jars'}, ('yield_quantity',)),
        ({'steps': (new_step('Simmer.', duration_s=-1),)}, ('steps', 0, 'duration_s')),
    ],
)
def test_a_value_out_of_bounds_is_a_validation_error_not_a_database_one(conn, fields, loc):
    with pytest.raises(InvalidFieldError) as error:
        create(conn, **fields)
    assert error.value.loc == loc
    assert repo.list_recipes(conn) == []


@pytest.mark.parametrize('quantity', [0, -1])
def test_a_line_quantity_that_is_not_positive_is_a_validation_error(conn, quince, quantity):
    with pytest.raises(InvalidFieldError) as error:
        create(conn, lines=(new_line(quantity, 'g', ingredient_id=quince.id),))
    assert error.value.loc == ('lines', 0, 'quantity')
