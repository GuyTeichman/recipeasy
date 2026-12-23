"""GET .../shopping-list: every ingredient a recipe or variant needs, summed through its sub-recipes (#66).

The list is worked out in the domain (`domain.shopping`) from the same resolved, scaled tree as the
recipe view, and each total is shown with the view's own rules (`recipe_view.line_amount`): rounding,
the chosen units, and eggs count first. Under metric weight, eggs summed across regions are given in the
kitchen region's own eggs, to the nearest half or tenth where no whole count fits (the domain's
`Total.kitchen`), with any eggs of unknown region it took as the kitchen's said. A count with no grams is
shown as a count with the view's note on why, a free-text unit as a count in it ("6 cans"), and amount
words by word ("2 pinches"), marked not scaled. A part that cannot be summed is shown beside the totals as
the view would show its line.

POST /api/shopping-list makes one list for several recipes and variants, each scaled on its own, summed
by the same rules (`domain.shopping.combined_shopping_list`), each total with every recipe's share. It is a
read sent as a POST: each chosen recipe is a small record with optional fields (variant, factor or target
yield), which repeated query parameters could only carry as parallel lists that fall out of step when one
is left out. Nothing is stored; the web app keeps the selection in its own URL.
"""

import sqlite3
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from recipeasy import db
from recipeasy.api.auth import Reader
from recipeasy.api.deps import Connection
from recipeasy.api.errors import CONFLICT, NOT_FOUND
from recipeasy.api.recipe_fields import Id
from recipeasy.api.recipe_view import (
    BAKER_UNITS,
    TARGETS_MEASURED_WEIGHT,
    Factor,
    TranslationView,
    YieldAmount,
    line_amount,
    scale_factor,
    yield_text_of,
)
from recipeasy.domain.catalogue import Ingredient, IngredientCategory, Region, RegionKey, top_category
from recipeasy.domain.display import DisplayNote, DisplayPreference, display_free_text, display_line
from recipeasy.domain.errors import NotFoundError
from recipeasy.domain.inflection import counted_name
from recipeasy.domain.limits import MAX_SCALE_FACTOR, MIN_SCALE_FACTOR
from recipeasy.domain.recipe import IngredientLine, Recipe
from recipeasy.domain.resolution import Library, ResolvedTree, resolve
from recipeasy.domain.scaling import ScaledTree, ScalingError, scale_resolved, targets_measured_weight
from recipeasy.domain.shopping import (
    Amounts,
    CountTotal,
    Excluded,
    FreeTextTotal,
    Share,
    ShoppingItem,
    ShoppingPart,
    SubRecipeProblem,
    Total,
    WordTotal,
    by_category,
    combined_shopping_list,
    shopping_list,
)
from recipeasy.domain.translation import count_text, region_tag
from recipeasy.domain.variant import Variant, VariantStatus
from recipeasy.repositories import catalogue as catalogue_repo
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import resolution as resolution_repo
from recipeasy.repositories import settings as settings_repo
from recipeasy.repositories import variants as variant_repo

router = APIRouter(prefix='/api/recipes/{recipe_id}', tags=['recipes'])

ItemSizeKey = Literal['each', 's', 'm', 'l', 'xl']


class AssumedView(BaseModel):
    """Items of recipes with no region that a total takes as the kitchen region's own: an assumption, to show."""

    count: float
    text: str = Field(description="The count as read ('2', '1½', '0.8')")
    region: RegionKey = Field(description="The kitchen's region, whose sizes they are taken as")


class ShoppingTotalView(BaseModel):
    """Parts of one ingredient added up, ready to show as a recipe line is: '563 g', '6 large Egg (300 g)', a count
    with no weight per item ('7.5'), a free-text unit ('6 cans'), or an amount word ('2 pinches')."""

    text: str = Field(
        description="The amount to show ('563 g', '3 tbsp', '2 pinches'); for a count shown count first, the count"
    )
    weight_text: str | None = Field(
        description='For a count shown count first (eggs, under metric weight or imperial): its weight, to show after '
        "the name ('6 large Egg (300 g)'). Null otherwise, and always for a count some part of which has no grams"
    )
    item_size: ItemSizeKey | None = Field(description='For a count of one size: that size; null otherwise')
    note: DisplayNote | None = Field(description='Why the total is not in the chosen units')
    region_tag: RegionKey | None = Field(
        description="The region a count's size means, when a kitchen region is set and differs from it"
    )
    translation: TranslationView | None = Field(
        description="Under metric weight or imperial with a kitchen region set: the total in the kitchen's own items, "
        'to show '
        'instead of `text`: a whole count if one is within 5 %, else to the nearest half, else to one decimal. Null '
        "when it stays as summed (already the kitchen's eggs, a range, or no egg)"
    )
    assumed: AssumedView | None = Field(
        description="Eggs of recipes with no region this total takes as the kitchen region's sizes: say so beside it "
        "('2 assumed to be EU/UK sizes'). Null when none are"
    )
    has_range: bool = Field(
        description="A part is a typed range ('2-3 eggs'), counted at its high end: the total is the most needed"
    )
    not_scaled: bool = Field(
        description="Amount words ('a pinch') added up by word: counted as written, as scaling leaves them"
    )


class ShoppingPartView(BaseModel):
    """A line that could not be added to a total, shown as the recipe view shows it, with why and where from."""

    text: str | None = Field(description="Its amount as shown ('2 cans'); null if unmeasured: show `quantity_text`")
    weight_text: str | None = Field(description='Its grams beside a count shown count first, as in the recipe view')
    quantity_text: str | None = Field(description="As typed ('to taste')")
    item_size: ItemSizeKey | None
    note: DisplayNote | None = Field(description='Why the amount is not in the chosen units')
    excluded: Excluded = Field(
        description="Why it is not summed: 'unmeasured' (no amount, or none of the amount words: 'to taste'), "
        "or 'sub_recipe_amount_unknown' (in a sub-recipe whose share is unknown: as written)"
    )
    recipe_title: str = Field(description='The recipe (or sub-recipe) the line is in')


class ShoppingAmountsView(BaseModel):
    """What an ingredient comes to: totals (grams first, then millilitres when no density joins them) and the rest."""

    totals: list[ShoppingTotalView]
    others: list[ShoppingPartView] = Field(description='Lines that could not be summed, listed beside the totals')


class ShoppingCategoryView(BaseModel):
    """The top-level ingredient category an item is grouped under."""

    id: Id
    name: str


CATEGORY = 'The top-level category of its ingredient, which the list is grouped by; null when it has none'
ITEMS = 'Grouped by `category`: the groups by name, the uncategorised last; alphabetical by name inside each group'


class ShoppingItemView(BaseModel):
    """One ingredient on the list."""

    ingredient_id: Id
    name: str
    category: ShoppingCategoryView | None = Field(description=CATEGORY)
    required: ShoppingAmountsView
    optional: ShoppingAmountsView = Field(
        description='Optional lines, and every line under an optional sub-recipe: summed apart, never in `required`'
    )


class FlaggedSubRecipeView(BaseModel):
    """A sub-recipe the list cannot fully account for."""

    line_id: Id = Field(description='The line asking for it')
    title: str
    problem: SubRecipeProblem = Field(
        description="'amount_unknown': its share cannot be worked out or its line asks for none, so its lines are "
        "listed as written and not summed; 'no_lines': it has no ingredient lines, so what it needs is unknown"
    )


class NeedsReviewView(BaseModel):
    """A variant in the tree with operations that no longer apply: the list follows its base for those."""

    variant_id: Id
    variant_name: str
    recipe_id: Id = Field(description='The recipe it is a variant of')
    recipe_title: str


class ShoppingVariantRef(BaseModel):
    """Which variant the list is for."""

    id: Id
    name: str
    status: VariantStatus


MEASURED_WEIGHT = (
    'What the whole recipe weighs, scaled; null if not weighed. With it, a target weight (`yield_amount` in a '
    'weight `yield_unit`) scales through it when the yield is not a weight'
)


class ShoppingListView(BaseModel):
    """A recipe's (or variant's) shopping list, scaled by `factor`, its amounts in `units`."""

    id: Id
    title: str
    variant: ShoppingVariantRef | None = Field(description='The variant listed; null for the recipe itself')
    factor: float
    units: DisplayPreference
    yield_quantity: float | None = Field(description='Scaled; with `yield_unit`, what a target yield is scaled from')
    yield_unit: str | None
    yield_text: str | None = Field(description="What the scaled recipe makes ('2 cakes'); null if none")
    measured_weight_g: float | None = Field(description=MEASURED_WEIGHT)
    targets_measured_weight: bool = Field(description=TARGETS_MEASURED_WEIGHT)
    items: list[ShoppingItemView] = Field(description=ITEMS)
    flagged: list[FlaggedSubRecipeView]
    needs_review: list[NeedsReviewView] = Field(
        description='Every variant in the tree, the one listed included, with stale operations, worked out live: '
        'those operations are skipped, so the list may not be what the cook meant'
    )


YieldUnit = Annotated[str | None, Query(description="Default: the recipe's own yield unit")]


@router.get('/shopping-list', dependencies=[Reader], responses=NOT_FOUND | CONFLICT)
def get_shopping_list(
    conn: Connection,
    recipe_id: str,
    factor: Factor = None,
    yield_amount: YieldAmount = None,
    yield_unit: YieldUnit = None,
    units: DisplayPreference = DisplayPreference.METRIC_WEIGHT,
) -> ShoppingListView:
    """The recipe's shopping list, scaled by `factor` or to a target yield (not both), in `units`.

    Every sub-recipe is followed with the variant its line names. 409 as for the recipe view.
    """
    with db.read_snapshot(conn):
        recipe = recipe_repo.get_recipe(conn, recipe_id)
        return _build(conn, recipe, None, factor, yield_amount, yield_unit, units)


@router.get('/variants/{variant_id}/shopping-list', dependencies=[Reader], responses=NOT_FOUND | CONFLICT)
def get_variant_shopping_list(
    conn: Connection,
    recipe_id: str,
    variant_id: str,
    factor: Factor = None,
    yield_amount: YieldAmount = None,
    yield_unit: YieldUnit = None,
    units: DisplayPreference = DisplayPreference.METRIC_WEIGHT,
) -> ShoppingListView:
    """The variant's shopping list, resolved, as the recipe's is (same parameters).

    A sub-recipe variant it switches to is the one listed. 409 as for the recipe view, or if the variant
    was written by a newer Recipeasy.
    """
    with db.read_snapshot(conn):
        recipe = recipe_repo.get_recipe(conn, recipe_id)
        variant = variant_repo.get_variant(conn, variant_id, base_recipe_id=recipe_id)
        return _build(conn, recipe, variant, factor, yield_amount, yield_unit, units)


# --- one list across several recipes --------------------------------------------------------------------

combined_router = APIRouter(prefix='/api/shopping-list', tags=['recipes'])

# The most recipes one list takes: a week's menu with room to spare, and a bound on the work one request asks for.
MAX_CHOSEN = 30


class ChosenRecipe(BaseModel):
    """A recipe, or one of its variants, on a list across several, scaled on its own."""

    recipe_id: Id
    variant_id: Id | None = Field(default=None, description='One of its variants to list instead; null for the recipe')
    factor: float | None = Field(default=None, ge=MIN_SCALE_FACTOR, le=MAX_SCALE_FACTOR, allow_inf_nan=False)
    yield_amount: float | None = Field(
        default=None, gt=0, allow_inf_nan=False, description='A target yield, instead of a factor'
    )
    yield_unit: str | None = Field(default=None, description="Default: the recipe's own yield unit")


class CombinedShoppingListIn(BaseModel):
    """The recipes to shop for, each with its own scale, and the units to show the amounts in."""

    recipes: list[ChosenRecipe] = Field(min_length=1, max_length=MAX_CHOSEN)
    units: DisplayPreference = DisplayPreference.METRIC_WEIGHT


class ShoppingSourceView(BaseModel):
    """A chosen recipe as listed: what it is, and the scale it was listed at."""

    recipe_id: Id
    title: str
    variant: ShoppingVariantRef | None = Field(description='The variant listed; null for the recipe itself')
    factor: float
    yield_quantity: float | None = Field(description='Scaled; with `yield_unit`, what a target yield is scaled from')
    yield_unit: str | None
    yield_text: str | None = Field(description="What the scaled recipe makes ('24 cookies'); null if none")
    measured_weight_g: float | None = Field(description=MEASURED_WEIGHT)
    targets_measured_weight: bool = Field(description=TARGETS_MEASURED_WEIGHT)


class SourcedPartView(ShoppingPartView):
    """A line that could not be added to a total, and the chosen recipe it is under."""

    source: int = Field(description='Its chosen recipe: an index into `sources`')


class SourcedAmountsView(BaseModel):
    """What an ingredient comes to across every chosen recipe: its totals, and the lines that could not be summed."""

    totals: list[ShoppingTotalView]
    others: list[SourcedPartView] = Field(description='Lines that could not be summed, listed beside the totals')


class ShareView(BaseModel):
    """One chosen recipe's share of an ingredient: its totals alone, summed by the same rules."""

    source: int = Field(description='The chosen recipe: an index into `sources`')
    required: list[ShoppingTotalView]
    optional: list[ShoppingTotalView]


class CombinedShoppingItemView(BaseModel):
    """One ingredient on a list across several recipes."""

    ingredient_id: Id
    name: str
    category: ShoppingCategoryView | None = Field(description=CATEGORY)
    required: SourcedAmountsView
    optional: SourcedAmountsView = Field(
        description='Optional lines, and every line under an optional sub-recipe: summed apart, never in `required`'
    )
    by_source: list[ShareView] = Field(
        description='Each chosen recipe with a part of it, in the order chosen: where the totals come from. A share '
        'with no totals has only lines that could not be summed (in `others`)'
    )


class SourcedFlagView(FlaggedSubRecipeView):
    """A sub-recipe the list cannot fully account for, and the chosen recipe it is under."""

    source: int = Field(description='Its chosen recipe: an index into `sources`')


class CombinedShoppingListView(BaseModel):
    """One shopping list for several recipes, each scaled on its own, its amounts in `units`."""

    units: DisplayPreference
    sources: list[ShoppingSourceView] = Field(description='The chosen recipes, in the order asked for')
    items: list[CombinedShoppingItemView] = Field(description=ITEMS)
    flagged: list[SourcedFlagView]
    needs_review: list[NeedsReviewView] = Field(
        description='Every variant in any chosen tree with stale operations, each once, worked out live: those '
        'operations are skipped, so the list may not be what the cook meant'
    )


@combined_router.post('', dependencies=[Reader], responses=NOT_FOUND | CONFLICT)
def get_combined_shopping_list(conn: Connection, body: CombinedShoppingListIn) -> CombinedShoppingListView:
    """One shopping list for several recipes and variants, each scaled by its own factor or target yield.

    A read, sent as a body because each recipe has several optional fields. Each ingredient is summed across them
    all by the one-recipe list's rules, with each recipe's share. The same recipe may be chosen more than once. 404
    if a recipe, or a variant of that recipe, is not found; 422 at the entry for a bad scale; 409 as for one recipe.
    """
    with db.read_snapshot(conn):
        chosen: list[_Chosen] = []
        library = resolution_repo.library(conn)
        leaveners = catalogue_repo.leavening_ingredient_ids(conn)
        sources: list[ShoppingSourceView] = []
        for index, wanted in enumerate(body.recipes):
            recipe = recipe_repo.get_recipe(conn, wanted.recipe_id)
            variant = (
                None
                if wanted.variant_id is None
                else variant_repo.get_variant(conn, wanted.variant_id, base_recipe_id=wanted.recipe_id)
            )
            scaled = _scaled(
                conn,
                recipe,
                variant,
                wanted.factor,
                wanted.yield_amount,
                wanted.yield_unit,
                ('body', 'recipes', index),
                library,
                leaveners,
            )
            chosen.append(scaled)
            sources.append(
                ShoppingSourceView(
                    recipe_id=recipe.id,
                    title=recipe.title,
                    variant=_variant_ref(variant),
                    factor=scaled.factor,
                    yield_quantity=scaled.tree.recipe.yield_quantity,
                    yield_unit=scaled.tree.recipe.yield_unit,
                    yield_text=yield_text_of(scaled.tree.recipe),
                    measured_weight_g=scaled.tree.recipe.measured_weight_g,
                    targets_measured_weight=targets_measured_weight(scaled.tree.recipe),
                )
            )
        ingredient = _ingredients(conn)
        kitchen = settings_repo.kitchen_region(conn)
        with _out_of_range_as_409():
            found = combined_shopping_list([c.tree for c in chosen], ingredient, kitchen)
        units = body.units

        def amounts(of: Amounts, food: Ingredient | None) -> SourcedAmountsView:
            return SourcedAmountsView(
                totals=[_total_view(total, units, food, kitchen) for total in of.totals],
                others=[
                    SourcedPartView(**_part_view(part, units, food).model_dump(), source=part.source)
                    for part in of.parts
                    if part.excluded is not None
                ],
            )

        def share(of: Share, food: Ingredient | None, spoons: tuple[bool, bool]) -> ShareView:
            # A share reads as its total does: as a small amount (a spoon where one fits) only where the total is one.
            return ShareView(
                source=of.source,
                required=[_total_view(t, units, food, kitchen, spoons=spoons[0]) for t in of.required.totals],
                optional=[_total_view(t, units, food, kitchen, spoons=spoons[1]) for t in of.optional.totals],
            )

        items = []
        for item, category in _grouped(conn, found.items, ingredient):
            food = ingredient(item.ingredient_id)
            items.append(
                CombinedShoppingItemView(
                    ingredient_id=item.ingredient_id,
                    name=item.name,
                    category=category,
                    required=amounts(item.required, food),
                    optional=amounts(item.optional, food),
                    by_source=[
                        share(s, food, (_small(item.required, units, food), _small(item.optional, units, food)))
                        for s in item.by_source
                    ],
                )
            )
        return CombinedShoppingListView(
            units=units,
            sources=sources,
            items=items,
            flagged=[
                SourcedFlagView(line_id=f.line_id, title=f.title, problem=f.problem, source=f.source)
                for f in found.flagged
            ],
            needs_review=_needs_review(conn, [c.resolved for c in chosen]),
        )


def _build(
    conn: sqlite3.Connection,
    recipe: Recipe,
    variant: Variant | None,
    factor: float | None,
    yield_amount: float | None,
    yield_unit: str | None,
    units: DisplayPreference,
) -> ShoppingListView:
    chosen = _scaled(conn, recipe, variant, factor, yield_amount, yield_unit)
    ingredient = _ingredients(conn)
    kitchen = settings_repo.kitchen_region(conn)
    with _out_of_range_as_409():
        found = shopping_list(chosen.tree, ingredient, kitchen)

    def amounts(of: Amounts, food: Ingredient | None) -> ShoppingAmountsView:
        return ShoppingAmountsView(
            totals=[_total_view(total, units, food, kitchen) for total in of.totals],
            others=[_part_view(part, units, food) for part in of.parts if part.excluded is not None],
        )

    return ShoppingListView(
        id=recipe.id,
        title=recipe.title,
        variant=_variant_ref(variant),
        factor=chosen.factor,
        units=units,
        yield_quantity=chosen.tree.recipe.yield_quantity,
        yield_unit=chosen.tree.recipe.yield_unit,
        yield_text=yield_text_of(chosen.tree.recipe),
        measured_weight_g=chosen.tree.recipe.measured_weight_g,
        targets_measured_weight=targets_measured_weight(chosen.tree.recipe),
        items=[
            ShoppingItemView(
                ingredient_id=item.ingredient_id,
                name=item.name,
                category=category,
                required=amounts(item.required, ingredient(item.ingredient_id)),
                optional=amounts(item.optional, ingredient(item.ingredient_id)),
            )
            for item, category in _grouped(conn, found.items, ingredient)
        ],
        needs_review=_needs_review(conn, [chosen.resolved]),
        flagged=[FlaggedSubRecipeView(line_id=f.line_id, title=f.title, problem=f.problem) for f in found.flagged],
    )


@dataclass(frozen=True)
class _Chosen:
    """A recipe or variant resolved and scaled, with the factor it was scaled by."""

    factor: float
    resolved: ResolvedTree
    tree: ScaledTree


def _scaled(
    conn: sqlite3.Connection,
    recipe: Recipe,
    variant: Variant | None,
    factor: float | None,
    yield_amount: float | None,
    yield_unit: str | None,
    at: tuple[str | int, ...] = ('query',),
    library: Library | None = None,
    leaveners: Collection[str] | None = None,
) -> _Chosen:
    """Resolve and scale a recipe or variant as the recipe view does; 422 at `at` for a bad scale, 409 as the view.

    `library` and `leaveners` are loaded here unless given: a list across several recipes loads them once.
    """
    if leaveners is None:
        leaveners = catalogue_repo.leavening_ingredient_ids(conn)
    if library is None:
        library = resolution_repo.library(conn)
    # A patch cannot change the yield, so the base's yield gives the factor for a variant too (as in the view).
    top_factor = scale_factor(recipe, factor, yield_amount, yield_unit, leaveners, at)
    with _out_of_range_as_409():
        resolved = resolve(recipe, variant, library)
        tree = scale_resolved(resolved, top_factor, leavening_ingredient_ids=leaveners)
    return _Chosen(top_factor, resolved, tree)


@contextmanager
def _out_of_range_as_409() -> Iterator[None]:
    """Answer 409, as the recipe view does, when a scaled amount or a total is out of range (ScalingError)."""
    try:
        yield
    except ScalingError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


def _ingredients(conn: sqlite3.Connection) -> Callable[[str], Ingredient | None]:
    """Look an ingredient up by id, each once; None for one that is gone."""
    found: dict[str, Ingredient | None] = {}

    def ingredient(ingredient_id: str) -> Ingredient | None:
        if ingredient_id not in found:
            try:
                found[ingredient_id] = catalogue_repo.get_ingredient(conn, ingredient_id)
            except NotFoundError:
                found[ingredient_id] = None
        return found[ingredient_id]

    return ingredient


def _grouped(
    conn: sqlite3.Connection,
    items: Sequence[ShoppingItem],
    ingredient: Callable[[str], Ingredient | None],
) -> list[tuple[ShoppingItem, ShoppingCategoryView | None]]:
    """The items in list order, grouped by their ingredient's top-level category (#178), each with it."""
    categories = {category.id: category for category in catalogue_repo.list_categories(conn)}

    def category_of(ingredient_id: str) -> IngredientCategory | None:
        food = ingredient(ingredient_id)
        return None if food is None else top_category(food.category_id, categories)

    return [
        (item, None if group.category is None else ShoppingCategoryView(id=group.category.id, name=group.category.name))
        for group in by_category(items, category_of)
        for item in group.items
    ]


def _variant_ref(variant: Variant | None) -> ShoppingVariantRef | None:
    return None if variant is None else ShoppingVariantRef(id=variant.id, name=variant.name, status=variant.status)


def _needs_review(conn: sqlite3.Connection, trees: list[ResolvedTree]) -> list[NeedsReviewView]:
    """The variants in the resolved trees with stale operations, each once, in tree order and top first."""
    found: dict[str, NeedsReviewView] = {}
    for tree in trees:
        nodes = [tree]
        while nodes:
            node = nodes.pop(0)
            if node.variant_id is not None and node.stale and node.variant_id not in found:
                name = variant_repo.get_variant(conn, node.variant_id).name
                found[node.variant_id] = NeedsReviewView(
                    variant_id=node.variant_id,
                    variant_name=name,
                    recipe_id=node.recipe.id,
                    recipe_title=node.recipe.title,
                )
            nodes.extend(node.sub_recipes)
    return list(found.values())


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


def _total_view(
    total: Total | CountTotal | FreeTextTotal | WordTotal,
    units: DisplayPreference,
    ingredient: Ingredient | None,
    kitchen: Region | None,
    *,
    spoons: bool = True,
) -> ShoppingTotalView:
    """A total as shown; `spoons` False shows a small amount as a larger one is (a share of a total with no spoon)."""
    if isinstance(total, WordTotal):
        return _word_view(total)
    if isinstance(total, FreeTextTotal):
        return _free_text_view(total)
    if isinstance(total, CountTotal):
        return _count_view(total, units, ingredient, kitchen)
    line = _total_line(total, None if ingredient is None else ingredient.id)
    region = _region(total)
    amount = line_amount(line, units, ingredient, region, spoons=spoons)
    text, weight_text = amount.text, amount.weight_text
    assert text is not None  # a total always has an amount
    translated = total.kitchen if units in BAKER_UNITS else None
    return ShoppingTotalView(
        text=text,
        weight_text=weight_text,
        item_size=line.item_size,
        note=amount.note,
        region_tag=None if ingredient is None else region_tag(line, ingredient, region, kitchen),
        translation=None
        if translated is None or ingredient is None
        else TranslationView(
            count=translated.count,
            count_text=count_text(translated.count),
            item_size=translated.size.value,
            # Named for its own count, as a line's translation is (#124): '1½ eggs', '½ egg'.
            display_name=counted_name(ingredient.name, ingredient.plural_name, translated.count),
            # The summed grams: beside the count of a total shown count first, else the amount itself.
            weight_text=weight_text or text,
        ),
        assumed=None
        if total.assumed is None
        else AssumedView(
            count=total.assumed.count,
            text=count_text(total.assumed.count),
            region=total.assumed.region,  # type: ignore[arg-type]  # a kitchen region is a known region
        ),
        has_range=total.has_range,
        not_scaled=False,
    )


def _count_view(
    total: CountTotal, units: DisplayPreference, ingredient: Ingredient | None, kitchen: Region | None
) -> ShoppingTotalView:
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
    return ShoppingTotalView(
        text=shown.text,
        weight_text=None,
        item_size=line.item_size,
        note=shown.note,
        region_tag=None if ingredient is None else region_tag(line, ingredient, total.region, kitchen),
        translation=None,  # the kitchen's eggs are worked out from grams, which this count has not got
        assumed=None,
        has_range=total.has_range,
        not_scaled=False,
    )


def _free_text_view(total: FreeTextTotal) -> ShoppingTotalView:
    """A free-text unit summed as a count, as the recipe view shows a scaled one: '6 cans', '4½ jars'."""
    return ShoppingTotalView(
        text=display_free_text(total.amount, total.unit).text,
        weight_text=None,
        item_size=None if total.item_size is None else total.item_size.value,
        note=None,
        region_tag=None,
        translation=None,
        assumed=None,
        has_range=total.has_range,
        not_scaled=False,
    )


def _word_view(total: WordTotal) -> ShoppingTotalView:
    """Amount words added up: '2 pinches', '1 dash'."""
    word = total.word if total.count == 1 else _plural(total.word)
    return ShoppingTotalView(
        text=f'{total.count} {word}',
        weight_text=None,
        item_size=None,
        note=None,
        region_tag=None,
        translation=None,
        assumed=None,
        has_range=False,
        not_scaled=True,
    )


def _plural(word: str) -> str:
    """The plural of an amount word: pinches, dashes, splashes; handfuls, knobs, drizzles."""
    return f'{word}es' if word.endswith(('ch', 'sh', 's', 'x')) else f'{word}s'


def _part_view(part: ShoppingPart, units: DisplayPreference, ingredient: Ingredient | None) -> ShoppingPartView:
    assert part.excluded is not None
    amount = line_amount(part.line, units, ingredient, part.region)
    return ShoppingPartView(
        text=amount.text,
        weight_text=amount.weight_text,
        quantity_text=part.line.quantity_text,
        item_size=part.line.item_size,
        note=amount.note,
        excluded=part.excluded,
        recipe_title=part.recipe_title,
    )
