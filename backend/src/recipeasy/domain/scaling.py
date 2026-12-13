"""Scaling one recipe by a factor or to a target yield (see design doc, "Units and scaling").

Every measured line's quantity is multiplied by the factor, in the unit it was entered in; since
every unit is a fixed multiple of its base unit, that is the same as scaling the normalised
quantity. Counted items stay counts (whatever their item size). For a range, ``quantity`` is the
high end, so that is what scales. The typed ``quantity_text`` is never rewritten: the line's
``scaled_by`` records how far the quantity has moved from it.

What does not scale cleanly is scaled but flagged with a reason, never silently changed or
silently left alone:

- a counted item (eggs, a bare "3 lemons") whose result is not a whole number;
- a typed range, in any unit, whose low end cannot be read ("about 1-2 cups") or is above its high
  end ("3-2"): only the high end is known, so the range cannot be shown;
- a leavening line: one whose ingredient id the caller lists as a leavener (the catalogue's
  ``ingredient.leavening``), never guessed from the line's name. The list is a required argument
  so a caller cannot skip the check by omission;
- the tin size, which stays as written;
- every step, which stays as written: times, heat and pan sizes may live only in its text;
- a quantity in a unit the table does not know ("2 cans"), which is left unchanged, since a
  free-text unit may or may not be proportional.

A sub-recipe line's factor (how many times it takes its sub-recipe) is ``sub_recipe_factor``;
scaling through sub-recipes (#26) and display rounding (#20) are out of scope here.
"""

import math
from collections.abc import Collection
from dataclasses import dataclass, replace
from enum import StrEnum

from recipeasy.domain.ranges import scaled_low_end
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.units import Dimension, Quantity, UnitError, UnknownUnitError, convert, get_unit

__all__ = [
    'FlagReason',
    'FlagTarget',
    'IncompatibleYieldError',
    'MULTIPLE_UNIT',
    'NoYieldError',
    'ScaleResult',
    'ScalingError',
    'ScalingFlag',
    'scale',
    'scale_to_yield',
    'sub_recipe_factor',
]

MULTIPLE_UNIT = 'x'
"""The unit of a sub-recipe line asking for a multiple of the whole recipe ("2 x sponge")."""


# A counted result within this relative distance of a whole number is whole: 3 x (2/3) is 2.
_WHOLE_TOLERANCE = 1e-9


class ScalingError(ValueError):
    """Base class for errors scaling a recipe."""


class NoYieldError(ScalingError):
    """Scaling to a target yield needs a recipe with a positive yield quantity."""


class IncompatibleYieldError(ScalingError):
    """The target yield's unit cannot be compared with the recipe's yield unit."""


class FlagTarget(StrEnum):
    """What a flag points at; its ``target_id`` is that line's, step's or recipe's id."""

    LINE = 'line'
    STEP = 'step'
    RECIPE = 'recipe'


class FlagReason(StrEnum):
    """Why a scaled value needs a cook's review."""

    FRACTIONAL_COUNT = 'fractional_count'  # scaled, but e.g. 2.5 eggs
    LEAVENING = 'leavening'  # scaled, but leavening does not scale linearly
    UNKNOWN_UNIT = 'unknown_unit'  # not scaled: the unit is free text
    UNREADABLE_RANGE = 'unreadable_range'  # scaled, but the typed range's low end is unreadable or above its high end
    TIN_SIZE = 'tin_size'  # unchanged: a bigger batch needs a bigger or another tin
    STEP_NEEDS_REVIEW = 'step_needs_review'  # unchanged: times, heat or text amounts may not fit the new batch


@dataclass(frozen=True)
class ScalingFlag:
    """One value in a scaled recipe that a cook should review."""

    target: FlagTarget
    target_id: str
    reason: FlagReason


@dataclass(frozen=True)
class ScaleResult:
    """A scaled copy of a recipe, the factor used, and the flags in recipe order (lines, tin, steps)."""

    recipe: Recipe
    factor: float
    flags: tuple[ScalingFlag, ...]

    def flags_for(self, target_id: str) -> tuple[ScalingFlag, ...]:
        """The flags on one line, step or recipe."""
        return tuple(flag for flag in self.flags if flag.target_id == target_id)


def _require_positive_finite(value: float, what: str) -> None:
    if not (value > 0 and math.isfinite(value)):  # also rejects NaN
        raise ValueError(f'{what} must be positive and finite, got {value!r}')


def _is_whole(value: float) -> bool:
    return math.isclose(value, round(value), rel_tol=_WHOLE_TOLERANCE)


def _range_or_count_flag(
    line: IngredientLine, quantity: float, scaled_by: float, *, counted: bool
) -> ScalingFlag | None:
    """Flag any line whose typed range cannot be read; flag a counted line whose amount is not whole."""
    # quantity holds a range's high end; the low end is only in the typed text, so scale it from there.
    low = scaled_low_end(line.quantity_text, quantity, scaled_by)
    if low is not None and math.isnan(low):
        # Whatever the unit: display could otherwise show the high end as if it were the whole amount.
        return ScalingFlag(FlagTarget.LINE, line.id, FlagReason.UNREADABLE_RANGE)
    ends = (quantity,) if low is None else (low, quantity)
    if not counted or all(_is_whole(end) for end in ends):
        return None
    return ScalingFlag(FlagTarget.LINE, line.id, FlagReason.FRACTIONAL_COUNT)


def _scale_line(
    line: IngredientLine, factor: float, leavening_ids: Collection[str]
) -> tuple[IngredientLine, list[ScalingFlag]]:
    if line.quantity is None:
        return line, []  # "to taste": nothing to scale
    flag = ScalingFlag(FlagTarget.LINE, line.id, FlagReason.UNKNOWN_UNIT)
    if line.unit is None or not line.unit.strip():
        counted = True  # a bare number counts items: "3 lemons"
    else:
        try:
            counted = get_unit(line.unit).dimension is Dimension.COUNT
        except UnknownUnitError:
            return line, [flag]
    quantity = line.quantity * factor
    scaled_by = line.scaled_by * factor
    flags = []
    if (range_flag := _range_or_count_flag(line, quantity, scaled_by, counted=counted)) is not None:
        flags.append(range_flag)
    if line.ingredient_id is not None and line.ingredient_id in leavening_ids:
        flags.append(ScalingFlag(FlagTarget.LINE, line.id, FlagReason.LEAVENING))
    # The typed text ("1 1/2 cups", "2-3") is kept; scaled_by records that it is now out of date.
    return replace(line, quantity=quantity, scaled_by=scaled_by), flags


def scale(recipe: Recipe, factor: float, *, leavening_ingredient_ids: Collection[str]) -> ScaleResult:
    """Scale a recipe by `factor`, returning a new recipe and flags; the input is not modified."""
    _require_positive_finite(factor, 'scale factor')
    if factor == 1:
        return ScaleResult(recipe, factor, ())
    flags: list[ScalingFlag] = []
    lines = []
    for line in recipe.lines:
        scaled, line_flags = _scale_line(line, factor, leavening_ingredient_ids)
        lines.append(scaled)
        flags.extend(line_flags)
    if recipe.tin_size is not None:
        flags.append(ScalingFlag(FlagTarget.RECIPE, recipe.id, FlagReason.TIN_SIZE))
    flags.extend(ScalingFlag(FlagTarget.STEP, step.id, FlagReason.STEP_NEEDS_REVIEW) for step in recipe.steps)
    yield_quantity = None if recipe.yield_quantity is None else recipe.yield_quantity * factor
    scaled = replace(recipe, lines=tuple(lines), yield_quantity=yield_quantity)
    return ScaleResult(scaled, factor, tuple(flags))


def _free_text_key(unit: str) -> str:
    return ' '.join(unit.lower().split())


def _target_in_recipe_unit(recipe_unit: str, amount: float, unit: str) -> float:
    """Express the target amount in the recipe's yield unit, or raise IncompatibleYieldError."""
    try:
        source, target = get_unit(unit), get_unit(recipe_unit)
    except UnknownUnitError:
        # Free-text yield units ("cookies") only compare equal to themselves; "cookie" != "cookies".
        if _free_text_key(unit) == _free_text_key(recipe_unit):
            return amount
        raise IncompatibleYieldError(f'cannot scale a yield in {recipe_unit!r} to {unit!r}') from None
    try:
        # No density or weight per item: a yield has no single ingredient to supply them.
        return convert(Quantity(amount, source), target).amount
    except UnitError as error:
        raise IncompatibleYieldError(f'cannot scale a yield in {recipe_unit!r} to {unit!r}') from error


def scale_to_yield(
    recipe: Recipe, amount: float, unit: str | None = None, *, leavening_ingredient_ids: Collection[str]
) -> ScaleResult:
    """Scale a recipe so it yields `amount` `unit` (default: the recipe's own yield unit)."""
    _require_positive_finite(amount, 'target yield')
    if recipe.yield_quantity is None or not recipe.yield_quantity > 0:
        raise NoYieldError(f'recipe {recipe.id!r} has no yield quantity to scale from')
    # Recipe guarantees a yield quantity comes with a unit.
    target = amount if unit is None else _target_in_recipe_unit(recipe.yield_unit, amount, unit)
    factor = target / recipe.yield_quantity
    # A target equal to the yield up to float error (250 ml as 1.0566882094325938 US cups) is no change.
    if math.isclose(factor, 1.0):
        factor = 1.0
    return scale(recipe, factor, leavening_ingredient_ids=leavening_ingredient_ids)


def sub_recipe_factor(
    quantity: float, unit: str | None, *, yield_quantity: float | None, yield_unit: str | None
) -> float:
    """How many times a line of `quantity` `unit` takes a sub-recipe yielding `yield_quantity` `yield_unit`.

    A multiple (unit 'x') is the factor itself and needs no yield. An amount ("400 g") is converted to
    the yield's unit and divided by the yield: NoYieldError if there is no yield quantity,
    IncompatibleYieldError if the units cannot be converted without guessing (grams of "24 cookies").
    """
    _require_positive_finite(quantity, 'sub-recipe quantity')
    if unit is not None and unit.strip().lower() == MULTIPLE_UNIT:
        return quantity
    if yield_quantity is None or yield_unit is None or not yield_quantity > 0:
        raise NoYieldError('the sub-recipe has no yield quantity to take an amount from')
    # A bare number counts items, as in scaling and normalising: "3" of a recipe yielding 12 pieces.
    amount_unit = unit if unit is not None and unit.strip() else 'piece'
    return _target_in_recipe_unit(yield_unit, quantity, amount_unit) / yield_quantity
