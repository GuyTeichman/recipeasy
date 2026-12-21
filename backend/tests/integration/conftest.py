"""Golden-path integration tests (#222): each module runs one user flow through the real app, step after step.

Every test drives `create_app` over a real, migrated SQLite database in `tmp_path` through `TestClient`, builds its
state through the API the way the web app does (never a repository shortcut), and checks each step's result against
values worked out by hand in comments. Nothing reaches the network: pages come from the real fetcher over a mock
transport, and model providers are fakes at the provider interface. Every recipe here is invented.
"""

import socket

import pytest
from fastapi.testclient import TestClient

from recipeasy.main import create_app


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Fail any test that reaches for a real socket or real DNS, instead of quietly going online."""

    def refuse(*args, **kwargs):
        raise AssertionError('a test tried to use the real network')

    monkeypatch.setattr(socket, 'create_connection', refuse)
    monkeypatch.setattr(socket, 'getaddrinfo', refuse)


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / 'data'


@pytest.fixture
def app(data_dir):
    return create_app(data_dir=data_dir)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client
