"""Export and import of the whole library (#49): download it as a zip, or restore one into an empty library.

Plain `def` routes, so FastAPI runs them in its threadpool: zipping and unzipping never block the event loop.
"""

from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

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


@router.get('', dependencies=[Owner], response_class=FileResponse, responses=_ZIP | _MISSING_PHOTO)
def export_library(conn: Connection, data_dir: DataDir) -> FileResponse:
    """Download the whole library as a zip: `recipeasy.json` (every recipe, variant, ingredient, tag and setting) and
    the photos. Import drafts and originals are not included. 500, naming it, if a photo's file is missing."""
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
