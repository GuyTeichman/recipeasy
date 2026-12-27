"""The shopping list: every ingredient a scaled recipe tree needs, summed across its sub-recipes (#66).

A recipe, or one of its variants, is resolved and scaled first (``resolution.resolve`` and
``scaling.scale_resolved``); this walks the scaled tree, every sub-recipe in turn with the variant its
line chooses, and gathers each ingredient line as a **part** of that ingredient's item. Parts are summed
only where the data supports a total (CLAUDE.md rule 7):

- A part is summed from its normalised quantity (grams or millilitres, already scaled). Parts of one
  kind add up; grams and millilitres of one ingredient add up through its density, the same bridge
  display uses; with no density they stay two totals ("100 g" and "200 ml"), never one guessed.
- A count of an ingredient weighed by region (eggs: a US large egg is 50 g, an EU large one 60 g) is
  never summed as a count across regions: a US and an EU large egg are different eggs. Every part with
  grams is summed in grams. Given a kitchen region (the eggs the cook buys), a part of a recipe whose
  region is unknown is taken as the kitchen's own size and weighed so (the author's decision on #66): an
  assumption, which the total records (``Assumed``) so that it is always shown, never silent. With no
  kitchen region, or a size the kitchen has no weight for, such a part cannot be weighed without a guess
  (rule 7): it is summed as a count of its own, by unit, size and region, beside the grams.
- The grams of such an ingredient (shown as a count) are then given in the kitchen's own items, sized by
  the kitchen-translation rule (``translation.translate_total``): a whole count if one is within 5 %,
  else to the nearest half ("1½ medium"), else to one decimal, the grams always beside it. Not when the
  parts are all counts of the kitchen's own eggs, in any sizes (they are its eggs already), nor for a
  range, which one count cannot stand for.
- Any other count with no weight per item is summed as a count: parts of one count unit and item size
  add up with no conversion (3 lemons + 4.5 lemons = 7.5 lemons; "clove" and "cloves" are one unit, and a
  bare number is a piece, as in scaling). Different sizes or units stay separate counts, never one
  number. Where only some parts of such a count have grams, the count is summed and given no grams at
  all: a partial gram sum is never shown as the total (``CountTotal``).
- A free-text unit ("2 cans", scaled as a count) is summed by unit and size: "2 cans" + "4 cans" = 6 cans,
  "can" and "Cans" being one unit, a can and a jar, or a small and a large can, staying apart
  (``FreeTextTotal``). It never has grams.
- An amount word with no number ("a pinch", "pinch of", "a dash"; the parser's vocabulary) is summed by
  word: "a pinch" + "a pinch" = 2 pinches, a pinch and a dash stay apart (``WordTotal``). Scaling leaves
  such a line as written, so it is counted as written, at any scale.
- Any other part with no normalised quantity is listed beside the totals with why (``Excluded``), never
  dropped and never converted: an unmeasured line ("to taste", or no amount).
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
for two things, so the shares read as the total does and add up to it: a count the whole list sums with no
grams is counted, not weighed, in every share too ("7.5 lemons: Cake 3, Tart 4.5"); and where the total
is given in the kitchen's own eggs, each share is given in the total's size and steps (whole, halves or
tenths), the total's count apportioned among them by their grams, largest remainder first ("≈ 3½ large:
Cake 2, Tart 1½"), never each rounded on its own.
"""

import math
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Literal

from recipeasy.domain.catalogue import Ingredient, IngredientCategory, ItemSize, Region, UnknownWeight
from recipeasy.domain.inflection import IRREGULAR_PLURALS, fold_unit
from recipeasy.domain.ingredient_parser import amount_word
from recipeasy.domain.names import name_key
from recipeasy.domain.ranges import compound_amount, scaled_low_end
from recipeasy.domain.recipe import IngredientLine
from recipeasy.domain.scaling import ScaledTree, ScalingError
from recipeasy.domain.translation import Translation, kitchen_weights, translate_total
from recipeasy.domain.units import Dimension, Unit, UnknownUnitError, get_unit
from recipeasy.domain.variant import sub_recipe_name

__all__ = [
    'Amounts',
    'Assumed',
    'CountTotal',
    'Entered',
    'Excluded',
    'FlaggedSubRecipe',
    'FreeTextTotal',
    'ShoppingGroup',
    'ShoppingItem',
    'ShoppingList',
    'Share',
    'ShoppingPart',
    'SubRecipeProblem',
    'Total',
    'WordTotal',
    'combined_shopping_list',
    'shopping_list',
    'weighed_by_region',
]


class Excluded(StrEnum):
    """Why a part is listed beside a total rather than added to it."""

    UNMEASURED = 'unmeasured'  # no quantity and no amount word ("to taste"), or one too large to sum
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
    variant_name: str | None = None  # the variant of `recipe_title` a sub-recipe line uses; None for a chosen recipe's

    @property
    def place(self) -> str:
        """The recipe the line is in, as a line using it names it: "Ganache (Vegan ganache)"."""
        return sub_recipe_name(self.recipe_title, self.variant_name)


@dataclass(frozen=True)
class Entered:
    """How every part of a total was entered: one unit (canonical name; None for a bare count), and for a count
    one item size and region; `amount` is the total in that unit."""

    unit: str | None
    item_size: ItemSize | None
    region: Region | None
    amount: float
    # A part's text giving two units ("1 lb 2 oz"), and what it is multiplied by to give the total: so the total is
    # shown in both, as that line is. None when no part was typed so.
    typed: tuple[str, float] | None = None


@dataclass(frozen=True)
class Assumed:
    """Items of recipes with no region, weighed as the kitchen region's own: an assumption, always shown."""

    count: float  # how many items were taken as the kitchen's
    region: Region  # the kitchen's


@dataclass(frozen=True)
class Total:
    """Parts added up, in grams or millilitres."""

    amount: float
    unit: Literal['g', 'ml']
    entered: Entered | None  # None when the parts were entered in different units, sizes or regions
    has_range: bool  # a part is a typed range, counted at its high end
    assumed: Assumed | None = None  # parts of no region it weighs as the kitchen's items
    kitchen: Translation | None = None  # the grams in the kitchen's own items; None when they stay as summed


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
class FreeTextTotal:
    """Parts in one free-text unit added up as a count: 6 cans. Scaled as a count, and never in grams."""

    amount: float
    unit: str  # as a part typed it, trimmed ('cans'), or its plain plural where none typed one for more than one
    has_range: bool  # a part is a typed range, counted at its high end
    item_size: ItemSize | None = None  # the size every part names: "2 small cans" and "1 large can" stay apart


@dataclass(frozen=True)
class WordTotal:
    """Unmeasured amounts of one word added up: 2 pinches. Never scaled, as the recipe view leaves them."""

    word: str  # lower case, singular: 'pinch'
    count: int


@dataclass(frozen=True)
class Amounts:
    """What one ingredient comes to: its totals (grams, millilitres, counts, free-text units, then amount words) and
    every part, in tree order."""

    totals: tuple[Total | CountTotal | FreeTextTotal | WordTotal, ...]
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
class ShoppingGroup:
    """The items under one top-level ingredient category, alphabetically; `category` None for the uncategorised."""

    category: IngredientCategory | None
    items: tuple[ShoppingItem, ...]


def by_category(
    items: Sequence[ShoppingItem], category_of: Callable[[str], IngredientCategory | None]
) -> tuple[ShoppingGroup, ...]:
    """Items grouped as a cook walks a shop (#178): by top-level category (`category_of` gives it by ingredient
    id), the groups by name and the uncategorised last, each group's items by name."""
    groups: dict[str | None, list[ShoppingItem]] = {}
    categories: dict[str | None, IngredientCategory | None] = {None: None}
    for item in items:
        category = category_of(item.ingredient_id)
        key = None if category is None else category.id
        categories[key] = category
        groups.setdefault(key, []).append(item)

    def group_order(key: str | None) -> tuple[bool, str, str]:
        category = categories[key]
        return (True, '', '') if category is None else (False, category.name_key, category.id)

    return tuple(
        ShoppingGroup(
            category=categories[key],
            items=tuple(sorted(groups[key], key=lambda item: (name_key(item.name), item.ingredient_id))),
        )
        for key in sorted(groups, key=group_order)
    )


@dataclass(frozen=True)
class _Found:
    part: ShoppingPart
    optional: bool


def shopping_list(tree: ScaledTree, ingredient: IngredientOf, kitchen: Region | None = None) -> ShoppingList:
    """The shopping list of a scaled tree (``scaling.scale_resolved``); `ingredient` looks one up by id, and
    `kitchen` is the kitchen region (the eggs the cook buys), or None when unset."""
    return combined_shopping_list((tree,), ingredient, kitchen)


def combined_shopping_list(
    trees: Sequence[ScaledTree], ingredient: IngredientOf, kitchen: Region | None = None
) -> ShoppingList:
    """One list for several scaled trees, each a chosen recipe: every item summed across all of them by the
    one-recipe rules, with each chosen recipe's share of it. A part's `source` is its tree's place in `trees`.
    ScalingError, naming the ingredient, for amounts that add up to more than a float holds."""
    flagged: list[FlaggedSubRecipe] = []
    by_ingredient: dict[str, list[_Found]] = {}
    for source, tree in enumerate(trees):
        for found in _walk(tree, ingredient, optional=False, amount_known=True, flagged=flagged, source=source):
            assert found.part.line.ingredient_id is not None  # _walk yields ingredient lines only
            by_ingredient.setdefault(found.part.line.ingredient_id, []).append(found)
    items = [_item(key, found, ingredient(key), kitchen) for key, found in by_ingredient.items()]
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
            name = sub_recipe_name(child.recipe.title, child.variant_name)
            # Flagged where the amount is lost, not again for every sub-recipe below it.
            if child.factor is None and amount_known:
                flagged.append(FlaggedSubRecipe(line.id, name, SubRecipeProblem.AMOUNT_UNKNOWN, source))
            if not child.recipe.lines:
                flagged.append(FlaggedSubRecipe(line.id, name, SubRecipeProblem.NO_LINES, source))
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
            variant_name = None if node.line_id is None else node.variant_name  # a chosen one is the list's own
            part = ShoppingPart(line, node.recipe.title, node.recipe.region, excluded, source, variant_name)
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
        return None  # a free-text unit, summed by unit
    # A count with no grams is summed as a count. A mass or volume with none is too large to sum (1e308 lb):
    # listed as unmeasured, never lost from the list.
    return None if unit.dimension is Dimension.COUNT else Excluded.UNMEASURED


# A count's unit (canonical: "cloves" is the clove, a bare number a piece), its item size, and, for an ingredient
# weighed by region, its recipe's region: a US and an EU large egg are no one count.
_CountKey = tuple[str, ItemSize, Region | None]


def _item(
    ingredient_id: str, found: list[_Found], ingredient: Ingredient | None, kitchen: Region | None
) -> ShoppingItem:
    name = ingredient.name if ingredient is not None else (found[0].part.line.ingredient_name or '')
    required, optional = _split(found, ingredient, kitchen)
    _require_finite(name, required, optional)
    # A count the whole list cannot weigh is counted in every share too, so the shares read as the total does
    # ("7.5 lemons: Cake 3, Tart 4.5"), not one in grams beside another in lemons.
    regional = weighed_by_region(ingredient)
    counted = (_counted(required, regional), _counted(optional, regional))
    shares: list[Share] = []
    for source in dict.fromkeys(f.part.source for f in found):  # in selection order, each once
        of_source = [f for f in found if f.part.source == source]
        shares.append(Share(source, *_split(of_source, ingredient, kitchen, counted)))
    # Each share of eggs in the kitchen's own is in the total's size and steps, so the shares add up to the total.
    shares = _in_total_size(shares, required, optional, ingredient, kitchen)
    return ShoppingItem(ingredient_id, name, required, optional, by_source=tuple(shares))


def _require_finite(name: str, *found: Amounts) -> None:
    """Refuse totals that overflowed (two lines of 1e308 g): infinity is no amount to buy. A share of one that did not
    is no larger, so only the whole item's are checked."""
    for total in (total for amounts in found for total in amounts.totals if not isinstance(total, WordTotal)):
        entered = total.entered.amount if isinstance(total, Total) and total.entered is not None else 0.0
        if not (math.isfinite(total.amount) and math.isfinite(entered)):
            raise ScalingError(f'the amounts of {name!r} add up to more than can be shown; check its lines')


_Counted = dict[_CountKey, UnknownWeight]


def _counted(amounts: Amounts, regional: bool) -> _Counted:
    """The count totals of some amounts, by count unit, size (and region, if regional), with why each has no grams."""
    return {
        (t.unit or 'piece', t.item_size, t.region if regional else None): t.weight_unknown
        for t in amounts.totals
        if isinstance(t, CountTotal)
    }


def _split(
    found: list[_Found],
    ingredient: Ingredient | None,
    kitchen: Region | None,
    counted: tuple[_Counted, _Counted] | None = None,
) -> tuple[Amounts, Amounts]:
    """The required and the optional amounts of some parts of one item; `counted` as for `_amounts`, for each."""
    required_counted, optional_counted = counted or ({}, {})
    required = [f.part for f in found if not f.optional]
    optional = [f.part for f in found if f.optional]
    return (
        _amounts(required, ingredient, kitchen, required_counted),
        _amounts(optional, ingredient, kitchen, optional_counted),
    )


def _in_total_size(
    shares: list[Share], required: Amounts, optional: Amounts, ingredient: Ingredient | None, kitchen: Region | None
) -> list[Share]:
    """The shares with their grams in the kitchen's items of the total's own size and steps (whole, halves, tenths),
    apportioned so they add up to the total's count; with no total in the kitchen's items, none is."""
    for which in ('required', 'optional'):
        whole = _grams_total(required if which == 'required' else optional)
        translated = whole.kitchen if whole is not None else None
        weight = None
        if translated is not None and ingredient is not None and kitchen is not None:
            weight = kitchen_weights(ingredient, kitchen).get(translated.size)
        own = [_grams_total(getattr(share, which)) for share in shares]
        counts = (
            _apportion(translated, weight, [t.amount if t is not None else 0.0 for t in own])
            if translated is not None and weight is not None
            else [None] * len(shares)
        )
        shares = [
            share
            if total is None
            else replace(share, **{which: _with_kitchen(getattr(share, which), total, count, translated, weight)})
            for share, total, count in zip(shares, own, counts, strict=True)
        ]
    return shares


def _grams_total(amounts: Amounts) -> Total | None:
    """The total in grams of some amounts, if any (there is at most one)."""
    return next((t for t in amounts.totals if isinstance(t, Total) and t.unit == 'g'), None)


def _apportion(whole: Translation, weight: float, grams: list[float]) -> list[float]:
    """Counts of `whole`'s size and steps for parts of `grams`, adding up to its count: each its steps rounded down,
    then the steps left over to the largest remainders (the first, in a tie)."""
    per_item = whole.per_item
    exact = [g / weight * per_item for g in grams]
    steps = [math.floor(e) for e in exact]
    left = round(whole.count * per_item) - sum(steps)
    for index in sorted(range(len(exact)), key=lambda i: -(exact[i] - steps[i]))[: max(left, 0)]:
        steps[index] += 1
    return [s / per_item if per_item != 1 else s for s in steps]


def _with_kitchen(
    amounts: Amounts, total: Total, count: float | None, whole: Translation | None, weight: float | None
) -> Amounts:
    """`amounts` with its grams total given as `count` items of the whole's size; none when that is no item."""
    kitchen = None
    if count and whole is not None and weight is not None:
        kitchen = Translation(count, whole.size, count * weight, whole.per_item)
    totals = tuple(replace(t, kitchen=kitchen) if t is total else t for t in amounts.totals)
    return replace(amounts, totals=totals)


def _amounts(
    parts: list[ShoppingPart], ingredient: Ingredient | None, kitchen: Region | None, counted: _Counted | None = None
) -> Amounts:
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
    free_text: dict[tuple[str, ItemSize | None], list[ShoppingPart]] = {}
    for part in summed:
        if (unit := _free_text_unit(part.line)) is not None:
            # The line holds its size as text; the total holds an ItemSize, as a count does (#372).
            size = None if part.line.item_size is None else ItemSize(part.line.item_size)
            free_text.setdefault((fold_unit(unit), size), []).append(part)
    regional = weighed_by_region(ingredient)
    # Counts by unit, size (and region, if regional), in the order first met. A part of a regional ingredient with
    # grams is summed in grams; one of no region is weighed as the kitchen's, where the kitchen has its size.
    counts: dict[_CountKey, list[ShoppingPart]] = {}
    stand_ins: dict[int, ShoppingPart] = {}  # by the id of the part each stands in for
    assumed: dict[int, float] = {}  # by the id of a stand-in: the items it assumes
    for part in summed:
        key = _count_key(part, ingredient, regional)
        if key is None or (regional and part.line.normalised_quantity is not None):
            continue
        if regional and (stand_in := _as_kitchens(part, ingredient, kitchen)) is not None:
            stand_ins[id(part)] = stand_in
            assumed[id(stand_in)] = _items(part.line)
            continue
        counts.setdefault(key, []).append(part)
    unweighed = {
        key: of for key, of in counts.items() if key in counted or any(p.line.normalised_quantity is None for p in of)
    }
    as_counts = {id(part) for of in unweighed.values() for part in of}
    summed = [
        stand_ins.get(id(part), part) for part in summed if part.line.quantity is not None and id(part) not in as_counts
    ]
    grams = [part for part in summed if part.line.normalised_unit == 'g']
    millilitres = [part for part in summed if part.line.normalised_unit == 'ml']
    density = ingredient.density_g_per_ml if ingredient is not None else None
    totals: list[Total | CountTotal | FreeTextTotal | WordTotal] = []
    if grams and millilitres and density is not None:
        # The density is the one bridge between the two (it converts the recipe view's lines too): no guess.
        totals.append(_total(grams + millilitres, 'g', ingredient, density, kitchen, assumed))
    else:
        if grams:
            totals.append(_total(grams, 'g', ingredient, None, kitchen, assumed))
        if millilitres:
            totals.append(_total(millilitres, 'ml', ingredient, None, kitchen, assumed))
    totals.extend(_count_total(key, of, ingredient, counted.get(key)) for key, of in unweighed.items())
    totals.extend(_free_text_total(of, size) for (_, size), of in free_text.items())
    totals.extend(WordTotal(word, count) for word, count in words.items())
    return Amounts(tuple(totals), tuple(parts))


def weighed_by_region(ingredient: Ingredient | None) -> bool:
    """Whether an ingredient is weighed by region (eggs): what a size means depends on the recipe's region."""
    return ingredient is not None and any(region is not None for _, region in ingredient.item_weights)


def _as_kitchens(part: ShoppingPart, ingredient: Ingredient | None, kitchen: Region | None) -> ShoppingPart | None:
    """A count of a recipe of unknown region as if of the kitchen's region, weighed with the kitchen's own weight for
    its size; None when there is no kitchen, the region is known, or the kitchen has no weight for the size."""
    if kitchen is None or ingredient is None or part.region is not None or part.line.quantity is None:
        return None
    weight = ingredient.regional_weight(_size(part.line, ingredient), kitchen)
    if weight is None:
        return None
    grams = _items(part.line) * weight
    return replace(part, region=kitchen, line=replace(part.line, normalised_quantity=grams, normalised_unit='g'))


def _items(line: IngredientLine) -> float:
    """How many items a counted line asks for ("1 dozen" would be 12)."""
    assert line.quantity is not None
    unit = _unit(line)
    assert unit is not None
    return line.quantity * unit.factor


def _unit(line: IngredientLine) -> Unit | None:
    """The line's unit, a bare number being a piece, as in scaling; None for a free-text unit ("cans")."""
    typed = line.unit.strip() if line.unit is not None else ''
    try:
        return get_unit(typed or 'piece')
    except UnknownUnitError:
        return None


def _in_kitchen(total: Total, ingredient: Ingredient | None, kitchen: Region | None) -> Translation | None:
    """A total in grams as the kitchen's own items (eggs), as ``translation.translate_total`` sizes them; None for
    one that stays as summed."""
    if kitchen is None or ingredient is None or not ingredient.display_as_count or total.unit != 'g':
        return None
    # As for a line: the kitchen region is about the eggs the cook buys, so only an ingredient weighed for it.
    if not any(region == kitchen for _, region in ingredient.item_weights):
        return None
    if total.has_range:
        return None  # one count cannot stand for "up to" an amount
    weights = kitchen_weights(ingredient, kitchen)
    return translate_total(total.amount, weights, default_size=ingredient.default_item_size)


def _count_key(part: ShoppingPart, ingredient: Ingredient | None, regional: bool) -> _CountKey | None:
    """The count unit, item size and (for a regional ingredient) region of a counted part; None for a part in grams,
    a volume, a free-text unit or an amount word."""
    line = part.line
    if line.quantity is None:
        return None
    unit = _unit(line)
    if unit is None or unit.dimension is not Dimension.COUNT:
        return None
    return unit.name, _size(line, ingredient), part.region if regional else None


def _size(line: IngredientLine, ingredient: Ingredient | None) -> ItemSize:
    return ingredient.size_of(line.item_size) if ingredient is not None else ItemSize(line.item_size or 'each')


def _count_total(
    key: _CountKey, parts: list[ShoppingPart], ingredient: Ingredient | None, reason: UnknownWeight | None
) -> CountTotal:
    """Counted parts of one unit, size (and region); `reason` (the whole list's, for a share) says why it has no
    grams."""
    unit, size, _ = key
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


def _free_text_unit(line: IngredientLine) -> str | None:
    """A line's free-text unit ('cans'), trimmed; None for a known unit, a bare count, or no amount."""
    if line.quantity is None or line.unit is None or not line.unit.strip() or _unit(line) is not None:
        return None
    return line.unit.strip()


def _free_text_total(parts: list[ShoppingPart], size: ItemSize | None) -> FreeTextTotal:
    amount = sum(part.line.quantity or 0.0 for part in parts)
    # Shown in a part's own spelling, one of the same number where there is one: "1 can", "6 cans".
    spellings = [(_free_text_unit(part.line), part.line.quantity) for part in parts]
    matching = [unit for unit, quantity in spellings if (quantity == 1) == (amount == 1)]
    unit = matching[0] if matching else spellings[0][0]
    assert unit is not None
    if not matching and amount != 1:
        unit = _plural(unit)  # only "1 can"s were typed: "2 cans", not "2 can"
    return FreeTextTotal(amount, unit, _has_range(parts), size)


def _plural(word: str) -> str:
    """The plain plural of a unit typed in the singular ("can": "cans", "box": "boxes"), as `fold_unit` reads it."""
    head, space, last = word.rpartition(' ')
    if last.lower() in IRREGULAR_PLURALS:  # "bay leaf": "bay leaves", its first letter's case kept
        return head + space + last[0] + IRREGULAR_PLURALS[last.lower()][1:]
    return f'{word}es' if word.lower().endswith(('ch', 'sh', 's', 'x')) else f'{word}s'


def _has_range(parts: list[ShoppingPart]) -> bool:
    return any(
        scaled_low_end(p.line.quantity_text, p.line.quantity, p.line.scaled_by) is not None
        for p in parts
        if p.line.quantity is not None
    )


def _total(
    parts: list[ShoppingPart],
    unit: Literal['g', 'ml'],
    ingredient: Ingredient | None,
    density: float | None,
    kitchen: Region | None = None,
    assumed: dict[int, float] | None = None,
) -> Total:
    """Parts summed in `unit`; `assumed` holds the parts weighed as the kitchen's items, by id, with their count."""
    assumed = assumed or {}
    amount = 0.0
    for part in parts:
        assert part.line.normalised_quantity is not None
        normalised = part.line.normalised_quantity
        # Only millilitres joining grams get here with a density.
        amount += normalised * density if density is not None and part.line.normalised_unit == 'ml' else normalised
    counted = [assumed[id(part)] for part in parts if id(part) in assumed]
    total = Total(
        amount,
        unit,
        _entered(parts, ingredient),
        _has_range(parts),
        assumed=Assumed(sum(counted), kitchen) if counted and kitchen is not None else None,
    )
    # Counts all of the kitchen's own eggs, in whatever sizes, are its eggs already: never re-sized into others.
    own = kitchen is not None and all(_counted_in(part, ingredient, kitchen) for part in parts)
    return total if own else replace(total, kitchen=_in_kitchen(total, ingredient, kitchen))


def _counted_in(part: ShoppingPart, ingredient: Ingredient | None, kitchen: Region) -> bool:
    """Whether a part is a count weighed in the kitchen's region, or with a weight that holds everywhere."""
    key = _entered_key(part, ingredient)
    return key is not None and key[1] is not None and key[2] in (kitchen, None)


def _entered(parts: list[ShoppingPart], ingredient: Ingredient | None) -> Entered | None:
    """How every part was entered, when they agree; None when they differ (or a unit cannot be read)."""
    keys = {_entered_key(part, ingredient) for part in parts}
    if len(keys) != 1 or None in keys:
        return None
    (key,) = keys
    assert key is not None
    unit, size, region = key
    amount = sum(part.line.quantity or 0.0 for part in parts)
    return Entered(unit, size, region, amount, _typed_in_two_units(parts, amount))


def _typed_in_two_units(parts: list[ShoppingPart], amount: float) -> tuple[str, float] | None:
    for line in (part.line for part in parts):
        if line.quantity_text is None:
            continue
        compound = compound_amount(line.quantity_text, line.unit)
        # A line stored when only its first number was read is what its number says, not its text.
        if compound is not None and math.isclose(compound.quantity * line.scaled_by, line.quantity or 0, rel_tol=1e-6):
            return line.quantity_text, amount / compound.quantity
    return None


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
