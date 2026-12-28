"""Pure recipe types, as stored and as scaled, and the normalised quantity of a line.

Field names follow the database schema (#14). Ids are strings (UUIDs) and independent of position,
so patches and step inputs survive reordering.
"""

import math
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from typing import Literal, cast

from recipeasy.domain.catalogue import REGIONS, Ingredient, ItemSize, Region, Tag, is_region
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.inflection import fold_unit
from recipeasy.domain.limits import (
    MAX_COMPLEXITY,
    MAX_DESCRIPTION,
    MAX_DURATION_S,
    MAX_NOTES,
    MAX_PREP_NOTE,
    MAX_SERVINGS,
    MAX_SHORT_TEXT,
    MAX_SOURCE,
    MAX_STEP_TEXT,
    MAX_TITLE,
    MIN_COMPLEXITY,
)
from recipeasy.domain.names import fold, name_key
from recipeasy.domain.ranges import (
    QuantityTextError,
    quantity_from_text,
    quantity_text_problem,
    range_low_end,
    text_unit_problem,
    words_after_number,
)
from recipeasy.domain.units import Dimension, Quantity, UnitError, UnknownUnitError, convert, get_unit, normalise

__all__ = [
    'MAX_ALIASES',
    'MAX_ALIAS_LENGTH',
    'MAX_EXTRA_YIELDS',
    'MAX_EXTRA_YIELD_TEXT',
    'same_measure',
    'MULTIPLE_UNIT',
    'ExtraYield',
    'IngredientLine',
    'ItemSize',
    'Portion',
    'PortionKind',
    'Recipe',
    'Step',
    'StepPhoto',
    'asks_for_multiple',
    'LINE_TEXT_CAPS',
    'RECIPE_TEXT_CAPS',
    'check_line_text_lengths',
    'check_name_length',
    'check_step_text_length',
    'check_text_length',
    'derive_line',
    'is_multiple_unit',
    'names_yield_unit',
    'takes_multiple',
    'normalise_line',
    'normalise_multiple',
    'share_unit',
    'typed_multiple',
    'normalised_amount',
    'validate_line',
    'validate_recipe',
    'validate_yields',
    'quantity_given_by_text',
    'recipe_name_key',
]

MULTIPLE_UNIT = 'x'
"""The unit of a sub-recipe line asking for a multiple of the whole recipe ("2 x sponge"), as stored."""

# How cooks write a multiple; compared case-insensitively, whitespace trimmed. Saving stores any of
# them as MULTIPLE_UNIT, but scaling and display read them all, so an unsaved line works the same.
_MULTIPLE_SPELLINGS = frozenset({MULTIPLE_UNIT, '\u00d7', 'times', 'recipe', 'recipes', 'batch', 'batches'})
# The spellings that are words a recipe may also count its own yield in ("makes 2 batches"); each
# maps to one form, so singular and plural compare equal.
_MULTIPLE_WORDS = {'batch': 'batch', 'batches': 'batch', 'recipe': 'recipe', 'recipes': 'recipe'}

MAX_EXTRA_YIELDS = 5
"""How many extra yields a recipe may list beside its main yield."""

MAX_EXTRA_YIELD_TEXT = 200
"""The longest unit, note or tin an extra yield may have: a few words, like the yield they stand beside."""

MAX_STEP_PHOTOS = 6  # photos one step may have
MAX_ALIASES = 10
"""How many other names a recipe may be known by (#268)."""

MAX_ALIAS_LENGTH = 200
"""The longest alias: a dish's name, a few words."""


def recipe_name_key(name: str) -> str:
    """How a recipe's title and aliases are compared (#268): as offers fold them (case, spacing, punctuation, accents).

    Plurals are not folded: "Wacky cakes" may name another recipe than "Wacky cake" does. Empty when the name has
    no letter or digit.
    """
    return fold(name)


@dataclass(frozen=True, kw_only=True)
class IngredientLine:
    """One line of a recipe: the quantity as entered, and the ingredient it measures."""

    id: str
    position: int
    # Exactly as typed ("1 1/2 cups", "2-3"); never rewritten. It describes `quantity` only while
    # `scaled_by` is 1, so a scaled line must be shown from `quantity`/`unit`, not from this.
    quantity_text: str | None = None
    # For a range ("2-3"), the high end: the most you'll need. None for unmeasured lines ("to taste").
    quantity: float | None = None
    # A name or alias from the unit table, or free text ("cans"). None is a bare count on an ingredient
    # line ("3 lemons"), and a multiple on a sub-recipe line ("½" ganache is half the recipe).
    unit: str | None = None
    item_size: ItemSize | None = None  # for counted items; None means the ingredient's default size
    # How many times `quantity` has been scaled since it was typed. Not stored: a saved line is
    # always 1. Lets display (#20) tell typed text from a scaled amount and rescale a range's low end.
    scaled_by: float = 1.0
    ingredient_id: str | None = None
    ingredient_name: str | None = None
    sub_recipe_id: str | None = None  # a line names an ingredient or a sub-recipe, never both
    # One of the sub-recipe's variants ("2x sponge (chocolate)"); None means the sub-recipe itself.
    sub_recipe_variant_id: str | None = None
    # The sub-recipe's yield, read with the line (like `ingredient_name`) so the line's factor can be
    # worked out with `scaling.sub_recipe_factor`. Not stored on the line; None for an ingredient line.
    # Not compared either: a stored line and the same line as sent by a client must be equal.
    sub_recipe_yield_quantity: float | None = field(default=None, compare=False)
    sub_recipe_yield_unit: str | None = field(default=None, compare=False)
    # The sub-recipe's measured weight, read the same way: a weight amount of a sub-recipe whose yield is
    # not a weight ("400 g" of "2 layers") is taken against it.
    sub_recipe_measured_weight_g: float | None = field(default=None, compare=False)
    # The sub-recipe's extra yields as (quantity, unit), in its order, read the same way: an amount its main yield
    # cannot take ("3 cups" of a buttercream yielding "1 batch") is taken against the first of them that converts.
    sub_recipe_extra_yields: tuple[tuple[float, str], ...] = field(default=(), compare=False)
    # `quantity`/`unit` in grams or millilitres, computed on save by `normalise_line`; both None
    # when that conversion is impossible (unknown unit, missing weight per item).
    normalised_quantity: float | None = None
    normalised_unit: Literal['g', 'ml'] | None = None
    optional: bool = False
    prep_note: str | None = None
    group_label: str | None = None

    def __post_init__(self) -> None:
        # A stored or sent size is its text ('m'); the line holds the member, as the ingredient's sizes do (#372).
        # ItemSize(...) raises ValueError on an unknown size.
        if self.item_size is not None:
            object.__setattr__(self, 'item_size', ItemSize(self.item_size))


@dataclass(frozen=True, kw_only=True)
class ExtraYield:
    """The same batch as the recipe's main yield, stated in other terms: "6 cups", "18 cupcakes" (#257).

    Its quantity scales with the recipe like the main yield's. `note` says what it is for ("to frost"); `tin` is the
    tin it is made in ("muffin tin"), which scaling flags as it flags the recipe's own tin size.
    """

    quantity: float
    unit: str  # a unit name or alias, or free text ("cupcakes"), as the main yield's
    note: str | None = None
    tin: str | None = None


@dataclass(frozen=True)
class StepPhoto:
    """An image showing what a step should look like; it belongs to its step and goes with it."""

    id: str
    path: str  # relative to RECIPEASY_DATA_DIR, as `recipeasy.photos.save` names it
    caption: str | None = None


PortionKind = Literal['fraction', 'amount']
"""A share of the whole ("half the filling"), or an amount in the line's own unit ("reserve ½ cup")."""


@dataclass(frozen=True)
class Portion:
    """How much of one of its inputs a step uses; an input with none uses the whole, or whatever is left.

    A fraction (above 0, at most 1) stays the same share when the recipe scales. An amount is in the
    line's own unit and scales with it; an input from an earlier step takes a fraction only.
    """

    kind: PortionKind
    value: float


@dataclass(frozen=True, kw_only=True)
class Step:
    """One method step; its inputs are ingredient lines and/or earlier steps, by id."""

    id: str
    position: int
    text: str
    duration_s: int | None = None
    temperature: float | None = None
    temperature_unit: Literal['C', 'F'] | None = None
    input_line_ids: tuple[str, ...] = ()
    input_step_ids: tuple[str, ...] = ()
    # The portion of an input the step uses, by the input's id (a line's or an earlier step's). An input
    # not listed uses the whole. Pairs, not a dict, so the step stays immutable.
    portions: tuple[tuple[str, Portion], ...] = ()
    # In display order. Only the step photo operations write them: saving a recipe keeps a step's
    # photos by its id, whatever this field holds.
    photos: tuple[StepPhoto, ...] = ()

    def portion(self, input_id: str) -> Portion | None:
        """The portion of the input `input_id` this step uses; None for the whole."""
        return next((portion for id_, portion in self.portions if id_ == input_id), None)

    def without_input(self, input_id: str) -> 'Step':
        """The step without the line or step input `input_id`, and without its portion."""
        return replace(
            self,
            input_line_ids=tuple(id_ for id_ in self.input_line_ids if id_ != input_id),
            input_step_ids=tuple(id_ for id_ in self.input_step_ids if id_ != input_id),
            portions=tuple((id_, portion) for id_, portion in self.portions if id_ != input_id),
        )


@dataclass(frozen=True, kw_only=True)
class Recipe:
    """A single recipe: yield, ingredient lines, steps, manual tags and metadata."""

    id: str
    title: str
    description: str | None = None
    yield_quantity: float | None = None
    yield_unit: str | None = None
    yield_label: str | None = None
    # The same batch in other terms, in the cook's order (#257). The main yield (with the tin size) comes first
    # wherever a yield is chosen: an amount of the recipe, a target to scale to.
    extra_yields: tuple[ExtraYield, ...] = ()
    # Other names the recipe is known by, in the cook's order (#268): "Wacky cake" for a vegan chocolate cake.
    # Searched and offered on import like the title; no two recipes share one (`recipe_name_key`), and none is
    # another recipe's title. Recipes only: a variant has its own name.
    aliases: tuple[str, ...] = ()
    lines: tuple[IngredientLine, ...] = ()
    steps: tuple[Step, ...] = ()
    # The tin or pan the recipe is written for, as free text ("23 cm round"). Its size does not
    # scale with the batch, so scaling flags it rather than changing it.
    tin_size: str | None = None
    # Where the recipe's text comes from ('us', 'eu'), which says what "large" means on its lines: its
    # counted items are weighed with that region's weights. None is unknown. A sub-recipe keeps its own;
    # a variant has its base's, as no patch operation changes it.
    region: Region | None = None
    # Whether the app inferred the region from the recipe's text (an import, #67) rather than the cook setting it.
    region_inferred: bool = False
    # How many it serves: low alone is one number ("Serves 8"), low and high a range ("Serves 8-10"). Whole
    # numbers as stored; a scaled recipe holds them multiplied by the factor, which display rounds down
    # (``display.display_servings``), so a fraction is never claimed as a whole serving.
    servings_low: float | None = None
    servings_high: float | None = None
    # What the whole recipe weighs, in grams, as weighed by the cook ("1.2 kg batter"). It lets a weight of
    # the recipe be taken when its yield is not a weight ("400 g" of a sponge yielding "2 layers"). Scales.
    measured_weight_g: float | None = None
    work_time_s: int | None = None
    total_time_s: int | None = None
    complexity: int | None = None  # 1-10
    photo: str | None = None  # path relative to RECIPEASY_DATA_DIR; set by photo upload (#18)
    source: str | None = None
    notes: str | None = None
    tags: tuple[Tag, ...] = ()  # manual tags only; diet tags are derived, never stored
    created_at: str | None = None  # ISO 8601 UTC, set by the database
    updated_at: str | None = None
    # Which state of the recipe this is: one more with each write to its own data (#106), 1 when new.
    revision: int = 1

    def __post_init__(self) -> None:
        # Same rule as the schema: a yield quantity means nothing without its unit, and vice versa.
        # InvalidFieldError is a ValueError that also names the field, so an API can point at it.
        if (self.yield_quantity is None) != (self.yield_unit is None):
            missing = 'yield_unit' if self.yield_unit is None else 'yield_quantity'
            raise InvalidFieldError((missing,), 'yield_quantity and yield_unit must be given together or not at all')
        # 'EU' or 'uk' would find no weights and read as a missing weight, never as a wrong region.
        # A row read from the database is typed by nothing: this is the check that makes its region a `Region`.
        if self.region is not None and not is_region(self.region):
            raise InvalidFieldError(
                ('region',), f'unknown region {self.region!r}: use one of {sorted(REGIONS)}, or None when unknown'
            )

    def input_lines(self, step: Step) -> tuple[IngredientLine, ...]:
        """The step's input lines as this recipe has them (scaled, if it was scaled); KeyError if one is missing."""
        lines = {line.id: line for line in self.lines}
        return tuple(lines[line_id] for line_id in step.input_line_ids)


def is_multiple_unit(unit: str | None) -> bool:
    """Whether `unit` spells a sub-recipe multiple: 'x', '×', 'times', 'recipe(s)' or 'batch(es)'."""
    return unit is not None and unit.strip().casefold() in _MULTIPLE_SPELLINGS


def _bare(unit: str | None) -> bool:
    return unit is None or not unit.strip()


def _word(unit: str) -> str | None:
    return _MULTIPLE_WORDS.get(' '.join(unit.casefold().split()))


def names_yield_unit(unit: str | None, yield_unit: str | None) -> bool:
    """Whether a multiple's word is the sub-recipe's own yield unit: "1 batch" of a recipe yielding 2 batches.

    Such a line asks for a share of the yield (half the recipe), not a multiple (one whole recipe).
    """
    if unit is None or yield_unit is None:
        return False
    word = _word(unit)
    return word is not None and word == _word(yield_unit)


def takes_multiple(unit: str | None, yield_unit: str | None) -> bool:
    """Whether a sub-recipe line in `unit` takes a multiple of a sub-recipe yielding in `yield_unit`.

    A multiple's spelling does, unless it names the yield's unit; so does a bare number ("½" ganache
    is half the recipe).
    """
    return _bare(unit) or (is_multiple_unit(unit) and not names_yield_unit(unit, yield_unit))


def asks_for_multiple(line: IngredientLine) -> bool:
    """Whether the line takes a multiple of its sub-recipe (see `takes_multiple`)."""
    return line.sub_recipe_id is not None and takes_multiple(line.unit, line.sub_recipe_yield_unit)


def _names_no_unit(quantity_text: str | None) -> bool:
    """Whether typed text names nothing after its number, or only a multiple: "½", "½ batch", not "3 pieces"."""
    words = words_after_number(quantity_text)
    return words is None or not words or is_multiple_unit(words)


def typed_multiple(unit: str | None, quantity_text: str | None) -> str | None:
    """The multiple's word the cook typed ("batch" of "1 batch") on a line stored as a multiple ('x'); else None."""
    if unit != MULTIPLE_UNIT:
        return None
    words = words_after_number(quantity_text)
    return words if words and _word(words) is not None else None


def share_unit(unit: str | None, quantity_text: str | None, yield_unit: str | None) -> str | None:
    """The line's unit read against `yield_unit`: a multiple whose typed word is that unit's ("1 batch" of a variant
    making 2 batches, #287) is a share of the yield, so the word, not 'x'; any other unit as it is."""
    word = typed_multiple(unit, quantity_text)
    return word if word is not None and names_yield_unit(word, yield_unit) else unit


def normalise_multiple(line: IngredientLine) -> IngredientLine:
    """The line with a sub-recipe multiple's unit stored as MULTIPLE_UNIT; its typed text is kept.

    The line's `sub_recipe_yield_unit` must be set: a multiple's word that is the yield's unit ("1
    batch" of 2 batches) is a share of the yield, and kept. A bare number is a multiple too ("½"
    ganache is half the recipe), unless its text names a unit ("3 pieces"), which `validate_recipe`
    refuses rather than guess. A line with no quantity ("as needed") keeps its unit.
    """
    if line.sub_recipe_id is None:
        return line
    if is_multiple_unit(line.unit) and not names_yield_unit(line.unit, line.sub_recipe_yield_unit):
        return replace(line, unit=MULTIPLE_UNIT)
    if _bare(line.unit) and line.quantity is not None and _names_no_unit(line.quantity_text):
        return replace(line, unit=MULTIPLE_UNIT)
    return line


def normalise_line(
    line: IngredientLine, ingredient: Ingredient | None, *, region: Region | None = None
) -> Quantity | None:
    """The line's quantity in grams or millilitres, or None when it can't be converted without guessing.

    `ingredient` is the line's ingredient (None for a sub-recipe line); counted items are weighed with
    its weight per item for the line's item size in `region`, the line's recipe's region.
    """
    if line.quantity is None:
        return None  # "to taste"
    if asks_for_multiple(line):
        return None  # a number of batches has no grams of its own
    try:
        # A bare number counts items ("3 lemons"), as in scaling.
        unit = get_unit(line.unit) if line.unit is not None and line.unit.strip() else get_unit('piece')
        weight = ingredient.weight_per_item(line.item_size, region) if ingredient is not None else None
        return normalise(Quantity(line.quantity, unit), weight_per_item=weight)
    except UnitError:
        # Unknown unit ('cans', the sub-recipe multiple 'x') or no weight per item: store nothing.
        return None


def normalised_amount(
    line: IngredientLine, ingredient: Ingredient | None, *, region: Region | None = None
) -> tuple[float | None, Literal['g', 'ml'] | None]:
    """The line's `normalised_quantity` and `normalised_unit`, as saving stores them; both None when unknown.

    An amount too large for a float (1e308 lb in grams) is unknown too, never infinity.
    """
    normalised = normalise_line(line, ingredient, region=region)
    if normalised is None or not math.isfinite(normalised.amount):
        return (None, None)
    return (normalised.amount, cast(Literal['g', 'ml'], normalised.unit.name))  # a base unit: 'g' or 'ml'


def derive_line(
    line: IngredientLine,
    *,
    ingredient: Ingredient | None,
    sub_recipe_yield: tuple[float | None, str | None],
    sub_recipe_measured_weight_g: float | None = None,
    sub_recipe_extra_yields: tuple[tuple[float, str], ...] = (),
    region: Region | None = None,
) -> IngredientLine:
    """The line with its derived values worked out as saving and reading a recipe work them out.

    `ingredient` is the line's ingredient (None for a sub-recipe line) and `sub_recipe_yield` its
    sub-recipe's yield quantity and unit ((None, None) for an ingredient line), and
    `sub_recipe_measured_weight_g` its measured weight, `sub_recipe_extra_yields` its extra yields as (quantity,
    unit), and `region` the region of the line's recipe.
    Sets the ingredient name and the sub-recipe's yield and weight, stores a sub-recipe multiple as
    MULTIPLE_UNIT (``normalise_multiple``) and recomputes the normalised quantity in `region`;
    whatever derived values the line carried are replaced.
    """
    is_sub = line.sub_recipe_id is not None
    line = replace(
        line,
        ingredient_name=ingredient.name if ingredient is not None else None,
        sub_recipe_yield_quantity=sub_recipe_yield[0] if is_sub else None,
        sub_recipe_yield_unit=sub_recipe_yield[1] if is_sub else None,
        sub_recipe_measured_weight_g=sub_recipe_measured_weight_g if is_sub else None,
        sub_recipe_extra_yields=sub_recipe_extra_yields if is_sub else (),
    )
    line = normalise_multiple(line)
    quantity, unit = normalised_amount(line, ingredient, region=region)
    return replace(line, normalised_quantity=quantity, normalised_unit=unit)


def _blank(text: str | None) -> bool:
    # The name key drops all Unicode whitespace and invisible characters, so '\u200b' is blank too.
    return text is not None and not name_key(text)


def validate_recipe(recipe: Recipe, *, stored: bool = False, before: Recipe | None = None) -> None:
    """Raise InvalidFieldError, naming the field, for the first rule the recipe breaks before it can be stored.

    `stored`: the recipe was saved before, as an export's was. The rules that depend on which names the unit table
    knows, or on which words are one unit, are then left out, since either may have changed since ("pièces" was free
    text until #296, "cookie" and "cookies" two words): two yields in one measure, and a bracketed amount beside the
    line's. So are those tightened since: the title's length, and "1 lb 2 oz" read as 1.125 lb, not 1.

    `before`: the recipe as it is stored, when this is an edit of it. Two of its yields in one measure stay valid while
    the edit leaves both as they were, so a new title can be saved; a new or changed one is checked. Likewise a title
    longer than `MAX_TITLE`, free text longer than its cap (`check_text_length`), and a line's amount, are left alone
    while they are as stored.

    Numbers are bounded here as the API's bodies bound them (`domain.limits`), so a caller that is not the API gets
    this error too, never the database's.

    Order is list order: a step's input steps must come before it in `recipe.steps`. Checks needing
    the database (do the ingredients exist, do the ids belong to this recipe) are the repository's.
    """
    if _blank(recipe.title):
        raise InvalidFieldError(('title',), 'title must not be blank')
    if not stored and (before is None or recipe.title.strip() != before.title.strip()):
        check_name_length(recipe.title, ('title',))
    if not stored:
        _check_text_lengths(recipe, before)
    if _blank(recipe.tin_size):
        raise InvalidFieldError(('tin_size',), 'tin_size must not be blank; leave it out instead')
    validate_yields(recipe, stored=stored, before=before)
    _validate_aliases(recipe)
    _validate_servings_and_weight(recipe)
    if recipe.complexity is not None and not MIN_COMPLEXITY <= recipe.complexity <= MAX_COMPLEXITY:
        raise InvalidFieldError(('complexity',), f'complexity is from {MIN_COMPLEXITY} to {MAX_COMPLEXITY}')
    _check_time(recipe.work_time_s, ('work_time_s',))
    _check_time(recipe.total_time_s, ('total_time_s',))
    if recipe.work_time_s is not None and recipe.total_time_s is not None and recipe.total_time_s < recipe.work_time_s:
        raise InvalidFieldError(('total_time_s',), 'total time must not be shorter than work time')
    _validate_lines(recipe.lines, stored=stored, before=before)
    _validate_steps(recipe.steps, {line.id: line for line in recipe.lines})
    seen: set[str] = set()
    for index, tag in enumerate(recipe.tags):
        key = name_key(tag.name)
        if not key:
            raise InvalidFieldError(('tags', index, 'name'), 'tag name must not be blank')
        if key in seen:
            raise InvalidFieldError(('tags', index, 'name'), f'tag {tag.name!r} is listed twice')
        seen.add(key)


def validate_yields(recipe: Recipe, *, stored: bool = False, before: Recipe | None = None) -> None:
    """Raise InvalidFieldError, naming the field, for the first yield rule the recipe breaks; part of `validate_recipe`.

    The main yield is a quantity and unit or a label, its text not blank, its quantity above 0; extra yields need a
    main yield, none is a multiple's word, and each is in its own measure, none by weight beside a measured weight.
    `stored` and `before` as for `validate_recipe`. A variant's own yields (patch v2) are checked with this against the
    variant as resolved, with its measured weight.
    """
    for name in ('yield_unit', 'yield_label'):
        if _blank(getattr(recipe, name)):
            raise InvalidFieldError((name,), f'{name} must not be blank; leave it out instead')
    if recipe.yield_quantity is not None and recipe.yield_label is not None:
        raise InvalidFieldError(('yield_label',), 'a yield is a quantity and unit or a label, not both')
    _check_positive(recipe.yield_quantity, ('yield_quantity',))
    _validate_extra_yields(recipe)
    if not stored:
        _check_yields_distinct(recipe, before)


def check_name_length(name: str, loc: tuple[str | int, ...]) -> None:
    """Refuse a recipe's title or a variant's name of more than `MAX_TITLE` characters, the spaces around it aside."""
    if (length := len(name.strip())) > MAX_TITLE:
        raise InvalidFieldError(loc, f'at most {MAX_TITLE} characters, and this is {length}: shorten it')


# Each free-text field of a recipe, a line and a step: its cap, and what an error calls it (#365).
RECIPE_TEXT_CAPS = (
    ('description', MAX_DESCRIPTION, 'the description'),
    ('yield_unit', MAX_SHORT_TEXT, 'the yield unit'),
    ('yield_label', MAX_SHORT_TEXT, 'the yield label'),
    ('tin_size', MAX_SHORT_TEXT, 'the tin size'),
    ('source', MAX_SOURCE, 'the source'),
    ('notes', MAX_NOTES, 'the notes'),
)
"""A recipe's own free-text fields with their caps and names in an error; a variant's `set_meta` obeys them too."""
LINE_TEXT_CAPS = (
    ('group_label', MAX_SHORT_TEXT, "a group's name"),
    ('unit', MAX_SHORT_TEXT, "a line's unit"),
    ('prep_note', MAX_PREP_NOTE, 'a prep note'),
)
"""A line's free-text fields, each with its cap and its name in an error; a variant's patch lines obey them too."""


def check_text_length(
    text: str | None, cap: int, loc: tuple[str | int, ...], name: str, *, kept: Collection[str | None] = ()
) -> None:
    """Refuse `text` of more than `cap` characters, the spaces around it aside, unless it is one of `kept`: as stored.

    Compared without the spaces around them too: the web form trims what it sends, so a stored step ending in a
    newline comes back without it, unchanged. Nothing is cut to fit: the error names the field and the cap, for the
    cook to shorten it.
    """
    if text is None:
        return
    if (length := len(text.strip())) > cap and text.strip() not in {old.strip() for old in kept if old is not None}:
        raise InvalidFieldError(loc, f'at most {cap:,} characters for {name}, and this is {length:,}: shorten it')


def check_line_text_lengths(
    line: IngredientLine, loc: tuple[str | int, ...], *, kept: Mapping[str, Collection[str | None]]
) -> None:
    """Refuse a line's free text past its cap (`LINE_TEXT_CAPS`); `kept` holds each field's stored values."""
    for name, cap, called in LINE_TEXT_CAPS:
        check_text_length(getattr(line, name), cap, (*loc, name), called, kept=kept.get(name, ()))


def _check_text_lengths(recipe: Recipe, before: Recipe | None) -> None:
    """The recipe's free text within its caps, but for a value as `before` has it: a recipe's field as it was, or any
    of its lines' or steps' (so a line or step moved, or given a new id, keeps its text)."""
    for name, cap, called in RECIPE_TEXT_CAPS:
        check_text_length(
            getattr(recipe, name), cap, (name,), called, kept=() if before is None else (getattr(before, name),)
        )
    stored_lines = before.lines if before is not None else ()
    kept = {name: {getattr(line, name) for line in stored_lines} for name, _, _ in LINE_TEXT_CAPS}
    for index, line in enumerate(recipe.lines):
        check_line_text_lengths(line, ('lines', index), kept=kept)
    texts: set[str] = {step.text for step in before.steps} if before is not None else set()
    for index, step in enumerate(recipe.steps):
        check_step_text_length(step.text, ('steps', index, 'text'), kept=texts)


def check_step_text_length(text: str, loc: tuple[str | int, ...], *, kept: Collection[str]) -> None:
    """Refuse a step's text past `MAX_STEP_TEXT`, unless it is one of `kept`, the stored steps' texts."""
    check_text_length(text, MAX_STEP_TEXT, loc, 'a step', kept=kept)


def _check_positive(value: float | None, loc: tuple[str | int, ...]) -> None:
    if value is not None and not (math.isfinite(value) and value > 0):  # also refuses NaN
        raise InvalidFieldError(loc, f'{loc[-1]} must be a number above 0')


def _check_time(seconds: int | None, loc: tuple[str | int, ...]) -> None:
    if seconds is not None and not 0 <= seconds <= MAX_DURATION_S:
        raise InvalidFieldError(loc, f'{loc[-1]} must be from 0 to {MAX_DURATION_S} seconds')


def _validate_aliases(recipe: Recipe) -> None:
    """At most MAX_ALIASES, each with a letter or digit, at most MAX_ALIAS_LENGTH, none twice and none the title."""
    if len(recipe.aliases) > MAX_ALIASES:
        raise InvalidFieldError(('aliases',), f'a recipe has at most {MAX_ALIASES} other names')
    seen = {recipe_name_key(recipe.title)}
    for index, alias in enumerate(recipe.aliases):
        loc = ('aliases', index)
        key = recipe_name_key(alias)
        if not key:
            raise InvalidFieldError(loc, 'another name needs a letter or a digit')
        if len(alias) > MAX_ALIAS_LENGTH:
            raise InvalidFieldError(loc, f'another name is at most {MAX_ALIAS_LENGTH} characters')
        if key in seen:
            same = 'the title' if key == recipe_name_key(recipe.title) else 'another name above it'
            raise InvalidFieldError(loc, f'{alias!r} is the same name as {same}')
        seen.add(key)


def _validate_extra_yields(recipe: Recipe) -> None:
    """At most MAX_EXTRA_YIELDS, beside a main yield; each a positive quantity in a unit, its note and tin not blank."""
    extras = recipe.extra_yields
    if not extras:
        return
    if len(extras) > MAX_EXTRA_YIELDS:
        raise InvalidFieldError(('extra_yields',), f'a recipe has at most {MAX_EXTRA_YIELDS} extra yields')
    if recipe.yield_quantity is None and recipe.yield_label is None:
        raise InvalidFieldError(
            ('extra_yields',),
            (
                'this recipe has extra yields, which need a main yield: give one (the first of them, say), or remove '
                'the extra yields first'
            ),
        )
    for index, extra in enumerate(extras):
        loc = ('extra_yields', index)
        if not (math.isfinite(extra.quantity) and extra.quantity > 0):  # also refuses NaN
            raise InvalidFieldError((*loc, 'quantity'), 'an extra yield is a number above 0')
        for name in ('unit', 'note', 'tin'):
            value = getattr(extra, name)
            if value is None:
                continue
            if _blank(value) or not value.strip():
                raise InvalidFieldError((*loc, name), f'{name} must not be blank; leave it out instead')
            if len(value) > MAX_EXTRA_YIELD_TEXT:
                raise InvalidFieldError((*loc, name), f'{name} is at most {MAX_EXTRA_YIELD_TEXT} characters')
        # A line in batches (or 'x') is a multiple, or a share of the main yield's batches: never of this yield.
        if is_multiple_unit(extra.unit):
            raise InvalidFieldError(
                (*loc, 'unit'),
                f'{extra.unit!r} reads as a multiple of the whole recipe, so no line could take it from an extra '
                'yield; make it the main yield, or leave it out',
            )


def _check_yields_distinct(recipe: Recipe, before: Recipe | None) -> None:
    """Each yield in its own measure, so an amount fits one at most and none is chosen by list order (#257).

    "3 cups" of a batch making 1.5 l or 6 cups would be 0.47 or 0.5 of it: two yields in one measure are refused,
    as is a weight beside a measured weight, which a weight is taken against first. What the recipe held `before` the
    edit, in the same order, is left alone; a main yield by weight was no such extra yield, so moving it there is not.
    """
    stored = _yields(before) if before is not None else []

    def kept(first: tuple[float, str], second: tuple[float, str]) -> bool:
        return first in stored and second in stored and stored.index(first) < stored.index(second)

    # The extra yields that already stood beside this same measured weight.
    same_weight = before is not None and before.measured_weight_g == recipe.measured_weight_g
    weighed = (
        [(extra.quantity, extra.unit) for extra in before.extra_yields] if before is not None and same_weight else []
    )
    taken = _yields(replace(recipe, extra_yields=()))
    for index, extra in enumerate(recipe.extra_yields):
        loc = ('extra_yields', index, 'unit')
        this = (extra.quantity, extra.unit)
        for one in taken:
            other = one[1]
            if same_measure(extra.unit, other) and not kept(one, this):
                raise InvalidFieldError(
                    loc,
                    f'{extra.unit!r} measures the batch as {other!r}, another of its yields, does, so an amount in '
                    'it could be taken from either; give each yield its own measure (such as cups and cupcakes)',
                )
        if recipe.measured_weight_g is not None and _is_weight(extra.unit) and this not in weighed:
            raise InvalidFieldError(
                loc,
                f'{extra.unit!r} is a weight, and an amount by weight is taken from the measured weight; '
                'leave this yield out, or the measured weight',
            )
        taken.append(this)


def _yields(recipe: Recipe) -> list[tuple[float, str]]:
    """The main yield, if it has a quantity, then the extra yields, each as (quantity, unit)."""
    main = (
        []
        if recipe.yield_quantity is None or recipe.yield_unit is None
        else [(recipe.yield_quantity, recipe.yield_unit)]
    )
    return [*main, *((extra.quantity, extra.unit) for extra in recipe.extra_yields)]


def same_measure(unit: str, other: str) -> bool:
    """Whether an amount in `unit` converts to `other` without guessing: the same word (singular or
    plural), or units of one kind."""
    try:
        first, second = get_unit(unit), get_unit(other)
    except UnknownUnitError:
        return fold_unit(unit) == fold_unit(other)
    try:
        convert(Quantity(1, first), second)
    except UnitError:
        return False
    return True


def _is_weight(unit: str) -> bool:
    try:
        return get_unit(unit).dimension == Dimension.MASS
    except UnknownUnitError:
        return False


def _validate_servings_and_weight(recipe: Recipe) -> None:
    low, high, weight = recipe.servings_low, recipe.servings_high, recipe.measured_weight_g
    for name, value in (('servings_low', low), ('servings_high', high)):
        if value is not None and not (value > 0 and float(value).is_integer()):
            raise InvalidFieldError((name,), f'{name} must be a whole number above 0')
        if value is not None and value > MAX_SERVINGS:
            raise InvalidFieldError((name,), f'{name} is at most {MAX_SERVINGS}')
    if high is not None and low is None:
        raise InvalidFieldError(('servings_high',), 'servings_high needs servings_low: a range has a low end')
    if high is not None and low is not None and high < low:
        raise InvalidFieldError(('servings_high',), 'servings_high must not be below servings_low')
    if weight is not None and not (weight > 0 and math.isfinite(weight)):  # also refuses NaN
        raise InvalidFieldError(('measured_weight_g',), 'measured_weight_g must be a positive number of grams')


def _validate_lines(lines: tuple[IngredientLine, ...], *, stored: bool, before: Recipe | None) -> None:
    kept = {line.id: _amount_as_entered(line) for line in before.lines} if before is not None else {}
    seen: set[str] = set()
    for index, line in enumerate(lines):
        if line.id in seen:
            raise InvalidFieldError(('lines', index, 'id'), f'line {line.id} is listed twice')
        seen.add(line.id)
        validate_line(line, ('lines', index), stored=stored or kept.get(line.id) == _amount_as_entered(line))


def _amount_as_entered(line: IngredientLine) -> tuple[str | None, float | None, str | None]:
    return line.quantity_text, line.quantity, line.unit


def validate_line(line: IngredientLine, loc: tuple[str | int, ...], *, stored: bool = False) -> None:
    """Raise InvalidFieldError at `loc` + the field for the first per-line rule `line` breaks.

    The rules a line obeys wherever it is stored: in a recipe, or in a variant's patch. `stored`: see
    `validate_recipe`.
    """
    if (line.ingredient_id is None) == (line.sub_recipe_id is None):
        raise InvalidFieldError((*loc, 'ingredient_id'), 'a line names exactly one of ingredient_id and sub_recipe_id')
    if line.sub_recipe_variant_id is not None and line.sub_recipe_id is None:
        raise InvalidFieldError((*loc, 'sub_recipe_variant_id'), 'only a sub-recipe line can name a variant')
    if line.item_size is not None and line.ingredient_id is None:
        raise InvalidFieldError((*loc, 'item_size'), 'only an ingredient line has an item size')
    _check_positive(line.quantity, (*loc, 'quantity'))
    # A factor is one number: the high end of "200-300 g" would pass for an exact 300 g. Text that
    # merely looks like a range ("200 to about 300") is refused too, rather than guessed at.
    if line.sub_recipe_id is not None and range_low_end(line.quantity_text) is not None:
        raise InvalidFieldError(
            (*loc, 'quantity_text'), 'a sub-recipe line takes a single amount or multiple, not a range'
        )
    # Display and scaling read a range's low end from the typed text: stale text would show wrong amounts.
    if (problem := quantity_text_problem(line.quantity_text, line.quantity, line.unit, stored=stored)) is not None:
        # A number typed with no quantity is a missing quantity, not wrong text.
        field = 'quantity' if line.quantity is None else 'quantity_text'
        raise InvalidFieldError((*loc, field), problem)
    # A bare sub-recipe number is a multiple; "3 pieces" typed with no unit would silently become 3x.
    if (
        line.sub_recipe_id is not None
        and _bare(line.unit)
        and line.quantity is not None
        and not _names_no_unit(line.quantity_text)
    ):
        raise InvalidFieldError(
            (*loc, 'unit'),
            f'{line.quantity_text!r} names {words_after_number(line.quantity_text)!r}, but the line has no unit; '
            'set the unit, or use "x" for a multiple of the recipe',
        )
    # Likewise "400 g" typed on a multiple: the text names an amount, so 400 whole recipes would be a guess.
    if (
        line.sub_recipe_id is not None
        and is_multiple_unit(line.unit)
        and line.quantity is not None
        and not _names_no_unit(line.quantity_text)
    ):
        raise InvalidFieldError(
            (*loc, 'unit'),
            f'{line.quantity_text!r} names {words_after_number(line.quantity_text)!r}, but the line asks for a '
            'multiple of the recipe; set the unit to that, or type only the number of times',
        )


def quantity_given_by_text(
    quantity_text: str | None,
    unit: str | None,
    *,
    sub_recipe: bool,
    loc: tuple[str | int, ...],
    check_unit: bool = True,
) -> float | None:
    """The quantity a line's typed text gives in `unit`, for a line sent without one; None when the text has no number.

    Text that can't give a usable one ("1,000", "3-2", zero, a number too large to store, or a range
    on a sub-recipe line) is refused with InvalidFieldError at `loc` + 'quantity_text'. So is text naming
    a unit other than the line's ("1/2 cup" on a line in g, which would store 0.5 g; "200 g" on a line with no
    unit, 200 pieces; `text_unit_problem`),
    unless `check_unit` is False: a line read back from an export is read as it always was, "1 lb 2 oz" as 1 too.
    """
    try:
        # A sub-recipe line is a multiple of that recipe, so it must be one number, not a range.
        quantity = quantity_from_text(quantity_text, unit=unit, allow_range=not sub_recipe, sum_parts=check_unit)
    except QuantityTextError as error:
        raise InvalidFieldError((*loc, 'quantity_text'), str(error)) from None
    # A sub-recipe line with no unit is a multiple, and text naming a unit there has its own refusal (`validate_line`).
    if (
        quantity is not None
        and check_unit
        and not (sub_recipe and _bare(unit))
        and (mismatch := text_unit_problem(quantity_text, unit)) is not None
    ):
        raise InvalidFieldError((*loc, 'quantity_text'), mismatch.message)
    # The same bounds as a quantity sent as a number, whatever the reader gives.
    if quantity is not None and not (math.isfinite(quantity) and quantity > 0):
        raise InvalidFieldError((*loc, 'quantity_text'), f'{quantity_text!r} gives no usable quantity')
    return quantity


def _validate_steps(steps: tuple[Step, ...], lines: dict[str, IngredientLine]) -> None:
    earlier: set[str] = set()
    for index, step in enumerate(steps):
        if step.id in earlier:
            raise InvalidFieldError(('steps', index, 'id'), f'step {step.id} is listed twice')
        if _blank(step.text):
            raise InvalidFieldError(('steps', index, 'text'), 'step text must not be blank')
        _check_time(step.duration_s, ('steps', index, 'duration_s'))
        if step.temperature is not None and not math.isfinite(step.temperature):
            raise InvalidFieldError(('steps', index, 'temperature'), 'temperature must be a finite number')
        if (step.temperature is None) != (step.temperature_unit is None):
            raise InvalidFieldError(
                ('steps', index, 'temperature_unit'), 'temperature and temperature_unit go together'
            )
        _validate_inputs(('steps', index, 'input_line_ids'), step.input_line_ids, set(lines), 'a line of this recipe')
        _validate_inputs(('steps', index, 'input_step_ids'), step.input_step_ids, earlier, 'an earlier step')
        _validate_portions(('steps', index, 'portions'), step, lines)
        earlier.add(step.id)


def _validate_inputs(loc: tuple[str | int, ...], ids: tuple[str, ...], allowed: set[str], what: str) -> None:
    seen: set[str] = set()
    for index, input_id in enumerate(ids):
        if input_id not in allowed:
            raise InvalidFieldError((*loc, index), f'step input {input_id} is not {what}')
        if input_id in seen:
            raise InvalidFieldError((*loc, index), f'step input {input_id} is listed twice')
        seen.add(input_id)


def _validate_portions(loc: tuple[str | int, ...], step: Step, lines: dict[str, IngredientLine]) -> None:
    """The step's portions: each for one of its inputs, once, and a value its kind and input can take."""
    seen: set[str] = set()
    for index, (input_id, portion) in enumerate(step.portions):
        at = (*loc, index)
        if input_id not in step.input_line_ids and input_id not in step.input_step_ids:
            raise InvalidFieldError(at, f'a portion of {input_id}, which is not an input of this step')
        if input_id in seen:
            raise InvalidFieldError(at, f'input {input_id} has two portions')
        seen.add(input_id)
        if not (math.isfinite(portion.value) and portion.value > 0):
            raise InvalidFieldError((*at, 'value'), 'a portion must be a number above zero')
        if portion.kind == 'fraction' and portion.value > 1:
            raise InvalidFieldError((*at, 'value'), 'a fraction is at most 1, the whole')
        if portion.kind == 'amount' and input_id in step.input_step_ids:
            raise InvalidFieldError((*at, 'kind'), "an earlier step's output has no amount; give a fraction")
        if portion.kind == 'amount' and lines[input_id].quantity is None:
            raise InvalidFieldError((*at, 'kind'), 'the line has no amount to take from; give a fraction')
