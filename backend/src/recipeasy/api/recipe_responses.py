"""What the API answers with for a recipe: stored, in a list, or scaled."""

import math
from dataclasses import replace
from typing import Literal, overload

from pydantic import BaseModel, Field

from recipeasy.api.errors import ErrorMessage, Responses
from recipeasy.api.recipe_fields import (
    ALIASES,
    EXTRA_YIELDS,
    MEASURED_WEIGHT,
    REGION,
    REGION_INFERRED,
    REVISION_DESCRIPTION,
    SERVINGS_HIGH,
    SERVINGS_LOW,
    SUB_RECIPE_VARIANT_DESCRIPTION,
    Id,
)
from recipeasy.api.tags import TagOut
from recipeasy.domain.catalogue import ItemSize, Region
from recipeasy.domain.display import whole_servings
from recipeasy.domain.portions import portion_text
from recipeasy.domain.recipe import ExtraYield, IngredientLine, Recipe, Step, StepPhoto
from recipeasy.domain.scaling import (
    FlagReason,
    FlagTarget,
    ScaledTree,
    ScalingError,
    ScalingFlag,
    overuse_flags,
    sub_recipe_factor,
)
from recipeasy.repositories.recipes import Deletion


class ExtraYieldOut(BaseModel):
    """A stored extra yield."""

    quantity: float
    unit: str
    note: str | None
    tin: str | None

    @classmethod
    def from_domain(cls, extra: ExtraYield) -> 'ExtraYieldOut':
        """Describe a domain extra yield."""
        return cls(quantity=extra.quantity, unit=extra.unit, note=extra.note, tin=extra.tin)


class LineOut(BaseModel):
    """A stored ingredient line; `normalised_quantity` is computed on save, null when it can't be converted."""

    id: Id
    group_label: str | None
    quantity_text: str | None
    quantity: float | None = Field(
        description='As stored; once scaled (`scaled_by` not 1), rounded to 10 significant digits'
    )
    unit: str | None
    item_size: ItemSize | None
    ingredient_id: Id | None
    ingredient_name: str | None
    sub_recipe_id: Id | None
    sub_recipe_variant_id: Id | None = Field(description=SUB_RECIPE_VARIANT_DESCRIPTION)
    optional: bool
    prep_note: str | None
    normalised_quantity: float | None = Field(
        description='In grams or millilitres, rounded to 10 significant digits; null when unknown'
    )
    normalised_unit: Literal['g', 'ml'] | None
    scaled_by: float = Field(
        description='How many times `quantity` (and `normalised_quantity`) has been scaled since it was typed: '
        '1 for a stored line. Once it is not 1, `quantity_text` is out of date; show `quantity` and `unit`. '
        'Rounded to 10 significant digits'
    )
    sub_recipe_factor: float | None = Field(
        description="How many times the line takes its sub-recipe: a multiple ('x') as is, an amount divided by "
        "the sub-recipe's current yield, rounded to 10 significant digits. Null for an ingredient line, for a "
        "sub-recipe line with no quantity ('as needed'), and for one whose amount the yield can no longer be "
        'converted to (saved before that was checked)'
    )


@overload
def _significant(value: float) -> float: ...
@overload
def _significant(value: float | None) -> float | None: ...
def _significant(value: float | None) -> float | None:
    """`value` to 10 significant digits, so float noise (0.37499999999999994) reads as meant (0.375).

    For responses only: the domain computes with full floats, and only what a client is shown is rounded.
    """
    return None if value is None else float(f'{value:.10g}')


def _factor(line: IngredientLine) -> float | None:
    """The sub-recipe line's factor against its sub-recipe's current yield; None for an ingredient line."""
    if line.sub_recipe_id is None or line.quantity is None:
        return None
    try:
        factor = sub_recipe_factor(
            line.quantity,
            line.unit,
            yield_quantity=line.sub_recipe_yield_quantity,
            yield_unit=line.sub_recipe_yield_unit,
            measured_weight_g=line.sub_recipe_measured_weight_g,
            extra_yields=line.sub_recipe_extra_yields,
        )
    except ScalingError:
        # Saving and yield changes refuse this now; only a line stranded before those checks gets here.
        return None
    # Saving refuses an out-of-range factor too; JSON has no infinity to send for one stored before.
    return _significant(factor) if math.isfinite(factor) else None


PortionKind = Literal['fraction', 'amount']


class PortionOut(BaseModel):
    """How much of an input a step uses, as stored, and as text the step editor shows (and reads back)."""

    kind: PortionKind
    value: float = Field(description="A fraction (at most 1), or an amount in the line's own unit")
    text: str = Field(description="'½', '120 g', '2 pieces' (of a bare count)")


def portions_out(step: Step, lines: dict[str, IngredientLine]) -> dict[str, PortionOut]:
    """A step's portions by input id, as a response gives them."""
    return {
        input_id: PortionOut(kind=portion.kind, value=portion.value, text=portion_text(portion, lines.get(input_id)))
        for input_id, portion in step.portions
    }


PORTIONS_DESCRIPTION = (
    "By input id (a line's or an earlier step's): how much of it the step uses. An input not listed uses the whole"
)


class StepPhotoOut(BaseModel):
    """A photo of a step: where to GET it, and its caption."""

    id: Id
    url: str = Field(
        description='Where to GET the image; the query names the stored file, so a cached copy stays valid'
    )
    caption: str | None

    @classmethod
    def from_domain(cls, recipe_id: str, step_id: str, photo: StepPhoto) -> 'StepPhotoOut':
        """Describe a stored step photo, giving its URL rather than its stored path."""
        return cls(id=photo.id, url=step_photo_url(recipe_id, step_id, photo.id, photo.path), caption=photo.caption)


def step_photo_url(recipe_id: str, step_id: str, photo_id: str, stored: str) -> str:
    """Where to GET a step photo stored as `stored`, versioned by that name."""
    return f'/api/recipes/{recipe_id}/steps/{step_id}/photos/{photo_id}?v={photo_version(stored)}'


class StepOut(BaseModel):
    """A stored method step; its inputs are line and step ids."""

    id: Id
    text: str
    duration_s: int | None
    temperature: float | None
    temperature_unit: Literal['C', 'F'] | None
    input_line_ids: list[Id]
    input_step_ids: list[Id]
    portions: dict[str, PortionOut] = Field(description=PORTIONS_DESCRIPTION)
    photos: list[StepPhotoOut] = Field(description='In display order; at most 6')


class RecipeSummaryOut(BaseModel):
    """A stored recipe without its lines and steps, for lists."""

    id: Id
    title: str
    description: str | None
    yield_quantity: float | None
    yield_unit: str | None
    yield_label: str | None
    extra_yields: list[ExtraYieldOut] = Field(description=EXTRA_YIELDS)
    aliases: list[str] = Field(description=ALIASES)
    work_time_s: int | None
    total_time_s: int | None
    complexity: int | None
    tin_size: str | None = Field(description='The tin the main yield is made in, as free text')
    servings_low: int | None = Field(description=SERVINGS_LOW)
    servings_high: int | None = Field(description=SERVINGS_HIGH)
    measured_weight_g: float | None = Field(description=MEASURED_WEIGHT)
    region: Region | None = Field(description=REGION)
    region_inferred: bool = Field(description=REGION_INFERRED)
    photo_url: str | None = Field(
        description='Where to GET the photo, null when there is none; the query changes with each upload, '
        'so a cached copy is never shown for a new photo'
    )
    tags: list[TagOut]
    created_at: str
    updated_at: str

    @classmethod
    def from_domain(cls, recipe: Recipe) -> 'RecipeSummaryOut':
        """Describe a domain recipe, leaving out its lines and steps."""
        fields = {name: getattr(recipe, name) for name in RecipeSummaryOut.model_fields if name not in _COMPUTED}
        return cls(
            **fields,
            extra_yields=[ExtraYieldOut.from_domain(extra) for extra in recipe.extra_yields],
            aliases=list(recipe.aliases),
            photo_url=photo_url_of(recipe),
            tags=[TagOut.from_domain(t) for t in recipe.tags],
        )


_COMPUTED = ('extra_yields', 'aliases', 'photo_url', 'tags')


def photo_url_of(recipe: Recipe) -> str | None:
    """Where to GET the recipe's photo, versioned by its stored name; None without one."""
    return recipe_photo_url(recipe.id, recipe.photo)


@overload
def recipe_photo_url(recipe_id: str, stored: str) -> str: ...
@overload
def recipe_photo_url(recipe_id: str, stored: str | None) -> str | None: ...
def recipe_photo_url(recipe_id: str, stored: str | None) -> str | None:
    """Where to GET a recipe's photo stored as `stored`, versioned by that name; None without one."""
    if stored is None:
        return None
    return f'/api/recipes/{recipe_id}/photo?v={photo_version(stored)}'


def photo_version(stored: str) -> str:
    """The cache-busting version of a stored photo: its file name, random and new on every upload."""
    return stored.rsplit('/', 1)[-1].split('.', 1)[0]


def step_photos_out(recipe_id: str, step: Step) -> list[StepPhotoOut]:
    """A step's photos as a response gives them."""
    return [StepPhotoOut.from_domain(recipe_id, step.id, photo) for photo in step.photos]


class RecipeOut(RecipeSummaryOut):
    """A stored recipe with its lines, steps and tags."""

    source: str | None
    notes: str | None
    revision: int = Field(description=REVISION_DESCRIPTION)
    lines: list[LineOut]
    steps: list[StepOut]
    warnings: list['ScalingFlagOut'] = Field(
        description='What saving allowed but a cook should check: portion_overused, on a line or a step whose '
        'portions in the method add up to more than the whole'
    )

    @classmethod
    def from_domain(cls, recipe: Recipe) -> 'RecipeOut':
        """Describe a domain recipe; scaled amounts and grams are rounded to 10 significant digits.

        A stored quantity is sent as stored (scaled_by 1), so a client sending it back changes nothing.
        """
        summary = RecipeSummaryOut.from_domain(recipe)
        lines = {line.id: line for line in recipe.lines}
        return cls(
            **dict(summary),
            source=recipe.source,
            notes=recipe.notes,
            revision=recipe.revision,
            lines=[
                LineOut(
                    id=line.id,
                    group_label=line.group_label,
                    quantity_text=line.quantity_text,
                    quantity=line.quantity if line.scaled_by == 1 else _significant(line.quantity),
                    unit=line.unit,
                    item_size=line.item_size,
                    ingredient_id=line.ingredient_id,
                    ingredient_name=line.ingredient_name,
                    sub_recipe_id=line.sub_recipe_id,
                    sub_recipe_variant_id=line.sub_recipe_variant_id,
                    optional=line.optional,
                    prep_note=line.prep_note,
                    normalised_quantity=_significant(line.normalised_quantity),  # derived, recomputed on save
                    normalised_unit=line.normalised_unit,
                    scaled_by=_significant(line.scaled_by),
                    sub_recipe_factor=_factor(line),
                )
                for line in recipe.lines
            ],
            steps=[
                StepOut(
                    id=step.id,
                    text=step.text,
                    duration_s=step.duration_s,
                    temperature=step.temperature,
                    temperature_unit=step.temperature_unit,
                    input_line_ids=list(step.input_line_ids),
                    input_step_ids=list(step.input_step_ids),
                    portions=portions_out(step, lines),
                    photos=step_photos_out(recipe.id, step),
                )
                for step in recipe.steps
            ],
            warnings=[flag_out(flag) for flag in overuse_flags(recipe)],
        )


class RevisionChangedOut(BaseModel):
    """A 409 for a write that expected a revision the recipe no longer has: the recipe as it is now."""

    detail: str
    code: Literal['revision_changed']
    current: RecipeOut = Field(description='The recipe as stored now, with its revision; nothing was written')


# A route that takes `expected_revision`: its 409 is that, or (the full PUT) one of the usual conflicts.
REVISION_CONFLICT: Responses = {
    409: {
        'model': RevisionChangedOut | ErrorMessage,
        'description': '`revision_changed` (the recipe was saved since `expected_revision`), or another conflict',
    }
}


class DeletedImportOut(BaseModel):
    """An import deleted with a recipe."""

    source_kind: Literal['url', 'file', 'text']
    name: str | None = Field(description="Its file's name, or its page's host; null for typed text or an unnamed file")


class RecipeDeletionOut(BaseModel):
    """What deleting a recipe deletes with it, counted as the delete itself counts, or why it is refused."""

    revision: int = Field(description=REVISION_DESCRIPTION)
    fingerprint: str = Field(
        description='Changes with the recipe and with anything here. Send it as the `expected_fingerprint` of the '
        'delete, so that nothing but this is deleted'
    )
    photo: bool
    step_photos: int
    imports: list[DeletedImportOut] = Field(description='What it, or a variant it once had, was imported from')
    originals: int = Field(description="How many of the imports' stored originals are deleted")
    originals_kept: int = Field(description='How many stay, as an import of another recipe still uses them')
    refusal: str | None = Field(description='Why the delete would be refused now, naming what uses it; null if not')

    @classmethod
    def from_domain(cls, found: Deletion) -> 'RecipeDeletionOut':
        """Describe a deletion."""
        return cls(
            revision=found.revision,
            fingerprint=found.fingerprint,
            photo=found.photo is not None,
            step_photos=len(found.step_photos),
            imports=[DeletedImportOut(source_kind=job.source_kind, name=job.name) for job in found.imports],
            originals=len(found.originals),
            originals_kept=found.originals_kept,
            refusal=found.refusal,
        )


class ScalingFlagOut(BaseModel):
    """One scaled value a cook should review; `target_id` is the id of the line, step or recipe it is on."""

    target: FlagTarget = Field(
        description="What it is on: a line, a step, the recipe, or one of the recipe's extra yields ('extra_yield', "
        'its recipe in `target_id` and its place in `index`)'
    )
    target_id: Id
    index: int | None = Field(default=None, description="On an extra yield, its place in the recipe's extra_yields")
    reason: FlagReason = Field(
        description='fractional_count, leavening, unreadable_range: scaled, but check it (fractional_count on the '
        'recipe or an extra yield: that yield in a counted or free-text unit is not whole, e.g. 2.5 layers; on a '
        'line: a count, '
        "or an amount in a free-text unit such as '2 cans', that is not whole). tin_size, step_needs_review: "
        'unchanged, but may not fit the new batch (a step only when it says a time, a heat or an amount). '
        'unknown_sub_recipe_factor: on a sub-recipe line whose factor cannot be worked out, or with no quantity '
        "('as needed') in a scaled recipe; that sub-recipe is shown unscaled. portion_overused: the portions the "
        'method takes of a line or a step add up to more than the whole (at any factor)'
    )


def flag_out(flag: ScalingFlag) -> ScalingFlagOut:
    """A domain flag as a response gives it."""
    return ScalingFlagOut(target=flag.target, target_id=flag.target_id, reason=flag.reason, index=flag.index)


RecipeOut.model_rebuild()  # its warnings are flags, defined after it


class ScaledRecipeOut(BaseModel):
    """A recipe scaled by a factor, with each of its sub-recipes scaled in turn."""

    line_id: Id | None = Field(description='The sub-recipe line this recipe is scaled for; null at the top')
    factor: float | None = Field(
        description='How many times this recipe is made, counted from the top, rounded to 10 significant digits. '
        "Null when it cannot be worked out, or the line above has no quantity ('as needed'): the recipe is then "
        'shown as stored'
    )
    recipe: RecipeOut = Field(
        description='Its lines, yield and measured weight scaled by `factor`, rounded to 10 significant digits; its '
        'servings scaled and rounded down to whole servings, as the view shows them (ends equal once rounded '
        'collapse to `servings_low`, `servings_high` null; 0 when under one); steps and tin as stored'
    )
    flags: list[ScalingFlagOut] = Field(description="This recipe's own flags: lines, then yield and tin, then steps")
    sub_recipes: list['ScaledRecipeOut'] = Field(description='One per sub-recipe line, in line order')

    @classmethod
    def from_domain(cls, tree: ScaledTree) -> 'ScaledRecipeOut':
        """Describe a scaled recipe tree."""
        # Whole servings, rounded down as the view shows them: 12.5 is 12, 4-4.5 is 4 (0 when under one).
        low, high = whole_servings(tree.recipe.servings_low, tree.recipe.servings_high)
        recipe = replace(tree.recipe, servings_low=low, servings_high=high)
        return cls(
            line_id=tree.line_id,
            factor=_significant(tree.factor),
            # A scaled yield and weight are rounded like the scaled lines; this response is never sent back to store.
            recipe=RecipeOut.from_domain(recipe).model_copy(
                update={
                    'yield_quantity': _significant(recipe.yield_quantity),
                    'measured_weight_g': _significant(recipe.measured_weight_g),
                    'extra_yields': [
                        ExtraYieldOut.from_domain(replace(extra, quantity=_significant(extra.quantity)))
                        for extra in recipe.extra_yields
                    ],
                }
            ),
            flags=[flag_out(f) for f in tree.flags],
            sub_recipes=[cls.from_domain(node) for node in tree.sub_recipes],
        )
