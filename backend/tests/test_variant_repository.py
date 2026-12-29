"""The variant repository, and how variants meet recipes: a line naming a variant, and deleting a base.

State is built through the repositories' own operations on a really migrated database, using
invented recipes. Expected values are worked out by hand, not read from the code.
"""

import json
from dataclasses import replace

import pytest
from helpers import new_id

from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.errors import (
    CycleError,
    InUseError,
    InvalidFieldError,
    NameTakenError,
    NotFoundError,
    UnreadableError,
)
from recipeasy.domain.patch import AddTag, RemoveLine, RescaleLine, SetMeta, parse_operations
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue, resolved
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import tags as tags_repo
from recipeasy.repositories import variants as repo


def create_recipe(conn, title, lines=()) -> Recipe:
    recipe = Recipe(id=new_id(), title=title, lines=tuple(lines))
    return recipe_repo.create_recipe(conn, recipe, minted_ids={line.id for line in lines})


def sub_line(sub_recipe_id, variant_id=None) -> IngredientLine:
    return IngredientLine(
        id=new_id(), position=0, quantity=2, unit='x', sub_recipe_id=sub_recipe_id, sub_recipe_variant_id=variant_id
    )


def create_variant(conn, base: Recipe, name='Chocolate', operations=(), **fields) -> Variant:
    return repo.create_variant(
        conn, Variant(id=new_id(), base_recipe_id=base.id, name=name, operations=tuple(operations), **fields)
    )


@pytest.fixture
def sponge(conn) -> Recipe:
    return create_recipe(conn, 'Sponge')


# ---- create and read ----


def lined_sponge(conn) -> tuple[Recipe, str]:
    """A sponge with one line, of an invented flour; and that line's id."""
    flour = catalogue.create_ingredient(conn, Ingredient(new_id(), 'Invented sponge flour'))
    line = IngredientLine(id=new_id(), position=0, quantity=200, unit='g', ingredient_id=flour.id)
    return recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Lined sponge', lines=(line,)), minted_ids={line.id}
    ), line.id


def test_created_variant_reads_back_with_every_field(conn):
    base, line_id = lined_sponge(conn)
    tag = tags_repo.ensure_tag(conn, 'Invented chocolate', 'other')
    ops = (
        RescaleLine(op='rescale_line', line_id=line_id, factor=1.5),
        RemoveLine(op='remove_line', line_id=line_id),
        SetMeta(op='set_meta', total_time_s=None),
        AddTag(op='add_tag', tag_id=tag.id),
    )
    created = create_variant(conn, base, '  Chocolate ', ops)
    assert (created.base_recipe_id, created.name, created.operations, created.status) == (
        base.id,
        '  Chocolate ',  # stored as given; compared by name key
        ops,
        'ok',  # every operation applies, in order, to the base (#29); one that does not is refused (#366)
    )
    assert created.created_at is not None
    assert created.updated_at is not None
    assert repo.get_variant(conn, created.id) == created


def test_operations_are_stored_as_format_version_1_json_with_only_the_given_fields(conn):
    base, line_id = lined_sponge(conn)
    created = create_variant(
        conn,
        base,
        operations=(RemoveLine(op='remove_line', line_id=line_id), SetMeta(op='set_meta', total_time_s=None)),
    )
    row = conn.execute('SELECT format_version, operations FROM variant WHERE id = ?', (created.id,)).fetchone()
    assert row['format_version'] == 1
    assert json.loads(row['operations']) == [
        {'op': 'remove_line', 'line_id': line_id},
        {'op': 'set_meta', 'total_time_s': None},  # an explicit null clears it; unset fields are not stored
    ]


def stored_version(conn, variant_id) -> int:
    return conn.execute('SELECT format_version FROM variant WHERE id = ?', (variant_id,)).fetchone()['format_version']


def test_a_save_writes_the_lowest_format_version_that_holds_its_patch(conn):
    # #287 Q1: a patch using no v2 field stays v1, so a Recipeasy from before v2 can still read it.
    base, line_id = lined_sponge(conn)
    variant = create_variant(conn, base, operations=(SetMeta(op='set_meta', complexity=2),))
    assert stored_version(conn, variant.id) == 1
    notes = SetMeta(op='set_meta', complexity=2, notes='Bake as cupcakes, 18 minutes.')
    variant = repo.update_variant(conn, replace(variant, operations=(notes,)))
    assert stored_version(conn, variant.id) == 2
    row = conn.execute('SELECT operations FROM variant WHERE id = ?', (variant.id,)).fetchone()
    assert json.loads(row['operations']) == [
        # The base had no notes when the variant set its own (#287 Q4): the server records that.
        {'op': 'set_meta', 'complexity': 2, 'notes': 'Bake as cupcakes, 18 minutes.', 'base_was': {'notes': None}}
    ]
    # Taking the v2 field out writes v1 again.
    variant = repo.update_variant(conn, replace(variant, operations=(RemoveLine(op='remove_line', line_id=line_id),)))
    assert stored_version(conn, variant.id) == 1
    tin = create_variant(conn, base, 'Muffins', operations=(SetMeta(op='set_meta', tin_size='muffin tin'),))
    assert stored_version(conn, tin.id) == 2


def test_a_tag_merge_rewriting_a_patch_writes_the_version_it_needs(conn, sponge):
    picnic = tags_repo.ensure_tag(conn, 'Invented picnic', 'occasion')
    outdoor = tags_repo.ensure_tag(conn, 'Invented outdoor', 'occasion')
    plain = create_variant(conn, sponge, 'Plain', operations=(AddTag(op='add_tag', tag_id=picnic.id),))
    own = create_variant(
        conn,
        sponge,
        'Own notes',
        operations=(AddTag(op='add_tag', tag_id=picnic.id), SetMeta(op='set_meta', description=None)),
    )
    tags_repo.merge_tag(conn, picnic.id, outdoor.id)
    assert (stored_version(conn, plain.id), stored_version(conn, own.id)) == (1, 2)
    assert repo.get_variant(conn, own.id).operations == (
        AddTag(op='add_tag', tag_id=outdoor.id),
        # The merge keeps what the save recorded: the sponge had no description then (#287 Q4).
        SetMeta.model_validate({'op': 'set_meta', 'description': None, 'base_was': {'description': None}}),
    )


def test_a_variants_own_texts_have_the_recipes_caps(conn):
    # #365's caps, as save rules (ADR-0007): the description 5,000, the notes 10,000, the tin size 200.
    base = recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Capped sponge', notes='Cool in the tin.'), minted_ids=()
    )
    for field, cap, called in (
        ('description', 5000, 'the description'),
        ('notes', 10_000, 'the notes'),
        ('tin_size', 200, 'the tin size'),
    ):
        too_long = SetMeta(op='set_meta', complexity=2, **{field: 'x' * (cap + 1)})
        with pytest.raises(InvalidFieldError) as error:
            create_variant(conn, base, f'Long {field}', operations=(too_long,))
        assert (error.value.loc, error.value.message) == (
            ('operations', 0, field),
            f'at most {cap:,} characters for {called}, and this is {cap + 1:,}: shorten it',
        )
        at_cap = create_variant(conn, base, f'At {field}', operations=(SetMeta(op='set_meta', **{field: 'x' * cap}),))
        assert getattr(repo.get_variant(conn, at_cap.id).operations[0], field) == 'x' * cap
    assert conn.execute('SELECT count(*) FROM variant').fetchone()[0] == 3


def test_a_stored_patch_is_validated_on_read(conn, sponge):
    # A row written by hand with an op this version does not know is refused, never half-read: a conflict
    # with what is stored (409 over HTTP), not an invalid request.
    created = create_variant(conn, sponge)
    conn.execute(
        'UPDATE variant SET operations = ? WHERE id = ?', (json.dumps([{'op': 'rename', 'title': 'x'}]), created.id)
    )
    with pytest.raises(UnreadableError) as error:
        repo.get_variant(conn, created.id)
    assert str(error.value).startswith("variant 'Chocolate' cannot be read: ")
    assert error.value.__cause__.loc == ('operations', 0)
    with pytest.raises(UnreadableError):
        repo.list_variants(conn, sponge.id)


def test_list_variant_entries_lists_an_unreadable_row_beside_the_readable_ones(conn, sponge):
    future = create_variant(conn, sponge, 'Future')
    plain = create_variant(conn, sponge, 'plain')
    conn.execute(
        'UPDATE variant SET format_version = 3, operations = ? WHERE id = ?',
        (json.dumps([{'op': 'rename', 'title': 'x'}]), future.id),
    )
    first, second = repo.list_variant_entries(conn, sponge.id)
    assert (first.id, first.name, first.variant) == (future.id, 'Future', None)
    assert first.unreadable_reason == (
        "variant 'Future' cannot be read: patch format version 3 is newer than this Recipeasy knows (2); "
        'upgrade Recipeasy to read it'
    )
    assert (second.variant, second.unreadable_reason) == (plain, None)
    assert (second.created_at, second.updated_at) == (plain.created_at, plain.updated_at)


def test_list_variant_entries_of_a_missing_recipe_is_not_found(conn):
    with pytest.raises(NotFoundError):
        repo.list_variant_entries(conn, new_id())


def test_get_and_delete_with_a_base_refuse_another_recipes_variant(conn, sponge):
    other = create_recipe(conn, 'Lemon curd')
    created = create_variant(conn, sponge)
    with pytest.raises(NotFoundError):
        repo.get_variant(conn, created.id, base_recipe_id=other.id)
    with pytest.raises(NotFoundError):
        repo.delete_variant(conn, created.id, base_recipe_id=other.id)
    assert repo.get_variant(conn, created.id, base_recipe_id=sponge.id) == created


def test_list_variants_of_a_base_by_name_key(conn, sponge):
    other = create_recipe(conn, 'Lemon curd')
    vanilla = create_variant(conn, sponge, 'vanilla')
    chocolate = create_variant(conn, sponge, 'Chocolate')
    create_variant(conn, other, 'Lime')
    assert repo.list_variants(conn, sponge.id) == [chocolate, vanilla]  # 'chocolate' < 'vanilla'
    assert repo.list_variants(conn, create_recipe(conn, 'Plain').id) == []


def test_list_variants_of_a_missing_recipe_raises_not_found(conn):
    with pytest.raises(NotFoundError):
        repo.list_variants(conn, new_id())


def test_get_missing_variant_raises_not_found(conn):
    with pytest.raises(NotFoundError):
        repo.get_variant(conn, new_id())


def test_create_on_a_missing_base_raises_not_found(conn):
    with pytest.raises(NotFoundError):
        repo.create_variant(conn, Variant(id=new_id(), base_recipe_id=new_id(), name='Chocolate'))


@pytest.mark.parametrize('name', ['', '   ', '​'])
def test_a_blank_name_is_refused(conn, sponge, name):
    with pytest.raises(InvalidFieldError) as error:
        create_variant(conn, sponge, name)
    assert error.value.loc == ('name',)


def test_a_name_taken_on_the_same_base_is_refused_and_free_on_another(conn, sponge):
    create_variant(conn, sponge, 'Chocolate')
    with pytest.raises(NameTakenError, match='Sponge'):
        create_variant(conn, sponge, 'CHOCOLATE ')
    create_variant(conn, create_recipe(conn, 'Lemon curd'), 'Chocolate')


# ---- update ----


def test_update_changes_name_operations_and_status(conn):
    base, line_id = lined_sponge(conn)
    created = create_variant(conn, base, operations=(RemoveLine(op='remove_line', line_id=line_id),))
    # The base loses the line the patch removes: the variant needs review (#29).
    recipe_repo.update_recipe(conn, replace(base, lines=()), minted_ids=())
    assert repo.get_variant(conn, created.id).status == 'needs_review'
    stale = repo.get_variant(conn, created.id)
    # Backdated, so the bump shows even within one millisecond.
    conn.execute("UPDATE variant SET updated_at = '2000-01-01T00:00:00.000Z' WHERE id = ?", (created.id,))
    ops = (SetMeta(op='set_meta', total_time_s=None),)
    # The status follows the patch, whose stale operation the cook replaced with one that applies.
    updated = repo.update_variant(conn, replace(stale, name='Dark chocolate', operations=ops))
    assert (updated.name, updated.operations, updated.status, updated.base_recipe_id) == (
        'Dark chocolate',
        ops,
        'ok',
        base.id,
    )
    assert updated.created_at == created.created_at
    assert updated.updated_at > '2000-01-01T00:00:00.000Z'
    assert repo.get_variant(conn, created.id) == updated


def test_update_cannot_move_a_variant_to_another_base(conn, sponge):
    created = create_variant(conn, sponge)
    other = create_recipe(conn, 'Lemon curd')
    with pytest.raises(InvalidFieldError) as error:
        repo.update_variant(conn, replace(created, base_recipe_id=other.id))
    assert error.value.loc == ('base_recipe_id',)
    assert repo.get_variant(conn, created.id) == created


def test_update_to_a_name_taken_on_the_base_is_refused(conn, sponge):
    create_variant(conn, sponge, 'Chocolate')
    vanilla = create_variant(conn, sponge, 'Vanilla')
    with pytest.raises(NameTakenError):
        repo.update_variant(conn, replace(vanilla, name='chocolate'))
    repo.update_variant(conn, replace(vanilla, name='VANILLA'))  # its own name, re-cased, is fine


def test_update_missing_variant_raises_not_found(conn, sponge):
    with pytest.raises(NotFoundError):
        repo.update_variant(conn, Variant(id=new_id(), base_recipe_id=sponge.id, name='Chocolate'))


# ---- delete ----


def test_delete_variant(conn, sponge):
    created = create_variant(conn, sponge)
    repo.delete_variant(conn, created.id)
    with pytest.raises(NotFoundError):
        repo.get_variant(conn, created.id)


def test_delete_missing_variant_raises_not_found(conn):
    with pytest.raises(NotFoundError):
        repo.delete_variant(conn, new_id())


def test_delete_variant_used_by_a_line_is_refused_naming_the_recipes(conn, sponge):
    chocolate = create_variant(conn, sponge)
    create_recipe(conn, 'Layer cake', [sub_line(sponge.id, chocolate.id), sub_line(sponge.id, chocolate.id)])
    create_recipe(conn, 'Trifle', [sub_line(sponge.id, chocolate.id)])
    with pytest.raises(InUseError) as error:
        repo.delete_variant(conn, chocolate.id)
    assert str(error.value) == (
        "variant 'Chocolate' of 'Sponge' is used by 'Layer cake', 'Trifle'; switch them to another variant first"
    )
    assert repo.get_variant(conn, chocolate.id) == chocolate


# ---- recipes and variants ----


def test_a_sub_recipe_line_saves_and_reads_back_its_variant(conn, sponge):
    chocolate = create_variant(conn, sponge)
    line = sub_line(sponge.id, chocolate.id)
    cake = create_recipe(conn, 'Layer cake', [line])
    assert cake.lines[0].sub_recipe_variant_id == chocolate.id
    assert recipe_repo.get_recipe(conn, cake.id).lines[0].sub_recipe_variant_id == chocolate.id
    # An edit can switch it back to the sub-recipe itself.
    edited = recipe_repo.update_recipe(
        conn, replace(cake, lines=(replace(cake.lines[0], sub_recipe_variant_id=None),)), minted_ids=()
    ).recipe
    assert edited.lines[0].sub_recipe_variant_id is None


def test_a_line_naming_a_variant_of_another_recipe_is_refused_on_that_field(conn, sponge):
    lime = create_variant(conn, create_recipe(conn, 'Lemon curd'), 'Lime')
    plain = IngredientLine(id=new_id(), position=0, quantity=2, unit='x', sub_recipe_id=sponge.id)
    with pytest.raises(InvalidFieldError) as error:
        create_recipe(conn, 'Layer cake', [plain, sub_line(sponge.id, lime.id)])
    assert error.value.loc == ('lines', 1, 'sub_recipe_variant_id')
    assert 'Lime' in error.value.message
    assert 'Sponge' in error.value.message


def test_a_line_naming_a_missing_variant_is_refused_on_that_field(conn, sponge):
    with pytest.raises(InvalidFieldError) as error:
        create_recipe(conn, 'Layer cake', [sub_line(sponge.id, new_id())])
    assert error.value.loc == ('lines', 0, 'sub_recipe_variant_id')


def test_deleting_a_base_with_variants_is_refused_naming_them(conn, sponge):
    create_variant(conn, sponge, 'Vanilla')
    create_variant(conn, sponge, 'Chocolate')
    with pytest.raises(InUseError) as error:
        recipe_repo.delete_recipe(conn, sponge.id)
    assert str(error.value) == "recipe 'Sponge' has variants 'Chocolate', 'Vanilla'; delete them first"
    assert recipe_repo.get_recipe(conn, sponge.id) == sponge


def test_deleting_a_base_with_one_variant_names_it(conn, sponge):
    create_variant(conn, sponge, 'Chocolate')
    with pytest.raises(InUseError) as error:
        recipe_repo.delete_recipe(conn, sponge.id)
    assert str(error.value) == "recipe 'Sponge' has a variant 'Chocolate'; delete it first"


def test_a_base_can_be_deleted_once_its_variants_are(conn, sponge):
    chocolate = create_variant(conn, sponge)
    repo.delete_variant(conn, chocolate.id)
    recipe_repo.delete_recipe(conn, sponge.id)
    with pytest.raises(NotFoundError):
        recipe_repo.get_recipe(conn, sponge.id)


# ---- line bodies in a patch are checked on save ----


def add_line_op(**line):
    """An add_line op at the start, in stored form, with a freshly minted line id."""
    return {'op': 'add_line', 'after_line_id': None, 'line': {'id': new_id(), **line}}


def ops(*raw):
    return parse_operations(list(raw), 1)


def stored_lines(conn, variant_id):
    """The line bodies of a variant's add_line and replace_line ops, as stored in its JSON."""
    row = conn.execute('SELECT operations FROM variant WHERE id = ?', (variant_id,)).fetchone()
    return [op['line'] for op in json.loads(row['operations']) if 'line' in op]


@pytest.fixture
def cardamom(conn) -> Ingredient:
    return catalogue.create_ingredient(conn, Ingredient(id=new_id(), name='Ground mahlab'))


def test_a_line_body_breaking_a_line_rule_is_refused_on_create_naming_the_field(conn, sponge, cardamom):
    # Typed "2" but stored 3 g: the same rule a recipe's own line is held to.
    bad = ops(
        {'op': 'remove_line', 'line_id': new_id()},
        add_line_op(quantity_text='2', quantity=3, unit='g', ingredient_id=cardamom.id),
    )
    with pytest.raises(InvalidFieldError) as error:
        create_variant(conn, sponge, operations=bad)
    assert error.value.loc == ('operations', 1, 'line', 'quantity_text')
    assert repo.list_variants(conn, sponge.id) == []


def test_a_line_body_breaking_a_line_rule_is_refused_on_update(conn, sponge):
    curd = create_recipe(conn, 'Lemon curd')
    created = create_variant(conn, sponge)
    bad = ops(
        {
            'op': 'replace_line',
            'line_id': new_id(),
            'line': {'quantity_text': '400 g', 'quantity': 400, 'unit': 'x', 'sub_recipe_id': curd.id},
        }
    )
    with pytest.raises(InvalidFieldError) as error:
        repo.update_variant(conn, replace(created, operations=bad))
    assert error.value.loc == ('operations', 0, 'line', 'unit')
    assert repo.get_variant(conn, created.id) == created


def test_line_bodies_are_stored_normalised(conn, sponge, cardamom):
    curd = create_recipe(conn, 'Lemon curd')
    created = create_variant(
        conn,
        sponge,
        operations=ops(
            add_line_op(quantity_text='2', unit='batch', sub_recipe_id=curd.id),  # a multiple, quantity left out
            add_line_op(quantity_text='1-2', unit='tsp', ingredient_id=cardamom.id),
        ),
    )
    lines = stored_lines(conn, created.id)
    # "2 batch" of a recipe with no yield unit is a multiple: stored as unit 'x', quantity 2 read from the text.
    assert (lines[0]['quantity'], lines[0]['unit'], lines[0]['quantity_text']) == (2, 'x', '2')
    assert (lines[1]['quantity'], lines[1]['unit']) == (2, 'tsp')  # a range's high end
    assert created.operations[0].line.unit == 'x'


@pytest.mark.parametrize('field', ['ingredient_id', 'sub_recipe_id'])
def test_a_line_body_naming_something_missing_is_refused(conn, sponge, field):
    with pytest.raises(InvalidFieldError) as error:
        create_variant(
            conn,
            sponge,
            operations=ops(add_line_op(quantity=1, unit='x' if field == 'sub_recipe_id' else 'g', **{field: new_id()})),
        )
    assert error.value.loc == ('operations', 0, 'line', field)


def test_a_line_body_amount_the_sub_recipes_yield_cannot_take_is_refused(conn, sponge):
    # 400 g of a recipe yielding 24 cookies can't be worked out without guessing a cookie's weight.
    cookies = recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Cookies', yield_quantity=24, yield_unit='cookies'), minted_ids=()
    )
    with pytest.raises(InvalidFieldError) as error:
        create_variant(
            conn,
            sponge,
            operations=ops(add_line_op(quantity_text='400', quantity=400, unit='g', sub_recipe_id=cookies.id)),
        )
    assert error.value.loc == ('operations', 0, 'line', 'unit')


def test_a_variant_cannot_use_its_own_base_as_a_sub_recipe(conn, sponge):
    with pytest.raises(CycleError, match='Sponge'):
        create_variant(conn, sponge, operations=ops(add_line_op(quantity=1, unit='x', sub_recipe_id=sponge.id)))


def test_a_variant_cannot_use_a_recipe_that_contains_its_base(conn, sponge):
    # The layer cake takes 2x sponge, so a sponge variant taking the layer cake would contain itself.
    cake = create_recipe(conn, 'Layer cake', [sub_line(sponge.id)])
    with pytest.raises(CycleError, match='Layer cake'):
        create_variant(conn, sponge, operations=ops(add_line_op(quantity=1, unit='x', sub_recipe_id=cake.id)))


# ---- what a patch uses stays referenced ----


def test_deleting_a_recipe_a_variant_adds_as_a_sub_recipe_is_refused_naming_the_variant(conn, sponge):
    curd = create_recipe(conn, 'Lemon curd')
    create_variant(conn, sponge, 'Lemon', operations=ops(add_line_op(quantity=1, unit='x', sub_recipe_id=curd.id)))
    with pytest.raises(InUseError) as error:
        recipe_repo.delete_recipe(conn, curd.id)
    assert (
        str(error.value)
        == "recipe 'Lemon curd' is used by variant 'Lemon' of 'Sponge'; remove it from that variant first"
    )
    assert recipe_repo.get_recipe(conn, curd.id) == curd


def test_deleting_a_recipe_a_variant_puts_in_a_replaced_line_is_refused(conn, sponge):
    curd = create_recipe(conn, 'Lemon curd')
    cake = create_recipe(conn, 'Layer cake', [sub_line(sponge.id)])
    create_variant(
        conn,
        cake,
        'Lemon',
        operations=ops(
            {
                'op': 'replace_line',
                'line_id': cake.lines[0].id,
                'line': {'quantity': 1, 'unit': 'x', 'sub_recipe_id': curd.id},
            }
        ),
    )
    create_variant(conn, sponge, 'Curd', operations=ops(add_line_op(quantity=1, unit='x', sub_recipe_id=curd.id)))
    with pytest.raises(InUseError) as error:
        recipe_repo.delete_recipe(conn, curd.id)
    assert "variants 'Lemon' of 'Layer cake', 'Curd' of 'Sponge'; remove it from them first" in str(error.value)


def test_a_recipe_no_patch_uses_can_still_be_deleted(conn, sponge, cardamom):
    curd = create_recipe(conn, 'Lemon curd')
    create_variant(conn, sponge, operations=ops(add_line_op(quantity=1, unit='g', ingredient_id=cardamom.id)))
    recipe_repo.delete_recipe(conn, curd.id)


def test_deleting_an_ingredient_a_variant_adds_is_refused_naming_the_variant(conn, sponge, cardamom):
    create_variant(conn, sponge, 'Spiced', operations=ops(add_line_op(quantity=1, unit='g', ingredient_id=cardamom.id)))
    with pytest.raises(InUseError) as error:
        catalogue.delete_ingredient(conn, cardamom.id)
    assert str(error.value) == (
        "ingredient 'Ground mahlab' is used by variant 'Spiced' of 'Sponge'; remove it from that variant first"
    )
    assert catalogue.get_ingredient(conn, cardamom.id) == cardamom


def test_delete_variant_works_on_a_row_whose_operations_cannot_be_read(conn, sponge):
    created = create_variant(conn, sponge)
    conn.execute(
        'UPDATE variant SET operations = \'[{"op": "from_the_future"}]\', format_version = 99 WHERE id = ?',
        (created.id,),
    )
    repo.delete_variant(conn, created.id)
    assert conn.execute('SELECT count(*) FROM variant WHERE id = ?', (created.id,)).fetchone()[0] == 0


# ---- cycles through variants a line chooses ----


def switch_op(line_id, variant_id):
    return {'op': 'switch_sub_variant', 'line_id': line_id, 'variant_id': variant_id}


def test_choosing_a_variant_whose_patch_adds_this_recipe_is_refused(conn):
    # The trifle sponge variant adds 1x trifle; a trifle taking 2x trifle sponge would contain itself.
    sponge, trifle = create_recipe(conn, 'Sponge'), create_recipe(conn, 'Trifle')
    v = create_variant(
        conn, sponge, 'Trifle sponge', operations=ops(add_line_op(quantity=1, unit='x', sub_recipe_id=trifle.id))
    )
    line = sub_line(sponge.id, v.id)
    with pytest.raises(CycleError, match='Trifle'):
        recipe_repo.update_recipe(conn, replace(trifle, lines=(line,)), minted_ids={line.id})
    assert recipe_repo.get_recipe(conn, trifle.id) == trifle


def test_a_variant_adding_a_recipe_that_already_chooses_it_is_refused(conn):
    # The other order: the trifle already takes the trifle sponge variant, which then tries to add the trifle.
    sponge = create_recipe(conn, 'Sponge')
    v = create_variant(conn, sponge, 'Trifle sponge')
    trifle = create_recipe(conn, 'Trifle', [sub_line(sponge.id, v.id)])
    with pytest.raises(CycleError, match='Trifle'):
        repo.update_variant(
            conn, replace(v, operations=ops(add_line_op(quantity=1, unit='x', sub_recipe_id=trifle.id)))
        )
    assert repo.get_variant(conn, v.id) == v


def test_a_variant_switching_to_a_variant_that_contains_it_is_refused(conn):
    # V of the sponge adds the curd; W of the curd adds the sponge. W switching its sponge line to V would
    # make the curd's W contain V, which contains the curd: refused, whichever of the two saves comes last.
    sponge, curd = create_recipe(conn, 'Sponge'), create_recipe(conn, 'Lemon curd')
    v = create_variant(conn, sponge, 'Lemon', operations=ops(add_line_op(quantity=1, unit='x', sub_recipe_id=curd.id)))
    sponge_line = new_id()
    w_ops = [
        {
            'op': 'add_line',
            'after_line_id': None,
            'line': {'id': sponge_line, 'quantity': 1, 'unit': 'x', 'sub_recipe_id': sponge.id},
        }
    ]
    w = create_variant(conn, curd, 'Sponge-lined', operations=ops(*w_ops))  # the sponge base holds no curd: fine
    with pytest.raises(CycleError):
        repo.update_variant(conn, replace(w, operations=ops(*w_ops, switch_op(sponge_line, v.id))))
    assert repo.get_variant(conn, w.id) == w


def test_closing_a_loop_of_two_variants_switching_to_each_other_is_refused(conn):
    # W of the curd adds the sponge and switches it to V (V is still empty: no loop yet). V then adds the
    # curd and switches it to W: V would contain W, which contains V.
    sponge, curd = create_recipe(conn, 'Sponge'), create_recipe(conn, 'Lemon curd')
    v = create_variant(conn, sponge, 'Lemon')
    sponge_line, curd_line = new_id(), new_id()
    w = create_variant(
        conn,
        curd,
        'Sponge-lined',
        operations=ops(
            {
                'op': 'add_line',
                'after_line_id': None,
                'line': {'id': sponge_line, 'quantity': 1, 'unit': 'x', 'sub_recipe_id': sponge.id},
            },
            switch_op(sponge_line, v.id),
        ),
    )
    closing = ops(
        {
            'op': 'add_line',
            'after_line_id': None,
            'line': {'id': curd_line, 'quantity': 1, 'unit': 'x', 'sub_recipe_id': curd.id},
        },
        switch_op(curd_line, w.id),
    )
    with pytest.raises(CycleError, match='Sponge-lined'):
        repo.update_variant(conn, replace(v, operations=closing))
    assert repo.get_variant(conn, v.id) == v


def test_a_cycle_through_a_switch_on_a_base_line_is_refused(conn):
    # The cake takes 2x sponge; V of the sponge adds the trifle; the cake's Fancy variant switches its sponge
    # line to V. The trifle may take the plain cake (its base never applies Fancy), but not the Fancy cake,
    # which contains V, which contains the trifle.
    sponge, trifle = create_recipe(conn, 'Sponge'), create_recipe(conn, 'Trifle')
    cake = create_recipe(conn, 'Layer cake', [sub_line(sponge.id)])
    v = create_variant(
        conn, sponge, 'Trifle sponge', operations=ops(add_line_op(quantity=1, unit='x', sub_recipe_id=trifle.id))
    )
    fancy = create_variant(conn, cake, 'Fancy', operations=ops(switch_op(cake.lines[0].id, v.id)))
    plain = sub_line(cake.id)
    recipe_repo.update_recipe(conn, replace(trifle, lines=(plain,)), minted_ids={plain.id})  # the cake base: no loop
    chooses = sub_line(cake.id, fancy.id)
    with pytest.raises(CycleError):
        recipe_repo.update_recipe(conn, replace(trifle, lines=(chooses,)), minted_ids={chooses.id})


def test_choosing_a_variant_with_unrelated_additions_is_fine(conn):
    sponge, curd = create_recipe(conn, 'Sponge'), create_recipe(conn, 'Lemon curd')
    v = create_variant(conn, sponge, 'Lemon', operations=ops(add_line_op(quantity=1, unit='x', sub_recipe_id=curd.id)))
    cake = create_recipe(conn, 'Layer cake', [sub_line(sponge.id, v.id)])
    assert cake.lines[0].sub_recipe_variant_id == v.id


# ---- a yield change must not strand a patch's amount line ----


def test_a_yield_change_stranding_a_patch_amount_line_is_refused_naming_the_variant(conn, sponge):
    # V of the sponge adds 200 g of a 500 g curd (0.4x). As "4 pieces" the curd's yield takes no grams.
    curd = recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Lemon curd', yield_quantity=500, yield_unit='g'), minted_ids=()
    )
    v = create_variant(
        conn,
        sponge,
        'Lemon',
        operations=ops(add_line_op(quantity_text='200', quantity=200, unit='g', sub_recipe_id=curd.id)),
    )
    with pytest.raises(InUseError) as error:
        recipe_repo.update_recipe(conn, replace(curd, yield_quantity=4, yield_unit='pieces'), minted_ids=())
    assert "variant 'Lemon' of 'Sponge'" in str(error.value)
    assert recipe_repo.get_recipe(conn, curd.id).yield_unit == 'g'
    repo.update_variant(conn, replace(v, name='Lemony'))  # the variant is still saveable


def test_a_yield_change_a_patch_amount_line_still_converts_to_is_fine(conn, sponge):
    curd = recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Lemon curd', yield_quantity=500, yield_unit='g'), minted_ids=()
    )
    create_variant(
        conn,
        sponge,
        'Lemon',
        operations=ops(add_line_op(quantity_text='200', quantity=200, unit='g', sub_recipe_id=curd.id)),
    )
    saved = recipe_repo.update_recipe(conn, replace(curd, yield_quantity=1, yield_unit='kg'), minted_ids=()).recipe
    assert (saved.yield_quantity, saved.yield_unit) == (1, 'kg')


# ---- a malformed operations element never breaks a delete or a check ----


def junk_variant(conn, base, *elements):
    """A variant row whose operations array holds the given raw elements, written past validation."""
    created = create_variant(conn, base, 'Junk')
    conn.execute('UPDATE variant SET operations = ? WHERE id = ?', (json.dumps(list(elements)), created.id))
    resolved.rebuild_all(conn)  # its rows as `recipeasy-rebuild` would leave them: written past the app, never rebuilt
    return created


def test_deletes_work_past_a_junk_operations_element(conn, sponge, cardamom):
    curd = create_recipe(conn, 'Lemon curd')
    junk_variant(conn, sponge, 'junk', 3, None, [1])
    recipe_repo.delete_recipe(conn, curd.id)
    catalogue.delete_ingredient(conn, cardamom.id)


def test_a_use_beside_a_junk_element_is_still_found(conn, sponge):
    curd = create_recipe(conn, 'Lemon curd')
    junk_variant(
        conn,
        sponge,
        'junk',
        {
            'op': 'add_line',
            'after_line_id': None,
            'line': {'id': new_id(), 'quantity': 1, 'unit': 'x', 'sub_recipe_id': curd.id},
        },
    )
    with pytest.raises(InUseError, match="variant 'Junk' of 'Sponge'"):
        recipe_repo.delete_recipe(conn, curd.id)


def test_cycle_and_yield_checks_work_past_a_junk_element(conn, sponge):
    curd = recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Lemon curd', yield_quantity=500, yield_unit='g'), minted_ids=()
    )
    v = junk_variant(conn, sponge, 'junk', {'op': 'switch_sub_variant'})
    recipe_repo.update_recipe(conn, replace(curd, yield_quantity=1, yield_unit='kg'), minted_ids=())
    line = sub_line(sponge.id, v.id)
    create_recipe(conn, 'Layer cake', [line])


# ---- a measured weight (#75) ----


def test_removing_a_measured_weight_a_patch_amount_line_relies_on_is_refused_naming_the_variant(conn, sponge):
    # V of the sponge adds 300 g of a crumble yielding "a tray" and weighed at 600 g: half of it.
    crumble = recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Crumble', yield_label='a tray', measured_weight_g=600), minted_ids=()
    )
    create_variant(
        conn,
        sponge,
        'Crumble top',
        operations=ops(add_line_op(quantity_text='300', quantity=300, unit='g', sub_recipe_id=crumble.id)),
    )
    with pytest.raises(InUseError) as error:
        recipe_repo.update_recipe(conn, replace(crumble, measured_weight_g=None), minted_ids=())
    assert "variant 'Crumble top' of 'Sponge'" in str(error.value)
    assert recipe_repo.get_recipe(conn, crumble.id).measured_weight_g == 600


def test_a_patch_amount_line_of_a_weighed_recipe_with_a_counted_yield_is_saved(conn, sponge):
    crumble = recipe_repo.create_recipe(
        conn,
        Recipe(id=new_id(), title='Crumble', yield_quantity=12, yield_unit='bars', measured_weight_g=600),
        minted_ids=(),
    )
    v = create_variant(
        conn,
        sponge,
        'Crumble top',
        operations=ops(add_line_op(quantity_text='300', quantity=300, unit='g', sub_recipe_id=crumble.id)),
    )
    assert repo.get_variant(conn, v.id).name == 'Crumble top'


def test_set_meta_servings_and_measured_weight_are_stored_and_read_back(conn, sponge):
    op = SetMeta(op='set_meta', servings_low=4, servings_high=None, measured_weight_g=500.0)
    created = create_variant(conn, sponge, 'Small', operations=(op,))
    stored = json.loads(conn.execute('SELECT operations FROM variant WHERE id = ?', (created.id,)).fetchone()[0])
    assert stored == [{'op': 'set_meta', 'servings_low': 4, 'servings_high': None, 'measured_weight_g': 500.0}]
    assert repo.get_variant(conn, created.id).operations == (op,)


# ---- a line choosing a variant takes that variant's measured weight (#75 review) ----


def weighed_sponge(conn, measured_weight_g=1200.0) -> Recipe:
    """An invented sponge yielding 2 layers, weighed at 1200 g by default."""
    return recipe_repo.create_recipe(
        conn,
        Recipe(
            id=new_id(),
            title='Layer sponge',
            yield_quantity=2,
            yield_unit='layers',
            measured_weight_g=measured_weight_g,
        ),
        minted_ids=(),
    )


def weight_variant(conn, base, name, weight) -> Variant:
    """A variant of `base` whose set_meta sets its measured weight (None clears it)."""
    return create_variant(conn, base, name, operations=(SetMeta(op='set_meta', measured_weight_g=weight),))


def amount_line(sub_recipe_id, variant_id=None, quantity=400.0) -> IngredientLine:
    return IngredientLine(
        id=new_id(),
        position=0,
        quantity_text=f'{quantity:g} g',
        quantity=quantity,
        unit='g',
        sub_recipe_id=sub_recipe_id,
        sub_recipe_variant_id=variant_id,
    )


def create_with_line(conn, title, line) -> Recipe:
    return recipe_repo.create_recipe(conn, Recipe(id=new_id(), title=title, lines=(line,)), minted_ids={line.id})


def test_a_weight_of_a_variant_that_clears_the_measured_weight_is_refused(conn):
    sponge = weighed_sponge(conn)
    unweighed = weight_variant(conn, sponge, 'Unweighed', None)
    with pytest.raises(InvalidFieldError, match='measured weight') as error:
        create_with_line(conn, 'Trifle', amount_line(sponge.id, unweighed.id))
    assert error.value.loc == ('lines', 0, 'unit')


def test_a_weight_of_a_variant_with_its_own_measured_weight_is_saved_and_read_with_it(conn):
    sponge = weighed_sponge(conn, measured_weight_g=None)  # the base itself is not weighed
    heavy = weight_variant(conn, sponge, 'Heavy', 800.0)
    trifle = create_with_line(conn, 'Trifle', amount_line(sponge.id, heavy.id))
    # Read with the variant's weight, so the line's factor is 400 g of 800 g, as scaling works it out.
    assert recipe_repo.get_recipe(conn, trifle.id).lines[0].sub_recipe_measured_weight_g == 800


def test_clearing_the_base_weight_is_allowed_when_the_line_s_variant_has_its_own(conn):
    sponge = weighed_sponge(conn)
    heavy = weight_variant(conn, sponge, 'Heavy', 1600.0)
    create_with_line(conn, 'Trifle', amount_line(sponge.id, heavy.id))
    saved = recipe_repo.update_recipe(conn, replace(sponge, measured_weight_g=None), minted_ids=()).recipe
    assert saved.measured_weight_g is None


def test_clearing_the_base_weight_a_variant_line_still_inherits_is_refused(conn):
    sponge = weighed_sponge(conn)
    tagged = create_variant(conn, sponge, 'Tagged', operations=(SetMeta(op='set_meta', complexity=3),))
    create_with_line(conn, 'Trifle', amount_line(sponge.id, tagged.id))
    with pytest.raises(InUseError, match="'Trifle'"):
        recipe_repo.update_recipe(conn, replace(sponge, measured_weight_g=None), minted_ids=())


def test_a_variant_s_weight_change_that_strands_a_line_choosing_it_is_refused_naming_the_user(conn):
    sponge = weighed_sponge(conn, measured_weight_g=None)
    heavy = weight_variant(conn, sponge, 'Heavy', 1600.0)
    create_with_line(conn, 'Trifle', amount_line(sponge.id, heavy.id))
    with pytest.raises(InUseError) as error:
        repo.update_variant(conn, replace(heavy, operations=(SetMeta(op='set_meta', measured_weight_g=None),)))
    assert "'Trifle'" in str(error.value)
    assert 'measured weight' in str(error.value)
    assert repo.get_variant(conn, heavy.id).operations == heavy.operations
    # Reweighing it keeps the line's amount convertible: fine.
    reweighed = replace(heavy, operations=(SetMeta(op='set_meta', measured_weight_g=1800.0),))
    assert repo.update_variant(conn, reweighed).operations == reweighed.operations


def test_a_variant_s_weight_change_that_strands_a_patch_switching_to_it_is_refused(conn):
    # The cake takes 400 g of the weighed sponge; its variant 'Light' switches that line to the sponge's
    # variant 'Airy', which weighs 1000 g. Clearing Airy's weight would strand the switched line.
    sponge = weighed_sponge(conn)
    airy = weight_variant(conn, sponge, 'Airy', 1000.0)
    line = amount_line(sponge.id)
    cake = create_with_line(conn, 'Cake', line)
    switch = {'op': 'switch_sub_variant', 'line_id': line.id, 'variant_id': airy.id}
    create_variant(conn, cake, 'Light', operations=ops(switch))
    with pytest.raises(InUseError) as error:
        repo.update_variant(conn, replace(airy, operations=(SetMeta(op='set_meta', measured_weight_g=None),)))
    assert "variant 'Light' of 'Cake'" in str(error.value)


def test_switching_an_amount_line_to_a_variant_that_clears_the_weight_is_refused(conn):
    sponge = weighed_sponge(conn)
    unweighed = weight_variant(conn, sponge, 'Unweighed', None)
    line = amount_line(sponge.id)
    cake = create_with_line(conn, 'Cake', line)
    with pytest.raises(InvalidFieldError, match='measured weight') as error:
        create_variant(
            conn,
            cake,
            'Plain',
            operations=ops({'op': 'switch_sub_variant', 'line_id': line.id, 'variant_id': unweighed.id}),
        )
    assert error.value.loc == ('operations', 0, 'variant_id')


def test_a_yield_change_refusal_suggests_a_measured_weight_for_a_stranded_weight_line(conn):
    cream = recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Cream', yield_quantity=1, yield_unit='kg'), minted_ids=()
    )
    create_with_line(conn, 'Layer cake', amount_line(cream.id))
    with pytest.raises(InUseError, match='measured weight'):
        recipe_repo.update_recipe(conn, replace(cream, yield_quantity=24, yield_unit='rosettes'), minted_ids=())


def test_a_yield_change_that_turns_a_share_into_a_multiple_is_refused_for_patches_and_lines_choosing_a_variant(conn):
    # A batch of the dough, which makes 2, is half of it: in a line choosing its variant, and in a patch adding a
    # line. As "24 cookies" each would be one whole dough.
    dough = recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Dough', yield_quantity=2, yield_unit='batches'), minted_ids=()
    )
    rye = create_variant(conn, dough, 'Rye', operations=(SetMeta(op='set_meta', complexity=3),))

    def batch(variant_id=None):
        return replace(amount_line(dough.id, variant_id, 1.0), quantity_text='1 batch', unit='batch')

    create_with_line(conn, 'Jam rounds', batch(rye.id))
    pie = create_with_line(conn, 'Pie', replace(batch(), quantity_text='1', unit='x'))
    body = {'id': new_id(), 'quantity': 1, 'quantity_text': '1 batch', 'unit': 'batch', 'sub_recipe_id': dough.id}
    create_variant(conn, pie, 'Lidded', operations=ops({'op': 'add_line', 'after_line_id': None, 'line': body}))

    with pytest.raises(InUseError) as error:
        recipe_repo.update_recipe(conn, replace(dough, yield_quantity=24, yield_unit='cookies'), minted_ids=())
    assert str(error.value).startswith("'Jam rounds', variant 'Lidded' of 'Pie' take an amount of 'Dough'")
    assert recipe_repo.get_recipe(conn, dough.id) == dough

    saved = recipe_repo.update_recipe(conn, replace(dough, yield_quantity=3), minted_ids=()).recipe
    assert (saved.yield_quantity, saved.yield_unit) == (3, 'batches')


def test_a_yield_change_that_turns_a_switched_line_s_share_into_a_multiple_names_its_variant(conn):
    dough = recipe_repo.create_recipe(
        conn, Recipe(id=new_id(), title='Dough', yield_quantity=2, yield_unit='batches'), minted_ids=()
    )
    rye = create_variant(conn, dough, 'Rye', operations=(SetMeta(op='set_meta', complexity=3),))
    line = replace(amount_line(dough.id, None, 1.0), quantity_text='1 batch', unit='batch')
    pie = create_with_line(conn, 'Pie', line)
    switch = {'op': 'switch_sub_variant', 'line_id': line.id, 'variant_id': rye.id}
    create_variant(conn, pie, 'Dark', operations=ops(switch))
    with pytest.raises(InUseError, match="'Pie', variant 'Dark' of 'Pie' take an amount"):
        recipe_repo.update_recipe(conn, replace(dough, yield_quantity=24, yield_unit='cookies'), minted_ids=())
