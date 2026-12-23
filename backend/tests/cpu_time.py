"""A time limit a busy machine cannot fail: the CPU time of the test's own thread, not the clock on the wall."""

import time
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def cpu_time_under(seconds: float) -> Iterator[None]:
    """Fail if the block uses this much CPU time or more. For work that can't be counted, such as a regex backtracking:
    set `seconds` far above what linear work takes and far below what the blow-up took."""
    started = time.thread_time()
    yield
    used = time.thread_time() - started
    assert used < seconds, f'used {used:.2f} s of CPU time, limit {seconds} s'
