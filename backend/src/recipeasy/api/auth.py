"""Access control (#47): who may call each route, signing in and out, and CSRF checks.

Every `/api` route declares one of three dependencies: `Owner` (everything, every write among it), `Reader` (any
signed-in account) or `Public` (signing in, the session's state, the health check). tests/test_route_roles.py fails
when a route declares none, so a route added later can't be open by accident.

While no account exists (and RECIPEASY_REQUIRE_LOGIN is off) nobody signs in and every route answers as before #47:
the server is reached only from the host and the owner's own tailnet (ADR-0005). A write that a browser says came from
another site's page is refused even then, and so, in every mode, is any request for a name that is not this server's
(api/host_check.py). Once the first owner is created on the server's terminal (`recipeasy-user add --owner`), every
route needs a session from the next request on.

A session is a `__Host-` cookie: Secure, HttpOnly, SameSite=Lax, Path=/, no Domain. Browsers keep a Secure cookie
set over plain `http://localhost` or `http://127.0.0.1` too (they count as secure contexts), so the host's own HTTP
address still signs in; docs/deploy.md says which browsers. Every write must also pass two CSRF checks: the request
is same-origin (Sec-Fetch-Site and Origin), and it carries the session's token in `X-CSRF-Token`, compared in
constant time. SameSite=Lax alone would let a sibling site on the network post a multipart form.
"""

import hmac
import ipaddress
import logging
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from recipeasy.api.deps import Connection
from recipeasy.api.errors import ErrorMessage, Responses
from recipeasy.auth import passwords
from recipeasy.domain.errors import ConflictError, InvalidFieldError
from recipeasy.domain.names import name_key
from recipeasy.repositories import users
from recipeasy.repositories.users import Role, Session, User

log = logging.getLogger(__name__)

COOKIE = '__Host-recipeasy_session'
CSRF_HEADER = 'X-CSRF-Token'
SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS'})

DenialCode = Literal['signed_out', 'role', 'csrf', 'cross_origin', 'insecure']


class AccessDenied(Exception):
    """A request refused for who sent it or how: 401 not signed in, 403 not allowed, 429 too many sign-ins."""

    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers


class DeniedOut(BaseModel):
    """A 401 or 403: why, and a code the web client acts on (`signed_out`: go to sign-in; `csrf`: refetch the token)."""

    detail: str
    code: str


@dataclass(frozen=True)
class Principal:
    """Who is calling. `user` is None while no account exists: everyone is then the owner, as before #47."""

    user: User | None
    role: Role
    session: Session | None


def now_of(request: Request) -> datetime:
    """The app's clock (tests move it)."""
    return request.app.state.clock()


_now = now_of


def auth_required(request: Request, conn: sqlite3.Connection) -> bool:
    """Whether a session is needed: once any account exists, or always under RECIPEASY_REQUIRE_LOGIN."""
    return request.app.state.require_login or users.has_users(conn)


def same_origin(request: Request) -> bool:
    """Whether a browser sent this from the app's own origin (or it isn't a browser, which sends neither header)."""
    site = request.headers.get('sec-fetch-site')
    if site is not None and site != 'same-origin':
        return False
    origin = request.headers.get('origin')
    if origin is None:
        return True
    # The scheme is the client's: uvicorn takes X-Forwarded-Proto from a proxy on this machine only (main.py), and
    # tailscale serve passes the Host header on unchanged.
    expected = f'{request.url.scheme}://{request.headers.get("host", "")}'
    if origin.lower() != expected.lower():
        log.warning('Refused a write from origin %r; this server is %r', origin, expected)
        return False
    return True


def from_another_site(request: Request) -> bool:
    """Whether a browser says this came from a page of another site, by its Sec-Fetch-Site or its Origin.

    The check while no account exists, when any page open on this machine could otherwise write. Looser than
    `same_origin`: the scheme may differ, since a proxy that ends HTTPS without saying so needs no sign-in to work.
    """
    if request.headers.get('sec-fetch-site') in ('cross-site', 'same-site'):
        return True
    origin = request.headers.get('origin')
    if origin is None:
        return False
    host = request.headers.get('host', '')
    if origin.lower().partition('://')[2] == host.lower():
        return False
    log.warning('Refused a write from origin %r; this server is %r', origin, host)
    return True


def _secure_transport(request: Request) -> bool:
    """HTTPS, or plain HTTP on the host itself; a password never crosses the network unencrypted."""
    if request.url.scheme == 'https':
        return True
    host = request.client.host if request.client else ''
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


_CROSS_ORIGIN = 'Refused: this request did not come from Recipeasy itself.'


def _check_csrf(request: Request, session: Session) -> None:
    if not same_origin(request):
        raise AccessDenied(403, 'cross_origin', _CROSS_ORIGIN)
    sent = request.headers.get(CSRF_HEADER, '').encode('latin-1', 'replace')
    if not hmac.compare_digest(sent, session.csrf_token.encode('ascii')):
        raise AccessDenied(403, 'csrf', 'Refused: the request is missing this session’s CSRF token.')


def _principal(request: Request, conn: Connection) -> Principal:
    if not auth_required(request, conn):
        if request.method not in SAFE_METHODS and from_another_site(request):
            raise AccessDenied(403, 'cross_origin', _CROSS_ORIGIN)
        return Principal(user=None, role='owner', session=None)
    now = _now(request)
    session = users.session_for(conn, request.cookies.get(COOKIE, ''), now=now)
    if session is None:
        raise AccessDenied(401, 'signed_out', 'Sign in to use Recipeasy.')
    if request.method not in SAFE_METHODS:
        _check_csrf(request, session)
    users.touch_session(conn, session, now=now)
    return Principal(user=session.user, role=session.user.role, session=session)


def require_reader(principal: Annotated[Principal, Depends(_principal)]) -> Principal:
    """Any signed-in account (or anyone, while no account exists)."""
    return principal


def require_owner(principal: Annotated[Principal, Depends(_principal)]) -> Principal:
    """An owner (or anyone, while no account exists); a reader gets 403."""
    if principal.role != 'owner':
        raise AccessDenied(403, 'role', 'Only an owner can do this.')
    return principal


def public() -> None:
    """Marks a route anyone may call: it checks whatever it needs itself."""


Owner = Depends(require_owner)
Reader = Depends(require_reader)
Public = Depends(public)

DENIED: Responses = {
    401: {'model': DeniedOut, 'description': '`signed_out`: no live session'},
    403: {'model': DeniedOut, 'description': '`role`: owners only; `csrf` or `cross_origin`: refused as a CSRF risk'},
}


def install(app: FastAPI) -> None:
    """Answer an AccessDenied as its status, with a code the web client acts on."""

    @app.exception_handler(AccessDenied)
    async def _denied(request: Request, exc: AccessDenied) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status, content={'detail': exc.message, 'code': exc.code}, headers=exc.headers
        )


# ---- the session routes ----

router = APIRouter(prefix='/api/session', tags=['session'])


class UserOut(BaseModel):
    """A signed-in account."""

    id: str
    username: str
    role: Role


class SessionOut(BaseModel):
    """Whether sign-in is needed, and who is signed in on this device."""

    auth_required: bool = Field(description='False while no account exists: every route answers without a session')
    user: UserOut | None = Field(description='The signed-in account; null when signed out, or no account exists')
    csrf_token: str | None = Field(description=f'Send it as {CSRF_HEADER} on every write; null when signed out')


class SignInIn(BaseModel):
    """A username and password."""

    model_config = ConfigDict(extra='forbid')

    username: str = Field(max_length=200)
    password: str = Field(max_length=1024)


class PasswordChangeIn(BaseModel):
    """The current password, and the new one: 12 to 256 characters, not the username."""

    model_config = ConfigDict(extra='forbid')

    current: str = Field(max_length=1024)
    new: str = Field(max_length=1024)


def _session_out(session: Session) -> SessionOut:
    user = session.user
    return SessionOut(
        auth_required=True,
        user=UserOut(id=user.id, username=user.username, role=user.role),
        csrf_token=session.csrf_token,
    )


def _client_key(request: Request) -> str:
    return f'ip:{request.client.host if request.client else "?"}'


def _check_limit(request: Request, keys: tuple[str, ...]) -> None:
    if (wait := request.app.state.sign_in_limiter.retry_after(keys)) is not None:
        raise AccessDenied(
            429, 'rate_limited', f'Too many attempts: try again in {wait} s.', headers={'Retry-After': str(wait)}
        )


_SIGN_IN_FAILED = 'Wrong username or password.'

# Password checks at once: each argon2 verification holds 64 MiB, so a burst of sign-ins could exhaust a Pi's memory,
# and every one in flight would be a guess the rate limit hadn't counted yet. One past it waits this long, then 429.
MAX_PASSWORD_CHECKS = 2
PASSWORD_CHECK_WAIT_S = 5.0


@contextmanager
def password_check(request: Request) -> Generator[None]:
    """Hold one of the few slots for an argon2 check, or answer 429 when none frees up soon."""
    checks = request.app.state.password_checks
    if not checks.acquire(timeout=PASSWORD_CHECK_WAIT_S):
        raise AccessDenied(
            429, 'busy', 'Too many sign-ins at once: try again in a moment.', headers={'Retry-After': '1'}
        )
    try:
        yield
    finally:
        checks.release()


@router.post(
    '',
    dependencies=[Public],
    responses={
        401: {'model': DeniedOut, 'description': 'Wrong username or password (the same body for every failure)'},
        403: {'model': DeniedOut, 'description': '`cross_origin`, or `insecure`: plain HTTP from another machine'},
        429: {'model': DeniedOut, 'description': 'Too many failed attempts; Retry-After says when to try again'},
    },
)
def sign_in(request: Request, response: Response, conn: Connection, body: SignInIn) -> SessionOut:
    """Sign in, starting a new session (any session the request carried is ended, never adopted)."""
    if not same_origin(request):
        raise AccessDenied(403, 'cross_origin', _CROSS_ORIGIN)
    if not _secure_transport(request):
        raise AccessDenied(403, 'insecure', 'Sign in over HTTPS: this connection is not encrypted.')
    keys = (f'user:{name_key(body.username)}', _client_key(request))
    _check_limit(request, keys)
    limiter = request.app.state.sign_in_limiter
    user = users.user_by_username(conn, body.username) if auth_required(request, conn) else None
    with password_check(request):
        if user is None:
            verified = passwords.verify_dummy(body.password)
        else:
            verified = passwords.verify_password(user.password_hash, body.password)
        if user is None or not verified or user.disabled:
            limiter.record_failure(keys)
            raise AccessDenied(401, 'signed_out', _SIGN_IN_FAILED)
        limiter.record_success(keys[0])
        if passwords.needs_rehash(user.password_hash):
            users.replace_hash(conn, user.id, passwords.hash_password(body.password))
    now = _now(request)
    # A new token on every sign-in: a cookie planted before it (session fixation) is never the one signed in.
    if old := request.cookies.get(COOKIE):
        users.delete_session(conn, old)
    users.purge_expired(conn, now=now)
    token, _ = users.create_session(conn, user.id, now=now, user_agent=request.headers.get('user-agent'))
    session = users.session_for(conn, token, now=now)
    assert session is not None
    response.set_cookie(
        COOKIE,
        token,
        max_age=int((users.absolute_end(session) - now).total_seconds()),
        path='/',
        secure=True,
        httponly=True,
        samesite='lax',
    )
    response.headers['Cache-Control'] = 'no-store'
    return _session_out(session)


@router.get('', dependencies=[Public])
def get_session(request: Request, response: Response, conn: Connection) -> SessionOut:
    """Whether sign-in is needed, who is signed in here, and the CSRF token for their writes."""
    response.headers['Cache-Control'] = 'no-store'
    if not auth_required(request, conn):
        return SessionOut(auth_required=False, user=None, csrf_token=None)
    now = _now(request)
    session = users.session_for(conn, request.cookies.get(COOKIE, ''), now=now)
    if session is None:
        return SessionOut(auth_required=True, user=None, csrf_token=None)
    users.touch_session(conn, session, now=now)
    return _session_out(session)


@router.delete('', status_code=204, responses=DENIED)
def sign_out(
    request: Request, response: Response, conn: Connection, principal: Annotated[Principal, Depends(require_reader)]
) -> None:
    """Sign out on this device: the session ends on the server and the cookie is cleared."""
    if principal.session is not None:
        users.delete_session(conn, request.cookies.get(COOKIE, ''))
    response.delete_cookie(COOKIE, path='/', secure=True, httponly=True, samesite='lax')


@router.put(
    '/password',
    status_code=204,
    responses=DENIED | {409: {'model': ErrorMessage, 'description': 'No account exists to change'}},
)
def change_password(
    request: Request, conn: Connection, body: PasswordChangeIn, principal: Annotated[Principal, Depends(require_reader)]
) -> None:
    """Change your own password; every other session of yours ends, this one stays signed in."""
    if principal.user is None or principal.session is None:
        raise ConflictError('No account exists: there is no password to change.')
    user = principal.user
    keys = (f'user:{name_key(user.username)}', _client_key(request))
    _check_limit(request, keys)
    with password_check(request):
        if not passwords.verify_password(user.password_hash, body.current):
            request.app.state.sign_in_limiter.record_failure(keys)
            raise InvalidFieldError(('current',), 'That is not your current password.')
        if problem := passwords.password_problem(user.username, body.new):
            raise InvalidFieldError(('new',), problem)
        new_hash = passwords.hash_password(body.new)
    users.set_password(conn, user.id, new_hash, keep_token=request.cookies.get(COOKIE), now=_now(request))
