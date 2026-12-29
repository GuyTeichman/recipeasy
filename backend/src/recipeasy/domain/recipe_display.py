"""The recipe view: what a cook reads of a scaled recipe, worked out from its tree.

Pure: `shown_recipe` takes a scaled tree (`scaling.scale_resolved`), the chosen units and what the catalogue and the
settings say, and returns every line, step and yield as text to show, with its flags. Rounding and unit conversion
are `domain.display`'s; this decides what goes beside what: the count first or the weight, the name's form, the
kitchen's own eggs. The shopping list shows its totals by the same rules (`line_amount`).
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from recipeasy.domain.catalogue import Ingredient, ItemSize, MeasuredAs, Region
from recipeasy.domain.display import (
    DisplayNote,
    DisplayPreference,
    display_count_first,
    display_line,
    display_measured,
    display_multiple,
    display_quantity,
    display_servings,
    display_yield,
    name_follows_count,
    number_text,
    typed_amount,
)
from recipeasy.domain.inflection import counted_name, line_name
from recipeasy.domain.portions import fraction_text, portion_share
from recipeasy.domain.recipe import (
    ExtraYield,
    IngredientLine,
    Portion,
    PortionKind,
    Recipe,
    Step,
    asks_for_multiple,
)
from recipeasy.domain.scaling import FlagReason, FlagTarget, ScaledTree
from recipeasy.domain.temperatures import Scale, show_step, temperature_scale
from recipeasy.domain.translation import Translation, count_text, region_tag, translate_line
from recipeasy.domain.units import Quantity, UnknownUnitError, get_unit
from recipeasy.domain.variant import sub_recipe_name

__all__ = [
    'BAKER_UNITS',
    'IngredientOf',
    'LineAmount',
    'ShownContents',
    'ShownExtraYield',
    'ShownLine',
    'ShownPortion',
    'ShownRecipe',
    'ShownStep',
    'ShownSubRecipe',
    'ShownTranslation',
    'detail_lines',
    'line_amount',
    'shown_contents',
    'shown_recipe',
    'shown_translation',
    'yield_text_of',
]

BAKER_UNITS = frozenset({DisplayPreference.METRIC_WEIGHT, DisplayPreference.IMPERIAL})
"""The units shown as a baker measures (`display_measured`): Metric (metric weight) and Imperial."""

IngredientOf = Callable[[str | None], Ingredient | None]


@dataclass(frozen=True)
class ShownTranslation:
    """A line or a total in the cook's own eggs: '≈ 3 medium eggs (150 g)'."""

    count: float
    count_text: str
    item_size: ItemSize
    display_name: str  # the ingredient's name for this count
    weight_text: str  # the recipe's own weight


@dataclass(frozen=True)
class ShownLine:
    """An ingredient line ready to show: the scaled line, its amount as text, and what goes beside it."""

    line: IngredientLine
    text: str | None  # the number alone when the name follows it; None if unmeasured
    weight_text: str | None  # in brackets after the name
    name: str | None  # as the catalogue has it, or the sub-recipe's title
    # As the line shows it: 'eggs' after 3, lower case unless a proper name; 'Ganache (Vegan)' for a variant
    display_name: str | None
    note: DisplayNote | None  # why the amount is not in the chosen units, or lost its range
    region_tag: Region | None  # the region a count's size means, when not the kitchen's
    translation: ShownTranslation | None
    flags: tuple[FlagReason, ...]
    sub_recipe: 'ShownSubRecipe | None'  # at the share the line asks for


@dataclass(frozen=True)
class ShownPortion:
    """How much of an input a step uses, ready to show: '½ of the jam (≈ 300 g)', '120 ml of the milk'."""

    kind: PortionKind
    value: float
    text: str
    display_name: str | None  # None for a step's output
    amount_text: str | None  # what a fraction of a measured line comes to
    weight_text: str | None  # the grams of an amount shown as a spoon


@dataclass(frozen=True)
class ShownStep:
    """A method step, its temperatures in the chosen units, its portions by input id, and its flags."""

    step: Step  # as written
    text: str
    temperature: float | None
    temperature_unit: Scale | None
    portions: dict[str, ShownPortion]
    flags: tuple[FlagReason, ...]


@dataclass(frozen=True)
class ShownExtraYield:
    """An extra yield, scaled, as text, with its own flags."""

    extra: ExtraYield
    text: str
    flags: tuple[FlagReason, ...]


@dataclass(frozen=True)
class ShownContents:
    """One level of a scaled tree as shown: its lines (each sub-recipe in turn), its steps, its yields, its flags."""

    lines: tuple[ShownLine, ...]
    steps: tuple[ShownStep, ...]
    yield_text: str | None
    extra_yields: tuple[ShownExtraYield, ...]
    flags: tuple[FlagReason, ...]  # on the recipe itself


@dataclass(frozen=True)
class ShownSubRecipe:
    """A sub-recipe as its line asks for it, scaled by `factor`: None when unknown, and then shown as stored."""

    recipe: Recipe
    variant_id: str | None  # the variant of it the line uses; None for the recipe itself
    variant_name: str | None
    factor: float | None
    factor_text: str | None
    has_flags: bool  # on anything in it, or in a sub-recipe below it
    contents: ShownContents


@dataclass(frozen=True)
class ShownRecipe:
    """A recipe as its page shows it: the scaled recipe, and the text and flags worked out from it."""

    recipe: Recipe
    servings_text: str | None
    measured_weight_text: str | None
    contents: ShownContents


def shown_recipe(
    tree: ScaledTree, units: DisplayPreference, ingredient: IngredientOf, kitchen: Region | None
) -> ShownRecipe:
    """A scaled tree as its page shows it in `units`; `ingredient` looks one up by id.

    `kitchen` is the kitchen region, which counted eggs are translated into (each level in its own region).
    """
    scaled = tree.recipe
    return ShownRecipe(
        recipe=scaled,
        servings_text=display_servings(scaled.servings_low, scaled.servings_high),
        measured_weight_text=_weight_text(scaled.measured_weight_g),
        contents=shown_contents(tree, units, ingredient, kitchen),
    )


def shown_contents(
    tree: ScaledTree, units: DisplayPreference, ingredient: IngredientOf, kitchen: Region | None
) -> ShownContents:
    """One level of a scaled tree as shown: the sub-recipes on its lines shown the same way, each in its own region."""
    reasons: dict[tuple[FlagTarget, str], list[FlagReason]] = {}
    for flag in tree.flags:
        reasons.setdefault((flag.target, flag.target_id), []).append(flag.reason)
    subs = {node.line_id: _shown_sub_recipe(node, units, ingredient, kitchen) for node in tree.sub_recipes}
    lines = tuple(
        _shown_line(
            line,
            units,
            ingredient(line.ingredient_id),
            tree.recipe.region,
            kitchen,
            subs.get(line.id),
            tuple(reasons.get((FlagTarget.LINE, line.id), ())),
        )
        for line in tree.recipe.lines
    )
    by_id = {line.id: line for line in tree.recipe.lines}
    names = {shown.line.id: shown.display_name for shown in lines}
    scale = temperature_scale(units)
    steps = tuple(
        _shown_step(
            step,
            scale,
            {
                input_id: _shown_portion(
                    portion, by_id.get(input_id), names.get(input_id), units, ingredient, tree.recipe.region
                )
                for input_id, portion in step.portions
            },
            tuple(reasons.get((FlagTarget.STEP, step.id), ())),
        )
        for step in tree.recipe.steps
    )
    return ShownContents(
        lines=lines,
        steps=steps,
        yield_text=yield_text_of(tree.recipe),
        extra_yields=_shown_extra_yields(tree),
        flags=tuple(reasons.get((FlagTarget.RECIPE, tree.recipe.id), ())),
    )


def _shown_step(
    step: Step, scale: Scale | None, portions: dict[str, ShownPortion], flags: tuple[FlagReason, ...]
) -> ShownStep:
    """A step with the temperatures of its text and its field in `scale` (as written when None)."""
    shown = show_step(step.text, step.temperature, step.temperature_unit, scale)
    return ShownStep(
        step=step,
        text=shown.text,
        temperature=shown.temperature,
        temperature_unit=shown.unit,
        portions=portions,
        flags=flags,
    )


def _shown_extra_yields(tree: ScaledTree) -> tuple[ShownExtraYield, ...]:
    """The extra yields of one level of a scaled tree as shown, each with its own flags."""
    reasons: dict[int, list[FlagReason]] = {}
    for flag in tree.flags:
        if flag.target is FlagTarget.EXTRA_YIELD and flag.index is not None:
            reasons.setdefault(flag.index, []).append(flag.reason)
    return tuple(
        ShownExtraYield(
            extra=extra,
            text=display_yield(extra.quantity, extra.unit),
            flags=tuple(reasons.get(index, ())),
        )
        for index, extra in enumerate(tree.recipe.extra_yields)
    )


def _shown_sub_recipe(
    node: ScaledTree, units: DisplayPreference, ingredient: IngredientOf, kitchen: Region | None
) -> ShownSubRecipe:
    contents = shown_contents(node, units, ingredient, kitchen)
    flagged = (
        bool(contents.flags)
        or any(extra.flags for extra in contents.extra_yields)
        or any(line.flags or (line.sub_recipe is not None and line.sub_recipe.has_flags) for line in contents.lines)
        or any(step.flags for step in contents.steps)
    )
    return ShownSubRecipe(
        recipe=node.recipe,
        variant_id=node.variant_id,
        variant_name=node.variant_name,
        factor=node.factor,
        factor_text=None if node.factor is None else display_multiple(node.factor).text,
        has_flags=flagged,
        contents=contents,
    )


def _shown_portion(
    portion: Portion,
    line: IngredientLine | None,
    line_display_name: str | None,
    units: DisplayPreference,
    ingredient: IngredientOf,
    region: Region | None,
) -> ShownPortion:
    """A portion of `line` (as scaled), or of an earlier step's output when `line` is None, as shown.

    `line_display_name` is the line's name as the line shows it, which a fraction of it repeats.
    """
    share = None if line is None else portion_share(line, portion)
    found = None if share is None else ingredient(share.ingredient_id)
    # An amount is followed by its name; a fraction's amount stands alone in brackets, so it keeps its unit's word.
    named = portion.kind == 'amount'
    amount = LineAmount(None) if share is None else _amount(share, units, found, region, named=named)
    if portion.kind == 'amount':
        name = _display_name(share, found, None, amount.count) if share is not None else None
        return ShownPortion(
            kind='amount',
            value=portion.value,
            text=amount.text or '',
            display_name=name,
            amount_text=None,
            weight_text=amount.weight_text,
        )
    # "½ of the filling (≈ 1×)" says nothing a cook can measure, so a multiple's share gets no amount.
    if line is not None and asks_for_multiple(line):
        amount = LineAmount(None)
    text = 'all' if fraction_text(portion.value) == '1' else fraction_text(portion.value)
    return ShownPortion(
        kind='fraction',
        value=portion.value,
        text=text,
        display_name=line_display_name,
        amount_text=amount.text,
        weight_text=amount.weight_text,
    )


@dataclass(frozen=True)
class LineAmount:
    """A line's amount as shown (`line_amount`), with what goes beside it."""

    text: str | None  # None when unmeasured
    note: DisplayNote | None = None  # why it is not in the chosen units, or lost its range
    weight_text: str | None = None  # its weight, after the name: of a count shown first, or (metric) of a spoon
    count: float | None = None  # the count the name follows, when it follows the amount directly
    small: bool = False  # in metric weight or imperial, under 1 tbsp: shown as a spoon where one fits


def _amount(
    line: IngredientLine,
    units: DisplayPreference,
    ingredient: Ingredient | None,
    region: Region | None,
    *,
    named: bool = True,
    spoons: bool = True,
) -> LineAmount:
    """The line's amount as shown in `units`, why it is not in them if it is not, and the count its name follows.

    The amount is None if unmeasured. The count is set only when the name follows the amount directly
    (`name_follows_count`) and `named` says the name will follow: the amount is then the number alone.
    `region` is the region of the recipe the line is in: a sub-recipe's lines are weighed in its own.
    In metric weight and imperial it is shown as a baker measures it (`display_measured`): poured, weighed, or a
    small amount as a spoon (in metric with its grams beside it), unless `spoons` is False.
    """
    density = ingredient.density_g_per_ml if ingredient is not None else None
    weight = ingredient.weight_per_item(line.item_size, region) if ingredient is not None else None
    unknown = ingredient.unknown_weight_reason(line.item_size, region) if ingredient is not None else None
    grams, small = None, False
    try:
        if units in BAKER_UNITS:
            measured_as = ingredient.measured_as if ingredient is not None else MeasuredAs.WEIGH
            measured = display_measured(
                line,
                measured_as,
                density=density,
                weight_per_item=weight,
                weight_unknown=unknown,
                spoons=spoons,
                preference=units,
            )
            shown = None if measured is None else measured.shown
            if measured is not None:
                grams, small = measured.weight, measured.small
        else:
            shown = display_line(line, units, density=density, weight_per_item=weight, weight_unknown=unknown)
    except UnknownUnitError:
        # A free-text unit ("sprigs") at scaled_by 1: its quantity is the typed one, so the typed text is current.
        # The text may already name the unit ("2 sprigs"): it is then not named twice (#148).
        return LineAmount(typed_amount(line.quantity_text or _number(line.quantity), line.unit, line.quantity))
    if shown is None:
        return LineAmount(None)
    weight_text = None if grams is None else grams.text
    follows = None if ingredient is None or not named else name_follows_count(shown, ingredient.name)
    if follows is None:
        return LineAmount(shown.text, shown.note, weight_text, small=small)
    return LineAmount(follows[0].text, shown.note, weight_text, follows[1], small)


def line_amount(
    line: IngredientLine,
    units: DisplayPreference,
    ingredient: Ingredient | None,
    region: Region | None,
    *,
    spoons: bool = True,
) -> LineAmount:
    """A line's amount as `_amount` gives it, or count first with its weight (eggs, in metric weight or imperial)."""
    if units in BAKER_UNITS and ingredient is not None and ingredient.display_as_count:
        count_first = display_count_first(
            line, weight_per_item=ingredient.weight_per_item(line.item_size, region), preference=units
        )
        if count_first is not None:
            count, weight = count_first.count, count_first.weight.text
            named = name_follows_count(count, ingredient.name)
            if named is None:
                return LineAmount(count.text, count.note, weight)
            return LineAmount(named[0].text, count.note, weight, named[1])
    return _amount(line, units, ingredient, region, spoons=spoons)


def _display_name(
    line: IngredientLine, ingredient: Ingredient | None, sub_recipe: ShownSubRecipe | None, count: float | None
) -> str | None:
    """The name as the line shows it: inflected for `count` when it follows one, lower case unless a proper name."""
    if line.ingredient_id is None:
        # A title, and a variant's name, are the cook's own words: shown as written.
        return sub_recipe and sub_recipe_name(sub_recipe.recipe.title, sub_recipe.variant_name)
    name = ingredient.name if ingredient is not None else line.ingredient_name
    if name is None:
        return None
    if count is None:
        return line_name(name)
    return counted_name(name, None if ingredient is None else ingredient.plural_name, count)


def _shown_line(
    line: IngredientLine,
    units: DisplayPreference,
    ingredient: Ingredient | None,
    region: Region | None,
    kitchen: Region | None,
    sub_recipe: ShownSubRecipe | None,
    flags: tuple[FlagReason, ...],
) -> ShownLine:
    amount = line_amount(line, units, ingredient, region)
    tag = None if ingredient is None else region_tag(line, ingredient, region, kitchen)
    return ShownLine(
        line=line,
        text=amount.text,
        weight_text=amount.weight_text,
        name=line.ingredient_name if line.ingredient_id is not None else (sub_recipe and sub_recipe.recipe.title),
        display_name=_display_name(line, ingredient, sub_recipe, amount.count),
        note=amount.note,
        region_tag=tag,
        translation=_translation(line, units, ingredient, region, kitchen, amount.text, amount.weight_text),
        flags=flags,
        sub_recipe=sub_recipe,
    )


def _translation(
    line: IngredientLine,
    units: DisplayPreference,
    ingredient: Ingredient | None,
    region: Region | None,
    kitchen: Region | None,
    text: str | None,
    weight_text: str | None,
) -> ShownTranslation | None:
    """The line in the kitchen's own eggs, under metric weight or imperial; its weight is the one already shown."""
    if units not in BAKER_UNITS or ingredient is None:
        return None
    found = translate_line(line, ingredient, region, kitchen)
    # The recipe's grams: beside the count of a counted line, or the amount itself of a line in grams.
    grams = weight_text or text
    if found is None or grams is None:
        return None
    return shown_translation(found, ingredient, grams)


def shown_translation(found: Translation, ingredient: Ingredient, grams: str) -> ShownTranslation:
    """A translated count as shown, named for its own count (#124: '1½ eggs', '½ egg'), beside `grams`."""
    return ShownTranslation(
        count=found.count,
        count_text=count_text(found.count),
        item_size=found.size,
        display_name=counted_name(ingredient.name, ingredient.plural_name, found.count),
        weight_text=grams,
    )


def yield_text_of(recipe: Recipe) -> str | None:
    """The yield to show: a known unit is rounded like any quantity, a free-text one to 0.01."""
    if recipe.yield_quantity is None or recipe.yield_unit is None:
        return recipe.yield_label
    return display_yield(recipe.yield_quantity, recipe.yield_unit)


def detail_lines(detail: str, value: Any) -> tuple[str, ...]:
    """An own detail's value (#287 Q4), in `base_was`'s JSON shape, as the recipe page shows it, unscaled: a text as
    it is (a blank one as none), the main yield as `display_yield` writes it ('1.5 l') or its label, each extra yield
    with what it is for and its tin beside it ('1.5 l (to fill; loaf tin)', as the page's `yieldWithAside`). None is
    ()."""
    if value is None:
        return ()
    if detail == 'main_yield':
        quantity, unit, label = value['quantity'], value['unit'], value['label']
        if quantity is None or unit is None:
            return () if label is None else (label,)
        return (display_yield(quantity, unit),)
    if detail == 'extra_yields':
        return tuple(
            _with_aside(display_yield(extra['quantity'], extra['unit']), extra.get('note'), extra.get('tin'))
            for extra in value
        )
    return (value,) if value.strip() else ()


def _with_aside(text: str, *aside: str | None) -> str:
    """'18 cupcakes (to frost; muffin tin)': the parts given, blank ones left out."""
    said = '; '.join(part for part in aside if part and part.strip())
    return f'{text} ({said})' if said else text


def _weight_text(grams: float | None) -> str | None:
    """A measured weight rounded like any weight ('950 g', '1.2 kg'); None when the recipe was not weighed."""
    if grams is None:
        return None
    return display_quantity(Quantity(grams, get_unit('g')), DisplayPreference.AS_ENTERED).text


def _number(value: float | None) -> str:
    """'36', '31.25': at most two decimals, no trailing zeros."""
    if value is None or not math.isfinite(value):
        return ''
    return number_text(value)
