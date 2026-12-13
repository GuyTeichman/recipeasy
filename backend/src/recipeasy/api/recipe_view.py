"""GET /api/recipes/{id}/view: a recipe as a cook should read it, scaled and in the chosen units.

Scaling, rounding and unit conversion all happen here, in the domain (`scale`, `scale_to_yield`,
`display_line`, `display_quantity`), so a client shows the strings it gets and never re-implements
the rules.
"""

import math
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field

from recipeasy.api.deps import Connection
from recipeasy.api.errors import NOT_FOUND
from recipeasy.api.recipes import Id, TagOut, photo_url_of
from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.display import DisplayNote, DisplayPreference, display_line, display_quantity
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.scaling import FlagReason, FlagTarget, ScaleResult, scale, scale_to_yield
from recipeasy.domain.units import Quantity, UnknownUnitError, get_unit
from recipeasy.repositories import catalogue as catalogue_repo
from recipeasy.repositories import recipes as repo

router = APIRouter(prefix='/api', tags=['recipes'])

# Far beyond any real kitchen batch; the bound keeps scaled amounts finite (1e308 x 10 is inf).
MAX_FACTOR = 1000.0
MIN_FACTOR = 1 / MAX_FACTOR


class LineView(BaseModel):
    """An ingredient line ready to show: its amount as text, what it measures, and its scaling flags."""

    id: Id
    group_label: str | None
    text: str | None = Field(description="The amount and unit to show ('1½ cups', '3–4½ tbsp'); null if unmeasured")
    quantity_text: str | None = Field(description="As typed; shown for an unmeasured line ('a pinch')")
    name: str | None = Field(description='The ingredient, or the sub-recipe title')
    ingredient_id: Id | None
    sub_recipe_id: Id | None
    item_size: Literal['each', 's', 'm', 'l', 'xl'] | None
    optional: bool
    prep_note: str | None
    note: DisplayNote | None = Field(description='Why the amount is not in the chosen units, or lost its range')
    flags: list[FlagReason]


class StepView(BaseModel):
    """A method step as written, with its scaling flags."""

    id: Id
    text: str
    duration_s: int | None
    temperature: float | None
    temperature_unit: Literal['C', 'F'] | None
    input_line_ids: list[Id]
    input_step_ids: list[Id]
    flags: list[FlagReason]


class RecipeView(BaseModel):
    """A recipe scaled by `factor`, its lines shown in `units`, every scaling flag beside what it is about."""

    id: Id
    title: str
    description: str | None
    factor: float
    units: DisplayPreference
    yield_quantity: float | None = Field(description='Scaled')
    yield_unit: str | None
    yield_label: str | None
    yield_text: str | None = Field(description="The yield to show ('36 biscuits', '1.2 kg', a label); null if none")
    work_time_s: int | None
    total_time_s: int | None
    complexity: int | None
    tin_size: str | None
    photo_url: str | None = Field(description='Where to GET the photo, as on the recipe; null when there is none')
    source: str | None
    notes: str | None
    tags: list[TagOut]
    flags: list[FlagReason] = Field(description="Flags on the recipe itself, such as 'tin_size'")
    lines: list[LineView]
    steps: list[StepView]


Factor = Annotated[float | None, Query(ge=MIN_FACTOR, le=MAX_FACTOR, allow_inf_nan=False)]
YieldAmount = Annotated[float | None, Query(gt=0, allow_inf_nan=False)]


@router.get('/recipes/{recipe_id}/view', responses=NOT_FOUND)
def view_recipe(
    conn: Connection,
    recipe_id: str,
    factor: Factor = None,
    yield_amount: YieldAmount = None,
    yield_unit: Annotated[str | None, Query(description="Default: the recipe's own yield unit")] = None,
    units: DisplayPreference = DisplayPreference.METRIC_WEIGHT,
) -> RecipeView:
    """Show a recipe scaled by `factor` or to a target yield (not both), its quantities in `units`."""
    recipe = repo.get_recipe(conn, recipe_id)
    ingredients = {
        ingredient_id: catalogue_repo.get_ingredient(conn, ingredient_id)
        for ingredient_id in {line.ingredient_id for line in recipe.lines if line.ingredient_id is not None}
    }
    result = _scale(recipe, factor, yield_amount, yield_unit, ingredients)
    scaled = result.recipe
    reasons: dict[tuple[FlagTarget, str], list[FlagReason]] = {}
    for flag in result.flags:
        reasons.setdefault((flag.target, flag.target_id), []).append(flag.reason)
    sub_titles = {
        sub_id: repo.get_recipe(conn, sub_id).title
        for sub_id in {line.sub_recipe_id for line in recipe.lines if line.sub_recipe_id is not None}
    }
    return RecipeView(
        id=scaled.id,
        title=scaled.title,
        description=scaled.description,
        factor=result.factor,
        units=units,
        yield_quantity=scaled.yield_quantity,
        yield_unit=scaled.yield_unit,
        yield_label=scaled.yield_label,
        yield_text=_yield_text(scaled),
        work_time_s=scaled.work_time_s,
        total_time_s=scaled.total_time_s,
        complexity=scaled.complexity,
        tin_size=scaled.tin_size,
        photo_url=photo_url_of(scaled),
        source=scaled.source,
        notes=scaled.notes,
        tags=[TagOut(id=t.id, name=t.name, kind=t.kind) for t in scaled.tags],
        flags=reasons.get((FlagTarget.RECIPE, scaled.id), []),
        lines=[
            _line_view(
                line,
                units,
                ingredients.get(line.ingredient_id or ''),
                sub_titles.get(line.sub_recipe_id or ''),
                reasons.get((FlagTarget.LINE, line.id), []),
            )
            for line in scaled.lines
        ],
        steps=[
            StepView(
                id=step.id,
                text=step.text,
                duration_s=step.duration_s,
                temperature=step.temperature,
                temperature_unit=step.temperature_unit,
                input_line_ids=list(step.input_line_ids),
                input_step_ids=list(step.input_step_ids),
                flags=reasons.get((FlagTarget.STEP, step.id), []),
            )
            for step in scaled.steps
        ],
    )


def _scale(
    recipe: Recipe,
    factor: float | None,
    yield_amount: float | None,
    yield_unit: str | None,
    ingredients: dict[str, Ingredient],
) -> ScaleResult:
    """Scale by the factor or to the target yield; a bad combination is a 422 naming the parameter."""
    if factor is not None and yield_amount is not None:
        raise _invalid('yield_amount', 'give a factor or a target yield, not both')
    if yield_unit is not None and yield_amount is None:
        raise _invalid('yield_unit', 'a yield unit needs a yield amount')
    leaveners = {ingredient.id for ingredient in ingredients.values() if ingredient.leavening}
    if yield_amount is None:
        return scale(recipe, factor or 1.0, leavening_ingredient_ids=leaveners)
    try:
        result = scale_to_yield(recipe, yield_amount, yield_unit, leavening_ingredient_ids=leaveners)
    # ScalingError: no yield or an incompatible unit. A plain ValueError: the factor underflowed to 0
    # (yield_amount=5e-324), which the factor bound below would refuse anyway.
    except ValueError as error:
        raise _invalid('yield_amount', str(error)) from error
    if not MIN_FACTOR <= result.factor <= MAX_FACTOR:
        raise _invalid('yield_amount', f'the target is more than {MAX_FACTOR:g} times off')
    return result


def _line_view(
    line: IngredientLine,
    units: DisplayPreference,
    ingredient: Ingredient | None,
    sub_title: str | None,
    flags: list[FlagReason],
) -> LineView:
    density = ingredient.density_g_per_ml if ingredient is not None else None
    weight = ingredient.weight_per_item(line.item_size) if ingredient is not None else None
    text, note = None, None
    try:
        shown = display_line(line, units, density=density, weight_per_item=weight)
        if shown is not None:
            text, note = shown.text, shown.note
    except UnknownUnitError:
        # A free-text unit ("sprigs") is never scaled, so the line still reads as typed.
        text = f'{line.quantity_text or _number(line.quantity)} {line.unit}'
    return LineView(
        id=line.id,
        group_label=line.group_label,
        text=text,
        quantity_text=line.quantity_text,
        name=line.ingredient_name if line.ingredient_id is not None else sub_title,
        ingredient_id=line.ingredient_id,
        sub_recipe_id=line.sub_recipe_id,
        item_size=line.item_size,
        optional=line.optional,
        prep_note=line.prep_note,
        note=note,
        flags=flags,
    )


def _yield_text(recipe: Recipe) -> str | None:
    """The yield to show: a known unit is rounded like any quantity, a free-text one to 0.01."""
    if recipe.yield_quantity is None or recipe.yield_unit is None:
        return recipe.yield_label
    try:
        unit = get_unit(recipe.yield_unit)
    except UnknownUnitError:
        # "31.25 biscuits" says what the arithmetic gives; rounding it to 31 would hide that.
        return f'{_number(recipe.yield_quantity)} {recipe.yield_unit}'
    # As entered: a yield has no single ingredient whose density could convert it.
    return display_quantity(Quantity(recipe.yield_quantity, unit), DisplayPreference.AS_ENTERED).text


def _number(value: float | None) -> str:
    """'36', '31.25': at most two decimals, no trailing zeros."""
    if value is None or not math.isfinite(value):
        return ''
    return f'{value:.2f}'.rstrip('0').rstrip('.')


def _invalid(parameter: str, message: str) -> RequestValidationError:
    """A 422 in FastAPI's own validation-error shape, pointing at the query parameter."""
    return RequestValidationError([{'type': 'value_error', 'loc': ('query', parameter), 'msg': message}])
