"""A variant: a named change to a base recipe, stored as a patch, never as a copy (see CONTEXT.md)."""

from dataclasses import dataclass
from typing import Literal

from recipeasy.domain.patch import Operation

__all__ = ['Variant', 'VariantStatus']

VariantStatus = Literal['ok', 'needs_review']
"""`needs_review` when the patch targets something the base no longer has; its derived tags are then hidden."""


@dataclass(frozen=True, kw_only=True)
class Variant:
    """A named patch on a base recipe. It patches a base only, never another variant (#12)."""

    id: str
    base_recipe_id: str
    name: str
    operations: tuple[Operation, ...] = ()  # in the current patch format; older stored ones are upgraded on read
    status: VariantStatus = 'ok'
    created_at: str | None = None  # ISO 8601 UTC, set by the database
    updated_at: str | None = None
