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
import re
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.ranges import (
    QuantityTextError,
    compound_amount,
    in_line_system,
    quantity_from_text,
    range_low_end,
    words_after_number,
)
from recipeasy.domain.recipe import IngredientLine, Portion, Recipe, Step, asks_for_multiple, is_multiple_unit
from recipeasy.domain.units import Dimension, Quantity, Unit, UnitError, UnknownUnitError, convert, get_unit

__all__ = [
    'OVERUSE_TOLERANCE',
    'amount_in_line_unit',
    'amounts_in_range',
    'fraction_text',
    'move_amounts',
    'overused_inputs',
    'portion_share',
    'portion_text',
    'read_portion',
    'rescale_amounts',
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


# "1e-05", "3.2E+4": a number in scientific notation, which the quantity reader would take for a range.
_EXPONENT = re.compile(r'\d[eE][+-]?\d')


def read_portion(text: str, line: IngredientLine | None, loc: tuple[str | int, ...]) -> Portion:
    """The portion typed `text` gives of `line`, or of an earlier step's output when `line` is None.

    Raises InvalidFieldError at `loc` + 'text' for text that gives none: no number, a range, a bare number
    above 1, an amount of a step or of a line with no quantity, or a unit that can't be converted to the line's.

    Known limit: a free-text unit that starts with a number ("14-oz cans") can't be typed as an amount, since
    "1 14-oz can" reads as more than one number; give such a line's portion as a fraction.
    """
    at = (*loc, 'text')
    if _EXPONENT.search(text):
        raise InvalidFieldError(at, f'{text!r} has an exponent; write the number out in full ("0.00001", not "1e-05")')
    if range_low_end(text) is not None:
        raise InvalidFieldError(at, f'{text!r} is a range; a portion is one fraction or amount')
    # In the line's measures: "1 pint 5 fl oz" of a line in UK pints is 1.25, "1 cup 2 tbsp" of Israeli cups 1.125.
    line_unit = None if line is None else line.unit
    parts = compound_amount(text, line_unit)
    try:
        number = quantity_from_text(text, allow_range=False) if parts is None else parts.quantity
    except QuantityTextError as error:
        raise InvalidFieldError(at, str(error)) from None
    if number is None or not math.isfinite(number):
        raise InvalidFieldError(at, f'{text!r} gives no amount; type a fraction ("½", "1/3") or an amount ("½ cup")')
    unit_text = parts.unit.name if parts is not None else in_line_system(words_after_number(text) or '', line_unit)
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
    if amount is None and line.unit is not None and _plural_of_each_other(unit_text, line.unit):
        # Free text matches only as typed, so "1 sprig" of a "sprigs" line needs the line's spelling.
        raise InvalidFieldError(
            at,
            f'{text!r} is in {unit_text!r}, but the line says {line.unit.strip()!r}; write it that way, or a fraction',
        )
    if amount is None:
        raise InvalidFieldError(
            at,
            f"{text!r} is in {unit_text!r}, which can't be converted to the line's unit ({_unit_name(line)}) "
            'without guessing; give a fraction, or an amount in that unit',
        )
    return Portion('amount', amount)


def amount_in_line_unit(value: float, unit: str | None, line: IngredientLine) -> float | None:
    """An amount of `value` `unit` (None: a bare count) in `line`'s unit; None when the line has no quantity
    to take it from, or the units cannot be converted without guessing.
    """
    if line.quantity is None:
        return None
    if unit == line.unit:
        return value
    return _in_line_unit(value, _or_piece(unit), line)


def move_amounts(steps: Sequence[Step], old: IngredientLine, new: IngredientLine) -> list[Step] | None:
    """`steps` with each amount they take of the line `old` put in the unit of `new`, its replacement.

    None when one cannot be: `new` has no quantity, or a unit the amount cannot be converted to (grams to
    millilitres). A fraction needs nothing: it is a share of whatever the line now is.
    """
    moved: list[Step] = []
    for step in steps:
        portions: list[tuple[str, Portion]] = []
        for input_id, portion in step.portions:
            if input_id == old.id and portion.kind == 'amount':
                value = amount_in_line_unit(portion.value, old.unit, new)
                if value is None:
                    return None
                portion = Portion('amount', value)
            portions.append((input_id, portion))
        moved.append(replace(step, portions=tuple(portions)))
    return moved


def amounts_in_range(steps: Sequence[Step], line_id: str) -> bool:
    """Whether every amount `steps` take of the line `line_id` is still an amount: finite and above 0."""
    return all(
        math.isfinite(portion.value) and portion.value > 0
        for step in steps
        for input_id, portion in step.portions
        if input_id == line_id and portion.kind == 'amount'
    )


def rescale_amounts(steps: Sequence[Step], line_id: str, factor: float) -> list[Step]:
    """`steps` with each amount they take of the line `line_id` multiplied by `factor`, as the line was."""
    return [
        replace(
            step,
            portions=tuple(
                (input_id, Portion('amount', portion.value * factor))
                if input_id == line_id and portion.kind == 'amount'
                else (input_id, portion)
                for input_id, portion in step.portions
            ),
        )
        for step in steps
    ]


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
    if source == target:
        return number  # "1⅛ cup" of a cup line is 1.125 as typed, not through millilitres and back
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


def _or_piece(unit: str | None) -> str:
    """The unit to look up: a bare count (no unit, or a blank one) is in pieces."""
    return unit if unit is not None and unit.strip() else 'piece'


def _line_unit(line: IngredientLine) -> Unit | None:
    """The line's unit from the table (a bare count is pieces); None for free text."""
    try:
        return get_unit(_or_piece(line.unit))
    except UnknownUnitError:
        return None


def _plural_of_each_other(unit_text: str, line_unit: str | None) -> bool:
    """Whether two free-text units differ only by a plural ending: 'sprig' and 'sprigs', 'bunch' and 'bunches'."""
    if line_unit is None or _line_unit_known(line_unit):
        return False
    a, b = sorted((_free_text_key(unit_text), _free_text_key(line_unit)), key=len)
    return a != b and b in (a + 's', a + 'es')


def _line_unit_known(unit: str) -> bool:
    try:
        get_unit(_or_piece(unit))
    except UnknownUnitError:
        return False
    return True


def _free_text_key(unit: str) -> str:
    return ' '.join(unit.casefold().split())


def _unit_name(line: IngredientLine) -> str:
    unit = line.unit
    return unit if unit is not None and unit.strip() else 'a count'


def fraction_text(value: float) -> str:
    """A fraction to show a cook: '½', '⅓', '1'; one that is no kitchen fraction to 3 significant digits ('0.167').

    For display only: it may round. `portion_text` gives the exact text an editor shows.
    """
    if math.isclose(value, 1.0):
        return '1'
    for fraction, text in _VULGAR.items():
        if math.isclose(value, float(fraction), rel_tol=1e-9):
            return text
    return _fixed(Decimal(f'{value:.3g}'))


def _exact_text(value: float) -> str:
    """`value` as text the quantity reader reads back to exactly the same float, never with an exponent.

    A kitchen fraction ('½', '1⅓') only when the reader reads it as exactly that float (it adds the whole
    number and the fraction's float, which for '1⅔' is one ulp from the true 5/3); else every digit of the
    shortest decimal that round-trips. Three decimals after a nonzero whole number ("1.125") would read
    as a thousands separator, so they get a fourth, a zero ("1.1250").
    """
    whole = math.floor(value)
    for text in _VULGAR.values():
        candidate = f'{whole or ""}{text}'
        if quantity_from_text(candidate) == value:
            return candidate
    number = _fixed(Decimal(repr(value)))
    decimals = number.partition('.')[2]
    if len(decimals) == 3 and whole != 0:
        number += '0'
    return number


def _fixed(number: Decimal) -> str:
    """A decimal in plain notation, trailing zeros dropped: '0.00001', '1.5', '120'."""
    text = format(number, 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def portion_text(portion: Portion, line: IngredientLine | None) -> str:
    """The portion as text `read_portion` reads back to exactly it: '½', '120 g', '2 pieces' (of a bare count)."""
    if portion.kind == 'fraction':
        return '1' if portion.value == 1 else _exact_text(portion.value)
    number = _exact_text(portion.value)
    if line is None or _bare(line.unit):
        return f'{number} {"piece" if portion.value == 1 else "pieces"}'
    return f'{number} {line.unit}'


def overused_inputs(recipe: Recipe) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The lines, then the steps, whose portions across the recipe's steps add up to more than the whole.

    Each in recipe order. An input with no portion takes what is left, so it adds nothing. An amount of a
    line with no quantity cannot be compared with it, so it adds nothing either. An amount of a range
    ("2-3 cups") is measured against its high end, the line's quantity: 2 cups is ⅔ of it. That flags only
    what is more than the most the recipe could mean, never a cook who has the low end.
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
