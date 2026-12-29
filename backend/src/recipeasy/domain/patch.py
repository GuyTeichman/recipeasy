"""Patch format v2: a variant's operations, validated, upgraded by format version, and applied to its base.

A variant is stored as a patch, never a copy: an ordered list of operations, each targeting a line,
step or tag of the base by its stable id, never by position. The stored form is a JSON array of
objects, each with an ``op`` naming its kind. That form is a compatibility contract (ADR-0003):
exports carry it, so an operation's meaning never changes within a format version, and a stored
patch of an older version is upgraded on read, one version step at a time. v2 (ADR-0007) lets `set_meta` set a
variant's own description, notes and tin size; every v1 operation means what it did, and a save writes the lowest
version that holds its patch (`version_needed`), so a patch using nothing new stays readable by a Recipeasy before v2.

Validation is strict: an unknown op or field, or a value of the wrong JSON type, is refused, never
ignored or coerced, so a misspelt target cannot silently become a no-op.

``apply`` is pure and never raises. An operation whose target is gone (the base no longer has the
line or step, the tag or variant was deleted), or that cannot be applied (a rescale past the largest
float), is not applied and is reported in ``PatchResult.stale`` with a reason, so the caller can mark
the variant "needs review"; the rest of the patch still applies.

A line body must also pass the per-line rules a recipe's own lines obey; ``prepare_line_body`` checks
and normalises one, and saving a variant runs it on every body (with the database checks the
repository adds).
"""

import copy
import json
import math
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Annotated, Any, Literal, cast, get_args

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator
from pydantic.json_schema import SkipJsonSchema

from recipeasy.domain.catalogue import Tag
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.limits import (
    MAX_COMPLEXITY,
    MAX_DURATION_S,
    MAX_QUANTITY_TEXT,
    MAX_SCALE_FACTOR,
    MAX_SERVINGS,
    MIN_COMPLEXITY,
    MIN_SCALE_FACTOR,
)
from recipeasy.domain.names import name_key
from recipeasy.domain.portions import amount_in_line_unit, amounts_in_range, move_amounts, rescale_amounts
from recipeasy.domain.recipe import (
    MAX_EXTRA_YIELDS,
    ExtraYield,
    IngredientLine,
    Portion,
    Recipe,
    Step,
    normalise_multiple,
    quantity_given_by_text,
    validate_line,
    validate_yields,
)

__all__ = [
    'FORMAT_VERSION',
    'OWN_DETAILS',
    'OwnDetail',
    'REFERENCES',
    'UPGRADES',
    'YIELD_FIELDS',
    'YIELD_GROUP',
    'AddLine',
    'AddStep',
    'AddTag',
    'BaseChange',
    'BaseWas',
    'ExtraYieldBody',
    'ExtraYieldWas',
    'LenientPatch',
    'LineBody',
    'NewLine',
    'NewStep',
    'Operation',
    'PatchRef',
    'PatchResult',
    'RefKind',
    'PortionBody',
    'RemoveLine',
    'RemoveStep',
    'RemoveTag',
    'ReplaceLine',
    'ReplaceStep',
    'RescaleLine',
    'SetMeta',
    'StaleOperation',
    'StaleReason',
    'StepBody',
    'SwitchSubVariant',
    'YieldWas',
    'apply',
    'base_changes',
    'check_own_yields',
    'dump_operations',
    'line_from_body',
    'meta_overrides',
    'own_details',
    'own_value',
    'own_yields',
    'parse_leniently',
    'parse_operations',
    'patch_refs',
    'sets_own_yields',
    'prepare_line_body',
    'record_base_was',
    'upgrade',
    'version_needed',
]

FORMAT_VERSION = 2
"""The newest patch format this code reads and writes. A stored patch records the version it was written in."""

YIELD_GROUP = ('yield_quantity', 'yield_unit', 'yield_label')
"""`set_meta`'s main yield fields (v2): given all together, as the servings pair is."""

YIELD_FIELDS = frozenset({*YIELD_GROUP, 'extra_yields'})
"""Every `set_meta` field that gives a variant its own yields (v2), the measured weight aside."""

_YIELD_RULE_FIELDS = YIELD_FIELDS | {'measured_weight_g'}

V2_META_FIELDS = frozenset({'description', 'notes', 'tin_size', *YIELD_FIELDS, 'base_was'})
"""The `set_meta` fields v2 added (ADR-0007). v2 is released: from 0.10.1 on, a new field is a new version."""

OwnDetail = Literal['description', 'notes', 'tin_size', 'main_yield', 'extra_yields']

OWN_DETAILS: tuple[OwnDetail, ...] = get_args(OwnDetail)
"""The details a variant can set for itself whose base's value its `set_meta` records in `base_was` (v2, #287 Q4),
by their `base_was` key: the main yield group is one, `main_yield`."""

_DETAIL_FIELDS: Mapping[str, tuple[str, ...]] = {
    'description': ('description',),
    'notes': ('notes',),
    'tin_size': ('tin_size',),
    'main_yield': YIELD_GROUP,
    'extra_yields': ('extra_yields',),
}
"""Each own detail -> the `set_meta` fields that set it."""


def _v1_to_v2(operations: list[Any]) -> list[Any]:
    """v1 to v2: every v1 operation means the same in v2, so it comes through unchanged.

    A v1 `set_meta` carrying a v2 field is refused: v1 never had it, so the data is damaged, and reading it as v2
    would make the version number mean nothing.
    """
    for index, element in enumerate(operations):
        if not isinstance(element, dict):
            continue  # not an operation at all: validation refuses it
        operation = cast(dict[str, Any], element)
        if operation.get('op') == 'set_meta':
            # Named by a field the cook set, not by the record beside it.
            if newer := sorted(V2_META_FIELDS & operation.keys(), key=lambda name: (name == 'base_was', name)):
                raise InvalidFieldError(
                    ('operations', index, newer[0]), f'a format version 1 set_meta has no {newer[0]}'
                )
    return operations


UPGRADES: Mapping[int, Callable[[list[Any]], list[Any]]] = {1: _v1_to_v2}
"""Version n -> a pure function taking version n's stored operations to version n + 1's.

A format change adds one entry (and its tests) and bumps FORMAT_VERSION; a stored patch is upgraded on read and so
never needs rewriting in the database. A step may refuse an element no version n holds (InvalidFieldError naming it).
"""


def _not_blank(text: str) -> str:
    # The name key drops all Unicode whitespace and invisible characters, so '​' is blank too.
    if not name_key(text):
        raise ValueError('must not be blank')
    return text


# The bounds (`domain.limits`) are those the recipe API puts on what a patch may set, so a variant cannot store what
# its base could not.
Id = Annotated[str, Field(pattern=r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')]
Amount = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Seconds = Annotated[int, Field(ge=0, le=MAX_DURATION_S)]
Complexity = Annotated[int, Field(ge=MIN_COMPLEXITY, le=MAX_COMPLEXITY)]
Servings = Annotated[int, Field(ge=1, le=MAX_SERVINGS)]
Factor = Annotated[float, Field(ge=MIN_SCALE_FACTOR, le=MAX_SCALE_FACTOR, allow_inf_nan=False)]
Text = Annotated[str, AfterValidator(_not_blank)]


class _Model(BaseModel):
    # strict: JSON true is not a quantity of 1, nor "2" a factor of 2. extra='forbid': no field is ignored.
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)


class LineBody(_Model):
    """An ingredient line's fields as a patch stores them: exactly one of an ingredient and a sub-recipe.

    Derived values (normalised quantity, ingredient name, sub-recipe yield) are not part of the format:
    they are worked out from these when the variant is resolved, as for a base recipe's lines. Nor is a
    sub-recipe's variant: a patch chooses one only with `switch_sub_variant`, which checks it.
    """

    group_label: str | None = None
    quantity_text: Annotated[str, Field(max_length=MAX_QUANTITY_TEXT)] | None = None
    quantity: Amount | None = None
    unit: str | None = None
    item_size: Literal['each', 's', 'm', 'l', 'xl'] | None = None
    ingredient_id: Id | None = None
    sub_recipe_id: Id | None = None
    optional: bool = False
    prep_note: str | None = None

    @model_validator(mode='after')
    def _one_source(self) -> 'LineBody':
        if (self.ingredient_id is None) == (self.sub_recipe_id is None):
            raise ValueError('a line names exactly one of ingredient_id and sub_recipe_id')
        if self.item_size is not None and self.ingredient_id is None:
            raise ValueError('only an ingredient line has an item size')
        return self


class NewLine(LineBody):
    """A line a patch adds, with the id the app minted for it."""

    id: Id


class PortionBody(_Model):
    """How much of an input a step uses (#76): a fraction (at most 1), or an amount in a named unit.

    An amount names its `unit` (null: a bare count), so a later change to the line's unit in the base or
    the patch can never make 120 g read as 120 ml. It is put in the line's unit when the patch is applied.
    """

    kind: Literal['fraction', 'amount']
    value: Amount
    unit: str | None = None

    @model_validator(mode='after')
    def _fraction_at_most_whole(self) -> 'PortionBody':
        if self.kind == 'fraction' and self.value > 1:
            raise ValueError('a fraction is at most 1, the whole')
        if self.kind == 'fraction' and 'unit' in self.model_fields_set:
            raise ValueError('a fraction has no unit')
        if self.kind == 'amount' and 'unit' not in self.model_fields_set:
            raise ValueError('an amount names its unit (null for a bare count)')
        return self


class StepBody(_Model):
    """A method step's fields as a patch stores them; inputs are line ids and earlier step ids.

    `portions` maps an input's id to the portion of it the step uses; an input not in it uses the whole.
    Added to v1 before its release (#76), so a step stored without it still parses.
    """

    text: Text
    duration_s: Seconds | None = None
    temperature: Annotated[float, Field(allow_inf_nan=False)] | None = None
    temperature_unit: Literal['C', 'F'] | None = None
    input_line_ids: list[Id] = Field(default_factory=list)
    input_step_ids: list[Id] = Field(default_factory=list)
    portions: dict[Id, PortionBody] = Field(default_factory=dict)

    @model_validator(mode='after')
    def _temperature_with_unit(self) -> 'StepBody':
        if (self.temperature is None) != (self.temperature_unit is None):
            raise ValueError('temperature and temperature_unit go together')
        return self

    @model_validator(mode='after')
    def _portions_of_inputs(self) -> 'StepBody':
        for input_id, portion in self.portions.items():
            if input_id not in self.input_line_ids and input_id not in self.input_step_ids:
                raise ValueError(f'a portion of {input_id}, which is not an input of this step')
            if input_id in self.input_step_ids and portion.kind != 'fraction':
                raise ValueError("an earlier step's output has no amount; give a fraction")
        return self


class NewStep(StepBody):
    """A step a patch adds, with the id the app minted for it."""

    id: Id


class ReplaceLine(_Model):
    """Replace a line's fields whole; it keeps its id and position.

    It keeps its sub-recipe variant too while its sub-recipe stays the same, and loses it otherwise:
    a variant belongs to one recipe.
    """

    op: Literal['replace_line']
    line_id: Id
    line: LineBody


class AddLine(_Model):
    """Add a line after another one, or first when `after_line_id` is null.

    A sub-recipe line starts on the sub-recipe itself; a later `switch_sub_variant` can choose a variant.
    """

    op: Literal['add_line']
    after_line_id: Id | None
    line: NewLine


class RemoveLine(_Model):
    """Remove a line, and every step input pointing at it."""

    op: Literal['remove_line']
    line_id: Id


class RescaleLine(_Model):
    """Multiply a line's quantity by `factor`; a range's two ends both scale, as in scaling."""

    op: Literal['rescale_line']
    line_id: Id
    factor: Factor


class SwitchSubVariant(_Model):
    """Make a sub-recipe line use one of that sub-recipe's variants, or the sub-recipe itself when null."""

    op: Literal['switch_sub_variant']
    line_id: Id
    variant_id: Id | None


class ReplaceStep(_Model):
    """Replace a step's fields whole; it keeps its id and position."""

    op: Literal['replace_step']
    step_id: Id
    step: StepBody


class AddStep(_Model):
    """Add a step after another one, or first when `after_step_id` is null."""

    op: Literal['add_step']
    after_step_id: Id | None
    step: NewStep


class RemoveStep(_Model):
    """Remove a step, and every later step's input from it."""

    op: Literal['remove_step']
    step_id: Id


class AddTag(_Model):
    """Add a manual tag to the variant (a no-op when the base already has it)."""

    op: Literal['add_tag']
    tag_id: Id


class RemoveTag(_Model):
    """Remove a manual tag the variant inherits from its base (a no-op when the base has no such tag)."""

    op: Literal['remove_tag']
    tag_id: Id


class ExtraYieldBody(_Model):
    """One of a variant's own extra yields (v2), as `domain.recipe.ExtraYield` holds it: the same batch in other terms.

    Its unit, note and tin are text, not blank; their lengths and the recipe's other yield rules are checked on save
    against the variant as resolved.
    """

    quantity: Amount
    unit: Text
    note: Text | None = None
    tin: Text | None = None


class YieldWas(_Model):
    """The base's main yield as `base_was` records it: all three keys, null where unused (none at all: all null)."""

    quantity: Annotated[float, Field(allow_inf_nan=False)] | None
    unit: str | None
    label: str | None


class ExtraYieldWas(_Model):
    """One of the base's extra yields as `base_was` records it."""

    quantity: Annotated[float, Field(allow_inf_nan=False)]
    unit: str
    note: str | None = None
    tin: str | None = None


class BaseWas(_Model):
    """What the base said, for each own detail its `set_meta` sets, when the variant set it (v2, #287 Q4).

    Written by the server on save (`record_base_was`), never taken from a client; compared with the base on read
    (`base_changes`), so the variant's page can warn that the base's version changed since. A key is given only for a
    detail the same `set_meta` sets: a text (null when the base had none), the main yield group as one `main_yield`
    object, the extra yields as a list ([] for none). A copy of what the base held, so its texts are not checked as a
    variant's own are (no blank rule, no cap): the base's own rules held them.
    """

    description: str | None = None
    notes: str | None = None
    tin_size: str | None = None
    # Null only as the default for "not given": a given null is refused, so the schema does not offer it.
    main_yield: YieldWas | SkipJsonSchema[None] = None
    # A JSON list, read as a tuple so the operation stays hashable; never null.
    extra_yields: Annotated[tuple[ExtraYieldWas, ...], Field(strict=False)] = ()

    @model_validator(mode='after')
    def _records_something(self) -> 'BaseWas':
        if not self.model_fields_set:
            raise ValueError('base_was records at least one detail')
        if 'main_yield' in self.model_fields_set and self.main_yield is None:
            raise ValueError('main_yield is an object ({quantity, unit, label}, null where unused), never null')
        return self


class SetMeta(_Model):
    """Override the given metadata fields; one given as null clears it. Fields left out keep the base's value.

    Servings are set as a pair: `servings_low` and `servings_high` both given (high null for one
    number, both null to clear), so a variant's range is never half its own and half its base's.
    No photo: a variant's own photo is a column of its row, outside the patch (#176, ADR-0003).
    The description, notes and tin size (v2, ADR-0007) replace the base's whole text; none is blank. Their
    length caps are save rules (`recipe_checks.check_patch_texts`), not the format's, so a later cap never makes a
    stored patch unreadable.

    The main yield (v2) is a group, as the servings are: `yield_quantity`, `yield_unit` and `yield_label` all given,
    a quantity and unit with the label null, a label with the other two null, or all three null. `extra_yields`
    replaces the base's whole list ([] for none) and is given whenever the main yield is, so a new batch never keeps
    extra yields that described the base's (#257); given alone, it keeps the base's main yield. The recipe's other
    yield rules are checked on save against the variant as resolved (`recipe.validate_yields`).

    `base_was` (v2, #287 Q4) records, for each own detail this operation sets, what the base said then; it is no
    override and changes nothing the variant resolves to (see `BaseWas`).
    """

    op: Literal['set_meta']
    work_time_s: Seconds | None = None
    total_time_s: Seconds | None = None
    complexity: Complexity | None = None
    servings_low: Servings | None = None
    servings_high: Servings | None = None
    measured_weight_g: Amount | None = None
    description: Text | None = None
    notes: Text | None = None
    tin_size: Text | None = None
    yield_quantity: Amount | None = None
    yield_unit: Text | None = None
    yield_label: Text | None = None
    # A JSON list, read as a tuple so the operation stays hashable; never null.
    extra_yields: Annotated[tuple[ExtraYieldBody, ...], Field(max_length=MAX_EXTRA_YIELDS, strict=False)] = ()
    # Null only as the default for "not given": a given null is refused, so the schema does not offer it.
    base_was: Annotated[
        BaseWas | SkipJsonSchema[None],
        Field(
            description='What the base said of each own detail this set_meta sets, when the variant set it: written '
            'by the server on save; a value a client sends is ignored'
        ),
    ] = None

    @model_validator(mode='after')
    def _sets_something(self) -> 'SetMeta':
        given = self.model_fields_set - {'op', 'base_was'}
        if not given:
            raise ValueError(
                'set_meta must set at least one of work_time_s, total_time_s, complexity, servings_low and '
                'servings_high, measured_weight_g, description, notes, tin_size, the yield (yield_quantity, '
                'yield_unit and yield_label) and extra_yields'
            )
        if given & set(YIELD_GROUP) and not given >= set(YIELD_GROUP):
            raise ValueError('set_meta sets yield_quantity, yield_unit and yield_label together (null where unused)')
        if given & set(YIELD_GROUP) and 'extra_yields' not in given:
            raise ValueError(
                "set_meta gives extra_yields with its own yield ([] for none): the base's described another batch"
            )
        if (self.yield_quantity is None) != (self.yield_unit is None):
            raise ValueError('yield_quantity and yield_unit are given together or both null')
        if self.yield_quantity is not None and self.yield_label is not None:
            raise ValueError('a yield is a quantity and unit or a label, not both: the other null')
        if ('servings_low' in given) != ('servings_high' in given):
            raise ValueError('set_meta sets servings_low and servings_high together (high null for one number)')
        if self.servings_high is not None and (self.servings_low is None or self.servings_high < self.servings_low):
            raise ValueError('servings_high needs a servings_low no greater than it')
        if 'base_was' in self.model_fields_set:
            if self.base_was is None:
                raise ValueError('base_was is an object, never null')
            for detail in self.base_was.model_fields_set:
                if not given >= set(_DETAIL_FIELDS[detail]):
                    raise ValueError(f'base_was records {detail} only beside the {detail} this set_meta sets')
        return self


Operation = Annotated[
    ReplaceLine
    | AddLine
    | RemoveLine
    | RescaleLine
    | SwitchSubVariant
    | ReplaceStep
    | AddStep
    | RemoveStep
    | AddTag
    | RemoveTag
    | SetMeta,
    Field(discriminator='op'),
]
"""One patch operation of the current format version."""

_OPERATIONS = TypeAdapter(list[Operation])
_OPERATION: TypeAdapter[Operation] = TypeAdapter(Operation)


def upgrade(
    operations: Any,
    from_version: int,
    *,
    to_version: int = FORMAT_VERSION,
    steps: Mapping[int, Callable[[list[Any]], list[Any]]] = UPGRADES,
) -> Any:
    """Bring stored operations of `from_version` up to `to_version`, one version step at a time; input untouched.

    A version below 1, or newer than this Recipeasy knows, is refused with InvalidFieldError on `format_version`.
    """
    if from_version < 1:
        raise InvalidFieldError(('format_version',), f'patch format version {from_version} does not exist')
    if from_version > to_version:
        raise InvalidFieldError(
            ('format_version',),
            f'patch format version {from_version} is newer than this Recipeasy knows ({to_version}); '
            'upgrade Recipeasy to read it',
        )
    operations = copy.deepcopy(operations)  # step functions may build on their input; the caller's stays as it was
    for version in range(from_version, to_version):
        operations = steps[version](operations)
    return operations


def parse_operations(operations: Any, format_version: int) -> tuple[Operation, ...]:
    """Validate stored operations (decoded JSON) of `format_version` into current-version operations.

    Raises InvalidFieldError naming the first offending field, under `operations` (or `format_version`).
    """
    upgraded = upgrade(operations, format_version)
    try:
        return tuple(_OPERATIONS.validate_python(upgraded))
    except ValidationError as error:
        first = error.errors()[0]
        raise InvalidFieldError(('operations', *first['loc']), first['msg']) from None


def dump_operations(operations: Sequence[Operation]) -> list[dict[str, Any]]:
    """The stored, current-version form of `operations`: only the fields each was given, explicit nulls kept."""
    return [operation.model_dump(mode='json', exclude_unset=True) for operation in operations]


def version_needed(operations: Sequence[Operation]) -> int:
    """The lowest format version that holds `operations`, which a save writes (#287, Q1): 2 only if one uses a v2 field.

    `dump_operations` writes every version's operations alike, so a patch using nothing new is a v1 patch, and a
    Recipeasy from before v2 (an older install an export is restored onto) can still read it.
    """
    if any(isinstance(op, SetMeta) and op.model_fields_set & V2_META_FIELDS for op in operations):
        return 2
    return 1


RefKind = Literal['ingredient', 'sub_recipe', 'variant', 'tag']
"""What an operation can name outside its base: something a delete or merge elsewhere could leave dangling."""

REFERENCES: Mapping[type, tuple[tuple[RefKind, str], ...]] = {
    ReplaceLine: (('ingredient', 'line.ingredient_id'), ('sub_recipe', 'line.sub_recipe_id')),
    AddLine: (('ingredient', 'line.ingredient_id'), ('sub_recipe', 'line.sub_recipe_id')),
    SwitchSubVariant: (('variant', 'variant_id'),),
    AddTag: (('tag', 'tag_id'),),
    RemoveTag: (('tag', 'tag_id'),),
}
"""Each operation kind -> the fields (a dotted path) naming something outside its base, and what kind each names.

The one place that says where a reference sits in a patch (#367): the repositories ask `patch_refs`, never the stored
JSON. Every other id field names the base's own lines and steps, or one the patch mints; a test sorts every id field
of every operation into one or the other, so a new operation or format version cannot slip past.
"""


@dataclass(frozen=True)
class PatchRef:
    """One reference of a patch: its kind, the id it names, and the operation that holds it."""

    kind: RefKind
    target_id: str
    operation: 'Operation'


def patch_refs(operations: Sequence[Operation]) -> tuple[PatchRef, ...]:
    """What `operations` name outside their base, in order, one per reference; a null (a switch back) names nothing."""
    refs: list[PatchRef] = []
    for operation in operations:
        for kind, path in REFERENCES.get(type(operation), ()):
            value: Any = operation
            for name in path.split('.'):
                value = getattr(value, name)
            if value is not None:
                refs.append(PatchRef(kind, value, operation))
    return tuple(refs)


@dataclass(frozen=True)
class LenientPatch:
    """A stored patch read as far as this version can: its readable operations, and the ids in the rest."""

    operations: tuple['Operation', ...]
    unread_ids: frozenset[str]


_AN_ID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')


def parse_leniently(
    operations: Any,
    format_version: int,
    *,
    steps: Mapping[int, Callable[[list[Any]], list[Any]]] = UPGRADES,
    to_version: int = FORMAT_VERSION,
) -> LenientPatch:
    """Stored operations (decoded JSON) of `format_version`, each read on its own; never raises.

    For a question that must not be blocked, or misled, by one bad element: which variants refer to something. An
    operation this version cannot read (corrupt, or of a newer format version, whose layout is unknown) hides nothing
    of the others. What it refers to cannot be known, so every id in it is kept in `unread_ids`: a caller refusing a
    delete counts it as a use, one walking what a variant contains as an edge. Use `parse_operations` to read a patch
    to apply or store it. `steps` and `to_version` are `upgrade`'s, for tests.
    """
    if not isinstance(operations, list):  # no patch at all (the schema stores an array): nothing to read
        return LenientPatch((), _ids_in([operations]))
    elements = cast(list[Any], operations)  # a list of decoded JSON, read element by element below
    try:
        upgraded = upgrade(elements, format_version, to_version=to_version, steps=steps)
    except InvalidFieldError as error:
        if error.loc == ('format_version',):  # a version this one does not know: no element can be read
            return LenientPatch((), _ids_in(elements))
        upgraded = None  # a step refused one element: upgrade the elements one at a time
    except Exception:  # noqa: BLE001 - a step choking on a junk element: upgrade the elements one at a time
        upgraded = None
    if upgraded is not None:
        try:
            return LenientPatch(tuple(_OPERATIONS.validate_python(upgraded)), frozenset())
        except ValidationError:
            pass  # one bad element: read the others one at a time
        pairs: list[tuple[Any, Any]] = [(element, element) for element in upgraded]
    else:
        pairs = [(element, _upgrade_one(element, format_version, to_version, steps)) for element in elements]
    readable: list[Operation] = []
    unread: list[Any] = []
    for stored, element in pairs:
        try:
            readable.append(_OPERATION.validate_python(element))
        except ValidationError:
            unread.append(stored)
    return LenientPatch(tuple(readable), _ids_in(unread))


_UNREADABLE = object()  # what an element an upgrade step cannot take becomes: no operation validates it


def _upgrade_one(
    element: Any, format_version: int, to_version: int, steps: Mapping[int, Callable[[list[Any]], list[Any]]]
) -> Any:
    try:
        (upgraded,) = upgrade([element], format_version, to_version=to_version, steps=steps)
    except Exception:  # noqa: BLE001 - whatever a step raises on it, this element is unread
        return _UNREADABLE
    return upgraded


def _ids_in(elements: Sequence[Any]) -> frozenset[str]:
    return frozenset(_AN_ID.findall(json.dumps(list(elements))))


class StaleReason(StrEnum):
    """Why an operation was not applied."""

    MISSING = 'missing'  # its line, step, step input, tag or variant is not there
    ALREADY_PRESENT = 'already_present'  # it adds a line or step whose id the recipe already has
    NOT_A_SUB_RECIPE_LINE = 'not_a_sub_recipe_line'  # it switches the variant of a line that names no sub-recipe
    NOT_A_VARIANT_OF_THE_SUB_RECIPE = 'not_a_variant_of_the_sub_recipe'  # the variant is another recipe's
    INPUT_NOT_EARLIER = 'input_not_earlier'  # a step's input step comes at or after it
    # A step's amount of the line cannot be put in the line's unit: it has none to take it from, or the
    # units need a density (grams of a line now in millilitres)
    AMOUNT_NOT_CONVERTIBLE = 'amount_not_convertible'
    # The rescaled amount is too large for a float, or a step's amount of the line, converted or rescaled,
    # would be infinite or 0
    OUT_OF_RANGE = 'out_of_range'


@dataclass(frozen=True)
class StaleOperation:
    """An operation that was not applied, and why."""

    index: int  # its place in the patch
    operation: Operation
    missing_id: str  # the id it concerns: the one it could not find, or the line it could not rescale
    reason: StaleReason


@dataclass(frozen=True)
class PatchResult:
    """The base with the patch applied, and the operations that could not be."""

    recipe: Recipe
    stale: tuple[StaleOperation, ...]


def apply(
    base: Recipe,
    operations: Sequence[Operation],
    *,
    tags: Mapping[str, Tag],
    variant_bases: Mapping[str, str],
    derive: Callable[[IngredientLine], IngredientLine] | None = None,
    switched: Callable[[IngredientLine], IngredientLine] | None = None,
) -> PatchResult:
    """Apply `operations` to `base` in order; the base is not modified.

    `tags` maps every stored tag id to its tag (to add one by id). `variant_bases` maps every stored
    variant id to its base recipe's id (a line can only switch to a variant of its own sub-recipe).
    `derive`, if given, works out the derived values (grams, ingredient name) of each line an
    operation adds or replaces, the moment it does, so later operations on it (a rescale's overflow
    check) see them as on a stored line. `switched`, if given, works out the sub-recipe's yields of a line a
    `switch_sub_variant` points at another variant, as that variant resolves them (patch v2, #287). A stale operation
    is skipped and reported; lines and steps are renumbered 0, 1, 2, … in order.
    """
    patching = _Patching(
        list(base.lines),
        list(base.steps),
        list(base.tags),
        {},
        tags,
        variant_bases,
        derive or (lambda line: line),
        switched or (lambda line: line),
    )
    stale: list[StaleOperation] = []
    for index, operation in enumerate(operations):
        problem = patching.apply(operation)
        if problem is not None:
            stale.append(StaleOperation(index, operation, *problem))
    recipe = replace(
        base,
        lines=tuple(replace(line, position=position) for position, line in enumerate(patching.lines)),
        steps=tuple(replace(step, position=position) for position, step in enumerate(patching.steps)),
        tags=tuple(patching.tags),
        **patching.meta,
    )
    return PatchResult(recipe, tuple(stale))


def meta_overrides(operations: Sequence[Operation]) -> dict[str, Any]:
    """The metadata the patch's set_meta operations override, folded in order exactly as ``apply`` folds them.

    A set_meta always applies (it targets nothing that can go missing), so this is what the resolved
    variant has wherever a field is a key here; a field not a key is the base's. Lets a check read one
    field (a measured weight) without resolving the whole recipe.
    """
    meta: dict[str, Any] = {}
    for operation in operations:
        if isinstance(operation, SetMeta):
            meta |= _set_fields(operation)
    return meta


def own_yields(operations: Sequence[Operation]) -> dict[str, Any]:
    """What the operations' set_metas set that the recipe's yield rules read, folded in order: the variant's own main
    and extra yields (v2) and its measured weight. Empty when its yields are all its base's."""
    return {name: value for name, value in meta_overrides(operations).items() if name in _YIELD_RULE_FIELDS}


def sets_own_yields(operations: Sequence[Operation]) -> bool:
    """Whether a set_meta of the operations gives the variant a main yield or extra yields of its own (v2)."""
    return any(isinstance(op, SetMeta) and op.model_fields_set & YIELD_FIELDS for op in operations)


def check_own_yields(
    base: Recipe, operations: Sequence[Operation], *, stored: bool = False, kept: Sequence[Operation] = ()
) -> None:
    """Refuse a patch whose own yields, on `base`, break the recipe's yield rules (`recipe.validate_yields`, #287):
    extra yields with no main yield, in batches, two in one measure, or one by weight beside a measured weight.

    Only a patch that sets yields of its own (`sets_own_yields`) is checked: one that sets only a measured weight (v1)
    keeps its base's yields, beside which its weight is taken first, as it always was (#407).

    The resolved yields are `base`'s but for what the set_metas set. InvalidFieldError at the set_meta that sets the
    field at fault (`operations.<i>.<field>`), or, when the base's is at fault, at the one setting what it clashes with.
    `stored` as for `validate_recipe`; as for a recipe, two yields in one measure that the stored version of the patch
    (`kept`) already resolved to are left alone.
    """
    if not sets_own_yields(operations):
        return
    try:
        validate_yields(
            replace(base, **own_yields(operations)), stored=stored, before=replace(base, **own_yields(kept))
        )
    except InvalidFieldError as error:
        raise InvalidFieldError(_at_set_meta(error.loc, operations), error.message) from None


def _at_set_meta(loc: tuple[str | int, ...], operations: Sequence[Operation]) -> tuple[str | int, ...]:
    """Where a yield rule's error at the resolved recipe's `loc` is in the patch: the last set_meta setting that field,
    else the last setting what it clashes with (the measured weight, then the main yield, then the extra yields)."""
    field = loc[0]
    for name in dict.fromkeys((field, 'measured_weight_g', *YIELD_GROUP, 'extra_yields')):
        for index in reversed(range(len(operations))):
            op = operations[index]
            if isinstance(op, SetMeta) and name in op.model_fields_set:
                return ('operations', index, *loc) if name == field else ('operations', index, name)
    return ('operations',)  # the base's own yields at fault, which no set_meta touches


@dataclass(frozen=True)
class BaseChange:
    """An own detail of a variant whose base's value moved on since the variant set its own (#287 Q4).

    `field` is the detail's `base_was` key (`OWN_DETAILS`); `base_then` and `base_now` are the base's value then and
    now, in `base_was`'s JSON shape: a text or null, a `main_yield` object, a list of extra yields.
    """

    field: OwnDetail
    base_then: Any
    base_now: Any


def own_details(operations: Sequence[Operation]) -> frozenset[str]:
    """The own details (`OWN_DETAILS`) the operations' set_metas set, an explicit null included."""
    return frozenset(detail for detail in OWN_DETAILS if _last_setter(operations, detail) is not None)


def record_base_was(
    operations: Sequence[Operation],
    base: Recipe,
    *,
    kept: Sequence[Operation] = (),
    keep_own: Collection[str] = (),
) -> tuple[Operation, ...]:
    """The operations with `base_was` written as a save writes it (#287 Q4); a `base_was` they came with is ignored.

    For each own detail the patch sets, on the last set_meta setting it (whose value counts):

    - one the stored patch (`kept`) already records keeps that record, whether its own value is sent back unchanged or
      changed: neither an unrelated save nor rewording one's own value means the cook saw the base's change, which has
      to be noticed (#287 Q4); only `keep_own` (the cook's "keep mine") refreshes it to the base's value now;
    - one with no record yet records the base's value now if it is new or its value changed; a detail stored with none
      (a patch saved before it was recorded) and sent back unchanged gets none, since a "was" is never invented;
    - a detail the patch no longer sets has none.
    """
    records: dict[int, dict[str, Any]] = {}
    for detail in OWN_DETAILS:
        at = _last_setter(operations, detail)
        if at is None:
            continue
        was = _base_value(base, detail)
        if detail not in keep_own and (before := _last_setter(kept, detail)) is not None:
            stored = cast(SetMeta, kept[before]).base_was
            if stored is not None and detail in stored.model_fields_set:
                was = stored.model_dump(mode='json')[detail]
            elif _own_value(kept[before], detail) == _own_value(operations[at], detail):
                continue
        records.setdefault(at, {})[detail] = was
    recorded: list[Operation] = []
    for index, op in enumerate(operations):
        if isinstance(op, SetMeta):
            stored_form = {key: value for key, value in dump_operations([op])[0].items() if key != 'base_was'}
            if index in records:
                stored_form['base_was'] = records[index]
            op = SetMeta.model_validate(stored_form)
        recorded.append(op)
    return tuple(recorded)


def base_changes(operations: Sequence[Operation], base: Recipe) -> tuple[BaseChange, ...]:
    """The own details whose base's value is no longer what the variant's `base_was` recorded, in `OWN_DETAILS` order.

    Only the last set_meta setting a detail counts, as its value does; a detail with no `base_was` never warns.
    """
    changes: list[BaseChange] = []
    for detail in OWN_DETAILS:
        at = _last_setter(operations, detail)
        if at is None:
            continue
        was = cast(SetMeta, operations[at]).base_was
        if was is None or detail not in was.model_fields_set:
            continue
        then, now = was.model_dump(mode='json')[detail], _base_value(base, detail)
        if then != now:
            changes.append(BaseChange(detail, then, now))
    return tuple(changes)


def own_value(operations: Sequence[Operation], detail: str) -> Any:
    """The variant's own value of the detail, from the last set_meta setting it, in `base_was`'s JSON shape (as
    `base_changes` gives the base's), so the warning can show it beside them; None when no set_meta sets it."""
    at = _last_setter(operations, detail)
    if at is None:
        return None
    stored = dump_operations([operations[at]])[0]
    if detail == 'main_yield':
        value: Any = {
            'quantity': stored.get('yield_quantity'),
            'unit': stored.get('yield_unit'),
            'label': stored.get('yield_label'),
        }
    else:
        value = stored.get(detail)
    return BaseWas.model_validate({detail: value}).model_dump(mode='json')[detail]


def _last_setter(operations: Sequence[Operation], detail: str) -> int | None:
    """The place of the last set_meta setting the own detail, or None."""
    first_field = _DETAIL_FIELDS[detail][0]  # a group is given whole, so its first field stands for it
    for index in reversed(range(len(operations))):
        op = operations[index]
        if isinstance(op, SetMeta) and first_field in op.model_fields_set:
            return index
    return None


def _own_value(op: Operation, detail: str) -> tuple[Any, ...]:
    """What a set_meta sets the own detail to, for comparing a sent-back one with the stored: by value, so an extra
    yield's note sent as null where the stored one left it out is the same."""
    return tuple(getattr(op, field) for field in _DETAIL_FIELDS[detail])


def _base_value(base: Recipe, detail: str) -> Any:
    """The base's value of the own detail, in `base_was`'s JSON shape (normalised through `BaseWas`)."""
    match detail:
        case 'main_yield':
            value: Any = {'quantity': base.yield_quantity, 'unit': base.yield_unit, 'label': base.yield_label}
        case 'extra_yields':
            value = [
                {'quantity': extra.quantity, 'unit': extra.unit, 'note': extra.note, 'tin': extra.tin}
                for extra in base.extra_yields
            ]
        case _:
            value = getattr(base, detail)
    return BaseWas.model_validate({detail: value}).model_dump(mode='json')[detail]


def count_changes(operations: Sequence[Operation], base_tag_ids: Collection[str]) -> int:
    """How many things these operations change, counted as the variant editor does (`countChanges` in rows.ts).

    Each line or step once however many operations target it, each tag the base does not have or no longer
    keeps, and each detail set, the servings as one. Pass only operations that apply. The two counts share a
    table of cases, `tests/fixtures/variant/change-counts.json`.
    """
    targets: set[str] = set()
    details: set[str] = set()
    tags = set(base_tag_ids)
    for operation in operations:
        match operation:
            case AddTag():
                tags.add(operation.tag_id)
            case RemoveTag():
                tags.discard(operation.tag_id)
            case SetMeta():
                details |= {_detail(name) for name in _set_fields(operation)}
            case AddLine():
                targets.add(operation.line.id)
            case AddStep():
                targets.add(operation.step.id)
            case ReplaceStep() | RemoveStep():
                targets.add(operation.step_id)
            case _:
                targets.add(operation.line_id)
    return len(targets) + len(tags ^ set(base_tag_ids)) + len(details)


def _detail(field: str) -> str:
    """The detail a set_meta field is part of: the servings pair is one, and so are the main and extra yields."""
    if field.startswith('servings_'):
        return 'servings'
    return 'yields' if field in YIELD_FIELDS else field


def _set_fields(op: 'SetMeta') -> dict[str, Any]:
    """The fields one set_meta sets, as a `Recipe` holds them: only those it was given, an explicit null kept."""
    fields = {name: getattr(op, name) for name in op.model_fields_set - {'op', 'base_was'}}
    if 'extra_yields' in fields:
        fields['extra_yields'] = tuple(ExtraYield(**extra.model_dump()) for extra in op.extra_yields)
    return fields


def _find(items: Sequence[IngredientLine] | Sequence[Step], item_id: str) -> int | None:
    return next((index for index, item in enumerate(items) if item.id == item_id), None)


def line_from_body(body: LineBody, line_id: str, *, sub_recipe_variant_id: str | None = None) -> IngredientLine:
    """The ingredient line a patch's line body describes, at position 0 (positions are set after applying)."""
    return IngredientLine(
        id=line_id, position=0, sub_recipe_variant_id=sub_recipe_variant_id, **body.model_dump(exclude={'id'})
    )


def prepare_line_body(
    body: LineBody, *, sub_recipe_yield_unit: str | None, loc: tuple[str | int, ...], stored: bool = False
) -> LineBody:
    """Check a line body against the per-line rules, and normalise it as a recipe line is on save.

    `stored`: the body comes from an export, or is the stored variant's own, and is read as it always was
    (`validate_recipe`). A quantity left out is read from the typed text; a
    sub-recipe multiple's unit is stored as 'x' (`sub_recipe_yield_unit` is the sub-recipe's, which
    decides whether "1 batch" is a multiple). Raises InvalidFieldError at `loc` + the field. Checks
    needing the database are the repository's.
    """
    quantity = (
        body.quantity
        if 'quantity' in body.model_fields_set
        else quantity_given_by_text(
            body.quantity_text,
            body.unit,
            sub_recipe=body.sub_recipe_id is not None,
            loc=loc,
            check_unit=not stored,
        )
    )
    line = replace(line_from_body(body, ''), quantity=quantity, sub_recipe_yield_unit=sub_recipe_yield_unit)
    line = normalise_multiple(line)
    validate_line(line, loc, stored=stored)
    changes: dict[str, Any] = {'quantity': line.quantity}  # stored explicitly, read back with no text parsing
    if line.unit != body.unit:
        changes['unit'] = line.unit
    return body.model_copy(update=changes)


_Problem = tuple[str, StaleReason] | None
"""Why an operation could not be applied: the id concerned and the reason; None when it applied."""


def _step(body: StepBody, step_id: str) -> Step:
    return Step(
        id=step_id,
        position=0,
        text=body.text,
        duration_s=body.duration_s,
        temperature=body.temperature,
        temperature_unit=body.temperature_unit,
        input_line_ids=tuple(body.input_line_ids),
        input_step_ids=tuple(body.input_step_ids),
        # An amount's value is in its own unit here; `_Patching._amounts_in_line_units` converts it.
        portions=tuple((id_, Portion(p.kind, p.value)) for id_, p in body.portions.items()),
    )


@dataclass
class _Patching:
    """The recipe's parts while a patch is applied to them. Each method returns why it could not apply, or None."""

    lines: list[IngredientLine]
    steps: list[Step]
    tags: list[Tag]
    meta: dict[str, Any]
    known_tags: Mapping[str, Tag]
    variant_bases: Mapping[str, str]
    derive: Callable[[IngredientLine], IngredientLine]
    switched: Callable[[IngredientLine], IngredientLine]

    def apply(self, op: Operation) -> _Problem:
        """Apply one operation, or leave everything as it was and say why not."""
        match op:
            case ReplaceLine():
                return self._replace_line(op)
            case AddLine():
                return self._add_line(op)
            case RemoveLine():
                return self._remove_line(op)
            case RescaleLine():
                return self._rescale_line(op)
            case SwitchSubVariant():
                return self._switch_sub_variant(op)
            case ReplaceStep():
                return self._replace_step(op)
            case AddStep():
                return self._add_step(op)
            case RemoveStep():
                return self._remove_step(op)
            case AddTag():
                return self._add_tag(op)
            case RemoveTag():
                self.tags = [tag for tag in self.tags if tag.id != op.tag_id]
                return None
            case SetMeta():
                self.meta |= _set_fields(op)
                return None
        raise TypeError(f'not a patch operation: {op!r}')  # pragma: no cover - the union is closed

    def _replace_line(self, op: ReplaceLine) -> _Problem:
        if (i := _find(self.lines, op.line_id)) is None:
            return op.line_id, StaleReason.MISSING
        old = self.lines[i]
        # A variant is one recipe's: kept while the line names the same sub-recipe, dropped otherwise.
        variant = old.sub_recipe_variant_id if op.line.sub_recipe_id == old.sub_recipe_id else None
        new = self.derive(line_from_body(op.line, op.line_id, sub_recipe_variant_id=variant))
        # The steps' amounts of the line follow it to its new unit, or the replacement is not applied.
        if (steps := move_amounts(self.steps, old, new)) is None:
            return op.line_id, StaleReason.AMOUNT_NOT_CONVERTIBLE
        if not amounts_in_range(steps, op.line_id):
            return op.line_id, StaleReason.OUT_OF_RANGE  # 1e306 g is no amount in mg
        self.lines[i], self.steps = new, steps
        return None

    def _add_line(self, op: AddLine) -> _Problem:
        if _find(self.lines, op.line.id) is not None:
            return op.line.id, StaleReason.ALREADY_PRESENT
        at = 0
        if op.after_line_id is not None:
            if (i := _find(self.lines, op.after_line_id)) is None:
                return op.after_line_id, StaleReason.MISSING
            at = i + 1
        self.lines.insert(at, self.derive(line_from_body(op.line, op.line.id)))
        return None

    def _remove_line(self, op: RemoveLine) -> _Problem:
        if (i := _find(self.lines, op.line_id)) is None:
            return op.line_id, StaleReason.MISSING
        del self.lines[i]
        self.steps = [step.without_input(op.line_id) for step in self.steps]
        return None

    def _rescale_line(self, op: RescaleLine) -> _Problem:
        if (i := _find(self.lines, op.line_id)) is None:
            return op.line_id, StaleReason.MISSING
        line = self.lines[i]
        if line.quantity is None:
            return None  # "to taste": nothing to scale
        quantity = line.quantity * op.factor
        normalised = None if line.normalised_quantity is None else line.normalised_quantity * op.factor
        if not math.isfinite(quantity) or (normalised is not None and not math.isfinite(normalised)):
            return op.line_id, StaleReason.OUT_OF_RANGE  # infinity is no amount; reported, never raised
        # An amount scales as its line does, and must stay an amount: not 0, not infinity.
        steps = rescale_amounts(self.steps, op.line_id, op.factor)
        if not amounts_in_range(steps, op.line_id):
            return op.line_id, StaleReason.OUT_OF_RANGE
        # The typed text is kept; scaled_by says how far the quantity has moved from it, so display
        # rescales a range's low end from the text, exactly as scaling does.
        self.lines[i] = replace(
            line, quantity=quantity, normalised_quantity=normalised, scaled_by=line.scaled_by * op.factor
        )
        self.steps = steps
        return None

    def _switch_sub_variant(self, op: SwitchSubVariant) -> _Problem:
        if (i := _find(self.lines, op.line_id)) is None:
            return op.line_id, StaleReason.MISSING
        if self.lines[i].sub_recipe_id is None:
            return op.line_id, StaleReason.NOT_A_SUB_RECIPE_LINE  # the base made it an ingredient line
        if op.variant_id is not None:
            if (base := self.variant_bases.get(op.variant_id)) is None:
                return op.variant_id, StaleReason.MISSING  # deleted
            if base != self.lines[i].sub_recipe_id:
                return op.variant_id, StaleReason.NOT_A_VARIANT_OF_THE_SUB_RECIPE
        self.lines[i] = self.switched(replace(self.lines[i], sub_recipe_variant_id=op.variant_id))
        return None

    def _input_problem(self, step: StepBody, at: int) -> _Problem:
        """The first input of a step placed at `at` that is not a line, or not a step before it."""
        line_ids = {line.id for line in self.lines}
        earlier = {s.id for s in self.steps[:at]}
        every_step = {s.id for s in self.steps}
        for id_ in step.input_line_ids:
            if id_ not in line_ids:
                return id_, StaleReason.MISSING
        for id_ in step.input_step_ids:
            if id_ not in earlier:
                return id_, StaleReason.INPUT_NOT_EARLIER if id_ in every_step else StaleReason.MISSING
        return None

    def _amounts_in_line_units(self, step: Step, body: StepBody) -> Step | tuple[str, StaleReason]:
        """The step with each amount it stores put in its line's unit, or why one cannot be."""
        lines = {line.id: line for line in self.lines}
        portions: list[tuple[str, Portion]] = []
        for input_id, portion in step.portions:
            if portion.kind == 'amount':
                value = amount_in_line_unit(portion.value, body.portions[input_id].unit, lines[input_id])
                if value is None:
                    return input_id, StaleReason.AMOUNT_NOT_CONVERTIBLE
                if not (math.isfinite(value) and value > 0):
                    return input_id, StaleReason.OUT_OF_RANGE  # 1e306 kg is no amount in grams
                portion = Portion('amount', value)
            portions.append((input_id, portion))
        return replace(step, portions=tuple(portions))

    def _replace_step(self, op: ReplaceStep) -> _Problem:
        if (i := _find(self.steps, op.step_id)) is None:
            return op.step_id, StaleReason.MISSING
        if (problem := self._input_problem(op.step, i)) is not None:
            return problem
        step = self._amounts_in_line_units(_step(op.step, op.step_id), op.step)
        if not isinstance(step, Step):
            return step
        self.steps[i] = step
        return None

    def _add_step(self, op: AddStep) -> _Problem:
        if _find(self.steps, op.step.id) is not None:
            return op.step.id, StaleReason.ALREADY_PRESENT
        at = 0
        if op.after_step_id is not None:
            if (i := _find(self.steps, op.after_step_id)) is None:
                return op.after_step_id, StaleReason.MISSING
            at = i + 1
        if (problem := self._input_problem(op.step, at)) is not None:
            return problem
        step = self._amounts_in_line_units(_step(op.step, op.step.id), op.step)
        if not isinstance(step, Step):
            return step
        self.steps.insert(at, step)
        return None

    def _remove_step(self, op: RemoveStep) -> _Problem:
        if (i := _find(self.steps, op.step_id)) is None:
            return op.step_id, StaleReason.MISSING
        del self.steps[i]
        self.steps = [step.without_input(op.step_id) for step in self.steps]
        return None

    def _add_tag(self, op: AddTag) -> _Problem:
        if any(tag.id == op.tag_id for tag in self.tags):
            return None
        if (tag := self.known_tags.get(op.tag_id)) is None:
            return op.tag_id, StaleReason.MISSING  # the tag was deleted
        self.tags.append(tag)
        return None
