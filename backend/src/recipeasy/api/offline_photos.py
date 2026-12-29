"""The list of every photo of the library, for a device that keeps them all offline (#412).

A device that keeps every photo asks for this list on each refresh: it downloads the URLs it lacks and deletes the
ones no longer listed. Each URL is the one the views link, byte for byte, so the cache keys match; a replaced photo
has a new URL, so the bytes at a listed URL never change. The sizes give the total before the cook turns it on.
"""

import hashlib
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Response
from pydantic import BaseModel, Field

from recipeasy import photos
from recipeasy.api.auth import Reader
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.recipe_responses import recipe_photo_url, step_photo_url
from recipeasy.api.variants import variant_photo_url
from recipeasy.repositories import recipe_photos as photos_repo
from recipeasy.repositories.recipe_photos import LibraryPhoto

router = APIRouter(prefix='/api', tags=['recipes'])

# Asked again on every refresh (no-cache), answered 304 while unchanged; never kept by a shared cache (private).
_REVALIDATE = 'private, no-cache'


class OfflinePhotoOut(BaseModel):
    """One photo of the library: where to GET it and how large it is."""

    url: str = Field(description="Where to GET it: the same URL the recipe's views link, versioned by its stored file")
    bytes: int = Field(description='The size of the stored file, as the URL serves it')
    kind: Literal['dish', 'step'] = Field(description="'dish': a recipe's or a variant's own photo; 'step': a step's")
    recipe_id: str = Field(description="The recipe it belongs to; a variant's photo belongs to its base")
    recipe_updated_at: str = Field(
        description='When that recipe or one of its variants last changed, to fetch the newest first'
    )


class OfflinePhotosOut(BaseModel):
    """Every recipe, variant and step photo of the library; an import's photos are never listed."""

    photos: list[OfflinePhotoOut] = Field(
        description="The recipe changed last first; within a recipe its own photo, its variants' photos, then its "
        "steps' photos in order. A photo whose file is gone is left out"
    )
    total_bytes: int = Field(description='The sum of the sizes')


@router.get(
    '/photos',
    dependencies=[Reader],
    response_model=OfflinePhotosOut,
    responses={304: {'description': 'Unchanged since the list whose ETag was sent in If-None-Match'}},
)
def list_offline_photos(
    conn: Connection,
    data_dir: DataDir,
    if_none_match: Annotated[str | None, Header(description='The ETag of the list already held')] = None,
) -> Response:
    """List every photo of the library with its size, for keeping them all offline.

    Carries an ETag; sent back in If-None-Match while nothing changed, the answer is an empty 304.
    """
    listed = [entry for photo in photos_repo.library_photos(conn) if (entry := _entry(data_dir, photo)) is not None]
    body = OfflinePhotosOut(photos=listed, total_bytes=sum(entry.bytes for entry in listed)).model_dump_json()
    # The body itself is hashed, so any change to it (a photo added, replaced, gone, or a recipe changed) is a new tag.
    etag = f'"{hashlib.sha256(body.encode()).hexdigest()[:32]}"'
    headers = {'ETag': etag, 'Cache-Control': _REVALIDATE}
    if if_none_match is not None and _matches(if_none_match, etag):
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type='application/json', headers=headers)


def _entry(data_dir: Path, photo: LibraryPhoto) -> OfflinePhotoOut | None:
    """The photo as listed, or None if its file is gone."""
    # Only a path the app itself wrote is ever read, as when the photo is served.
    if not photos.is_stored_path(photo.path):
        return None
    try:
        size = (data_dir / photo.path).stat().st_size
    except FileNotFoundError:
        return None
    if photo.step_id is not None and photo.photo_id is not None:
        url = step_photo_url(photo.recipe_id, photo.step_id, photo.photo_id, photo.path)
    elif photo.variant_id is not None:
        url = variant_photo_url(photo.recipe_id, photo.variant_id, photo.path)
    else:
        url = recipe_photo_url(photo.recipe_id, photo.path)
    return OfflinePhotoOut(
        url=url, bytes=size, kind=photo.kind, recipe_id=photo.recipe_id, recipe_updated_at=photo.recipe_updated_at
    )


def _matches(if_none_match: str, etag: str) -> bool:
    """Whether If-None-Match names this ETag (weakly compared, as RFC 9110 says for it) or is `*`."""
    tags = [tag.strip().removeprefix('W/') for tag in if_none_match.split(',')]
    return '*' in tags or etag in tags
