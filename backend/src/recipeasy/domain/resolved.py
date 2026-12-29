"""The resolved-recipe row (#33): what search stores for one base recipe or one named variant.

Built from a ``ResolvedTree`` (``resolution.resolve``). A row holds the top recipe's own times and
complexity after its patch, never summed from sub-recipes: the cook enters an assembly's own total.
Manual tags are the top recipe's final set (a variant inherits its base's, then applies its
``add_tag``/``remove_tag``); a sub-recipe passes none up, since a layer cake using a buttercream
tagged "frosting" is not a frosting. Ingredients are flattened through every sub-recipe, so a
filter or search on the parent sees what its sub-recipes contain.

Derived diet and allergen tags (#35) are computed over the same flattened ingredients, with each
ingredient's flags, unless the tree's derived tags are hidden (a stale operation anywhere in it): then
the row has none, never the base's.

Each row also records whether its contents are complete (#132): every recipe in the tree has a line
and every sub-recipe line resolved. Only then may an exclusion ("without hazelnuts") claim something is
absent; lines beside an empty sub-recipe are not the whole recipe.

Each row also holds its search text (#36, ``domain.search``): its own title, aliases (#268), variant name, tags,
notes and steps, and the whole tree's ingredients (sub-recipe titles, aliases and the names of the
variants used, ingredient names and aliases).

A tree that cannot be resolved still gets a row (``problem_row``), holding only its names, so it
stays findable by title and is never guessed at; derived tags are hidden for it, and it indexes only
its names.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from recipeasy.domain.catalogue import Ingredient
from recipeasy.domain.derived_tags import DerivedTags, FlaggedIngredient, derive
from recipeasy.domain.resolution import ResolvedTree
from recipeasy.domain.search import SearchText, joined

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
    contents_complete: bool = False  # every recipe in the tree written down (#132); never on a problem row
    problem: Problem | None = None
    tag_ids: frozenset[str] = frozenset()
    ingredients: tuple[ResolvedIngredient, ...] = ()
    derived: DerivedTags | None = None  # None exactly when derived tags are hidden
    search: SearchText  # what the full-text index holds for it (#36)


def resolved_row(
    tree: ResolvedTree,
    *,
    variant_name: str | None,
    ingredient: Callable[[str], Ingredient | None],
    kitniyot: bool,
) -> ResolvedRow:
    """The row for a resolved base (`variant_name` None) or named variant, its derived tags read from `ingredient`."""
    recipe = tree.recipe
    ingredients = flattened_ingredients(tree)
    complete = _contents_known(tree)
    derived = None
    if not tree.derived_tags_hidden:
        flagged = [_flagged(ingredient, found) for found in ingredients]
        derived = derive(flagged, kitniyot=kitniyot, complete=complete)
    return ResolvedRow(
        recipe_id=recipe.id,
        variant_id=tree.variant_id,
        title=recipe.title,
        variant_name=variant_name,
        work_time_s=recipe.work_time_s,
        total_time_s=recipe.total_time_s,
        complexity=recipe.complexity,
        derived_tags_hidden=tree.derived_tags_hidden,
        contents_complete=complete,
        tag_ids=frozenset(tag.id for tag in recipe.tags),
        ingredients=ingredients,
        derived=derived,
        search=_search_text(tree, variant_name, ingredients, ingredient),
    )


def _search_text(
    tree: ResolvedTree,
    variant_name: str | None,
    ingredients: tuple['ResolvedIngredient', ...],
    ingredient: Callable[[str], Ingredient | None],
) -> SearchText:
    """The row's indexed text (``domain.search``): its own title, tags, notes and steps; the whole tree's ingredients.

    The title column holds the base's aliases (#268) too, weighted as its title is; a variant's row has them, as it
    has the base's title. Ingredients are every sub-recipe's title, aliases and, where a line uses one of its variants,
    that variant's name (#447), at any depth, then each flattened ingredient's catalogue name and aliases; an
    ingredient not in the catalogue has no name to find it by. A sub-recipe's own steps, notes and tags stay with its
    own row.
    """
    recipe = tree.recipe
    words: dict[str, None] = {}  # each once, in tree order

    def walk(node: ResolvedTree) -> None:
        for sub in node.sub_recipes:
            words.setdefault(sub.recipe.title)
            for alias in sub.recipe.aliases:  # a sub-recipe's other names find the recipe using it, as its title does
                words.setdefault(alias)
            if sub.variant_name is not None:
                words.setdefault(sub.variant_name)
            walk(sub)

    walk(tree)
    for found in ingredients:
        known = ingredient(found.ingredient_id)
        if known is not None:
            for name in (known.name, *known.aliases):
                words.setdefault(name)
    return SearchText(
        title=joined([recipe.title, *recipe.aliases, variant_name]),
        tags=joined(tag.name for tag in recipe.tags),
        ingredients=joined(words),
        notes=joined([recipe.description, recipe.notes]),
        steps=joined(step.text for step in sorted(recipe.steps, key=lambda s: s.position)),
    )


def _flagged(ingredient: Callable[[str], Ingredient | None], used: 'ResolvedIngredient') -> FlaggedIngredient:
    """A flattened ingredient as `derive` reads it: its flags, those that depend on the product (#234), its name."""
    found = ingredient(used.ingredient_id)
    if found is None:  # an ingredient not found: every flag unknown
        return FlaggedIngredient({}, used.optional, ingredient_id=used.ingredient_id)
    return FlaggedIngredient(
        dict(found.flags), used.optional, ingredient_id=found.id, name=found.name, depends=found.depends
    )


def _contents_known(tree: ResolvedTree) -> bool:
    """False if some recipe in the tree has no lines, or a sub-recipe line has no resolved node.

    A sub-recipe with no lines is a recipe not yet written down, not one with nothing in it: what it
    contains is unknown, so no derived tag of a recipe using it may read yes, and no exclusion may pass it.
    An optional empty sub-recipe counts too: "without hazelnuts" is at least as strict as tree-nut free.
    """
    nodes = [tree]
    while nodes:
        node = nodes.pop()
        if not node.recipe.lines:
            return False
        # Defensive: `resolve` resolves every sub-recipe line or raises, but a line it skipped must not count as empty.
        resolved_lines = {sub.line_id for sub in node.sub_recipes}
        if any(line.sub_recipe_id is not None and line.id not in resolved_lines for line in node.recipe.lines):
            return False
        nodes.extend(node.sub_recipes)
    return True


def problem_row(
    recipe_id: str,
    variant_id: str | None,
    *,
    title: str,
    variant_name: str | None,
    problem: Problem,
    aliases: tuple[str, ...] = (),
) -> ResolvedRow:
    """The row for a tree that cannot be resolved: names only (aliases among them), derived tags hidden."""
    return ResolvedRow(
        recipe_id=recipe_id,
        variant_id=variant_id,
        title=title,
        variant_name=variant_name,
        derived_tags_hidden=True,
        problem=problem,
        search=SearchText(title=joined([title, *aliases, variant_name]), tags='', ingredients='', notes='', steps=''),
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
