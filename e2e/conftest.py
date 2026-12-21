"""Browser end-to-end tests (#222): the flows whose bugs live between the web form and the server.

Each test gets its own server: `serve_app.py` in a child process, on a fresh data dir under pytest's tmp_path and a
free port (never 8000), serving the API and the built web app (`web/dist`, from `npm run build`). Chromium drives it,
and every server started here is stopped when its test ends. Only invented recipes, built by the tests themselves.
"""

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import Browser, Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEB_DIST = ROOT / 'web' / 'dist'
SERVE = Path(__file__).parent / 'serve_app.py'
START_TIMEOUT_S = 30


@dataclass
class Server:
    """A running app: its address, an HTTP client on it, and its data dir."""

    url: str
    api: httpx.Client
    data_dir: Path


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def start_server(data_dir: Path) -> tuple[subprocess.Popen, Server]:
    port = free_port()
    # Only what the tests decide: a developer's .env must not turn on backups, a model, TLS or sign-in here.
    env = os.environ | {
        'RECIPEASY_DATA_DIR': str(data_dir),
        'RECIPEASY_WEB_DIR': str(WEB_DIST),
        'RECIPEASY_BACKUP_DIR': '',
        'RECIPEASY_OFFSITE_REPO': '',
        'RECIPEASY_OFFSITE_PASSWORD_FILE': '',
        'RECIPEASY_TLS_CERT': '',
        'RECIPEASY_TLS_KEY': '',
        'RECIPEASY_REQUIRE_LOGIN': 'false',
        'RECIPEASY_EXTRACT_PROVIDER': 'none',
    }
    process = subprocess.Popen(
        [sys.executable, str(SERVE), '--data-dir', str(data_dir), '--port', str(port)], env=env, cwd=ROOT
    )
    url = f'http://127.0.0.1:{port}'
    api = httpx.Client(base_url=url, timeout=10)
    deadline = time.monotonic() + START_TIMEOUT_S
    while True:
        if process.poll() is not None:
            raise RuntimeError(f'the server exited with code {process.returncode} before it answered')
        try:
            if api.get('/api/health').status_code == 200:
                break
        except httpx.TransportError:
            pass
        if time.monotonic() > deadline:
            process.kill()
            raise RuntimeError(f'the server did not answer on {url} within {START_TIMEOUT_S} s')
        time.sleep(0.1)
    return process, Server(url, api, data_dir)


def stop_server(process: subprocess.Popen, server: Server) -> None:
    server.api.close()
    process.terminate()
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(10)


@pytest.fixture(scope='session', autouse=True)
def built_web_app() -> None:
    if not (WEB_DIST / 'index.html').is_file():
        pytest.exit('No built web app: run `npm ci && npm run build` in web/ first.', returncode=2)


@pytest.fixture
def start(tmp_path) -> Iterator:
    """Start a server on a fresh data dir; any number per test, each stopped when the test ends."""
    running: list[tuple[subprocess.Popen, Server]] = []

    def starter(name: str = 'data') -> Server:
        process, server = start_server(tmp_path / name)
        running.append((process, server))
        return server

    yield starter
    for process, server in running:
        stop_server(process, server)


@pytest.fixture
def server(start) -> Server:
    return start()


@pytest.fixture(scope='session')
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def page(browser) -> Iterator[Page]:
    """A fresh browser context (no cookies, storage or service worker from another test), phone-sized."""
    context = browser.new_context(viewport={'width': 390, 'height': 844}, accept_downloads=True)
    context.set_default_timeout(10_000)
    page = context.new_page()
    yield page
    context.close()
