"""How `recipeasy` serves: host and port, TLS for the mkcert fallback, and the scheme behind a proxy (#50).

These start a real uvicorn server on a free port, because TLS and the forwarded-header handling are uvicorn's,
not the app's: a TestClient would never exercise them.
"""

import re
import ssl
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import trustme
import uvicorn

from recipeasy import backup
from recipeasy.config import Settings
from recipeasy.main import STOP_WAITS_S, create_app, server_options
from recipeasy.services import reading_jobs


@contextmanager
def serving(options: dict[str, Any]) -> Iterator[int]:
    """Serve the app with these uvicorn options, on a free port in place of theirs; yield the port."""
    config = uvicorn.Config(create_app(), **{**options, 'port': 0, 'log_level': 'warning'})
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            raise RuntimeError('the server did not start')
        time.sleep(0.02)
    try:
        yield server.servers[0].sockets[0].getsockname()[1]
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_by_default_only_this_machine_can_connect_over_plain_http(monkeypatch):
    monkeypatch.delenv('RECIPEASY_HOST', raising=False)
    monkeypatch.delenv('RECIPEASY_PORT', raising=False)
    options = server_options(Settings(_env_file=None))
    assert options['host'] == '127.0.0.1'
    assert options['port'] == 8000
    assert 'ssl_certfile' not in options
    assert 'ssl_keyfile' not in options


def test_a_stop_waits_for_requests_a_reading_and_a_backup_within_what_the_service_allows(monkeypatch):
    """Each wait in turn (#360): systemd kills the server only once all of them could have run out."""
    monkeypatch.delenv('RECIPEASY_TLS_CERT', raising=False)
    assert server_options(Settings(_env_file=None))['timeout_graceful_shutdown'] == 10
    assert STOP_WAITS_S == (10, reading_jobs.STOP_WAIT_S, backup.STOP_TIMEOUT_S) == (10, 20, 60)
    unit = (Path(__file__).parents[2] / 'scripts' / 'recipeasy.service').read_text(encoding='utf-8')
    [limit] = re.findall(r'^TimeoutStopSec=(\d+)$', unit, re.MULTILINE)
    assert sum(STOP_WAITS_S) < int(limit) == 120


def test_host_and_port_come_from_the_environment(monkeypatch):
    monkeypatch.setenv('RECIPEASY_HOST', '0.0.0.0')
    monkeypatch.setenv('RECIPEASY_PORT', '8443')
    options = server_options(Settings(_env_file=None))
    assert (options['host'], options['port']) == ('0.0.0.0', 8443)


def test_forwarded_headers_are_trusted_only_from_this_machine(monkeypatch):
    # Even if FORWARDED_ALLOW_IPS is set in the environment: only a proxy on the host may say the scheme was https.
    monkeypatch.setenv('FORWARDED_ALLOW_IPS', '*')
    options = server_options(Settings(_env_file=None))
    assert options['proxy_headers'] is True
    assert options['forwarded_allow_ips'] == '127.0.0.1,::1'


def test_tls_options_are_passed_when_a_certificate_is_set(monkeypatch, tmp_path):
    monkeypatch.setenv('RECIPEASY_TLS_CERT', str(tmp_path / 'cert.pem'))
    monkeypatch.setenv('RECIPEASY_TLS_KEY', str(tmp_path / 'key.pem'))
    options = server_options(Settings(_env_file=None))
    assert options['ssl_certfile'] == str(tmp_path / 'cert.pem')
    assert options['ssl_keyfile'] == str(tmp_path / 'key.pem')


def test_behind_a_local_proxy_the_app_sees_https():
    # tailscale serve (and Caddy) set X-Forwarded-Proto: https when they proxy to 127.0.0.1. A redirect is absolute,
    # so the trailing-slash redirect shows the scheme the app saw: http here would be mixed content on the phone.
    with serving(server_options(Settings(_env_file=None))) as port:
        base = f'http://127.0.0.1:{port}'
        proxied = httpx.get(f'{base}/api/recipes/', headers={'X-Forwarded-Proto': 'https'}, follow_redirects=False)
        direct = httpx.get(f'{base}/api/recipes/', follow_redirects=False)
    assert proxied.status_code == 307
    assert proxied.headers['location'].startswith('https://')
    assert direct.headers['location'].startswith('http://')


def test_the_port_it_really_listens_on_tells_a_direct_request_from_a_proxied_one():
    # The Host check (#356) goes by the socket's own port, as uvicorn reports it.
    with serving(server_options(Settings(_env_file=None))) as port:
        statuses = {
            host: httpx.get(f'http://127.0.0.1:{port}/api/health', headers={'Host': host}).status_code
            for host in (
                f'127.0.0.1:{port}',  # the update scripts, curl, the host's browser
                f'elsewhere.example:{port}',  # a name rebound to this machine
                'pantry.tail0abc.ts.net',  # tailscale serve
                'recipes.example.com',  # another proxy
            )
        }
    assert list(statuses.values()) == [200, 400, 200, 200]


def test_with_a_certificate_set_the_app_serves_https(monkeypatch, tmp_path):
    # The mkcert fallback is configuration only: a certificate and key in .env, no code change. A test CA stands in
    # for mkcert's; its leaf covers the names mkcert would be asked for.
    ca = trustme.CA()
    leaf = ca.issue_cert('localhost', '127.0.0.1', 'recipeasy.home.arpa')
    cert, key = tmp_path / 'cert.pem', tmp_path / 'key.pem'
    leaf.cert_chain_pems[0].write_to_path(str(cert))
    leaf.private_key_pem.write_to_path(str(key))
    ca_file = tmp_path / 'ca.pem'
    ca.cert_pem.write_to_path(str(ca_file))
    monkeypatch.setenv('RECIPEASY_TLS_CERT', str(cert))
    monkeypatch.setenv('RECIPEASY_TLS_KEY', str(key))
    trusted = ssl.create_default_context(cafile=str(ca_file))

    # A TLS handshake on a busy CI runner (Windows, with every test worker going) can take longer than httpx's
    # 5-second default; the test checks what is served, not how fast.
    with serving(server_options(Settings(_env_file=None))) as port:
        response = httpx.get(f'https://127.0.0.1:{port}/api/health', verify=trusted, timeout=60)
        redirect = httpx.get(
            f'https://127.0.0.1:{port}/api/recipes/', verify=trusted, follow_redirects=False, timeout=60
        )
        # Any name on the certificate, whatever it is: the browser has checked it (#356).
        named = httpx.get(
            f'https://127.0.0.1:{port}/api/health',
            verify=trusted,
            headers={'Host': f'recipes.example.com:{port}'},
            timeout=60,
        )
        with pytest.raises(httpx.HTTPError):
            # Plain HTTP to a TLS port is refused, not served.
            httpx.get(f'http://127.0.0.1:{port}/api/health', timeout=5).raise_for_status()

    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}
    assert named.status_code == 200
    assert redirect.headers['location'].startswith('https://')
