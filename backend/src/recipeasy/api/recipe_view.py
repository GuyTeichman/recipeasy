"""GET /api/recipes/{id}/view: a recipe as a cook should read it, scaled and in the chosen units.

Scaling, rounding and unit conversion all happen in the domain (`scaling`, `recipe_display`), so a client
shows the strings it gets and never re-implements the rules; this only asks for the page
(`services.recipe_view`) and describes it. A sub-recipe line carries its sub-recipe, scaled to the share
the line asks for and shown the same way, so a client can open it in place without working out an amount
itself.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field

from recipeasy.api.auth import Reader
from recipeasy.api.deps import Connection
from recipeasy.api.derived_tags import DerivedTagsOut
from recipeasy.api.errors import CONFLICT, NOT_FOUND
from recipeasy.api.recipe_fields import REGION, Id, region_key
from recipeasy.api.recipe_responses import PortionKind, StepPhotoOut, photo_url_of, step_photos_out
from recipeasy.api.tags import TagOut
from recipeasy.domain.catalogue import RegionKey
from recipeasy.domain.display import DisplayNote, DisplayPreference
from recipeasy.domain.limits import MAX_SCALE_FACTOR, MIN_SCALE_FACTOR
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.recipe_display import (
    ShownExtraYield,
    ShownLine,
    ShownPortion,
    ShownStep,
    ShownSubRecipe,
    ShownTranslation,
)
from recipeasy.domain.regions import RegionInference
from recipeasy.domain.scaling import BadScaleError, FlagReason, targets_measured_weight
from recipeasy.domain.variant import Variant
from recipeasy.repositories import recipes as repo
from recipeasy.services import recipe_view as service

router = APIRouter(prefix='/api', tags=['recipes'])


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

    @classmethod
    def from_domain(cls, shown: ShownTranslation | None) -> 'TranslationView | None':
        """Describe a translated count; None stays None."""
        if shown is None:
            return None
        return cls(
            count=shown.count,
            count_text=shown.count_text,
            item_size=shown.item_size.value,
            display_name=shown.display_name,
            weight_text=shown.weight_text,
        )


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
        "is a proper name ('butter', 'Granny Smith apple'); a sub-recipe's title as it is, with the variant the line "
        "uses in brackets: 'Ganache (Vegan ganache)'"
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

    @classmethod
    def from_domain(cls, shown: ShownLine) -> 'LineView':
        """Describe a line as shown, its sub-recipe in turn."""
        line = shown.line
        return cls(
            id=line.id,
            group_label=line.group_label,
            text=shown.text,
            weight_text=shown.weight_text,
            quantity_text=line.quantity_text,
            name=shown.name,
            display_name=shown.display_name,
            ingredient_id=line.ingredient_id,
            sub_recipe_id=line.sub_recipe_id,
            item_size=None if line.item_size is None else line.item_size.value,
            optional=line.optional,
            prep_note=line.prep_note,
            note=shown.note,
            region_tag=region_key(shown.region_tag),
            translation=TranslationView.from_domain(shown.translation),
            flags=list(shown.flags),
            sub_recipe=None if shown.sub_recipe is None else SubRecipeView.from_domain(shown.sub_recipe),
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

    @classmethod
    def from_domain(cls, shown: ShownPortion) -> 'PortionView':
        """Describe a portion as shown."""
        return cls(
            kind=shown.kind,
            value=shown.value,
            text=shown.text,
            display_name=shown.display_name,
            amount_text=shown.amount_text,
            weight_text=shown.weight_text,
        )


class StepView(BaseModel):
    """A method step ready to show: its temperatures in the chosen units, with its scaling flags."""

    id: Id
    text: str = Field(
        description="The step's text, its temperatures in the chosen units (°F in imperial, °C in metric), rounded "
        "('Bake at 175°C' of 'Bake at 350°F'); as written under `as_entered`, where the text gives both scales, and "
        'where a number may be a temperature the text does not plainly give'
    )
    duration_s: int | None
    temperature: float | None = Field(description='In the chosen units, rounded; as entered under `as_entered`')
    temperature_unit: Literal['C', 'F'] | None = Field(description='The scale `temperature` is shown in')
    input_line_ids: list[Id]
    input_step_ids: list[Id]
    portions: dict[str, PortionView] = Field(
        description="By input id (a line's or an earlier step's); an input not listed uses the whole"
    )
    photos: list[StepPhotoOut] = Field(description='In display order, as on the recipe')
    flags: list[FlagReason]

    @classmethod
    def from_domain(cls, recipe_id: str, shown: ShownStep) -> 'StepView':
        """Describe a step of the recipe `recipe_id` as shown."""
        step = shown.step
        return cls(
            id=step.id,
            text=shown.text,
            duration_s=step.duration_s,
            temperature=shown.temperature,
            temperature_unit=shown.temperature_unit,
            input_line_ids=list(step.input_line_ids),
            input_step_ids=list(step.input_step_ids),
            portions={input_id: PortionView.from_domain(portion) for input_id, portion in shown.portions.items()},
            photos=step_photos_out(recipe_id, step),
            flags=list(shown.flags),
        )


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

    @classmethod
    def from_domain(cls, shown: ShownExtraYield) -> 'ExtraYieldView':
        """Describe an extra yield as shown."""
        extra = shown.extra
        return cls(
            quantity=extra.quantity,
            unit=extra.unit,
            note=extra.note,
            tin=extra.tin,
            text=shown.text,
            flags=list(shown.flags),
        )


class SubRecipeVariantRef(BaseModel):
    """Which variant of its sub-recipe a line uses."""

    id: Id
    name: str


class SubRecipeView(BaseModel):
    """A sub-recipe as its line asks for it: scaled by `factor`, its lines in the same units, with its own flags."""

    id: Id
    title: str = Field(description="The recipe's own, whichever variant of it this is")
    variant: SubRecipeVariantRef | None = Field(
        description='The variant of it the line uses, whose lines and steps these are; null for the recipe itself'
    )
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

    @classmethod
    def from_domain(cls, shown: ShownSubRecipe) -> 'SubRecipeView':
        """Describe a sub-recipe as its line shows it."""
        recipe, contents = shown.recipe, shown.contents
        variant = None
        if shown.variant_id is not None and shown.variant_name is not None:
            variant = SubRecipeVariantRef(id=shown.variant_id, name=shown.variant_name)
        return cls(
            id=recipe.id,
            title=recipe.title,
            variant=variant,
            factor=shown.factor,
            factor_text=shown.factor_text,
            has_flags=shown.has_flags,
            yield_text=contents.yield_text,
            tin_size=recipe.tin_size,
            extra_yields=[ExtraYieldView.from_domain(extra) for extra in contents.extra_yields],
            flags=list(contents.flags),
            lines=[LineView.from_domain(line) for line in contents.lines],
            steps=[StepView.from_domain(recipe.id, step) for step in contents.steps],
        )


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

    @classmethod
    def from_domain(cls, found: RegionInference) -> 'RegionSuggestionOut':
        """Describe what a recipe's text says of its region."""
        return cls(
            region=region_key(found.region),
            clues=[
                RegionClueOut(region=region_key(clue.region), text=clue.text, weak=clue.weak) for clue in found.clues
            ],
        )


TARGETS_MEASURED_WEIGHT = (
    'Whether a target weight (`yield_amount` in a weight `yield_unit`) is taken against `measured_weight_g`: it '
    'was weighed and its yield is not a weight, by the unit table with every alias. False when never weighed, '
    'or when its yield is a weight, which scales by the yield instead'
)


class UnrecordedFlagsOut(BaseModel):
    """An ingredient, and the diet and allergen flags it has no record of (`GET /api/derived-tags` names them)."""

    ingredient_id: Id
    name: str
    flags: list[str]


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
    unrecorded_flags: list[UnrecordedFlagsOut] = Field(
        description='Why a derived tag is unknown (#338): each ingredient, sub-recipes included, with a flag not '
        'recorded, by name. Empty when `derived_tags` is null'
    )
    flags: list[FlagReason] = Field(description="Flags on the recipe itself, such as 'tin_size'")
    lines: list[LineView]
    steps: list[StepView]

    @classmethod
    def from_domain(cls, page: service.RecipePage) -> 'RecipeView':
        """Describe a recipe's page."""
        shown = page.shown
        scaled, contents = shown.recipe, shown.contents
        return cls(
            id=scaled.id,
            title=scaled.title,
            aliases=list(scaled.aliases),
            description=scaled.description,
            factor=page.factor,
            units=page.units,
            yield_quantity=scaled.yield_quantity,
            yield_unit=scaled.yield_unit,
            yield_label=scaled.yield_label,
            yield_text=contents.yield_text,
            extra_yields=[ExtraYieldView.from_domain(extra) for extra in contents.extra_yields],
            work_time_s=scaled.work_time_s,
            total_time_s=scaled.total_time_s,
            complexity=scaled.complexity,
            tin_size=scaled.tin_size,
            servings_low=scaled.servings_low,
            servings_high=scaled.servings_high,
            servings_text=shown.servings_text,
            measured_weight_g=scaled.measured_weight_g,
            measured_weight_text=shown.measured_weight_text,
            targets_measured_weight=targets_measured_weight(scaled),
            photo_url=photo_url_of(scaled),
            source=scaled.source,
            notes=scaled.notes,
            region=region_key(page.base.region),
            region_inferred=page.base.region_inferred,
            region_suggestion=RegionSuggestionOut.from_domain(page.region_suggestion),
            tags=[TagOut.from_domain(t) for t in scaled.tags],
            derived_tags=DerivedTagsOut.from_domain(page.derived_tags),
            unrecorded_flags=[
                UnrecordedFlagsOut(ingredient_id=found.ingredient_id, name=found.name, flags=list(found.flags))
                for found in page.unrecorded_flags
            ],
            flags=list(contents.flags),
            lines=[LineView.from_domain(line) for line in contents.lines],
            steps=[StepView.from_domain(scaled.id, step) for step in contents.steps],
        )


Factor = Annotated[float | None, Query(ge=MIN_SCALE_FACTOR, le=MAX_SCALE_FACTOR, allow_inf_nan=False)]
YieldAmount = Annotated[float | None, Query(gt=0, allow_inf_nan=False)]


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
    """The view of a stored recipe, or of its `variant` resolved, as `view_recipe` describes it."""
    with scale_errors_answered('query'):
        page = service.recipe_page(conn, recipe, variant, factor, yield_amount, yield_unit, units)
    return RecipeView.from_domain(page)


@contextmanager
def scale_errors_answered(where: Literal['query', 'body']) -> Iterator[None]:
    """Answer 422 at the parameter, in `where`, for a scale that cannot be used. A tree or an amount that cannot be
    resolved, scaled or added up is a 409, as every route answers a ScalingError (`api.errors`)."""
    try:
        yield
    except BadScaleError as error:
        # In FastAPI's own validation-error shape.
        raise RequestValidationError(
            [{'type': 'value_error', 'loc': (where, *error.loc), 'msg': error.message}]
        ) from error
