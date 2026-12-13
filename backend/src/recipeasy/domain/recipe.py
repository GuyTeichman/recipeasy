"""Pure recipe types, as stored and as scaled, and the normalised quantity of a line.

Field names follow the database schema (#14). Ids are strings (UUIDs) and independent of position,
so patches and step inputs survive reordering.
"""

from dataclasses import dataclass, field, replace
from typing import Literal

from recipeasy.domain.catalogue import Ingredient, Tag
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.names import name_key
from recipeasy.domain.ranges import quantity_text_problem, typed_range_low_end
from recipeasy.domain.units import Quantity, UnitError, get_unit, normalise

__all__ = [
    'MULTIPLE_UNIT',
    'IngredientLine',
    'ItemSize',
    'Recipe',
    'Step',
    'asks_for_multiple',
    'is_multiple_unit',
    'normalise_line',
    'normalise_multiple',
    'validate_recipe',
]

MULTIPLE_UNIT = 'x'
"""The unit of a sub-recipe line asking for a multiple of the whole recipe ("2 x sponge"), as stored."""

# How cooks write a multiple; compared case-insensitively, whitespace trimmed. Saving stores any of
# them as MULTIPLE_UNIT, but scaling and display read them all, so an unsaved line works the same.
_MULTIPLE_SPELLINGS = frozenset({MULTIPLE_UNIT, '\u00d7', 'times', 'recipe', 'recipes', 'batch', 'batches'})

ItemSize = Literal['each', 's', 'm', 'l', 'xl']
"""Size of a counted item; the ingredient has a weight per size, and a missing one is unknown."""


@dataclass(frozen=True, kw_only=True)
class IngredientLine:
    """One line of a recipe: the quantity as entered, and the ingredient it measures."""

    id: str
    position: int
    # Exactly as typed ("1 1/2 cups", "2-3"); never rewritten. It describes `quantity` only while
    # `scaled_by` is 1, so a scaled line must be shown from `quantity`/`unit`, not from this.
    quantity_text: str | None = None
    # For a range ("2-3"), the high end: the most you'll need. None for unmeasured lines ("to taste").
    quantity: float | None = None
    # A name or alias from the unit table, or free text ("cans"). None is a bare count on an ingredient
    # line ("3 lemons"), and a multiple on a sub-recipe line ("½" ganache is half the recipe).
    unit: str | None = None
    item_size: ItemSize | None = None  # for counted items; None means the ingredient's default size
    # How many times `quantity` has been scaled since it was typed. Not stored: a saved line is
    # always 1. Lets display (#20) tell typed text from a scaled amount and rescale a range's low end.
    scaled_by: float = 1.0
    ingredient_id: str | None = None
    ingredient_name: str | None = None
    sub_recipe_id: str | None = None  # a line names an ingredient or a sub-recipe, never both
    # The sub-recipe's yield, read with the line (like `ingredient_name`) so the line's factor can be
    # worked out with `scaling.sub_recipe_factor`. Not stored on the line; None for an ingredient line.
    # Not compared either: a stored line and the same line as sent by a client must be equal.
    sub_recipe_yield_quantity: float | None = field(default=None, compare=False)
    sub_recipe_yield_unit: str | None = field(default=None, compare=False)
    # `quantity`/`unit` in grams or millilitres, computed on save by `normalise_line`; both None
    # when that conversion is impossible (unknown unit, missing weight per item).
    normalised_quantity: float | None = None
    normalised_unit: Literal['g', 'ml'] | None = None
    optional: bool = False
    prep_note: str | None = None
    group_label: str | None = None


@dataclass(frozen=True, kw_only=True)
class Step:
    """One method step; its inputs are ingredient lines and/or earlier steps, by id."""

    id: str
    position: int
    text: str
    duration_s: int | None = None
    temperature: float | None = None
    temperature_unit: Literal['C', 'F'] | None = None
    input_line_ids: tuple[str, ...] = ()
    input_step_ids: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Recipe:
    """A single recipe: yield, ingredient lines, steps, manual tags and metadata."""

    id: str
    title: str
    description: str | None = None
    yield_quantity: float | None = None
    yield_unit: str | None = None
    yield_label: str | None = None
    lines: tuple[IngredientLine, ...] = ()
    steps: tuple[Step, ...] = ()
    # The tin or pan the recipe is written for, as free text ("23 cm round"). Its size does not
    # scale with the batch, so scaling flags it rather than changing it.
    tin_size: str | None = None
    work_time_s: int | None = None
    total_time_s: int | None = None
    complexity: int | None = None  # 1-10
    photo: str | None = None  # path relative to RECIPEASY_DATA_DIR; set by photo upload (#18)
    source: str | None = None
    notes: str | None = None
    tags: tuple[Tag, ...] = ()  # manual tags only; diet tags are derived, never stored
    created_at: str | None = None  # ISO 8601 UTC, set by the database
    updated_at: str | None = None

    def __post_init__(self) -> None:
        # Same rule as the schema: a yield quantity means nothing without its unit, and vice versa.
        # InvalidFieldError is a ValueError that also names the field, so an API can point at it.
        if (self.yield_quantity is None) != (self.yield_unit is None):
            missing = 'yield_unit' if self.yield_unit is None else 'yield_quantity'
            raise InvalidFieldError((missing,), 'yield_quantity and yield_unit must be given together or not at all')

    def input_lines(self, step: Step) -> tuple[IngredientLine, ...]:
        """The step's input lines as this recipe has them (scaled, if it was scaled); KeyError if one is missing."""
        lines = {line.id: line for line in self.lines}
        return tuple(lines[line_id] for line_id in step.input_line_ids)


def is_multiple_unit(unit: str | None) -> bool:
    """Whether `unit` spells a sub-recipe multiple: 'x', '×', 'times', 'recipe(s)' or 'batch(es)'."""
    return unit is not None and unit.strip().casefold() in _MULTIPLE_SPELLINGS


def _bare(unit: str | None) -> bool:
    return unit is None or not unit.strip()


def asks_for_multiple(line: IngredientLine) -> bool:
    """Whether the line takes a multiple of its sub-recipe: a multiple's spelling, or a bare number."""
    return line.sub_recipe_id is not None and (_bare(line.unit) or is_multiple_unit(line.unit))


def normalise_multiple(line: IngredientLine) -> IngredientLine:
    """The line with a sub-recipe multiple's unit stored as MULTIPLE_UNIT; its typed text is kept.

    A bare number on a sub-recipe line is a multiple too: "½" ganache is half the recipe. A line with
    no quantity ("as needed") has no number for a bare unit to describe, so it keeps its unit.
    """
    if line.sub_recipe_id is None:
        return line
    if is_multiple_unit(line.unit) or (_bare(line.unit) and line.quantity is not None):
        return replace(line, unit=MULTIPLE_UNIT)
    return line


def normalise_line(line: IngredientLine, ingredient: Ingredient | None) -> Quantity | None:
    """The line's quantity in grams or millilitres, or None when it can't be converted without guessing.

    `ingredient` is the line's ingredient (None for a sub-recipe line); counted items are weighed with
    its weight per item for the line's item size.
    """
    if line.quantity is None:
        return None  # "to taste"
    if asks_for_multiple(line):
        return None  # a number of batches has no grams of its own
    try:
        # A bare number counts items ("3 lemons"), as in scaling.
        unit = get_unit(line.unit) if line.unit is not None and line.unit.strip() else get_unit('piece')
        weight = ingredient.weight_per_item(line.item_size) if ingredient is not None else None
        return normalise(Quantity(line.quantity, unit), weight_per_item=weight)
    except UnitError:
        # Unknown unit ('cans', the sub-recipe multiple 'x') or no weight per item: store nothing.
        return None


def _blank(text: str | None) -> bool:
    # The name key drops all Unicode whitespace and invisible characters, so '\u200b' is blank too.
    return text is not None and not name_key(text)


def validate_recipe(recipe: Recipe) -> None:
    """Raise InvalidFieldError, naming the field, for the first rule the recipe breaks before it can be stored.

    Order is list order: a step's input steps must come before it in `recipe.steps`. Checks needing
    the database (do the ingredients exist, do the ids belong to this recipe) are the repository's.
    """
    if _blank(recipe.title):
        raise InvalidFieldError(('title',), 'title must not be blank')
    for name in ('yield_unit', 'yield_label', 'tin_size'):
        if _blank(getattr(recipe, name)):
            raise InvalidFieldError((name,), f'{name} must not be blank; leave it out instead')
    if recipe.yield_quantity is not None and recipe.yield_label is not None:
        raise InvalidFieldError(('yield_label',), 'a yield is a quantity and unit or a label, not both')
    if recipe.work_time_s is not None and recipe.total_time_s is not None and recipe.total_time_s < recipe.work_time_s:
        raise InvalidFieldError(('total_time_s',), 'total time must not be shorter than work time')
    _validate_lines(recipe.lines)
    _validate_steps(recipe.steps, {line.id for line in recipe.lines})
    seen: set[str] = set()
    for index, tag in enumerate(recipe.tags):
        key = name_key(tag.name)
        if not key:
            raise InvalidFieldError(('tags', index, 'name'), 'tag name must not be blank')
        if key in seen:
            raise InvalidFieldError(('tags', index, 'name'), f'tag {tag.name!r} is listed twice')
        seen.add(key)


def _validate_lines(lines: tuple[IngredientLine, ...]) -> None:
    seen: set[str] = set()
    for index, line in enumerate(lines):
        if line.id in seen:
            raise InvalidFieldError(('lines', index, 'id'), f'line {line.id} is listed twice')
        seen.add(line.id)
        if (line.ingredient_id is None) == (line.sub_recipe_id is None):
            raise InvalidFieldError(
                ('lines', index, 'ingredient_id'), 'a line names exactly one of ingredient_id and sub_recipe_id'
            )
        if line.item_size is not None and line.ingredient_id is None:
            raise InvalidFieldError(('lines', index, 'item_size'), 'only an ingredient line has an item size')
        # A factor is one number: the high end of "200-300 g" would pass for an exact 300 g. Text that
        # merely looks like a range ("200 to about 300") is refused too, rather than guessed at.
        if (
            line.sub_recipe_id is not None
            and typed_range_low_end(line.quantity_text, line.quantity, line.unit) is not None
        ):
            raise InvalidFieldError(
                ('lines', index, 'quantity_text'), 'a sub-recipe line takes a single amount or multiple, not a range'
            )
        # Display and scaling read a range's low end from the typed text: stale text would show wrong amounts.
        if (problem := quantity_text_problem(line.quantity_text, line.quantity, line.unit)) is not None:
            # A number typed with no quantity is a missing quantity, not wrong text.
            field = 'quantity' if line.quantity is None else 'quantity_text'
            raise InvalidFieldError(('lines', index, field), problem)


def _validate_steps(steps: tuple[Step, ...], line_ids: set[str]) -> None:
    earlier: set[str] = set()
    for index, step in enumerate(steps):
        if step.id in earlier:
            raise InvalidFieldError(('steps', index, 'id'), f'step {step.id} is listed twice')
        if _blank(step.text):
            raise InvalidFieldError(('steps', index, 'text'), 'step text must not be blank')
        if (step.temperature is None) != (step.temperature_unit is None):
            raise InvalidFieldError(
                ('steps', index, 'temperature_unit'), 'temperature and temperature_unit go together'
            )
        _validate_inputs(('steps', index, 'input_line_ids'), step.input_line_ids, line_ids, 'a line of this recipe')
        _validate_inputs(('steps', index, 'input_step_ids'), step.input_step_ids, earlier, 'an earlier step')
        earlier.add(step.id)


def _validate_inputs(loc: tuple[str | int, ...], ids: tuple[str, ...], allowed: set[str], what: str) -> None:
    seen: set[str] = set()
    for index, input_id in enumerate(ids):
        if input_id not in allowed:
            raise InvalidFieldError((*loc, index), f'step input {input_id} is not {what}')
        if input_id in seen:
            raise InvalidFieldError((*loc, index), f'step input {input_id} is listed twice')
        seen.add(input_id)
