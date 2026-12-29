"""Errors as HTTP responses: 404 not found, 409 conflict or a tree that cannot be scaled, 413/415 refused photo or
import, 422 invalid field, and 503 busy or 500 for what no route expects."""

import email.message
import logging
import math
import sqlite3
from collections.abc import Mapping
from typing import Any, Literal, overload

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, JsonValue

from recipeasy import logs
from recipeasy.domain.errors import (
    ConflictError,
    DeletionChangedError,
    IdTakenError,
    ImportChangedError,
    ImportReadingError,
    InvalidFieldError,
    NotFoundError,
    RevisionChangedError,
)
from recipeasy.domain.scaling import ScalingError
from recipeasy.imports import OriginalTooLargeError, UnsupportedOriginalError
from recipeasy.photos import ImageTooLargeError, UnsupportedImageError
from recipeasy.services.library_import import ImportTooLargeError

log = logging.getLogger(__name__)


class ErrorMessage(BaseModel):
    """A 404, 409, 413 or 415 response: one human-readable message."""

    detail: str


# A route's `responses=`, typed as FastAPI takes it: a bare dict literal would be read as dict[int, ...], which is
# not assignable to a parameter keyed by `int | str` (dict is invariant in its keys).
type Responses = dict[int | str, dict[str, Any]]

# Merge into a route's `responses=` so OpenAPI documents the statuses it can return.
NOT_FOUND: Responses = {404: {'model': ErrorMessage, 'description': 'No entity with that id'}}
CONFLICT: Responses = {
    409: {
        'model': ErrorMessage,
        'description': 'Name taken, entity in use, a cycle, or a stored row this version cannot read',
    }
}


class CodedMessage(BaseModel):
    """An error a client tells apart by its `code`, with a human-readable message."""

    detail: str
    code: str


# What a write to an import answers while a model reads it (#360).
IMPORT_READING: Responses = {
    409: {
        'model': CodedMessage | ErrorMessage,
        'description': '`import_reading`: a model is reading this import, or the one it was found in; it can be '
        'changed once the reading ends. No code: the import is saved, or another conflict',
    }
}


class CodedError(Exception):
    """An HTTP error with a machine-readable `code` beside its message, and any headers (Retry-After)."""

    def __init__(
        self,
        status: int,
        code: str,
        detail: str,
        *,
        headers: dict[str, str] | None = None,
        extra: Mapping[str, JsonValue] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status, self.code, self.detail, self.headers = status, code, detail, headers
        self.extra = extra or {}  # further fields of the body, beside `detail` and `code` (`busy`, #583)


class IdTakenOut(BaseModel):
    """A 409 for a create under an id that is already stored."""

    detail: str
    code: Literal['id_taken']


ID_TAKEN: Responses = {409: {'model': IdTakenOut, 'description': '`id_taken`: a recipe already has the proposed id'}}
TOO_LARGE: Responses = {413: {'model': ErrorMessage, 'description': 'More bytes or pixels than the limit'}}
UNSUPPORTED: Responses = {415: {'model': ErrorMessage, 'description': 'Not a readable JPEG, PNG or WebP image'}}


# Pydantic's own message for a string it cannot read as Unicode (it says this of a dict key holding a lone surrogate).
UNICODE_MSG = 'Input should be a valid string, unable to parse raw data as a unicode string'


def _encodable(text: str) -> bool:
    try:
        text.encode('utf-8')
    except UnicodeEncodeError:
        return False
    return True


def _lone_surrogates(body: JsonValue) -> list[dict[str, Any]]:
    """A `string_unicode` error for every string in a parsed JSON body holding a lone surrogate, in body order."""
    # An explicit stack, not recursion: Python's JSON parser accepts nesting deeper than the recursion limit.
    errors: list[dict[str, Any]] = []
    stack: list[tuple[JsonValue, tuple[str | int, ...]]] = [(body, ('body',))]
    while stack:
        value, loc = stack.pop()
        if isinstance(value, str):
            if not _encodable(value):
                errors.append({'type': 'string_unicode', 'loc': loc, 'msg': UNICODE_MSG, 'input': value})
        elif isinstance(value, dict):
            children: list[tuple[tuple[str | int, ...], JsonValue]] = []
            for key, item in value.items():
                if not _encodable(key):
                    # Pydantic's convention for an error in a dict key, as in `item_weights.huge.[key]`.
                    children.append(((*loc, key, '[key]'), key))
                children.append(((*loc, key), item))
            # A key's own error is a plain string, so it is reported before anything under that key.
            stack.extend((item, child_loc) for child_loc, item in reversed(children))
        elif isinstance(value, list):
            stack.extend(((item, (*loc, index)) for index, item in reversed(list(enumerate(value)))))
    return errors


def _is_json(request: Request) -> bool:
    # The same test FastAPI applies before it parses a body as JSON (a body with no content type is read as JSON too).
    content_type = request.headers.get('content-type')
    if not content_type:
        return True
    message = email.message.Message()
    message['content-type'] = content_type
    subtype = message.get_content_subtype()
    return message.get_content_maintype() == 'application' and (subtype == 'json' or subtype.endswith('+json'))


async def reject_lone_surrogates(request: Request) -> None:
    """Refuse a JSON body with a lone surrogate in any string, as a 422 on that string.

    A JSON string may escape one (`"\\ud800"`) and Python's parser accepts it, but it is not text: SQLite and the
    response encoder both fail on it, so it would be a 500. Pydantic refuses one only in a dict key, so this app-wide
    dependency checks every key and value of the body FastAPI has already parsed (Starlette caches it).
    """
    if not _is_json(request) or not await request.body():
        return
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        # Not JSON, or nested too deep to parse: the route's own body handling reports it, or the route reads no body.
        return
    if errors := _lone_surrogates(body):
        raise RequestValidationError(errors, body=body)


# A str stays a str, so a dict key made safe is still a valid key of a JSON object.
@overload
def _safe(value: str) -> str: ...
@overload
def _safe(value: JsonValue) -> JsonValue: ...
def _safe(value: JsonValue) -> JsonValue:
    """`value` with everything in it made encodable: a lone surrogate becomes the escape `\\ud800`, keys included,
    and a number that is not finite its name (`nan`, `inf`)."""
    if isinstance(value, str):
        return value if _encodable(value) else value.encode('utf-8', 'backslashreplace').decode('utf-8')
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {_safe(key): _safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_safe(item) for item in value]
    return value


def install_error_handlers(app: FastAPI) -> None:
    """Register the handlers that turn domain errors, and any other, into responses."""

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        # The path only: a query may hold what the cook searched for. The client is told nothing of the error itself.
        log.error('%s %s failed', request.method, request.url.path, exc_info=exc)
        logs.mark_logged(exc)
        detail = 'Something went wrong on the server. Its log has the details.'
        return JSONResponse(status_code=500, content={'detail': detail})

    @app.exception_handler(sqlite3.OperationalError)
    async def _database_busy(request: Request, exc: sqlite3.OperationalError) -> JSONResponse:
        # The low byte: an extended code (SQLITE_BUSY_SNAPSHOT) keeps its kind there.
        if getattr(exc, 'sqlite_errorcode', 0) & 0xFF not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise exc
        log.warning('%s %s: the database was busy: %s', request.method, request.url.path, exc)
        detail = 'Recipeasy is busy saving something else. Try again in a moment.'
        return JSONResponse(status_code=503, content={'detail': detail}, headers={'Retry-After': '1'})

    @app.exception_handler(RequestValidationError)
    async def _request_invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        # A page open since before readers could be chosen (#442) can only show a message that is one text.
        if any(error['type'] == 'missing' and error['loc'][1:] == ('reader',) for error in exc.errors()):
            old = {'detail': 'This page is older than the server: reload it, then try again', 'code': 'reader_missing'}
            return JSONResponse(status_code=422, content=old)
        # FastAPI's default handler, except that what it echoes (`input`, and `loc` for a bad key) is made encodable:
        # a lone surrogate or a NaN there made encoding the 422 fail, so the client got a 500. The rest is unchanged,
        # so `loc` and `msg` stay as they were and the web client still maps each error to its field.
        try:
            detail = _safe(jsonable_encoder(exc.errors()))
        except RecursionError:
            # An echoed input nested too deep to encode (a whole body, say) is left out; loc and msg are shallow.
            detail = _safe(
                jsonable_encoder([{k: v for k, v in error.items() if k != 'input'} for error in exc.errors()])
            )
        return JSONResponse(status_code=422, content={'detail': detail})

    @app.exception_handler(NotFoundError)
    async def _not_found(request: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={'detail': str(exc)})

    @app.exception_handler(ConflictError)
    async def _conflict(request: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(status_code=409, content={'detail': str(exc)})

    @app.exception_handler(ScalingError)
    async def _cannot_scale(request: Request, exc: ScalingError) -> JSONResponse:
        # A tree or an amount that cannot be resolved, scaled or added up: too deep, a yield it cannot convert to, a
        # number out of range. A bad scale the cook asked for is a BadScaleError, a 422 at its parameter.
        return JSONResponse(status_code=409, content={'detail': str(exc)})

    @app.exception_handler(CodedError)
    async def _coded(request: Request, exc: CodedError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status, content={'detail': exc.detail, 'code': exc.code, **exc.extra}, headers=exc.headers
        )

    @app.exception_handler(IdTakenError)
    async def _id_taken(request: Request, exc: IdTakenError) -> JSONResponse:
        return JSONResponse(status_code=409, content={'detail': str(exc), 'code': 'id_taken'})

    @app.exception_handler(ImportChangedError)
    async def _import_changed(request: Request, exc: ImportChangedError) -> JSONResponse:
        return JSONResponse(status_code=409, content={'detail': str(exc), 'code': 'import_changed'})

    @app.exception_handler(ImportReadingError)
    async def _import_reading(request: Request, exc: ImportReadingError) -> JSONResponse:
        return JSONResponse(status_code=409, content={'detail': str(exc), 'code': 'import_reading'})

    @app.exception_handler(DeletionChangedError)
    async def _deletion_changed(request: Request, exc: DeletionChangedError) -> JSONResponse:
        return JSONResponse(status_code=409, content={'detail': str(exc), 'code': 'deletion_changed'})

    @app.exception_handler(RevisionChangedError)
    async def _revision_changed(request: Request, exc: RevisionChangedError) -> JSONResponse:
        # Imported here: the recipe routes import this module for its response descriptions.
        from recipeasy.api.recipe_responses import RecipeOut

        content = {
            'detail': str(exc),
            'code': 'revision_changed',
            'current': RecipeOut.from_domain(exc.current).model_dump(mode='json'),
        }
        return JSONResponse(status_code=409, content=content)

    @app.exception_handler(ImageTooLargeError)
    @app.exception_handler(OriginalTooLargeError)
    @app.exception_handler(ImportTooLargeError)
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
