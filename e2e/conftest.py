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
RESULTS = Path(__file__).parent / 'test-results'


@dataclass
class Server:
    """A running app: its address, an HTTP client on it, and its data dir."""

    url: str
    api: httpx.Client
    data_dir: Path


def free_port() -> int:
    # Freed before the server binds it: fine while the tests run one at a time, as they do.
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def start_server(
    data_dir: Path, model_reply: Path | None = None, *, claude_default: bool = False, model_hold: Path | None = None
) -> tuple[subprocess.Popen, Server]:
    port = free_port()
    # Only what the tests decide: no setting of the developer's (backups, a model, TLS, sign-in) reaches the server,
    # from the shell here, nor from the .env, which serve_app.py turns off. Every other setting has its default.
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith('RECIPEASY_')}
    env |= {'RECIPEASY_DATA_DIR': str(data_dir), 'RECIPEASY_WEB_DIR': str(WEB_DIST)}
    model = [] if model_reply is None else ['--model-reply', str(model_reply)]
    if claude_default:
        model.append('--claude-default')
    if model_hold is not None:
        model += ['--model-hold', str(model_hold)]
    process = subprocess.Popen(
        [sys.executable, str(SERVE), '--data-dir', str(data_dir), '--port', str(port), *model], env=env, cwd=ROOT
    )
    url = f'http://127.0.0.1:{port}'
    server = Server(url, httpx.Client(base_url=url, timeout=10), data_dir)
    try:
        wait_until_up(process, server)
    except BaseException:
        stop_server(process, server)
        raise
    return process, server


def wait_until_up(process: subprocess.Popen, server: Server) -> None:
    deadline = time.monotonic() + START_TIMEOUT_S
    while True:
        if process.poll() is not None:
            raise RuntimeError(f'the server exited with code {process.returncode} before it answered')
        try:
            if server.api.get('/api/health').status_code == 200:
                return
        except httpx.TransportError:
            pass
        if time.monotonic() > deadline:
            raise RuntimeError(f'the server did not answer on {server.url} within {START_TIMEOUT_S} s')
        time.sleep(0.1)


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
    """Start a server on a fresh data dir; any number per test, each stopped when the test ends. `model_reply`: a
    file the mocked models on this PC answer every reading with (`serve_app.InventedModel`); with `claude_default`,
    Claude, out of credits, is the default beside them; with `model_hold`, a reading on this PC waits while that file
    is there (#360)."""
    running: list[tuple[subprocess.Popen, Server]] = []

    def starter(
        name: str = 'data',
        model_reply: Path | None = None,
        *,
        claude_default: bool = False,
        model_hold: Path | None = None,
    ) -> Server:
        process, server = start_server(
            tmp_path / name, model_reply, claude_default=claude_default, model_hold=model_hold
        )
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


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """Keep each phase's report on the test, so the `page` fixture knows whether the test failed."""
    report = yield
    setattr(item, f'report_{report.when}', report)
    return report


@pytest.fixture
def page(browser, request) -> Iterator[Page]:
    """A fresh browser context (no cookies, storage or service worker from another test), phone-sized.

    Traced: a failed test leaves its Playwright trace (screens, DOM, network) in e2e/test-results/, for CI to keep.
    Only invented data is ever on these pages.
    """
    context = browser.new_context(viewport={'width': 390, 'height': 844}, accept_downloads=True)
    context.set_default_timeout(10_000)
    context.tracing.start(screenshots=True, snapshots=True)
    page = context.new_page()
    yield page
    report = getattr(request.node, 'report_call', None)
    if report is not None and report.failed:
        RESULTS.mkdir(exist_ok=True)
        context.tracing.stop(path=RESULTS / f'{request.node.name}.zip')
    else:
        context.tracing.stop()
    context.close()
