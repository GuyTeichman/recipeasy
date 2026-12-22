"""GET /api/recipes/{id}/view: a recipe as a cook should read it, scaled and in the chosen units.

Scaling, rounding and unit conversion all happen here, in the domain (`scale_tree`, `scale_to_yield`,
`display_line`, `display_quantity`), so a client shows the strings it gets and never re-implements
the rules. A sub-recipe line carries its sub-recipe, scaled to the share the line asks for and shown
the same way, so a client can open it in place without working out an amount itself.
"""

import math
import sqlite3
from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field

from recipeasy.api.auth import Reader
from recipeasy.api.deps import Connection
from recipeasy.api.derived_tags import DerivedTagsOut
from recipeasy.api.errors import CONFLICT, NOT_FOUND
from recipeasy.api.recipe_fields import REGION, Id
from recipeasy.api.recipe_responses import PortionKind, StepPhotoOut, photo_url_of, step_photos_out
from recipeasy.api.tags import TagOut
from recipeasy.domain.catalogue import Ingredient, MeasuredAs, Region, RegionKey
from recipeasy.domain.display import (
    DisplayNote,
    DisplayPreference,
    display_count_first,
    display_line,
    display_measured,
    display_multiple,
    display_quantity,
    display_servings,
    name_follows_count,
    typed_amount,
)
from recipeasy.domain.inflection import counted_name, line_name
from recipeasy.domain.portions import fraction_text, portion_share
from recipeasy.domain.recipe import IngredientLine, Portion, Recipe, asks_for_multiple
from recipeasy.domain.regions import infer_region
from recipeasy.domain.scaling import (
    FlagReason,
    FlagTarget,
    ScaledTree,
    ScalingError,
    scale_to_yield,
    targets_measured_weight,
)
from recipeasy.domain.translation import count_text, region_tag, translate_line
from recipeasy.domain.units import Quantity, UnknownUnitError, get_unit
from recipeasy.domain.variant import Variant
from recipeasy.repositories import catalogue as catalogue_repo
from recipeasy.repositories import recipes as repo
from recipeasy.repositories import resolution as resolution_repo
from recipeasy.repositories import resolved as resolved_repo
from recipeasy.repositories import settings as settings_repo

router = APIRouter(prefix='/api', tags=['recipes'])

# Far beyond any real kitchen batch; the bound keeps scaled amounts finite (1e308 x 10 is inf).
MAX_FACTOR = 1000.0
MIN_FACTOR = 1 / MAX_FACTOR


BAKER_UNITS = frozenset({DisplayPreference.METRIC_WEIGHT, DisplayPreference.IMPERIAL})
"""The units shown as a baker measures (`display_measured`): Metric (metric weight) and Imperial."""


class TranslationView(BaseModel):
    """A line in the cook's own eggs: show '≈ 3 medium eggs (150 g)', the original on hover or tap."""

    count: float = Field(
        description="A count of the kitchen region's items: whole for a recipe line, within 5 % of its grams; on a "
        'shopping list a total may be a half, or one decimal where no half is within 5 %'
    )
    count_text: str = Field(description="The count as read: '3', '1½', '1.8'")
    item_size: Literal['each', 's', 'm', 'l', 'xl']
    display_name: str = Field(description="The ingredient's name for this count ('eggs' after 3, 'egg' after 1)")
    weight_text: str = Field(description="The recipe's own weight, to show in brackets ('150 g'; in imperial '5.3 oz')")


class LineView(BaseModel):
    """An ingredient line ready to show: its amount as text, what it measures, and its scaling flags."""

    id: Id
    group_label: str | None
    text: str | None = Field(
        description="The amount and unit to show ('1½ cups', '3–4½ tbsp'); only the number when the name follows "
        "it ('3' of '3 large eggs'); null if unmeasured"
    )
    weight_text: str | None = Field(
        description='In metric weight or imperial, the weight to show in brackets after the name: of a line shown '
        "count first (an ingredient measured as a count, entered as a count: '3 large eggs (150 g)', in imperial "
        "'(5.3 oz)', `text` then holding the count), or in metric weight of a small amount shown as a spoon ('¾ tsp "
        "baking powder (3 g)'; imperial shows the spoon alone). Null for any other line"
    )
    quantity_text: str | None = Field(description="As typed; shown for an unmeasured line ('a pinch')")
    name: str | None = Field(description='The ingredient as the catalogue names it, or the sub-recipe title')
    display_name: str | None = Field(
        description="The name as the line shows it: plural after a count above 1 ('eggs'), lower case unless it "
        "is a proper name ('butter', 'Granny Smith apple'); a sub-recipe's title as it is"
    )
    ingredient_id: Id | None
    sub_recipe_id: Id | None
    item_size: Literal['each', 's', 'm', 'l', 'xl'] | None
    optional: bool
    prep_note: str | None
    note: DisplayNote | None = Field(description='Why the amount is not in the chosen units, or lost its range')
    region_tag: RegionKey | None = Field(
        description="The region a count's size means, set only when a kitchen region is set and differs from it: "
        "show it after the size ('2 extra large (US) Egg'). Null for grams, the kitchen's own eggs, or no kitchen"
    )
    translation: TranslationView | None = Field(
        description="Under metric weight or imperial with a kitchen region set: the line as the kitchen's own items, "
        'to show '
        'instead of `text` (the original, then shown on hover or tap). Null when it stays as entered'
    )
    flags: list[FlagReason]
    sub_recipe: 'SubRecipeView | None' = Field(
        description='On a sub-recipe line: that recipe at the share the line asks for; null on any other line'
    )


class PortionView(BaseModel):
    """How much of an input a step uses, ready to show: "½ of the jam (≈ 300 g)", "120 ml of the milk"."""

    kind: PortionKind
    value: float = Field(description="A fraction, or an amount in the line's own unit, scaled with it")
    text: str = Field(description="A fraction ('½', 'all'), or an amount in the chosen units ('120 ml')")
    display_name: str | None = Field(
        description="The input's name to show after the text: an amount's own ('1 egg'), a fraction's as its line "
        "shows it ('½ of the eggs'); null for a step's output"
    )
    amount_text: str | None = Field(
        description="For a fraction of a measured line: the amount it comes to, in the chosen units ('300 g'); "
        "null for a step's output, an unmeasured line, or a multiple of a sub-recipe"
    )
    weight_text: str | None = Field(
        description="In metric weight, the grams of an amount shown as a spoon (the amount's `text`, or a "
        "fraction's `amount_text`): '½ tsp' with '2 g'. Null otherwise",
    )


class StepView(BaseModel):
    """A method step as written, with its scaling flags."""

    id: Id
    text: str
    duration_s: int | None
    temperature: float | None
    temperature_unit: Literal['C', 'F'] | None
    input_line_ids: list[Id]
    input_step_ids: list[Id]
    portions: dict[str, PortionView] = Field(
        description="By input id (a line's or an earlier step's); an input not listed uses the whole"
    )
    photos: list[StepPhotoOut] = Field(description='In display order, as on the recipe')
    flags: list[FlagReason]


class ExtraYieldView(BaseModel):
    """One of a recipe's extra yields as shown: scaled with the recipe, with its own flags."""

    quantity: float = Field(description='Scaled')
    unit: str
    note: str | None = Field(description="What it is for: 'to frost'")
    tin: str | None = Field(description="The tin it is made in: 'muffin tin'")
    text: str = Field(description="The yield to show ('18 cupcakes', '1.5 l'), rounded as the main yield's")
    flags: list[FlagReason] = Field(
        description="'fractional_count' when a counted yield is no longer whole, 'tin_size' when its tin may not fit"
    )


class SubRecipeView(BaseModel):
    """A sub-recipe as its line asks for it: scaled by `factor`, its lines in the same units, with its own flags."""

    id: Id
    title: str
    factor: float | None = Field(
        description='How many times it is made, counted from the top recipe as viewed. Null when that cannot be '
        "worked out or its line has no quantity ('as needed'): it is then shown as stored"
    )
    factor_text: str | None = Field(description="The factor to show ('2×', '0.75×', '<0.01×'); null with no factor")
    has_flags: bool = Field(
        description='Whether anything in it, or in a sub-recipe below it, is flagged: a closed line can say so'
    )
    yield_text: str | None = Field(description="What this share makes ('1.8 kg', '12 cookies', a label); null if none")
    tin_size: str | None
    extra_yields: list[ExtraYieldView] = Field(description='What this share makes in other terms, in order')
    flags: list[FlagReason] = Field(description="Flags on the sub-recipe itself, such as 'tin_size'")
    lines: list[LineView]
    steps: list[StepView]


LineView.model_rebuild()  # its sub-recipe holds lines in turn


class RegionClueOut(BaseModel):
    """Something in a recipe's text that points to a region."""

    region: RegionKey
    text: str = Field(description="As a cook would say it: 'cups', '°F', 'grams', 'caster sugar'")
    weak: bool = Field(description='An ingredient name only one region uses, rather than a unit or a temperature')


class RegionSuggestionOut(BaseModel):
    """The region a recipe's text points to, worked out now, and why."""

    region: RegionKey | None = Field(description='Null when the clues disagree or there are none: never a default')
    clues: list[RegionClueOut] = Field(
        description='With a region, the clues it rests on; without one, every clue found, to say why'
    )


TARGETS_MEASURED_WEIGHT = (
    'Whether a target weight (`yield_amount` in a weight `yield_unit`) is taken against `measured_weight_g`: it '
    'was weighed and its yield is not a weight, by the unit table with every alias. False when never weighed, '
    'or when its yield is a weight, which scales by the yield instead'
)


class RecipeView(BaseModel):
    """A recipe scaled by `factor`, its lines shown in `units`, every scaling flag beside what it is about."""

    id: Id
    title: str
    aliases: list[str] = Field(
        description="Other names the recipe is known by, in order (#268); a variant's view has its base's"
    )
    description: str | None
    factor: float
    units: DisplayPreference
    yield_quantity: float | None = Field(description='Scaled')
    yield_unit: str | None
    yield_label: str | None
    yield_text: str | None = Field(description="The yield to show ('36 biscuits', '1.2 kg', a label); null if none")
    extra_yields: list[ExtraYieldView] = Field(
        description="The same batch in other terms, scaled, in order: 'or 18 cupcakes (muffin tin)'"
    )
    work_time_s: int | None
    total_time_s: int | None
    complexity: int | None
    tin_size: str | None = Field(description='The tin the main yield is made in')
    servings_low: float | None = Field(description='Scaled, as the arithmetic gives it; show `servings_text`')
    servings_high: float | None = Field(description='Scaled, as the arithmetic gives it; show `servings_text`')
    servings_text: str | None = Field(
        description="How many it serves, to show after 'Serves': whole servings rounded down ('12–15', '12', "
        "'up to 1', 'less than 1'); null if unknown"
    )
    measured_weight_g: float | None = Field(description='What the whole recipe weighs, scaled; null if not weighed')
    measured_weight_text: str | None = Field(description="The measured weight to show ('1.2 kg'); null if none")
    targets_measured_weight: bool = Field(description=TARGETS_MEASURED_WEIGHT)
    photo_url: str | None = Field(description='Where to GET the photo, as on the recipe; null when there is none')
    source: str | None
    notes: str | None
    region: RegionKey | None = Field(description=REGION)
    region_inferred: bool = Field(description='True when the app inferred `region`; false when the cook set it')
    region_suggestion: RegionSuggestionOut = Field(
        description="What the recipe's own lines and steps suggest its region is (a variant's: its base's), for "
        "a cook to confirm or set it; lines weighed by region have the note 'region_unknown' while it is null"
    )
    tags: list[TagOut]
    derived_tags: DerivedTagsOut | None = Field(
        description='Diet and allergen tags of the recipe (or variant) as resolved, unscaled; null when hidden '
        'because a patch in its tree needs review or the tree cannot be resolved'
    )
    flags: list[FlagReason] = Field(description="Flags on the recipe itself, such as 'tin_size'")
    lines: list[LineView]
    steps: list[StepView]


Factor = Annotated[float | None, Query(ge=MIN_FACTOR, le=MAX_FACTOR, allow_inf_nan=False)]
YieldAmount = Annotated[float | None, Query(gt=0, allow_inf_nan=False)]
IngredientOf = Callable[[str | None], Ingredient | None]


@router.get('/recipes/{recipe_id}/view', dependencies=[Reader], responses=NOT_FOUND | CONFLICT)
def view_recipe(
    conn: Connection,
    recipe_id: str,
    factor: Factor = None,
    yield_amount: YieldAmount = None,
    yield_unit: Annotated[str | None, Query(description="Default: the recipe's own yield unit")] = None,
    units: DisplayPreference = DisplayPreference.METRIC_WEIGHT,
) -> RecipeView:
    """Show a recipe scaled by `factor` or to a target yield (not both), its quantities in `units`.

    Each sub-recipe line carries its sub-recipe, scaled by its share. 409 if sub-recipes are nested
    too deep or too many to follow, or if a scaled amount is out of range.
    """
    return build_view(conn, repo.get_recipe(conn, recipe_id), None, factor, yield_amount, yield_unit, units)


def build_view(
    conn: sqlite3.Connection,
    recipe: Recipe,
    variant: Variant | None,
    factor: float | None,
    yield_amount: float | None,
    yield_unit: str | None,
    units: DisplayPreference,
) -> RecipeView:
    """The view of a stored recipe, or of its `variant` resolved, as `view_recipe` describes it; 409 on ScalingError."""
    # A patch (format v1) cannot change the yield, so the base's yield gives the factor for a variant too.
    top_factor = scale_factor(recipe, factor, yield_amount, yield_unit, catalogue_repo.leavening_ingredient_ids(conn))
    ingredients: dict[str, Ingredient] = {}

    def ingredient(ingredient_id: str | None) -> Ingredient | None:
        if ingredient_id is None:
            return None
        if ingredient_id not in ingredients:
            ingredients[ingredient_id] = catalogue_repo.get_ingredient(conn, ingredient_id)
        return ingredients[ingredient_id]

    try:
        tree = resolution_repo.scale_loaded(conn, recipe, top_factor, variant=variant)
    except ScalingError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    scaled = tree.recipe
    lines, steps, flags = _contents(tree, units, ingredient, settings_repo.kitchen_region(conn))
    extra_yields = extra_yield_views(tree)
    return RecipeView(
        id=scaled.id,
        title=scaled.title,
        aliases=list(scaled.aliases),
        description=scaled.description,
        factor=top_factor,
        units=units,
        yield_quantity=scaled.yield_quantity,
        yield_unit=scaled.yield_unit,
        yield_label=scaled.yield_label,
        yield_text=yield_text_of(scaled),
        extra_yields=extra_yields,
        work_time_s=scaled.work_time_s,
        total_time_s=scaled.total_time_s,
        complexity=scaled.complexity,
        tin_size=scaled.tin_size,
        servings_low=scaled.servings_low,
        servings_high=scaled.servings_high,
        servings_text=display_servings(scaled.servings_low, scaled.servings_high),
        measured_weight_g=scaled.measured_weight_g,
        measured_weight_text=_weight_text(scaled.measured_weight_g),
        targets_measured_weight=targets_measured_weight(scaled),
        photo_url=photo_url_of(scaled),
        source=scaled.source,
        notes=scaled.notes,
        # A variant has its base's region, and no patch changes it: the base's own text is what it comes from.
        region=recipe.region,
        region_inferred=recipe.region_inferred,
        region_suggestion=_region_suggestion(recipe),
        tags=[TagOut(id=t.id, name=t.name, kind=t.kind) for t in scaled.tags],
        derived_tags=DerivedTagsOut.from_domain(
            resolved_repo.derived_tags(conn, recipe.id, None if variant is None else variant.id)
        ),
        flags=flags,
        lines=lines,
        steps=steps,
    )


def _region_suggestion(recipe: Recipe) -> RegionSuggestionOut:
    found = infer_region(recipe.lines, recipe.steps, ())
    return RegionSuggestionOut(
        region=found.region,
        clues=[RegionClueOut(region=clue.region, text=clue.text, weak=clue.weak) for clue in found.clues],
    )


def _contents(
    tree: ScaledTree, units: DisplayPreference, ingredient: IngredientOf, kitchen: Region | None
) -> tuple[list[LineView], list[StepView], list[FlagReason]]:
    """One level of a scaled tree as shown: its lines (each sub-recipe in turn), its steps, its own flags.

    `kitchen` is the kitchen region, which counted eggs are translated into (each level in its own region).
    """
    reasons: dict[tuple[FlagTarget, str], list[FlagReason]] = {}
    for flag in tree.flags:
        reasons.setdefault((flag.target, flag.target_id), []).append(flag.reason)
    subs = {node.line_id: _sub_recipe_view(node, units, ingredient, kitchen) for node in tree.sub_recipes}
    lines = [
        _line_view(
            line,
            units,
            ingredient(line.ingredient_id),
            tree.recipe.region,
            kitchen,
            subs.get(line.id),
            reasons.get((FlagTarget.LINE, line.id), []),
        )
        for line in tree.recipe.lines
    ]
    by_id = {line.id: line for line in tree.recipe.lines}
    names = {line.id: line.display_name for line in lines}
    steps = [
        StepView(
            id=step.id,
            text=step.text,
            duration_s=step.duration_s,
            temperature=step.temperature,
            temperature_unit=step.temperature_unit,
            input_line_ids=list(step.input_line_ids),
            input_step_ids=list(step.input_step_ids),
            portions={
                input_id: _portion_view(
                    portion, by_id.get(input_id), names.get(input_id), units, ingredient, tree.recipe.region
                )
                for input_id, portion in step.portions
            },
            photos=step_photos_out(tree.recipe.id, step),
            flags=reasons.get((FlagTarget.STEP, step.id), []),
        )
        for step in tree.recipe.steps
    ]
    return lines, steps, reasons.get((FlagTarget.RECIPE, tree.recipe.id), [])


def extra_yield_views(tree: ScaledTree) -> list[ExtraYieldView]:
    """The extra yields of one level of a scaled tree as shown, each with its own flags."""
    reasons: dict[int, list[FlagReason]] = {}
    for flag in tree.flags:
        if flag.target is FlagTarget.EXTRA_YIELD and flag.index is not None:
            reasons.setdefault(flag.index, []).append(flag.reason)
    return [
        ExtraYieldView(
            quantity=extra.quantity,
            unit=extra.unit,
            note=extra.note,
            tin=extra.tin,
            text=_amount_text(extra.quantity, extra.unit),
            flags=reasons.get(index, []),
        )
        for index, extra in enumerate(tree.recipe.extra_yields)
    ]


def _sub_recipe_view(
    node: ScaledTree, units: DisplayPreference, ingredient: IngredientOf, kitchen: Region | None
) -> SubRecipeView:
    lines, steps, flags = _contents(node, units, ingredient, kitchen)
    extra_yields = extra_yield_views(node)
    flagged = (
        bool(flags)
        or any(extra.flags for extra in extra_yields)
        or any(line.flags or (line.sub_recipe is not None and line.sub_recipe.has_flags) for line in lines)
        or any(step.flags for step in steps)
    )
    return SubRecipeView(
        id=node.recipe.id,
        title=node.recipe.title,
        factor=node.factor,
        factor_text=None if node.factor is None else display_multiple(node.factor).text,
        has_flags=flagged,
        yield_text=yield_text_of(node.recipe),
        tin_size=node.recipe.tin_size,
        extra_yields=extra_yields,
        flags=flags,
        lines=lines,
        steps=steps,
    )


def scale_factor(
    recipe: Recipe,
    factor: float | None,
    yield_amount: float | None,
    yield_unit: str | None,
    leaveners: Collection[str],
    at: tuple[str | int, ...] = ('query',),
) -> float:
    """The factor asked for, or the one giving the target yield; a bad combination is a 422 naming the parameter.

    `at` is where the parameters are in the request: the query, or a body entry such as ('body', 'recipes', 2).
    """
    if factor is not None and yield_amount is not None:
        raise _invalid((*at, 'yield_amount'), 'give a factor or a target yield, not both')
    if yield_unit is not None and yield_amount is None:
        raise _invalid((*at, 'yield_unit'), 'a yield unit needs a yield amount')
    if yield_amount is None:
        return factor or 1.0
    try:
        result = scale_to_yield(recipe, yield_amount, yield_unit, leavening_ingredient_ids=leaveners)
    # ScalingError: no yield or an incompatible unit. A plain ValueError: the factor underflowed to 0
    # (yield_amount=5e-324), which the factor bound below would refuse anyway.
    except ValueError as error:
        raise _invalid((*at, 'yield_amount'), str(error)) from error
    if not MIN_FACTOR <= result.factor <= MAX_FACTOR:
        raise _invalid((*at, 'yield_amount'), f'the target is more than {MAX_FACTOR:g} times off')
    return result.factor


def _portion_view(
    portion: Portion,
    line: IngredientLine | None,
    line_display_name: str | None,
    units: DisplayPreference,
    ingredient: IngredientOf,
    region: Region | None,
) -> PortionView:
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
        return PortionView(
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
    return PortionView(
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
    line: IngredientLine, ingredient: Ingredient | None, sub_recipe: SubRecipeView | None, count: float | None
) -> str | None:
    """The name as the line shows it: inflected for `count` when it follows one, lower case unless a proper name."""
    if line.ingredient_id is None:
        return sub_recipe and sub_recipe.title  # a title is the cook's own words: shown as written
    name = ingredient.name if ingredient is not None else line.ingredient_name
    if name is None:
        return None
    if count is None:
        return line_name(name)
    return counted_name(name, None if ingredient is None else ingredient.plural_name, count)


def _line_view(
    line: IngredientLine,
    units: DisplayPreference,
    ingredient: Ingredient | None,
    region: Region | None,
    kitchen: Region | None,
    sub_recipe: SubRecipeView | None,
    flags: list[FlagReason],
) -> LineView:
    amount = line_amount(line, units, ingredient, region)
    tag = None if ingredient is None else region_tag(line, ingredient, region, kitchen)
    return LineView(
        id=line.id,
        group_label=line.group_label,
        text=amount.text,
        weight_text=amount.weight_text,
        quantity_text=line.quantity_text,
        name=line.ingredient_name if line.ingredient_id is not None else (sub_recipe and sub_recipe.title),
        display_name=_display_name(line, ingredient, sub_recipe, amount.count),
        ingredient_id=line.ingredient_id,
        sub_recipe_id=line.sub_recipe_id,
        item_size=line.item_size,
        optional=line.optional,
        prep_note=line.prep_note,
        note=amount.note,
        region_tag=tag,
        translation=translation_view(line, units, ingredient, region, kitchen, amount.text, amount.weight_text),
        flags=flags,
        sub_recipe=sub_recipe,
    )


def translation_view(
    line: IngredientLine,
    units: DisplayPreference,
    ingredient: Ingredient | None,
    region: Region | None,
    kitchen: Region | None,
    text: str | None,
    weight_text: str | None,
) -> TranslationView | None:
    """The line in the kitchen's own eggs, under metric weight or imperial; its weight is the one already shown."""
    if units not in BAKER_UNITS or ingredient is None:
        return None
    found = translate_line(line, ingredient, region, kitchen)
    # The recipe's grams: beside the count of a counted line, or the amount itself of a line in grams.
    grams = weight_text or text
    if found is None or grams is None:
        return None
    name = counted_name(ingredient.name, ingredient.plural_name, found.count)
    return TranslationView(
        count=found.count,
        count_text=count_text(found.count),
        item_size=found.size.value,
        display_name=name,
        weight_text=grams,
    )


def yield_text_of(recipe: Recipe) -> str | None:
    """The yield to show: a known unit is rounded like any quantity, a free-text one to 0.01."""
    if recipe.yield_quantity is None or recipe.yield_unit is None:
        return recipe.yield_label
    return _amount_text(recipe.yield_quantity, recipe.yield_unit)


def _amount_text(quantity: float, unit_name: str) -> str:
    try:
        unit = get_unit(unit_name)
    except UnknownUnitError:
        # "31.25 biscuits" says what the arithmetic gives; rounding it to 31 would hide that.
        return f'{_number(quantity)} {unit_name}'
    # As entered: a yield has no single ingredient whose density could convert it.
    return display_quantity(Quantity(quantity, unit), DisplayPreference.AS_ENTERED).text


def _weight_text(grams: float | None) -> str | None:
    """A measured weight rounded like any weight ('950 g', '1.2 kg'); None when the recipe was not weighed."""
    if grams is None:
        return None
    return display_quantity(Quantity(grams, get_unit('g')), DisplayPreference.AS_ENTERED).text


def _number(value: float | None) -> str:
    """'36', '31.25': at most two decimals, no trailing zeros."""
    if value is None or not math.isfinite(value):
        return ''
    return f'{value:.2f}'.rstrip('0').rstrip('.')


def _invalid(loc: tuple[str | int, ...], message: str) -> RequestValidationError:
    """A 422 in FastAPI's own validation-error shape, pointing at the parameter at `loc`."""
    return RequestValidationError([{'type': 'value_error', 'loc': loc, 'msg': message}])
