"""What a patch refers to outside its base (#367): `patch_refs` over parsed operations, and `parse_leniently` over a
stored patch this version may only partly read.

Ids are readable uuids; expected refs are worked out by hand from ADR-0003's table of operations.
"""

import types
import typing

from pydantic import BaseModel

from recipeasy.domain import patch
from recipeasy.domain.patch import (
    REFERENCES,
    AddLine,
    AddStep,
    AddTag,
    LenientPatch,
    LineBody,
    NewLine,
    NewStep,
    PatchRef,
    RemoveLine,
    RemoveStep,
    RemoveTag,
    ReplaceLine,
    ReplaceStep,
    RescaleLine,
    SetMeta,
    StepBody,
    SwitchSubVariant,
    parse_leniently,
    patch_refs,
)


def uid(n: int) -> str:
    return f'00000000-0000-4000-8000-{n:012d}'


LINE, OTHER_LINE, STEP, INGREDIENT, SUB_RECIPE, VARIANT, TAG = (uid(n) for n in range(1, 8))


# ---- patch_refs, one operation kind at a time ----


def test_an_added_ingredient_line_refers_to_its_ingredient():
    op = AddLine(
        op='add_line', after_line_id=None, line=NewLine(id=LINE, quantity=2, unit='g', ingredient_id=INGREDIENT)
    )
    assert patch_refs([op]) == (PatchRef('ingredient', INGREDIENT, op),)


def test_an_added_sub_recipe_line_refers_to_its_sub_recipe():
    op = AddLine(
        op='add_line', after_line_id=OTHER_LINE, line=NewLine(id=LINE, quantity=1, unit='x', sub_recipe_id=SUB_RECIPE)
    )
    assert patch_refs([op]) == (PatchRef('sub_recipe', SUB_RECIPE, op),)


def test_a_replaced_ingredient_line_refers_to_its_ingredient():
    op = ReplaceLine(op='replace_line', line_id=LINE, line=LineBody(quantity=1, ingredient_id=INGREDIENT))
    assert patch_refs([op]) == (PatchRef('ingredient', INGREDIENT, op),)


def test_a_replaced_sub_recipe_line_refers_to_its_sub_recipe():
    op = ReplaceLine(op='replace_line', line_id=LINE, line=LineBody(quantity=1, unit='x', sub_recipe_id=SUB_RECIPE))
    assert patch_refs([op]) == (PatchRef('sub_recipe', SUB_RECIPE, op),)


def test_a_switch_refers_to_the_variant_it_switches_to():
    op = SwitchSubVariant(op='switch_sub_variant', line_id=LINE, variant_id=VARIANT)
    assert patch_refs([op]) == (PatchRef('variant', VARIANT, op),)


def test_a_switch_back_to_the_sub_recipe_itself_refers_to_nothing_outside_the_base():
    assert patch_refs([SwitchSubVariant(op='switch_sub_variant', line_id=LINE, variant_id=None)]) == ()


def test_adding_or_removing_a_tag_refers_to_the_tag():
    add, remove = AddTag(op='add_tag', tag_id=TAG), RemoveTag(op='remove_tag', tag_id=uid(8))
    assert patch_refs([add, remove]) == (PatchRef('tag', TAG, add), PatchRef('tag', uid(8), remove))


def test_operations_on_the_base_s_own_lines_and_steps_refer_to_nothing_outside_it():
    step = StepBody(text='Bake', input_line_ids=[LINE])
    ops = [
        RemoveLine(op='remove_line', line_id=LINE),
        RescaleLine(op='rescale_line', line_id=LINE, factor=2),
        ReplaceStep(op='replace_step', step_id=STEP, step=step),
        AddStep(op='add_step', after_step_id=STEP, step=NewStep(id=uid(9), text='Cool', input_step_ids=[STEP])),
        RemoveStep(op='remove_step', step_id=STEP),
        SetMeta(op='set_meta', work_time_s=600),
    ]
    assert patch_refs(ops) == ()


def test_refs_come_in_operation_order_one_per_reference():
    first = AddTag(op='add_tag', tag_id=TAG)
    second = AddLine(op='add_line', after_line_id=None, line=NewLine(id=LINE, quantity=2, ingredient_id=INGREDIENT))
    third = AddTag(op='add_tag', tag_id=TAG)
    assert patch_refs([first, second, third]) == (
        PatchRef('tag', TAG, first),
        PatchRef('ingredient', INGREDIENT, second),
        PatchRef('tag', TAG, third),
    )


# ---- every id field of every operation is either a reference or a place in the base ----

# Ids naming the base's own lines and steps, or ones a patch mints: never something a delete or merge elsewhere
# could leave dangling. A path walks fields with '.', a list's items with '[]', a mapping's keys with '{}'.
WITHIN_THE_BASE = {
    ReplaceLine: {'line_id'},
    AddLine: {'after_line_id', 'line.id'},
    RemoveLine: {'line_id'},
    RescaleLine: {'line_id'},
    SwitchSubVariant: {'line_id'},
    ReplaceStep: {'step_id', 'step.input_line_ids[]', 'step.input_step_ids[]', 'step.portions{}'},
    AddStep: {'after_step_id', 'step.id', 'step.input_line_ids[]', 'step.input_step_ids[]', 'step.portions{}'},
    RemoveStep: {'step_id'},
}


def id_paths(annotation, path=''):
    """Every path at which `annotation` (a type, as annotated) holds a patch Id."""
    if annotation is patch.Id or annotation == patch.Id:
        return {path}
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        hints = typing.get_type_hints(annotation, include_extras=True)
        return {
            found
            for name in annotation.model_fields
            for found in id_paths(hints[name], f'{path}.{name}' if path else name)
        }
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if origin in (typing.Union, types.UnionType):
        return {found for arg in args for found in id_paths(arg, path)}
    if origin is list:
        return id_paths(args[0], f'{path}[]')
    if origin is dict:
        keys = {f'{path}{{}}'} if id_paths(args[0], 'key') else set()
        return keys | id_paths(args[1], f'{path}{{}}.value')
    if origin is typing.Annotated:
        return id_paths(args[0], path)
    return set()


def operation_models():
    union = typing.get_args(patch.Operation)[0]
    return typing.get_args(union)


def test_the_walk_finds_every_operation_model():
    assert len(operation_models()) == 11


def test_every_id_field_of_every_operation_is_a_reference_or_a_place_in_the_base():
    # A new operation, or a new id field (a v2 format, #287), must be sorted into one or the other: an id that
    # names something outside the base and is missing from REFERENCES would let a delete leave it dangling.
    for model in operation_models():
        referenced = {path for _, path in REFERENCES.get(model, ())}
        assert id_paths(model) == referenced | WITHIN_THE_BASE.get(model, set()), model.__name__
        assert not referenced & WITHIN_THE_BASE.get(model, set()), model.__name__


def test_the_references_are_the_four_kinds_adr_0003_names():
    assert {model: set(paths) for model, paths in REFERENCES.items()} == {
        ReplaceLine: {('ingredient', 'line.ingredient_id'), ('sub_recipe', 'line.sub_recipe_id')},
        AddLine: {('ingredient', 'line.ingredient_id'), ('sub_recipe', 'line.sub_recipe_id')},
        SwitchSubVariant: {('variant', 'variant_id')},
        AddTag: {('tag', 'tag_id')},
        RemoveTag: {('tag', 'tag_id')},
    }


# ---- parse_leniently: a stored patch read as far as this version can ----


def stored_add_tag(tag_id):
    return {'op': 'add_tag', 'tag_id': tag_id}


def test_a_readable_patch_is_read_whole():
    stored = [stored_add_tag(TAG), {'op': 'remove_line', 'line_id': LINE}]
    assert parse_leniently(stored, 1) == LenientPatch(
        operations=(AddTag(op='add_tag', tag_id=TAG), RemoveLine(op='remove_line', line_id=LINE)),
        unread_ids=frozenset(),
    )


def test_an_operation_that_cannot_be_read_hides_nothing_of_the_others():
    stored = ['junk', 3, None, [1], {'op': 'switch_sub_variant'}, stored_add_tag(TAG)]
    assert parse_leniently(stored, 1) == LenientPatch(
        operations=(AddTag(op='add_tag', tag_id=TAG),), unread_ids=frozenset()
    )


def test_every_id_in_an_operation_that_cannot_be_read_may_be_a_reference():
    # A misspelt field makes the whole add_line unreadable; its ids are kept, as anything it may refer to.
    stored = [
        {'op': 'add_line', 'after_line_id': OTHER_LINE, 'line': {'id': LINE, 'quantity': 1, 'sub_recipe': SUB_RECIPE}},
        stored_add_tag(TAG),
    ]
    assert parse_leniently(stored, 1) == LenientPatch(
        operations=(AddTag(op='add_tag', tag_id=TAG),), unread_ids=frozenset({OTHER_LINE, LINE, SUB_RECIPE})
    )


def test_a_patch_of_a_newer_format_is_read_as_unread_ids_only():
    # Its layout is unknown: even an operation shaped like v1's is not trusted to mean what v1's does.
    stored = [stored_add_tag(TAG), {'op': 'rename', 'title': 'x', 'ids': [INGREDIENT]}]
    assert parse_leniently(stored, 99) == LenientPatch(operations=(), unread_ids=frozenset({TAG, INGREDIENT}))


def test_a_stored_value_that_is_no_array_is_unread():
    assert parse_leniently({'op': 'add_tag', 'tag_id': TAG}, 1) == LenientPatch((), frozenset({TAG}))


def test_an_element_an_upgrade_step_cannot_take_is_unread_and_the_others_are_upgraded():
    # A made-up v1 -> v2 step renaming add_tag's `tag` to `tag_id`: on an element with no `tag` it raises KeyError.
    # That element is unread (its ids kept), never an error: a delete refusal must not become a 500 (#287).
    def rename_tag(operations):
        return [{'op': op['op'], 'tag_id': op['tag']} for op in operations]

    stored = [{'op': 'add_tag', 'tag': TAG}, {'op': 'mystery', 'id': VARIANT}]
    assert parse_leniently(stored, 1, steps={1: rename_tag}, to_version=2) == LenientPatch(
        operations=(AddTag(op='add_tag', tag_id=TAG),), unread_ids=frozenset({VARIANT})
    )
