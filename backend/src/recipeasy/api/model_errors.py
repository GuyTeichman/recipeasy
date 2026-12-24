"""A model call's refusals and failures as coded HTTP errors: the same for reading an import and suggesting tags."""

from collections.abc import Iterator
from contextlib import contextmanager

from recipeasy.api.errors import CodedError
from recipeasy.domain.extractor import DocumentRefusedError, ExtractionFailedError
from recipeasy.services import model_budget, model_extraction

_FAILURES = {
    'unavailable': 'model_unreachable',  # differs only in what it costs: the cook tries again either way
    'unreachable': 'model_unreachable',
    'auth': 'model_auth',
    'failed': 'model_failed',
    'busy': 'model_busy',
}


@contextmanager
def model_call_errors() -> Iterator[None]:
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
        status = 503 if exc.kind == 'busy' else 502
        headers = {'Retry-After': str(exc.retry_after_s)} if exc.retry_after_s is not None else None
        raise CodedError(status, _FAILURES[exc.kind], str(exc), headers=headers) from exc
