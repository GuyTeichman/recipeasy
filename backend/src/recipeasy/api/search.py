"""Search (#36, #37): `GET /api/search`, ranked hits over every resolved base recipe and variant, filtered.

`GET /api/search/suggestion` (#392) puts a query that finds nothing right from the library's own words.
"""

from collections.abc import Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field

from recipeasy.api.auth import Reader
from recipeasy.api.deps import Connection
from recipeasy.api.derived_tags import DerivedTagsOut
from recipeasy.api.tags import TagOut
from recipeasy.domain.derived_tags import TAG_KEYS
from recipeasy.domain.errors import InvalidFieldError
from recipeasy.domain.limits import MAX_COMPLEXITY, MAX_DURATION_S, MIN_COMPLEXITY
from recipeasy.domain.resolved import Problem
from recipeasy.repositories import search as repo

router = APIRouter(prefix='/api', tags=['search'])

MAX_QUERY = 200
"""Longest query accepted; far more than anyone types into a search box, and it bounds the work."""

MAX_VALUES = 50
"""Most values one filter takes; more than anyone picks, and it bounds the work."""

# The keys are fixed at import, so FastAPI validates against them; a type checker cannot read a Literal built at run
# time, and sees the text they are.
if TYPE_CHECKING:
    DerivedTagKey = str
else:
    DerivedTagKey = Literal[TAG_KEYS]

# Ids are lowercase uuids, as the app mints them; anything else names nothing.
_UUID = r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
Ids = list[Annotated[str, Field(pattern=_UUID)]]


def _ids(description: str) -> object:
    return Query(max_length=MAX_VALUES, description=description)


class SearchHitOut(BaseModel):
    """A base recipe (`variant_id` null) or one of its named variants that a search found."""

    recipe_id: str
    variant_id: str | None
    title: str = Field(description="The base recipe's title; a variant's own name is `variant_name`")
    variant_name: str | None
    work_time_s: int | None
    total_time_s: int | None
    complexity: int | None
    problem: Problem | None = Field(
        description='Set when it could not be resolved (an unreadable variant, a tree too deep or too large): found '
        'by its names only'
    )
    tags: list[TagOut] = Field(description='Its manual tags after the variant adds or removes any')
    derived_tags: DerivedTagsOut | None = Field(
        description='Derived diet and allergen tags; null when hidden (a patch in its tree needs review, or a problem)'
    )
    matched_alias: str | None = Field(
        description="The base recipe's alias (#268) the search found it by: the first holding a word of the query "
        'that its title and variant name do not; null when they hold every word, or with no query'
    )

    @classmethod
    def from_domain(cls, hit: repo.SearchHit) -> 'SearchHitOut':
        """Describe one search hit."""
        return cls(
            recipe_id=hit.recipe_id,
            variant_id=hit.variant_id,
            title=hit.title,
            variant_name=hit.variant_name,
            work_time_s=hit.work_time_s,
            total_time_s=hit.total_time_s,
            complexity=hit.complexity,
            problem=hit.problem,
            tags=[TagOut.from_domain(tag) for tag in hit.tags],
            derived_tags=DerivedTagsOut.from_domain(hit.derived),
            matched_alias=hit.matched_alias,
        )


Words = Annotated[
    str,
    Query(
        max_length=MAX_QUERY,
        description='Words to find, each as the start of a word, all of them; accents, case and Hebrew vowel '
        'points are ignored. Empty, or with no letters or digits: every recipe and variant, by title',
    ),
]


def search_filters(
    tag: Annotated[Ids, _ids('Manual tag ids it must have, every one')] = [],  # noqa: B006 - FastAPI copies it
    exclude_tag: Annotated[Ids, _ids('Manual tag ids it must not have, any of them')] = [],  # noqa: B006
    derived: Annotated[
        list[DerivedTagKey],
        Query(
            max_length=MAX_VALUES,
            description='Derived tags that must each read yes; unknown never matches, nor does a recipe whose '
            'derived tags are hidden',
        ),
    ] = [],  # noqa: B006
    ingredient: Annotated[
        Ids, _ids('Ingredient ids it must use, every one, anywhere in its tree (optional lines count)')
    ] = [],  # noqa: B006
    exclude_ingredient: Annotated[
        Ids,
        _ids(
            'Ingredient ids it must not use anywhere in its tree, optional lines included. A recipe whose derived '
            'tags are hidden (a patch in its tree needs review) never passes: its contents are uncertain'
        ),
    ] = [],  # noqa: B006
    category: Annotated[
        Ids, _ids('Ingredient category ids: for each, it uses an ingredient in it or in a category under it')
    ] = [],  # noqa: B006
    exclude_category: Annotated[
        Ids, _ids('Ingredient category ids: it uses no ingredient in any of them or under them, as for exclusions')
    ] = [],  # noqa: B006
    # The limits are typed int, not int | None, so the schema offers no null: a client omits one for no limit. Their
    # None default is that omission, which the type leaves out on purpose: hence the ignores.
    max_work_time_s: Annotated[
        int, Query(ge=0, le=MAX_DURATION_S, description='Work time at most this; none recorded never passes')
    ] = None,  # pyright: ignore[reportArgumentType]
    max_total_time_s: Annotated[
        int, Query(ge=0, le=MAX_DURATION_S, description='Total time at most this; none recorded never passes')
    ] = None,  # pyright: ignore[reportArgumentType]
    max_complexity: Annotated[
        int,
        Query(ge=MIN_COMPLEXITY, le=MAX_COMPLEXITY, description='Complexity at most this; none recorded never passes'),
    ] = None,  # pyright: ignore[reportArgumentType]
) -> repo.Filters:
    """The search filters from the query parameters, shared by search and its suggestion."""
    return repo.Filters(
        tags=tuple(tag),
        exclude_tags=tuple(exclude_tag),
        derived=tuple(derived),
        ingredients=tuple(ingredient),
        exclude_ingredients=tuple(exclude_ingredient),
        categories=tuple(category),
        exclude_categories=tuple(exclude_category),
        max_work_time_s=max_work_time_s,
        max_total_time_s=max_total_time_s,
        max_complexity=max_complexity,
    )


SearchFilters = Annotated[repo.Filters, Depends(search_filters)]


@contextmanager
def _filter_errors() -> Generator[None]:
    """An id naming nothing: a 422 in the same shape as FastAPI's own errors, located in the query."""
    try:
        yield
    except InvalidFieldError as exc:
        name, *rest = exc.loc
        raise RequestValidationError(
            [
                {
                    'type': 'value_error',
                    'loc': ('query', _PARAMETERS[str(name)], *rest),
                    'msg': exc.message,
                    'input': None,
                }
            ]
        ) from exc


@router.get('/search', dependencies=[Reader])
def search_recipes(conn: Connection, filters: SearchFilters, q: Words = '') -> list[SearchHitOut]:
    """Search every base recipe and variant by title, tags, ingredients (through sub-recipes), notes and steps.

    Best matches first, weighted towards title matches, then tags, ingredients, and notes or steps. The filters
    narrow the hits, with or without words; a recipe that could not be resolved matches none of them. 422 for an
    id that names nothing.
    """
    with _filter_errors():
        hits = repo.search(conn, q, filters)
    return [SearchHitOut.from_domain(hit) for hit in hits]


class SearchSuggestionOut(BaseModel):
    """What a search that found nothing might have meant (#392)."""

    query: str | None = Field(
        description="The words put right from the library's own names (titles, aliases, variant names, tags, "
        'ingredients), normalised, which find something with the same filters; null when no word needs it, '
        'none can be put right, or that would still find nothing'
    )


@router.get('/search/suggestion', dependencies=[Reader])
def suggest_search(
    conn: Connection,
    filters: SearchFilters,
    q: Annotated[
        str, Query(max_length=MAX_QUERY, description='The words a search found nothing for; empty: no suggestion')
    ] = '',
) -> SearchSuggestionOut:
    """Did you mean: the query with each word that finds nothing replaced by the closest word of the library.

    Takes the same words and filters as search. 422 for an id that names nothing.
    """
    with _filter_errors():
        return SearchSuggestionOut(query=repo.suggestion(conn, q, filters))


# The query parameter each `Filters` field comes from.
_PARAMETERS = {
    'tags': 'tag',
    'exclude_tags': 'exclude_tag',
    'derived': 'derived',
    'ingredients': 'ingredient',
    'exclude_ingredients': 'exclude_ingredient',
    'categories': 'category',
    'exclude_categories': 'exclude_category',
}
