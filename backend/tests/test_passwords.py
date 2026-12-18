"""Password hashing and rules (#47): argon2id at RFC 9106's low-memory profile, 12 to 256 characters."""

import time

import pytest
from argon2 import PasswordHasher

from recipeasy.auth import passwords


def test_a_stored_hash_is_argon2id_with_the_low_memory_profile():
    stored = passwords.hash_password('a long kitchen password')
    assert stored.startswith('$argon2id$v=19$m=65536,t=3,p=4$')


def test_verify_accepts_the_password_and_refuses_a_one_character_change():
    stored = passwords.hash_password('a long kitchen password')
    assert passwords.verify_password(stored, 'a long kitchen password')
    assert not passwords.verify_password(stored, 'a long kitchen passwore')
    assert not passwords.verify_password(stored, '')


def test_verify_refuses_a_malformed_hash_rather_than_raising():
    assert not passwords.verify_password('$argon2id$garbage', 'a long kitchen password')


def test_a_hash_made_with_weaker_parameters_needs_rehashing():
    old = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash('a long kitchen password')
    assert passwords.needs_rehash(old)
    assert not passwords.needs_rehash(passwords.hash_password('a long kitchen password'))


@pytest.mark.parametrize(
    ('username', 'password', 'problem'),
    [
        ('dana', 'short pass', 'at least 12 characters'),
        ('dana', 'x' * 257, 'at most 256 characters'),
        ('a-long-username', 'A-LONG-USERNAME', 'must not be the username'),
        ('dana', '   ' * 5, 'at least 12 characters'),
    ],
)
def test_password_rules(username, password, problem):
    assert problem in passwords.password_problem(username, password)


@pytest.mark.parametrize('password', ['twelve chars', 'x' * 256, 'אבגדהוזחטיכל'])
def test_passwords_that_pass_the_rules(password):
    assert passwords.password_problem('dana', password) is None


def test_hashing_takes_well_under_a_second_here():
    # The plan's budget: well under a second on a Pi. A PC is several times faster, so this only guards against a
    # profile far off the intended one; the Pi's own timing is recorded in the PR.
    start = time.perf_counter()
    passwords.hash_password('a long kitchen password')
    assert time.perf_counter() - start < 1.0


def test_checking_an_unknown_user_costs_a_real_verification():
    # Signing in as a name that doesn't exist runs one argon2 verification too, so the time taken doesn't say whether
    # the name exists. Measured against a real verification, with generous slack for a busy machine.
    stored = passwords.hash_password('a long kitchen password')
    start = time.perf_counter()
    passwords.verify_password(stored, 'not the password at all')
    real = time.perf_counter() - start
    start = time.perf_counter()
    assert passwords.verify_dummy('not the password at all') is False
    dummy = time.perf_counter() - start
    assert dummy > real / 3
