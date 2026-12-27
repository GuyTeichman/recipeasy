"""POST /api/quantity-checks (#143): hints on amounts far outside what recipes use, for the import review.

The lines are weighed as saving weighs them (``normalise_line``, then the ingredient's density for a
volume), with the catalogue as it is now, so a hint's percentage matches the grams the recipe will
store. The check reads the catalogue and writes nothing; a hint is never stored and never changes a value.
"""

import math
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection
from recipeasy.domain import quantity_checks
from recipeasy.domain.catalogue import Ingredient, ItemSize, RegionKey
from recipeasy.domain.errors import InvalidFieldError, NotFoundError
from recipeasy.domain.quantity_checks import FLOUR_IDS, RANGES, NotCheckedReason, WeighedLine
from recipeasy.domain.recipe import IngredientLine, normalise_line, quantity_given_by_text
from recipeasy.domain.units import Dimension, Unit, UnitError, get_unit
from recipeasy.repositories import catalogue

router = APIRouter(prefix='/api', tags=['imports'])

MAX_LINES = 500

_Short = Annotated[str, Field(max_length=200)]


class QuantityCheckLine(BaseModel):
    """A line to check, as the review holds it; one with no ingredient, no amount or an unknown unit is skipped."""

    model_config = ConfigDict(extra='forbid')

    key: _Short = Field(description="The client's key for the line; hints name lines by it")
    ingredient_id: _Short | None = None
    quantity: Annotated[float | None, Field(ge=0, allow_inf_nan=False)] = None
    quantity_text: _Short | None = Field(
        default=None, description='Read as saving reads it when `quantity` is null (an amount the cook has retyped)'
    )
    unit: _Short | None = Field(default=None, description='A unit name or alias; none is a count')
    item_size: ItemSize | None = None


class QuantityCheckIn(BaseModel):
    """A recipe's lines, and the region its counted items are weighed in."""

    model_config = ConfigDict(extra='forbid')

    region: RegionKey | None = None
    lines: list[QuantityCheckLine] = Field(max_length=MAX_LINES)


class SuggestionOut(BaseModel):
    """The same number in the next smaller unit, which lands in the typical range: a question, never a fix."""

    quantity: float
    unit: str = Field(description='Canonical unit name, e.g. us_tsp')
    share: float = Field(description='Its share of the flour weight, 0 to 1')


class QuantityHintOut(BaseModel):
    """A line far above what recipes use, as a share of the flour weight (0 to 1)."""

    keys: list[str] = Field(description='The line; and the flour lines too when the flour may be what is wrong')
    ingredient_id: str
    share: float
    typical_low: float | None = Field(description='None: the range is "up to typical_high"')
    typical_high: float
    source: str = Field(description='Where the typical range comes from')
    suggestion: SuggestionOut | None


class QuantityCheckOut(BaseModel):
    """The hints, the flour weight they were judged against, and the lines checked, or why none were."""

    flour_g: float | None
    checked: list[str] = Field(description='Keys of the lines checked; a line not listed was not judged at all')
    not_checked_reason: NotCheckedReason | None = Field(
        description='Set when the recipe has lines to check but no flour weight to judge them by'
    )
    hints: list[QuantityHintOut]
    unweighed: list[str] = Field(
        description='Keys of lines of a checked ingredient whose amount has no known weight, so were not checked'
    )


@router.post('/quantity-checks', dependencies=[Owner])
def check_quantities(conn: Connection, body: QuantityCheckIn) -> QuantityCheckOut:
    """Check leavening, salt and yeast against the flour weight; reads the catalogue and changes nothing."""
    relevant = {line.ingredient_id for line in body.lines if line.ingredient_id is not None} & (
        FLOUR_IDS | RANGES.keys()
    )
    ingredients = {i: found for i in relevant if (found := _ingredient(conn, i)) is not None}
    weighed = []
    for line in body.lines:
        ingredient = ingredients.get(line.ingredient_id or '')
        if ingredient is None:
            continue
        quantity = _quantity(line)
        if quantity is None and not (line.quantity_text or '').strip():
            continue  # no amount at all: flour for dusting, salt to taste
        weighed.append(
            WeighedLine(
                key=line.key,
                ingredient_id=ingredient.id,
                # An amount that can't be read ("2 to about 3") has unknown grams; dropped, flour would be undercounted.
                grams=None if quantity is None else _grams(quantity, line, ingredient, body.region),
                quantity=quantity,
                unit=_unit(line.unit),
            )
        )
    result = quantity_checks.check_quantities(weighed)
    return QuantityCheckOut(
        flour_g=result.flour_g,
        checked=result.checked,
        not_checked_reason=result.not_checked_reason,
        unweighed=result.unweighed,
        hints=[
            QuantityHintOut(
                keys=hint.keys,
                ingredient_id=hint.ingredient_id,
                share=hint.share,
                typical_low=hint.typical_low,
                typical_high=hint.typical_high,
                source=hint.source,
                suggestion=None
                if hint.suggestion is None
                else SuggestionOut(
                    quantity=hint.suggestion.quantity, unit=hint.suggestion.unit, share=hint.suggestion.share
                ),
            )
            for hint in result.hints
        ],
    )


def _ingredient(conn: Connection, ingredient_id: str) -> Ingredient | None:
    """The catalogue's ingredient, or None if it has been deleted."""
    try:
        return catalogue.get_ingredient(conn, ingredient_id)
    except NotFoundError:
        return None


def _unit(name: str | None) -> Unit | None:
    try:
        return get_unit(name) if name is not None and name.strip() else None
    except UnitError:
        return None


def _quantity(line: QuantityCheckLine) -> float | None:
    """The line's quantity, or the one saving would read from its text; None for none ("a pinch") or unreadable."""
    if line.quantity is not None:
        return line.quantity
    try:
        return quantity_given_by_text(line.quantity_text, line.unit, sub_recipe=False, loc=())
    except InvalidFieldError:
        return None  # refused on save: "1,000", or "1/2 cup" on a line in g


def _grams(quantity: float, line: QuantityCheckLine, ingredient: Ingredient, region: str | None) -> float | None:
    """The line's grams as saving works them out; None when a unit, density or item weight is unknown."""
    normalised = normalise_line(
        IngredientLine(
            id='',
            position=0,
            quantity=quantity,
            unit=line.unit,
            # The domain line holds the size's text; the request's StrEnum member is equal to it.
            item_size=None if line.item_size is None else line.item_size.value,
            ingredient_id=ingredient.id,
        ),
        ingredient,
        region=region,
    )
    if normalised is None or not math.isfinite(normalised.amount):
        return None
    if normalised.unit.dimension is Dimension.VOLUME:
        density = ingredient.density_g_per_ml
        grams = None if density is None else normalised.amount * density
        return grams if grams is not None and math.isfinite(grams) else None
    return normalised.amount
