"""Propose a variant's patch from an import draft: compare a base recipe with the draft as the review would save it.

A draft is read into a recipe first (`read_draft`): each line and step the cook could save as it stands, with a
fresh id, and a **problem** for each one the draft cannot express (an unmatched ingredient, an unparsed or unsure
amount, a step's unreadable portion). A line with a problem is never guessed at (rule 7): it is left out of the
comparison and reported, and the proposal is not complete until the cook fixes it.

`propose` then pairs the base's lines and steps with the draft's and writes the operations of patch format v1
(ADR-0003) that turn one into the other. No new operation is needed and none is invented: what v1 cannot say (a
yield, a tin, notes, a new order of the lines) is listed in `Proposal.not_expressed`, and the variant keeps its
base's. Each pairing records whether it is **certain** or a **guess**, so a review can show the guesses to fix:

- lines pair by ingredient (or sub-recipe) id in their group: certain. A sub-recipe's line pairs with the one of the
  same variant first (for a changes-only line with no group, in any group: a guess, the first of them when several
  groups have it); with none, the pairing in its group is a guess when there is another line it could be, there or,
  in the same variant, in another group. The same ingredient in another group pairs only when it is the one
  candidate both ways: a guess. While a line's pairing is such a guess, the removal of another line of its recipe is
  one too.
- an unpaired base line and an unpaired draft line pair as a swap (`replace_line`, which keeps the steps' links to
  the line) only when both are in the same group and they sit in the same place between paired lines, or their
  ingredients are in the same top category, each the other's single best candidate: a guess. Otherwise the base
  line is removed and the draft's added.
- steps pair by the same text (folded): certain; else by similar text and the same place: a guess.

A draft written as the variant's changes only (a model's reading of a variant beside its base, which transcribes
only the lines and steps it adds or replaces, unless the source writes it out in full) is compared
with `whole=False`: what the draft does not list is kept from the base, never removed, and only the same top
category pairs a swap.

The draft's silence is never a claim: a step with no inputs keeps the base step's, a time or a duration the draft
leaves empty keeps the base's, and a tag the base has and the draft lacks is kept. Pure: no database, no FastAPI.
"""

import difflib
import math
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any, Literal

from recipeasy.domain.catalogue import Tag
from recipeasy.domain.display import entered_amount
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.limits import MAX_DURATION_S, MAX_QUANTITY_TEXT, MAX_SCALE_FACTOR, MIN_SCALE_FACTOR
from recipeasy.domain.names import fold, name_key
from recipeasy.domain.patch import (
    FORMAT_VERSION,
    AddLine,
    AddStep,
    AddTag,
    LineBody,
    NewLine,
    NewStep,
    Operation,
    PortionBody,
    RemoveLine,
    RemoveStep,
    ReplaceLine,
    ReplaceStep,
    RescaleLine,
    SetMeta,
    StepBody,
    SwitchSubVariant,
    parse_operations,
)
from recipeasy.domain.portions import read_portion
from recipeasy.domain.ranges import form_amount_text, range_low_end
from recipeasy.domain.recipe import ExtraYield, IngredientLine, Portion, Recipe, Step, is_multiple_unit
from recipeasy.domain.recipe import quantity_given_by_text as _quantity_given_by_text
from recipeasy.domain.units import UnknownUnitError, get_unit

__all__ = [
    'META_FIELDS',
    'NOT_EXPRESSED_FIELDS',
    'DraftReading',
    'LinePairing',
    'Problem',
    'ProblemReason',
    'Proposal',
    'StepPairing',
    'UnreadLine',
    'propose',
    'read_draft',
    'unread_lines',
]

META_FIELDS = ('work_time_s', 'total_time_s', 'complexity', 'measured_weight_g')
"""The recipe fields a `set_meta` sets one by one; servings are set as a pair beside them."""

NOT_EXPRESSED_FIELDS = (
    'yield',
    'extra_yields',
    'tin_size',
    'description',
    'notes',
    'line_order',
    'step_order',
)
"""What a draft may change that patch format v1 has no operation for, as `Proposal.not_expressed` lists it: the
variant keeps its base's. A text field added here is compared by its name; one of another kind needs its own case in
`_not_expressed`."""

# Similar enough to pair two steps of different text: a word-level ratio (difflib), and lower when the steps are also
# in the same place between paired steps.
_SIMILAR = 0.6
_SIMILAR_IN_PLACE = 0.3


class ProblemReason(StrEnum):
    """Why part of a draft is not in the proposal: what the cook must fix before it can be."""

    UNPARSED = 'unparsed'  # a line kept only as its text
    NO_INGREDIENT = 'no_ingredient'  # a line that names no catalogue ingredient or recipe yet
    UNSURE = 'unsure'  # a part the import could not read (low) and the cook has not checked
    AMOUNT = 'amount'  # a line's amount text that cannot be read
    NO_TEXT = 'no_text'  # a step with no text
    PORTION = 'portion'  # a step's portion text that cannot be read against its input
    NO_NAME = 'no_name'  # a draft with no title, which would be the variant's name
    NEW_TAG = 'new_tag'  # a tag the library does not have, and the cook has not asked to create
    META = 'meta'  # a time, servings or weight a variant cannot set (out of range)
    CHANGES_TEXT = 'changes_text'  # a change the source states in words, which the draft may not list
    CUT_OFF = 'cut_off'  # a version the document cuts off: the draft misses part of it
    MOSTLY_REMOVED = 'mostly_removed'  # a version read as whole that has at most half the base's lines or steps
    KEPT_UNSAID = 'kept_unsaid'  # a version not read as whole that says no change: what it lacks is kept
    REFUSED = 'refused'  # a base, all read, that a rule every recipe follows refuses
    DOES_NOT_APPLY = 'does_not_apply'  # an operation stale on the base it was proposed for (never expected)


@dataclass(frozen=True)
class Problem:
    """Part of the draft the proposal leaves out, and why; `index` is the line's or step's place in the draft."""

    part: Literal['line', 'step', 'recipe', 'tag']
    index: int | None
    reason: ProblemReason
    message: str
    field: str | None = None  # a recipe field, a line or step part, or a tag's name


@dataclass(frozen=True)
class DraftReading:
    """A draft read as the review would save it: the recipe it can express, and what it cannot.

    `line_index` and `step_index` give each of `recipe`'s lines and steps their place in the draft. `unread_names`
    are the draft names of lines left out with a problem, by draft index: a base line of that name is kept rather
    than removed. `unsure` lists the recipe fields read low and not checked.
    """

    recipe: Recipe
    line_index: tuple[int, ...]
    step_index: tuple[int, ...]
    problems: tuple[Problem, ...]
    unread_names: Mapping[int, str] = field(default_factory=dict[int, str])
    unsure: frozenset[str] = frozenset()
    changes: tuple[str, ...] = ()  # the variant's differences from its base, as the source words them
    from_model: bool = False  # a model said it is a version of another recipe, rather than the cook
    cut_off: bool = False  # the document begins or ends within it
    line_count: int = 0  # every line and step of the draft, the ones left out with a problem too
    step_count: int = 0


@dataclass(frozen=True)
class UnreadLine:
    """A line of a base's draft left out of its reading with a problem (#318): shown, but never paired or guessed at."""

    index: int  # its place in the draft
    text: str
    reason: ProblemReason
    after_line_id: str | None  # the line read just before it; None when it comes first
    group_label: str | None


Change = Literal['same', 'rescale', 'replace', 'swap', 'add', 'remove', 'kept']
LineBasis = Literal['ingredient', 'ingredient_other_group', 'place', 'category', 'place_and_category', 'name', 'cook']


@dataclass(frozen=True)
class LinePairing:
    """How a base line and a draft line were matched, and what the proposal does with them.

    A base line alone is removed (or `kept`, in a changes-only draft or when a line of its name could not be read);
    a draft line alone is added. `certain` is False for a guess the cook should check.
    """

    base_line_id: str | None
    draft_line: int | None
    change: Change
    certain: bool
    basis: LineBasis | None = None


StepBasis = Literal['text', 'similar_text', 'place', 'cook']


@dataclass(frozen=True)
class StepPairing:
    """How a base step and a draft step were matched, and what the proposal does with them."""

    base_step_id: str | None
    draft_step: int | None
    change: Change
    certain: bool
    basis: StepBasis | None = None


@dataclass(frozen=True)
class Proposal:
    """The patch proposed for a draft against a base, with how each part was paired and what is left out."""

    name: str | None
    operations: tuple[Operation, ...]
    lines: tuple[LinePairing, ...]
    steps: tuple[StepPairing, ...]
    problems: tuple[Problem, ...]
    not_expressed: tuple[str, ...]
    new_tags: tuple[Tag, ...] = ()  # the cook asked to create these (#448): the save does, and adds them


# ---- reading a draft ----


def read_draft(draft: Mapping[str, Any], *, recipe_id: str, mint: Callable[[str, int], str]) -> DraftReading:
    """The recipe a stored draft (version 1) expresses as the review would save it, and the problems it has.

    `mint(kind, index)` gives the id of the draft's `index`th 'line', 'step' or 'tag'. A line left out with a problem
    leaves the step inputs naming it out too; a step's unreadable portion is left out, its input kept.
    """
    problems: list[Problem] = []
    unread: dict[int, str] = {}
    lines: list[IngredientLine] = []
    line_index: list[int] = []
    line_ids: dict[int, str] = {}
    for index, raw in enumerate(draft.get('lines') or ()):
        line = _read_line(raw, index, mint('line', index), problems)
        if line is None:
            if raw.get('name'):
                unread[index] = raw['name']
            continue
        line_ids[index] = line.id
        line_index.append(index)
        lines.append(replace(line, position=len(lines)))
    by_id = {line.id: line for line in lines}
    steps: list[Step] = []
    step_index: list[int] = []
    step_ids: dict[int, str] = {}
    for index, raw in enumerate(draft.get('steps') or ()):
        step = _read_step(raw, index, mint('step', index), line_ids, step_ids, by_id, problems)
        if step is None:
            continue
        step_ids[index] = step.id
        step_index.append(index)
        steps.append(replace(step, position=len(steps)))
    recipe = _read_recipe(draft, recipe_id, tuple(lines), tuple(steps), mint, problems)
    checked: set[str] = set(draft.get('checked') or ())
    confidence: dict[str, str] = draft.get('confidence') or {}
    unsure = frozenset(part for part, level in confidence.items() if level == 'low' and part not in checked)
    changes = tuple(draft.get('variant_changes') or ())
    return DraftReading(
        recipe,
        tuple(line_index),
        tuple(step_index),
        tuple(problems),
        unread,
        unsure,
        changes,
        from_model=bool(draft.get('variant_of_import') or draft.get('variant_complete')),
        cut_off=bool(draft.get('variant_cut_off')),
        line_count=len(draft.get('lines') or ()),
        step_count=len(draft.get('steps') or ()),
    )


def unread_lines(draft: Mapping[str, Any], reading: DraftReading) -> tuple[UnreadLine, ...]:
    """The lines `reading` left out of the draft it was made from, in order, each with where it sits."""
    raw_lines = draft.get('lines') or ()
    found: list[UnreadLine] = []
    for problem in reading.problems:
        if problem.part != 'line' or problem.index is None:
            continue
        raw = raw_lines[problem.index]
        text = raw.get('text') or raw.get('name') or f'line {problem.index + 1}'
        if problem.reason is ProblemReason.NO_INGREDIENT and raw.get('name'):
            # As the cook has it now: the amount may have been edited since the source's words were read.
            text = ' '.join(part for part in (_raw_amount(raw), raw['name']) if part)
            text += f', {raw["prep_note"]}' if raw.get('prep_note') else ''
            text += ' (optional)' if raw.get('optional') else ''
        before = [
            line.id for line, at in zip(reading.recipe.lines, reading.line_index, strict=True) if at < problem.index
        ]
        found.append(
            UnreadLine(problem.index, text, problem.reason, before[-1] if before else None, raw.get('group_label'))
        )
    return tuple(found)


def _raw_amount(raw: Mapping[str, Any]) -> str | None:
    """A draft line's amount and unit, as `entered_amount` says them; its text when that gives no usable number."""
    quantity = raw.get('quantity')
    if quantity is None:
        try:
            quantity = _quantity_given_by_text(raw.get('quantity_text'), raw.get('unit'), sub_recipe=False, loc=())
        except InvalidFieldError:
            return raw.get('quantity_text')
    elif not (math.isfinite(quantity) and quantity > 0):
        return raw.get('quantity_text')
    return entered_amount(
        IngredientLine(
            id='', position=0, quantity_text=raw.get('quantity_text'), quantity=quantity, unit=raw.get('unit')
        )
    )


def _unsure_parts(raw: Mapping[str, Any]) -> list[str]:
    checked: set[str] = set(raw.get('checked') or ())
    confidence: dict[str, str] = raw.get('confidence') or {}
    return [part for part, level in confidence.items() if level == 'low' and part not in checked]


def _read_line(raw: Mapping[str, Any], index: int, line_id: str, problems: list[Problem]) -> IngredientLine | None:
    text = raw.get('text') or raw.get('name') or f'line {index + 1}'
    if raw.get('status') == 'unparsed':
        problems.append(Problem('line', index, ProblemReason.UNPARSED, f'"{text}" was not read: fix it by hand'))
        return None
    if raw.get('ingredient_id') is None and raw.get('sub_recipe_id') is None:
        problems.append(
            Problem('line', index, ProblemReason.NO_INGREDIENT, f'"{text}" names no ingredient yet: pick or create one')
        )
        return None
    if unsure := _unsure_parts(raw):
        problems.append(
            Problem(
                'line',
                index,
                ProblemReason.UNSURE,
                f'"{text}": the import could not read its {", ".join(unsure)}; check it',
                field=unsure[0],
            )
        )
        return None
    quantity = raw.get('quantity')
    if quantity is None and raw.get('quantity_text'):
        try:
            quantity = _quantity_given_by_text(
                raw['quantity_text'], raw.get('unit'), sub_recipe=raw.get('sub_recipe_id') is not None, loc=()
            )
        except InvalidFieldError as error:
            problems.append(Problem('line', index, ProblemReason.AMOUNT, f'"{text}": {error.message}'))
            return None
    # A draft is looser than a recipe: an amount a line (or a patch's line body) cannot hold is the cook's to fix.
    if (quantity is not None and not (math.isfinite(quantity) and quantity > 0)) or len(
        raw.get('quantity_text') or ''
    ) > MAX_QUANTITY_TEXT:
        problems.append(Problem('line', index, ProblemReason.AMOUNT, f'"{text}": the amount cannot be saved as it is'))
        return None
    return IngredientLine(
        id=line_id,
        position=0,
        group_label=raw.get('group_label'),
        quantity_text=form_amount_text(raw.get('quantity_text'), quantity, raw.get('unit')),
        quantity=quantity,
        unit=raw.get('unit'),
        item_size=raw.get('item_size'),
        ingredient_id=raw.get('ingredient_id'),
        ingredient_name=raw.get('name'),
        sub_recipe_id=raw.get('sub_recipe_id'),
        sub_recipe_variant_id=raw.get('sub_recipe_variant_id'),
        optional=bool(raw.get('optional')),
        prep_note=raw.get('prep_note'),
    )


def _read_step(
    raw: Mapping[str, Any],
    index: int,
    step_id: str,
    line_ids: Mapping[int, str],
    step_ids: Mapping[int, str],
    lines: Mapping[str, IngredientLine],
    problems: list[Problem],
) -> Step | None:
    text = (raw.get('text') or '').strip()
    if not name_key(text):
        problems.append(Problem('step', index, ProblemReason.NO_TEXT, f'step {index + 1} has no text'))
        return None
    if unsure := _unsure_parts(raw):
        # The text is kept: a step is still worth comparing, and the part read low is simply unset.
        problems.append(
            Problem(
                'step',
                index,
                ProblemReason.UNSURE,
                f'step {index + 1}: the import could not read its {", ".join(unsure)}; check it',
                field=unsure[0],
            )
        )
    input_lines = tuple(dict.fromkeys(line_ids[i] for i in raw.get('input_lines') or () if i in line_ids))
    input_steps = tuple(dict.fromkeys(step_ids[i] for i in raw.get('input_steps') or () if i in step_ids))
    portions: list[tuple[str, Portion]] = []
    for portion in raw.get('portions') or ():
        if portion.get('line') is not None:
            input_id = line_ids.get(portion['line'])
            if input_id is None or input_id not in input_lines:
                continue
            line: IngredientLine | None = lines[input_id]
        else:
            input_id = step_ids.get(portion.get('step'))  # type: ignore[arg-type]
            if input_id is None or input_id not in input_steps:
                continue
            line = None
        try:
            portions.append((input_id, read_portion(portion['text'], line, ())))
        except InvalidFieldError as error:
            problems.append(
                Problem('step', index, ProblemReason.PORTION, f'step {index + 1}: "{portion["text"]}": {error.message}')
            )
    duration = raw.get('duration_s')
    if duration is not None and duration > MAX_DURATION_S:
        problems.append(
            Problem('step', index, ProblemReason.UNSURE, f'step {index + 1}: its time is too long', field='duration_s')
        )
        duration = None
    temperature, temperature_unit = raw.get('temperature'), raw.get('temperature_unit')
    if temperature is not None and not math.isfinite(temperature):
        temperature = None
    if temperature is None:
        temperature_unit = None
    elif temperature_unit is None:
        temperature_unit = 'C'  # as the review saves a temperature read with no unit
    return Step(
        id=step_id,
        position=0,
        text=text,
        duration_s=duration,
        temperature=temperature,
        temperature_unit=temperature_unit,
        input_line_ids=input_lines,
        input_step_ids=input_steps,
        portions=tuple(portions),
    )


def _read_recipe(
    draft: Mapping[str, Any],
    recipe_id: str,
    lines: tuple[IngredientLine, ...],
    steps: tuple[Step, ...],
    mint: Callable[[str, int], str],
    problems: list[Problem],
) -> Recipe:
    yield_quantity, yield_unit = draft.get('yield_quantity'), draft.get('yield_unit')
    if (yield_quantity is None) != (yield_unit is None):
        problems.append(
            Problem('recipe', None, ProblemReason.UNSURE, 'the yield needs both an amount and a unit', field='yield')
        )
        yield_quantity = yield_unit = None
    extra_yields: list[ExtraYield] = []
    for raw in draft.get('extra_yields') or ():
        if raw.get('quantity') is None or not raw.get('unit'):
            problems.append(
                Problem(
                    'recipe', None, ProblemReason.UNSURE, 'an extra yield has no amount or unit', field='extra_yields'
                )
            )
            continue
        extra_yields.append(
            ExtraYield(quantity=raw['quantity'], unit=raw['unit'], note=raw.get('note'), tin=raw.get('tin'))
        )
    return Recipe(
        id=recipe_id,
        title=draft.get('title') or '',
        description=draft.get('description'),
        yield_quantity=yield_quantity,
        yield_unit=yield_unit,
        yield_label=draft.get('yield_label'),
        extra_yields=tuple(extra_yields),
        aliases=tuple(draft.get('aliases') or ()),
        lines=lines,
        steps=steps,
        tin_size=draft.get('tin_size'),
        region=draft.get('region'),
        region_inferred=bool(draft.get('region_inferred')),
        servings_low=draft.get('servings_low'),
        servings_high=draft.get('servings_high'),
        measured_weight_g=draft.get('measured_weight_g'),
        work_time_s=draft.get('work_time_s'),
        total_time_s=draft.get('total_time_s'),
        complexity=draft.get('complexity'),
        source=draft.get('source'),
        notes=draft.get('notes'),
        tags=tuple(Tag(mint('tag', i), tag['name'], tag['kind']) for i, tag in enumerate(draft.get('tags') or ())),
    )


# ---- comparing ----


def propose(
    base: Recipe,
    draft: DraftReading,
    *,
    whole: bool = True,
    category_of: Callable[[str], str | None] = lambda ingredient_id: None,
    tags: Mapping[str, Tag] | None = None,
    create_tags: Collection[str] = (),
    new_id: Callable[[], str],
    line_pairs: Mapping[int, str | None] | None = None,
    step_pairs: Mapping[int, str | None] | None = None,
    base_unread: Sequence[UnreadLine] = (),
) -> Proposal:
    """The patch that turns `base` into the draft, with how each line and step was paired and what is left out.

    `whole`: the draft is the whole variant (what it lacks is removed); False for a draft of the changes only (what
    it lacks is kept). `category_of` gives an ingredient's top category id (None for none). `tags` are the library's
    tags by id, to add the draft's by name. `create_tags` names the draft's tags the cook asked to create: one the
    library lacks is in `Proposal.new_tags`, as it has no id for an operation yet. `new_id` mints the id of each line
    and step the patch adds.

    `line_pairs` and `step_pairs` are the cook's own pairings, by the draft's line or step index: the base line or
    step it is (certain, basis 'cook'), or None for none (an added one). They come first; the rest pair as above.
    An index the reading left out, or an id the base does not have, is the caller's to refuse: it is ignored here.

    `base_unread` are the lines of the base's draft that `base` is without: no swap is guessed for a draft
    line that may replace one, by its group.
    """
    problems = list(draft.problems)
    builder = _Builder(base, draft, whole, category_of, new_id, base_unread)
    builder.fix_pairs(line_pairs or {}, step_pairs or {})
    builder.pair_lines()
    builder.hold_unread_lines()  # before swaps: a held line is never swapped for another
    builder.pair_swaps()
    builder.line_operations()
    builder.pair_steps()
    builder.step_operations()
    operations = builder.operations
    tag_operations, new_tags = _tag_operations(base, draft.recipe, tags or {}, create_tags, problems)
    operations += tag_operations
    meta = _meta_operation(base, draft.recipe, draft.unsure, problems)
    if meta is not None:
        operations.append(meta)
    # What a changes-only draft leaves out is kept, so a removal the source states only in words ("leave out the
    # walnuts") would be lost: each such change is the cook's to check against the proposal, never assumed covered.
    # Beside a whole draft (#320) they are the best sign that it holds only changes after all.
    problems += [
        Problem(
            'recipe',
            None,
            ProblemReason.CHANGES_TEXT,
            f'the source says "{change}": check the proposal does this',
            field='variant_changes',
        )
        for change in draft.changes
    ]
    problems += _may_miss_parts(base, draft, whole)
    problems += _kept_unsaid(draft, whole, builder.line_pairings())
    name = (draft.recipe.title or '').strip() or None
    if name is None:
        problems.append(Problem('recipe', None, ProblemReason.NO_NAME, 'the draft has no title to name the variant'))
    return Proposal(
        name=name,
        operations=tuple(operations),
        lines=tuple(builder.line_pairings()),
        steps=tuple(builder.step_pairings()),
        problems=tuple(problems),
        not_expressed=_not_expressed(base, draft.recipe, builder.reordered()),
        new_tags=tuple(new_tags),
    )


def _may_miss_parts(base: Recipe, draft: DraftReading, whole: bool) -> list[Problem]:
    """Signs that a version a model read lacks part of what the source gives (#320), for the cook to check.

    One read as whole is asked about when it has at most half as many lines, or steps, as its base: no method, or
    one that only refers to the base's ("make as above"). Counts, not pairings, so that a swapped ingredient or a
    reworded method, which removes as much as it adds, is never asked about. A base the cook picked is not either.
    """
    found: list[Problem] = []
    if draft.cut_off:
        fate = 'removed' if whole else 'kept from the original recipe'
        message = f'the document cuts this version off, so what it does not show is {fate}: check the document'
        found.append(Problem('recipe', None, ProblemReason.CUT_OFF, message))
    if whole and draft.from_model:
        for field_name, one, has, had in (
            ('lines', 'ingredient', draft.line_count, len(base.lines)),
            ('steps', 'step', draft.step_count, len(base.steps)),
        ):
            if had and 2 * has <= had:
                count = f'{has or "no"} {one}{"" if has == 1 else "s"}'
                message = (
                    f'this version has {count} where the original recipe has {had}: check the document gives them all'
                )
                found.append(Problem('recipe', None, ProblemReason.MOSTLY_REMOVED, message, field=field_name))
    return found


def _kept_unsaid(draft: DraftReading, whole: bool, pairings: Sequence[LinePairing]) -> list[Problem]:
    """A linked version neither read as whole nor said to change anything, though base ingredients it lacks are kept.

    So a full ingredient list with "method as above" comes: kept, a vegan version would silently have the eggs. One
    with its changes in words, or cut off, is asked about already.
    """
    kept = sum(pairing.change == 'kept' for pairing in pairings)
    if whole or not draft.from_model or draft.changes or draft.cut_off or not kept:
        return []
    count = f'{kept} ingredient{"" if kept == 1 else "s"}'
    message = f'{count} it does not list would be kept from the original recipe: check the document uses them'
    return [Problem('recipe', None, ProblemReason.KEPT_UNSAID, message, field='lines')]


def _source_key(line: IngredientLine) -> tuple[str, str]:
    if line.ingredient_id is not None:
        return 'ingredient', line.ingredient_id
    return 'recipe', line.sub_recipe_id or ''


def _exact_key(line: IngredientLine) -> tuple[str, str, str | None]:
    """What a line uses, a sub-recipe's variant included."""
    return (*_source_key(line), line.sub_recipe_variant_id)


def _group(line: IngredientLine) -> str:
    return fold(line.group_label or '')


class _Builder:
    """The pairing and the operations, built in steps; indexes are into `base` and `draft.recipe`."""

    def __init__(
        self,
        base: Recipe,
        draft: DraftReading,
        whole: bool,
        category_of: Callable[[str], str | None],
        new_id: Callable[[], str],
        base_unread: Sequence[UnreadLine] = (),
    ) -> None:
        self.base, self.draft, self.whole = base, draft, whole
        self.category_of, self.new_id = category_of, new_id
        self.base_unread = base_unread
        self.blines, self.dlines = base.lines, draft.recipe.lines
        self.bsteps, self.dsteps = base.steps, draft.recipe.steps
        self.line_of_draft: dict[int, int] = {}  # draft line -> base line
        self.line_of_base: dict[int, int] = {}
        self.line_basis: dict[int, tuple[bool, str]] = {}  # by draft line
        self.held: set[int] = set()  # base lines kept because a line of their name could not be read
        self.fixed_lines: set[int] = set()  # draft lines the cook paired (or left unpaired): never paired again
        self.fixed_steps: set[int] = set()
        self.step_of_draft: dict[int, int] = {}
        self.step_of_base: dict[int, int] = {}
        self.step_basis: dict[int, tuple[bool, str]] = {}
        self.line_changes: dict[int, Change] = {}  # by draft line
        self.step_changes: dict[int, Change] = {}  # by draft step
        self.result_line_id: dict[int, str] = {}  # draft line -> its id in the variant
        self.result_step_id: dict[int, str] = {}
        self.removed_lines: set[str] = set()
        self.rescaled: dict[str, float] = {}  # base line id -> the factor the patch rescales it by
        self.removed_steps: set[str] = set()
        self.operations: list[Operation] = []

    def fix_pairs(self, line_pairs: Mapping[int, str | None], step_pairs: Mapping[int, str | None]) -> None:
        """Pair as the cook said, before anything is worked out: by draft index, to a base id or to none."""
        line_of = {draft_index: d for d, draft_index in enumerate(self.draft.line_index)}
        base_line = {line.id: b for b, line in enumerate(self.blines)}
        for draft_index, base_id in line_pairs.items():
            d = line_of.get(draft_index)
            b = base_line.get(base_id) if base_id is not None else None
            if d is None or (base_id is not None and b is None):
                continue
            self.fixed_lines.add(d)
            if b is not None and b not in self.line_of_base:
                self._pair_line(d, b, True, 'cook')
        step_of = {draft_index: d for d, draft_index in enumerate(self.draft.step_index)}
        base_step = {step.id: b for b, step in enumerate(self.bsteps)}
        for draft_index, base_id in step_pairs.items():
            d = step_of.get(draft_index)
            b = base_step.get(base_id) if base_id is not None else None
            if d is None or (base_id is not None and b is None):
                continue
            self.fixed_steps.add(d)
            if b is not None and b not in self.step_of_base:
                self.step_of_draft[d], self.step_of_base[b] = b, d
                self.step_basis[d] = (True, 'cook')

    # -- lines --

    def _pair_line(self, d: int, b: int, certain: bool, basis: str) -> None:
        self.line_of_draft[d], self.line_of_base[b] = b, d
        self.line_basis[d] = (certain, basis)

    def _same_group(self, b: int, d: int) -> bool:
        return self._group_fits(_group(self.blines[b]), d)

    def _group_fits(self, base_group: str, d: int) -> bool:
        draft_group = _group(self.dlines[d])
        # A changes-only draft often transcribes a line without its group: it may be any of the base's.
        return draft_group == base_group or (not self.whole and not draft_group)

    def _free_lines(self) -> tuple[list[int], list[int]]:
        """The base's and the draft's lines still to pair."""
        return (
            [b for b in range(len(self.blines)) if b not in self.line_of_base],
            [d for d in range(len(self.dlines)) if d not in self.line_of_draft and d not in self.fixed_lines],
        )

    def _any_group(self, d: int) -> bool:
        """Whether a draft line gives no group in a changes-only draft: it may be of any of the base's."""
        return not self.whole and not _group(self.dlines[d])

    def pair_lines(self) -> None:
        """Pair by ingredient in its group (certain), then across groups or with no group given (a guess).

        A recipe used twice is told apart by its variant first (#446): the line of the same variant wins, in its
        group, and in any group for a changes-only line that gives none. Without one, a line is still that recipe's
        in its group, but which is certain only when nothing else fits: see `_only_in_place`.
        """
        for d, line in enumerate(self.dlines):
            if d in self.fixed_lines:
                continue
            for b, base_line in enumerate(self.blines):
                if (
                    b not in self.line_of_base
                    and _exact_key(base_line) == _exact_key(line)
                    and _group(base_line) == _group(line)
                ):
                    self._pair_line(d, b, True, 'ingredient')
                    break
        free_b, free_d = self._free_lines()
        for d, line in enumerate(self.dlines):
            # A sub-recipe's line in no group, when a group has the same one too: it may be either.
            if d in self.line_of_draft and d not in self.fixed_lines and line.sub_recipe_id and self._any_group(d):
                if any(_exact_key(self.blines[b]) == _exact_key(line) and _group(self.blines[b]) for b in free_b):
                    self.line_basis[d] = (False, 'ingredient')
        self._pair_across_groups(_exact_key, [d for d in free_d if self._any_group(d)])
        # Which lines were free before, so that a line just paired elsewhere still makes one in its group a guess.
        before_b, before_d = self._free_lines()
        self._pair_variant_elsewhere([d for d in before_d if self._any_group(d)])
        free_b, free_d = self._free_lines()
        for d in free_d:
            line = self.dlines[d]
            place = _source_key(line), _group(line)
            left = [
                b
                for b in free_b
                if b not in self.line_of_base and (_source_key(self.blines[b]), _group(self.blines[b])) == place
            ]
            if left:
                self._pair_line(d, left[0], self._only_in_place(left[0], d, before_b, before_d), 'ingredient')
        for key_of in (_exact_key, _source_key):
            self._pair_across_groups(key_of, self._free_lines()[1])

    def _only_in_place(self, b: int, d: int, free_b: Sequence[int], free_d: Sequence[int]) -> bool:
        """Whether two lines of one recipe and group, in different variants, can only be each other.

        Not with another free line of the recipe in the group, nor with one elsewhere in the variant of either: that
        may be the same line, moved. A changes-only line with no group may be any of the recipe's lines.
        """
        base_line, line = self.blines[b], self.dlines[d]

        def fits(other: IngredientLine, variant_of: IngredientLine) -> bool:
            if _source_key(other) != _source_key(line):
                return False
            return _group(other) == _group(line) or _exact_key(other) == _exact_key(variant_of)

        any_group = self._any_group(d)
        others_b = [self.blines[o] for o in free_b if o != b]
        others_d = [self.dlines[o] for o in free_d if o != d]
        return not (
            any(fits(other, line) or (any_group and _source_key(other) == _source_key(line)) for other in others_b)
            or any(fits(other, base_line) for other in others_d)
        )

    def _pair_across_groups(
        self, key_of: Callable[[IngredientLine], tuple[str | None, ...]], draft_lines: Sequence[int]
    ) -> None:
        """Pair each of these with the one free base line of its key, when it is the only such draft line: a guess."""
        for d in draft_lines:
            key = key_of(self.dlines[d])
            free_b, free_d = self._free_lines()
            bases = [b for b in free_b if key_of(self.blines[b]) == key]
            if len(bases) == 1 and [o for o in free_d if key_of(self.dlines[o]) == key] == [d]:
                self._pair_line(d, bases[0], False, 'ingredient_other_group')

    def _pair_variant_elsewhere(self, draft_lines: Sequence[int]) -> None:
        """A sub-recipe's line with no group, its variant in several of the base's groups: the first of them, a guess.

        Rather than a line of another variant in no group (#471): what the cook is asked is then whether it is one of
        the lines it may well be, and the others are kept. Not when more draft lines of it are free than base lines:
        one of them is then another line's, and which is left to the pairing by place.
        """
        for d in draft_lines:
            line = self.dlines[d]
            if not line.sub_recipe_id:
                continue
            free_b, free_d = self._free_lines()
            bases = [b for b in free_b if _exact_key(self.blines[b]) == _exact_key(line)]
            drafts = [o for o in free_d if _exact_key(self.dlines[o]) == _exact_key(line)]
            if bases and len(drafts) <= len(bases):
                self._pair_line(d, bases[0], False, 'ingredient_other_group')

    def _line_slots(
        self, lines: Sequence[IngredientLine], paired: Mapping[int, int], base_side: bool, skip: Collection[int] = ()
    ) -> dict[int, tuple[str, int | None, int]]:
        """Each unpaired line's place: (group, the paired line before it in its group, its rank among the unpaired)."""
        slots: dict[int, tuple[str, int | None, int]] = {}
        anchor: dict[str, int | None] = {}
        rank: dict[tuple[str, int | None], int] = {}
        for i, line in enumerate(lines):
            group = _group(line)
            if i in paired:
                # The anchor is named by the base line, on both sides, so the two sides compare.
                anchor[group] = i if base_side else paired[i]
                continue
            if i in skip:
                continue
            key = (group, anchor.get(group))
            slots[i] = (group, anchor.get(group), rank.get(key, 0))
            rank[key] = rank.get(key, 0) + 1
        return slots

    def _may_replace_unread(self, d: int) -> bool:
        """Whether a base line not read yet, of a group the draft line may belong to, could be the one it replaces."""
        return any(self._group_fits(fold(unread.group_label or ''), d) for unread in self.base_unread)

    def pair_swaps(self) -> None:
        """Pair the rest as swaps, by place and top category; a held line takes no part, nor does a draft line that may
        replace a base line not read yet: another base line would be a guess the data does not support (rule 7)."""
        base_slots = self._line_slots(self.blines, self.line_of_base, True)
        # A line the cook left unpaired takes no place: it must not shift where the others sit.
        draft_slots = self._line_slots(self.dlines, self.line_of_draft, False, self.fixed_lines)
        count_b: dict[tuple[str, int | None], int] = {}
        count_d: dict[tuple[str, int | None], int] = {}
        for g, a, _ in base_slots.values():
            count_b[(g, a)] = count_b.get((g, a), 0) + 1
        for g, a, _ in draft_slots.values():
            count_d[(g, a)] = count_d.get((g, a), 0) + 1

        def score(b: int, d: int) -> tuple[int, str]:
            if not self._same_group(b, d):
                return 0, ''
            place = (
                self.whole
                and base_slots[b] == draft_slots[d]
                and count_b[base_slots[b][:2]] == count_d[draft_slots[d][:2]]
            )
            base_id, draft_id = self.blines[b].ingredient_id, self.dlines[d].ingredient_id
            bc = base_id and self.category_of(base_id)
            dc = draft_id and self.category_of(draft_id)
            category = bool(bc) and bc == dc
            basis = 'place_and_category' if place and category else 'place' if place else 'category'
            return int(place) + int(category), basis

        free_b = [b for b in range(len(self.blines)) if b not in self.line_of_base and b not in self.held]
        free_d = [
            d
            for d in range(len(self.dlines))
            if d not in self.line_of_draft and d not in self.fixed_lines and not self._may_replace_unread(d)
        ]
        scores = {(b, d): score(b, d) for b in free_b for d in free_d}
        for b, d in _mutual_bests({pair: value for pair, (value, _) in scores.items() if value}):
            self._pair_line(d, b, False, scores[b, d][1])

    def hold_unread_lines(self) -> None:
        """Keep a base line a draft line of its name could not be read for: removing it would be a guess."""
        for name in self.draft.unread_names.values():
            key = _name_key(name)
            found = [
                b
                for b, line in enumerate(self.blines)
                if b not in self.line_of_base
                and b not in self.held
                and line.ingredient_name
                and _name_key(line.ingredient_name) == key
            ]
            if len(found) == 1:
                self.held.add(found[0])

    def line_operations(self) -> None:
        """Change, add and remove lines, in the draft's order; added lines go after the draft line before them."""
        previous: str | None = None
        for d, line in enumerate(self.dlines):
            if d in self.line_of_draft:
                base_line = self.blines[self.line_of_draft[d]]
                self.result_line_id[d] = base_line.id
                self.line_changes[d] = self._change_line(base_line, line)
            else:
                line_id = self.new_id()
                self.result_line_id[d] = line_id
                after = previous if (self.whole or previous is not None) else self._place_in_base(line)
                body = _line_body(line, group_label=line.group_label)
                self.operations.append(AddLine(op='add_line', after_line_id=after, line=NewLine(id=line_id, **body)))
                if line.sub_recipe_id is not None and line.sub_recipe_variant_id is not None:
                    self.operations.append(
                        SwitchSubVariant(
                            op='switch_sub_variant', line_id=line_id, variant_id=line.sub_recipe_variant_id
                        )
                    )
                self.line_changes[d] = 'add'
            previous = self.result_line_id[d]
        if self.whole:
            for b, line in enumerate(self.blines):
                if b not in self.line_of_base and b not in self.held:
                    self.operations.append(RemoveLine(op='remove_line', line_id=line.id))
                    self.removed_lines.add(line.id)

    def _place_in_base(self, line: IngredientLine) -> str | None:
        """Where a changes-only draft's new line goes: after the base's last line of its group, else last."""
        group = _group(line)
        same = [b for b in self.blines if group and _group(b) == group]
        last = same[-1] if same else (self.blines[-1] if self.blines else None)
        return None if last is None else last.id

    def _change_line(self, base_line: IngredientLine, line: IngredientLine) -> Change:
        group_label = line.group_label
        if not self.whole and not _group(line):
            group_label = base_line.group_label  # a changes-only line written without its group stays in its own
        target = replace(line, group_label=group_label)
        operations: list[Operation] = []
        if _source_key(base_line) != _source_key(target):
            change: Change = 'swap'
            operations.append(ReplaceLine(op='replace_line', line_id=base_line.id, line=LineBody(**_line_body(target))))
        elif _same_meaning(base_line, target):
            change = 'same'
        elif (factor := _rescale_factor(base_line, target)) is not None:
            change = 'rescale'
            operations.append(RescaleLine(op='rescale_line', line_id=base_line.id, factor=factor))
            self.rescaled[base_line.id] = factor
        else:
            change = 'replace'
            operations.append(ReplaceLine(op='replace_line', line_id=base_line.id, line=LineBody(**_line_body(target))))
        # replace_line keeps the base's sub-recipe variant while the sub-recipe stays: switch only to another.
        variant_after = base_line.sub_recipe_variant_id if _source_key(base_line) == _source_key(target) else None
        if target.sub_recipe_id is not None and target.sub_recipe_variant_id != variant_after:
            operations.append(
                SwitchSubVariant(op='switch_sub_variant', line_id=base_line.id, variant_id=target.sub_recipe_variant_id)
            )
            if change == 'same':
                change = 'replace'
        self.operations += operations
        return change

    def line_pairings(self) -> list[LinePairing]:
        found: list[LinePairing] = []
        # What a line whose pairing is a guess uses: another base line of it may be the one it is.
        guessed = {
            _source_key(self.dlines[d])
            for d, (certain, basis) in self.line_basis.items()
            if not certain and basis.startswith('ingredient')
        }
        for d in range(len(self.dlines)):
            draft_index = self.draft.line_index[d]
            if d in self.line_of_draft:
                certain, basis = self.line_basis[d]
                base_id = self.blines[self.line_of_draft[d]].id
                found.append(LinePairing(base_id, draft_index, self.line_changes[d], certain, basis))  # type: ignore[arg-type]
            else:
                # Where it goes is a guess when a changes-only draft gives no line before it.
                found.append(LinePairing(None, draft_index, 'add', self.whole or d > 0, None))
        for b, line in enumerate(self.blines):
            if b in self.line_of_base:
                continue
            if b in self.held:
                found.append(LinePairing(line.id, None, 'kept', False, 'name'))
            else:
                # A removal is sure only when every draft line was read: one that was not may be this line. Nor is it
                # while a line of the same recipe is paired by a guess (#446).
                sure = not self.draft.unread_names and not (self.whole and _source_key(line) in guessed)
                found.append(LinePairing(line.id, None, 'remove' if self.whole else 'kept', sure, None))
        return found

    # -- steps --

    def pair_steps(self) -> None:
        """Pair by the same text, then by similar text (lower when in the same place)."""
        bfold = [fold(step.text) for step in self.bsteps]
        dfold = [fold(step.text) for step in self.dsteps]
        for d in range(len(self.dsteps)):
            if d in self.fixed_steps or d in self.step_of_draft:
                continue
            same = [b for b in range(len(self.bsteps)) if b not in self.step_of_base and bfold[b] == dfold[d]]
            if same:
                b = d if d in same else same[0]
                self.step_of_draft[d], self.step_of_base[b] = b, d
                self.step_basis[d] = (True, 'text')
        base_slots = self._step_slots(len(self.bsteps), self.step_of_base, True)
        draft_slots = self._step_slots(len(self.dsteps), self.step_of_draft, False)
        free_b = [b for b in range(len(self.bsteps)) if b not in self.step_of_base]
        free_d = [d for d in range(len(self.dsteps)) if d not in self.step_of_draft and d not in self.fixed_steps]
        scores: dict[tuple[int, int], tuple[float, str]] = {}
        # A matcher indexes its second text once, so each draft step keeps its own; the quick ratios are upper bounds
        # of the real one, which is worked out only for a pair they leave in.
        matchers = {d: difflib.SequenceMatcher(None, (), dfold[d].split()) for d in free_d}
        for b in free_b:
            words = bfold[b].split()
            for d, matcher in matchers.items():
                in_place = self.whole and base_slots[b] == draft_slots[d]
                least = _SIMILAR_IN_PLACE if in_place else _SIMILAR
                matcher.set_seq1(words)
                if matcher.real_quick_ratio() < least or matcher.quick_ratio() < least:
                    continue
                if (ratio := matcher.ratio()) >= least:
                    scores[(b, d)] = (ratio + (1 if in_place else 0), 'place' if in_place else 'similar_text')
        for b, d in _mutual_bests({pair: value for pair, (value, _) in scores.items()}):
            self.step_of_draft[d], self.step_of_base[b] = b, d
            self.step_basis[d] = (False, scores[b, d][1])

    @staticmethod
    def _step_slots(count: int, paired: Mapping[int, int], base_side: bool) -> dict[int, tuple[int | None, int]]:
        slots: dict[int, tuple[int | None, int]] = {}
        anchor: int | None = None
        rank = 0
        for i in range(count):
            if i in paired:
                anchor, rank = (i if base_side else paired[i]), 0
                continue
            slots[i] = (anchor, rank)
            rank += 1
        return slots

    def step_operations(self) -> None:
        """Change and add steps in the draft's order, then remove the base's unpaired ones (a whole draft only)."""
        for d in range(len(self.dsteps)):
            if d in self.step_of_draft:
                self.result_step_id[d] = self.bsteps[self.step_of_draft[d]].id
        if self.whole:
            self.removed_steps = {s.id for b, s in enumerate(self.bsteps) if b not in self.step_of_base}
        previous: str | None = None
        for d, step in enumerate(self.dsteps):
            if d in self.step_of_draft:
                base_step = self.bsteps[self.step_of_draft[d]]
                body = self._step_body(step, base_step)
                if _same_step(base_step, body):
                    self.step_changes[d] = 'same'
                else:
                    self.operations.append(ReplaceStep(op='replace_step', step_id=base_step.id, step=body))
                    self.step_changes[d] = 'replace'
            else:
                step_id = self.new_id()
                self.result_step_id[d] = step_id
                after = (
                    previous if (self.whole or previous is not None) else (self.bsteps[-1].id if self.bsteps else None)
                )
                body = self._step_body(step, None)
                self.operations.append(
                    AddStep(op='add_step', after_step_id=after, step=NewStep(id=step_id, **_dump_step(body)))
                )
                self.step_changes[d] = 'add'
            previous = self.result_step_id[d]
        for step_id in (s.id for s in self.bsteps if s.id in self.removed_steps):
            self.operations.append(RemoveStep(op='remove_step', step_id=step_id))

    def _step_body(self, step: Step, base_step: Step | None) -> StepBody:
        """The step as the variant has it: the draft's, with what the draft leaves unsaid kept from the base step."""
        lines = {self.draft.recipe.lines[d].id: d for d in range(len(self.dlines))}
        steps = {s.id: d for d, s in enumerate(self.dsteps)}
        portions: dict[str, PortionBody] = {}
        if step.input_line_ids or step.input_step_ids or base_step is None:
            input_lines = [self.result_line_id[lines[i]] for i in step.input_line_ids]
            input_steps = [
                self.result_step_id[steps[i]] for i in step.input_step_ids if steps[i] in self.result_step_id
            ]
            for input_id, portion in step.portions:
                if input_id in lines:
                    line = self.dlines[lines[input_id]]
                    portions[self.result_line_id[lines[input_id]]] = _portion_body(portion, line.unit)
                elif input_id in steps and steps[input_id] in self.result_step_id:
                    portions[self.result_step_id[steps[input_id]]] = _portion_body(portion, None)
        else:
            # The draft says nothing of what the step uses: the base step's inputs stay, less what the patch removes.
            input_lines = [i for i in base_step.input_line_ids if i not in self.removed_lines]
            input_steps = [i for i in base_step.input_step_ids if i not in self.removed_steps]
            base_lines = {line.id: line for line in self.blines}
            for input_id, portion in base_step.portions:
                if input_id in input_lines:
                    # An amount of a line the patch rescales scales with it, as applying the rescale scaled it.
                    if portion.kind == 'amount' and input_id in self.rescaled:
                        portion = Portion('amount', portion.value * self.rescaled[input_id])
                    portions[input_id] = _portion_body(portion, base_lines[input_id].unit)
                elif input_id in input_steps:
                    portions[input_id] = _portion_body(portion, None)
        temperature, temperature_unit = step.temperature, step.temperature_unit
        if temperature is None and base_step is not None:
            temperature, temperature_unit = base_step.temperature, base_step.temperature_unit
        fields = {
            'text': step.text,
            'duration_s': step.duration_s if step.duration_s is not None or base_step is None else base_step.duration_s,
            'temperature': temperature,
            'temperature_unit': temperature_unit,
            'input_line_ids': input_lines,
            'input_step_ids': input_steps,
            'portions': portions,
        }
        return StepBody(**_given(fields))

    def step_pairings(self) -> list[StepPairing]:
        found: list[StepPairing] = []
        for d in range(len(self.dsteps)):
            draft_index = self.draft.step_index[d]
            if d in self.step_of_draft:
                certain, basis = self.step_basis[d]
                base_id = self.bsteps[self.step_of_draft[d]].id
                found.append(StepPairing(base_id, draft_index, self.step_changes[d], certain, basis))  # type: ignore[arg-type]
            else:
                found.append(StepPairing(None, draft_index, 'add', self.whole or d > 0, None))
        for b, step in enumerate(self.bsteps):
            if b not in self.step_of_base:
                found.append(StepPairing(step.id, None, 'remove' if self.whole else 'kept', True, None))
        return found

    def reordered(self) -> tuple[str, ...]:
        """What a whole draft's order changes that no v1 operation can: paired lines or steps in another order."""
        found: list[str] = []
        if self.whole and _out_of_order([self.line_of_draft[d] for d in sorted(self.line_of_draft)]):
            found.append('line_order')
        if self.whole and _out_of_order([self.step_of_draft[d] for d in sorted(self.step_of_draft)]):
            found.append('step_order')
        return tuple(found)


def _mutual_bests(scores: Mapping[tuple[int, int], float]) -> list[tuple[int, int]]:
    """The (base, draft) pairs that are each the other's single best score, in the order of `scores`.

    A tie is a choice, never made for the cook (rule 7). Each side's best is found once, in one pass: long recipes
    have tens of thousands of pairs.
    """
    best: dict[
        tuple[str, int], tuple[float, int]
    ] = {}  # per base and draft index: its best score, and how many have it
    for (b, d), score in scores.items():
        for side in (('base', b), ('draft', d)):
            top, count = best.get(side, (score, 0))
            best[side] = (score, 1) if score > top else (top, count + (score == top))
    return [(b, d) for (b, d), score in scores.items() if best['base', b] == best['draft', d] == (score, 1)]


def _name_key(name: str) -> str:
    """A name as a held line is found by: folded, a final 's' dropped on both sides ("eggs" is Egg)."""
    key = fold(name)
    return key[:-1] if key.endswith('s') and len(key) > 3 else key


def _out_of_order(indexes: list[int]) -> bool:
    return any(later < earlier for earlier, later in zip(indexes, indexes[1:], strict=False))


def _line_body(line: IngredientLine, *, group_label: str | None = None) -> dict[str, Any]:
    """A line's fields as a patch's line body holds them (only one of ingredient and sub-recipe; no item size on a
    sub-recipe line)."""
    body: dict[str, Any] = {
        'group_label': group_label if group_label is not None else line.group_label,
        'quantity_text': line.quantity_text,
        'quantity': line.quantity,
        'unit': line.unit,
        'optional': line.optional,
        'prep_note': line.prep_note,
    }
    if line.ingredient_id is not None:
        body |= {'ingredient_id': line.ingredient_id, 'item_size': line.item_size}
    else:
        body['sub_recipe_id'] = line.sub_recipe_id
    return _given(body)


def _given(fields: dict[str, Any]) -> dict[str, Any]:
    """Only the fields that say something, so a stored body holds no default it was not given (as an editor sends)."""
    return {name: value for name, value in fields.items() if value is not None and value is not False and value != []
            and value != {}}  # fmt: skip


def _unit_key(line: IngredientLine) -> str | None:
    """A line's unit as compared: a sub-recipe's multiple as 'x', a known unit by its name, else as typed."""
    unit = line.unit.strip() if line.unit else None
    if line.sub_recipe_id is not None and (not unit or is_multiple_unit(unit)):
        return 'x'
    if not unit:
        return None
    try:
        return get_unit(unit).name
    except UnknownUnitError:
        return unit.casefold()


def _text_key(text: str | None) -> str:
    return ' '.join((text or '').split())


def _same_amount(base: IngredientLine, line: IngredientLine) -> bool:
    if base.quantity is None or line.quantity is None:
        return (
            base.quantity is None
            and line.quantity is None
            and fold(base.quantity_text or '') == fold(line.quantity_text or '')
        )
    return math.isclose(base.quantity, line.quantity, rel_tol=1e-9) and _same_low_end(base, line, 1.0)


def _same_low_end(base: IngredientLine, line: IngredientLine, factor: float) -> bool:
    """Whether a range stays the same range: both or neither a range, the base's low end times `factor` the line's."""
    low, other = range_low_end(base.quantity_text), range_low_end(line.quantity_text)
    if low is None or other is None:
        return low is None and other is None
    return math.isclose(low * factor, other, rel_tol=1e-9)


def _same_except_amount(base: IngredientLine, line: IngredientLine) -> bool:
    return (
        _unit_key(base) == _unit_key(line)
        and base.item_size == line.item_size
        and base.optional == line.optional
        and _text_key(base.prep_note) == _text_key(line.prep_note)
        and _group(base) == _group(line)
        and _text_key(base.group_label) == _text_key(line.group_label)
    )


def _same_meaning(base: IngredientLine, line: IngredientLine) -> bool:
    """A paired line that reads the same: the same amount in the same unit, note, size, group and optional flag."""
    return _same_except_amount(base, line) and _same_amount(base, line)


def _rescale_factor(base: IngredientLine, line: IngredientLine) -> float | None:
    """The factor taking the base line's amount to the line's, when only the amount differs and a rescale says it."""
    if not _same_except_amount(base, line) or not base.quantity or line.quantity is None:
        return None
    factor = line.quantity / base.quantity
    if not (MIN_SCALE_FACTOR <= factor <= MAX_SCALE_FACTOR) or not _same_low_end(base, line, factor):
        return None
    return factor


def _portion_body(portion: Portion, unit: str | None) -> PortionBody:
    if portion.kind == 'fraction':
        return PortionBody(kind='fraction', value=portion.value)
    return PortionBody(kind='amount', value=portion.value, unit=unit)  # read in the line's own unit


def _dump_step(body: StepBody) -> dict[str, Any]:
    return {name: getattr(body, name) for name in body.model_fields_set}


def _same_step(base: Step, body: StepBody) -> bool:
    portions = {input_id: (p.kind, p.value) for input_id, p in body.portions.items()}
    return (
        base.text == body.text
        and base.duration_s == body.duration_s
        and base.temperature == body.temperature
        and base.temperature_unit == body.temperature_unit
        and set(base.input_line_ids) == set(body.input_line_ids)
        and set(base.input_step_ids) == set(body.input_step_ids)
        and {input_id: (p.kind, p.value) for input_id, p in base.portions} == portions
    )


def _tag_operations(
    base: Recipe, draft: Recipe, tags: Mapping[str, Tag], create: Collection[str], problems: list[Problem]
) -> tuple[list[Operation], list[Tag]]:
    """Add the draft's tags the base lacks, by name, and those of them to create first; never remove one (a draft
    without a tag says nothing of it)."""
    have = {name_key(tag.name) for tag in base.tags}
    library = {name_key(tag.name): tag for tag in tags.values()}
    asked = {name_key(name) for name in create}
    operations: list[Operation] = []
    new: list[Tag] = []
    for tag in draft.tags:
        key = name_key(tag.name)
        if not key or key in have:  # no key: a tag row left empty in the review
            continue
        have.add(key)
        if key in library:
            operations.append(AddTag(op='add_tag', tag_id=library[key].id))
        elif key in asked:
            new.append(tag)
        else:
            # Said with where to create it: only the review's "Create tag" does (#383, #448).
            message = (
                f'no tag "{tag.name}" yet: to add it, press "Create tag" under Tags in this variant\'s full review'
            )
            problems.append(Problem('tag', None, ProblemReason.NEW_TAG, message, field=tag.name))
    return operations, new


def _meta_operation(base: Recipe, draft: Recipe, unsure: frozenset[str], problems: list[Problem]) -> SetMeta | None:
    """A set_meta of each time, complexity, weight and servings the draft gives and the base has otherwise."""
    fields: dict[str, Any] = {}
    for name in META_FIELDS:
        value = getattr(draft, name)
        if value is not None and name not in unsure and value != getattr(base, name):
            fields[name] = value
    servings = (draft.servings_low, draft.servings_high)
    if (
        draft.servings_low is not None
        and not unsure & {'servings_low', 'servings_high'}
        and servings != (base.servings_low, base.servings_high)
    ):
        fields |= {'servings_low': draft.servings_low, 'servings_high': draft.servings_high}
    if not fields:
        return None
    try:
        [operation] = parse_operations([{'op': 'set_meta', **fields}], FORMAT_VERSION)
    except InvalidFieldError as error:
        problems.append(
            Problem('recipe', None, ProblemReason.META, f'the times, servings or weight cannot be set: {error.message}')
        )
        return None
    assert isinstance(operation, SetMeta)
    return operation


def _not_expressed(base: Recipe, draft: Recipe, reordered: Collection[str]) -> tuple[str, ...]:
    """The NOT_EXPRESSED_FIELDS the draft gives otherwise than the base; `reordered` are those of order that differ."""

    def differs(name: str) -> bool:
        match name:
            case 'yield':
                given = (draft.yield_quantity, draft.yield_unit, draft.yield_label)
                kept = (base.yield_quantity, base.yield_unit, base.yield_label)
                return any(value is not None for value in given) and given != kept
            case 'extra_yields':
                return bool(draft.extra_yields) and draft.extra_yields != base.extra_yields
            case 'line_order' | 'step_order':
                return name in reordered
            case _:
                value = getattr(draft, name)
                return bool(value) and _text_key(value) != _text_key(getattr(base, name))

    return tuple(name for name in NOT_EXPRESSED_FIELDS if differs(name))
