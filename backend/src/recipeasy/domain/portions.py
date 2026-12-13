"""The portion of a line or an earlier step that a step uses (#76): reading it, checking for over-use, showing it.

A portion is a fraction ("½": half the filling, the same share whatever the scale) or an amount in the
line's own unit ("reserve ½ cup", which scales with the line). An input with no portion uses the whole,
or whatever is left. See `recipe.Portion`.

Typed text is read with the same reader as a line's quantity text (`ranges.quantity_from_text`): a
number alone is a fraction, a number with a unit an amount. An amount typed in another unit of the same
kind is converted to the line's ("½ cup" of a line in ml); one that would need a density or a weight
per item is refused, never guessed.

Portions that add up to more than the whole are allowed, since a typo should never block saving, but
`overused_inputs` finds them so they are flagged on save and in the view.
"""

import math
from dataclasses import replace
from fractions import Fraction

from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.ranges import QuantityTextError, quantity_from_text, range_low_end, words_after_number
from recipeasy.domain.recipe import IngredientLine, Portion, Recipe, asks_for_multiple, is_multiple_unit
from recipeasy.domain.units import Dimension, Quantity, Unit, UnitError, UnknownUnitError, convert, get_unit

__all__ = [
    'OVERUSE_TOLERANCE',
    'fraction_text',
    'overused_inputs',
    'portion_share',
    'portion_text',
    'read_portion',
]

OVERUSE_TOLERANCE = 0.01
"""How far past the whole a line's or step's portions may add up before they are flagged: ⅓ + ⅓ + 0.34 is fine."""

# The kitchen fractions a fraction is shown as when it is one of them (within float error); else a decimal.
_VULGAR = {
    Fraction(1, 8): '⅛',
    Fraction(1, 4): '¼',
    Fraction(1, 3): '⅓',
    Fraction(1, 2): '½',
    Fraction(2, 3): '⅔',
    Fraction(3, 4): '¾',
}


def read_portion(text: str, line: IngredientLine | None, loc: tuple[str | int, ...]) -> Portion:
    """The portion typed `text` gives of `line`, or of an earlier step's output when `line` is None.

    Raises InvalidFieldError at `loc` + 'text' for text that gives none: no number, a range, a bare number
    above 1, an amount of a step or of a line with no quantity, or a unit that can't be converted to the line's.
    """
    at = (*loc, 'text')
    if range_low_end(text) is not None:
        raise InvalidFieldError(at, f'{text!r} is a range; a portion is one fraction or amount')
    try:
        number = quantity_from_text(text, allow_range=False)
    except QuantityTextError as error:
        raise InvalidFieldError(at, str(error)) from None
    if number is None or not math.isfinite(number):
        raise InvalidFieldError(at, f'{text!r} gives no amount; type a fraction ("½", "1/3") or an amount ("½ cup")')
    unit_text = words_after_number(text) or ''
    if not unit_text:
        if number > 1:
            raise InvalidFieldError(
                at, f'{text!r} is a fraction, which is at most 1, the whole; for an amount, give its unit too'
            )
        return Portion('fraction', number)
    if line is None:
        raise InvalidFieldError(at, f"an earlier step's output has no amount; give a fraction, not {text!r}")
    if line.quantity is None:
        raise InvalidFieldError(at, f'the line has no amount to take {text!r} from; give a fraction')
    amount = _in_line_unit(number, unit_text, line)
    if amount is None:
        raise InvalidFieldError(
            at,
            f"{text!r} is in {unit_text!r}, which can't be converted to the line's unit ({_unit_name(line)}) "
            'without guessing; give a fraction, or an amount in that unit',
        )
    return Portion('amount', amount)


def _in_line_unit(number: float, unit_text: str, line: IngredientLine) -> float | None:
    """`number` `unit_text` in the line's unit, or None when that would need a density, a weight, or a guess."""
    if asks_for_multiple(line):
        return number if is_multiple_unit(unit_text) else None  # "1 batch" of "2x filling"
    try:
        source = get_unit(unit_text)
    except UnknownUnitError:
        # Free text ("sprigs") is only ever itself.
        same = line.unit is not None and _free_text_key(unit_text) == _free_text_key(line.unit)
        return number if same else None
    target = _line_unit(line)
    if target is None:
        return None  # the line is in free text; a known unit is not it
    if target.dimension is Dimension.COUNT and source.dimension is Dimension.COUNT and _bare(line.unit):
        return number  # a bare count ("3 eggs") names its items through the ingredient: "2 eggs", "1 piece"
    if source.dimension is not target.dimension:
        return None  # cups of a line in grams: that needs a density
    try:
        return convert(Quantity(number, source), target).amount
    except UnitError:
        return None  # a clove is never an egg


def _bare(unit: str | None) -> bool:
    return unit is None or not unit.strip()


def _line_unit(line: IngredientLine) -> Unit | None:
    """The line's unit from the table (a bare count is pieces); None for free text."""
    try:
        return get_unit('piece' if _bare(line.unit) else line.unit)
    except UnknownUnitError:
        return None


def _free_text_key(unit: str) -> str:
    return ' '.join(unit.casefold().split())


def _unit_name(line: IngredientLine) -> str:
    return 'a count' if _bare(line.unit) else line.unit


def fraction_text(value: float) -> str:
    """A fraction as a cook writes it: '½', '⅓', '1'; one that is no kitchen fraction as a decimal ('0.4')."""
    if math.isclose(value, 1.0):
        return '1'
    for fraction, text in _VULGAR.items():
        if math.isclose(value, float(fraction), rel_tol=1e-9):
            return text
    return f'{value:.4g}'


def portion_text(portion: Portion, line: IngredientLine | None) -> str:
    """The portion as text `read_portion` reads back to it: '½', '120 g', '2 pieces' (of a bare count)."""
    if portion.kind == 'fraction':
        return fraction_text(portion.value)
    number = f'{portion.value:.10g}'
    if line is None or _bare(line.unit):
        return f'{number} {"piece" if portion.value == 1 else "pieces"}'
    return f'{number} {line.unit}'


def overused_inputs(recipe: Recipe) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The lines, then the steps, whose portions across the recipe's steps add up to more than the whole.

    Each in recipe order. An input with no portion takes what is left, so it adds nothing. An amount of a
    line with no quantity cannot be compared with it, so it adds nothing either.
    """
    used: dict[str, float] = {}
    quantities = {line.id: line.quantity for line in recipe.lines}
    for step in recipe.steps:
        for input_id, portion in step.portions:
            if portion.kind == 'fraction':
                share = portion.value
            elif (quantity := quantities.get(input_id)) is not None:
                share = portion.value / quantity
            else:
                continue
            used[input_id] = used.get(input_id, 0.0) + share
    limit = 1 + OVERUSE_TOLERANCE
    # A small margin over the limit itself, so 202 g of 200 g (1.01 up to float error) is not past it.
    over = {input_id for input_id, total in used.items() if total > limit and not math.isclose(total, limit)}
    return (
        tuple(line.id for line in recipe.lines if line.id in over),
        tuple(step.id for step in recipe.steps if step.id in over),
    )


def portion_share(line: IngredientLine, portion: Portion) -> IngredientLine | None:
    """The part of `line` (as scaled) that `portion` takes, as a line to show; None if the line has no quantity.

    A fraction keeps the line's typed range, so ⅓ of "2-3 cups" reads ⅔ to 1 cup. An amount is one amount,
    and must be scaled as the line is (`scaling.scale` does both).
    """
    if line.quantity is None:
        return None
    share = portion.value if portion.kind == 'fraction' else portion.value / line.quantity
    normalised = None if line.normalised_quantity is None else line.normalised_quantity * share
    shared = replace(
        line, quantity=line.quantity * share, normalised_quantity=normalised, scaled_by=line.scaled_by * share
    )
    return shared if portion.kind == 'fraction' else replace(shared, quantity=portion.value, quantity_text=None)
