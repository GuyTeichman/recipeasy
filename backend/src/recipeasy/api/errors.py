"""Domain errors as HTTP responses: 404 not found, 409 conflict, 422 invalid field."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from recipeasy.domain.errors import ConflictError, InvalidFieldError, NotFoundError


class ErrorMessage(BaseModel):
    """A 404 or 409 response: one human-readable message."""

    detail: str


# Merge into a route's `responses=` so OpenAPI documents the statuses it can return.
NOT_FOUND = {404: {'model': ErrorMessage, 'description': 'No entity with that id'}}
CONFLICT = {409: {'model': ErrorMessage, 'description': 'Name taken, entity in use, or a cycle'}}


def install_error_handlers(app: FastAPI) -> None:
    """Register the handlers that turn domain errors into responses."""

    @app.exception_handler(NotFoundError)
    async def _not_found(request: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={'detail': str(exc)})

    @app.exception_handler(ConflictError)
    async def _conflict(request: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(status_code=409, content={'detail': str(exc)})

    @app.exception_handler(InvalidFieldError)
    async def _invalid(request: Request, exc: InvalidFieldError) -> JSONResponse:
        # Same shape as FastAPI's own validation errors, so a client handles both alike.
        error = {'type': 'value_error', 'loc': ['body', *exc.loc], 'msg': exc.message}
        return JSONResponse(status_code=422, content={'detail': [error]})
