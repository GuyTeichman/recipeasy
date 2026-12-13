"""The variant repository, and how variants meet recipes: a line naming a variant, and deleting a base.

State is built through the repositories' own operations on a really migrated database, using
invented recipes. Expected values are worked out by hand, not read from the code.
"""

import json
import uuid
from dataclasses import replace

import pytest

from recipeasy.domain.errors import InUseError, InvalidFieldError, NameTakenError, NotFoundError
from recipeasy.domain.patch import AddTag, RemoveLine, RescaleLine, SetMeta
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.variant import Variant
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import variants as repo


def new_id() -> str:
    return str(uuid.uuid4())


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


def test_created_variant_reads_back_with_every_field(conn, sponge):
    line_id, tag_id = new_id(), new_id()
    ops = (
        RemoveLine(op='remove_line', line_id=line_id),
        RescaleLine(op='rescale_line', line_id=line_id, factor=1.5),
        SetMeta(op='set_meta', photo=None),
        AddTag(op='add_tag', tag_id=tag_id),
    )
    created = create_variant(conn, sponge, '  Chocolate ', ops)
    assert (created.base_recipe_id, created.name, created.operations, created.status) == (
        sponge.id,
        '  Chocolate ',  # stored as given; compared by name key
        ops,
        'ok',
    )
    assert created.created_at is not None
    assert created.updated_at is not None
    assert repo.get_variant(conn, created.id) == created


def test_operations_are_stored_as_format_version_1_json_with_only_the_given_fields(conn, sponge):
    line_id = new_id()
    created = create_variant(
        conn, sponge, operations=(RemoveLine(op='remove_line', line_id=line_id), SetMeta(op='set_meta', photo=None))
    )
    row = conn.execute('SELECT format_version, operations FROM variant WHERE id = ?', (created.id,)).fetchone()
    assert row['format_version'] == 1
    assert json.loads(row['operations']) == [
        {'op': 'remove_line', 'line_id': line_id},
        {'op': 'set_meta', 'photo': None},  # an explicit null clears the photo; unset fields are not stored
    ]


def test_a_stored_patch_is_validated_on_read(conn, sponge):
    # A row written by hand with an op this version does not know is refused, never half-read.
    created = create_variant(conn, sponge)
    conn.execute(
        'UPDATE variant SET operations = ? WHERE id = ?', (json.dumps([{'op': 'rename', 'title': 'x'}]), created.id)
    )
    with pytest.raises(InvalidFieldError) as error:
        repo.get_variant(conn, created.id)
    assert error.value.loc == ('operations', 0)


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


def test_update_changes_name_operations_and_status(conn, sponge):
    created = create_variant(conn, sponge)
    # Backdated, so the bump shows even within one millisecond.
    conn.execute("UPDATE variant SET updated_at = '2000-01-01T00:00:00.000Z' WHERE id = ?", (created.id,))
    ops = (RemoveLine(op='remove_line', line_id=new_id()),)
    updated = repo.update_variant(conn, replace(created, name='Dark chocolate', operations=ops, status='needs_review'))
    assert (updated.name, updated.operations, updated.status, updated.base_recipe_id) == (
        'Dark chocolate',
        ops,
        'needs_review',
        sponge.id,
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
    )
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
