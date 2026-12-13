"""REST endpoints for variants of a recipe, under /api/recipes/{recipe_id}/variants, and their resolved view.

A variant's operations are the stored patch format (ADR-0003, `recipeasy.domain.patch`), sent and
returned as is: only the fields each operation was given, so a client sending back what it read
changes nothing. Saving checks the format, every line body a patch adds or puts in place, and that
every operation's target exists on the base as it is now (a 422 at that operation). A variant that
saves is therefore `ok`; the base being edited afterwards is what can leave operations stale.

A stored variant this Recipeasy cannot read (a patch written by a newer version) is listed with the
status `unreadable`; reading, viewing or updating it is a 409 saying why, so it is never overwritten.
It can still be deleted.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from recipeasy import db
from recipeasy.api.deps import Connection
from recipeasy.api.errors import CONFLICT, NOT_FOUND
from recipeasy.api.recipe_view import Factor, RecipeView, YieldAmount, build_view
from recipeasy.api.recipes import Id, Name
from recipeasy.domain.display import DisplayPreference
from recipeasy.domain.patch import Operation, StaleReason
from recipeasy.domain.variant import Variant, VariantStatus
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import resolution as resolution_repo
from recipeasy.repositories import variants as repo

router = APIRouter(prefix='/api/recipes/{recipe_id}/variants', tags=['variants'])

OPERATIONS_DESCRIPTION = (
    'The patch, applied in order: each operation targets a line, step or tag of the base by its id. Lines and '
    'steps an operation adds carry a new lowercase uuid the client mints'
)
STATUS_DESCRIPTION = (
    "As stored: 'needs_review' once a base edit has left an operation stale (its diet and allergen tags are then "
    "hidden), 'ok' otherwise"
)


class VariantIn(BaseModel):
    """A new variant of the recipe."""

    model_config = ConfigDict(extra='forbid')

    name: Name = Field(description="Unique among the recipe's variants, compared by name key")
    operations: list[Operation] = Field(default_factory=list, description=OPERATIONS_DESCRIPTION)


class VariantReplace(VariantIn):
    """The full replacement for a variant (PUT): both fields are required."""

    operations: list[Operation] = Field(description=OPERATIONS_DESCRIPTION)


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
        'it is then a 409, deleting it still works'
    )
    stale_operation_count: int | None = Field(
        description='How many of its operations do not apply to the base as it is now, worked out live (the stored '
        'status may lag behind it). Null when unreadable'
    )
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


@router.get('', responses=NOT_FOUND)
def list_variants(conn: Connection, recipe_id: str) -> list[VariantSummaryOut]:
    """List a recipe's variants, ordered by name, each with its status and how many operations are stale now."""
    with db.read_snapshot(conn):  # the rows and their stale counts as of one moment
        entries = repo.list_variant_entries(conn, recipe_id)
        stale = resolution_repo.stale_operations(conn, [e.variant for e in entries if e.variant is not None])
    return [
        VariantSummaryOut(
            id=entry.id,
            name=entry.name,
            status='unreadable' if entry.variant is None else entry.variant.status,
            stale_operation_count=None if entry.variant is None else len(stale[entry.id]),
            created_at=entry.created_at,
            updated_at=entry.updated_at,
        )
        for entry in entries
    ]


@router.post('', status_code=201, responses=NOT_FOUND | CONFLICT, **_AS_STORED)
def create_variant(conn: Connection, recipe_id: str, body: VariantIn) -> VariantOut:
    """Add a variant to a recipe. 422 at an operation whose target the base does not have; 409 if the name is taken."""
    variant = Variant(id=str(uuid.uuid4()), base_recipe_id=recipe_id, name=body.name, operations=tuple(body.operations))
    with db.transaction(conn):
        stored = repo.create_variant(conn, variant)
        resolution_repo.check_targets(conn, stored)
    return VariantOut.from_domain(stored)


@router.get('/{variant_id}', responses=NOT_FOUND | CONFLICT, **_AS_STORED)
def get_variant(conn: Connection, recipe_id: str, variant_id: str) -> VariantOut:
    """Read one variant with its operations; 409 if it was written by a newer Recipeasy."""
    return VariantOut.from_domain(repo.get_variant(conn, variant_id, base_recipe_id=recipe_id))


@router.put('/{variant_id}', responses=NOT_FOUND | CONFLICT, **_AS_STORED)
def update_variant(conn: Connection, recipe_id: str, variant_id: str, body: VariantReplace) -> VariantOut:
    """Replace a variant's name and operations; it is `ok` again, every target being checked.

    422 at an operation whose target the base does not have; 409 if the name is taken, or the stored
    variant was written by a newer Recipeasy (it is not overwritten).
    """
    with db.transaction(conn):
        stored = repo.get_variant(conn, variant_id, base_recipe_id=recipe_id)
        variant = Variant(
            id=stored.id,
            base_recipe_id=stored.base_recipe_id,
            name=body.name,
            operations=tuple(body.operations),
            status='ok',  # every target is checked below, so nothing in it is stale
        )
        updated = repo.update_variant(conn, variant)
        resolution_repo.check_targets(conn, updated)
    return VariantOut.from_domain(updated)


@router.delete('/{variant_id}', status_code=204, responses=NOT_FOUND | CONFLICT)
def delete_variant(conn: Connection, recipe_id: str, variant_id: str) -> Response:
    """Delete a variant, readable or not; 409 while a recipe line uses it."""
    repo.delete_variant(conn, variant_id, base_recipe_id=recipe_id)
    return Response(status_code=204)


@router.get('/{variant_id}/view', responses=NOT_FOUND | CONFLICT, **_AS_STORED)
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
        stale = resolution_repo.stale_operations(conn, [variant])[variant.id]
    return VariantView(
        **dict(view),
        variant=VariantRef(id=variant.id, name=variant.name, status=variant.status),
        stale_operations=[
            StaleOperationOut(index=s.index, operation=s.operation, missing_id=s.missing_id, reason=s.reason)
            for s in stale
        ],
    )
