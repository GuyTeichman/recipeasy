"""A variant: a named change to a base recipe, stored as a patch, never as a copy (see CONTEXT.md)."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from recipeasy.domain.patch import Operation, StaleOperation

__all__ = ['Variant', 'VariantReview', 'VariantStatus', 'hides_derived_tags', 'status_for']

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
    created_at: str | None = None  # ISO 8601 UTC, set by the database
    updated_at: str | None = None


def status_for(stale: Sequence[StaleOperation]) -> VariantStatus:
    """A variant needs review exactly when some operation of its patch is stale."""
    return 'needs_review' if stale else 'ok'


def hides_derived_tags(status: VariantStatus) -> bool:
    """Whether derived diet/allergen tags must be hidden for a variant with this status.

    A variant that needs review resolves without its broken operations, so tags derived from that
    result could claim what the cook's real recipe does not support (CLAUDE.md rule 7). Whatever
    shows or indexes derived tags for a variant (resolved-recipe rows, search, the recipe view) must
    check this and show none, not the base's, until the patch is fixed.
    """
    return status == 'needs_review'


@dataclass(frozen=True, kw_only=True)
class VariantReview:
    """A variant's review state: its status and the operations of its patch that broke, by their place in it."""

    variant_id: str
    status: VariantStatus
    broken: tuple[StaleOperation, ...]

    @classmethod
    def of(cls, variant_id: str, stale: Sequence[StaleOperation]) -> 'VariantReview':
        """The review state for a variant whose patch has these stale operations."""
        return cls(variant_id=variant_id, status=status_for(stale), broken=tuple(stale))

    @property
    def derived_tags_hidden(self) -> bool:
        """See `hides_derived_tags`."""
        return hides_derived_tags(self.status)
