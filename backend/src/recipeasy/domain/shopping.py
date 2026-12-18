"""The shopping list: every ingredient a scaled recipe tree needs, summed across its sub-recipes (#66).

A recipe, or one of its variants, is resolved and scaled first (``resolution.resolve`` and
``scaling.scale_resolved``); this walks the scaled tree, every sub-recipe in turn with the variant its
line chooses, and gathers each ingredient line as a **part** of that ingredient's item. Parts are summed
only where the data supports a total (CLAUDE.md rule 7):

- A part is summed from its normalised quantity (grams or millilitres, already scaled). Parts of one
  kind add up; grams and millilitres of one ingredient add up through its density, the same bridge
  display uses; with no density they stay two totals ("100 g" and "200 ml"), never one guessed.
- A count with no weight per item (or of a recipe whose region is unknown) is summed as a count: parts
  of one count unit and item size add up with no conversion (3 lemons + 4.5 lemons = 7.5 lemons; "clove"
  and "cloves" are one unit, and a bare number is a piece, as in scaling). Different sizes or units stay
  separate counts, never one number. Where only some parts of such a count have grams, the count is
  summed and given no grams at all: a partial gram sum is never shown as the total (``CountTotal``).
- An amount word with no number ("a pinch", "pinch of", "a dash"; the parser's vocabulary) is summed by
  word: "a pinch" + "a pinch" = 2 pinches, a pinch and a dash stay apart (``WordTotal``). Scaling leaves
  such a line as written, so it is counted as written, at any scale.
- Any other part with no normalised quantity is listed beside the totals with why (``Excluded``), never
  dropped and never converted: an unmeasured line ("to taste", or no amount), or a free-text unit
  ("2 cans", which scaling leaves as written, so its typed numbers are not summed).
- A sub-recipe whose share cannot be worked out, or whose line asks for no amount ("as needed"), is
  shown as stored by scaling; its lines are listed, unsummed, and the sub-recipe is flagged. So is a
  sub-recipe with no lines, whose contents are unknown rather than nothing.
- An optional line, or any line under an optional sub-recipe line, is a part of the item's optional
  amounts, summed by the same rules but kept out of the main total: a cook decides whether to buy
  it, and an optional garnish would otherwise inflate what the recipe needs.
- A typed range ("2-3 eggs") is summed at its high end, the most you'll need, and the total says it
  includes a range.

A total also records how its parts were entered when they all share a unit (and, for counted items,
a size and region): 6 large US eggs stay a count, which display shows count first, and 3 tbsp of
milk can be shown as entered. Items are listed alphabetically by name key.

Several recipes, each scaled on its own (the cake x1.5, the vegan cookies x2), make one list the same
way (``combined_shopping_list``): their parts are pooled per ingredient and summed by the rules above.
Each part and flag keeps the chosen recipe it is under (`source`, its place in the selection), and each
item carries every chosen recipe's share of it, summed by the same rules on that recipe's parts alone, but
for one thing: a count the whole list sums with no grams is counted, not weighed, in every share too, so
the shares read as the total does ("7.5 lemons: Cake 3, Tart 4.5").
"""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from recipeasy.domain.catalogue import Ingredient, ItemSize, Region, UnknownWeight
from recipeasy.domain.ingredient_parser import amount_word
from recipeasy.domain.names import name_key
from recipeasy.domain.ranges import scaled_low_end
from recipeasy.domain.recipe import IngredientLine
from recipeasy.domain.scaling import ScaledTree
from recipeasy.domain.units import Dimension, UnknownUnitError, get_unit

__all__ = [
    'Amounts',
    'CountTotal',
    'Entered',
    'Excluded',
    'FlaggedSubRecipe',
    'ShoppingItem',
    'ShoppingList',
    'Share',
    'ShoppingPart',
    'SubRecipeProblem',
    'Total',
    'WordTotal',
    'combined_shopping_list',
    'shopping_list',
]


class Excluded(StrEnum):
    """Why a part is listed beside a total rather than added to it."""

    UNMEASURED = 'unmeasured'  # no quantity and no amount word ("to taste"), or one too large to sum
    UNKNOWN_UNIT = 'unknown_unit'  # a free-text unit ("2 cans"): no grams, and not scaled
    SUB_RECIPE_AMOUNT_UNKNOWN = 'sub_recipe_amount_unknown'  # in a sub-recipe shown as stored


class SubRecipeProblem(StrEnum):
    """Why a sub-recipe in the tree is flagged on the list."""

    AMOUNT_UNKNOWN = 'amount_unknown'  # its share cannot be worked out, or its line asks for none
    NO_LINES = 'no_lines'  # its contents are unknown, not nothing


@dataclass(frozen=True)
class ShoppingPart:
    """One ingredient line of the tree, as scaled, and the recipe it is in."""

    line: IngredientLine
    recipe_title: str
    region: Region | None  # its recipe's region, which its counts are weighed in
    excluded: Excluded | None  # None when it is in a total
    source: int = 0  # which chosen recipe it is under: its place in the selection (0 for one recipe's list)


@dataclass(frozen=True)
class Entered:
    """How every part of a total was entered: one unit (canonical name; None for a bare count), and for a count
    one item size and region; `amount` is the total in that unit."""

    unit: str | None
    item_size: ItemSize | None
    region: Region | None
    amount: float


@dataclass(frozen=True)
class Total:
    """Parts added up, in grams or millilitres."""

    amount: float
    unit: Literal['g', 'ml']
    entered: Entered | None  # None when the parts were entered in different units, sizes or regions
    has_range: bool  # a part is a typed range, counted at its high end


@dataclass(frozen=True)
class CountTotal:
    """Parts of one count unit and item size added up as a count, with no grams: a part of it has no weight
    per item, so any grams would be only some of them."""

    amount: float
    unit: str | None  # canonical count unit ('clove'); None for a bare count or a piece, which are one unit
    item_size: ItemSize
    region: Region | None  # the region every part's recipe shares; None when they differ or have none
    weight_unknown: UnknownWeight  # why it has no grams: a region unknown where a part's is, else no weight
    has_range: bool  # a part is a typed range, counted at its high end


@dataclass(frozen=True)
class WordTotal:
    """Unmeasured amounts of one word added up: 2 pinches. Never scaled, as the recipe view leaves them."""

    word: str  # lower case, singular: 'pinch'
    count: int


@dataclass(frozen=True)
class Amounts:
    """What one ingredient comes to: its totals (grams, millilitres, counts, then amount words) and every part,
    in tree order."""

    totals: tuple[Total | CountTotal | WordTotal, ...]
    parts: tuple[ShoppingPart, ...]


@dataclass(frozen=True)
class Share:
    """What one chosen recipe adds to an item: its own parts, summed by the same rules as the whole."""

    source: int
    required: Amounts
    optional: Amounts


@dataclass(frozen=True)
class ShoppingItem:
    """One ingredient on the list: what the recipe needs, and what it may add (optional lines)."""

    ingredient_id: str
    name: str
    required: Amounts
    optional: Amounts
    by_source: tuple[Share, ...]  # each chosen recipe with a part of it, in selection order


@dataclass(frozen=True)
class FlaggedSubRecipe:
    """A sub-recipe the list cannot fully account for, by the line asking for it."""

    line_id: str
    title: str
    problem: SubRecipeProblem
    source: int = 0  # which chosen recipe it is under, as for a part


@dataclass(frozen=True)
class ShoppingList:
    """Every ingredient of a scaled tree, alphabetically, and the sub-recipes it could not account for."""

    items: tuple[ShoppingItem, ...]
    flagged: tuple[FlaggedSubRecipe, ...]


IngredientOf = Callable[[str], Ingredient | None]


@dataclass(frozen=True)
class _Found:
    part: ShoppingPart
    optional: bool


def shopping_list(tree: ScaledTree, ingredient: IngredientOf) -> ShoppingList:
    """The shopping list of a scaled tree (``scaling.scale_resolved``); `ingredient` looks one up by id."""
    return combined_shopping_list((tree,), ingredient)


def combined_shopping_list(trees: Sequence[ScaledTree], ingredient: IngredientOf) -> ShoppingList:
    """One list for several scaled trees, each a chosen recipe: every item summed across all of them by the
    one-recipe rules, with each chosen recipe's share of it. A part's `source` is its tree's place in `trees`."""
    flagged: list[FlaggedSubRecipe] = []
    by_ingredient: dict[str, list[_Found]] = {}
    for source, tree in enumerate(trees):
        for found in _walk(tree, ingredient, optional=False, amount_known=True, flagged=flagged, source=source):
            assert found.part.line.ingredient_id is not None  # _walk yields ingredient lines only
            by_ingredient.setdefault(found.part.line.ingredient_id, []).append(found)
    items = [_item(ingredient_id, found, ingredient(ingredient_id)) for ingredient_id, found in by_ingredient.items()]
    items.sort(key=lambda item: (name_key(item.name), item.ingredient_id))
    return ShoppingList(items=tuple(items), flagged=tuple(flagged))


def _walk(
    node: ScaledTree,
    ingredient: IngredientOf,
    *,
    optional: bool,
    amount_known: bool,
    flagged: list[FlaggedSubRecipe],
    source: int,
) -> Iterator[_Found]:
    """Every ingredient line under `node`, depth first in line order, each sub-recipe where its line stands."""
    subs = {sub.line_id: sub for sub in node.sub_recipes}
    for line in node.recipe.lines:
        is_optional = optional or line.optional
        if line.id in subs:
            child = subs[line.id]
            # Flagged where the amount is lost, not again for every sub-recipe below it.
            if child.factor is None and amount_known:
                flagged.append(FlaggedSubRecipe(line.id, child.recipe.title, SubRecipeProblem.AMOUNT_UNKNOWN, source))
            if not child.recipe.lines:
                flagged.append(FlaggedSubRecipe(line.id, child.recipe.title, SubRecipeProblem.NO_LINES, source))
            yield from _walk(
                child,
                ingredient,
                optional=is_optional,
                amount_known=child.factor is not None,
                flagged=flagged,
                source=source,
            )
        elif line.ingredient_id is not None:
            excluded = Excluded.SUB_RECIPE_AMOUNT_UNKNOWN if not amount_known else _excluded(line)
            part = ShoppingPart(line, node.recipe.title, node.recipe.region, excluded, source)
            yield _Found(part, is_optional)


def _excluded(line: IngredientLine) -> Excluded | None:
    """Why a line of a known amount cannot be summed, or None when it can."""
    if line.quantity is None:
        return None if amount_word(line.quantity_text) is not None else Excluded.UNMEASURED
    if line.normalised_quantity is not None and line.normalised_unit is not None:
        return None
    typed = line.unit.strip() if line.unit is not None else ''
    try:
        unit = get_unit(typed or 'piece')  # a bare number counts items, as in scaling
    except UnknownUnitError:
        return Excluded.UNKNOWN_UNIT
    # A count with no grams is summed as a count. A mass or volume with none is too large to sum (1e308 lb):
    # listed as unmeasured, never lost from the list.
    return None if unit.dimension is Dimension.COUNT else Excluded.UNMEASURED


def _item(ingredient_id: str, found: list[_Found], ingredient: Ingredient | None) -> ShoppingItem:
    name = ingredient.name if ingredient is not None else (found[0].part.line.ingredient_name or '')
    required, optional = _split(found, ingredient)
    # A count the whole list cannot weigh is counted in every share too, so the shares read as the total does
    # ("7.5 lemons: Cake 3, Tart 4.5"), not one in grams beside another in lemons.
    counted = (_counted(required), _counted(optional))
    shares = []
    for source in dict.fromkeys(f.part.source for f in found):  # in selection order, each once
        of_source = [f for f in found if f.part.source == source]
        shares.append(Share(source, *_split(of_source, ingredient, counted)))
    return ShoppingItem(ingredient_id, name, required, optional, by_source=tuple(shares))


_Counted = dict[tuple[str, ItemSize], UnknownWeight]


def _counted(amounts: Amounts) -> _Counted:
    """The count totals of some amounts, by count unit and size, with why each has no grams."""
    return {(t.unit or 'piece', t.item_size): t.weight_unknown for t in amounts.totals if isinstance(t, CountTotal)}


def _split(
    found: list[_Found], ingredient: Ingredient | None, counted: tuple[_Counted, _Counted] | None = None
) -> tuple[Amounts, Amounts]:
    """The required and the optional amounts of some parts of one item; `counted` as for `_amounts`, for each."""
    required_counted, optional_counted = counted or ({}, {})
    required = [f.part for f in found if not f.optional]
    optional = [f.part for f in found if f.optional]
    return _amounts(required, ingredient, required_counted), _amounts(optional, ingredient, optional_counted)


def _amounts(parts: list[ShoppingPart], ingredient: Ingredient | None, counted: _Counted | None = None) -> Amounts:
    """The totals of some parts of one item. A count in `counted` (the whole list's, for a share) is summed as a count
    with the whole's reason for no grams, even where these parts alone have grams."""
    counted = counted or {}
    summed = [part for part in parts if part.excluded is None]
    words: dict[str, int] = {}
    for part in summed:
        if part.line.quantity is None:  # not excluded: an amount word
            word = amount_word(part.line.quantity_text)
            assert word is not None
            words[word] = words.get(word, 0) + 1
    # Counts by unit and size, in the order first met; a count with any part unweighed is summed as a count.
    counts: dict[tuple[str, ItemSize], list[ShoppingPart]] = {}
    for part in summed:
        key = _count_key(part, ingredient)
        if key is not None:
            counts.setdefault(key, []).append(part)
    unweighed = {
        key: of for key, of in counts.items() if key in counted or any(p.line.normalised_quantity is None for p in of)
    }
    as_counts = {id(part) for of in unweighed.values() for part in of}
    summed = [part for part in summed if part.line.quantity is not None and id(part) not in as_counts]
    grams = [part for part in summed if part.line.normalised_unit == 'g']
    millilitres = [part for part in summed if part.line.normalised_unit == 'ml']
    density = ingredient.density_g_per_ml if ingredient is not None else None
    totals = []
    if grams and millilitres and density is not None:
        # The density is the one bridge between the two (it converts the recipe view's lines too): no guess.
        totals.append(_total(grams + millilitres, 'g', ingredient, density))
    else:
        if grams:
            totals.append(_total(grams, 'g', ingredient, None))
        if millilitres:
            totals.append(_total(millilitres, 'ml', ingredient, None))
    totals.extend(_count_total(key, of, ingredient, counted.get(key)) for key, of in unweighed.items())
    totals.extend(WordTotal(word, count) for word, count in words.items())
    return Amounts(tuple(totals), tuple(parts))


def _count_key(part: ShoppingPart, ingredient: Ingredient | None) -> tuple[str, ItemSize] | None:
    """The count unit (canonical: "cloves" is the clove, a bare number a piece) and item size of a counted part;
    None for a part in grams, a volume or an amount word."""
    line = part.line
    if line.quantity is None:
        return None
    typed = line.unit.strip() if line.unit is not None else ''
    try:
        unit = get_unit(typed or 'piece')  # a bare number counts items, as in scaling
    except UnknownUnitError:  # a free-text unit: excluded before this
        return None
    if unit.dimension is not Dimension.COUNT:
        return None
    return unit.name, _size(line, ingredient)


def _size(line: IngredientLine, ingredient: Ingredient | None) -> ItemSize:
    return ingredient.size_of(line.item_size) if ingredient is not None else ItemSize(line.item_size or 'each')


def _count_total(
    key: tuple[str, ItemSize], parts: list[ShoppingPart], ingredient: Ingredient | None, reason: UnknownWeight | None
) -> CountTotal:
    """Counted parts of one unit and size; `reason` (the whole list's, for a share) says why it has no grams."""
    unit, size = key
    regions = {part.region for part in parts}
    reasons = {
        ingredient.unknown_weight_reason(size, part.region) if ingredient is not None else None
        for part in parts
        if part.line.normalised_quantity is None
    }
    if reason is None:
        reason = (
            UnknownWeight.REGION_UNKNOWN
            if UnknownWeight.REGION_UNKNOWN in reasons
            else UnknownWeight.MISSING_WEIGHT_PER_ITEM
        )
    return CountTotal(
        amount=sum(part.line.quantity or 0.0 for part in parts),
        unit=None if unit == 'piece' else unit,
        item_size=size,
        region=next(iter(regions)) if len(regions) == 1 else None,
        weight_unknown=reason,
        has_range=_has_range(parts),
    )


def _has_range(parts: list[ShoppingPart]) -> bool:
    return any(
        scaled_low_end(p.line.quantity_text, p.line.quantity, p.line.scaled_by) is not None
        for p in parts
        if p.line.quantity is not None
    )


def _total(
    parts: list[ShoppingPart], unit: Literal['g', 'ml'], ingredient: Ingredient | None, density: float | None
) -> Total:
    amount = 0.0
    for part in parts:
        assert part.line.normalised_quantity is not None
        normalised = part.line.normalised_quantity
        # Only millilitres joining grams get here with a density.
        amount += normalised * density if density is not None and part.line.normalised_unit == 'ml' else normalised
    return Total(amount, unit, _entered(parts, ingredient), _has_range(parts))


def _entered(parts: list[ShoppingPart], ingredient: Ingredient | None) -> Entered | None:
    """How every part was entered, when they agree; None when they differ (or a unit cannot be read)."""
    keys = {_entered_key(part, ingredient) for part in parts}
    if len(keys) != 1 or None in keys:
        return None
    (key,) = keys
    assert key is not None
    unit, size, region = key
    return Entered(unit, size, region, sum(part.line.quantity or 0.0 for part in parts))


def _entered_key(
    part: ShoppingPart, ingredient: Ingredient | None
) -> tuple[str | None, ItemSize | None, Region | None] | None:
    line = part.line
    typed = line.unit.strip() if line.unit is not None else ''
    try:
        unit = get_unit(typed or 'piece')  # a bare number counts items, as in scaling
    except UnknownUnitError:
        return None
    if unit.dimension is not Dimension.COUNT:
        return (unit.name, None, None)
    # A count's grams depend on its size, and on its recipe's region where the weight is regional: 2 US large
    # and 2 EU large eggs are no one count, but garlic cloves weigh the same everywhere.
    size = _size(line, ingredient)
    regional = ingredient is not None and ingredient.regional_weight(size, part.region) is not None
    return (unit.name if typed else None, size, part.region if regional else None)
