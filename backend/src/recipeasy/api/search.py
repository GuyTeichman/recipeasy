"""Full-text search (#36): `GET /api/search`, ranked hits over every resolved base recipe and variant."""

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from recipeasy.api.deps import Connection
from recipeasy.api.derived_tags import DerivedTagsOut
from recipeasy.api.recipes import TagOut
from recipeasy.domain.resolved import Problem
from recipeasy.repositories import search as repo

router = APIRouter(prefix='/api', tags=['search'])

MAX_QUERY = 200
"""Longest query accepted; far more than anyone types into a search box, and it bounds the work."""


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
            tags=[TagOut(id=tag.id, name=tag.name, kind=tag.kind) for tag in hit.tags],
            derived_tags=DerivedTagsOut.from_domain(hit.derived),
        )


@router.get('/search')
def search_recipes(
    conn: Connection,
    q: Annotated[
        str,
        Query(
            max_length=MAX_QUERY,
            description='Words to find, each as the start of a word, all of them; accents, case and Hebrew vowel '
            'points are ignored. Empty, or with no letters or digits: every recipe and variant, by title',
        ),
    ] = '',
) -> list[SearchHitOut]:
    """Search every base recipe and variant by title, tags, ingredients (through sub-recipes), notes and steps.

    Best matches first, weighted towards title matches, then tags, ingredients, and notes or steps.
    """
    return [SearchHitOut.from_domain(hit) for hit in repo.search(conn, q)]
