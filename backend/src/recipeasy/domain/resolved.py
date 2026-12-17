"""The resolved-recipe row (#33): what search stores for one base recipe or one named variant.

Built from a ``ResolvedTree`` (``resolution.resolve``). A row holds the top recipe's own times and
complexity after its patch, never summed from sub-recipes: the cook enters an assembly's own total.
Manual tags are the top recipe's final set (a variant inherits its base's, then applies its
``add_tag``/``remove_tag``); a sub-recipe passes none up, since a layer cake using a buttercream
tagged "frosting" is not a frosting. Ingredients are flattened through every sub-recipe, so a
filter or search on the parent sees what its sub-recipes contain.

A tree that cannot be resolved still gets a row (``problem_row``), holding only its names, so it
stays findable by title and is never guessed at; derived tags are hidden for it.
"""

from dataclasses import dataclass
from typing import Literal

from recipeasy.domain.resolution import ResolvedTree

__all__ = ['Problem', 'ResolvedIngredient', 'ResolvedRow', 'flattened_ingredients', 'problem_row', 'resolved_row']

Problem = Literal['unreadable', 'unresolvable']
"""Why a row holds only names: a variant's patch this version cannot read, or a tree resolution refuses."""


@dataclass(frozen=True)
class ResolvedIngredient:
    """An ingredient somewhere in the resolved tree; optional only when every use of it is optional."""

    ingredient_id: str
    optional: bool


@dataclass(frozen=True, kw_only=True)
class ResolvedRow:
    """One resolved recipe as search stores it."""

    recipe_id: str
    variant_id: str | None
    title: str
    variant_name: str | None
    work_time_s: int | None = None
    total_time_s: int | None = None
    complexity: int | None = None
    derived_tags_hidden: bool
    problem: Problem | None = None
    tag_ids: frozenset[str] = frozenset()
    ingredients: tuple[ResolvedIngredient, ...] = ()


def resolved_row(tree: ResolvedTree, *, variant_name: str | None) -> ResolvedRow:
    """The row for a resolved base (`variant_name` None) or named variant."""
    recipe = tree.recipe
    return ResolvedRow(
        recipe_id=recipe.id,
        variant_id=tree.variant_id,
        title=recipe.title,
        variant_name=variant_name,
        work_time_s=recipe.work_time_s,
        total_time_s=recipe.total_time_s,
        complexity=recipe.complexity,
        derived_tags_hidden=tree.derived_tags_hidden,
        tag_ids=frozenset(tag.id for tag in recipe.tags),
        ingredients=flattened_ingredients(tree),
    )


def problem_row(
    recipe_id: str, variant_id: str | None, *, title: str, variant_name: str | None, problem: Problem
) -> ResolvedRow:
    """The row for a tree that cannot be resolved: names only, derived tags hidden."""
    return ResolvedRow(
        recipe_id=recipe_id,
        variant_id=variant_id,
        title=title,
        variant_name=variant_name,
        derived_tags_hidden=True,
        problem=problem,
    )


def flattened_ingredients(tree: ResolvedTree) -> tuple[ResolvedIngredient, ...]:
    """Every ingredient in the tree, each once, in order of first use.

    A line under an optional sub-recipe line counts as optional. An ingredient used both optionally and
    not is not optional: the recipe needs it either way.
    """
    optional: dict[str, bool] = {}  # insertion order is first use

    def walk(node: ResolvedTree, under_optional: bool) -> None:
        subs = {sub.line_id: sub for sub in node.sub_recipes}
        for line in node.recipe.lines:
            is_optional = under_optional or line.optional
            if line.ingredient_id is not None:
                optional[line.ingredient_id] = optional.get(line.ingredient_id, True) and is_optional
            elif line.id in subs:
                walk(subs[line.id], is_optional)

    walk(tree, False)
    return tuple(ResolvedIngredient(ingredient_id, flag) for ingredient_id, flag in optional.items())
