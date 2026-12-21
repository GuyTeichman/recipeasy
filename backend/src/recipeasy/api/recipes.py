"""REST endpoints for recipes, with their ingredient lines, steps, manual tags, photo and step photos."""

import math
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from recipeasy import db, imports, photos
from recipeasy.api.auth import Owner, Reader
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.errors import CONFLICT, ID_TAKEN, NOT_FOUND, TOO_LARGE, UNSUPPORTED, ErrorMessage
from recipeasy.domain.catalogue import ItemSize, RegionKey, Tag
from recipeasy.domain.display import whole_servings
from recipeasy.domain.errors import InvalidFieldError, NotFoundError
from recipeasy.domain.names import name_key
from recipeasy.domain.portions import portion_text, read_portion
from recipeasy.domain.ranges import text_unit_problem
from recipeasy.domain.recipe import (
    MAX_ALIAS_LENGTH,
    MAX_ALIASES,
    MAX_EXTRA_YIELD_TEXT,
    MAX_EXTRA_YIELDS,
    ExtraYield,
    IngredientLine,
    Portion,
    Recipe,
    Step,
    StepPhoto,
    quantity_given_by_text,
)
from recipeasy.domain.regions import infer_region
from recipeasy.domain.scaling import (
    FlagReason,
    FlagTarget,
    ScaledTree,
    ScalingError,
    ScalingFlag,
    overuse_flags,
    sub_recipe_factor,
)
from recipeasy.domain.tag_hierarchy import MAX_LEVELS, MAX_PARENTS
from recipeasy.repositories import recipes as repo
from recipeasy.repositories import resolution as resolution_repo
from recipeasy.repositories import tags as tags_repo

router = APIRouter(prefix='/api', tags=['recipes'])


def _not_blank(value: str) -> str:
    # The name key drops all Unicode whitespace and invisible characters, so this also refuses
    # text made only of tabs, no-break spaces or zero-width spaces.
    if not name_key(value):
        raise ValueError('must not be blank')
    return value


Name = Annotated[str, AfterValidator(_not_blank)]
Id = Annotated[str, Field(description='A lowercase uuid')]
TagKind = Literal['type', 'cuisine', 'occasion', 'other']
Index = Annotated[int, Field(ge=0)]
Amount = Annotated[float, Field(gt=0, allow_inf_nan=False)]
# Bounded so a huge number is a 422, not an overflow (SQLite INTEGER is 64-bit) and a 500.
MAX_DURATION_S = 366 * 24 * 60 * 60
Seconds = Annotated[int, Field(ge=0, le=MAX_DURATION_S)]
Complexity = Annotated[int, Field(ge=1, le=10)]
# Far past any kitchen, and the same bound a variant's set_meta has; keeps an INTEGER column from overflowing.
MAX_SERVINGS = 10_000
Servings = Annotated[int, Field(ge=1, le=MAX_SERVINGS)]
REGION = (
    "Where the recipe's text comes from, which says what its item sizes mean (a US large egg is 50 g, an EU one "
    "60 g): 'us', or 'eu' (EU and UK). Null when unknown: counted items whose weight depends on it then have no grams"
)
REGION_INFERRED = (
    'True when the app inferred `region` from the recipe; false when the cook set it. Sent true with a null '
    "`region`, it asks the app to infer it on save from the lines' units and the steps' oven temperatures "
    '(cups, °F: US; grams, millilitres, °C: EU/UK); it stays null, still marked inferred, when they '
    'disagree or say nothing. A region sent with it is stored as sent'
)
# A recipe's revision (#106): 1 when created, one more with each write to its own data. Bounded like any INTEGER.
REVISION_DESCRIPTION = (
    "Which state of the recipe this is: 1 when created, one more with each write to the recipe's own data (a save, "
    'its region, its photo, a step photo added, changed or removed). Not changed by edits elsewhere, such as an '
    'ingredient or a sub-recipe. Send it back as `expected_revision` to save only if nothing changed meanwhile'
)
EXPECTED_REVISION = (
    'Write only if the recipe is still at this revision; otherwise 409 `revision_changed`, with the recipe as it is '
    'now, and nothing is written. Omitted, the write is unconditional'
)
Revision = Annotated[int, Field(ge=1, le=2**53)]  # as an export bounds it
ExpectedRevision = Annotated[Revision | None, Query(description=EXPECTED_REVISION)]
# A lowercase uuid4, as `uuid.uuid4()` writes one: version 4, and the RFC 4122 variant.
UUID4 = r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'
SERVINGS_LOW = 'How many it serves; alone it is one number ("Serves 8"), with `servings_high` a range'
SERVINGS_HIGH = 'The high end of a range ("Serves 8-10"); needs `servings_low`, and is at least it'
MEASURED_WEIGHT = (
    "What the whole recipe weighs, in grams. A weight of this recipe asked for by another recipe's line is taken "
    'against it when the yield is not a weight ("400 g" of a sponge yielding "2 layers")'
)
Temperature = Annotated[float, Field(allow_inf_nan=False)]
# Typed quantity text is read with regular expressions; a bound keeps any slow input small, and leaves
# room for "1 1/2 cups (about 350 g), sifted".
MAX_QUANTITY_TEXT = 200
QuantityText = Annotated[str, Field(max_length=MAX_QUANTITY_TEXT)]


EXTRA_YIELDS = (
    'The same batch as the main yield, stated in other terms, in order: "6 cups", "30 cupcakes" (to frost), "18 '
    'cupcakes" (muffin tin). At most 5, and only beside a main yield. A line of another recipe may ask for an amount '
    'in any of them: one the main yield cannot be converted to is taken against the first extra yield that can'
)
ExtraYieldText = Annotated[str, Field(max_length=MAX_EXTRA_YIELD_TEXT)]


ALIASES = (
    'Other names the recipe is known by, in order: "Depression cake", "Wacky cake". At most 10, each at most 200 '
    'characters. Searched like the title, and offered on import like it. Compared with case, spacing, punctuation '
    "and accents folded, no two recipes share one, and none is another recipe's title: a collision is a 422 on the "
    "alias (or, on a title that is another recipe's alias, on the title)"
)
# Stored without the spaces around it, which the cap does not count (the form trims them too).
Alias = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_ALIAS_LENGTH)]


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


class ExtraYieldOut(BaseModel):
    """A stored extra yield."""

    quantity: float
    unit: str
    note: str | None
    tin: str | None

    @classmethod
    def from_domain(cls, extra: ExtraYield) -> 'ExtraYieldOut':
        """Describe a domain extra yield."""
        return cls(quantity=extra.quantity, unit=extra.unit, note=extra.note, tin=extra.tin)


class TagIn(BaseModel):
    """A manual tag, found by name (compared by name key) or created if new."""

    model_config = ConfigDict(extra='forbid')

    name: Name
    kind: TagKind


class TagOut(TagIn):
    """A stored manual tag."""

    id: Id


QUANTITY_DESCRIPTION = (
    "For a range, the high end; null for 'to taste', or 'as needed' on a sub-recipe line. Leave it out to have it "
    "read from `quantity_text` (a number, a range's high end, or a lone bracketed amount in `unit`; null when the "
    "text has none; refused when the text names another unit than `unit`, as '1/2 cup' on a line in g)"
)


SUB_RECIPE_VARIANT_DESCRIPTION = (
    "Sub-recipe lines only: one of the sub-recipe's variants to use ('2x pound cake (chocolate)'); null for the "
    'sub-recipe itself'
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
    group_label: str | None
    quantity_text: QuantityText | None
    # Optional even in a PUT: left out, it is read from `quantity_text`, so a client sends the text alone.
    quantity: Amount | None = Field(default=None, description=QUANTITY_DESCRIPTION)
    unit: str | None
    item_size: ItemSize | None
    ingredient_id: Id | None
    sub_recipe_id: Id | None
    # Required like the rest: left out, a PUT would silently switch the line back to the sub-recipe itself.
    sub_recipe_variant_id: Id | None = Field(description=SUB_RECIPE_VARIANT_DESCRIPTION)
    optional: bool
    prep_note: str | None


class LineOut(BaseModel):
    """A stored ingredient line; `normalised_quantity` is computed on save, null when it can't be converted."""

    id: Id
    group_label: str | None
    quantity_text: str | None
    quantity: float | None = Field(
        description='As stored; once scaled (`scaled_by` not 1), rounded to 10 significant digits'
    )
    unit: str | None
    item_size: ItemSize | None
    ingredient_id: Id | None
    ingredient_name: str | None
    sub_recipe_id: Id | None
    sub_recipe_variant_id: Id | None = Field(description=SUB_RECIPE_VARIANT_DESCRIPTION)
    optional: bool
    prep_note: str | None
    normalised_quantity: float | None = Field(
        description='In grams or millilitres, rounded to 10 significant digits; null when unknown'
    )
    normalised_unit: Literal['g', 'ml'] | None
    scaled_by: float = Field(
        description='How many times `quantity` (and `normalised_quantity`) has been scaled since it was typed: '
        '1 for a stored line. Once it is not 1, `quantity_text` is out of date; show `quantity` and `unit`. '
        'Rounded to 10 significant digits'
    )
    sub_recipe_factor: float | None = Field(
        description="How many times the line takes its sub-recipe: a multiple ('x') as is, an amount divided by "
        "the sub-recipe's current yield, rounded to 10 significant digits. Null for an ingredient line, for a "
        "sub-recipe line with no quantity ('as needed'), and for one whose amount the yield can no longer be "
        'converted to (saved before that was checked)'
    )


def _significant(value: float | None) -> float | None:
    """`value` to 10 significant digits, so float noise (0.37499999999999994) reads as meant (0.375).

    For responses only: the domain computes with full floats, and only what a client is shown is rounded.
    """
    return None if value is None else float(f'{value:.10g}')


def _factor(line: IngredientLine) -> float | None:
    """The sub-recipe line's factor against its sub-recipe's current yield; None for an ingredient line."""
    if line.sub_recipe_id is None or line.quantity is None:
        return None
    try:
        factor = sub_recipe_factor(
            line.quantity,
            line.unit,
            yield_quantity=line.sub_recipe_yield_quantity,
            yield_unit=line.sub_recipe_yield_unit,
            measured_weight_g=line.sub_recipe_measured_weight_g,
            extra_yields=line.sub_recipe_extra_yields,
        )
    except ScalingError:
        # Saving and yield changes refuse this now; only a line stranded before those checks gets here.
        return None
    # Saving refuses an out-of-range factor too; JSON has no infinity to send for one stored before.
    return _significant(factor) if math.isfinite(factor) else None


PortionKind = Literal['fraction', 'amount']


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


class PortionOut(BaseModel):
    """How much of an input a step uses, as stored, and as text the step editor shows (and reads back)."""

    kind: PortionKind
    value: float = Field(description="A fraction (at most 1), or an amount in the line's own unit")
    text: str = Field(description="'½', '120 g', '2 pieces' (of a bare count)")


def portions_out(step: Step, lines: dict[str, IngredientLine]) -> dict[str, PortionOut]:
    """A step's portions by input id, as a response gives them."""
    return {
        input_id: PortionOut(kind=portion.kind, value=portion.value, text=portion_text(portion, lines.get(input_id)))
        for input_id, portion in step.portions
    }


PORTIONS_DESCRIPTION = (
    "By input id (a line's or an earlier step's): how much of it the step uses. An input not listed uses the whole"
)


class StepIn(BaseModel):
    """A method step of a new recipe. Inputs are indexes into this same body's `lines` and `steps`."""

    model_config = ConfigDict(extra='forbid')

    text: str
    duration_s: Seconds | None = None
    temperature: Temperature | None = None
    temperature_unit: Literal['C', 'F'] | None = None
    input_lines: list[Index] = Field(default_factory=list, description='Indexes into `lines` of this body')
    input_steps: list[Index] = Field(default_factory=list, description='Indexes of earlier steps in `steps`')
    portions: list[PortionIn] = Field(
        default_factory=list, description='How much of an input it uses, for inputs that take less than the whole'
    )


class StepReplace(StepIn):
    """A method step in a full replacement (PUT): every field is required except `id`."""

    id: Id | None = Field(default=None, description="The step's stored id to keep it; leave out for a new step")
    duration_s: Seconds | None
    temperature: Temperature | None
    temperature_unit: Literal['C', 'F'] | None
    input_lines: list[Index] = Field(description='Indexes into `lines` of this body')
    input_steps: list[Index] = Field(description='Indexes of earlier steps in `steps`')
    portions: list[PortionIn] = Field(description='How much of an input it uses; [] for the whole of each')


class StepPhotoOut(BaseModel):
    """A photo of a step: where to GET it, and its caption."""

    id: Id
    url: str = Field(
        description='Where to GET the image; the query names the stored file, so a cached copy stays valid'
    )
    caption: str | None

    @classmethod
    def from_domain(cls, recipe_id: str, step_id: str, photo: StepPhoto) -> 'StepPhotoOut':
        """Describe a stored step photo, giving its URL rather than its stored path."""
        url = f'/api/recipes/{recipe_id}/steps/{step_id}/photos/{photo.id}?v={photo_version(photo.path)}'
        return cls(id=photo.id, url=url, caption=photo.caption)


class StepOut(BaseModel):
    """A stored method step; its inputs are line and step ids."""

    id: Id
    text: str
    duration_s: int | None
    temperature: float | None
    temperature_unit: Literal['C', 'F'] | None
    input_line_ids: list[Id]
    input_step_ids: list[Id]
    portions: dict[str, PortionOut] = Field(description=PORTIONS_DESCRIPTION)
    photos: list[StepPhotoOut] = Field(description='In display order; at most 6')


class RecipeIn(BaseModel):
    """A new recipe. A yield is a quantity with a unit, or a label, or neither."""

    model_config = ConfigDict(extra='forbid')

    title: Name
    description: str | None = None
    yield_quantity: Amount | None = None
    yield_unit: str | None = Field(default=None, description='Free text: g, kg, cookies, slices…')
    yield_label: str | None = None
    extra_yields: list[ExtraYieldIn] = Field(
        default_factory=list, max_length=MAX_EXTRA_YIELDS, description=EXTRA_YIELDS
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
    region: RegionKey | None = Field(default=None, description=REGION)
    region_inferred: bool = Field(default=False, description=REGION_INFERRED)
    lines: list[LineIn] = Field(default_factory=list)
    steps: list[StepIn] = Field(default_factory=list)
    tags: list[TagIn] = Field(default_factory=list)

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
                item_size=line.item_size.value if line.item_size is not None else None,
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
    portions = []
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

    description: str | None
    yield_quantity: Amount | None
    yield_unit: str | None
    yield_label: str | None
    # Optional even in a PUT: a client from before extra yields knows of none, and must not erase them.
    extra_yields: list[ExtraYieldIn] = Field(
        default_factory=list,
        max_length=MAX_EXTRA_YIELDS,
        description=f'{EXTRA_YIELDS}. Left out, the stored ones are kept; [] removes them',
    )
    # Optional even in a PUT, for the same reason: a client from before aliases (#268) must not erase them.
    aliases: list[Alias] = Field(
        default_factory=list,
        max_length=MAX_ALIASES,
        description=f'{ALIASES}. Left out, the stored ones are kept; [] removes them',
    )
    work_time_s: Seconds | None
    total_time_s: Seconds | None
    complexity: Complexity | None
    tin_size: str | None
    servings_low: Servings | None
    servings_high: Servings | None
    measured_weight_g: Amount | None
    source: str | None
    notes: str | None
    region: RegionKey | None = Field(description=REGION)
    region_inferred: bool = Field(description=REGION_INFERRED)
    lines: list[LineReplace]
    steps: list[StepReplace]
    tags: list[TagIn]
    expected_revision: Revision | None = Field(default=None, description=EXPECTED_REVISION)


class RecipeSummaryOut(BaseModel):
    """A stored recipe without its lines and steps, for lists."""

    id: Id
    title: str
    description: str | None
    yield_quantity: float | None
    yield_unit: str | None
    yield_label: str | None
    extra_yields: list[ExtraYieldOut] = Field(description=EXTRA_YIELDS)
    aliases: list[str] = Field(description=ALIASES)
    work_time_s: int | None
    total_time_s: int | None
    complexity: int | None
    tin_size: str | None = Field(description='The tin the main yield is made in, as free text')
    servings_low: int | None = Field(description=SERVINGS_LOW)
    servings_high: int | None = Field(description=SERVINGS_HIGH)
    measured_weight_g: float | None = Field(description=MEASURED_WEIGHT)
    region: RegionKey | None = Field(description=REGION)
    region_inferred: bool = Field(description=REGION_INFERRED)
    photo_url: str | None = Field(
        description='Where to GET the photo, null when there is none; the query changes with each upload, '
        'so a cached copy is never shown for a new photo'
    )
    tags: list[TagOut]
    created_at: str
    updated_at: str

    @classmethod
    def from_domain(cls, recipe: Recipe) -> 'RecipeSummaryOut':
        """Describe a domain recipe, leaving out its lines and steps."""
        fields = {name: getattr(recipe, name) for name in RecipeSummaryOut.model_fields if name not in _COMPUTED}
        return cls(
            **fields,
            extra_yields=[ExtraYieldOut.from_domain(extra) for extra in recipe.extra_yields],
            aliases=list(recipe.aliases),
            photo_url=photo_url_of(recipe),
            tags=[TagOut(id=t.id, name=t.name, kind=t.kind) for t in recipe.tags],
        )


_COMPUTED = ('extra_yields', 'aliases', 'photo_url', 'tags')


def photo_url_of(recipe: Recipe) -> str | None:
    """Where to GET the recipe's photo, versioned by its stored name; None without one."""
    return recipe_photo_url(recipe.id, recipe.photo)


def recipe_photo_url(recipe_id: str, stored: str | None) -> str | None:
    """Where to GET a recipe's photo stored as `stored`, versioned by that name; None without one."""
    if stored is None:
        return None
    return f'/api/recipes/{recipe_id}/photo?v={photo_version(stored)}'


def photo_version(stored: str) -> str:
    """The cache-busting version of a stored photo: its file name, random and new on every upload."""
    return stored.rsplit('/', 1)[-1].split('.', 1)[0]


def step_photos_out(recipe_id: str, step: Step) -> list[StepPhotoOut]:
    """A step's photos as a response gives them."""
    return [StepPhotoOut.from_domain(recipe_id, step.id, photo) for photo in step.photos]


class RecipeOut(RecipeSummaryOut):
    """A stored recipe with its lines, steps and tags."""

    source: str | None
    notes: str | None
    revision: int = Field(description=REVISION_DESCRIPTION)
    lines: list[LineOut]
    steps: list[StepOut]
    warnings: list['ScalingFlagOut'] = Field(
        description='What saving allowed but a cook should check: portion_overused, on a line or a step whose '
        'portions in the method add up to more than the whole'
    )

    @classmethod
    def from_domain(cls, recipe: Recipe) -> 'RecipeOut':
        """Describe a domain recipe; scaled amounts and grams are rounded to 10 significant digits.

        A stored quantity is sent as stored (scaled_by 1), so a client sending it back changes nothing.
        """
        summary = RecipeSummaryOut.from_domain(recipe)
        lines = {line.id: line for line in recipe.lines}
        return cls(
            **dict(summary),
            source=recipe.source,
            notes=recipe.notes,
            revision=recipe.revision,
            lines=[
                LineOut(
                    id=line.id,
                    group_label=line.group_label,
                    quantity_text=line.quantity_text,
                    quantity=line.quantity if line.scaled_by == 1 else _significant(line.quantity),
                    unit=line.unit,
                    item_size=line.item_size,
                    ingredient_id=line.ingredient_id,
                    ingredient_name=line.ingredient_name,
                    sub_recipe_id=line.sub_recipe_id,
                    sub_recipe_variant_id=line.sub_recipe_variant_id,
                    optional=line.optional,
                    prep_note=line.prep_note,
                    normalised_quantity=_significant(line.normalised_quantity),  # derived, recomputed on save
                    normalised_unit=line.normalised_unit,
                    scaled_by=_significant(line.scaled_by),
                    sub_recipe_factor=_factor(line),
                )
                for line in recipe.lines
            ],
            steps=[
                StepOut(
                    id=step.id,
                    text=step.text,
                    duration_s=step.duration_s,
                    temperature=step.temperature,
                    temperature_unit=step.temperature_unit,
                    input_line_ids=list(step.input_line_ids),
                    input_step_ids=list(step.input_step_ids),
                    portions=portions_out(step, lines),
                    photos=step_photos_out(recipe.id, step),
                )
                for step in recipe.steps
            ],
            warnings=[flag_out(flag) for flag in overuse_flags(recipe)],
        )


class RevisionChangedOut(BaseModel):
    """A 409 for a write that expected a revision the recipe no longer has: the recipe as it is now."""

    detail: str
    code: Literal['revision_changed']
    current: RecipeOut = Field(description='The recipe as stored now, with its revision; nothing was written')


# A route that takes `expected_revision`: its 409 is that, or (the full PUT) one of the usual conflicts.
REVISION_CONFLICT = {
    409: {
        'model': RevisionChangedOut | ErrorMessage,
        'description': '`revision_changed` (the recipe was saved since `expected_revision`), or another conflict',
    }
}


class QuantityReadingOut(BaseModel):
    """What a line with this typed text and no `quantity` would store, or why it can't be saved."""

    quantity: float | None = Field(description="The number, or a range's high end; null for text with none")
    problem: str | None = Field(
        description='Why the text would be refused (422 on quantity_text); null if it would not'
    )
    text_unit: str | None = Field(
        default=None,
        description="When the text is refused for naming another unit than the line's ('200 g' with no unit): that "
        "unit, by its canonical name, for a form to offer as the line's; null otherwise",
    )


@router.get('/quantity-text', dependencies=[Reader])
def read_quantity_text(
    text: Annotated[str, Query(max_length=MAX_QUANTITY_TEXT, description='Quantity text as typed')],
    sub_recipe: Annotated[bool, Query(description='For a sub-recipe line, which must be one number')] = False,
    unit: Annotated[
        str | None, Query(max_length=MAX_QUANTITY_TEXT, description="The line's unit, as a line sends it")
    ] = None,
) -> QuantityReadingOut:
    """Read typed quantity text as saving a line without `quantity` would, so a form can say what it will store."""
    try:
        quantity = quantity_given_by_text(text, unit, sub_recipe=sub_recipe, loc=())
    except InvalidFieldError as error:
        mismatch = text_unit_problem(text, unit)
        named = mismatch.unit.name if mismatch is not None and mismatch.message == error.message else None
        return QuantityReadingOut(quantity=None, problem=error.message, text_unit=named)
    return QuantityReadingOut(quantity=quantity, problem=None)


class ScalingFlagOut(BaseModel):
    """One scaled value a cook should review; `target_id` is the id of the line, step or recipe it is on."""

    target: FlagTarget = Field(
        description="What it is on: a line, a step, the recipe, or one of the recipe's extra yields ('extra_yield', "
        'its recipe in `target_id` and its place in `index`)'
    )
    target_id: Id
    index: int | None = Field(default=None, description="On an extra yield, its place in the recipe's extra_yields")
    reason: FlagReason = Field(
        description='fractional_count, leavening, unreadable_range: scaled, but check it (fractional_count on the '
        'recipe or an extra yield: that yield in a counted or free-text unit is not whole, e.g. 2.5 layers; on a '
        'line: a count, '
        "or an amount in a free-text unit such as '2 cans', that is not whole). tin_size, step_needs_review: "
        'unchanged, but may not fit the new batch. '
        'unknown_sub_recipe_factor: on a sub-recipe line whose factor cannot be worked out, or with no quantity '
        "('as needed') in a scaled recipe; that sub-recipe is shown unscaled. portion_overused: the portions the "
        'method takes of a line or a step add up to more than the whole (at any factor)'
    )


def flag_out(flag: ScalingFlag) -> ScalingFlagOut:
    """A domain flag as a response gives it."""
    return ScalingFlagOut(target=flag.target, target_id=flag.target_id, reason=flag.reason, index=flag.index)


RecipeOut.model_rebuild()  # its warnings are flags, defined after it


class ScaledRecipeOut(BaseModel):
    """A recipe scaled by a factor, with each of its sub-recipes scaled in turn."""

    line_id: Id | None = Field(description='The sub-recipe line this recipe is scaled for; null at the top')
    factor: float | None = Field(
        description='How many times this recipe is made, counted from the top, rounded to 10 significant digits. '
        "Null when it cannot be worked out, or the line above has no quantity ('as needed'): the recipe is then "
        'shown as stored'
    )
    recipe: RecipeOut = Field(
        description='Its lines, yield and measured weight scaled by `factor`, rounded to 10 significant digits; its '
        'servings scaled and rounded down to whole servings, as the view shows them (ends equal once rounded '
        'collapse to `servings_low`, `servings_high` null; 0 when under one); steps and tin as stored'
    )
    flags: list[ScalingFlagOut] = Field(description="This recipe's own flags: lines, then yield and tin, then steps")
    sub_recipes: list['ScaledRecipeOut'] = Field(description='One per sub-recipe line, in line order')

    @classmethod
    def from_domain(cls, tree: ScaledTree) -> 'ScaledRecipeOut':
        """Describe a scaled recipe tree."""
        # Whole servings, rounded down as the view shows them: 12.5 is 12, 4-4.5 is 4 (0 when under one).
        low, high = whole_servings(tree.recipe.servings_low, tree.recipe.servings_high)
        recipe = replace(tree.recipe, servings_low=low, servings_high=high)
        return cls(
            line_id=tree.line_id,
            factor=_significant(tree.factor),
            # A scaled yield and weight are rounded like the scaled lines; this response is never sent back to store.
            recipe=RecipeOut.from_domain(recipe).model_copy(
                update={
                    'yield_quantity': _significant(recipe.yield_quantity),
                    'measured_weight_g': _significant(recipe.measured_weight_g),
                    'extra_yields': [
                        ExtraYieldOut.from_domain(replace(extra, quantity=_significant(extra.quantity)))
                        for extra in recipe.extra_yields
                    ],
                }
            ),
            flags=[flag_out(f) for f in tree.flags],
            sub_recipes=[cls.from_domain(node) for node in tree.sub_recipes],
        )


MIN_SCALE_FACTOR = 0.001
MAX_SCALE_FACTOR = 1000


class TagNodeOut(TagOut):
    """A stored manual tag with its place in the type tag hierarchy."""

    parents: list[Id] = Field(
        description='The type tags this one sits under, by the name key of their names; empty for a top tag, and '
        'always for a cuisine, occasion or other tag. A recipe under any of them is under this one too, for search'
    )


def tag_node_out(tag: Tag, parents: tuple[str, ...] = ()) -> TagNodeOut:
    """A tag as the tag endpoints give it."""
    return TagNodeOut(id=tag.id, name=tag.name, kind=tag.kind, parents=list(parents))


class TagUpdateIn(TagIn):
    """A tag's new name, kind and, optionally, parents."""

    parents: list[Id] | None = Field(
        default=None,
        description=f'The type tags it sits under, replacing the ones it has; left out (or null), they are kept. '
        f'Type tags only, at most {MAX_PARENTS}, no cycle, and at most {MAX_LEVELS} tags along any path from a top '
        'tag down; a 422 at `parents` (and the index) says which rule a value breaks',
    )


@router.get('/tags', dependencies=[Reader], tags=['tags'])
def list_tags(conn: Connection) -> list[TagNodeOut]:
    """List every stored manual tag, ordered by the name key of its name, with its parents.

    The whole type tag hierarchy in one call: each tag lists the tags it sits under.
    """
    with db.read_snapshot(conn):
        tags, links = repo.list_tags(conn), tags_repo.links(conn)
    return [tag_node_out(tag, links.get(tag.id, ())) for tag in tags]


@router.post('/tags', dependencies=[Owner], tags=['tags'])
def ensure_tag(conn: Connection, body: TagIn) -> TagOut:
    """Find a manual tag by name (compared by name key), storing it if new, so a variant's patch can add it by id.

    422 at `kind` if the name is stored with another kind.
    """
    tag = repo.ensure_tag(conn, body.name.strip(), body.kind)
    return TagOut(id=tag.id, name=tag.name, kind=tag.kind)


class TagMergeIn(BaseModel):
    """The tag a merge keeps."""

    model_config = ConfigDict(extra='forbid')

    into: Id = Field(description='The tag every use moves onto; not the merged tag itself')


class DroppedLinkOut(BaseModel):
    """A link a merge did not carry over onto the kept tag."""

    tag_id: Id = Field(description='The tag that would have been under `parent_id`')
    parent_id: Id
    reason: Literal['self', 'duplicate', 'cycle', 'kind'] = Field(
        description='self: the two merged tags were linked, so the kept tag would be under itself. duplicate: the '
        'link is there already. cycle: it would put a tag under itself. kind: the kept tag is not a type tag, and '
        'only type tags are linked'
    )


class TagMergedOut(TagNodeOut):
    """The kept tag after a merge, and the links of the merged tag it did not take over."""

    dropped_links: list[DroppedLinkOut]


class TagUsageOut(BaseModel):
    """How many recipes and variants use a manual tag, so a delete can say what it takes the tag off."""

    tag_id: Id
    recipes: int = Field(description='Recipes that carry it themselves')
    variants: int = Field(
        description='Variants whose patch adds or removes it (one this version cannot read is left out)'
    )


@router.get('/tags/usage', dependencies=[Reader], tags=['tags'])
def list_tag_usage(conn: Connection) -> list[TagUsageOut]:
    """How many recipes and variants use each stored manual tag, in the order `GET /api/tags` lists them."""
    return [TagUsageOut(tag_id=u.tag_id, recipes=u.recipes, variants=u.variants) for u in tags_repo.usage(conn)]


@router.put('/tags/{tag_id}', dependencies=[Owner], tags=['tags'], responses=NOT_FOUND | CONFLICT)
def update_tag(conn: Connection, tag_id: str, body: TagUpdateIn) -> TagNodeOut:
    """Rename a manual tag, change its kind or set its parents, keeping its id; 409 if another tag has the name.

    Every recipe and variant carrying it, and search, show the new name at once; its links stay unless `parents` is
    given. A 422 at `parents` for a hierarchy rule a parent breaks, and at `kind` for a tag that keeps links but is
    no longer a type tag.
    """
    tag = tags_repo.update_tag(conn, Tag(tag_id, body.name.strip(), body.kind), body.parents)
    return tag_node_out(tag, tags_repo.links(conn).get(tag.id, ()))


@router.post('/tags/{tag_id}/merge', dependencies=[Owner], tags=['tags'], responses=NOT_FOUND | CONFLICT)
def merge_tag(conn: Connection, tag_id: str, body: TagMergeIn) -> TagMergedOut:
    """Merge a manual tag into another: every recipe and variant using it uses `into` instead, and it is deleted.

    Its parents and children move onto `into`, but for the links listed in `dropped_links`. One transaction.
    Returns the kept tag. 422 at `into` if it is this tag or no tag; 409 if a variant this version cannot read may
    use the tag, or if the links would give a tag more than 3 parents or a path more than 4 levels.
    """
    tag, dropped = tags_repo.merge_tag(conn, tag_id, body.into)
    node = tag_node_out(tag, tags_repo.links(conn).get(tag.id, ()))
    return TagMergedOut(
        **node.model_dump(),
        dropped_links=[DroppedLinkOut(tag_id=d.tag_id, parent_id=d.parent_id, reason=d.reason) for d in dropped],
    )


@router.delete('/tags/{tag_id}', dependencies=[Owner], status_code=204, tags=['tags'], responses=NOT_FOUND | CONFLICT)
def delete_tag(conn: Connection, tag_id: str) -> Response:
    """Delete a manual tag, in use or not: it comes off every recipe, and out of every variant's patch.

    The tags under it move under its parents. 409 if a variant this version cannot read may use it, or if a tag
    under it would then have more than 3 parents. Ask first: `GET /api/tags/usage` says how many use it.
    """
    tags_repo.delete_tag(conn, tag_id)
    return Response(status_code=204)


@router.get('/recipes', dependencies=[Reader])
def list_recipes(conn: Connection) -> list[RecipeSummaryOut]:
    """List every recipe, ordered by title, without lines and steps."""
    return [RecipeSummaryOut.from_domain(r) for r in repo.list_recipes(conn)]


@router.post('/recipes', dependencies=[Owner], status_code=201, responses=ID_TAKEN)
def create_recipe(conn: Connection, body: RecipeCreate) -> RecipeOut:
    """Add a recipe; lines and steps get new ids, and each line's normalised quantity is computed.

    The recipe takes the `id` the client proposed, if any; 409 `id_taken` if a recipe already has it.
    """
    recipe, minted = body.to_domain(body.id or str(uuid.uuid4()))
    return RecipeOut.from_domain(repo.create_recipe(conn, recipe, minted_ids=minted))


@router.get('/recipes/{recipe_id}', dependencies=[Reader], responses=NOT_FOUND)
def get_recipe(conn: Connection, recipe_id: str) -> RecipeOut:
    """Read one recipe with its lines, steps and tags."""
    return RecipeOut.from_domain(repo.get_recipe(conn, recipe_id))


@router.get('/recipes/{recipe_id}/scaled', dependencies=[Reader], responses=NOT_FOUND | CONFLICT)
def get_scaled_recipe(
    conn: Connection,
    recipe_id: str,
    factor: Annotated[
        float,
        Query(
            ge=MIN_SCALE_FACTOR,
            le=MAX_SCALE_FACTOR,
            allow_inf_nan=False,
            description='Scale factor: 1.5 makes one and a half times',
        ),
    ],
) -> ScaledRecipeOut:
    """Read a recipe scaled by `factor`, each sub-recipe scaled by its share, with what needs a cook's review.

    Nothing is stored. 409 if sub-recipes are nested too deep or too many to follow, or if a scaled amount
    or factor is out of range.
    """
    try:
        tree = resolution_repo.scale_recipe(conn, recipe_id, factor)
    except ScalingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ScaledRecipeOut.from_domain(tree)


@router.put('/recipes/{recipe_id}', dependencies=[Owner], responses=NOT_FOUND | REVISION_CONFLICT)
def update_recipe(conn: Connection, data_dir: DataDir, recipe_id: str, body: RecipeReplace) -> RecipeOut:
    """Replace a recipe with the full body. A step kept by its id keeps its photos; a step left out loses them.

    409 if a sub-recipe would make it contain itself, or if another recipe takes an amount of it that
    its new yield cannot be converted to. With `expected_revision`, 409 `revision_changed` if the recipe was
    saved since: checked once the body has its schema's shape (types, fields), before any other check of it.
    """
    # A stale edit hears that first: fixing the body of an edit that would then conflict is wasted work.
    repo.check_revision(conn, recipe_id, body.expected_revision)
    recipe, minted = body.to_domain(recipe_id)
    saved = repo.update_recipe(
        conn,
        recipe,
        minted_ids=minted,
        expected_revision=body.expected_revision,
        keep_extra_yields='extra_yields' not in body.model_fields_set,
        keep_aliases='aliases' not in body.model_fields_set,
    )
    for stored in saved.removed_photos:  # the photos of steps left out, only now that the edit has committed
        photos.remove(data_dir, stored)
    return RecipeOut.from_domain(saved.recipe)


class RegionIn(BaseModel):
    """A recipe's region, set by the cook."""

    model_config = ConfigDict(extra='forbid')

    region: RegionKey = Field(description="'us', or 'eu' (EU and UK)")


@router.put('/recipes/{recipe_id}/region', dependencies=[Owner], responses=NOT_FOUND | REVISION_CONFLICT)
def set_recipe_region(
    conn: Connection, recipe_id: str, body: RegionIn, expected_revision: ExpectedRevision = None
) -> RecipeOut:
    """Set a recipe's region by hand (`region_inferred` false), and weigh its counted items in it again.

    Everything else is kept as stored. Confirming an inferred region is setting it to the same one.
    """
    # Read and written in one transaction: a save landing between the two would otherwise be overwritten.
    with db.transaction(conn):
        stored = repo.get_recipe(conn, recipe_id)
        recipe = replace(stored, region=body.region, region_inferred=False)
        saved = repo.update_recipe(conn, recipe, minted_ids=(), expected_revision=expected_revision)
    return RecipeOut.from_domain(saved.recipe)


@router.delete('/recipes/{recipe_id}', dependencies=[Owner], status_code=204, responses=NOT_FOUND | CONFLICT)
def delete_recipe(conn: Connection, data_dir: DataDir, recipe_id: str) -> Response:
    """Delete a recipe with its lines, steps, tag links and photos, and the import it was saved from, with its original.

    409 while it has variants, or another recipe or a variant's patch uses it as a sub-recipe.
    """
    for stored in repo.delete_recipe(conn, recipe_id):  # only now that the delete has committed
        if imports.is_stored_path(stored):
            imports.remove(data_dir, stored)
        else:
            photos.remove(data_dir, stored)
    return Response(status_code=204)


# ---- photos ----

# Room for the multipart boundaries and part headers around the file itself.
PHOTO_MULTIPART_OVERHEAD = 64 * 1024
_PHOTO_CONTENT = {
    media_type: {'schema': {'type': 'string', 'format': 'binary'}} for media_type in photos.MEDIA_TYPES.values()
}
_PHOTO_FILE_DESCRIPTION = 'A JPEG, PNG or WebP image: at most 10 MiB, and 120 megapixels (JPEG) or 40 (PNG, WebP)'
SERVED_PHOTO = {200: {'description': 'The photo', 'content': _PHOTO_CONTENT}}
PhotoFile = Annotated[UploadFile, File(description=_PHOTO_FILE_DESCRIPTION)]


def store_upload(data_dir: Path, file: UploadFile) -> str:
    """Check, re-encode and write an uploaded image; return its stored path (413/415 if refused)."""
    # Called from sync endpoints, so it runs in the threadpool: decoding never blocks the event loop.
    data = file.file.read(photos.MAX_PHOTO_BYTES + 1)
    return photos.save(data_dir, photos.prepare(data))


# A stored photo's name is random and never reused (a replaced photo is stored under a new one), so the bytes at
# a URL carrying the current name as `v` never change: the browser keeps them a year without asking again.
# `private`: with accounts (#47) a photo goes only to a signed-in reader, so no shared cache may keep it. Any
# other URL (no `v`, or an old one after a replace) answers with today's photo, so it is fetched again each time
# and can never pin the wrong photo. The app itself only ever asks for the versioned URLs.
# The trade-off: a photo already seen stays in that browser's own cache after sign-out or a delete, as it
# largely did before under heuristic caching (FileResponse sends Last-Modified). The server still refuses it
# to anyone signed out; only that browser profile, for someone who knows the URL, could show the cached copy.
_CACHE_FOR_GOOD = 'private, max-age=31536000, immutable'
_REVALIDATE = 'private, no-cache'
PhotoVersion = Annotated[
    str | None,
    Query(description='The version the photo URL carries; only the current one may be cached for good'),
]


def serve_photo(data_dir: Path, stored: str | None, missing: str, version: str | None) -> FileResponse:
    """The stored photo as a response; NotFoundError(`missing`) if there is none or its file is gone."""
    # locate() accepts only a path the app itself wrote, so no other file in the data dir is ever served.
    path = photos.locate(data_dir, stored) if stored is not None else None
    if path is None:
        raise NotFoundError(missing)
    current = version is not None and version == photo_version(stored)
    return FileResponse(
        path,
        media_type=photos.media_type(stored),
        headers={
            'X-Content-Type-Options': 'nosniff',
            'Content-Disposition': 'inline',
            'Cache-Control': _CACHE_FOR_GOOD if current else _REVALIDATE,
        },
    )


@router.put(
    '/recipes/{recipe_id}/photo',
    dependencies=[Owner],
    responses=NOT_FOUND | REVISION_CONFLICT | TOO_LARGE | UNSUPPORTED,
    # Refuses a larger body from its Content-Length, or while it streams in, before it is stored anywhere.
    max_body_size=photos.MAX_PHOTO_BYTES + PHOTO_MULTIPART_OVERHEAD,
)
def put_recipe_photo(
    conn: Connection, data_dir: DataDir, recipe_id: str, file: PhotoFile, expected_revision: ExpectedRevision = None
) -> RecipeOut:
    """Upload or replace a recipe's photo.

    The type is read from the content, not the file name. The image is stored upright, at most 2048 px on
    its long edge, in sRGB, with its metadata (EXIF including GPS, XMP, colour profile) stripped. 413 if too
    large, 415 if not a JPEG, PNG or WebP image.
    """
    repo.get_photo(conn, recipe_id)  # an unknown recipe is a cheap 404, before the image is examined
    repo.check_revision(conn, recipe_id, expected_revision)  # and a stale one a cheap 409
    stored = store_upload(data_dir, file)
    try:
        previous = repo.set_photo(conn, recipe_id, stored, expected_revision=expected_revision)
    except BaseException:
        photos.remove(data_dir, stored)  # the database never pointed at it: no orphan
        raise
    if previous is not None:
        photos.remove(data_dir, previous)  # only now that nothing refers to it
    return RecipeOut.from_domain(repo.get_recipe(conn, recipe_id))


@router.get(
    '/recipes/{recipe_id}/photo',
    dependencies=[Reader],
    response_class=FileResponse,
    responses=SERVED_PHOTO | NOT_FOUND,
)
def get_recipe_photo(conn: Connection, data_dir: DataDir, recipe_id: str, v: PhotoVersion = None) -> FileResponse:
    """Download a recipe's photo; 404 if the recipe has none. Cached for good only at its `photo_url`."""
    return serve_photo(data_dir, repo.get_photo(conn, recipe_id), f'recipe {recipe_id} has no photo', v)


@router.delete(
    '/recipes/{recipe_id}/photo', dependencies=[Owner], status_code=204, responses=NOT_FOUND | REVISION_CONFLICT
)
def delete_recipe_photo(
    conn: Connection, data_dir: DataDir, recipe_id: str, expected_revision: ExpectedRevision = None
) -> Response:
    """Remove a recipe's photo; 204 also when it had none, which writes nothing (the revision stays)."""
    previous = repo.set_photo(conn, recipe_id, None, expected_revision=expected_revision)
    if previous is not None:
        photos.remove(data_dir, previous)  # only now that the change has committed
    return Response(status_code=204)


# ---- step photos ----

MAX_CAPTION = 300
Caption = Annotated[str | None, Field(max_length=MAX_CAPTION, description='Blank or null means no caption')]


class StepPhotoPatch(BaseModel):
    """What to change about a step photo; a field left out is kept."""

    model_config = ConfigDict(extra='forbid')

    caption: Caption = None
    position: Annotated[int | None, Field(ge=0, description="Its new place among the step's photos, from 0")] = None


_STEP_PHOTO = '/recipes/{recipe_id}/steps/{step_id}/photos/{photo_id}'


@router.post(
    '/recipes/{recipe_id}/steps/{step_id}/photos',
    dependencies=[Owner],
    status_code=201,
    responses=NOT_FOUND | REVISION_CONFLICT | TOO_LARGE | UNSUPPORTED,
    max_body_size=photos.MAX_PHOTO_BYTES + PHOTO_MULTIPART_OVERHEAD,
)
def add_step_photo(
    conn: Connection,
    data_dir: DataDir,
    recipe_id: str,
    step_id: str,
    file: PhotoFile,
    caption: Annotated[str | None, Form(max_length=MAX_CAPTION, description='Optional; blank means none')] = None,
    expected_revision: ExpectedRevision = None,
) -> RecipeOut:
    """Add a photo after a step's others, as a recipe photo is stored (upright, at most 2048 px, metadata stripped).

    404 if the recipe has no such step, 409 if it already has 6 photos, 413 if too large, 415 if not a JPEG,
    PNG or WebP image.
    """
    repo.check_step_photo_room(conn, recipe_id, step_id)  # cheap 404/409, before the image is examined
    repo.check_revision(conn, recipe_id, expected_revision)
    stored = store_upload(data_dir, file)
    try:
        photo = StepPhoto(str(uuid.uuid4()), stored, caption)
        repo.add_step_photo(conn, recipe_id, step_id, photo, expected_revision=expected_revision)
    except BaseException:
        photos.remove(data_dir, stored)  # the database never pointed at it: no orphan
        raise
    return RecipeOut.from_domain(repo.get_recipe(conn, recipe_id))


@router.get(_STEP_PHOTO, dependencies=[Reader], response_class=FileResponse, responses=SERVED_PHOTO | NOT_FOUND)
def get_step_photo(
    conn: Connection, data_dir: DataDir, recipe_id: str, step_id: str, photo_id: str, v: PhotoVersion = None
) -> FileResponse:
    """Download a step photo; 404 unless it is one of that step of that recipe. Cached for good only at its `url`."""
    stored = repo.get_step_photo(conn, recipe_id, step_id, photo_id).path
    return serve_photo(data_dir, stored, f'step photo {photo_id} has no file', v)


@router.patch(_STEP_PHOTO, dependencies=[Owner], responses=NOT_FOUND | REVISION_CONFLICT)
def update_step_photo(
    conn: Connection,
    recipe_id: str,
    step_id: str,
    photo_id: str,
    body: StepPhotoPatch,
    expected_revision: ExpectedRevision = None,
) -> RecipeOut:
    """Change a step photo's caption and/or move it to `position`, shifting the step's other photos.

    422 on `position` if it is past the last photo.
    """
    changes: dict = {}
    if 'caption' in body.model_fields_set:
        changes['caption'] = body.caption
    if body.position is not None:
        changes['position'] = body.position
    repo.update_step_photo(conn, recipe_id, step_id, photo_id, expected_revision=expected_revision, **changes)
    return RecipeOut.from_domain(repo.get_recipe(conn, recipe_id))


@router.delete(_STEP_PHOTO, dependencies=[Owner], status_code=204, responses=NOT_FOUND | REVISION_CONFLICT)
def delete_step_photo(
    conn: Connection,
    data_dir: DataDir,
    recipe_id: str,
    step_id: str,
    photo_id: str,
    expected_revision: ExpectedRevision = None,
) -> Response:
    """Remove a step photo and its file; the step's later photos move up one place."""
    stored = repo.delete_step_photo(conn, recipe_id, step_id, photo_id, expected_revision=expected_revision)
    photos.remove(data_dir, stored)  # only now that the delete has committed
    return Response(status_code=204)
