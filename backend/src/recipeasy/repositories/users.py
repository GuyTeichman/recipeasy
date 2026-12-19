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
from recipeasy.domain.errors import InvalidFieldError, NameTakenError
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
