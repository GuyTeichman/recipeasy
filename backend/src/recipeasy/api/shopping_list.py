"""GET .../shopping-list: every ingredient a recipe or variant needs, summed through its sub-recipes (#66).

The list is worked out in the domain, from the same resolved, scaled tree as the recipe view: `shopping` adds it up
and `shopping_display` says how each total reads. This only asks for the page (`services.shopping_list`) and
describes it.

POST /api/shopping-list makes one list for several recipes and variants, each scaled on its own, summed
by the same rules, each total with every recipe's share. It is a
read sent as a POST: each chosen recipe is a small record with optional fields (variant, factor or target
yield), which repeated query parameters could only carry as parallel lists that fall out of step when one
is left out. Nothing is stored; the web app keeps the selection in its own URL.
"""

from typing import Annotated, Literal, TypedDict

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from recipeasy.api.auth import Reader
from recipeasy.api.deps import Connection
from recipeasy.api.errors import CONFLICT, NOT_FOUND
from recipeasy.api.recipe_fields import Id, region_key
from recipeasy.api.recipe_view import (
    TARGETS_MEASURED_WEIGHT,
    Factor,
    TranslationView,
    YieldAmount,
    scale_errors_answered,
)
from recipeasy.domain.catalogue import IngredientCategory, RegionKey
from recipeasy.domain.display import DisplayNote, DisplayPreference
from recipeasy.domain.limits import MAX_SCALE_FACTOR, MIN_SCALE_FACTOR
from recipeasy.domain.recipe import ExtraYield
from recipeasy.domain.recipe_display import yield_text_of
from recipeasy.domain.scaling import targets_measured_weight
from recipeasy.domain.shopping import Excluded, FlaggedSubRecipe, SubRecipeProblem
from recipeasy.domain.shopping_display import (
    Need,
    ShownAmounts,
    ShownItem,
    ShownPart,
    ShownShare,
    ShownTotal,
    StaleVariant,
)
from recipeasy.domain.variant import Variant, VariantStatus
from recipeasy.services import shopping_list as service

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
    buy_text: str | None = Field(
        description="The whole items to buy where the count shown (`translation`'s if set, else `text`) is a fraction: "
        "'2' for '1½', '2 cloves' for '1½ cloves'. The recipes still need the fraction: say so beside it. Null for a "
        'whole count, a weight, a volume and a free-text unit, and in a share'
    )
    needs_over: bool = Field(
        description="The count shown is a little under the need, as rounding left it ('2' for 2.1): say so beside it. "
        'Never with `buy_text`, for a weight or a volume, or in a share; a `translation` is approximate anyway'
    )

    @classmethod
    def from_domain(cls, total: ShownTotal) -> 'ShoppingTotalView':
        """Describe a total as shown."""
        assumed = total.assumed
        return cls(
            text=total.text,
            weight_text=total.weight_text,
            item_size=None if total.item_size is None else total.item_size.value,
            note=total.note,
            region_tag=region_key(total.region_tag),
            translation=TranslationView.from_domain(total.translation),
            assumed=None
            if assumed is None
            else AssumedView(count=assumed.count, text=assumed.text, region=region_key(assumed.region)),
            has_range=total.has_range,
            not_scaled=total.not_scaled,
            buy_text=total.buy_text,
            needs_over=total.needs_over,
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
    recipe_title: str = Field(
        description="The recipe the line is in, a sub-recipe's with its variant: 'Ganache (Vegan ganache)'"
    )

    @classmethod
    def from_domain(cls, shown: ShownPart) -> 'ShoppingPartView':
        """Describe a line listed beside the totals."""
        return cls(**_part_fields(shown))


class ShoppingAmountsView(BaseModel):
    """What an ingredient comes to: totals (grams first, then millilitres when no density joins them) and the rest."""

    totals: list[ShoppingTotalView]
    others: list[ShoppingPartView] = Field(description='Lines that could not be summed, listed beside the totals')

    @classmethod
    def from_domain(cls, shown: ShownAmounts) -> 'ShoppingAmountsView':
        """Describe what an ingredient comes to."""
        return cls(
            totals=[ShoppingTotalView.from_domain(total) for total in shown.totals],
            others=[ShoppingPartView.from_domain(part) for part in shown.others],
        )


class ShoppingCategoryView(BaseModel):
    """The top-level ingredient category an item is grouped under."""

    id: Id
    name: str

    @classmethod
    def from_domain(cls, category: IngredientCategory | None) -> 'ShoppingCategoryView | None':
        """Describe a category; None stays None."""
        return None if category is None else cls(id=category.id, name=category.name)


CATEGORY = 'The top-level category of its ingredient, which the list is grouped by; null when it has none'
ITEMS = 'Grouped by `category`: the groups by name, the uncategorised last; alphabetical by name inside each group'


class NeedView(BaseModel):
    """One thing an item needs, unrounded and the same in any units: for telling whether an amount has grown."""

    what: str = Field(description="What `amount` counts ('g', 'count piece each', 'optional g'): to compare, not show")
    amount: float

    @classmethod
    def from_domain(cls, need: Need) -> 'NeedView':
        """Describe a need."""
        return cls(what=need.what, amount=need.amount)


STAPLE = 'What most kitchens have (water and salt, by their catalogue ids, whatever they are called now)'
NEEDS = 'Everything it needs, each `what` once: totals and optional totals, and a count of each unsummed line'


class ShoppingItemView(BaseModel):
    """One ingredient on the list."""

    ingredient_id: Id
    name: str
    category: ShoppingCategoryView | None = Field(description=CATEGORY)
    required: ShoppingAmountsView
    optional: ShoppingAmountsView = Field(
        description='Optional lines, and every line under an optional sub-recipe: summed apart, never in `required`'
    )
    staple: bool = Field(description=STAPLE)
    needs: list[NeedView] = Field(description=NEEDS)

    @classmethod
    def from_domain(cls, item: ShownItem) -> 'ShoppingItemView':
        """Describe an item of one recipe's list."""
        return cls(
            ingredient_id=item.ingredient_id,
            name=item.name,
            category=ShoppingCategoryView.from_domain(item.category),
            required=ShoppingAmountsView.from_domain(item.required),
            optional=ShoppingAmountsView.from_domain(item.optional),
            staple=item.staple,
            needs=[NeedView.from_domain(need) for need in item.needs],
        )


class FlaggedSubRecipeView(BaseModel):
    """A sub-recipe the list cannot fully account for."""

    line_id: Id = Field(description='The line asking for it')
    title: str = Field(description="Its title, and in brackets the variant the line uses: 'Ganache (Vegan ganache)'")
    problem: SubRecipeProblem = Field(
        description="'amount_unknown': its share cannot be worked out or its line asks for none, so its lines are "
        "listed as written and not summed; 'no_lines': it has no ingredient lines, so what it needs is unknown"
    )

    @classmethod
    def from_domain(cls, found: FlaggedSubRecipe) -> 'FlaggedSubRecipeView':
        """Describe a flagged sub-recipe of one recipe's list."""
        return cls(line_id=found.line_id, title=found.title, problem=found.problem)


class NeedsReviewView(BaseModel):
    """A variant in the tree with operations that no longer apply: the list follows its base for those."""

    variant_id: Id
    variant_name: str
    recipe_id: Id = Field(description='The recipe it is a variant of')
    recipe_title: str

    @classmethod
    def from_domain(cls, found: StaleVariant) -> 'NeedsReviewView':
        """Describe a variant with stale operations."""
        return cls(
            variant_id=found.variant_id,
            variant_name=found.variant_name,
            recipe_id=found.recipe_id,
            recipe_title=found.recipe_title,
        )


class ShoppingVariantRef(BaseModel):
    """Which variant the list is for."""

    id: Id
    name: str
    status: VariantStatus

    @classmethod
    def from_domain(cls, variant: Variant | None) -> 'ShoppingVariantRef | None':
        """Name a variant; None stays None."""
        return None if variant is None else cls(id=variant.id, name=variant.name, status=variant.status)


MEASURED_WEIGHT = (
    'What the whole recipe weighs, scaled; null if not weighed. With it, a target weight (`yield_amount` in a '
    'weight `yield_unit`) scales through it when the yield is not a weight'
)


class TargetYieldView(BaseModel):
    """One of a recipe's extra yields, as something to scale its list to."""

    quantity: float = Field(description='Scaled')
    unit: str

    @classmethod
    def from_domain(cls, extra: ExtraYield) -> 'TargetYieldView':
        """Describe an extra yield, already scaled."""
        return cls(quantity=extra.quantity, unit=extra.unit)


EXTRA_YIELDS = 'The same batch in other terms, scaled, in order: a target yield may be in any of their units too'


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
    extra_yields: list[TargetYieldView] = Field(description=EXTRA_YIELDS)
    measured_weight_g: float | None = Field(description=MEASURED_WEIGHT)
    targets_measured_weight: bool = Field(description=TARGETS_MEASURED_WEIGHT)
    items: list[ShoppingItemView] = Field(description=ITEMS)
    flagged: list[FlaggedSubRecipeView]
    needs_review: list[NeedsReviewView] = Field(
        description='Every variant in the tree, the one listed included, with stale operations, worked out live: '
        'those operations are skipped, so the list may not be what the cook meant'
    )

    @classmethod
    def from_domain(cls, page: service.ShoppingListPage) -> 'ShoppingListView':
        """Describe the list of the one recipe chosen."""
        (source,) = page.sources
        scaled = source.tree.recipe
        return cls(
            id=source.recipe.id,
            title=source.recipe.title,
            variant=ShoppingVariantRef.from_domain(source.variant),
            factor=source.factor,
            units=page.units,
            yield_quantity=scaled.yield_quantity,
            yield_unit=scaled.yield_unit,
            yield_text=yield_text_of(scaled),
            extra_yields=[TargetYieldView.from_domain(extra) for extra in scaled.extra_yields],
            measured_weight_g=scaled.measured_weight_g,
            targets_measured_weight=targets_measured_weight(scaled),
            items=[ShoppingItemView.from_domain(item) for item in page.items],
            flagged=[FlaggedSubRecipeView.from_domain(found) for found in page.flagged],
            needs_review=[NeedsReviewView.from_domain(found) for found in page.needs_review],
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
    chosen = service.Chosen(recipe_id, None, factor, yield_amount, yield_unit)
    with scale_errors_answered('query'):
        page = service.shopping_list_page(conn, [chosen], units)
    return ShoppingListView.from_domain(page)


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
    chosen = service.Chosen(recipe_id, variant_id, factor, yield_amount, yield_unit)
    with scale_errors_answered('query'):
        page = service.shopping_list_page(conn, [chosen], units)
    return ShoppingListView.from_domain(page)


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
    extra_yields: list[TargetYieldView] = Field(description=EXTRA_YIELDS)
    measured_weight_g: float | None = Field(description=MEASURED_WEIGHT)
    targets_measured_weight: bool = Field(description=TARGETS_MEASURED_WEIGHT)

    @classmethod
    def from_domain(cls, source: service.Listed) -> 'ShoppingSourceView':
        """Describe a chosen recipe as listed."""
        scaled = source.tree.recipe
        return cls(
            recipe_id=source.recipe.id,
            title=source.recipe.title,
            variant=ShoppingVariantRef.from_domain(source.variant),
            factor=source.factor,
            yield_quantity=scaled.yield_quantity,
            yield_unit=scaled.yield_unit,
            yield_text=yield_text_of(scaled),
            extra_yields=[TargetYieldView.from_domain(extra) for extra in scaled.extra_yields],
            measured_weight_g=scaled.measured_weight_g,
            targets_measured_weight=targets_measured_weight(scaled),
        )


class SourcedPartView(ShoppingPartView):
    """A line that could not be added to a total, and the chosen recipe it is under."""

    source: int = Field(description='Its chosen recipe: an index into `sources`')

    @classmethod
    def from_domain(cls, shown: ShownPart) -> 'SourcedPartView':
        """Describe a line listed beside the totals, and where it is from."""
        return cls(**_part_fields(shown), source=shown.part.source)


class SourcedAmountsView(BaseModel):
    """What an ingredient comes to across every chosen recipe: its totals, and the lines that could not be summed."""

    totals: list[ShoppingTotalView]
    others: list[SourcedPartView] = Field(description='Lines that could not be summed, listed beside the totals')

    @classmethod
    def from_domain(cls, shown: ShownAmounts) -> 'SourcedAmountsView':
        """Describe what an ingredient comes to."""
        return cls(
            totals=[ShoppingTotalView.from_domain(total) for total in shown.totals],
            others=[SourcedPartView.from_domain(part) for part in shown.others],
        )


class ShareView(BaseModel):
    """One chosen recipe's share of an ingredient: its totals and needs alone, summed by the same rules."""

    source: int = Field(description='The chosen recipe: an index into `sources`')
    required: list[ShoppingTotalView]
    optional: list[ShoppingTotalView]
    needs: list[NeedView] = Field(
        description="Everything this recipe needs of it, as the item's `needs`, which the shares' add up to"
    )

    @classmethod
    def from_domain(cls, share: ShownShare) -> 'ShareView':
        """Describe one chosen recipe's share."""
        return cls(
            source=share.source,
            required=[ShoppingTotalView.from_domain(total) for total in share.required],
            optional=[ShoppingTotalView.from_domain(total) for total in share.optional],
            needs=[NeedView.from_domain(need) for need in share.needs],
        )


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
    staple: bool = Field(description=STAPLE)
    needs: list[NeedView] = Field(description=NEEDS)

    @classmethod
    def from_domain(cls, item: ShownItem) -> 'CombinedShoppingItemView':
        """Describe an item of a list across several recipes."""
        return cls(
            ingredient_id=item.ingredient_id,
            name=item.name,
            category=ShoppingCategoryView.from_domain(item.category),
            required=SourcedAmountsView.from_domain(item.required),
            optional=SourcedAmountsView.from_domain(item.optional),
            by_source=[ShareView.from_domain(share) for share in item.by_source],
            staple=item.staple,
            needs=[NeedView.from_domain(need) for need in item.needs],
        )


class SourcedFlagView(FlaggedSubRecipeView):
    """A sub-recipe the list cannot fully account for, and the chosen recipe it is under."""

    source: int = Field(description='Its chosen recipe: an index into `sources`')

    @classmethod
    def from_domain(cls, found: FlaggedSubRecipe) -> 'SourcedFlagView':
        """Describe a flagged sub-recipe, and where it is from."""
        return cls(line_id=found.line_id, title=found.title, problem=found.problem, source=found.source)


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

    @classmethod
    def from_domain(cls, page: service.ShoppingListPage) -> 'CombinedShoppingListView':
        """Describe one list for every recipe chosen."""
        return cls(
            units=page.units,
            sources=[ShoppingSourceView.from_domain(source) for source in page.sources],
            items=[CombinedShoppingItemView.from_domain(item) for item in page.items],
            flagged=[SourcedFlagView.from_domain(found) for found in page.flagged],
            needs_review=[NeedsReviewView.from_domain(found) for found in page.needs_review],
        )


@combined_router.post('', dependencies=[Reader], responses=NOT_FOUND | CONFLICT)
def get_combined_shopping_list(conn: Connection, body: CombinedShoppingListIn) -> CombinedShoppingListView:
    """One shopping list for several recipes and variants, each scaled by its own factor or target yield.

    A read, sent as a body because each recipe has several optional fields. Each ingredient is summed across them
    all by the one-recipe list's rules, with each recipe's share. The same recipe may be chosen more than once. 404
    if a recipe, or a variant of that recipe, is not found; 422 at the entry for a bad scale; 409 as for one recipe.
    """
    chosen = [
        service.Chosen(wanted.recipe_id, wanted.variant_id, wanted.factor, wanted.yield_amount, wanted.yield_unit)
        for wanted in body.recipes
    ]
    with scale_errors_answered('body'):
        page = service.shopping_list_page(conn, chosen, body.units, at=('recipes',))
    return CombinedShoppingListView.from_domain(page)


class _PartFields(TypedDict):
    """The fields `_part_fields` gives, typed so each is checked against the view's."""

    text: str | None
    weight_text: str | None
    quantity_text: str | None
    item_size: ItemSizeKey | None
    note: DisplayNote | None
    excluded: Excluded
    recipe_title: str


def _part_fields(shown: ShownPart) -> _PartFields:
    """The fields of a `ShoppingPartView`, which a list across several recipes adds to."""
    line = shown.part.line
    return {
        'text': shown.text,
        'weight_text': shown.weight_text,
        'quantity_text': line.quantity_text,
        'item_size': None if line.item_size is None else line.item_size.value,
        'note': shown.note,
        'excluded': shown.excluded,
        'recipe_title': shown.part.place,
    }
