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
from recipeasy.domain.errors import InvalidFieldError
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


def _parse(text: str | None) -> datetime | None:
    return datetime.strptime(text, '%Y-%m-%dT%H:%M:%S.%fZ').replace(tzinfo=UTC) if text else None


def _out(activity: users.Activity, principal: Principal) -> UserAccountOut:
    user = activity.user
    return UserAccountOut(
        id=user.id,
        username=user.username,
        role=user.role,
        disabled=user.disabled,
        created_at=_parse(user.created_at),
        sessions=activity.sessions,
        last_seen_at=_parse(activity.last_seen_at),
        is_you=principal.user is not None and principal.user.id == user.id,
    )


def _one(request: Request, conn: Connection, user_id: str, principal: Principal) -> UserAccountOut:
    [activity] = [a for a in users.list_activity(conn, now=now_of(request)) if a.user.id == user_id]
    return _out(activity, principal)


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
    """Create an account; 409 if the name is taken."""
    username = users.clean_username(body.username)
    user = users.create_user(conn, username, _checked_hash(request, username, body.password), body.role)
    return _one(request, conn, user.id, principal)


@router.patch('/{user_id}', responses=DENIED | NOT_FOUND | CONFLICT)
def update_user(
    request: Request, conn: Connection, user_id: str, body: UserChange, principal: OwnerPrincipal
) -> UserAccountOut:
    """Change a role, disable or enable, or reset the password; 409 when it would leave no enabled owner."""
    target = users.user_by_id(conn, user_id)
    password_hash = (
        _checked_hash(request, target.username, body.password) if target is not None and body.password else None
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
    users.delete_user(conn, user_id)
