"""REST endpoints for variants of a recipe, under /api/recipes/{recipe_id}/variants, and their resolved view.

A variant's operations are the stored patch format (ADR-0003, `recipeasy.domain.patch`), sent and
returned as is: only the fields each operation was given, so a client sending back what it read
changes nothing. Saving checks the format, every line body a patch adds or puts in place, and
refuses an operation it would newly break (a 422 at that operation): one whose target the base does
not have now, or a `remove_tag` that could change nothing. An operation already broken in the stored
version (by a base edit since) is kept, so a variant that needs review can be renamed, fixed bit by
bit, or sent back unchanged. Its status is worked out from the patch on every save, and kept current
by base edits (#29): `needs_review` while any operation is stale.

A stored variant this Recipeasy cannot read (a patch written by a newer version) is listed with the
status `unreadable`; reading, viewing or updating it is a 409 saying why, so it is never overwritten.
It can still be deleted, even while other variants switch to it, but not while a recipe line uses it.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from recipeasy import db
from recipeasy.api.auth import Owner, Reader
from recipeasy.api.deps import Connection
from recipeasy.api.errors import CONFLICT, NOT_FOUND
from recipeasy.api.recipe_view import Factor, RecipeView, YieldAmount, build_view
from recipeasy.api.recipes import Id, Name, RecipeOut
from recipeasy.api.variant_portions import OperationIn, stored_operations
from recipeasy.domain.display import DisplayPreference
from recipeasy.domain.patch import Operation, StaleReason
from recipeasy.domain.variant import Variant, VariantStatus
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import resolution as resolution_repo
from recipeasy.repositories import variant_review
from recipeasy.repositories import variants as repo

router = APIRouter(prefix='/api/recipes/{recipe_id}/variants', tags=['variants'])

OPERATIONS_DESCRIPTION = (
    'The patch, applied in order: each operation targets a line, step or tag of the base by its id. Lines and '
    "steps an operation adds carry a new lowercase uuid the client mints. A step body's portion may be sent as "
    'typed text ({"text": "½ cup"}): it is read against the line as the operations before it leave it, and '
    'stored as {kind, value, unit}'
)
STATUS_DESCRIPTION = (
    "'needs_review' while an operation is stale (its target gone since a base edit; derived diet and allergen tags "
    "are then hidden), 'ok' otherwise. Kept current by every save of the variant, its base or an ingredient it reads"
)


class VariantIn(BaseModel):
    """A new variant of the recipe."""

    model_config = ConfigDict(extra='forbid')

    name: Name = Field(description="Unique among the recipe's variants, compared by name key")
    operations: list[OperationIn] = Field(default_factory=list, description=OPERATIONS_DESCRIPTION)


class VariantReplace(VariantIn):
    """The full replacement for a variant (PUT): both fields are required."""

    operations: list[OperationIn] = Field(description=OPERATIONS_DESCRIPTION)


class VariantOut(BaseModel):
    """A stored variant: a named patch on its base recipe."""

    id: Id
    base_recipe_id: Id
    name: str
    status: VariantStatus = Field(description=STATUS_DESCRIPTION)
    operations: list[Operation] = Field(description='As stored: only the fields each operation was given')
    created_at: str
    updated_at: str

    @classmethod
    def from_domain(cls, variant: Variant) -> 'VariantOut':
        """Describe a domain variant."""
        return cls(
            id=variant.id,
            base_recipe_id=variant.base_recipe_id,
            name=variant.name,
            status=variant.status,
            operations=list(variant.operations),
            created_at=variant.created_at,
            updated_at=variant.updated_at,
        )


class VariantSummaryOut(BaseModel):
    """A variant as listed, without its operations."""

    id: Id
    name: str
    status: VariantStatus | Literal['unreadable'] = Field(
        description=f"{STATUS_DESCRIPTION}. 'unreadable' when its patch was written by a newer Recipeasy: reading "
        'it is then a 409; deleting it still works, even while other variants switch to it, unless a recipe line '
        'uses it'
    )
    stale_operation_count: int | None = Field(
        description='How many of its operations do not apply to the base as it is now; null when unreadable'
    )
    unreadable_reason: str | None = Field(description='Why its patch cannot be read; null when it can')
    created_at: str
    updated_at: str


class StaleOperationOut(BaseModel):
    """An operation of the variant that was not applied, and why."""

    index: int = Field(description='Its place in `operations`')
    operation: Operation
    missing_id: str = Field(
        description='The id it concerns: the one it could not find, or the line it could not rescale'
    )
    reason: StaleReason


class VariantRef(BaseModel):
    """Which variant a view shows."""

    id: Id
    name: str
    status: VariantStatus = Field(description=STATUS_DESCRIPTION)


class VariantView(RecipeView):
    """The variant resolved, shown as the recipe view shows a recipe; `id` and `title` are its base's."""

    variant: VariantRef
    stale_operations: list[StaleOperationOut] = Field(
        description='Its operations that do not apply to the base as it is now, worked out live; the rest are applied'
    )


# Each response holds only the fields an operation was given, so an explicit null stays distinct from "not given".
_AS_STORED = {'response_model_exclude_unset': True}


@router.get('', dependencies=[Reader], responses=NOT_FOUND)
def list_variants(conn: Connection, recipe_id: str) -> list[VariantSummaryOut]:
    """List a recipe's variants, ordered by name, each with its status and how many operations are stale now."""
    with db.read_snapshot(conn):  # the rows and their stale counts as of one moment
        entries = repo.list_variant_entries(conn, recipe_id)
        readable = [e.variant for e in entries if e.variant is not None]
        stale = {}
        if readable:  # the base and the lookups read once for the whole list
            base, lookups = recipe_repo.get_recipe(conn, recipe_id), resolution_repo.library(conn)
            stale = {v.id: variant_review.broken_operations(conn, v, base=base, library=lookups) for v in readable}
    return [
        VariantSummaryOut(
            id=entry.id,
            name=entry.name,
            status='unreadable' if entry.variant is None else entry.variant.status,
            stale_operation_count=None if entry.variant is None else len(stale[entry.id]),
            unreadable_reason=entry.unreadable_reason,
            created_at=entry.created_at,
            updated_at=entry.updated_at,
        )
        for entry in entries
    ]


@router.post('', dependencies=[Owner], status_code=201, responses=NOT_FOUND | CONFLICT, **_AS_STORED)
def create_variant(conn: Connection, recipe_id: str, body: VariantIn) -> VariantOut:
    """Add a variant to a recipe.

    422 at an operation whose target the base does not have, or a `remove_tag` that changes nothing; 409 if the
    name is taken.
    """
    with db.transaction(conn):
        operations = _stored_operations(conn, recipe_id, body.operations)
        variant = Variant(id=str(uuid.uuid4()), base_recipe_id=recipe_id, name=body.name, operations=operations)
        stored = repo.create_variant(conn, variant)
        variant_review.check_save(conn, stored, previous=None)
    return VariantOut.from_domain(stored)


def _stored_operations(conn: Connection, recipe_id: str, operations: list[OperationIn]) -> tuple[Operation, ...]:
    """The operations as stored, typed portions read (see `variant_portions`); the base is read only for those."""
    return stored_operations(
        operations, lambda: (recipe_repo.get_recipe(conn, recipe_id), resolution_repo.library(conn))
    )


@router.get('/{variant_id}', dependencies=[Reader], responses=NOT_FOUND | CONFLICT, **_AS_STORED)
def get_variant(conn: Connection, recipe_id: str, variant_id: str) -> VariantOut:
    """Read one variant with its operations; 409 if it was written by a newer Recipeasy."""
    return VariantOut.from_domain(repo.get_variant(conn, variant_id, base_recipe_id=recipe_id))


@router.put('/{variant_id}', dependencies=[Owner], responses=NOT_FOUND | CONFLICT, **_AS_STORED)
def update_variant(conn: Connection, recipe_id: str, variant_id: str, body: VariantReplace) -> VariantOut:
    """Replace a variant's name and operations; its status is worked out again from them.

    422 at an operation it would newly break (whose target the base does not have, or a `remove_tag` that changes
    nothing); one already broken in the stored version is kept, so sending back what was read always works. 409 if
    the name is taken, or the stored variant was written by a newer Recipeasy (it is not overwritten).
    """
    with db.transaction(conn):
        stored = repo.get_variant(conn, variant_id, base_recipe_id=recipe_id)
        operations = _stored_operations(conn, recipe_id, body.operations)
        variant = Variant(id=stored.id, base_recipe_id=stored.base_recipe_id, name=body.name, operations=operations)
        updated = repo.update_variant(conn, variant)
        variant_review.check_save(conn, updated, previous=stored)
    return VariantOut.from_domain(updated)


@router.delete('/{variant_id}', dependencies=[Owner], status_code=204, responses=NOT_FOUND | CONFLICT)
def delete_variant(conn: Connection, recipe_id: str, variant_id: str) -> Response:
    """Delete a variant; 409 while a recipe line uses it, or another variant's patch switches to it.

    One written by a newer Recipeasy can be deleted even while variants switch to it (they then need review),
    but not while a recipe line uses it.
    """
    repo.delete_variant(conn, variant_id, base_recipe_id=recipe_id)
    return Response(status_code=204)


@router.get('/{variant_id}/view', dependencies=[Reader], responses=NOT_FOUND | CONFLICT, **_AS_STORED)
def view_variant(
    conn: Connection,
    recipe_id: str,
    variant_id: str,
    factor: Factor = None,
    yield_amount: YieldAmount = None,
    yield_unit: Annotated[str | None, Query(description="Default: the recipe's own yield unit")] = None,
    units: DisplayPreference = DisplayPreference.METRIC_WEIGHT,
) -> VariantView:
    """Show a variant resolved, as the recipe view shows a recipe (same parameters), with its stale operations.

    Nothing is stored. 409 as for the recipe view, or if the variant was written by a newer Recipeasy.
    """
    with db.read_snapshot(conn):  # the view and its stale operations from the same state
        recipe = recipe_repo.get_recipe(conn, recipe_id)
        variant = repo.get_variant(conn, variant_id, base_recipe_id=recipe_id)
        view = build_view(conn, recipe, variant, factor, yield_amount, yield_unit, units)
        # Resolved again for the variant's own level only: the scaled tree does not carry stale operations.
        stale = variant_review.broken_operations(conn, variant)
    return VariantView(
        **dict(view),
        variant=VariantRef(id=variant.id, name=variant.name, status=variant.status),
        stale_operations=[
            StaleOperationOut(index=s.index, operation=s.operation, missing_id=s.missing_id, reason=s.reason)
            for s in stale
        ],
    )


@router.get('/{variant_id}/resolved', dependencies=[Reader], responses=NOT_FOUND | CONFLICT)
def get_resolved_variant(conn: Connection, recipe_id: str, variant_id: str) -> RecipeOut:
    """The variant resolved and unscaled, in the shape of a stored recipe (the base's id and title), for an editor.

    Its stale operations are left out, as in the view. 409 if the variant was written by a newer Recipeasy.
    """
    with db.read_snapshot(conn):
        recipe = recipe_repo.get_recipe(conn, recipe_id)
        variant = repo.get_variant(conn, variant_id, base_recipe_id=recipe_id)
        tree = resolution_repo.resolve_recipe(conn, recipe.id, variant.id)
    return RecipeOut.from_domain(tree.recipe)
