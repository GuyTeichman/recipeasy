"""A variant: a named change to a base recipe, stored as a patch, never as a copy (see CONTEXT.md)."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from recipeasy.domain.names import name_key
from recipeasy.domain.patch import Operation, StaleOperation

__all__ = ['Variant', 'VariantReview', 'VariantStatus', 'clean_source', 'status_for', 'sub_recipe_name']

VariantStatus = Literal['ok', 'needs_review']
"""`needs_review` when the patch has a stale operation (e.g. one targeting a line the base no longer has)."""


@dataclass(frozen=True, kw_only=True)
class Variant:
    """A named patch on a base recipe. It patches a base only, never another variant (#12)."""

    id: str
    base_recipe_id: str
    name: str
    operations: tuple[Operation, ...] = ()  # in the current patch format; older stored ones are upgraded on read
    # Derived from the patch by the repository on every save and base edit; a value passed in is not stored.
    status: VariantStatus = 'ok'
    # Its own photo of the finished dish (#176), a stored path as `recipe.photo` is; None: it shows its base's.
    # A column of the variant row, not part of the patch, so it is written only by the photo endpoints and the import.
    photo: str | None = None
    # Who or where it comes from (#286), free text as `recipe.source` is, and a column too. None: only its base's shows.
    source: str | None = None
    created_at: str | None = None  # ISO 8601 UTC, set by the database
    updated_at: str | None = None


def clean_source(source: str | None) -> str | None:
    """A variant's source as stored: without the spaces around it, and None when blank."""
    # The name key drops invisible characters too, so a source of only those is blank.
    return source.strip() if source is not None and name_key(source) else None


def sub_recipe_name(title: str, variant_name: str | None) -> str:
    """What a line calls the sub-recipe it uses: its title, and in brackets the variant, "Ganache (Vegan ganache)"."""
    return title if variant_name is None else f'{title} ({variant_name})'


def status_for(stale: Sequence[StaleOperation]) -> VariantStatus:
    """A variant needs review exactly when some operation of its patch is stale."""
    return 'needs_review' if stale else 'ok'


@dataclass(frozen=True, kw_only=True)
class VariantReview:
    """A variant's review state: its status and the operations of its own patch that broke, by their place in it.

    Whether its derived tags show is a question about its whole resolved tree, not this:
    see `ResolvedTree.derived_tags_hidden`.
    """

    variant_id: str
    status: VariantStatus
    broken: tuple[StaleOperation, ...]

    @classmethod
    def of(cls, variant_id: str, stale: Sequence[StaleOperation]) -> 'VariantReview':
        """The review state for a variant whose patch has these stale operations."""
        return cls(variant_id=variant_id, status=status_for(stale), broken=tuple(stale))
