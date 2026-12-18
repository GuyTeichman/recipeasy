"""Passwords (#47): argon2id hashes and the rules a new password must meet."""

from functools import cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from recipeasy.domain.names import name_key

MIN_LENGTH = 12
MAX_LENGTH = 256

# argon2-cffi's defaults are RFC 9106's low-memory profile (64 MiB, t=3, p=4): affordable on a Raspberry Pi. Named here
# so a change of library default shows up as a rehash on sign-in, not as a silent change.
_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)


def password_problem(username: str, password: str) -> str | None:
    """Why `password` can't be used for `username`, or None. Length only: no composition rules."""
    if len(password.strip()) < MIN_LENGTH:
        return f'A password needs at least {MIN_LENGTH} characters.'
    if len(password) > MAX_LENGTH:
        return f'A password may have at most {MAX_LENGTH} characters.'
    if name_key(password) == name_key(username):
        return 'The password must not be the username.'
    return None


def hash_password(password: str) -> str:
    """An argon2id hash of `password`, salted, to store."""
    return _hasher.hash(password)


def verify_password(stored: str, password: str) -> bool:
    """Whether `password` matches the stored hash; a malformed hash matches nothing."""
    try:
        return _hasher.verify(stored, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(stored: str) -> bool:
    """Whether a stored hash was made with other parameters than today's, so a sign-in should replace it."""
    return _hasher.check_needs_rehash(stored)


@cache
def _dummy_hash() -> str:
    return _hasher.hash('no account has this password; it only spends the time a real check would')


def verify_dummy(password: str) -> bool:
    """Spend one real verification for a username that doesn't exist, so the response time doesn't reveal it."""
    verify_password(_dummy_hash(), password)
    return False
