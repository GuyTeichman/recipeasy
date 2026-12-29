"""A model's reading of an import as a background job (#360): the request answers at once, the reading goes on.

The request checks what it can at once (the import may be read, the reader is there, no other reading runs), takes
the server's one extraction slot and claims the import's reading (`queued`) with one atomic UPDATE; a thread of its
own then holds the slot and the file lock (`model_extraction.one_at_a_time`) and reads it (`running`), and ends it
`done` in the transaction that stores what it read, or `failed` with why. While it is queued or running the import
can't be edited, saved or discarded (`ImportReadingError`, 409 `import_reading`).

No transaction is held across the model call or the file work: each write (the claim, each reply kept the moment it
arrives, the drafts, the end) is short, so a request's write waits at most for one of them (busy_timeout).

A reply is kept on the import before it is parsed: "Try again" after a failure past that point reads it again, with
no second charge. At start-up a reading left queued or running is marked failed, as interrupted, and a stop waits
briefly for one (`STOP_WAIT_S`) before marking it so. One found going on with no thread of this server reading it (its
end could not be written) is marked so when it is looked at (`ReadingJobs.reconcile`).
"""

import logging
import sqlite3
import threading
from pathlib import Path

from recipeasy import db
from recipeasy.domain.errors import ConflictError, NotFoundError, UnreadableError
from recipeasy.domain.extractor import DocumentRefusedError, ExtractionFailedError, Extractor
from recipeasy.repositories import imports as imports_repo
from recipeasy.services import model_budget, model_extraction

log = logging.getLogger(__name__)

# How long stopping the server waits for a reading to end before marking it failed (main.py lines the waits up).
STOP_WAIT_S = 20

INTERRUPTED = 'interrupted'
INTERRUPTED_TEXT = 'The server stopped while the model was reading this import. Try again.'
FAILED_TEXT = 'The reading failed on the server; its log has the details. Try again.'

_FAILURES = {
    'unavailable': 'model_unreachable',  # as api.model_errors names them
    'unreachable': 'model_unreachable',
    'auth': 'model_auth',
    'failed': 'model_failed',
    'busy': 'model_busy',
}


class NotFailedError(ConflictError):
    """Only a reading that failed is tried again; this one did not (none ran, it goes on, or it ended well)."""


def failure_of(exc: BaseException) -> tuple[str, str]:
    """The code and the plain words a failed reading keeps, as the request would have answered them."""
    message = str(exc)
    match exc:
        case model_budget.BudgetExceededError():
            return 'over_budget', message
        case model_budget.OverLimitError():
            return 'over_import_cap', message
        case model_extraction.ExtractionRunningError():
            return 'extraction_running', message
        case DocumentRefusedError():
            return 'document_refused', message
        case ExtractionFailedError():
            if exc.kind == 'auth':  # the page says it plainly; whoever runs the server needs the setting
                log.warning('model call refused: %s', exc.for_server)
            return _FAILURES.get(exc.kind, 'model_failed'), message
        case model_extraction.HasDraftError():
            return 'has_draft', message
        case model_extraction.SiblingError():
            return 'is_sibling', message
        case model_extraction.ChangedError():
            return 'changed', message
        case UnreadableError():
            return 'newer_draft', message
        case NotFoundError():
            return 'not_found', message
        case ConflictError():
            return 'conflict', message
        case _:
            pass  # one no request answers in its own words: logged and answered below
    log.error('a reading failed', exc_info=exc)
    return 'failed', FAILED_TEXT


class ReadingJobs:
    """The server's background readings: at most one at a time (the extraction slot), each in a thread of its own."""

    def __init__(self, db_path: Path, data_dir: Path, slot: model_extraction.ExtractionSlot) -> None:
        self._db_path, self._data_dir, self._slot = db_path, data_dir, slot
        self._thread: threading.Thread | None = None
        self._job_id: str | None = None

    def start(
        self,
        conn: sqlite3.Connection,
        job_id: str,
        extractor: Extractor,
        *,
        replace: bool,
        budget: model_budget.Budget | None,
        retry: bool = False,
    ) -> imports_repo.Reading:
        """Claim the import's reading and start it; the reading as it is now (queued, or already further).

        Refused at once, nothing claimed: NotFoundError, ConflictError (saved), SiblingError, UnreadableError,
        HasDraftError as `model_extraction.check_readable` says; ExtractionRunningError while any reading runs on this
        server, or this import's; NotFailedError to `retry` one that did not fail.
        """
        self.reconcile(conn, job_id)
        job = imports_repo.get_job(conn, job_id)
        if retry and job.reading.state != 'failed':
            raise NotFailedError(f'the last reading of import {job_id} did not fail; there is nothing to try again')
        model_extraction.check_readable(job, replace=replace)
        if not self._slot.take(job_id):
            raise model_extraction.ExtractionRunningError(busy=self._slot.holder())
        started = False  # once the thread runs, it gives the slot back
        try:
            if not imports_repo.claim_reading(conn, job_id, extractor.provider, replace=replace, retry=retry):
                if retry:
                    raise NotFailedError(f'the last reading of import {job_id} did not fail; nothing to try again')
                raise model_extraction.ExtractionRunningError(
                    'this import is being read already', model_extraction.Busy('import_reading', job_id)
                )
            self._slot.reading = True  # its state says from now on whether it goes on (`busy_with`)
            thread = threading.Thread(
                target=self._run, args=(job_id, extractor, replace, budget), name='recipeasy-reading', daemon=True
            )
            self._thread, self._job_id = thread, job_id
            try:
                thread.start()
            except BaseException:
                log.exception('import %s: its reading could not be started', job_id)
                self._thread = self._job_id = None
                imports_repo.fail_reading(conn, job_id, 'failed', FAILED_TEXT)  # the claim undone: tried again
                raise
            started = True
        finally:
            if not started:
                self._slot.give_back()
        return imports_repo.get_reading(conn, job_id)

    def _run(self, job_id: str, extractor: Extractor, replace: bool, budget: model_budget.Budget | None) -> None:
        conn: sqlite3.Connection | None = None
        try:
            # Inside the try: whatever fails, the slot is given back; a reading left queued is ended by `reconcile`.
            conn = db.connect(self._db_path)
            try:
                with model_extraction.across_processes(self._data_dir):
                    if not imports_repo.start_reading(conn, job_id):
                        return  # stopped before it began, or the import is gone
                    kept = model_extraction.KeptReplies(conn, job_id)
                    model_extraction.read_held(
                        conn, self._data_dir, job_id, extractor, replace=replace, budget=budget, kept=kept
                    )
            except imports_repo.ReadingStoppedError:
                log.info('import %s: its reading was stopped; what it read is not stored', job_id)
            except Exception as exc:  # noqa: BLE001 - every failure is the reading's, for the cook to see
                code, message = failure_of(exc)
                _fail(conn, job_id, code, message)
            except BaseException:
                _fail(conn, job_id, INTERRUPTED, INTERRUPTED_TEXT)
                raise
        except Exception:  # noqa: BLE001 - a thread's error goes nowhere but the log
            log.exception('import %s: its reading could not run', job_id)
        finally:
            if conn is not None:
                conn.close()
            self._slot.give_back()

    def reconcile(self, conn: sqlite3.Connection, job_id: str) -> imports_repo.Reading:
        """The import's reading, marked failed as interrupted first if it is said to go on but no thread of this server
        reads it (its end could not be written, or its thread never ran). NotFoundError if there is no such import.

        Only this server claims a reading, holding the extraction slot for it from before the claim until its end is
        written, so one going on while the slot is not this import's has ended."""
        reading = imports_repo.get_reading(conn, job_id)
        if not reading.going_on or self._slot.job_id == job_id:
            return reading
        log.warning('import %s: its reading was left going on with nothing reading it; marked as interrupted', job_id)
        imports_repo.fail_reading(conn, job_id, INTERRUPTED, INTERRUPTED_TEXT)
        return imports_repo.get_reading(conn, job_id)

    def wait(self, timeout: float | None = None) -> bool:
        """Wait for the reading started last; True once none is running."""
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    def stop(self, timeout: float = STOP_WAIT_S) -> None:
        """Wait up to `timeout` for a reading in progress, then mark it failed as interrupted: what it reads later is
        not stored. Its reservation stays, settled at start-up (`settle_abandoned`) if its call never comes back."""
        if self.wait(timeout) or self._job_id is None:
            return
        log.warning('import %s: still being read at shutdown; marked as interrupted', self._job_id)
        conn = db.connect(self._db_path)
        try:
            imports_repo.fail_reading(conn, self._job_id, INTERRUPTED, INTERRUPTED_TEXT)
        finally:
            conn.close()


def _fail(conn: sqlite3.Connection, job_id: str, code: str, message: str) -> None:
    """Mark the reading failed, trying once more if the write fails (the database busy, say); if both fail it is left
    going on, for `ReadingJobs.reconcile` to end when it is next looked at."""
    for attempt in (1, 2):
        try:
            imports_repo.fail_reading(conn, job_id, code, message)
            return
        except Exception:  # noqa: BLE001 - logged; the second try, or reconcile, ends it
            log.exception('import %s: its failed reading could not be marked so (try %d of 2)', job_id, attempt)


def interrupt_left_over(conn: sqlite3.Connection) -> int:
    """At start-up: mark the readings a stop or a crash left queued or running failed, as interrupted; how many."""
    return imports_repo.interrupt_readings(conn, INTERRUPTED, INTERRUPTED_TEXT)
