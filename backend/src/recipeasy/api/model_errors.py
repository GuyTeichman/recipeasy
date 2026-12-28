"""A model call's refusals and failures as coded HTTP errors: the same for reading an import and suggesting tags."""

import logging
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from typing import Annotated

from fastapi import Query, Request

from recipeasy.api.errors import CodedError
from recipeasy.domain.extractor import DocumentRefusedError, ExtractionFailedError, Extractor, Provider
from recipeasy.services import model_budget, model_extraction

log = logging.getLogger(__name__)

_FAILURES = {
    'unavailable': 'model_unreachable',  # differs only in what it costs: the cook tries again either way
    'unreachable': 'model_unreachable',
    'auth': 'model_auth',
    'failed': 'model_failed',
    'busy': 'model_busy',
}

ReaderChoice = Annotated[
    Provider | None, Query(description='The reader to use (`GET /api/readers`); the default one if left out')
]
# For what sends something, and may be paid: the one the cook was shown, never the default of the moment.
ReaderNamed = Annotated[Provider, Query(description='The reader to use (`GET /api/readers`), as the cook was told')]


def reader_for(request: Request, conn: sqlite3.Connection, provider: Provider | None) -> Extractor:
    """The reader asked for (#442), or the default one for None; 503 `extraction_off` when there is none, 502
    `model_failed` when it is not set up. Never another than the one asked for."""
    with model_call_errors():
        extractor = request.app.state.readers.get(conn, provider)
    if extractor is None:
        raise CodedError(503, 'extraction_off', 'Model extraction is off: set RECIPEASY_EXTRACT_PROVIDER to turn it on')
    return extractor


@contextmanager
def model_call_errors() -> Generator[None]:
    """Turn what a model call raises into a CodedError: 402 `over_budget`, 422 `over_import_cap` or
    `document_refused`, 409 `extraction_running`, 503 `model_busy` (with Retry-After), 502 for the other failures."""
    try:
        yield
    except model_budget.BudgetExceededError as exc:
        raise CodedError(402, 'over_budget', str(exc)) from exc
    except model_budget.OverLimitError as exc:
        raise CodedError(422, 'over_import_cap', str(exc)) from exc
    except model_extraction.ExtractionRunningError as exc:
        raise CodedError(409, 'extraction_running', str(exc)) from exc
    except DocumentRefusedError as exc:
        raise CodedError(422, 'document_refused', str(exc)) from exc
    except ExtractionFailedError as exc:
        if exc.kind == 'auth':  # the page says it plainly; whoever runs the server needs the setting
            log.warning('model call refused: %s', exc.for_server)
        status = 503 if exc.kind == 'busy' else 502
        headers = {'Retry-After': str(exc.retry_after_s)} if exc.retry_after_s is not None else None
        raise CodedError(status, _FAILURES[exc.kind], str(exc), headers=headers) from exc
