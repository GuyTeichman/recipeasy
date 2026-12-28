"""The bodies a client sends to create or replace a recipe, and how they become a domain recipe."""

import uuid
from dataclasses import replace
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from recipeasy.api.recipe_fields import (
    ALIASES,
    EXPECTED_REVISION,
    EXTRA_YIELDS,
    MEASURED_WEIGHT,
    REGION,
    REGION_INFERRED,
    SERVINGS_HIGH,
    SERVINGS_LOW,
    SUB_RECIPE_VARIANT_DESCRIPTION,
    UUID4,
    Alias,
    Amount,
    Complexity,
    ExtraYieldText,
    Id,
    Index,
    QuantityText,
    Revision,
    Seconds,
    Servings,
    Temperature,
    Title,
)
from recipeasy.api.tags import TagIn
from recipeasy.domain.catalogue import ItemSize, Region, Tag
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.portions import read_portion
from recipeasy.domain.recipe import (
    MAX_ALIASES,
    MAX_EXTRA_YIELDS,
    ExtraYield,
    IngredientLine,
    Portion,
    Recipe,
    Step,
    quantity_given_by_text,
)
from recipeasy.domain.regions import infer_region


class ExtraYieldIn(BaseModel):
    """One extra yield: the same batch in other terms."""

    model_config = ConfigDict(extra='forbid')

    quantity: Amount
    unit: ExtraYieldText = Field(
        description="A unit name or alias, or free text ('cupcakes'), as the main yield's; not a multiple ('batches')"
    )
    note: ExtraYieldText | None = Field(default=None, description="What it is for: 'to frost'")
    tin: ExtraYieldText | None = Field(default=None, description="The tin it is made in: 'muffin tin'")

    def to_domain(self) -> ExtraYield:
        """The domain extra yield."""
        return ExtraYield(quantity=self.quantity, unit=self.unit, note=self.note, tin=self.tin)


QUANTITY_DESCRIPTION = (
    "For a range, the high end; null for 'to taste', or 'as needed' on a sub-recipe line. Leave it out to have it "
    "read from `quantity_text` (a number, a range's high end, an amount in two units as their sum ('1 lb 2 oz' in lb "
    'is 1.125), or a lone bracketed amount in `unit`; null when the text has none; refused when the text names another '
    "unit than `unit`, as '1/2 cup' on a line in g)"
)


class LineIn(BaseModel):
    """An ingredient line of a new recipe: exactly one of `ingredient_id` and `sub_recipe_id`."""

    model_config = ConfigDict(extra='forbid')

    group_label: str | None = None
    quantity_text: QuantityText | None = Field(
        default=None,
        description='As typed ("2-3", "a pinch"). A number or range in it must agree with `quantity` '
        '(a range ends at it), or a bracketed amount in `unit` must ("1 stick (113 g)" saved as 113 g)',
    )
    quantity: Amount | None = Field(default=None, description=QUANTITY_DESCRIPTION)
    unit: str | None = Field(
        default=None,
        description='A unit name or alias, or free text; null is a bare count. On a sub-recipe line a multiple: '
        "'x', '×', 'times', 'recipe(s)', 'batch(es)' or null, all stored as 'x'",
    )
    item_size: ItemSize | None = Field(
        default=None, description="Ingredient lines only; null means the ingredient's default size"
    )
    ingredient_id: Id | None = None
    sub_recipe_id: Id | None = None
    sub_recipe_variant_id: Id | None = Field(default=None, description=SUB_RECIPE_VARIANT_DESCRIPTION)
    optional: bool = False
    prep_note: str | None = None


class LineReplace(LineIn):
    """An ingredient line in a full replacement (PUT): every field is required except `id` and `quantity`."""

    id: Id | None = Field(default=None, description="The line's stored id to keep it; leave out for a new line")
    # A field that drops its parent's default is required here. Pydantic's fields are keyword-only, so that is sound;
    # pyright applies the dataclass rule for positional fields to it (reportGeneralTypeIssues), hence the ignores.
    group_label: str | None  # pyright: ignore[reportGeneralTypeIssues]
    quantity_text: QuantityText | None  # pyright: ignore[reportGeneralTypeIssues]
    # Optional even in a PUT: left out, it is read from `quantity_text`, so a client sends the text alone.
    quantity: Amount | None = Field(default=None, description=QUANTITY_DESCRIPTION)
    unit: str | None  # pyright: ignore[reportGeneralTypeIssues]
    item_size: ItemSize | None  # pyright: ignore[reportGeneralTypeIssues]
    ingredient_id: Id | None  # pyright: ignore[reportGeneralTypeIssues]
    sub_recipe_id: Id | None  # pyright: ignore[reportGeneralTypeIssues]
    # Required like the rest: left out, a PUT would silently switch the line back to the sub-recipe itself.
    sub_recipe_variant_id: Id | None = Field(description=SUB_RECIPE_VARIANT_DESCRIPTION)
    optional: bool  # pyright: ignore[reportGeneralTypeIssues]
    prep_note: str | None  # pyright: ignore[reportGeneralTypeIssues]


class PortionIn(BaseModel):
    """How much of one of the step's inputs it uses, as typed `text`: the one way in, so it is always read
    against its line and converted to the line's unit.

    The input is a line (`line`) or an earlier step (`step`), by its index in this body, and must be among
    the step's `input_lines` or `input_steps`. An input with no portion uses the whole, or whatever is left.
    """

    model_config = ConfigDict(extra='forbid')

    line: Index | None = Field(default=None, description='Index into `lines` of this body; one of `line` and `step`')
    step: Index | None = Field(default=None, description='Index of an earlier step in `steps`')
    text: QuantityText = Field(
        description='As typed: a number alone is a fraction ("½", "1/3", at most 1); with a unit, an amount ("½ cup"), '
        "converted to the line's unit (a step's output takes a fraction only)",
    )

    @model_validator(mode='after')
    def _one_input_one_portion(self) -> 'PortionIn':
        if (self.line is None) == (self.step is None):
            raise ValueError('a portion names exactly one of line and step')
        return self


class StepIn(BaseModel):
    """A method step of a new recipe. Inputs are indexes into this same body's `lines` and `steps`."""

    model_config = ConfigDict(extra='forbid')

    text: str
    duration_s: Seconds | None = None
    temperature: Temperature | None = None
    temperature_unit: Literal['C', 'F'] | None = None
    input_lines: list[Index] = Field(default_factory=list[Index], description='Indexes into `lines` of this body')
    input_steps: list[Index] = Field(default_factory=list[Index], description='Indexes of earlier steps in `steps`')
    portions: list[PortionIn] = Field(
        default_factory=list[PortionIn],
        description='How much of an input it uses, for inputs that take less than the whole',
    )


class StepReplace(StepIn):
    """A method step in a full replacement (PUT): every field is required except `id`."""

    id: Id | None = Field(default=None, description="The step's stored id to keep it; leave out for a new step")
    # A field that drops its parent's default is required here. Pydantic's fields are keyword-only, so that is sound;
    # pyright applies the dataclass rule for positional fields to it (reportGeneralTypeIssues), hence the ignores.
    duration_s: Seconds | None  # pyright: ignore[reportGeneralTypeIssues]
    temperature: Temperature | None  # pyright: ignore[reportGeneralTypeIssues]
    temperature_unit: Literal['C', 'F'] | None  # pyright: ignore[reportGeneralTypeIssues]
    input_lines: list[Index] = Field(description='Indexes into `lines` of this body')
    input_steps: list[Index] = Field(description='Indexes of earlier steps in `steps`')
    portions: list[PortionIn] = Field(description='How much of an input it uses; [] for the whole of each')


class RecipeIn(BaseModel):
    """A new recipe. A yield is a quantity with a unit, or a label, or neither."""

    model_config = ConfigDict(extra='forbid')

    title: Title
    description: str | None = None
    yield_quantity: Amount | None = None
    yield_unit: str | None = Field(default=None, description='Free text: g, kg, cookies, slices…')
    yield_label: str | None = None
    extra_yields: list[ExtraYieldIn] = Field(
        default_factory=list[ExtraYieldIn], max_length=MAX_EXTRA_YIELDS, description=EXTRA_YIELDS
    )
    aliases: list[Alias] = Field(default_factory=list, max_length=MAX_ALIASES, description=ALIASES)
    work_time_s: Seconds | None = None
    total_time_s: Seconds | None = Field(default=None, description='At least `work_time_s`')
    complexity: Complexity | None = None
    tin_size: str | None = Field(default=None, description='Free text, e.g. "23 cm round"')
    servings_low: Servings | None = Field(default=None, description=SERVINGS_LOW)
    servings_high: Servings | None = Field(default=None, description=SERVINGS_HIGH)
    measured_weight_g: Amount | None = Field(default=None, description=MEASURED_WEIGHT)
    source: str | None = None
    notes: str | None = None
    region: Region | None = Field(default=None, description=REGION)
    region_inferred: bool = Field(default=False, description=REGION_INFERRED)
    lines: list[LineIn] = Field(default_factory=list[LineIn])
    steps: list[StepIn] = Field(default_factory=list[StepIn])
    tags: list[TagIn] = Field(default_factory=list[TagIn])

    def to_domain(self, recipe_id: str) -> tuple[Recipe, set[str]]:
        """Build the domain recipe, minting ids for new lines and steps; also return the minted ids."""
        minted: set[str] = set()

        def keep_or_mint(item: LineIn | StepIn) -> str:
            given = getattr(item, 'id', None)  # only a PUT body carries ids
            if given is not None:
                return given
            minted.add(new := str(uuid.uuid4()))
            return new

        line_ids = [keep_or_mint(line) for line in self.lines]
        step_ids = [keep_or_mint(step) for step in self.steps]
        lines = tuple(
            IngredientLine(
                id=line_id,
                position=position,
                group_label=line.group_label,
                quantity_text=line.quantity_text,
                quantity=_line_quantity(position, line),
                unit=line.unit,
                item_size=line.item_size,
                ingredient_id=line.ingredient_id,
                sub_recipe_id=line.sub_recipe_id,
                sub_recipe_variant_id=line.sub_recipe_variant_id,
                optional=line.optional,
                prep_note=line.prep_note,
            )
            for position, (line_id, line) in enumerate(zip(line_ids, self.lines, strict=True))
        )
        steps = tuple(
            Step(
                id=step_id,
                position=position,
                text=step.text,
                duration_s=step.duration_s,
                temperature=step.temperature,
                temperature_unit=step.temperature_unit,
                input_line_ids=_inputs(position, 'input_lines', step.input_lines, line_ids, len(line_ids)),
                input_step_ids=_inputs(position, 'input_steps', step.input_steps, step_ids, position),
                portions=_portions(position, step, lines, step_ids),
            )
            for position, (step_id, step) in enumerate(zip(step_ids, self.steps, strict=True))
        )
        # Recipe() itself refuses a yield quantity without a unit, naming the missing field.
        recipe = Recipe(
            id=recipe_id,
            title=self.title,
            description=self.description,
            yield_quantity=self.yield_quantity,
            yield_unit=self.yield_unit,
            yield_label=self.yield_label,
            extra_yields=tuple(extra.to_domain() for extra in self.extra_yields),
            aliases=tuple(self.aliases),
            work_time_s=self.work_time_s,
            total_time_s=self.total_time_s,
            complexity=self.complexity,
            tin_size=self.tin_size,
            servings_low=self.servings_low,
            servings_high=self.servings_high,
            measured_weight_g=self.measured_weight_g,
            source=self.source,
            notes=self.notes,
            region=self.region,
            region_inferred=self.region_inferred,
            lines=lines,
            steps=steps,
            tags=tuple(Tag(str(uuid.uuid4()), tag.name, tag.kind) for tag in self.tags),
        )
        if recipe.region is None and recipe.region_inferred:
            # Typed in the app, its lines name catalogue ingredients: their names say nothing of where it is from.
            recipe = replace(recipe, region=infer_region(recipe.lines, recipe.steps, ()).region)
        return recipe, minted


def _line_quantity(index: int, line: LineIn) -> float | None:
    """The line's quantity as sent, or, when it was left out, as its typed text gives it."""
    if 'quantity' in line.model_fields_set:
        return line.quantity  # checked against the text when the recipe is validated
    return quantity_given_by_text(
        line.quantity_text, line.unit, sub_recipe=line.sub_recipe_id is not None, loc=('lines', index)
    )


def _inputs(step: int, field: str, indexes: list[int], ids: list[str], limit: int) -> tuple[str, ...]:
    """Turn a step's input indexes into ids; each must be below `limit` (an earlier step) and listed once."""
    what = 'line' if field == 'input_lines' else 'earlier step'
    for k, index in enumerate(indexes):
        if index >= limit:
            raise InvalidFieldError(('steps', step, field, k), f'there is no {what} at index {index}')
        if index in indexes[:k]:
            raise InvalidFieldError(('steps', step, field, k), f'{what} {index} is listed twice')
    return tuple(ids[index] for index in indexes)


def _portions(
    position: int, step: StepIn, lines: tuple[IngredientLine, ...], step_ids: list[str]
) -> tuple[tuple[str, Portion], ...]:
    """The step's portions by input id, in the order sent; typed text is read against its line.

    Each must name one of the step's inputs; the domain checks the rest (one each, a fraction at most 1, ...).
    """
    portions: list[tuple[str, Portion]] = []
    for k, portion in enumerate(step.portions):
        loc = ('steps', position, 'portions', k)
        if portion.line is not None:
            if portion.line not in step.input_lines:
                raise InvalidFieldError((*loc, 'line'), f'line {portion.line} is not an input of this step')
            input_id, line = lines[portion.line].id, lines[portion.line]
        else:
            if portion.step not in step.input_steps:
                raise InvalidFieldError((*loc, 'step'), f'step {portion.step} is not an input of this step')
            input_id, line = step_ids[portion.step], None
        portions.append((input_id, read_portion(portion.text, line, loc)))
    return tuple(portions)


class RecipeCreate(RecipeIn):
    """A new recipe (POST), optionally under an id the client minted."""

    id: Annotated[str, Field(pattern=UUID4)] | None = Field(
        default=None,
        description='An id the client minted for it, a lowercase uuid4: a device saves a recipe away from the '
        'server under it, so retrying a create whose answer was lost is refused (409 `id_taken`), never stored '
        'twice. Omitted, the server mints one',
    )


class RecipeReplace(RecipeIn):
    """The full replacement for a stored recipe (PUT): every field is required.

    PUT replaces the whole recipe, so a field left out would silently erase what is stored. Requiring
    each field makes clearing one explicit: null or []. Lines and steps sent with their stored id keep
    it (edited and reordered freely); ones without an id are new; stored ones left out are deleted.
    """

    # A field that drops its parent's default is required here. Pydantic's fields are keyword-only, so that is sound;
    # pyright applies the dataclass rule for positional fields to it (reportGeneralTypeIssues), hence the ignores.
    description: str | None  # pyright: ignore[reportGeneralTypeIssues]
    yield_quantity: Amount | None  # pyright: ignore[reportGeneralTypeIssues]
    yield_unit: str | None  # pyright: ignore[reportGeneralTypeIssues]
    yield_label: str | None  # pyright: ignore[reportGeneralTypeIssues]
    # Optional even in a PUT: a client from before extra yields knows of none, and must not erase them.
    extra_yields: list[ExtraYieldIn] = Field(
        default_factory=list[ExtraYieldIn],
        max_length=MAX_EXTRA_YIELDS,
        description=f'{EXTRA_YIELDS}. Left out, the stored ones are kept; [] removes them',
    )
    # Optional even in a PUT, for the same reason: a client from before aliases (#268) must not erase them.
    aliases: list[Alias] = Field(
        default_factory=list,
        max_length=MAX_ALIASES,
        description=f'{ALIASES}. Left out, the stored ones are kept; [] removes them',
    )
    work_time_s: Seconds | None  # pyright: ignore[reportGeneralTypeIssues]
    total_time_s: Seconds | None  # pyright: ignore[reportGeneralTypeIssues]
    complexity: Complexity | None  # pyright: ignore[reportGeneralTypeIssues]
    tin_size: str | None  # pyright: ignore[reportGeneralTypeIssues]
    servings_low: Servings | None  # pyright: ignore[reportGeneralTypeIssues]
    servings_high: Servings | None  # pyright: ignore[reportGeneralTypeIssues]
    measured_weight_g: Amount | None  # pyright: ignore[reportGeneralTypeIssues]
    source: str | None  # pyright: ignore[reportGeneralTypeIssues]
    notes: str | None  # pyright: ignore[reportGeneralTypeIssues]
    region: Region | None = Field(description=REGION)
    region_inferred: bool = Field(description=REGION_INFERRED)
    # The two below also narrow RecipeIn's lists: an invariant override to pyright (reportIncompatibleVariableOverride),
    # sound for Pydantic, which validates each model class on its own.
    lines: list[LineReplace]  # pyright: ignore[reportGeneralTypeIssues, reportIncompatibleVariableOverride]
    steps: list[StepReplace]  # pyright: ignore[reportGeneralTypeIssues, reportIncompatibleVariableOverride]
    tags: list[TagIn]  # pyright: ignore[reportGeneralTypeIssues]
    expected_revision: Revision | None = Field(default=None, description=EXPECTED_REVISION)
