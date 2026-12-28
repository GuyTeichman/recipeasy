"""Resolution: a base recipe or one named variant as its resolved tree (design doc, "Variants and composition").

The design's resolution steps, and where each happens:

1. Load the base recipe's lines and steps: the caller passes the top recipe; sub-recipes come from
   the ``Library``.
2. Apply the variant's patch operations in order (``patch.apply``). Lines a patch adds or replaces
   carry no derived values, so they get theirs worked out as saving a recipe works them out
   (``recipe.derive_line``): ingredient name, sub-recipe yield, a multiple stored as 'x', normalised
   quantity. Each gets them the moment its operation applies, so a later rescale of it is checked
   for overflow as on a stored line. Lines the patch leaves alone stay exactly as stored.
3. Resolve each sub-recipe line the same way, with the variant the line names (stored on the line,
   or chosen by the parent's ``switch_sub_variant``), recursively.
4. Derived tags, times and search text are computed from the resolved tree by their own code (#33
   and the derived-tags work); the tree carries everything they read.
5. Saving the result as a resolved-recipe row: `domain.resolved` and `repositories.resolved` (#33).

An operation that cannot apply is stale: ``patch.apply`` reports a target line, step, tag or variant
that is gone, and resolution adds one more case, a line body naming an ingredient or sub-recipe that
no longer exists. Either way it is skipped and reported, and the rest of the patch applies. Stale
operations are collected per variant (``ResolvedTree.stale_by_variant``) for the caller to record;
nothing here stores a status.

Resolution walks the tree with the same guard as scaling (``scaling.TreeWalk``): a recipe that
contains itself, including through a variant's added line, raises SubRecipeCycleError, and a tree
deeper or larger than the scaling limits raises ScalingError. A resolved tree scales with
``scaling.scale_resolved``.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from recipeasy.domain.catalogue import Ingredient, Region, Tag
from recipeasy.domain.errors import ConflictError, NotFoundError
from recipeasy.domain.patch import AddLine, Operation, ReplaceLine, StaleOperation, StaleReason, apply, own_yields
from recipeasy.domain.recipe import ExtraYield, IngredientLine, Recipe, derive_line, share_unit
from recipeasy.domain.scaling import TreeWalk
from recipeasy.domain.variant import Variant

__all__ = ['Library', 'ResolvedTree', 'lines_after', 'resolve', 'stale_operations']


@dataclass(frozen=True)
class Library:
    """What resolution looks up, by id. Missing lookups return None (or, for a variant, raise)."""

    recipe: Callable[[str], Recipe | None]  # a recipe as stored, with its lines' derived values
    variant: Callable[[str], Variant]  # called only for ids in `variant_bases`
    ingredient: Callable[[str], Ingredient | None]
    tags: Mapping[str, Tag]  # every stored tag, for `add_tag`
    variant_bases: Mapping[str, str]  # every stored variant id -> its base recipe's id


@dataclass(frozen=True)
class ResolvedTree:
    """One recipe resolved, with a node per sub-recipe line in line order (a sub-recipe used twice appears twice).

    ``recipe`` keeps the base's id; ``variant_id`` says which of its variants it is (None for the base
    itself), and ``stale`` lists that variant's operations that could not be applied.
    """

    line_id: str | None  # the parent's line asking for this recipe; None at the top
    recipe: Recipe
    variant_id: str | None
    stale: tuple[StaleOperation, ...]
    sub_recipes: tuple['ResolvedTree', ...]
    variant_name: str | None = None  # `variant_id`'s name

    def stale_by_variant(self) -> dict[str, tuple[StaleOperation, ...]]:
        """Every variant resolved anywhere in the tree, once, with its stale operations (empty when there are none)."""
        found: dict[str, tuple[StaleOperation, ...]] = {}
        nodes: list[ResolvedTree] = [self]
        while nodes:
            node = nodes.pop(0)
            if node.variant_id is not None:
                found.setdefault(node.variant_id, node.stale)
            nodes.extend(node.sub_recipes)
        return found

    @property
    def derived_tags_hidden(self) -> bool:
        """Whether derived diet/allergen tags must be hidden for this resolved recipe.

        True when any patch resolved anywhere in the tree, the top variant's or a sub-recipe
        variant's, has a stale operation (each such variant needs review). Derived tags read the whole
        tree, and a tree resolved without its broken operations is not the recipe the cook meant, so
        tags derived from it could claim what the data does not support (AGENTS.md rule 7). Whatever
        shows or indexes derived tags (#33's resolved-recipe rows, search, the recipe view) checks
        this and shows none, not the base's, until every patch in the tree is fixed.
        """
        return any(self.stale_by_variant().values())


def resolve(recipe: Recipe, variant: Variant | None, library: Library) -> ResolvedTree:
    """Resolve `recipe`, or its `variant`, with every sub-recipe line resolved by the variant it names.

    ValueError if `variant` is not a variant of `recipe`; SubRecipeCycleError for a recipe that contains
    itself; ScalingError for a tree beyond the scaling limits. The inputs are not modified.
    """
    if variant is not None and variant.base_recipe_id != recipe.id:
        raise ValueError(f'{variant.name!r} is not a variant of {recipe.title!r}')
    return _resolve(recipe, variant, None, library, TreeWalk(), ())


def stale_operations(recipe: Recipe, variant: Variant, library: Library) -> tuple[StaleOperation, ...]:
    """The operations of `variant`'s own patch that cannot apply to `recipe`, its base, by their place in the patch.

    The same check resolution makes (``patch.apply`` plus missing line-body references), without
    walking sub-recipes: a sub-recipe variant's stale operations are that variant's, not this one's.
    ValueError if `variant` is not a variant of `recipe`.
    """
    if variant.base_recipe_id != recipe.id:
        raise ValueError(f'{variant.name!r} is not a variant of {recipe.title!r}')
    return _patched(recipe, variant, library)[1]


def lines_after(recipe: Recipe, operations: Sequence[Operation], library: Library) -> dict[str, IngredientLine]:
    """`recipe`'s lines, by id, once `operations` are applied to it (stale ones skipped), derived values worked out.

    What a step operation after them sees: the lines a step's portion text is read against.
    """
    patch = Variant(id='', base_recipe_id=recipe.id, name='', operations=tuple(operations))
    return {line.id: line for line in _patched(recipe, patch, library)[0].lines}


def _resolve(
    recipe: Recipe,
    variant: Variant | None,
    line_id: str | None,
    library: Library,
    walk: TreeWalk,
    path: tuple[str, ...],
) -> ResolvedTree:
    path = walk.enter(recipe, path)
    stale: tuple[StaleOperation, ...] = ()
    if variant is not None:
        recipe, stale = _patched(recipe, variant, library)
    subs: list[ResolvedTree] = []
    for line in recipe.lines:
        if line.sub_recipe_id is None:
            continue
        sub = _recipe(library, line.sub_recipe_id)
        sub_variant = library.variant(line.sub_recipe_variant_id) if line.sub_recipe_variant_id is not None else None
        subs.append(_resolve(sub, sub_variant, line.id, library, walk, path))
    variant_id, variant_name = (None, None) if variant is None else (variant.id, variant.name)
    return ResolvedTree(line_id, recipe, variant_id, stale, tuple(subs), variant_name)


def _recipe(library: Library, recipe_id: str) -> Recipe:
    found = library.recipe(recipe_id)
    if found is None:  # a stored line's sub-recipe always exists; a patch's missing one was already made stale
        raise NotFoundError(f'no recipe with id {recipe_id}')
    return found


def _patched(recipe: Recipe, variant: Variant, library: Library) -> tuple[Recipe, tuple[StaleOperation, ...]]:
    """The recipe with the variant's patch applied and patched lines' derived values worked out, and the stale ops."""
    kept: list[tuple[int, Operation]] = []
    stale: list[StaleOperation] = []
    for index, operation in enumerate(variant.operations):
        if (missing := _missing_reference(operation, library)) is not None:
            stale.append(StaleOperation(index, operation, missing, StaleReason.MISSING))
        else:
            kept.append((index, operation))
    result = apply(
        recipe,
        [op for _, op in kept],
        tags=library.tags,
        variant_bases=library.variant_bases,
        # A patch cannot change the region: an added line is weighed in its base's region.
        derive=lambda line: _derived(line, library, recipe.region),
        switched=lambda line: _with_sub_yields(line, library),
    )
    # apply numbers its stale operations within the list it was given; report them by their place in the patch.
    stale.extend(replace(found, index=kept[found.index][0]) for found in result.stale)
    return result.recipe, tuple(sorted(stale, key=lambda found: found.index))


def _derived(line: IngredientLine, library: Library, region: Region | None) -> IngredientLine:
    ingredient = library.ingredient(line.ingredient_id) if line.ingredient_id is not None else None
    if line.sub_recipe_id is None:
        return derive_line(line, ingredient=ingredient, sub_recipe_yield=(None, None), region=region)
    # A replaced line keeps the variant its sub-recipe line chose: its yields are that variant's.
    line = _with_sub_yields(line, library)
    return derive_line(
        line,
        ingredient=ingredient,
        sub_recipe_yield=(line.sub_recipe_yield_quantity, line.sub_recipe_yield_unit),
        sub_recipe_measured_weight_g=line.sub_recipe_measured_weight_g,
        sub_recipe_extra_yields=line.sub_recipe_extra_yields,
        region=region,
    )


def _with_sub_yields(line: IngredientLine, library: Library) -> IngredientLine:
    """The sub-recipe line with its sub-recipe's yields as the variant it chooses resolves them (its own main and extra
    yields and measured weight, patch v2, #287), and a multiple's typed word read against that variant's own yield unit
    ("1 batch" of a variant making 2 batches is half of it). A variant setting no yield unit leaves the unit alone."""
    sub = _recipe(library, line.sub_recipe_id) if line.sub_recipe_id is not None else None
    if sub is None:
        return line
    own: dict[str, Any] = {}
    if line.sub_recipe_variant_id is not None and line.sub_recipe_variant_id in library.variant_bases:
        try:
            own = own_yields(library.variant(line.sub_recipe_variant_id).operations)
        except ConflictError:  # an unreadable variant: resolving it says so; its base's yields meanwhile
            own = {}
    extras: tuple[ExtraYield, ...] = own['extra_yields'] if 'extra_yields' in own else sub.extra_yields
    line = replace(
        line,
        sub_recipe_yield_quantity=own.get('yield_quantity', sub.yield_quantity),
        sub_recipe_yield_unit=own.get('yield_unit', sub.yield_unit),
        sub_recipe_measured_weight_g=own.get('measured_weight_g', sub.measured_weight_g),
        sub_recipe_extra_yields=tuple((extra.quantity, extra.unit) for extra in extras),
    )
    if 'yield_unit' in own:
        line = replace(line, unit=share_unit(line.unit, line.quantity_text, line.sub_recipe_yield_unit))
    return line


def _missing_reference(operation: Operation, library: Library) -> str | None:
    """The ingredient or sub-recipe a line body names that no longer exists (a patch's JSON has no foreign keys)."""
    if not isinstance(operation, ReplaceLine | AddLine):
        return None
    body = operation.line
    if body.ingredient_id is not None and library.ingredient(body.ingredient_id) is None:
        return body.ingredient_id
    if body.sub_recipe_id is not None and library.recipe(body.sub_recipe_id) is None:
        return body.sub_recipe_id
    return None
