"""Golden-path integration tests (#222): each module runs one user flow through the real app, step after step.

Every test drives `create_app` over a real, migrated SQLite database in `tmp_path` through `TestClient`, builds its
state through the API the way the web app does (never a repository shortcut), and checks each step's result against
values worked out by hand in comments. Nothing reaches the network: pages come from the real fetcher over a mock
transport, and a flow that needs a model uses a fake at the provider interface. Every recipe here is invented.
"""

import socket

import pytest
from fastapi.testclient import TestClient
from resolved_freshness import assert_fresh

from recipeasy import db
from recipeasy.main import create_app


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Fail any test that reaches for a real socket or real DNS, instead of quietly going online."""

    def refuse(*args, **kwargs):
        raise AssertionError('a test tried to use the real network')

    monkeypatch.setattr(socket, 'create_connection', refuse)
    monkeypatch.setattr(socket, 'getaddrinfo', refuse)
    # Raw sockets too, but for loopback: the event loop under TestClient pairs two local sockets (on Windows by
    # connecting one to the other on 127.0.0.1).
    real_connect = socket.socket.connect

    def loopback_only(sock, address):
        if isinstance(address, tuple) and address[0] in ('127.0.0.1', '::1', 'localhost'):
            return real_connect(sock, address)
        raise AssertionError(f'a test tried to use the real network: {address!r}')

    monkeypatch.setattr(socket.socket, 'connect', loopback_only)


@pytest.fixture(autouse=True)
def resolved_rows_fresh_after_the_flow(tmp_path):
    """After every flow, each database it wrote holds the resolved rows a full rebuild would make (#366)."""
    yield
    for path in sorted(tmp_path.rglob(db.DATABASE_FILENAME)):
        conn = db.connect(path)
        try:
            assert_fresh(conn)
        finally:
            conn.close()


@pytest.fixture
def app(data_dir):
    return create_app(data_dir=data_dir)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client
