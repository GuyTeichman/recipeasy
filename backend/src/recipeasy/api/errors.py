"""Domain errors as HTTP responses: 404 not found, 409 conflict, 413/415 refused photo or import, 422 invalid field."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from recipeasy.domain.errors import ConflictError, InvalidFieldError, NotFoundError
from recipeasy.imports import OriginalTooLargeError, UnsupportedOriginalError
from recipeasy.photos import ImageTooLargeError, UnsupportedImageError


class ErrorMessage(BaseModel):
    """A 404, 409, 413 or 415 response: one human-readable message."""

    detail: str


# Merge into a route's `responses=` so OpenAPI documents the statuses it can return.
NOT_FOUND = {404: {'model': ErrorMessage, 'description': 'No entity with that id'}}
CONFLICT = {
    409: {
        'model': ErrorMessage,
        'description': 'Name taken, entity in use, a cycle, or a stored row this version cannot read',
    }
}
TOO_LARGE = {413: {'model': ErrorMessage, 'description': 'More bytes or pixels than the limit'}}
UNSUPPORTED = {415: {'model': ErrorMessage, 'description': 'Not a readable JPEG, PNG or WebP image'}}


def install_error_handlers(app: FastAPI) -> None:
    """Register the handlers that turn domain errors into responses."""

    @app.exception_handler(NotFoundError)
    async def _not_found(request: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={'detail': str(exc)})

    @app.exception_handler(ConflictError)
    async def _conflict(request: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(status_code=409, content={'detail': str(exc)})

    @app.exception_handler(ImageTooLargeError)
    @app.exception_handler(OriginalTooLargeError)
    async def _too_large(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=413, content={'detail': str(exc)})

    @app.exception_handler(UnsupportedImageError)
    @app.exception_handler(UnsupportedOriginalError)
    async def _unsupported(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=415, content={'detail': str(exc)})

    @app.exception_handler(InvalidFieldError)
    async def _invalid(request: Request, exc: InvalidFieldError) -> JSONResponse:
        # Same shape as FastAPI's own validation errors, so a client handles both alike.
        error = {'type': 'value_error', 'loc': ['body', *exc.loc], 'msg': exc.message}
        return JSONResponse(status_code=422, content={'detail': [error]})
