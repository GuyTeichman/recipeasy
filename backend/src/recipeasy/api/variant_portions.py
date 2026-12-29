"""A variant's operations as the API takes them: the stored patch format, plus step portions as typed text (#76).

The stored format (ADR-0003) keeps a step's portion as `{kind, value, unit}`, so no later change to the line
can make 120 g read as 120 ml. An editor holds what the cook typed ("½ cup"), and reading that is the
server's job, as for a recipe's own steps (`PortionIn`): so a step body sent here may give a portion as
`{text}` instead. It is read with `read_portion` against the line as the patch leaves it at that operation,
and stored as the body: an amount in that line's unit, which the patch then needs no conversion for. Only
the input changes; what is stored, and what a GET returns, is the format as ADR-0003 has it.
"""

import inspect
import math
from collections.abc import Callable
from typing import Annotated, Any, cast

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag, model_validator

from recipeasy.api.recipe_fields import QuantityText
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.patch import (
    AddLine,
    AddStep,
    AddTag,
    Id,
    Operation,
    PortionBody,
    RemoveLine,
    RemoveStep,
    RemoveTag,
    ReplaceLine,
    ReplaceStep,
    RescaleLine,
    SetMeta,
    StepBody,
    SwitchSubVariant,
    prepare_line_body,
)
from recipeasy.domain.portions import read_portion
from recipeasy.domain.recipe import IngredientLine, Portion, Recipe
from recipeasy.domain.resolution import Library, lines_after

__all__ = ['OperationIn', 'stored_operations']


class PortionTextIn(BaseModel):
    """A portion as typed: read against its line when the variant is saved, and stored as `{kind, value, unit}`."""

    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)

    text: QuantityText = Field(
        description='As typed: a number alone is a fraction ("½", "1/3", at most 1); with a unit, an amount ("½ cup"), '
        "read against the line as the operations before this one leave it (a step's output takes a fraction only)"
    )


def _portion_form(value: Any) -> str:
    """Which way a portion is sent: as typed text (it has a `text`), or as stored."""
    if isinstance(value, PortionTextIn) or (isinstance(value, dict) and 'text' in value):
        return 'as_text'
    return 'as_stored'


# Told apart by the `text` key rather than tried in turn, so a 422 is at one form, named plainly.
PortionSent = Annotated[
    Annotated[PortionBody, Tag('as_stored')] | Annotated[PortionTextIn, Tag('as_text')],
    Discriminator(_portion_form),
]


class StepBodyIn(StepBody):
    """A step body as sent: each portion stored as `{kind, value, unit}`, or typed as `{text}`."""

    # Pydantic validates each model class on its own, so a subclass may narrow a field it inherits; pyright reads the
    # mutable field as invariant (reportIncompatibleVariableOverride), hence the ignore.
    portions: dict[Id, PortionSent] = Field(  # pyright: ignore[reportIncompatibleVariableOverride]
        default_factory=dict[Id, PortionSent],
        description='By input id: how much of it the step uses, as stored or as typed text. An input not in it uses '
        'the whole',
    )

    @model_validator(mode='after')
    def _portions_of_inputs(self) -> 'StepBodyIn':
        # Replaces StepBody's check: the kind of a typed portion is known only once it is read.
        for input_id, portion in self.portions.items():
            if input_id not in self.input_line_ids and input_id not in self.input_step_ids:
                raise ValueError(f'a portion of {input_id}, which is not an input of this step')
            if isinstance(portion, PortionBody) and input_id in self.input_step_ids and portion.kind != 'fraction':
                raise ValueError("an earlier step's output has no amount; give a fraction")
        return self


class NewStepIn(StepBodyIn):
    """A step a patch adds, with the id the app minted for it."""

    id: Id


class ReplaceStepIn(ReplaceStep):
    """Replace a step's fields whole; it keeps its id and position."""

    step: StepBodyIn  # pyright: ignore[reportIncompatibleVariableOverride] - narrowed as StepBodyIn.portions is


class AddStepIn(AddStep):
    """Add a step after another one, or first when `after_step_id` is null."""

    step: NewStepIn  # pyright: ignore[reportIncompatibleVariableOverride] - narrowed as StepBodyIn.portions is


class SetMetaIn(SetMeta):
    """A set_meta as sent: `base_was` is the server's own record (#287 Q4), so one a client sends is dropped unread.

    Dropped before validation, so a stale or malformed copy (one sent back with a detail it records since taken out of
    the operation) is never refused; the save writes the record itself (`patch.record_base_was`).
    """

    # The request schema keeps SetMeta's own explanation (the servings pair, the yield group, the text caps), not this
    # class's docstring, with a sentence on base_was added.
    model_config = ConfigDict(
        json_schema_extra={
            'description': f'{inspect.cleandoc(SetMeta.__doc__ or "")}\n\nA `base_was` sent is dropped unread: the '
            'server writes it on save (#287).'
        }
    )

    @model_validator(mode='before')
    @classmethod
    def _drop_base_was(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        sent = cast(dict[str, Any], data)
        return {key: value for key, value in sent.items() if key != 'base_was'}


OperationIn = Annotated[
    ReplaceLine
    | AddLine
    | RemoveLine
    | RescaleLine
    | SwitchSubVariant
    | ReplaceStepIn
    | AddStepIn
    | RemoveStep
    | AddTag
    | RemoveTag
    | SetMetaIn,
    Field(discriminator='op'),
]
"""One operation as sent: the stored format, but a step body's portions may be typed text, and a set_meta's
`base_was` is dropped."""

_STORED_STEP_OPS = {'replace_step': ReplaceStep, 'add_step': AddStep}


def stored_operations(
    operations: list[OperationIn], context: Callable[[], tuple[Recipe, Library]]
) -> tuple[Operation, ...]:
    """The operations as stored: each typed portion read against its line as the operations before it leave it.

    `context` gives the base and the lookups, asked for only when a portion is typed. InvalidFieldError at
    `operations.<i>.step.portions.<input id>.text` for text that gives no portion.
    """
    stored: list[Operation] = []
    for index, op in enumerate(operations):
        if isinstance(op, ReplaceStepIn | AddStepIn):
            if any(isinstance(p, PortionTextIn) for p in op.step.portions.values()):
                base, library = context()
                op = _read_portions(op, ('operations', index, 'step', 'portions'), base, stored, library)
            else:
                op = _STORED_STEP_OPS[op.op].model_validate(op.model_dump(exclude_unset=True))
        elif isinstance(op, SetMetaIn):
            op = SetMeta.model_validate(op.model_dump(mode='json', exclude_unset=True))
        stored.append(op)
    return tuple(stored)


def _read_portions(
    op: ReplaceStepIn | AddStepIn,
    loc: tuple[str | int, ...],
    base: Recipe,
    before: list[Operation],
    library: Library,
) -> Operation:
    body = op.step
    lines = lines_after(base, _quantities_read(before, library), library)
    data = op.model_dump(exclude_unset=True)
    for input_id, portion in body.portions.items():
        if not isinstance(portion, PortionTextIn):
            continue
        at = (*loc, input_id)
        line = None
        if input_id not in body.input_step_ids:
            line = lines.get(input_id)
            if line is None:
                raise InvalidFieldError((*at, 'text'), f'there is no line {input_id} here to take a portion of')
        read = read_portion(portion.text, line, at)
        if not (math.isfinite(read.value) and read.value > 0):
            raise InvalidFieldError((*at, 'text'), 'a portion must be a number above zero')
        data['step']['portions'][input_id] = _body(read, line).model_dump(exclude_unset=True)
    return _STORED_STEP_OPS[op.op].model_validate(data)


def _quantities_read(operations: list[Operation], library: Library) -> list[Operation]:
    """The operations with each line body's quantity read from its text, as saving stores it (`prepare_line_body`).

    A body sent without a quantity gets one only when the repository prepares it, after this; the lines a
    portion is read against must have it already. A body naming no stored sub-recipe is left for the
    repository to refuse.
    """
    read: list[Operation] = []
    for index, op in enumerate(operations):
        if isinstance(op, AddLine | ReplaceLine):
            sub_recipe = None
            if op.line.sub_recipe_id is not None:
                sub_recipe = library.recipe(op.line.sub_recipe_id)
                if sub_recipe is None:
                    read.append(op)
                    continue
            yield_unit = sub_recipe.yield_unit if sub_recipe is not None else None
            # A number sent is only carried here: the repository, which knows the stored patch, checks it on save.
            body = prepare_line_body(
                op.line,
                sub_recipe_yield_unit=yield_unit,
                loc=('operations', index, 'line'),
                stored='quantity' in op.line.model_fields_set,
            )
            op = op.model_copy(update={'line': body})
        read.append(op)
    return read


def _body(portion: Portion, line: IngredientLine | None) -> PortionBody:
    """A portion read against `line`, as the patch stores it: an amount names the line's unit (None: a bare count)."""
    if portion.kind == 'fraction':
        return PortionBody(kind='fraction', value=portion.value)
    assert line is not None  # read_portion gives an amount of a line only
    return PortionBody(kind='amount', value=portion.value, unit=line.unit)
