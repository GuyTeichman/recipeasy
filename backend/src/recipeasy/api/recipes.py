"""REST endpoints for recipes, with their ingredient lines, steps and manual tags."""

import uuid
from dataclasses import replace
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from recipeasy import db, imports, photos
from recipeasy.api.auth import Owner, Reader
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.errors import CONFLICT, ID_TAKEN, NOT_FOUND, CodedMessage, ErrorMessage
from recipeasy.api.recipe_fields import ExpectedRevision
from recipeasy.api.recipe_requests import RecipeCreate, RecipeReplace
from recipeasy.api.recipe_responses import (
    REVISION_CONFLICT,
    RecipeDeletionOut,
    RecipeOut,
    RecipeSummaryOut,
    ScaledRecipeOut,
)
from recipeasy.domain.catalogue import RegionKey
from recipeasy.domain.limits import MAX_SCALE_FACTOR, MIN_SCALE_FACTOR
from recipeasy.domain.scaling import ScalingError
from recipeasy.repositories import recipes as repo
from recipeasy.repositories import resolution as resolution_repo

router = APIRouter(prefix='/api', tags=['recipes'])


@router.get('/recipes', dependencies=[Reader])
def list_recipes(conn: Connection) -> list[RecipeSummaryOut]:
    """List every recipe, ordered by title, without lines and steps."""
    return [RecipeSummaryOut.from_domain(r) for r in repo.list_recipes(conn)]


@router.post('/recipes', dependencies=[Owner], status_code=201, responses=ID_TAKEN)
def create_recipe(conn: Connection, body: RecipeCreate) -> RecipeOut:
    """Add a recipe; lines and steps get new ids, and each line's normalised quantity is computed.

    The recipe takes the `id` the client proposed, if any; 409 `id_taken` if a recipe already has it.
    """
    recipe, minted = body.to_domain(body.id or str(uuid.uuid4()))
    return RecipeOut.from_domain(repo.create_recipe(conn, recipe, minted_ids=minted))


@router.get('/recipes/{recipe_id}', dependencies=[Reader], responses=NOT_FOUND)
def get_recipe(conn: Connection, recipe_id: str) -> RecipeOut:
    """Read one recipe with its lines, steps and tags."""
    return RecipeOut.from_domain(repo.get_recipe(conn, recipe_id))


@router.get('/recipes/{recipe_id}/scaled', dependencies=[Reader], responses=NOT_FOUND | CONFLICT)
def get_scaled_recipe(
    conn: Connection,
    recipe_id: str,
    factor: Annotated[
        float,
        Query(
            ge=MIN_SCALE_FACTOR,
            le=int(MAX_SCALE_FACTOR),  # whole, so the API schema keeps saying 1000 here and not 1000.0
            allow_inf_nan=False,
            description='Scale factor: 1.5 makes one and a half times',
        ),
    ],
) -> ScaledRecipeOut:
    """Read a recipe scaled by `factor`, each sub-recipe scaled by its share, with what needs a cook's review.

    Nothing is stored. 409 if sub-recipes are nested too deep or too many to follow, or if a scaled amount
    or factor is out of range.
    """
    try:
        tree = resolution_repo.scale_recipe(conn, recipe_id, factor)
    except ScalingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return ScaledRecipeOut.from_domain(tree)


@router.put('/recipes/{recipe_id}', dependencies=[Owner], responses=NOT_FOUND | REVISION_CONFLICT)
def update_recipe(conn: Connection, data_dir: DataDir, recipe_id: str, body: RecipeReplace) -> RecipeOut:
    """Replace a recipe with the full body. A step kept by its id keeps its photos; a step left out loses them.

    409 if a sub-recipe would make it contain itself, or if another recipe takes an amount of it that
    its new yield cannot be converted to, or would read differently ("1 batch" of 2 batches, now of 24 cookies).
    With `expected_revision`, 409 `revision_changed` if the recipe was changed since: checked once the body has its
    schema's shape (types, fields), before any other check of it.
    """
    # A stale edit hears that first: fixing the body of an edit that would then conflict is wasted work.
    repo.check_revision(conn, recipe_id, body.expected_revision)
    recipe, minted = body.to_domain(recipe_id)
    saved = repo.update_recipe(
        conn,
        recipe,
        minted_ids=minted,
        expected_revision=body.expected_revision,
        keep_extra_yields='extra_yields' not in body.model_fields_set,
        keep_aliases='aliases' not in body.model_fields_set,
    )
    for stored in saved.removed_photos:  # the photos of steps left out, only now that the edit has committed
        photos.remove(data_dir, stored)
    return RecipeOut.from_domain(saved.recipe)


class RegionIn(BaseModel):
    """A recipe's region, set by the cook."""

    model_config = ConfigDict(extra='forbid')

    region: RegionKey = Field(description="'us', or 'eu' (EU and UK)")


@router.put('/recipes/{recipe_id}/region', dependencies=[Owner], responses=NOT_FOUND | REVISION_CONFLICT)
def set_recipe_region(
    conn: Connection, recipe_id: str, body: RegionIn, expected_revision: ExpectedRevision = None
) -> RecipeOut:
    """Set a recipe's region by hand (`region_inferred` false), and weigh its counted items in it again.

    Everything else is kept as stored. Confirming an inferred region is setting it to the same one.
    """
    # Read and written in one transaction: a save landing between the two would otherwise be overwritten.
    with db.transaction(conn):
        stored = repo.get_recipe(conn, recipe_id)
        recipe = replace(stored, region=body.region, region_inferred=False)
        saved = repo.update_recipe(conn, recipe, minted_ids=(), expected_revision=expected_revision)
    return RecipeOut.from_domain(saved.recipe)


# A delete that names what it was asked about: its 409 is that, or a recipe still in use.
DELETION_CONFLICT = {
    409: {
        'model': CodedMessage | ErrorMessage,
        'description': '`deletion_changed` (it would not delete what `expected_fingerprint` was read for), or in use',
    }
}
ExpectedFingerprint = Annotated[
    str | None,
    Query(
        description='Delete only what `GET .../deletion` listed when it gave this `fingerprint`; otherwise 409 '
        '`deletion_changed`, and nothing is deleted. Omitted, the delete is unconditional'
    ),
]


@router.get('/recipes/{recipe_id}/deletion', dependencies=[Owner], responses=NOT_FOUND)
def get_recipe_deletion(conn: Connection, recipe_id: str) -> RecipeDeletionOut:
    """What deleting the recipe would delete with it, or why it would be refused: to ask before deleting it."""
    return RecipeDeletionOut.from_domain(repo.deletion(conn, recipe_id))


@router.delete('/recipes/{recipe_id}', dependencies=[Owner], status_code=204, responses=NOT_FOUND | DELETION_CONFLICT)
def delete_recipe(
    conn: Connection, data_dir: DataDir, recipe_id: str, expected_fingerprint: ExpectedFingerprint = None
) -> Response:
    """Delete a recipe with its lines, steps, tag links and photos, and the import it was saved from, with its original.

    409 while it has variants, or another recipe or a variant's patch uses it as a sub-recipe; `deletion_changed` if
    it would not delete what `expected_fingerprint` was read for.
    """
    for stored in repo.delete_recipe(
        conn, recipe_id, expected_fingerprint=expected_fingerprint
    ):  # only now that the delete has committed
        if imports.is_stored_path(stored):
            imports.remove(data_dir, stored)
        else:
            photos.remove(data_dir, stored)
    return Response(status_code=204)
