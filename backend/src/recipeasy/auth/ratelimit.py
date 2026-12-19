"""The sign-in rate limit (#47): in memory, for the one server process, keyed by username and by client address."""

import math
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

MAX_FAILURES = 5
# Failures are forgotten once a key has been quiet this long after its last failure, or after its wait ended.
WINDOW = timedelta(minutes=15)
FIRST_WAIT = timedelta(seconds=30)
MAX_WAIT = timedelta(minutes=15)


@dataclass
class _Record:
    failures: int
    last_failure: datetime
    wait: timedelta = timedelta(0)
    locked_until: datetime | None = None

    def quiet_since(self) -> datetime:
        return max(self.last_failure, self.locked_until or self.last_failure)


class SignInLimiter:
    """Counts failed sign-ins per key; past 5 in 15 minutes, each further one waits double the last, up to 15 minutes.

    A locked attempt is refused before any password is checked, so a flood of guesses costs no hashing either.
    """

    def __init__(self, clock: Callable[[], datetime], *, max_keys: int = 10_000) -> None:
        self._clock = clock
        self._max_keys = max_keys
        self._records: dict[str, _Record] = {}
        self._lock = threading.Lock()

    def retry_after(self, keys: Iterable[str]) -> int | None:
        """Whole seconds until any of `keys` may try again, or None when none is locked."""
        now = self._clock()
        with self._lock:
            waits = [
                record.locked_until - now
                for key in keys
                if (record := self._records.get(key)) is not None
                and record.locked_until is not None
                and record.locked_until > now
            ]
        return math.ceil(max(waits).total_seconds()) if waits else None

    def record_failure(self, keys: Iterable[str]) -> None:
        """Count a failed sign-in against each key, locking the ones past the limit."""
        now = self._clock()
        with self._lock:
            if len(self._records) >= self._max_keys:
                self._forget_quiet(now)
            for key in keys:
                record = self._records.get(key)
                if record is None or now - record.quiet_since() > WINDOW:
                    record = self._records[key] = _Record(failures=0, last_failure=now)
                record.failures += 1
                record.last_failure = now
                if record.failures >= MAX_FAILURES:
                    record.wait = FIRST_WAIT if record.failures == MAX_FAILURES else min(record.wait * 2, MAX_WAIT)
                    record.locked_until = now + record.wait

    def record_success(self, key: str) -> None:
        """Forget the failures of one key (the username's): its owner just proved the password."""
        with self._lock:
            self._records.pop(key, None)

    def tracked(self) -> int:
        """How many keys are remembered (for tests)."""
        with self._lock:
            return len(self._records)

    def _forget_quiet(self, now: datetime) -> None:
        for key in [key for key, record in self._records.items() if now - record.quiet_since() > WINDOW]:
            del self._records[key]
