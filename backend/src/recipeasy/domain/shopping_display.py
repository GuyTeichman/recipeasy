"""The shopping list as shown: each total of `domain.shopping` as text, by the recipe view's own rules.

A total is shown as a recipe line is (`recipe_display.line_amount`): rounding, the chosen units, and eggs count
first. Under metric weight, eggs summed across regions are given in the kitchen region's own eggs, to the nearest
half or tenth where no whole count fits (the domain's `Total.kitchen`), with any eggs of unknown region it took as the
kitchen's said. A count with no grams is shown as a count with the view's note on why, a free-text unit as a count in
it ("6 cans"), and amount words by word ("2 pinches"), marked not scaled. A part that cannot be summed is shown beside
the totals as the view would show its line.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from recipeasy.domain.catalogue import Ingredient, IngredientCategory, ItemSize, Region, top_category
from recipeasy.domain.display import DisplayNote, DisplayPreference, display_free_text, display_line
from recipeasy.domain.recipe import IngredientLine
from recipeasy.domain.recipe_display import BAKER_UNITS, ShownTranslation, line_amount, shown_translation
from recipeasy.domain.resolution import ResolvedTree
from recipeasy.domain.shopping import (
    Amounts,
    CountTotal,
    Excluded,
    FreeTextTotal,
    Share,
    ShoppingItem,
    ShoppingPart,
    Total,
    WordTotal,
    by_category,
)
from recipeasy.domain.translation import count_text, region_tag

__all__ = [
    'ShownAmounts',
    'ShownAssumed',
    'ShownItem',
    'ShownPart',
    'ShownShare',
    'ShownTotal',
    'StaleVariant',
    'shown_items',
    'stale_variants',
]


@dataclass(frozen=True)
class ShownAssumed:
    """Items of recipes with no region that a total takes as the kitchen region's own: an assumption, to show."""

    count: float
    text: str
    region: Region


@dataclass(frozen=True)
class ShownTotal:
    """Parts of one ingredient added up, ready to show: '563 g', '6 large Egg (300 g)', '6 cans', '2 pinches'."""

    text: str
    weight_text: str | None = None  # of a count shown count first, after the name; of a spoon in metric weight
    item_size: ItemSize | None = None  # of a count of one size
    note: DisplayNote | None = None  # why it is not in the chosen units
    region_tag: Region | None = None  # the region a count's size means, when not the kitchen's
    translation: ShownTranslation | None = None  # in the kitchen's own items, to show instead of `text`
    assumed: ShownAssumed | None = None
    has_range: bool = False  # a part is a typed range, counted at its high end
    not_scaled: bool = False  # amount words, counted as written


@dataclass(frozen=True)
class ShownPart:
    """A line that could not be added to a total, as the recipe view shows it, with why, and its amount beside it."""

    part: ShoppingPart
    excluded: Excluded
    text: str | None
    weight_text: str | None
    note: DisplayNote | None


@dataclass(frozen=True)
class ShownAmounts:
    """What an ingredient comes to: its totals, and the lines that could not be summed."""

    totals: tuple[ShownTotal, ...]
    others: tuple[ShownPart, ...]


@dataclass(frozen=True)
class ShownShare:
    """One chosen recipe's share of an ingredient: its totals alone."""

    source: int
    required: tuple[ShownTotal, ...]
    optional: tuple[ShownTotal, ...]


@dataclass(frozen=True)
class ShownItem:
    """One ingredient on the list, under its top-level category."""

    ingredient_id: str
    name: str
    category: IngredientCategory | None
    required: ShownAmounts
    optional: ShownAmounts
    by_source: tuple[ShownShare, ...]


@dataclass(frozen=True)
class StaleVariant:
    """A variant in a tree with operations that no longer apply: the list follows its base for those."""

    variant_id: str
    variant_name: str
    recipe_id: str
    recipe_title: str


def shown_items(
    items: Sequence[ShoppingItem],
    units: DisplayPreference,
    ingredient: Callable[[str], Ingredient | None],
    kitchen: Region | None,
    categories: Mapping[str, IngredientCategory],
) -> tuple[ShownItem, ...]:
    """The items of a list as shown in `units`, grouped by their ingredient's top-level category (#178).

    `ingredient` looks one up by id (None for one that is gone), `kitchen` is the kitchen region, and `categories` is
    every ingredient category by id.
    """

    def category_of(ingredient_id: str) -> IngredientCategory | None:
        food = ingredient(ingredient_id)
        return None if food is None else top_category(food.category_id, categories)

    return tuple(
        _shown_item(item, group.category, units, ingredient(item.ingredient_id), kitchen)
        for group in by_category(items, category_of)
        for item in group.items
    )


def stale_variants(trees: Sequence[ResolvedTree], name_of: Callable[[str], str]) -> tuple[StaleVariant, ...]:
    """The variants in the resolved trees with stale operations, each once, in tree order and top first.

    `name_of` gives a variant's name by its id.
    """
    found: dict[str, StaleVariant] = {}
    for tree in trees:
        nodes = [tree]
        while nodes:
            node = nodes.pop(0)
            if node.variant_id is not None and node.stale and node.variant_id not in found:
                found[node.variant_id] = StaleVariant(
                    variant_id=node.variant_id,
                    variant_name=name_of(node.variant_id),
                    recipe_id=node.recipe.id,
                    recipe_title=node.recipe.title,
                )
            nodes.extend(node.sub_recipes)
    return tuple(found.values())


def _shown_item(
    item: ShoppingItem,
    category: IngredientCategory | None,
    units: DisplayPreference,
    food: Ingredient | None,
    kitchen: Region | None,
) -> ShownItem:
    def amounts(of: Amounts) -> ShownAmounts:
        return ShownAmounts(
            totals=tuple(_shown_total(total, units, food, kitchen) for total in of.totals),
            others=tuple(
                _shown_part(part, part.excluded, units, food) for part in of.parts if part.excluded is not None
            ),
        )

    # A share reads as its total does: as a small amount (a spoon where one fits) only where the total is one.
    required_spoons, optional_spoons = _small(item.required, units, food), _small(item.optional, units, food)

    def share(of: Share) -> ShownShare:
        return ShownShare(
            source=of.source,
            required=tuple(_shown_total(t, units, food, kitchen, spoons=required_spoons) for t in of.required.totals),
            optional=tuple(_shown_total(t, units, food, kitchen, spoons=optional_spoons) for t in of.optional.totals),
        )

    return ShownItem(
        ingredient_id=item.ingredient_id,
        name=item.name,
        category=category,
        required=amounts(item.required),
        optional=amounts(item.optional),
        by_source=tuple(share(s) for s in item.by_source),
    )


def _small(of: Amounts, units: DisplayPreference, ingredient: Ingredient | None) -> bool:
    """Whether a total in grams or millilitres of these amounts is a small amount, shown as a spoon where one fits."""
    ingredient_id = None if ingredient is None else ingredient.id
    return any(
        line_amount(_total_line(total, ingredient_id), units, ingredient, _region(total)).small
        for total in of.totals
        if isinstance(total, Total)
    )


def _region(total: Total) -> Region | None:
    """The region a total's count is weighed in, the one its parts share; grams and volumes have none."""
    return None if total.entered is None else total.entered.region


def _total_line(total: Total, ingredient_id: str | None) -> IngredientLine:
    """A total as a line, so it is shown by the recipe view's own rules: in the unit its parts were all entered
    in when they agree (6 large eggs, 3 tbsp), else in the grams or millilitres they were summed in."""
    entered = total.entered
    if entered is None:
        return IngredientLine(
            id='total', position=0, quantity=total.amount, unit=total.unit, ingredient_id=ingredient_id
        )
    return IngredientLine(
        id='total',
        position=0,
        quantity=entered.amount,
        unit=entered.unit,
        item_size=None if entered.item_size is None else entered.item_size.value,
        ingredient_id=ingredient_id,
    )


def _shown_total(
    total: Total | CountTotal | FreeTextTotal | WordTotal,
    units: DisplayPreference,
    ingredient: Ingredient | None,
    kitchen: Region | None,
    *,
    spoons: bool = True,
) -> ShownTotal:
    """A total as shown; `spoons` False shows a small amount as a larger one is (a share of a total with no spoon)."""
    if isinstance(total, WordTotal):
        return _shown_words(total)
    if isinstance(total, FreeTextTotal):
        return _shown_free_text(total)
    if isinstance(total, CountTotal):
        return _shown_count(total, units, ingredient, kitchen)
    line = _total_line(total, None if ingredient is None else ingredient.id)
    region = _region(total)
    amount = line_amount(line, units, ingredient, region, spoons=spoons)
    text, weight_text = amount.text, amount.weight_text
    assert text is not None  # a total always has an amount
    translated = total.kitchen if units in BAKER_UNITS else None
    return ShownTotal(
        text=text,
        weight_text=weight_text,
        item_size=None if total.entered is None else total.entered.item_size,
        note=amount.note,
        region_tag=None if ingredient is None else region_tag(line, ingredient, region, kitchen),
        translation=None
        if translated is None or ingredient is None
        # The summed grams: beside the count of a total shown count first, else the amount itself.
        else shown_translation(translated, ingredient, weight_text or text),
        assumed=None
        if total.assumed is None
        else ShownAssumed(
            count=total.assumed.count,
            text=count_text(total.assumed.count),
            region=total.assumed.region,
        ),
        has_range=total.has_range,
    )


def _shown_count(
    total: CountTotal, units: DisplayPreference, ingredient: Ingredient | None, kitchen: Region | None
) -> ShownTotal:
    """A count with no grams, shown as the recipe view shows a count with no weight: as entered, with why."""
    line = IngredientLine(
        id='total',
        position=0,
        quantity=total.amount,
        unit=total.unit,
        item_size=total.item_size.value,
        ingredient_id=None if ingredient is None else ingredient.id,
    )
    # No weight per item is passed: some part has none, so any grams would be only part of the count.
    # In Metric or Imperial a count with no weight is as Metric shows it: as entered, with the note saying why.
    preference = DisplayPreference.METRIC_WEIGHT if units in BAKER_UNITS else units
    shown = display_line(line, preference, weight_unknown=total.weight_unknown)
    assert shown is not None  # a count always has an amount
    return ShownTotal(
        text=shown.text,
        item_size=total.item_size,
        note=shown.note,
        region_tag=None if ingredient is None else region_tag(line, ingredient, total.region, kitchen),
        # No translation: the kitchen's eggs are worked out from grams, which this count has not got.
        has_range=total.has_range,
    )


def _shown_free_text(total: FreeTextTotal) -> ShownTotal:
    """A free-text unit summed as a count, as the recipe view shows a scaled one: '6 cans', '4½ jars'."""
    return ShownTotal(
        text=display_free_text(total.amount, total.unit).text, item_size=total.item_size, has_range=total.has_range
    )


def _shown_words(total: WordTotal) -> ShownTotal:
    """Amount words added up: '2 pinches', '1 dash'."""
    word = total.word if total.count == 1 else _plural(total.word)
    return ShownTotal(text=f'{total.count} {word}', not_scaled=True)


def _plural(word: str) -> str:
    """The plural of an amount word: pinches, dashes, splashes; handfuls, knobs, drizzles."""
    return f'{word}es' if word.endswith(('ch', 'sh', 's', 'x')) else f'{word}s'


def _shown_part(
    part: ShoppingPart, excluded: Excluded, units: DisplayPreference, ingredient: Ingredient | None
) -> ShownPart:
    amount = line_amount(part.line, units, ingredient, part.region)
    return ShownPart(part=part, excluded=excluded, text=amount.text, weight_text=amount.weight_text, note=amount.note)
