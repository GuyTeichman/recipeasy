"""Scaling one recipe by a factor or to a target yield (see design doc, "Units and scaling").

Every measured line's quantity is multiplied by the factor, in the unit it was entered in; since
every unit is a fixed multiple of its base unit, that is the same as scaling the normalised
quantity. Counted items stay counts (whatever their item size). For a range, ``quantity`` is the
high end, so that is what scales. The typed ``quantity_text`` is never rewritten: the line's
``scaled_by`` records how far the quantity has moved from it.

What does not scale cleanly is scaled but flagged with a reason, never silently changed or
silently left alone:

- a counted item (eggs, a bare "3 lemons") whose result is not a whole number;
- a leavening line: one whose ingredient id the caller lists as a leavener (the catalogue's
  ``ingredient.leavening``), never guessed from the line's name. The list is a required argument
  so a caller cannot skip the check by omission;
- the tin size, which stays as written;
- every step, which stays as written: times, heat and pan sizes may live only in its text;
- a quantity in a unit the table does not know ("2 cans"), which is left unchanged, since a
  free-text unit may or may not be proportional.

Sub-recipes (#26) and display rounding (#20) are out of scope here.
"""

import math
import re
import unicodedata
from collections.abc import Collection
from dataclasses import dataclass, replace
from enum import StrEnum

from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.units import Dimension, Quantity, UnitError, UnknownUnitError, convert, get_unit

__all__ = [
    'FlagReason',
    'FlagTarget',
    'IncompatibleYieldError',
    'NoYieldError',
    'ScaleResult',
    'ScalingError',
    'ScalingFlag',
    'quantity_text_problem',
    'scale',
    'scale_to_yield',
]

# A counted result within this relative distance of a whole number is whole: 3 x (2/3) is 2.
_WHOLE_TOLERANCE = 1e-9

# A typed range of counted items: "1-2", "1 to 2", "1\u00bd\u20132", "1 1/2-3 large". The number forms
# are mixed ("1 1/2"), slash ("1/2"), decimal with an optional vulgar fraction ("1\u00bd"), or a lone
# vulgar fraction ("\u00bd"); mixed comes first so "1 1/2" is not read as "1".
_FRACTIONS = '\u00bc\u00bd\u00be\u2150-\u215e'
_NUMBER = rf'(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?\s*[{_FRACTIONS}]?|[{_FRACTIONS}])'
_SEPARATOR = r'(?:[-\u2013\u2014]|\bto\b)'
_RANGE = re.compile(rf'\s*({_NUMBER})\s*{_SEPARATOR}\s*{_NUMBER}')
# Anything with a separator next to a number might be a range, so one that _RANGE cannot read is
# flagged rather than passed as clean. A hyphen inside a word ("extra-large") is not next to a number.
# Both ends of a range, and a leading plain number, for checking typed text against the quantity on save.
_RANGE_ENDS = re.compile(rf'\s*({_NUMBER})\s*{_SEPARATOR}\s*({_NUMBER})')
_LEADING_NUMBER = re.compile(rf'\s*({_NUMBER})')
# Typed text and quantity agree within this relative distance: a client may send 1/3 as 0.333333333.
_TEXT_TOLERANCE = 1e-6
_RANGE_LIKE = re.compile(rf'[\d{_FRACTIONS}]\s*{_SEPARATOR}|{_SEPARATOR}\s*[\d{_FRACTIONS}]')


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
    UNREADABLE_RANGE = 'unreadable_range'  # scaled, but the typed range's low end could not be read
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


def _parse_number(text: str) -> float:
    """Value of one _NUMBER match: "2", "1.5", "1/2", "1 1/2", "\u00bd", "1\u00bd"."""
    text = text.strip()
    if '/' in text:
        whole, _, fraction = text.rpartition(' ')
        numerator, denominator = fraction.split('/')
        return (float(whole) if whole else 0.0) + int(numerator) / int(denominator)
    if text[-1] in '0123456789':
        return float(text)
    return (float(text[:-1]) if text[:-1].strip() else 0.0) + unicodedata.numeric(text[-1])


def _range_low_end(quantity_text: str | None) -> float | None:
    """The low end of a typed range ("1-2" -> 1); None if the text is not a range; NaN if unreadable."""
    if quantity_text is None:
        return None
    match = _RANGE.match(quantity_text)
    if match is not None:
        try:
            return _parse_number(match.group(1))
        except (ValueError, ZeroDivisionError):
            return math.nan
    return math.nan if _RANGE_LIKE.search(quantity_text) else None


def _count_flag(line: IngredientLine, quantity: float, scaled_by: float) -> ScalingFlag | None:
    """Flag a counted line if its scaled amount, or its typed range's scaled low end, is not whole."""
    low = _range_low_end(line.quantity_text)
    if low is not None and math.isnan(low):
        return ScalingFlag(FlagTarget.LINE, line.id, FlagReason.UNREADABLE_RANGE)
    # quantity holds a range's high end; the low end is only in the typed text, so scale it from there.
    ends = (quantity,) if low is None else (low * scaled_by, quantity)
    if all(_is_whole(end) for end in ends):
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
    if counted and (count_flag := _count_flag(line, quantity, scaled_by)) is not None:
        flags.append(count_flag)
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


def quantity_text_problem(quantity_text: str | None, quantity: float | None) -> str | None:
    """Why the typed text disagrees with the line's quantity, or None when it agrees or is free text.

    Display and scaling read a range's low end from the typed text, so text left stale by an edit
    to the quantity would show wrong amounts. A readable range must end at the quantity and not
    start above it; text starting with a plain number must give the quantity; other text
    ("a pinch", "to taste") is accepted as is.
    """
    if quantity_text is None:
        return None
    match = _RANGE_ENDS.match(quantity_text)
    try:
        if match is not None:
            low, high = _parse_number(match.group(1)), _parse_number(match.group(2))
            if quantity is None or not math.isclose(high, quantity, rel_tol=_TEXT_TOLERANCE):
                return f'the range {quantity_text!r} has high end {high:g}, but the quantity is {quantity}'
            if low > high:
                return f'the range {quantity_text!r} has its low end {low:g} above its high end {high:g}'
            return None
        match = _LEADING_NUMBER.match(quantity_text)
        if match is None:
            return None
        number = _parse_number(match.group(1))
    except (ValueError, ZeroDivisionError):
        return None  # "1/0 cups" is not a number: free text
    if quantity is None or not math.isclose(number, quantity, rel_tol=_TEXT_TOLERANCE):
        return f'{quantity_text!r} reads {number:g}, but the quantity is {quantity}'
    return None
