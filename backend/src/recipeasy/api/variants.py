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

A variant may own a photo of the finished dish (#176), a column of its row beside its name and outside the patch, so
setting or removing it never rewrites the operations: an unreadable variant can have its photo changed too. Without
one, its view shows the base's photo and says so (`photo_is_base`).

Its own source (#286) is a column too: who or where the variant comes from, beside its base's own `source`.
"""

import uuid
from collections.abc import Sequence
from typing import Annotated, Any, Literal, TypedDict, overload

from fastapi import APIRouter, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from recipeasy import db, photos
from recipeasy.api.auth import Owner, Reader
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.derived_tags import DerivedTagsOut
from recipeasy.api.errors import CONFLICT, NOT_FOUND, TOO_LARGE, UNSUPPORTED
from recipeasy.api.recipe_fields import Id, VariantName
from recipeasy.api.recipe_photos import (
    PHOTO_MULTIPART_OVERHEAD,
    SERVED_PHOTO,
    PhotoFile,
    PhotoVersion,
    serve_photo,
    store_upload,
)
from recipeasy.api.recipe_responses import RecipeOut, photo_version, recipe_photo_url
from recipeasy.api.recipe_view import Factor, RecipeView, YieldAmount, build_view
from recipeasy.api.tags import TagOut
from recipeasy.api.variant_portions import OperationIn, stored_operations
from recipeasy.domain.display import DisplayPreference
from recipeasy.domain.patch import (
    ExtraYieldWas,
    Operation,
    OwnDetail,
    StaleOperation,
    StaleReason,
    YieldWas,
    base_changes,
    count_changes,
    own_value,
)
from recipeasy.domain.recipe import Recipe
from recipeasy.domain.recipe_display import detail_lines
from recipeasy.domain.resolved import Problem
from recipeasy.domain.variant import Variant, VariantStatus
from recipeasy.repositories import recipes as recipe_repo
from recipeasy.repositories import resolution as resolution_repo
from recipeasy.repositories import resolved as resolved_repo
from recipeasy.repositories import variant_review
from recipeasy.repositories import variants as repo

router = APIRouter(prefix='/api/recipes/{recipe_id}/variants', tags=['variants'])
every_router = APIRouter(prefix='/api/variants', tags=['variants'])

OPERATIONS_DESCRIPTION = (
    'The patch, applied in order: each operation targets a line, step or tag of the base by its id. Lines and '
    "steps an operation adds carry a new lowercase uuid the client mints. A step body's portion may be sent as "
    'typed text ({"text": "½ cup"}): it is read against the line as the operations before it leave it, and '
    'stored as {kind, value, unit}'
)
PHOTO_URL_DESCRIPTION = (
    "Where to GET the variant's own photo, null when it has none (its view then shows the base's); the query "
    'changes with each upload, so a cached copy is never shown for a new photo'
)
SOURCE_DESCRIPTION = (
    "Who or where the variant comes from (a person, a book, a web address), separately from its base's `source`; free "
    'text, stored without the spaces around it. Null when it has none, which a blank one is'
)
STATUS_DESCRIPTION = (
    "'needs_review' while an operation is stale (its target gone since a base edit; derived diet and allergen tags "
    "are then hidden), 'ok' otherwise. Kept current by every save of the variant, its base or an ingredient it reads"
)


class VariantIn(BaseModel):
    """A new variant of the recipe."""

    model_config = ConfigDict(extra='forbid')

    name: VariantName
    operations: list[OperationIn] = Field(default_factory=list[OperationIn], description=OPERATIONS_DESCRIPTION)
    source: str | None = Field(default=None, description=SOURCE_DESCRIPTION)


class VariantReplace(VariantIn):
    """The full replacement for a variant (PUT): the name and the operations are required."""

    operations: list[OperationIn] = Field(description=OPERATIONS_DESCRIPTION)
    # Optional even in a PUT: a client from before variant sources (#286) knows of none, and must not erase it.
    source: str | None = Field(
        default=None, description=f'{SOURCE_DESCRIPTION}. Left out, the stored one is kept; null removes it'
    )


class VariantOut(BaseModel):
    """A stored variant: a named patch on its base recipe."""

    id: Id
    base_recipe_id: Id
    name: str
    status: VariantStatus = Field(description=STATUS_DESCRIPTION)
    operations: list[Operation] = Field(description='As stored: only the fields each operation was given')
    photo_url: str | None = Field(description=PHOTO_URL_DESCRIPTION)
    source: str | None = Field(description=SOURCE_DESCRIPTION)
    created_at: str
    updated_at: str

    @classmethod
    def from_domain(cls, variant: Variant) -> 'VariantOut':
        """Describe a domain variant."""
        assert variant.created_at is not None and variant.updated_at is not None  # a stored one: the database sets both
        return cls(
            id=variant.id,
            base_recipe_id=variant.base_recipe_id,
            name=variant.name,
            status=variant.status,
            operations=list(variant.operations),
            photo_url=variant_photo_url(variant.base_recipe_id, variant.id, variant.photo),
            source=variant.source,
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
    change_count: int | None = Field(
        description='How many things it changes in the base as it is now, as its editor counts them: lines and steps, '
        'tags, and details; null when unreadable'
    )
    derived_tags: DerivedTagsOut | None = Field(
        description="The variant's own diet and allergen tags, as on its view; null when hidden or unreadable"
    )
    unreadable_reason: str | None = Field(description='Why its patch cannot be read; null when it can')
    photo_url: str | None = Field(description=PHOTO_URL_DESCRIPTION)
    created_at: str
    updated_at: str


class VariantPhotoOut(BaseModel):
    """A variant's own photo after an upload; this shape also serves a variant whose patch cannot be read."""

    id: Id
    photo_url: str = Field(description=PHOTO_URL_DESCRIPTION)


@overload
def variant_photo_url(recipe_id: str, variant_id: str, stored: str) -> str: ...
@overload
def variant_photo_url(recipe_id: str, variant_id: str, stored: str | None) -> str | None: ...
def variant_photo_url(recipe_id: str, variant_id: str, stored: str | None) -> str | None:
    """Where to GET a variant's own photo, versioned by its stored name; None without one."""
    if stored is None:
        return None
    return f'/api/recipes/{recipe_id}/variants/{variant_id}/photo?v={photo_version(stored)}'


class VariantListEntryOut(BaseModel):
    """A variant of some recipe as the recipe list shows it, read from its resolved row (#283)."""

    id: Id
    recipe_id: Id = Field(description='Its base recipe')
    name: str = Field(description="The variant's own name, which the list shows as its title")
    base_title: str = Field(description="Its base recipe's title, for the list's 'Variant of' line")
    work_time_s: int | None = Field(description="After its patch's overrides, as search reads it")
    total_time_s: int | None = Field(description="After its patch's overrides, as search reads it")
    complexity: int | None = Field(description="After its patch's overrides, as search reads it")
    problem: Problem | None = Field(
        description='Set when it could not be resolved (an unreadable variant, a tree too deep or too large)'
    )
    photo_url: str | None = Field(description="Its own photo, or its base's when it has none; null when neither has")
    tags: list[TagOut] = Field(
        description="Its manual tags after its patch: its base's, then the patch's add_tag and remove_tag, by name"
    )
    created_at: str
    updated_at: str = Field(description='When the variant itself was last saved; an edit of its base does not move it')


@every_router.get('', dependencies=[Reader])
def list_all_variants(conn: Connection) -> list[VariantListEntryOut]:
    """List every variant of every recipe, ordered by its own name, for the recipe list beside the recipes."""
    return [
        VariantListEntryOut(
            id=entry.variant_id,
            recipe_id=entry.recipe_id,
            name=entry.name,
            base_title=entry.base_title,
            work_time_s=entry.work_time_s,
            total_time_s=entry.total_time_s,
            complexity=entry.complexity,
            problem=entry.problem,
            photo_url=variant_photo_url(entry.recipe_id, entry.variant_id, entry.photo)
            or recipe_photo_url(entry.recipe_id, entry.base_photo),
            tags=[TagOut.from_domain(tag) for tag in entry.tags],
            created_at=entry.created_at,
            updated_at=entry.updated_at,
        )
        for entry in resolved_repo.variant_entries(conn)
    ]


class StaleOperationOut(BaseModel):
    """An operation of the variant that was not applied, and why."""

    index: int = Field(description='Its place in `operations`')
    operation: Operation
    missing_id: str = Field(
        description='The id it concerns: the one it could not find, or the line it could not rescale'
    )
    reason: StaleReason


BaseValue = str | YieldWas | list[ExtraYieldWas] | None
"""An own detail's value on the base: a text or null, the main yield group, or the list of extra yields."""


class BaseChangeOut(BaseModel):
    """A detail the variant set for itself whose value on the base changed since (#287): the variant keeps its own."""

    field: OwnDetail = Field(
        description="The detail: 'main_yield' is the yield quantity, unit and label together, 'extra_yields' the list"
    )
    base_then: BaseValue = Field(description='What the base said when the variant set its own (or the cook kept it)')
    base_now: BaseValue = Field(description='What the base says now')
    own_shown: list[str] = Field(
        description="The variant's own value as the recipe page shows it, unscaled: a text as it is, a yield rounded "
        "as the page rounds it ('1.5 l'), one line per extra yield with its note and tin; [] for none"
    )
    then_shown: list[str] = Field(description='`base_then` shown as `own_shown` is')
    now_shown: list[str] = Field(description='`base_now` shown as `own_shown` is')


class KeepOwnIn(BaseModel):
    """The details whose own value the cook keeps, the base's change since seen."""

    model_config = ConfigDict(extra='forbid')

    details: list[OwnDetail] = Field(min_length=1, description='Each one a detail the variant sets for itself')


class VariantRef(BaseModel):
    """Which variant a view shows."""

    id: Id
    name: str
    status: VariantStatus = Field(description=STATUS_DESCRIPTION)
    source: str | None = Field(description=f"{SOURCE_DESCRIPTION}. The view's own `source` is the base's")


class VariantView(RecipeView):
    """The variant resolved, shown as the recipe view shows a recipe; `id` and `title` are its base's.

    `photo_url` is the variant's own photo, or its base's when it has none.
    """

    photo_is_base: bool = Field(
        description="Whether `photo_url` is the base's photo, the variant having none of its own; false without a photo"
    )
    variant: VariantRef
    stale_operations: list[StaleOperationOut] = Field(
        description='Its operations that do not apply to the base as it is now, worked out live; the rest are applied'
    )
    base_changes: list[BaseChangeOut] = Field(
        description='The details the variant sets for itself (its description, notes, tin size, main yield or extra '
        "yields) whose value on the base changed since it set them or the cook last kept them ('keep-own'), worked "
        'out live from what its patch recorded (`set_meta.base_was`). Nothing changes by itself: the variant keeps its '
        "own until the cook keeps it or gives the detail back to the base's"
    )


class _AsStored(TypedDict):
    """The route options spread into each variant route (typed, so each one is checked against FastAPI's)."""

    response_model_exclude_unset: bool


# Each response holds only the fields an operation was given, so an explicit null stays distinct from "not given".
_AS_STORED: _AsStored = {'response_model_exclude_unset': True}


@router.get('', dependencies=[Reader], responses=NOT_FOUND)
def list_variants(conn: Connection, recipe_id: str) -> list[VariantSummaryOut]:
    """List a recipe's variants, ordered by name, each with its status, its own derived tags and its change counts."""
    with db.read_snapshot(conn):  # the rows and their stale counts as of one moment
        entries = repo.list_variant_entries(conn, recipe_id)
        readable = [e.variant for e in entries if e.variant is not None]
        stale: dict[str, tuple[StaleOperation, ...]] = {}
        changes: dict[str, int] = {}
        if readable:  # the base and the lookups read once for the whole list
            base, lookups = recipe_repo.get_recipe(conn, recipe_id), resolution_repo.library(conn)
            stale = {v.id: variant_review.broken_operations(conn, v, base=base, library=lookups) for v in readable}
            changes = {v.id: _change_count(v, stale[v.id], base) for v in readable}
        derived = {
            entry.id: resolved_repo.derived_tags(conn, recipe_id, entry.id)
            for entry in entries
            if entry.variant is not None
        }
    return [
        VariantSummaryOut(
            id=entry.id,
            name=entry.name,
            status='unreadable' if entry.variant is None else entry.variant.status,
            stale_operation_count=None if entry.variant is None else len(stale[entry.id]),
            change_count=None if entry.variant is None else changes[entry.id],
            derived_tags=DerivedTagsOut.from_domain(derived.get(entry.id)),
            unreadable_reason=entry.unreadable_reason,
            photo_url=variant_photo_url(recipe_id, entry.id, entry.photo),
            created_at=entry.created_at,
            updated_at=entry.updated_at,
        )
        for entry in entries
    ]


def _change_count(variant: Variant, stale: Sequence[StaleOperation], base: Recipe) -> int:
    """How many things the variant changes, leaving out the operations that do not apply."""
    skipped = {item.index for item in stale}
    applied = [operation for index, operation in enumerate(variant.operations) if index not in skipped]
    return count_changes(applied, {tag.id for tag in base.tags})


@router.post('', dependencies=[Owner], status_code=201, responses=NOT_FOUND | CONFLICT, **_AS_STORED)
def create_variant(conn: Connection, recipe_id: str, body: VariantIn) -> VariantOut:
    """Add a variant to a recipe.

    422 at an operation whose target the base does not have, or a `remove_tag` that changes nothing; 409 if the
    name is taken.
    """
    with db.transaction(conn):
        operations = _stored_operations(conn, recipe_id, body.operations)
        variant = Variant(
            id=str(uuid.uuid4()),
            base_recipe_id=recipe_id,
            name=body.name,
            operations=operations,
            source=body.source,
        )
        stored = repo.create_variant(conn, variant)  # refused there if it would break an operation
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
    """Replace a variant's name, operations and source; its status is worked out again from the operations.

    A source left out of the body is kept as stored.

    422 at an operation it would newly break (whose target the base does not have, or a `remove_tag` that changes
    nothing); one already broken in the stored version is kept, so sending back what was read always works. 409 if
    the name is taken, or the stored variant was written by a newer Recipeasy (it is not overwritten).
    """
    with db.transaction(conn):
        stored = repo.get_variant(conn, variant_id, base_recipe_id=recipe_id)
        operations = _stored_operations(conn, recipe_id, body.operations)
        variant = Variant(
            id=stored.id,
            base_recipe_id=stored.base_recipe_id,
            name=body.name,
            operations=operations,
            source=body.source if 'source' in body.model_fields_set else stored.source,
        )
        updated = repo.update_variant(conn, variant)  # refused there if it would newly break an operation
    return VariantOut.from_domain(updated)


@router.delete('/{variant_id}', dependencies=[Owner], status_code=204, responses=NOT_FOUND | CONFLICT)
def delete_variant(conn: Connection, data_dir: DataDir, recipe_id: str, variant_id: str) -> Response:
    """Delete a variant with its photo; 409 while a recipe line uses it, or another variant's patch switches to it.

    One written by a newer Recipeasy can be deleted even while variants switch to it (they then need review),
    but not while a recipe line uses it.
    """
    photo = repo.delete_variant(conn, variant_id, base_recipe_id=recipe_id)
    if photo is not None:
        photos.remove(data_dir, photo)  # only now that the delete has committed
    return Response(status_code=204)


# ---- the variant's own photo ----


@router.put(
    '/{variant_id}/photo',
    dependencies=[Owner],
    responses=NOT_FOUND | TOO_LARGE | UNSUPPORTED,
    # Refuses a larger body from its Content-Length, or while it streams in, before it is stored anywhere.
    max_body_size=photos.MAX_PHOTO_BYTES + PHOTO_MULTIPART_OVERHEAD,
)
def put_variant_photo(
    conn: Connection, data_dir: DataDir, recipe_id: str, variant_id: str, file: PhotoFile
) -> VariantPhotoOut:
    """Upload or replace a variant's own photo, stored as a recipe photo is (upright, ≤ 2048 px, metadata stripped).

    Works for a variant written by a newer Recipeasy too: its patch is not touched. Takes no expected revision: a
    variant has none, and its photo is not the base's own data, so the base's revision stays. 413 if too large, 415
    if not a JPEG, PNG or WebP image.
    """
    repo.get_variant_photo(conn, variant_id, base_recipe_id=recipe_id)  # a cheap 404, before the image is examined
    stored = store_upload(data_dir, file)
    try:
        previous = repo.set_variant_photo(conn, variant_id, stored, base_recipe_id=recipe_id)
    except BaseException:
        photos.remove(data_dir, stored)  # the database never pointed at it: no orphan
        raise
    if previous is not None:
        photos.remove(data_dir, previous)  # only now that nothing refers to it
    return VariantPhotoOut(id=variant_id, photo_url=variant_photo_url(recipe_id, variant_id, stored))


@router.get(
    '/{variant_id}/photo', dependencies=[Reader], response_class=FileResponse, responses=SERVED_PHOTO | NOT_FOUND
)
def get_variant_photo(
    conn: Connection, data_dir: DataDir, recipe_id: str, variant_id: str, v: PhotoVersion = None
) -> FileResponse:
    """Download a variant's own photo; 404 if it has none (never its base's). Cached for good at its `photo_url`."""
    stored = repo.get_variant_photo(conn, variant_id, base_recipe_id=recipe_id)
    return serve_photo(data_dir, stored, f'variant {variant_id} has no photo of its own', v)


@router.delete('/{variant_id}/photo', dependencies=[Owner], status_code=204, responses=NOT_FOUND)
def delete_variant_photo(conn: Connection, data_dir: DataDir, recipe_id: str, variant_id: str) -> Response:
    """Remove a variant's own photo, so its view shows the base's again; 204 also when it had none."""
    previous = repo.set_variant_photo(conn, variant_id, None, base_recipe_id=recipe_id)
    if previous is not None:
        photos.remove(data_dir, previous)  # only now that the change has committed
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
    own = variant_photo_url(recipe_id, variant.id, variant.photo)
    fields: dict[str, Any] = dict(view) | {'photo_url': own or view.photo_url}  # the view's, with the variant's photo
    return VariantView(
        **fields,
        photo_is_base=own is None and view.photo_url is not None,
        variant=VariantRef(id=variant.id, name=variant.name, status=variant.status, source=variant.source),
        stale_operations=[
            StaleOperationOut(index=s.index, operation=s.operation, missing_id=s.missing_id, reason=s.reason)
            for s in stale
        ],
        base_changes=[
            BaseChangeOut.model_validate(
                {
                    'field': c.field,
                    'base_then': c.base_then,
                    'base_now': c.base_now,
                    'own_shown': detail_lines(c.field, own_value(variant.operations, c.field)),
                    'then_shown': detail_lines(c.field, c.base_then),
                    'now_shown': detail_lines(c.field, c.base_now),
                }
            )
            for c in base_changes(variant.operations, recipe)
        ],
    )


@router.post('/{variant_id}/keep-own', dependencies=[Owner], responses=NOT_FOUND | CONFLICT, **_AS_STORED)
def keep_own_details(conn: Connection, recipe_id: str, variant_id: str, body: KeepOwnIn) -> VariantOut:
    """Keep the variant's own value of each detail named, its base's change since seen: its warning is cleared.

    The base's value now is recorded as what it said (`set_meta.base_was`); nothing else of the variant changes. To
    take the base's value instead, save the variant without its own (PUT). 422 at a detail the variant does not set
    for itself; 409 if it was written by a newer Recipeasy.
    """
    with db.transaction(conn):
        stored = repo.get_variant(conn, variant_id, base_recipe_id=recipe_id)
        updated = repo.update_variant(conn, stored, keep_own=body.details)
    return VariantOut.from_domain(updated)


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
