"""Accounts and their sessions (#47): the `app_user` and `user_session` tables.

Only hashes are stored: argon2id for passwords (recipeasy.auth.passwords) and sha256 for session tokens, so a copied
database or backup can't be replayed as a session. A session lasts 30 days from its last use, and never more than 180
days from sign-in; its last use is written at most once an hour, so reads don't each become a write.
"""

import hashlib
import secrets
import sqlite3
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from recipeasy import db
from recipeasy.domain.errors import ConflictError, InvalidFieldError, NameTakenError, NotFoundError
from recipeasy.domain.names import name_key

Role = Literal['owner', 'reader']
ROLES: tuple[Role, ...] = ('owner', 'reader')

MAX_USERNAME = 64
IDLE = timedelta(days=30)
ABSOLUTE = timedelta(days=180)
TOUCH_EVERY = timedelta(hours=1)
MAX_USER_AGENT = 300


@dataclass(frozen=True)
class User:
    """An account. `password_hash` never leaves the server."""

    id: str
    username: str
    role: Role
    disabled: bool
    password_hash: str
    created_at: str


class LastOwnerError(ConflictError):
    """The change would leave no enabled owner, and nobody could manage the app from the web again."""


@dataclass(frozen=True)
class Activity:
    """An account with its live sessions, for the owner's Users page."""

    user: User
    sessions: int
    last_seen_at: str | None


@dataclass(frozen=True)
class Session:
    """A signed-in session, found by its token."""

    token_hash: str
    user: User
    csrf_token: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime


def _iso(moment: datetime) -> str:
    # The format SQLite's strftime('%Y-%m-%dT%H:%M:%fZ') writes, so stored times compare as text.
    return moment.astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%S.') + f'{moment.microsecond // 1000:03d}Z'


def _parse(text: str) -> datetime:
    return datetime.strptime(text, '%Y-%m-%dT%H:%M:%S.%fZ').replace(tzinfo=UTC)


def token_hash(token: str) -> str:
    """The sha256 of a session token, in hex: the only form of it the database holds."""
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


_USER_COLUMNS = 'id, username, role, disabled, password_hash, created_at'


def _user(row: sqlite3.Row) -> User:
    return User(
        id=row['id'],
        username=row['username'],
        role=row['role'],
        disabled=bool(row['disabled']),
        password_hash=row['password_hash'],
        created_at=row['created_at'],
    )


def clean_username(username: str) -> str:
    """The username as stored: trimmed, and checked to be visible text of at most 64 characters."""
    username = username.strip()
    if not username or not name_key(username):
        raise InvalidFieldError(('username',), 'A username is required.')
    if len(username) > MAX_USERNAME:
        raise InvalidFieldError(('username',), f'A username may have at most {MAX_USERNAME} characters.')
    if any(unicodedata.category(ch) == 'Cc' for ch in username):
        raise InvalidFieldError(('username',), 'A username may not hold tabs, line breaks or control characters.')
    return username


def has_users(conn: sqlite3.Connection) -> bool:
    """Whether any account exists; while none does, the app needs no sign-in."""
    return conn.execute('SELECT EXISTS (SELECT 1 FROM app_user)').fetchone()[0] == 1


def create_user(conn: sqlite3.Connection, username: str, password_hash: str, role: Role) -> User:
    """Store a new account; a name whose name key is taken is refused."""
    username = clean_username(username)
    if role not in ROLES:
        raise InvalidFieldError(('role',), f'A role is one of {", ".join(ROLES)}.')
    user_id = str(uuid.uuid4())
    with db.transaction(conn):
        if user_by_username(conn, username) is not None:
            raise NameTakenError(f'There is already an account named {username!r}.')
        conn.execute(
            'INSERT INTO app_user (id, username, username_key, password_hash, role) VALUES (?, ?, ?, ?, ?)',
            (user_id, username, name_key(username), password_hash, role),
        )
    user = user_by_id(conn, user_id)
    assert user is not None
    return user


def user_by_id(conn: sqlite3.Connection, user_id: str) -> User | None:
    """The account with this id, or None."""
    row = conn.execute(f'SELECT {_USER_COLUMNS} FROM app_user WHERE id = ?', (user_id,)).fetchone()
    return _user(row) if row else None


def user_by_username(conn: sqlite3.Connection, username: str) -> User | None:
    """The account whose name has this name key, or None."""
    row = conn.execute(f'SELECT {_USER_COLUMNS} FROM app_user WHERE username_key = ?', (name_key(username),)).fetchone()
    return _user(row) if row else None


def list_users(conn: sqlite3.Connection) -> list[User]:
    """Every account, by name key."""
    return [_user(row) for row in conn.execute(f'SELECT {_USER_COLUMNS} FROM app_user ORDER BY username_key')]


def set_password(
    conn: sqlite3.Connection, user_id: str, password_hash: str, *, keep_token: str | None, now: datetime
) -> None:
    """Store a new password hash and end every session of the user except `keep_token`'s (none, for a reset)."""
    with db.transaction(conn):
        conn.execute(
            'UPDATE app_user SET password_hash = ?, password_changed_at = ?, updated_at = ? WHERE id = ?',
            (password_hash, _iso(now), _iso(now), user_id),
        )
        kept = token_hash(keep_token) if keep_token is not None else ''
        conn.execute('DELETE FROM user_session WHERE user_id = ? AND token_hash <> ?', (user_id, kept))


def replace_hash(conn: sqlite3.Connection, user_id: str, password_hash: str) -> None:
    """Swap in a hash of the same password made with today's parameters; sessions are untouched."""
    conn.execute('UPDATE app_user SET password_hash = ? WHERE id = ?', (password_hash, user_id))


def create_session(conn: sqlite3.Connection, user_id: str, *, now: datetime, user_agent: str | None) -> tuple[str, str]:
    """Start a session; return its token (for the cookie, never stored) and its CSRF token."""
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    conn.execute(
        'INSERT INTO user_session (token_hash, user_id, csrf_token, created_at, last_seen_at, expires_at, user_agent) '
        'VALUES (?, ?, ?, ?, ?, ?, ?)',
        (
            token_hash(token),
            user_id,
            csrf,
            _iso(now),
            _iso(now),
            _iso(now + IDLE),
            user_agent[:MAX_USER_AGENT] if user_agent else None,
        ),
    )
    return token, csrf


def session_for(conn: sqlite3.Connection, token: str, *, now: datetime) -> Session | None:
    """The live session this token opens, or None: unknown, expired, or its user disabled."""
    if not token:
        return None
    row = conn.execute(
        f'SELECT s.token_hash, s.csrf_token, s.created_at AS s_created, s.last_seen_at, s.expires_at, '
        f'{", ".join("u." + c for c in _USER_COLUMNS.split(", "))} '
        'FROM user_session s JOIN app_user u ON u.id = s.user_id WHERE s.token_hash = ?',
        (token_hash(token),),
    ).fetchone()
    if row is None or row['disabled'] or _parse(row['expires_at']) <= now:
        return None
    return Session(
        token_hash=row['token_hash'],
        user=_user(row),
        csrf_token=row['csrf_token'],
        created_at=_parse(row['s_created']),
        last_seen_at=_parse(row['last_seen_at']),
        expires_at=_parse(row['expires_at']),
    )


def touch_session(conn: sqlite3.Connection, session: Session, *, now: datetime) -> None:
    """Record a use: the session then lasts 30 days from now, up to 180 days from sign-in. At most once an hour."""
    if now - session.last_seen_at < TOUCH_EVERY:
        return
    expires = min(now + IDLE, session.created_at + ABSOLUTE)
    conn.execute(
        'UPDATE user_session SET last_seen_at = ?, expires_at = ? WHERE token_hash = ?',
        (_iso(now), _iso(expires), session.token_hash),
    )


def absolute_end(session: Session) -> datetime:
    """When the session ends however often it is used: 180 days after sign-in."""
    return session.created_at + ABSOLUTE


def delete_session(conn: sqlite3.Connection, token: str) -> None:
    """Sign a session out; an unknown token does nothing."""
    conn.execute('DELETE FROM user_session WHERE token_hash = ?', (token_hash(token),))


def purge_expired(conn: sqlite3.Connection, *, now: datetime) -> int:
    """Delete the sessions past their end; return how many."""
    return conn.execute('DELETE FROM user_session WHERE expires_at <= ?', (_iso(now),)).rowcount


def list_activity(conn: sqlite3.Connection, *, now: datetime) -> list[Activity]:
    """Every account, by name key, with how many live sessions it has and when one was last used."""
    rows = conn.execute(
        f'SELECT {", ".join("u." + c for c in _USER_COLUMNS.split(", "))}, '
        'count(s.token_hash) AS sessions, max(s.last_seen_at) AS last_seen '
        'FROM app_user u LEFT JOIN user_session s ON s.user_id = u.id AND s.expires_at > ? '
        'GROUP BY u.id ORDER BY u.username_key',
        (_iso(now),),
    ).fetchall()
    return [Activity(user=_user(row), sessions=row['sessions'], last_seen_at=row['last_seen']) for row in rows]


def _check_owners_left(conn: sqlite3.Connection, user_id: str) -> None:
    """Refuse when no enabled owner but `user_id` would be left; call inside the change's transaction."""
    others = conn.execute(
        "SELECT count(*) FROM app_user WHERE role = 'owner' AND disabled = 0 AND id <> ?", (user_id,)
    ).fetchone()[0]
    if others == 0:
        raise LastOwnerError('This is the only owner: make another account an owner first.')


def update_user(
    conn: sqlite3.Connection,
    user_id: str,
    *,
    now: datetime,
    role: Role | None = None,
    disabled: bool | None = None,
    password_hash: str | None = None,
    keep_token: str | None = None,
) -> User:
    """Change an account's role, disable or enable it, or reset its password (ending its sessions).

    Disabling and a reset end every session of the account (but `keep_token`'s, an owner resetting their own);
    a role change applies from its next request. The last enabled owner can be neither demoted nor disabled.
    """
    if role is not None and role not in ROLES:
        raise InvalidFieldError(('role',), f'A role is one of {", ".join(ROLES)}.')
    with db.transaction(conn):
        user = user_by_id(conn, user_id)
        if user is None:
            raise NotFoundError(f'No account with id {user_id}.')
        stays_owner = (role or user.role) == 'owner' and not (user.disabled if disabled is None else disabled)
        if user.role == 'owner' and not user.disabled and not stays_owner:
            _check_owners_left(conn, user_id)
        if role is not None:
            conn.execute('UPDATE app_user SET role = ?, updated_at = ? WHERE id = ?', (role, _iso(now), user_id))
        if disabled is not None:
            conn.execute(
                'UPDATE app_user SET disabled = ?, updated_at = ? WHERE id = ?', (int(disabled), _iso(now), user_id)
            )
            if disabled:
                conn.execute('DELETE FROM user_session WHERE user_id = ?', (user_id,))
        if password_hash is not None:
            set_password(conn, user_id, password_hash, keep_token=keep_token, now=now)
    updated = user_by_id(conn, user_id)
    assert updated is not None
    return updated


def delete_user(conn: sqlite3.Connection, user_id: str) -> None:
    """Delete an account and its sessions; the last enabled owner can't be deleted."""
    with db.transaction(conn):
        user = user_by_id(conn, user_id)
        if user is None:
            raise NotFoundError(f'No account with id {user_id}.')
        if user.role == 'owner' and not user.disabled:
            _check_owners_left(conn, user_id)
        conn.execute('DELETE FROM app_user WHERE id = ?', (user_id,))
