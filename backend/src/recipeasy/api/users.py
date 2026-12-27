"""The owner's accounts (#47): list, create, change and delete them. Owners only; the first owner is made on the
server's terminal (`recipeasy-user`), never here, since this needs an owner already signed in."""

from datetime import UTC, datetime
from typing import Annotated, Self

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from recipeasy.api.auth import COOKIE, DENIED, Principal, now_of, password_check, require_owner
from recipeasy.api.deps import Connection
from recipeasy.api.errors import CONFLICT, NOT_FOUND
from recipeasy.auth import passwords
from recipeasy.domain.errors import ConflictError, InvalidFieldError, NotFoundError
from recipeasy.repositories import users
from recipeasy.repositories.users import Role

router = APIRouter(prefix='/api/users', tags=['users'])

OwnerPrincipal = Annotated[Principal, Depends(require_owner)]


class UserAccountOut(BaseModel):
    """An account as its owner manages it. Never its password hash."""

    id: str
    username: str
    role: Role
    disabled: bool
    created_at: datetime
    sessions: int = Field(description='Devices signed in now')
    last_seen_at: datetime | None = Field(description='When one of its sessions was last used (to the hour)')
    is_you: bool = Field(description='The account making this request')


class UserCreate(BaseModel):
    """A new account: 12 to 256 characters of password, not the username."""

    model_config = ConfigDict(extra='forbid')

    username: str = Field(max_length=200)
    password: str = Field(max_length=1024)
    role: Role


class UserChange(BaseModel):
    """What to change; at least one field. `password` resets it and signs the account out everywhere."""

    model_config = ConfigDict(extra='forbid')

    role: Role | None = None
    disabled: bool | None = Field(default=None, description='True signs the account out everywhere')
    password: str | None = Field(default=None, max_length=1024)

    @model_validator(mode='after')
    def _something(self) -> Self:
        if self.role is None and self.disabled is None and self.password is None:
            raise ValueError('give a role, disabled or a password to change')
        return self


def _parse_time(text: str) -> datetime:
    return datetime.strptime(text, '%Y-%m-%dT%H:%M:%S.%fZ').replace(tzinfo=UTC)


def _parse(text: str | None) -> datetime | None:
    return _parse_time(text) if text else None


def _out(activity: users.Activity, principal: Principal) -> UserAccountOut:
    user = activity.user
    return UserAccountOut(
        id=user.id,
        username=user.username,
        role=user.role,
        disabled=user.disabled,
        created_at=_parse_time(user.created_at),  # set by the database, never empty
        sessions=activity.sessions,
        last_seen_at=_parse(activity.last_seen_at),
        is_you=principal.user is not None and principal.user.id == user.id,
    )


def _one(request: Request, conn: Connection, user_id: str, principal: Principal) -> UserAccountOut:
    found = [a for a in users.list_activity(conn, now=now_of(request)) if a.user.id == user_id]
    if not found:  # deleted meanwhile by another owner
        raise NotFoundError(f'No account with id {user_id}.')
    return _out(found[0], principal)


def _accounts_exist(conn: Connection) -> None:
    """Refuse account changes while there are no accounts.

    With none, every request counts as an owner's without a session, so without this anyone on the network could
    make the first account (and lock the author out), or the author could make a reader first and leave no owner.
    The first owner is made on the server's terminal only.
    """
    if not users.has_users(conn):
        raise ConflictError('There are no accounts yet: create the first owner on the server with recipeasy-user.')


def _checked_hash(request: Request, username: str, password: str) -> str:
    if problem := passwords.password_problem(username, password):
        raise InvalidFieldError(('password',), problem)
    with password_check(request):
        return passwords.hash_password(password)


@router.get('', responses=DENIED)
def list_users(request: Request, conn: Connection, principal: OwnerPrincipal) -> list[UserAccountOut]:
    """Every account, with its devices signed in now."""
    return [_out(activity, principal) for activity in users.list_activity(conn, now=now_of(request))]


@router.post('', status_code=201, responses=DENIED | CONFLICT)
def create_user(request: Request, conn: Connection, body: UserCreate, principal: OwnerPrincipal) -> UserAccountOut:
    """Create an account; 409 if the name is taken, or while there are no accounts (the terminal makes the first)."""
    _accounts_exist(conn)
    username = users.clean_username(body.username)
    user = users.create_user(conn, username, _checked_hash(request, username, body.password), body.role)
    return _one(request, conn, user.id, principal)


@router.patch('/{user_id}', responses=DENIED | NOT_FOUND | CONFLICT)
def update_user(
    request: Request, conn: Connection, user_id: str, body: UserChange, principal: OwnerPrincipal
) -> UserAccountOut:
    """Change a role, disable or enable, or reset the password; 409 when it would leave no enabled owner."""
    _accounts_exist(conn)
    target = users.user_by_id(conn, user_id)
    password_hash = (
        _checked_hash(request, target.username, body.password)
        if target is not None and body.password is not None
        else None
    )
    yours = principal.user is not None and principal.user.id == user_id
    users.update_user(
        conn,
        user_id,
        now=now_of(request),
        role=body.role,
        disabled=body.disabled,
        password_hash=password_hash,
        # Resetting your own password here signs out your other devices, not this one.
        keep_token=request.cookies.get(COOKIE) if yours else None,
    )
    return _one(request, conn, user_id, principal)


@router.delete('/{user_id}', status_code=204, responses=DENIED | NOT_FOUND | CONFLICT)
def delete_user(conn: Connection, user_id: str, principal: OwnerPrincipal) -> None:
    """Delete an account and sign it out everywhere; 409 for the last enabled owner."""
    _accounts_exist(conn)
    users.delete_user(conn, user_id)
