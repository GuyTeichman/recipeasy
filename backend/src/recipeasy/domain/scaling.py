"""Scaling one recipe by a factor or to a target yield (see design doc, "Units and scaling").

Every measured line's quantity is multiplied by the factor, in the unit it was entered in; since
every unit is a fixed multiple of its base unit, that is the same as scaling the normalised
quantity. Counted items stay counts (whatever their item size). A quantity in a unit the table does
not know ("2 cans", "3 sprigs") is scaled as a count, in its own unit word: it has no normalised
quantity and still never converts. A line with no number ("a pinch", "to taste") has no quantity, so
nothing to scale. For a range, ``quantity`` is the high end, so that is what scales. The typed
``quantity_text`` is never rewritten: the line's ``scaled_by`` records how far the quantity has moved
from it.

What does not scale cleanly is scaled but flagged with a reason, never silently changed or
silently left alone:

- a counted item (eggs, a bare "3 lemons", "2 cans") whose result is not a whole number;
- a yield in a counted or free-text unit ("2 layers", "12 pieces") whose result is not whole
  ("2.5 layers"), flagged on the recipe;
- a typed range, in any unit, whose low end cannot be read ("about 1-2 cups") or is above its high
  end ("3-2"): only the high end is known, so the range cannot be shown;
- a leavening line: one whose ingredient id the caller lists as a leavener (the catalogue's
  ``ingredient.leavening``), never guessed from the line's name. The list is a required argument
  so a caller cannot skip the check by omission;
- the tin size, which stays as written;
- a step that says a time, a heat or an amount, in its text or its own fields (``step_checks``): it stays as
  written (an amount a step takes of a line, its portion, scales with the line; a fraction of it stays that
  fraction). A step that says none of these reads the same at any scale, and is not flagged.

A sub-recipe line is scaled like any other: a multiple ("2 x sponge", however spelled, or a bare
number: see ``recipe.takes_multiple``) is multiplied by the factor (it is not a count, so 2.5x is
not flagged), and an amount ("400 g buttercream") scales as an
amount. An amount in the sub-recipe's own free-text yield unit ("6 cookies" of a batch yielding 24
cookies) is a share of that batch, so 7.5 cookies is not flagged on the line: the sub-recipe's own
lines are, if they need it. Any other free-text amount of a sub-recipe ("2 trays") scales as a count,
but how much of the sub-recipe it is stays unknown (see below).

A sub-recipe line's factor (how many times it takes its sub-recipe) is ``sub_recipe_factor``.
``scale_tree`` passes a factor down through sub-recipes: each sub-recipe is scaled by its parent's
factor times its line's factor, and keeps its own flags. A sub-recipe whose factor cannot be worked
out (no yield, or an amount its yield cannot be converted to) is never guessed: it is shown as
stored, with factor None, and the line asking for it is flagged. A sub-recipe line with no quantity
("as needed", an optional garnish) is shown the same way, as stored with factor None, but flagged only
when its recipe is scaled (factor not 1): unscaled, as stored is exactly what the recipe says. Display
rounding is #20's.

A scaled number too large for a float, or a sub-recipe factor that is not a positive finite number
(a tiny factor times a tiny share rounds to 0), raises ScalingError: there is nothing sensible to show.
"""

import math
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Protocol

from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.inflection import fold_unit
from recipeasy.domain.limits import MAX_SCALE_FACTOR, MIN_SCALE_FACTOR
from recipeasy.domain.portions import overused_inputs
from recipeasy.domain.ranges import scaled_low_end
from recipeasy.domain.recipe import (
    MULTIPLE_UNIT,
    ExtraYield,
    IngredientLine,
    Portion,
    Recipe,
    Step,
    asks_for_multiple,
    is_multiple_unit,
    names_yield_unit,
    same_measure,
    takes_multiple,
)
from recipeasy.domain.step_checks import says_time_heat_or_amount
from recipeasy.domain.units import Dimension, Quantity, UnitError, UnknownUnitError, convert, get_unit

__all__ = [
    'BadScaleError',
    'FlagReason',
    'FlagTarget',
    'IncompatibleYieldError',
    'MAX_SUB_RECIPE_DEPTH',
    'MAX_SUB_RECIPE_NODES',
    'MULTIPLE_UNIT',
    'NoYieldError',
    'RecipeNode',
    'ScaleResult',
    'ScaledTree',
    'ScalingError',
    'ScalingFlag',
    'SubRecipeCycleError',
    'TreeWalk',
    'overuse_flags',
    'scale',
    'scale_factor',
    'scale_resolved',
    'scale_to_yield',
    'scale_tree',
    'is_weight_unit',
    'fits_two_yields',
    'sub_recipe_factor',
    'takes_measured_weight',
]

MAX_SUB_RECIPE_DEPTH = 16
"""How many levels of sub-recipes scaling and resolution follow below the top recipe before giving up."""

MAX_SUB_RECIPE_NODES = 1000
"""How many recipes scaling and resolution follow in one tree, the top one and every sub-recipe use counted."""


# A counted result within this relative distance of a whole number is whole: 3 x (2/3) is 2.
_WHOLE_TOLERANCE = 1e-9


class ScalingError(ValueError):
    """Base class for errors scaling a recipe."""


class BadScaleError(InvalidFieldError):
    """The scale asked for (a factor, or a target yield) cannot be used; it names the parameter at fault."""


class NoYieldError(ScalingError):
    """Scaling to a target yield needs a recipe with a positive yield quantity."""


class IncompatibleYieldError(ScalingError):
    """The target yield's unit cannot be compared with the recipe's yield unit."""


class SubRecipeCycleError(ScalingError):
    """A recipe contains itself through its sub-recipes (saving refuses this; scaling double-checks)."""


class FlagTarget(StrEnum):
    """What a flag points at; its ``target_id`` is that line's, step's or recipe's id."""

    LINE = 'line'
    STEP = 'step'
    RECIPE = 'recipe'
    # One of the recipe's extra yields (#257): ``target_id`` is the recipe's id, ``index`` its place in the list.
    EXTRA_YIELD = 'extra_yield'


class FlagReason(StrEnum):
    """Why a scaled value needs a cook's review."""

    FRACTIONAL_COUNT = 'fractional_count'  # scaled, but e.g. 2.5 eggs, or on the recipe a yield of 2.5 layers
    LEAVENING = 'leavening'  # scaled, but leavening does not scale linearly
    UNREADABLE_RANGE = 'unreadable_range'  # scaled, but the typed range's low end is unreadable or above its high end
    TIN_SIZE = 'tin_size'  # unchanged: a bigger batch needs a bigger or another tin
    STEP_NEEDS_REVIEW = 'step_needs_review'  # unchanged: its times, heat or text amounts may not fit the new batch
    # On a sub-recipe line: no factor can be worked out from it (or it has no quantity, and its recipe is
    # scaled), so its sub-recipe is shown unscaled
    UNKNOWN_SUB_RECIPE_FACTOR = 'unknown_sub_recipe_factor'
    # On a line, or a step's output: the portions the method takes of it add up to more than the whole
    # (past 1%). Not about scaling, and flagged at any factor, unscaled too
    PORTION_OVERUSED = 'portion_overused'


@dataclass(frozen=True)
class ScalingFlag:
    """One value in a scaled recipe that a cook should review."""

    target: FlagTarget
    target_id: str
    reason: FlagReason
    index: int | None = None  # on an extra yield, its place in the recipe's extra yields; None otherwise


@dataclass(frozen=True)
class ScaleResult:
    """A scaled copy of a recipe, the factor used, and the flags in recipe order.

    The order is lines, yield, tin, each extra yield by index, then steps.
    """

    recipe: Recipe
    factor: float
    flags: tuple[ScalingFlag, ...]

    def flags_for(self, target_id: str) -> tuple[ScalingFlag, ...]:
        """The flags on one line, step or recipe (the recipe's extra yields included)."""
        return tuple(flag for flag in self.flags if flag.target_id == target_id)


def _require_positive_finite(value: float, what: str) -> None:
    if not (value > 0 and math.isfinite(value)):  # also rejects NaN
        raise ValueError(f'{what} must be positive and finite, got {value!r}')


def _in_range(value: float) -> float:
    """A scaled number, or ScalingError if it overflowed: infinity is not an amount anyone can weigh."""
    if not math.isfinite(value):
        raise ScalingError('a scaled amount is out of range: the factor is too large for this recipe')
    return value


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


def _is_share_of_yield(line: IngredientLine) -> bool:
    """A sub-recipe line in one of its sub-recipe's own free-text yield units: "6 cookies" of a 24-cookie batch."""
    if line.sub_recipe_id is None or line.unit is None:
        return False
    if line.sub_recipe_yield_unit is not None and (
        fold_unit(line.unit) == fold_unit(line.sub_recipe_yield_unit)
        or names_yield_unit(line.unit, line.sub_recipe_yield_unit)  # "1 batch" of 2 batches
    ):
        return True
    # "18 cupcakes" of a cake yielding 2 layers, or 18 cupcakes (#257).
    return any(fold_unit(line.unit) == fold_unit(unit) for _, unit in line.sub_recipe_extra_yields)


def _scale_line(
    line: IngredientLine, factor: float, leavening_ids: Collection[str]
) -> tuple[IngredientLine, list[ScalingFlag]]:
    if line.quantity is None:
        return line, []  # "to taste", "a pinch": no number, nothing to scale
    if asks_for_multiple(line):
        counted = False  # a multiple of a batch: 2.5x is two and a half batches, not a fractional count
    elif line.unit is None or not line.unit.strip():
        counted = True  # a bare number counts items: "3 lemons"
    else:
        try:
            counted = get_unit(line.unit).dimension is Dimension.COUNT
        except UnknownUnitError:
            # A share of the sub-recipe's batch ("6 cookies" of 24) is scaled (and flagged) in its own right;
            # any other free-text unit ("2 cans", "3 sprigs") is counted, so half a can is flagged.
            counted = not _is_share_of_yield(line)
    quantity = _in_range(line.quantity * factor)
    scaled_by = line.scaled_by * factor
    # Grams and millilitres are a fixed multiple of the line's quantity, so they scale with it.
    normalised = None if line.normalised_quantity is None else _in_range(line.normalised_quantity * factor)
    flags: list[ScalingFlag] = []
    if (range_flag := _range_or_count_flag(line, quantity, scaled_by, counted=counted)) is not None:
        flags.append(range_flag)
    if line.ingredient_id is not None and line.ingredient_id in leavening_ids:
        flags.append(ScalingFlag(FlagTarget.LINE, line.id, FlagReason.LEAVENING))
    # The typed text ("1 1/2 cups", "2-3") is kept; scaled_by records that it is now out of date.
    return replace(line, quantity=quantity, scaled_by=scaled_by, normalised_quantity=normalised), flags


def scale(recipe: Recipe, factor: float, *, leavening_ingredient_ids: Collection[str]) -> ScaleResult:
    """Scale a recipe by `factor`, returning a new recipe and flags; the input is not modified."""
    _require_positive_finite(factor, 'scale factor')
    if factor == 1:
        return ScaleResult(recipe, factor, ())
    flags: list[ScalingFlag] = []
    lines: list[IngredientLine] = []
    for line in recipe.lines:
        scaled, line_flags = _scale_line(line, factor, leavening_ingredient_ids)
        lines.append(scaled)
        flags.extend(line_flags)
    yield_quantity = _scaled(recipe.yield_quantity, factor)
    if yield_quantity is not None and _is_counted_yield(recipe.yield_unit) and not _is_whole(yield_quantity):
        flags.append(ScalingFlag(FlagTarget.RECIPE, recipe.id, FlagReason.FRACTIONAL_COUNT))
    if recipe.tin_size is not None:
        flags.append(ScalingFlag(FlagTarget.RECIPE, recipe.id, FlagReason.TIN_SIZE))
    extra_yields: list[ExtraYield] = []
    for index, extra in enumerate(recipe.extra_yields):
        # Each extra yield is the same batch in other terms, so it scales and is flagged as the main yield is.
        quantity = _in_range(extra.quantity * factor)
        extra_yields.append(replace(extra, quantity=quantity))
        if _is_counted_yield(extra.unit) and not _is_whole(quantity):
            flags.append(ScalingFlag(FlagTarget.EXTRA_YIELD, recipe.id, FlagReason.FRACTIONAL_COUNT, index))
        if extra.tin is not None:
            flags.append(ScalingFlag(FlagTarget.EXTRA_YIELD, recipe.id, FlagReason.TIN_SIZE, index))
    flags.extend(
        ScalingFlag(FlagTarget.STEP, step.id, FlagReason.STEP_NEEDS_REVIEW)
        for step in recipe.steps
        if says_time_heat_or_amount(step)
    )
    # Each line's own ratio, not the factor, so a step's amount of a line always moves exactly as the line did.
    ratios = {
        old.id: new.quantity / old.quantity
        for old, new in zip(recipe.lines, lines, strict=True)
        if old.quantity is not None and new.quantity is not None
    }
    steps = tuple(_scale_portions(step, ratios) for step in recipe.steps)
    scaled = replace(
        recipe,
        lines=tuple(lines),
        steps=steps,
        yield_quantity=yield_quantity,
        extra_yields=tuple(extra_yields),
        # Kept as the arithmetic gives them (12.5 servings): display rounds servings down, never up.
        servings_low=_scaled(recipe.servings_low, factor),
        servings_high=_scaled(recipe.servings_high, factor),
        measured_weight_g=_scaled(recipe.measured_weight_g, factor),
    )
    return ScaleResult(scaled, factor, tuple(flags))


def _scaled(value: float | None, factor: float) -> float | None:
    return None if value is None else _in_range(value * factor)


def _scale_portions(step: Step, ratios: dict[str, float]) -> Step:
    """The step with each amount it takes of a line scaled by that line's ratio; a fraction stays the same share."""
    if not any(portion.kind == 'amount' for _, portion in step.portions):
        return step
    portions = tuple(
        (input_id, Portion('amount', _in_range(portion.value * ratios.get(input_id, 1.0))))
        if portion.kind == 'amount'
        else (input_id, portion)
        for input_id, portion in step.portions
    )
    return replace(step, portions=portions)


def overuse_flags(recipe: Recipe) -> list[ScalingFlag]:
    """A flag on each line and step output whose portions add up to more than the whole."""
    lines, steps = overused_inputs(recipe)
    return [ScalingFlag(FlagTarget.LINE, line_id, FlagReason.PORTION_OVERUSED) for line_id in lines] + [
        ScalingFlag(FlagTarget.STEP, step_id, FlagReason.PORTION_OVERUSED) for step_id in steps
    ]


def _is_counted_yield(unit: str | None) -> bool:
    """A yield counted in items: a bare count, a count unit from the table ("pieces"), or free text ("layers").

    A unit the table does not know is taken as counted, the safe direction: at worst a non-whole
    weight or volume in an unlisted unit is flagged for review, never a fraction of a layer let through.
    """
    if unit is None or not unit.strip():
        return True  # a bare count, as on a line: "3" loaves
    try:
        return get_unit(unit).dimension is Dimension.COUNT
    except UnknownUnitError:
        return True


def targets_measured_weight(recipe: Recipe) -> bool:
    """Whether a target weight of this recipe is taken against its measured weight: it was weighed, and its yield
    is not a weight (one that is scales by the yield, as any target in its own dimension does)."""
    return recipe.measured_weight_g is not None and not is_weight_unit(recipe.yield_unit)


def is_weight_unit(unit: str | None) -> bool:
    """Whether `unit` is a weight from the unit table (g, kg, oz, lb, …); free text and None are not."""
    if unit is None or not unit.strip():
        return False
    try:
        return get_unit(unit).dimension is Dimension.MASS
    except UnknownUnitError:
        return False


def takes_measured_weight(unit: str | None, *, yield_unit: str | None, measured_weight_g: float | None) -> bool:
    """Whether an amount in `unit` is taken against a recipe's measured weight: a weight, of a recipe that was weighed
    and whose main yield is not one."""
    return measured_weight_g is not None and is_weight_unit(unit) and not is_weight_unit(yield_unit)


def _grams(amount: float, unit: str) -> float:
    """`amount` `unit`, a weight from the unit table, in grams."""
    return convert(Quantity(amount, get_unit(unit)), get_unit('g')).amount


def _free_text_key(unit: str) -> str:
    return ' '.join(unit.lower().split())


def fits_two_yields(
    unit: str | None,
    *,
    yield_quantity: float | None,
    yield_unit: str | None,
    measured_weight_g: float | None,
    extra_yields: Sequence[tuple[float, str]],
) -> bool:
    """Whether an amount in `unit` converts to two of a recipe's yields, or to an extra yield and the measured weight.

    Saving refuses such a recipe, but one from before a rule or a unit word may hold it ("24 cookies" beside "12
    cookie", "24 pieces" beside "12 pièces"). Which of the two a line takes can then change with an edit of the other.
    """
    if unit is None or is_multiple_unit(unit):
        return False
    fitting = sum(same_measure(unit, extra_unit) for _, extra_unit in extra_yields)
    if fitting and measured_weight_g is not None and is_weight_unit(unit):
        return True
    if yield_quantity is not None and yield_unit is not None:
        fitting += same_measure(unit, yield_unit)
    return fitting > 1


def _target_in_recipe_unit(recipe_unit: str, amount: float, unit: str, key: Callable[[str], str]) -> float:
    """Express the target amount in the recipe's yield unit, or raise IncompatibleYieldError.

    A free-text unit ("cookies") converts only to itself: units are one word when `key` gives them one key.
    """
    try:
        source, target = get_unit(unit), get_unit(recipe_unit)
    except UnknownUnitError:
        if key(unit) == key(recipe_unit):
            return amount
        raise IncompatibleYieldError(f'cannot scale a yield in {recipe_unit!r} to {unit!r}') from None
    try:
        # No density or weight per item: a yield has no single ingredient to supply them.
        return convert(Quantity(amount, source), target).amount
    except UnitError as error:
        raise IncompatibleYieldError(f'cannot scale a yield in {recipe_unit!r} to {unit!r}') from error


def _pairs(extra_yields: Sequence[ExtraYield]) -> tuple[tuple[float, str], ...]:
    return tuple((extra.quantity, extra.unit) for extra in extra_yields)


def _share_of_yields(
    amount: float,
    unit: str,
    yield_quantity: float | None,
    yield_unit: str | None,
    extra_yields: Sequence[tuple[float, str]],
) -> float:
    """`amount` `unit` as a share of the batch: against the main yield if it converts, else the first extra yield
    that does (#257). NoYieldError when there is no yield at all, IncompatibleYieldError when none converts.

    A free-text word is looked for as written first, then folded to its singular ("6 cookie" of 24 cookies). Saving
    refuses two yields in one word, but a recipe from before it folded them may hold "24 cookies" beside "12 cookie",
    and a line keeps taking the one it names.
    """
    yields = list(extra_yields)
    if yield_quantity is not None and yield_unit is not None and yield_quantity > 0:
        yields.insert(0, (yield_quantity, yield_unit))
    if not yields:
        raise NoYieldError('the recipe has no yield quantity to take an amount from')
    for key in (_free_text_key, fold_unit):
        for quantity, one_unit in yields:
            try:
                return _target_in_recipe_unit(one_unit, amount, unit, key) / quantity
            except IncompatibleYieldError:
                continue
    said = ' or '.join(repr(one_unit) for _, one_unit in yields)
    raise IncompatibleYieldError(f'cannot scale a yield in {said} to {unit!r} without guessing')


def scale_to_yield(
    recipe: Recipe, amount: float, unit: str | None = None, *, leavening_ingredient_ids: Collection[str]
) -> ScaleResult:
    """Scale a recipe so it yields `amount` `unit` (default: the recipe's own yield unit).

    A target weight of a recipe whose yield is not a weight is taken against its measured weight, as
    ``sub_recipe_factor`` takes a weight amount: 1800 g of a recipe weighed at 1200 g is 1.5 times it. Otherwise the
    target is taken against the main yield, or, when that cannot be converted to it, the first extra yield that can
    (36 cupcakes of a cake yielding 2 layers, or 18 cupcakes, is twice it).
    """
    _require_positive_finite(amount, 'target yield')
    measured = recipe.measured_weight_g
    if unit is not None and measured is not None and is_weight_unit(unit) and targets_measured_weight(recipe):
        factor = _grams(amount, unit) / measured
    elif unit is None:
        if recipe.yield_quantity is None or not recipe.yield_quantity > 0:
            raise NoYieldError(f'recipe {recipe.id!r} has no yield quantity to scale from')
        factor = amount / recipe.yield_quantity
    else:
        try:
            factor = _share_of_yields(
                amount, unit, recipe.yield_quantity, recipe.yield_unit, _pairs(recipe.extra_yields)
            )
        except NoYieldError:
            raise NoYieldError(f'recipe {recipe.id!r} has no yield quantity to scale from') from None
    # A target equal to the yield up to float error (250 ml as 1.0566882094325938 US cups) is no change.
    if math.isclose(factor, 1.0):
        factor = 1.0
    return scale(recipe, factor, leavening_ingredient_ids=leavening_ingredient_ids)


def scale_factor(
    recipe: Recipe,
    factor: float | None,
    yield_amount: float | None,
    yield_unit: str | None,
    *,
    leavening_ingredient_ids: Collection[str],
    at: tuple[str | int, ...] = (),
) -> float:
    """The factor asked for, or the one giving the target yield; BadScaleError, naming the parameter, for neither.

    `at` is where the parameters are in what was asked, such as ('recipes', 2) in a list of recipes.
    """
    if factor is not None and yield_amount is not None:
        raise BadScaleError((*at, 'yield_amount'), 'give a factor or a target yield, not both')
    if yield_unit is not None and yield_amount is None:
        raise BadScaleError((*at, 'yield_unit'), 'a yield unit needs a yield amount')
    if yield_amount is None:
        return factor or 1.0
    try:
        result = scale_to_yield(recipe, yield_amount, yield_unit, leavening_ingredient_ids=leavening_ingredient_ids)
    # ScalingError: no yield or an incompatible unit. A plain ValueError: the factor underflowed to 0
    # (yield_amount=5e-324), which the factor bound below would refuse anyway.
    except ValueError as error:
        raise BadScaleError((*at, 'yield_amount'), str(error)) from error
    if not MIN_SCALE_FACTOR <= result.factor <= MAX_SCALE_FACTOR:
        raise BadScaleError((*at, 'yield_amount'), f'the target is more than {MAX_SCALE_FACTOR:g} times off')
    return result.factor


def sub_recipe_factor(
    quantity: float,
    unit: str | None,
    *,
    yield_quantity: float | None,
    yield_unit: str | None,
    measured_weight_g: float | None = None,
    extra_yields: Sequence[tuple[float, str]] = (),
) -> float:
    """How many times a line of `quantity` `unit` takes a sub-recipe yielding `yield_quantity` `yield_unit`.

    A multiple (see ``recipe.takes_multiple``: unit 'x' or another spelling, or no unit at all, a bare
    "½" of a sub-recipe being half of it) is the factor itself and needs no yield. A multiple's word
    that is the yield's unit ("1 batch" of 2 batches) is a share of the yield instead. An amount
    ("400 g") is converted to the yield's unit and divided by the yield: NoYieldError if there is no yield quantity,
    IncompatibleYieldError if the units cannot be converted without guessing (grams of "24 cookies").

    A weight amount of a sub-recipe whose yield is not a weight ("2 layers", "1 l", or none) is divided
    by the sub-recipe's `measured_weight_g` instead, when it has one: 400 g of a sponge weighed at
    1200 g is a third of it. A weight yield is used first; a volume or count amount never uses the
    measured weight, which gives neither without a guess.

    An amount the main yield cannot be converted to is taken against the sub-recipe's `extra_yields`, (quantity,
    unit) pairs, the first that converts (#257): "3 cups" of a buttercream yielding 1 batch, or 6 cups, is half of it.
    """
    _require_positive_finite(quantity, 'sub-recipe quantity')
    if unit is None or takes_multiple(unit, yield_unit):
        return quantity  # a bare amount is always a multiple
    # takes_measured_weight holds only for a measured weight; checked again so the checker knows it is there.
    if measured_weight_g is not None and takes_measured_weight(
        unit, yield_unit=yield_unit, measured_weight_g=measured_weight_g
    ):
        return _grams(quantity, unit) / measured_weight_g
    if yield_quantity is not None and yield_quantity > 0 and names_yield_unit(unit, yield_unit):
        return quantity / yield_quantity  # "1 batch" of a recipe yielding 2 batches: half of it
    try:
        return _share_of_yields(quantity, unit, yield_quantity, yield_unit, extra_yields)
    except NoYieldError:
        raise NoYieldError('the sub-recipe has no yield quantity to take an amount from') from None


@dataclass(frozen=True)
class ScaledTree:
    """A recipe scaled with its sub-recipes: this level's recipe, factor and flags, and a node per sub-recipe line.

    ``factor`` is how many times this recipe is made, counted from the top; None when it cannot be
    worked out or its line has no quantity ("as needed"), and ``recipe`` is then exactly as stored.
    ``flags`` are this recipe's own, in recipe order (lines, yield, tin, each extra yield by index, steps).
    ``sub_recipes`` follow the sub-recipe lines in line order, each naming its line in ``line_id``
    (None only at the top), so a sub-recipe used twice appears twice. ``variant_id`` is the variant of the
    recipe shown and ``variant_name`` its name, None for the recipe itself.
    """

    line_id: str | None
    recipe: Recipe
    factor: float | None
    flags: tuple[ScalingFlag, ...]
    sub_recipes: tuple['ScaledTree', ...]
    variant_id: str | None = None
    variant_name: str | None = None


class RecipeNode(Protocol):
    """A recipe with its sub-recipes already found, one node per sub-recipe line: what ``scale_resolved`` scales.

    ``resolution.ResolvedTree`` is one; ``scale_tree`` builds a plain one from a loader.
    """

    @property
    def line_id(self) -> str | None: ...  # the parent's line asking for this recipe; None at the top

    @property
    def recipe(self) -> Recipe: ...

    @property
    def variant_id(self) -> str | None: ...

    @property
    def variant_name(self) -> str | None: ...

    @property
    def sub_recipes(self) -> Sequence['RecipeNode']: ...


class TreeWalk:
    """Guards one walk down a recipe tree: a cycle, more than MAX_SUB_RECIPE_DEPTH levels below the top, or more
    than MAX_SUB_RECIPE_NODES recipes in all is refused. Scaling and resolution share it, so they share the limits.
    """

    def __init__(self) -> None:
        self._count = 0

    def enter(self, recipe: Recipe, path: tuple[str, ...]) -> tuple[str, ...]:
        """Step into `recipe` below the recipes in `path` (ids, top first); return the path including it."""
        # Saving refuses cycles; checking again keeps a bad database (or a patch) from recursing without end.
        if recipe.id in path:
            raise SubRecipeCycleError(f'recipe {recipe.title!r} contains itself through its sub-recipes')
        if len(path) > MAX_SUB_RECIPE_DEPTH:
            raise ScalingError(f'sub-recipes are nested too deep (more than {MAX_SUB_RECIPE_DEPTH} levels)')
        # Without cycles a tree is still finite but can fan out: 10 levels of 2 lines each is 2047 recipes.
        self._count += 1
        if self._count > MAX_SUB_RECIPE_NODES:
            raise ScalingError(f'too many sub-recipes to follow (more than {MAX_SUB_RECIPE_NODES} in one tree)')
        return (*path, recipe.id)


@dataclass(frozen=True)
class _Loaded:
    line_id: str | None
    recipe: Recipe
    sub_recipes: tuple['_Loaded', ...]
    variant_id: str | None = None
    variant_name: str | None = None


def scale_tree(
    recipe: Recipe,
    factor: float,
    load: Callable[[str], Recipe],
    *,
    leavening_ingredient_ids: Collection[str],
) -> ScaledTree:
    """Scale a recipe by `factor`, and each sub-recipe by its parent's factor times its line's factor.

    `load` returns a sub-recipe by id (a mapping's ``__getitem__`` will do); whatever it raises for a
    missing one propagates. Sub-recipes are taken as stored: a line's variant is not applied (resolve
    the tree and use ``scale_resolved`` for that). Raises SubRecipeCycleError for a recipe that contains
    itself, and ScalingError for sub-recipes nested more than MAX_SUB_RECIPE_DEPTH levels deep, for more
    than MAX_SUB_RECIPE_NODES recipes in the tree, or for an amount or factor out of range.
    """
    _require_positive_finite(factor, 'scale factor')
    return scale_resolved(
        _load_tree(recipe, None, load, TreeWalk(), ()), factor, leavening_ingredient_ids=leavening_ingredient_ids
    )


def _load_tree(
    recipe: Recipe, line_id: str | None, load: Callable[[str], Recipe], walk: TreeWalk, path: tuple[str, ...]
) -> _Loaded:
    path = walk.enter(recipe, path)
    subs = tuple(
        _load_tree(load(line.sub_recipe_id), line.id, load, walk, path)
        for line in recipe.lines
        if line.sub_recipe_id is not None
    )
    return _Loaded(line_id, recipe, subs)


def scale_resolved(tree: RecipeNode, factor: float, *, leavening_ingredient_ids: Collection[str]) -> ScaledTree:
    """Scale a recipe tree whose sub-recipes are already found (``resolution.resolve``) as ``scale_tree`` scales.

    Each sub-recipe is scaled by its parent's factor times its line's factor, taken against the yield of
    the sub-recipe in the tree. Raises ScalingError for an amount or factor out of range.
    """
    _require_positive_finite(factor, 'scale factor')
    return _scale_node(tree, factor, leavening_ingredient_ids)


def _scale_node(node: RecipeNode, factor: float | None, leavening_ids: Collection[str]) -> ScaledTree:
    subs = {sub.line_id: sub for sub in node.sub_recipes}
    # A line's factor is taken against its sub-recipe as found, so the line carries that yield and weight too.
    lines = tuple(
        replace(
            line,
            sub_recipe_yield_quantity=subs[line.id].recipe.yield_quantity,
            sub_recipe_yield_unit=subs[line.id].recipe.yield_unit,
            sub_recipe_measured_weight_g=subs[line.id].recipe.measured_weight_g,
            sub_recipe_extra_yields=_pairs(subs[line.id].recipe.extra_yields),
        )
        if line.id in subs
        else line
        for line in node.recipe.lines
    )
    recipe = replace(node.recipe, lines=lines)
    if factor is None:
        scaled, flags = recipe, []  # size unknown: shown as stored; the line above it is already flagged
    else:
        result = scale(recipe, factor, leavening_ingredient_ids=leavening_ids)
        scaled, flags = result.recipe, list(result.flags)
    nodes: list[ScaledTree] = []
    for line in lines:
        if line.id not in subs:
            continue
        child_factor = None
        if factor is not None:
            line_factor = _line_factor(line)
            if line_factor is None:
                # "As needed" has no factor to lose: unscaled, its sub-recipe as stored is what the recipe says.
                if line.quantity is not None or factor != 1:
                    flags.append(ScalingFlag(FlagTarget.LINE, line.id, FlagReason.UNKNOWN_SUB_RECIPE_FACTOR))
            else:
                child_factor = factor * line_factor
                if not (child_factor > 0 and math.isfinite(child_factor)):
                    raise ScalingError(
                        f'the factor for sub-recipe {subs[line.id].recipe.title!r} is out of range ({child_factor!r})'
                    )
        nodes.append(_scale_node(subs[line.id], child_factor, leavening_ids))
    # On the recipe as resolved (a variant's own steps included), whatever the factor: over-use is wrong unscaled too.
    flags.extend(overuse_flags(recipe))
    return ScaledTree(
        node.line_id,
        scaled,
        factor,
        _in_recipe_order(flags, lines),
        tuple(nodes),
        node.variant_id,
        node.variant_name,
    )


def _line_factor(line: IngredientLine) -> float | None:
    """How many times the line takes its sub-recipe, or None when that cannot be worked out without guessing."""
    if line.quantity is None:
        return None  # "as needed": no amount, so no factor
    try:
        return sub_recipe_factor(
            line.quantity,
            line.unit,
            yield_quantity=line.sub_recipe_yield_quantity,
            yield_unit=line.sub_recipe_yield_unit,
            measured_weight_g=line.sub_recipe_measured_weight_g,
            extra_yields=line.sub_recipe_extra_yields,
        )
    except ValueError:  # ScalingError (no yield, unconvertible unit) or a quantity that is not positive
        return None


def _in_recipe_order(flags: list[ScalingFlag], lines: tuple[IngredientLine, ...]) -> tuple[ScalingFlag, ...]:
    """Lines in line order, then the yield and tin, then the extra yields in order, then steps, as ``scale`` orders
    them; stable within each."""
    position = {line.id: index for index, line in enumerate(lines)}
    rank = {FlagTarget.LINE: 0, FlagTarget.RECIPE: 1, FlagTarget.EXTRA_YIELD: 2, FlagTarget.STEP: 3}

    def key(flag: ScalingFlag) -> tuple[int, int]:
        if flag.target is FlagTarget.LINE:
            return rank[flag.target], position[flag.target_id]
        return rank[flag.target], flag.index or 0

    return tuple(sorted(flags, key=key))
