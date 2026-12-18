"""Helpers for the access-control tests (#47): invented accounts, an HTTPS test client, a clock the test moves."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from recipeasy import db
from recipeasy.auth import passwords
from recipeasy.repositories import users

# The app's own origin in these tests. HTTPS, as through tailscale serve: the client keeps a Secure cookie only there.
ORIGIN = 'https://recipeasy.test'
OWNER = ('Dana', 'dana kitchen password')
READER = ('Ezra', 'ezra reading password')


class Clock:
    """A clock the test moves forward; installed as `app.state.clock`."""

    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 12, 18, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


def add_user(data_dir: Path, username: str, password: str, role: users.Role = 'owner') -> users.User:
    """Create an account straight in the database, as `recipeasy-user add` does."""
    conn = db.open_database(data_dir)
    try:
        return users.create_user(conn, username, passwords.hash_password(password), role)
    finally:
        conn.close()


def https_client(app: FastAPI, **kwargs) -> TestClient:
    """A test client on the app's HTTPS origin."""
    return TestClient(app, base_url=ORIGIN, **kwargs)


def sign_in(client: TestClient, account: tuple[str, str]) -> str:
    """Sign in on `client` (its cookie jar keeps the session); return the session's CSRF token."""
    response = client.post('/api/session', json={'username': account[0], 'password': account[1]})
    assert response.status_code == 200, response.text
    return response.json()['csrf_token']
