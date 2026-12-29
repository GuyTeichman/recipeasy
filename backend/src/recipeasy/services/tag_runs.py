"""Suggesting type tags as a background run (#584): the request answers at once, the batches go on in a thread.

The request checks what it can (a reader, type tags to suggest from, room under this month's cap), refuses while the
model is in use or another run goes on, takes the server's one extraction slot and claims the run (`queued`) with one
atomic INSERT. A thread of its own then asks about the batches one after another (`running`), holding the slot and the
file lock (`model_extraction.across_processes`) for each batch, not the whole run: between two it lets go, so an import
reading the cook starts then goes first, and the run waits for it. Each batch's suggestions are stored the moment its
reply is read, in a short transaction of their own; the run ends `done`, `stopped` or `failed` with why.

Stop: the thread looks before each batch. A call to the local model is cut off as well (`CancellableExtractor`):
nothing of that batch is kept, and it cost nothing. A call to Claude is let finish, as cutting it off would still be
charged: its paid suggestions are kept and nothing more is sent.

Failures, as the page had them: a reply that can't be used loses its batch only and is said, but two in a row end the
run; any other failure (a cap reached, the model unreachable) ends it at once, keeping what was stored. At start-up a
run left queued or running is marked failed, as interrupted (`interrupt_left_over`); so is one found going on with no
thread of this server running it (`TagRuns.reconcile`). Its suggestions stay.
"""

import logging
import sqlite3
import threading
from collections.abc import Callable, Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import cast

from recipeasy import db
from recipeasy.domain.extractor import CallCancelledError, CancellableExtractor, Extractor, text_model
from recipeasy.repositories import tag_suggestions as suggestions_repo
from recipeasy.services import model_budget, model_extraction, reading_jobs
from recipeasy.services import tag_suggestion as service
from recipeasy.services.model_extraction import Busy, ExtractionRunningError, ExtractionSlot

log = logging.getLogger(__name__)

THREAD_NAME = 'recipeasy-tag-run'
# How often a run waiting for the model (an import being read, a batch run on this PC) looks again.
WAIT_S = 1.0
# Unusable replies in a row that end a run: each one is paid for.
MAX_UNUSABLE = 2

INTERRUPTED = 'interrupted'
INTERRUPTED_TEXT = (
    'The server stopped during this run. What was suggested before it stopped is kept; ask about the rest again.'
)
UNUSABLE_TEXT = 'Stopped, as two answers in a row could not be used.'


class RunGoingOnError(Exception):
    """A run is queued or running already: only one at a time."""


class NoRunError(Exception):
    """No run was ever started."""


def slot_name(batch: int, batches: int) -> str:
    """What holds the extraction slot while a run asks about a batch (from 1), for the log and the busy message."""
    return f'{service.SLOT_NAME}, batch {batch} of {batches}'


class TagRuns:
    """The server's tag suggestion runs: at most one going on, in a thread of its own, sharing the extraction slot."""

    def __init__(self, db_path: Path, data_dir: Path, slot: ExtractionSlot) -> None:
        self._db_path, self._data_dir, self._slot = db_path, data_dir, slot
        self.wait_s = WAIT_S
        self._thread: threading.Thread | None = None
        self._run_id: str | None = None
        self._stop = threading.Event()
        self._cancel = threading.Event()
        self._closing = threading.Lock()  # one call's client, to close on stop
        # Held from a claim until its thread runs, and by reconcile from its look to its mark: a run just claimed is
        # never taken for one left going on with nothing running it.
        self._claiming = threading.Lock()
        # Set once the server stops: a run it ends is interrupted, not stopped by the cook.
        self._shutting_down = threading.Event()
        self._close_call: Callable[[], None] | None = None
        # What the run waits for, when the model is in use by something else between two batches; read by GET /run.
        self.waiting: Busy | None = None

    # ---- the request's side ----

    def start(
        self,
        conn: sqlite3.Connection,
        extractor: Extractor,
        batches: Sequence[Sequence[str]],
        *,
        budget: model_budget.Budget,
    ) -> suggestions_repo.Run:
        """Claim a run over `batches` and start it; the run as it is now (queued, or already further).

        Refused at once, nothing claimed or sent: RunGoingOnError, ExtractionRunningError while the model is in use,
        and as `tag_suggestion.check_run` says (NoTypeTagsError, `model_budget.BudgetExceededError`).
        """
        latest = self.reconcile(conn)
        if latest is not None and latest.going_on:
            raise RunGoingOnError('type tags are being suggested already')
        service.check_run(conn, extractor, budget, batches[0])
        if not self._slot.take(slot_name(1, len(batches)), kind='tag_suggestions', batch=(1, len(batches))):
            raise ExtractionRunningError(busy=self._slot.holder())
        started = False  # once the thread runs, it gives the slot back
        try:
            with self._claiming:
                run_id = suggestions_repo.claim_run(conn, extractor.provider, text_model(extractor), batches)
                if run_id is None:
                    raise RunGoingOnError('type tags are being suggested already')
                stop, cancel = threading.Event(), threading.Event()
                thread = threading.Thread(
                    target=self._run, args=(run_id, extractor, [list(b) for b in batches], budget, stop, cancel),
                    name=THREAD_NAME, daemon=True,
                )  # fmt: skip
                self._thread, self._run_id, self._stop, self._cancel, self.waiting = thread, run_id, stop, cancel, None
                try:
                    thread.start()
                except BaseException:
                    log.exception('tag run %s could not be started', run_id)
                    self._thread = self._run_id = None
                    suggestions_repo.end_run(conn, run_id, 'failed', code='failed', error=reading_jobs.FAILED_TEXT)
                    raise
                started = True
        finally:
            if not started:
                self._slot.give_back()
        return suggestions_repo.get_run(conn, run_id)

    def latest(self, conn: sqlite3.Connection) -> suggestions_repo.Run | None:
        """The run started last, marked interrupted first if it is said to go on with nothing running it."""
        return self.reconcile(conn)

    def request_stop(self, conn: sqlite3.Connection) -> suggestions_repo.Run:
        """Ask the run going on to stop: before its next batch, and a local model's call at once. The run as it is
        now; NoRunError if there was never one. A run that has ended is left as it is."""
        run = self.reconcile(conn)
        if run is None:
            raise NoRunError('no type tags were ever suggested in a run')
        if run.going_on:
            suggestions_repo.request_stop(conn, run.id)
            if self._run_id == run.id:
                self._stop_now()
            run = suggestions_repo.get_run(conn, run.id)
        return run

    def _stop_now(self) -> None:
        self._stop.set()
        self._cancel.set()
        with self._closing:
            close = self._close_call
        if close is not None:
            try:
                close()  # a call still waiting for its answer to begin ends here
            except Exception:  # noqa: BLE001 - the event stops it all the same, at its next look
                log.exception('a stopped call to the model could not be closed')

    def reconcile(self, conn: sqlite3.Connection) -> suggestions_repo.Run | None:
        """The latest run, marked failed as interrupted first if it is said to go on but no thread of this server runs
        it (its end could not be written, or the server stopped mid-run)."""
        with self._claiming:  # not between a claim and its thread's start
            run = suggestions_repo.latest_run(conn)
            if run is None or not run.going_on or self.running(run.id):
                return run
            log.warning('tag run %s was left going on with nothing running it; marked as interrupted', run.id)
            suggestions_repo.end_run(conn, run.id, 'failed', code=INTERRUPTED, error=INTERRUPTED_TEXT)
        return suggestions_repo.get_run(conn, run.id)

    def running(self, run_id: str) -> bool:
        """Whether a thread of this server runs `run_id` now."""
        thread = self._thread
        return self._run_id == run_id and thread is not None and thread.is_alive()

    def wait(self, timeout: float | None = None) -> bool:
        """Wait for the run started last; True once none is running."""
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()

    def ask_to_stop(self) -> None:
        """At shutdown, first: the run going on starts no batch more, and a local model's call ends now; it ends
        failed, as interrupted, not as stopped by the cook."""
        self._shutting_down.set()
        if self._thread is not None:
            self._stop_now()

    def stop(self, timeout: float = reading_jobs.STOP_WAIT_S) -> None:
        """At shutdown: stop the run, wait up to `timeout` for it, then mark it failed as interrupted. A Claude call
        still going is not waited for past that; its reservation is settled at start-up if it never comes back."""
        thread, run_id = self._thread, self._run_id
        self._shutting_down.set()
        if thread is None or run_id is None:
            return
        self._stop_now()
        if self.wait(timeout):
            return
        log.warning('tag run %s: still going at shutdown; marked as interrupted', run_id)
        conn = db.connect(self._db_path)
        try:
            suggestions_repo.request_stop(conn, run_id)
            suggestions_repo.end_run(conn, run_id, 'failed', code=INTERRUPTED, error=INTERRUPTED_TEXT)
        finally:
            conn.close()

    # ---- the thread's side ----

    def _run(
        self,
        run_id: str,
        extractor: Extractor,
        batches: list[list[str]],
        budget: model_budget.Budget,
        stop: threading.Event,
        cancel: threading.Event,
    ) -> None:
        conn: sqlite3.Connection | None = None
        holding = True  # the request took the slot for the first batch
        try:
            conn = db.connect(self._db_path)
            if not suggestions_repo.start_run(conn, run_id):
                return  # marked interrupted before it began
            holding = False  # from here `_hold` has the slot, and gives it back
            self._batches(conn, run_id, extractor, batches, budget, stop, cancel)
        except Exception:  # noqa: BLE001 - a thread's error goes nowhere but the log; the run is ended below
            log.exception('tag run %s could not run', run_id)
            if conn is not None:
                _end(conn, run_id, 'failed', code='failed', error=reading_jobs.FAILED_TEXT)
        finally:
            if holding:
                self._slot.give_back()
            self.waiting = None
            if conn is not None:
                conn.close()

    def _batches(
        self,
        conn: sqlite3.Connection,
        run_id: str,
        extractor: Extractor,
        batches: list[list[str]],
        budget: model_budget.Budget,
        stop: threading.Event,
        cancel: threading.Event,
    ) -> None:
        """Ask about each batch in turn and end the run; the slot is taken for the first batch already."""
        unusable = 0  # in a row
        total = len(batches)
        for n, recipe_ids in enumerate(batches, start=1):
            held = self._hold(n, total, stop, taken=n == 1)
            if held is None or stop.is_set():
                if held is not None:
                    held.close()
                self._end_stopped(conn, run_id)
                return
            with held:
                call = self._call(extractor, cancel)
                try:
                    found = service.ask(conn, recipe_ids, call, budget=budget, waiting=False)
                except CallCancelledError:
                    log.info('tag run %s: batch %d of %d was stopped mid-call; nothing of it is kept', run_id, n, total)
                    self._end_stopped(conn, run_id)
                    return
                except service.UnusableReplyError as exc:
                    suggestions_repo.batch_unusable(conn, run_id, str(exc))
                    unusable += 1
                    if unusable == MAX_UNUSABLE and n < total:
                        _end(conn, run_id, 'failed', code='unusable_replies', error=UNUSABLE_TEXT)
                        return
                    continue
                except service.NoTypeTagsError as exc:
                    _end(conn, run_id, 'failed', code='no_type_tags', error=str(exc))
                    return
                except Exception as exc:  # noqa: BLE001 - every failure is the run's, for the cook to see
                    code, message = reading_jobs.failure_of(exc)
                    _end(conn, run_id, 'failed', code=code, error=message)
                    return
                finally:
                    self._done_with(call, extractor)
                unusable = 0
                stored = [suggestions_repo.Found(s.recipe.id, s.recipe.revision, s.tag_ids) for s in found.suggestions]
                suggestions_repo.store_batch(conn, run_id, stored, skipped=len(found.skipped))
        _end(conn, run_id, 'done')

    def _end_stopped(self, conn: sqlite3.Connection, run_id: str) -> None:
        """End a run that was told to stop: by the cook, stopped; by the server stopping, interrupted."""
        if self._shutting_down.is_set():
            _end(conn, run_id, 'failed', code=INTERRUPTED, error=INTERRUPTED_TEXT)
        else:
            _end(conn, run_id, 'stopped')

    def _hold(self, n: int, total: int, stop: threading.Event, *, taken: bool) -> ExitStack | None:
        """Hold the model for batch `n`: the slot, then the file lock across processes. While something else has it,
        wait for it (said in `waiting`), looking again every `wait_s`; None once a stop is asked for meanwhile.
        `taken`: the slot is this run's already, from the request."""
        while True:
            if stop.is_set():
                if taken:
                    self._slot.give_back()
                return None
            if taken or self._slot.take(slot_name(n, total), kind='tag_suggestions', batch=(n, total)):
                taken = False
                held = ExitStack()
                held.callback(self._slot.give_back)
                try:
                    held.enter_context(model_extraction.across_processes(self._data_dir, program=self._slot.program))
                except ExtractionRunningError as exc:
                    held.close()
                    self.waiting = exc.busy
                except BaseException:
                    held.close()
                    raise
                else:
                    self.waiting = None
                    return held
            else:
                self.waiting = self._slot.holder()
            stop.wait(self.wait_s)

    def _call(self, extractor: Extractor, cancel: threading.Event) -> Extractor:
        """The extractor for one batch's call: a local model's own copy, which a stop cuts off; else as it is."""
        cancellable = getattr(extractor, 'cancellable', None)
        if cancellable is None:
            return extractor
        call: CancellableExtractor = cancellable(cancel)
        with self._closing:
            self._close_call = call.close
        if cancel.is_set():  # stopped as it was made: it would not be closed
            call.close()
        return call

    def _done_with(self, call: Extractor, extractor: Extractor) -> None:
        with self._closing:
            self._close_call = None
        if call is not extractor:  # a copy for this call alone: its client goes with it
            try:
                cast(CancellableExtractor, call).close()  # a copy is made only by `cancellable`
            except Exception:  # noqa: BLE001 - only the copy's own client
                log.exception("a call's own client could not be closed")


def _end(
    conn: sqlite3.Connection, run_id: str, state: suggestions_repo.RunState, *, code: str | None = None,
    error: str | None = None,
) -> None:  # fmt: skip
    """End the run, trying once more if the write fails; if both fail it is left going on, for `reconcile`."""
    for attempt in (1, 2):
        try:
            suggestions_repo.end_run(conn, run_id, state, code=code, error=error)
            return
        except Exception:  # noqa: BLE001 - logged; the second try, or reconcile, ends it
            log.exception('tag run %s: its end could not be stored (try %d of 2)', run_id, attempt)


def interrupt_left_over(conn: sqlite3.Connection) -> int:
    """At start-up: mark the runs a stop or a crash left queued or running failed, as interrupted; how many."""
    return suggestions_repo.interrupt_runs(conn, INTERRUPTED, INTERRUPTED_TEXT)
