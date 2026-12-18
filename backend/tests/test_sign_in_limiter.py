"""The sign-in rate limit (#47): 5 failures in 15 minutes, then a wait that doubles, up to 15 minutes."""

from datetime import UTC, datetime, timedelta

from recipeasy.auth.ratelimit import SignInLimiter

START = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


def fail(limiter: SignInLimiter, times: int, keys=('user:dana', 'ip:10.0.0.7')) -> None:
    for _ in range(times):
        assert limiter.retry_after(keys) is None
        limiter.record_failure(keys)


def test_five_failures_are_allowed_and_the_sixth_attempt_waits_30_seconds():
    clock = Clock()
    limiter = SignInLimiter(clock)
    fail(limiter, 5)
    assert limiter.retry_after(('user:dana', 'ip:10.0.0.7')) == 30
    clock.advance(seconds=29)
    assert limiter.retry_after(('user:dana',)) == 1
    clock.advance(seconds=1)
    assert limiter.retry_after(('user:dana', 'ip:10.0.0.7')) is None


def test_each_further_failure_doubles_the_wait_up_to_15_minutes():
    clock = Clock()
    limiter = SignInLimiter(clock)
    fail(limiter, 5)
    waits = []
    for _ in range(7):
        wait = limiter.retry_after(('user:dana',))
        waits.append(wait)
        clock.advance(seconds=wait)
        fail(limiter, 1)
    assert waits == [30, 60, 120, 240, 480, 900, 900]


def test_either_key_alone_locks_the_attempt():
    # Many names tried from one address are limited by the address; one name tried from many, by the name.
    limiter = SignInLimiter(Clock())
    for name in ('a', 'b', 'c', 'd', 'e'):
        fail(limiter, 1, keys=(f'user:{name}', 'ip:10.0.0.7'))
    assert limiter.retry_after(('user:f', 'ip:10.0.0.7')) == 30
    assert limiter.retry_after(('user:f', 'ip:10.0.0.8')) is None


def test_failures_are_forgotten_after_15_quiet_minutes():
    clock = Clock()
    limiter = SignInLimiter(clock)
    fail(limiter, 4)
    clock.advance(minutes=15, seconds=1)
    fail(limiter, 4)  # a fresh count: four more pass
    assert limiter.retry_after(('user:dana',)) is None


def test_the_quiet_15_minutes_start_when_a_wait_ends_not_at_the_failure():
    clock = Clock()
    limiter = SignInLimiter(clock)
    fail(limiter, 5)
    for _ in range(5):
        clock.advance(seconds=limiter.retry_after(('user:dana',)))
        fail(limiter, 1)
    assert limiter.retry_after(('user:dana',)) == 900  # the cap
    clock.advance(minutes=15, seconds=1)  # the wait is over, but not 15 quiet minutes after it
    fail(limiter, 1)
    assert limiter.retry_after(('user:dana',)) == 900


def test_a_success_clears_only_the_given_key():
    limiter = SignInLimiter(Clock())
    fail(limiter, 4)
    limiter.record_success('user:dana')
    fail(limiter, 4, keys=('user:dana',))
    assert limiter.retry_after(('user:dana',)) is None
    # The address still carries its four: one more failure from it locks it.
    fail(limiter, 1, keys=('ip:10.0.0.7',))
    assert limiter.retry_after(('ip:10.0.0.7',)) == 30


def test_memory_stays_bounded_under_a_spray_of_names():
    clock = Clock()
    limiter = SignInLimiter(clock, max_keys=100)
    for n in range(100):
        limiter.record_failure((f'user:{n}',))
    clock.advance(minutes=31)
    limiter.record_failure(('user:new',))
    assert limiter.tracked() <= 2
