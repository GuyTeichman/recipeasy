"""Export and import of the whole library (#49): download it as a zip, or restore one into an empty library.

Plain `def` routes, so FastAPI runs them in its threadpool: zipping and unzipping never block the event loop.
"""

from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from recipeasy import db
from recipeasy.api.auth import Owner
from recipeasy.api.deps import Connection, DataDir
from recipeasy.api.errors import CONFLICT, ErrorMessage, Responses
from recipeasy.services import export, library_import

router = APIRouter(prefix='/api/export', tags=['export'])

# Room for the multipart boundaries and part headers around the file itself.
_MULTIPART_OVERHEAD = 64 * 1024
_BINARY = {'schema': {'type': 'string', 'format': 'binary'}}
_ZIP: Responses = {200: {'description': 'The export zip', 'content': {'application/zip': _BINARY}}}
_MISSING_PHOTO: Responses = {
    500: {'model': ErrorMessage, 'description': 'A photo a recipe refers to has no file in the data dir'}
}
_TOO_LARGE: Responses = {
    413: {'model': ErrorMessage, 'description': 'The file, or its recipeasy.json, is over the limit'}
}

ExportFile = Annotated[
    UploadFile,
    File(description='An export zip from this Recipeasy or an older one, at most 2 GiB'),
]


class ImportCountsOut(BaseModel):
    """What an import stored."""

    recipes: int
    variants: int
    ingredients: int
    tags: int
    photos: int


class MissingPhotosOut(BaseModel):
    """A recipe or variant whose photo files are gone, which stops an export until it is fixed."""

    recipe_id: str
    variant_id: str | None
    photo: bool = Field(description='Its own photo is gone')
    step_photos: int = Field(description='How many of its step photos are gone (always 0 for a variant)')
    text: str = Field(description='The line the refusal has for it: `"Plum tart": the photo and 2 step photos`')


class ExportCheckOut(BaseModel):
    """Whether an export can be made now."""

    missing: list[MissingPhotosOut]


@router.get('/check', dependencies=[Owner])
def check_export(conn: Connection, data_dir: DataDir) -> ExportCheckOut:
    """What would stop an export: each recipe and variant whose photo files are gone, by title (none: it can be
    made). The Settings page asks before it downloads, so a refusal is shown on the page and the zip is never held
    in the browser's memory."""
    with db.read_snapshot(conn):
        missing = export.missing_photos(conn, data_dir)
    return ExportCheckOut(
        missing=[
            MissingPhotosOut(
                recipe_id=m.recipe_id, variant_id=m.variant_id, photo=m.photo, step_photos=m.step_photos, text=str(m)
            )
            for m in missing
        ]
    )


@router.get('', dependencies=[Owner], response_class=FileResponse, responses=_ZIP | _MISSING_PHOTO)
def export_library(conn: Connection, data_dir: DataDir) -> FileResponse:
    """Download the whole library as a zip: `recipeasy.json` (every recipe, variant, ingredient, tag and setting) and
    the photos. Import drafts and originals are not included. 500 if a photo's file is missing, with a line for each
    recipe and variant whose photos are gone."""
    try:
        path = export.export_to_data_dir(conn, data_dir)
    except (export.MissingPhotoError, export.ExportTooLargeError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return FileResponse(
        path,
        media_type='application/zip',
        filename=export.export_filename(),
        # Sent once, then deleted; the start-up sweep deletes one a dropped connection leaves.
        background=BackgroundTask(path.unlink, missing_ok=True),
    )


@router.post(
    '/import',
    dependencies=[Owner],
    status_code=201,
    responses=CONFLICT | _TOO_LARGE,
    max_body_size=library_import.MAX_UPLOAD_BYTES + _MULTIPART_OVERHEAD,
)
def import_library(conn: Connection, data_dir: DataDir, file: ExportFile) -> ImportCountsOut:
    """Restore an export into this library, which must hold no recipes yet (a fresh install): its recipes, variants,
    catalogue, tags, settings and photos, with their ids. 409 if the library is not empty, 413 if the file is too
    large, 422 naming the place in the export that is invalid. A refused import changes nothing."""
    counts = library_import.import_library(conn, data_dir, file.file)
    return ImportCountsOut(**counts.__dict__)
