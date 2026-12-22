"""GET /api/quantity-text: how typed quantity text would be read, before it is saved."""

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from recipeasy.api.auth import Reader
from recipeasy.api.recipe_fields import MAX_QUANTITY_TEXT
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.ranges import text_unit_problem
from recipeasy.domain.recipe import quantity_given_by_text

router = APIRouter(prefix='/api', tags=['recipes'])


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
