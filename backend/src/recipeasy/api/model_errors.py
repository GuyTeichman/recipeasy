"""A model call's refusals and failures as coded HTTP errors: the same for reading an import and suggesting tags."""

import logging
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import Query, Request
from pydantic import BaseModel, Field

from recipeasy.api.errors import CodedError
from recipeasy.domain.extractor import DocumentRefusedError, ExtractionFailedError, Extractor, Provider
from recipeasy.repositories import imports as imports_repo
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


class BusyOut(BaseModel):
    """What holds the model, and for how long so far (#583)."""

    kind: Literal['import_reading', 'tag_suggestions', 'batch_import', 'other_process'] = Field(
        description='`import_reading`: an import is being read (`import_id`); `tag_suggestions`: tags are being '
        'suggested; `batch_import`: a batch import run on this PC; `other_process`: another program on this PC'
    )
    import_id: str | None = Field(description='The import being read, for `import_reading`')
    title: str | None = Field(
        description="That import's title as the list of imports shows it; plain text from the import, untrusted"
    )
    elapsed_s: int | None = Field(description='How many seconds it has held the model; null when that is not known')
    batch: int | None = Field(
        default=None, description='For `tag_suggestions` run in the background (#584): the batch it asks about, from 1'
    )
    batches: int | None = Field(default=None, description='Of how many batches, with `batch`')


class ExtractionRunningOut(BaseModel):
    """A 409 `extraction_running`: the model is in use, by what (`busy`, null if it let go meanwhile) and since when."""

    detail: str
    code: Literal['extraction_running']
    busy: BusyOut | None


# The most characters of an import's title a refusal names.
BUSY_TITLE_CHARS = 120


def busy_out(conn: sqlite3.Connection | None, busy: model_extraction.Busy | None) -> BusyOut | None:
    """What the 409 says holds the model; an import's title looked up when there is a connection to look in."""
    if busy is None:
        return None
    title = None
    if busy.import_id is not None and conn is not None:
        title = imports_repo.job_title(conn, busy.import_id)
    if title is not None and len(title) > BUSY_TITLE_CHARS:  # a sentence, not a page: a long file name or title is cut
        title = title[:BUSY_TITLE_CHARS].rstrip() + '…'
    return BusyOut(
        kind=busy.kind, import_id=busy.import_id, title=title, elapsed_s=busy.elapsed_s, batch=busy.batch,
        batches=busy.batches,
    )  # fmt: skip


@contextmanager
def model_call_errors(conn: sqlite3.Connection | None = None) -> Generator[None]:
    """Turn what a model call raises into a CodedError: 402 `over_budget`, 422 `over_import_cap` or
    `document_refused`, 409 `extraction_running` (with `busy`, an import's title read from `conn`), 503 `model_busy`
    (with Retry-After), 502 for the other failures."""
    try:
        yield
    except model_budget.BudgetExceededError as exc:
        raise CodedError(402, 'over_budget', str(exc)) from exc
    except model_budget.OverLimitError as exc:
        raise CodedError(422, 'over_import_cap', str(exc)) from exc
    except model_extraction.ExtractionRunningError as exc:
        busy = busy_out(conn, exc.busy)
        extra = {'busy': None if busy is None else busy.model_dump(mode='json')}
        raise CodedError(409, 'extraction_running', str(exc), extra=extra) from exc
    except DocumentRefusedError as exc:
        raise CodedError(422, 'document_refused', str(exc)) from exc
    except ExtractionFailedError as exc:
        if exc.kind == 'auth':  # the page says it plainly; whoever runs the server needs the setting
            log.warning('model call refused: %s', exc.for_server)
        status = 503 if exc.kind == 'busy' else 502
        headers = {'Retry-After': str(exc.retry_after_s)} if exc.retry_after_s is not None else None
        raise CodedError(status, _FAILURES[exc.kind], str(exc), headers=headers) from exc
