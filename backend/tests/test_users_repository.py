"""Accounts and sessions in the database (#47): only hashes stored, 30 days sliding, 180 at most."""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from recipeasy.auth import passwords
from recipeasy.domain.errors import InvalidFieldError, NameTakenError, NotFoundError
from recipeasy.repositories import users
from recipeasy.repositories.users import LastOwnerError

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
PASSWORD = 'a long kitchen password'


def make_user(conn, username='Dana', role='owner'):
    return users.create_user(conn, username, passwords.hash_password(PASSWORD), role)


def test_a_new_user_is_stored_with_the_name_as_typed_and_found_by_its_name_key(conn):
    assert not users.has_users(conn)
    user = make_user(conn, '  Dana Cook ')
    assert users.has_users(conn)
    assert (user.username, user.role, user.disabled) == ('Dana Cook', 'owner', False)
    assert users.user_by_username(conn, 'dana   COOK') == user
    assert users.user_by_username(conn, 'someone else') is None
    assert users.user_by_id(conn, user.id) == user
    assert users.list_users(conn) == [user]


def test_a_taken_name_key_is_refused(conn):
    make_user(conn, 'Dana')
    with pytest.raises(NameTakenError):
        make_user(conn, ' dana ', role='reader')


@pytest.mark.parametrize('username', ['', '   ', 'x' * 65, 'tab\there', 'line\nbreak'])
def test_a_username_must_be_visible_text_up_to_64_characters(conn, username):
    with pytest.raises(InvalidFieldError) as raised:
        make_user(conn, username)
    assert raised.value.loc == ('username',)


def test_a_session_stores_only_the_sha256_of_its_token(conn):
    user = make_user(conn)
    token, csrf = users.create_session(conn, user.id, now=T0, user_agent='Firefox')
    rows = conn.execute('SELECT * FROM user_session').fetchall()
    assert len(rows) == 1
    row = dict(rows[0])
    assert row['token_hash'] == hashlib.sha256(token.encode()).hexdigest()
    assert token not in repr(row)
    assert row['csrf_token'] == csrf and csrf != token
    assert len(token) == 43 and len(csrf) == 43
    assert (row['created_at'], row['last_seen_at']) == ('2026-12-01T08:00:00.000Z', '2026-12-01T08:00:00.000Z')
    assert row['expires_at'] == '2026-12-31T08:00:00.000Z'  # 30 days
    assert row['user_agent'] == 'Firefox'


def test_a_session_is_found_by_its_token(conn):
    user = make_user(conn)
    token, csrf = users.create_session(conn, user.id, now=T0, user_agent=None)
    found = users.session_for(conn, token, now=T0 + timedelta(minutes=5))
    assert (found.user, found.csrf_token) == (user, csrf)
    assert users.session_for(conn, token + 'x', now=T0) is None
    assert users.session_for(conn, '', now=T0) is None


def test_a_session_ends_after_30_idle_days(conn):
    user = make_user(conn)
    token, _ = users.create_session(conn, user.id, now=T0, user_agent=None)
    assert users.session_for(conn, token, now=T0 + timedelta(days=30) - timedelta(seconds=1)) is not None
    assert users.session_for(conn, token, now=T0 + timedelta(days=30)) is None


def test_use_slides_the_end_but_not_past_180_days(conn):
    user = make_user(conn)
    token, _ = users.create_session(conn, user.id, now=T0, user_agent=None)
    now = T0
    for _ in range(7):  # used every 29 days: days 29 … 174 keep it, day 203 is past the 180-day cap
        now += timedelta(days=29)
        found = users.session_for(conn, token, now=now)
        if now < T0 + timedelta(days=180):
            assert found is not None, now
            users.touch_session(conn, found, now=now)
        else:
            assert found is None, now
    row = conn.execute('SELECT expires_at FROM user_session').fetchone()
    assert row[0] == '2027-05-30T08:00:00.000Z'  # T0 + 180 days, worked out by hand


def test_touching_writes_at_most_once_an_hour(conn):
    user = make_user(conn)
    token, _ = users.create_session(conn, user.id, now=T0, user_agent=None)
    found = users.session_for(conn, token, now=T0 + timedelta(minutes=59))
    users.touch_session(conn, found, now=T0 + timedelta(minutes=59))
    assert conn.execute('SELECT last_seen_at FROM user_session').fetchone()[0] == '2026-12-01T08:00:00.000Z'
    found = users.session_for(conn, token, now=T0 + timedelta(hours=2))
    users.touch_session(conn, found, now=T0 + timedelta(hours=2))
    row = conn.execute('SELECT last_seen_at, expires_at FROM user_session').fetchone()
    assert tuple(row) == ('2026-12-01T10:00:00.000Z', '2026-12-31T10:00:00.000Z')


def test_a_disabled_users_sessions_count_for_nothing(conn):
    user = make_user(conn)
    token, _ = users.create_session(conn, user.id, now=T0, user_agent=None)
    conn.execute('UPDATE app_user SET disabled = 1')
    assert users.session_for(conn, token, now=T0) is None


def test_deleting_a_session_signs_it_out(conn):
    user = make_user(conn)
    token, _ = users.create_session(conn, user.id, now=T0, user_agent=None)
    users.delete_session(conn, token)
    assert users.session_for(conn, token, now=T0) is None


def test_a_password_change_ends_every_other_session_of_that_user_only(conn):
    dana, ezra = make_user(conn, 'Dana'), make_user(conn, 'Ezra', role='reader')
    kept, _ = users.create_session(conn, dana.id, now=T0, user_agent=None)
    other, _ = users.create_session(conn, dana.id, now=T0, user_agent=None)
    ezras, _ = users.create_session(conn, ezra.id, now=T0, user_agent=None)
    users.set_password(conn, dana.id, passwords.hash_password('another long password'), keep_token=kept, now=T0)
    assert users.session_for(conn, kept, now=T0) is not None
    assert users.session_for(conn, other, now=T0) is None
    assert users.session_for(conn, ezras, now=T0) is not None
    stored = users.user_by_id(conn, dana.id).password_hash
    assert passwords.verify_password(stored, 'another long password')


def test_a_reset_with_no_kept_session_ends_them_all(conn):
    dana = make_user(conn)
    token, _ = users.create_session(conn, dana.id, now=T0, user_agent=None)
    users.set_password(conn, dana.id, passwords.hash_password('another long password'), keep_token=None, now=T0)
    assert users.session_for(conn, token, now=T0) is None


def test_expired_sessions_are_purged(conn):
    dana = make_user(conn)
    old, _ = users.create_session(conn, dana.id, now=T0, user_agent=None)
    new, _ = users.create_session(conn, dana.id, now=T0 + timedelta(days=20), user_agent=None)
    assert users.purge_expired(conn, now=T0 + timedelta(days=31)) == 1
    assert conn.execute('SELECT count(*) FROM user_session').fetchone()[0] == 1
    assert users.session_for(conn, new, now=T0 + timedelta(days=31)) is not None


def test_a_long_user_agent_is_cut_to_300_characters(conn):
    dana = make_user(conn)
    users.create_session(conn, dana.id, now=T0, user_agent='x' * 1000)
    assert len(conn.execute('SELECT user_agent FROM user_session').fetchone()[0]) == 300


# ---- managing accounts (#47, PR C) ----


def test_activity_counts_live_sessions_and_the_last_use(conn):
    dana, ezra = make_user(conn, 'Dana'), make_user(conn, 'Ezra', role='reader')
    users.create_session(conn, dana.id, now=T0, user_agent=None)
    users.create_session(conn, dana.id, now=T0 + timedelta(days=3), user_agent=None)
    users.create_session(conn, dana.id, now=T0 - timedelta(days=40), user_agent=None)  # expired by T0+3d
    rows = {a.user.username: a for a in users.list_activity(conn, now=T0 + timedelta(days=3))}
    assert (rows['Dana'].sessions, rows['Dana'].last_seen_at) == (2, '2026-12-04T08:00:00.000Z')
    assert (rows['Ezra'].sessions, rows['Ezra'].last_seen_at) == (0, None)
    assert rows['Ezra'].user == ezra


def test_changing_a_role_keeps_sessions_and_takes_effect_at_once(conn):
    make_user(conn, 'Dana')
    ezra = make_user(conn, 'Ezra', role='reader')
    token, _ = users.create_session(conn, ezra.id, now=T0, user_agent=None)
    users.update_user(conn, ezra.id, role='owner', now=T0)
    assert users.session_for(conn, token, now=T0).user.role == 'owner'


def test_disabling_or_resetting_ends_every_session(conn):
    make_user(conn, 'Dana')
    ezra = make_user(conn, 'Ezra', role='reader')
    token, _ = users.create_session(conn, ezra.id, now=T0, user_agent=None)
    users.update_user(conn, ezra.id, disabled=True, now=T0)
    assert users.user_by_id(conn, ezra.id).disabled
    assert conn.execute('SELECT count(*) FROM user_session').fetchone()[0] == 0
    users.update_user(conn, ezra.id, disabled=False, now=T0)
    token, _ = users.create_session(conn, ezra.id, now=T0, user_agent=None)
    users.update_user(conn, ezra.id, password_hash=passwords.hash_password('a reset password'), now=T0)
    assert users.session_for(conn, token, now=T0) is None
    assert passwords.verify_password(users.user_by_id(conn, ezra.id).password_hash, 'a reset password')


@pytest.mark.parametrize(
    'change', [{'role': 'reader'}, {'disabled': True}, 'delete'], ids=['demote', 'disable', 'delete']
)
def test_the_last_owner_cannot_be_demoted_disabled_or_deleted(conn, change):
    dana = make_user(conn, 'Dana')
    make_user(conn, 'Ezra', role='reader')
    with pytest.raises(LastOwnerError):
        if change == 'delete':
            users.delete_user(conn, dana.id)
        else:
            users.update_user(conn, dana.id, now=T0, **change)
    assert users.user_by_id(conn, dana.id) == dana


def test_a_disabled_owner_does_not_count_as_another_owner(conn):
    dana = make_user(conn, 'Dana')
    noa = make_user(conn, 'Noa')
    users.update_user(conn, noa.id, disabled=True, now=T0)
    with pytest.raises(LastOwnerError):
        users.delete_user(conn, dana.id)


def test_with_another_owner_any_owner_may_go(conn):
    dana, noa = make_user(conn, 'Dana'), make_user(conn, 'Noa')
    users.update_user(conn, dana.id, role='reader', now=T0)
    users.delete_user(conn, dana.id)
    assert [u.username for u in users.list_users(conn)] == ['Noa']
    assert noa.role == 'owner'


def test_an_unknown_account_is_not_found(conn):
    with pytest.raises(NotFoundError):
        users.update_user(conn, '00000000-0000-4000-8000-000000000000', role='reader', now=T0)
    with pytest.raises(NotFoundError):
        users.delete_user(conn, '00000000-0000-4000-8000-000000000000')
