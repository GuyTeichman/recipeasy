"""REST endpoints for a recipe's photo and its steps' photos, and what other photo endpoints share with them."""

import uuid
from pathlib import Path
from typing import Annotated, TypedDict

from fastapi import APIRouter, File, Form, Query, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from recipeasy import photos
from recipeasy.api.auth import Owner, Reader
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.errors import NOT_FOUND, TOO_LARGE, UNSUPPORTED, Responses
from recipeasy.api.recipe_fields import ExpectedRevision
from recipeasy.api.recipe_responses import REVISION_CONFLICT, RecipeOut, photo_version
from recipeasy.domain.errors import NotFoundError
from recipeasy.domain.limits import MAX_CAPTION
from recipeasy.domain.recipe import StepPhoto
from recipeasy.repositories import recipe_photos as photos_repo
from recipeasy.repositories import recipes as repo

router = APIRouter(prefix='/api', tags=['recipes'])


# Room for the multipart boundaries and part headers around the file itself.
PHOTO_MULTIPART_OVERHEAD = 64 * 1024
_PHOTO_CONTENT = {
    media_type: {'schema': {'type': 'string', 'format': 'binary'}} for media_type in photos.MEDIA_TYPES.values()
}
_PHOTO_FILE_DESCRIPTION = 'A JPEG, PNG or WebP image: at most 10 MiB, and 120 megapixels (JPEG) or 40 (PNG, WebP)'
SERVED_PHOTO: Responses = {200: {'description': 'The photo', 'content': _PHOTO_CONTENT}}
PhotoFile = Annotated[UploadFile, File(description=_PHOTO_FILE_DESCRIPTION)]


def store_upload(data_dir: Path, file: UploadFile) -> str:
    """Check, re-encode and write an uploaded image; return its stored path (413/415 if refused)."""
    # Called from sync endpoints, so it runs in the threadpool: decoding never blocks the event loop.
    data = file.file.read(photos.MAX_PHOTO_BYTES + 1)
    return photos.save(data_dir, photos.prepare(data))


# A stored photo's name is random and never reused (a replaced photo is stored under a new one), so the bytes at
# a URL carrying the current name as `v` never change: the browser keeps them a year without asking again.
# `private`: with accounts (#47) a photo goes only to a signed-in reader, so no shared cache may keep it. Any
# other URL (no `v`, or an old one after a replace) answers with today's photo, so it is fetched again each time
# and can never pin the wrong photo. The app itself only ever asks for the versioned URLs.
# The trade-off: a photo already seen stays in that browser's own cache after sign-out or a delete, as it
# largely did before under heuristic caching (FileResponse sends Last-Modified). The server still refuses it
# to anyone signed out; only that browser profile, for someone who knows the URL, could show the cached copy.
_CACHE_FOR_GOOD = 'private, max-age=31536000, immutable'
_REVALIDATE = 'private, no-cache'
PhotoVersion = Annotated[
    str | None,
    Query(description='The version the photo URL carries; only the current one may be cached for good'),
]


def serve_photo(data_dir: Path, stored: str | None, missing: str, version: str | None) -> FileResponse:
    """The stored photo as a response; NotFoundError(`missing`) if there is none or its file is gone."""
    # locate() accepts only a path the app itself wrote, so no other file in the data dir is ever served.
    path = photos.locate(data_dir, stored) if stored is not None else None
    if stored is None or path is None:
        raise NotFoundError(missing)
    current = version is not None and version == photo_version(stored)
    return FileResponse(
        path,
        media_type=photos.media_type(stored),
        headers={
            'X-Content-Type-Options': 'nosniff',
            'Content-Disposition': 'inline',
            'Cache-Control': _CACHE_FOR_GOOD if current else _REVALIDATE,
        },
    )


@router.put(
    '/recipes/{recipe_id}/photo',
    dependencies=[Owner],
    responses=NOT_FOUND | REVISION_CONFLICT | TOO_LARGE | UNSUPPORTED,
    # Refuses a larger body from its Content-Length, or while it streams in, before it is stored anywhere.
    max_body_size=photos.MAX_PHOTO_BYTES + PHOTO_MULTIPART_OVERHEAD,
)
def put_recipe_photo(
    conn: Connection, data_dir: DataDir, recipe_id: str, file: PhotoFile, expected_revision: ExpectedRevision = None
) -> RecipeOut:
    """Upload or replace a recipe's photo.

    The type is read from the content, not the file name. The image is stored upright, at most 2048 px on
    its long edge, in sRGB, with its metadata (EXIF including GPS, XMP, colour profile) stripped. 413 if too
    large, 415 if not a JPEG, PNG or WebP image.
    """
    photos_repo.get_photo(conn, recipe_id)  # an unknown recipe is a cheap 404, before the image is examined
    repo.check_revision(conn, recipe_id, expected_revision)  # and a stale one a cheap 409
    stored = store_upload(data_dir, file)
    try:
        previous = photos_repo.set_photo(conn, recipe_id, stored, expected_revision=expected_revision)
    except BaseException:
        photos.remove(data_dir, stored)  # the database never pointed at it: no orphan
        raise
    if previous is not None:
        photos.remove(data_dir, previous)  # only now that nothing refers to it
    return RecipeOut.from_domain(repo.get_recipe(conn, recipe_id))


@router.get(
    '/recipes/{recipe_id}/photo',
    dependencies=[Reader],
    response_class=FileResponse,
    responses=SERVED_PHOTO | NOT_FOUND,
)
def get_recipe_photo(conn: Connection, data_dir: DataDir, recipe_id: str, v: PhotoVersion = None) -> FileResponse:
    """Download a recipe's photo; 404 if the recipe has none. Cached for good only at its `photo_url`."""
    return serve_photo(data_dir, photos_repo.get_photo(conn, recipe_id), f'recipe {recipe_id} has no photo', v)


@router.delete(
    '/recipes/{recipe_id}/photo', dependencies=[Owner], status_code=204, responses=NOT_FOUND | REVISION_CONFLICT
)
def delete_recipe_photo(
    conn: Connection, data_dir: DataDir, recipe_id: str, expected_revision: ExpectedRevision = None
) -> Response:
    """Remove a recipe's photo; 204 also when it had none, which writes nothing (the revision stays)."""
    previous = photos_repo.set_photo(conn, recipe_id, None, expected_revision=expected_revision)
    if previous is not None:
        photos.remove(data_dir, previous)  # only now that the change has committed
    return Response(status_code=204)


# ---- step photos ----

Caption = Annotated[str | None, Field(max_length=MAX_CAPTION, description='Blank or null means no caption')]


class StepPhotoPatch(BaseModel):
    """What to change about a step photo; a field left out is kept."""

    model_config = ConfigDict(extra='forbid')

    caption: Caption = None
    position: Annotated[int | None, Field(ge=0, description="Its new place among the step's photos, from 0")] = None


class _StepPhotoChanges(TypedDict, total=False):
    """The fields of a step photo a patch changes, as `update_step_photo` takes them; one left out is kept."""

    caption: str | None
    position: int


_STEP_PHOTO = '/recipes/{recipe_id}/steps/{step_id}/photos/{photo_id}'


@router.post(
    '/recipes/{recipe_id}/steps/{step_id}/photos',
    dependencies=[Owner],
    status_code=201,
    responses=NOT_FOUND | REVISION_CONFLICT | TOO_LARGE | UNSUPPORTED,
    max_body_size=photos.MAX_PHOTO_BYTES + PHOTO_MULTIPART_OVERHEAD,
)
def add_step_photo(
    conn: Connection,
    data_dir: DataDir,
    recipe_id: str,
    step_id: str,
    file: PhotoFile,
    caption: Annotated[str | None, Form(max_length=MAX_CAPTION, description='Optional; blank means none')] = None,
    expected_revision: ExpectedRevision = None,
) -> RecipeOut:
    """Add a photo after a step's others, as a recipe photo is stored (upright, at most 2048 px, metadata stripped).

    404 if the recipe has no such step, 409 if it already has 6 photos, 413 if too large, 415 if not a JPEG,
    PNG or WebP image.
    """
    photos_repo.check_step_photo_room(conn, recipe_id, step_id)  # cheap 404/409, before the image is examined
    repo.check_revision(conn, recipe_id, expected_revision)
    stored = store_upload(data_dir, file)
    try:
        photo = StepPhoto(str(uuid.uuid4()), stored, caption)
        photos_repo.add_step_photo(conn, recipe_id, step_id, photo, expected_revision=expected_revision)
    except BaseException:
        photos.remove(data_dir, stored)  # the database never pointed at it: no orphan
        raise
    return RecipeOut.from_domain(repo.get_recipe(conn, recipe_id))


@router.get(_STEP_PHOTO, dependencies=[Reader], response_class=FileResponse, responses=SERVED_PHOTO | NOT_FOUND)
def get_step_photo(
    conn: Connection, data_dir: DataDir, recipe_id: str, step_id: str, photo_id: str, v: PhotoVersion = None
) -> FileResponse:
    """Download a step photo; 404 unless it is one of that step of that recipe. Cached for good only at its `url`."""
    stored = photos_repo.get_step_photo(conn, recipe_id, step_id, photo_id).path
    return serve_photo(data_dir, stored, f'step photo {photo_id} has no file', v)


@router.patch(_STEP_PHOTO, dependencies=[Owner], responses=NOT_FOUND | REVISION_CONFLICT)
def update_step_photo(
    conn: Connection,
    recipe_id: str,
    step_id: str,
    photo_id: str,
    body: StepPhotoPatch,
    expected_revision: ExpectedRevision = None,
) -> RecipeOut:
    """Change a step photo's caption and/or move it to `position`, shifting the step's other photos.

    422 on `position` if it is past the last photo.
    """
    changes: _StepPhotoChanges = {}
    if 'caption' in body.model_fields_set:
        changes['caption'] = body.caption
    if body.position is not None:
        changes['position'] = body.position
    photos_repo.update_step_photo(conn, recipe_id, step_id, photo_id, expected_revision=expected_revision, **changes)
    return RecipeOut.from_domain(repo.get_recipe(conn, recipe_id))


@router.delete(_STEP_PHOTO, dependencies=[Owner], status_code=204, responses=NOT_FOUND | REVISION_CONFLICT)
def delete_step_photo(
    conn: Connection,
    data_dir: DataDir,
    recipe_id: str,
    step_id: str,
    photo_id: str,
    expected_revision: ExpectedRevision = None,
) -> Response:
    """Remove a step photo and its file; the step's later photos move up one place."""
    stored = photos_repo.delete_step_photo(conn, recipe_id, step_id, photo_id, expected_revision=expected_revision)
    photos.remove(data_dir, stored)  # only now that the delete has committed
    return Response(status_code=204)
