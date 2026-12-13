"""Errors the persistence layer raises in domain terms, so callers never have to read sqlite3 messages.

The API maps them onto HTTP statuses: `NotFoundError` -> 404, `ConflictError` (and subclasses) -> 409,
`InvalidFieldError` -> 422 pointing at the offending field.
"""


class NotFoundError(Exception):
    """The requested entity does not exist."""


class ConflictError(Exception):
    """The write clashes with data already stored (a taken name, a row still in use, a cycle)."""


class NameTakenError(ConflictError):
    """The name or alias is already used by another entry."""


class InUseError(ConflictError):
    """The entity is still referenced by other rows, so deleting it is refused."""


class CycleError(ConflictError):
    """The change would make an entity its own ancestor."""


class LimitReachedError(ConflictError):
    """The write would take a collection past its limit (a step's seventh photo)."""


class InvalidFieldError(ValueError):
    """One field of the input is invalid on its own terms (blank, repeated, or naming nothing that exists)."""

    def __init__(self, loc: tuple[str | int, ...], message: str) -> None:
        super().__init__(message)
        self.loc = loc
        self.message = message


class UnreadableError(ConflictError):
    """A stored row this Recipeasy cannot read, such as a patch written in a newer format version."""
