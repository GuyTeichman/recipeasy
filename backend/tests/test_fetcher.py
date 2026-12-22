"""The safe URL fetcher: only public http(s) addresses, pinned to the vetted IP, with every limit enforced.

No test touches the network: DNS is a fake resolver, and HTTP is either an `httpx.MockTransport` or httpx's real
transport and httpcore's real HTTP/1.1 and TLS-handshake code over a fake network backend, all injected.
"""

import gzip
import itertools
import socket
import ssl
import threading
import time
import zlib

import httpcore
import httpx
import pytest

from recipeasy import fetcher
from recipeasy.fetcher import FetchError, FetchLimits, fetch_image, fetch_page, is_public_address

PUBLIC_V4 = '93.184.216.34'
PUBLIC_V6 = '2606:2800:220:1::1'
OTHER_PUBLIC_V4 = '151.101.1.69'


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Fail any test that reaches for a real socket or real DNS, instead of quietly going online."""

    def refuse(*args, **kwargs):
        raise AssertionError('a test tried to use the real network')

    monkeypatch.setattr(socket, 'create_connection', refuse)
    monkeypatch.setattr(socket, 'getaddrinfo', refuse)


def resolver(table: dict[str, list[str]]):
    """A fake resolver answering from `table`, recording every lookup."""

    calls: list[tuple[str, int]] = []

    def resolve(host: str, port: int) -> list[str]:
        calls.append((host, port))
        if host not in table:
            raise OSError('no such host')
        return table[host]

    resolve.calls = calls
    return resolve


def html(body: bytes = b'<html>cake</html>', **headers: str) -> httpx.Response:
    return httpx.Response(
        200, headers={'content-type': 'text/html; charset=utf-8', **headers}, stream=httpx.ByteStream(body)
    )


def transport(handler):
    """A mock transport recording every request it receives."""

    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    mock = httpx.MockTransport(record)
    mock.requests = requests
    return mock


def fetch(url: str, handler=None, table=None, **kwargs):
    table = {'example.com': [PUBLIC_V4]} if table is None else table
    return fetch_page(
        url,
        resolve=kwargs.pop('resolve', resolver(table)),
        transport=kwargs.pop('transport', transport(handler or (lambda request: html()))),
        **kwargs,
    )


def refused(url: str, reason: str, handler=None, table=None, **kwargs) -> FetchError:
    with pytest.raises(FetchError) as caught:
        fetch(url, handler, table, **kwargs)
    assert reason in str(caught.value)
    return caught.value


# --- a successful fetch ---------------------------------------------------------------------------------------


def test_fetches_a_public_page_through_the_vetted_ip_with_host_and_sni_kept():
    mock = transport(lambda request: html(b'<html>pound cake</html>'))
    resolve = resolver({'example.com': [PUBLIC_V4]})

    page = fetch_page('https://example.com/recipes/pound-cake?x=1', resolve=resolve, transport=mock)

    assert page.url == 'https://example.com/recipes/pound-cake?x=1'
    assert page.body == b'<html>pound cake</html>'
    assert page.media_type == 'text/html'
    assert page.charset == 'utf-8'
    assert resolve.calls == [('example.com', 443)]
    (request,) = mock.requests
    # The connection goes to the IP that was checked, while the server still sees its own name.
    assert str(request.url) == f'https://{PUBLIC_V4}/recipes/pound-cake?x=1'
    assert request.headers['host'] == 'example.com'
    assert request.extensions['sni_hostname'] == 'example.com'
    assert request.method == 'GET'


def test_sends_a_generic_user_agent_and_asks_only_for_encodings_it_can_bound():
    mock = transport(lambda request: html())
    fetch('http://example.com/', transport=mock)
    (request,) = mock.requests
    assert request.headers['user-agent'] == 'Mozilla/5.0 (compatible; Recipeasy)'
    assert request.headers['accept-encoding'] == 'gzip, deflate'
    assert str(request.url) == f'http://{PUBLIC_V4}/'


def test_an_ipv6_address_is_bracketed_in_the_pinned_url():
    mock = transport(lambda request: html())
    fetch('https://example.com/a', table={'example.com': [PUBLIC_V6]}, transport=mock)
    assert str(mock.requests[0].url) == f'https://[{PUBLIC_V6}]/a'
    assert mock.requests[0].headers['host'] == 'example.com'


def test_xhtml_is_accepted_and_a_missing_charset_is_none():
    page = fetch('https://example.com/', lambda request: html(**{'content-type': 'application/xhtml+xml'}))
    assert page.media_type == 'application/xhtml+xml'
    assert page.charset is None


def test_a_public_ip_literal_is_fetched_without_dns():
    resolve = resolver({})
    mock = transport(lambda request: html())
    fetch(f'http://{PUBLIC_V4}/', resolve=resolve, transport=mock)
    assert resolve.calls == []
    assert mock.requests[0].headers['host'] == PUBLIC_V4


def test_an_unreachable_address_falls_back_to_the_next_vetted_one():
    def handler(request):
        if request.url.host == PUBLIC_V4:
            raise httpx.ConnectError('refused')
        return html()

    mock = transport(handler)
    fetch('https://example.com/', table={'example.com': [PUBLIC_V4, OTHER_PUBLIC_V4]}, transport=mock)
    assert [r.url.host for r in mock.requests] == [PUBLIC_V4, OTHER_PUBLIC_V4]


def test_gzip_and_deflate_bodies_are_decoded():
    gz = fetch('https://example.com/', lambda r: html(gzip.compress(b'<p>scone</p>'), **{'content-encoding': 'gzip'}))
    assert gz.body == b'<p>scone</p>'
    df = fetch('https://example.com/', lambda r: html(zlib.compress(b'<p>bun</p>'), **{'content-encoding': 'deflate'}))
    assert df.body == b'<p>bun</p>'


# --- refusals before any request ------------------------------------------------------------------------------


@pytest.mark.parametrize('url', ['ftp://example.com/', 'file:///etc/passwd', 'gopher://example.com/', 'example.com'])
def test_only_http_and_https_are_fetched(url):
    refused(url, 'only http and https')


@pytest.mark.parametrize('url', ['https://user:pw@example.com/', 'https://user@example.com/'])
def test_credentials_in_the_url_are_refused(url):
    refused(url, 'user name or password')


@pytest.mark.parametrize('url', ['https://example.com:8080/', 'http://example.com:22/', 'https://example.com:6379/'])
def test_only_the_standard_web_ports_are_reached(url):
    refused(url, 'port')


def test_an_explicit_standard_port_is_fine_and_kept_in_the_host_header():
    mock = transport(lambda request: html())
    fetch('http://example.com:443/', transport=mock)
    assert mock.requests[0].headers['host'] == 'example.com:443'


@pytest.mark.parametrize('url', ['https:///path', 'not a url at all', ''])
def test_a_url_without_a_host_is_refused(url):
    refused(url, '')


def test_a_name_that_does_not_resolve_is_refused():
    refused('https://nowhere.invalid/', 'could not find', table={})


@pytest.mark.parametrize(
    'address',
    [
        '127.0.0.1',  # loopback
        '10.1.2.3',  # private
        '172.16.0.1',  # private
        '192.168.1.1',  # private: the home router
        '169.254.169.254',  # link-local: cloud metadata
        '100.64.0.1',  # CGNAT (shared address space; Tailscale lives here)
        '0.0.0.0',  # unspecified
        '224.0.1.1',  # multicast (which `is_global` alone lets through)
        '240.0.0.1',  # reserved
        '255.255.255.255',  # broadcast
        '198.18.0.1',  # benchmarking
        '::1',  # loopback
        '::',  # unspecified
        'fe80::1',  # link-local
        'fc00::1',  # unique local
        'ff0e::1',  # global-scope multicast
        '::ffff:127.0.0.1',  # IPv4-mapped loopback
        '::ffff:192.168.1.1',  # IPv4-mapped private
        '::127.0.0.1',  # IPv4-compatible (deprecated), which `is_global` calls global
        '64:ff9b::7f00:1',  # NAT64 of 127.0.0.1
        '64:ff9b::c0a8:101',  # NAT64 of 192.168.1.1
        '2002:c0a8:101::1',  # 6to4
        '2001:db8::1',  # documentation
        'fec0::1',  # site-local (deprecated), which `is_global` calls global
        '::ffff:0:7f00:1',  # IPv4-translated 127.0.0.1, which `is_global` calls global
        '::ffff:0:c0a8:101',  # IPv4-translated 192.168.1.1
        '192.88.99.1',  # 6to4 relay anycast (deprecated), which `is_global` calls global
        '2606:4700::1%eth0',  # a global address with a zone id: tied to one interface of this machine
        'not-an-address',  # a resolver answer that is not an address at all
    ],
)
def test_non_public_addresses_are_refused(address):
    assert not is_public_address(address)
    mock = transport(lambda request: html())
    refused('https://evil.example/', 'not a public address', table={'evil.example': [address]}, transport=mock)
    assert mock.requests == []


@pytest.mark.parametrize('address', ['8.8.8.8', PUBLIC_V4, PUBLIC_V6, '::ffff:8.8.8.8', '64:ff9b::808:808'])
def test_public_addresses_are_allowed(address):
    assert is_public_address(address)


def test_a_private_ip_literal_is_refused():
    refused('http://192.168.1.1/admin', 'not a public address')
    refused('http://[::1]/', 'not a public address')


def test_one_private_address_among_public_ones_refuses_the_whole_name():
    # Picking the public one would leave a name that partly points home; refuse it outright instead.
    mock = transport(lambda request: html())
    table = {'mixed.example': [PUBLIC_V4, '10.0.0.5']}
    refused('https://mixed.example/', 'not a public address', table=table, transport=mock)
    assert mock.requests == []


# --- redirects ------------------------------------------------------------------------------------------------


def test_a_relative_redirect_is_followed_and_reported_as_the_final_url():
    def handler(request):
        if request.url.path == '/old':
            return httpx.Response(301, headers={'location': '/new'})
        return html(b'<p>moved</p>')

    mock = transport(handler)
    page = fetch('https://example.com/old', transport=mock)
    assert page.url == 'https://example.com/new'
    assert page.body == b'<p>moved</p>'
    assert [str(r.url) for r in mock.requests] == [f'https://{PUBLIC_V4}/old', f'https://{PUBLIC_V4}/new']
    assert [r.headers['host'] for r in mock.requests] == ['example.com', 'example.com']


def test_a_redirect_to_another_host_resolves_and_pins_that_host():
    def handler(request):
        if request.headers['host'] == 'example.com':
            return httpx.Response(302, headers={'location': 'https://cdn.example.org/page'})
        return html()

    mock = transport(handler)
    resolve = resolver({'example.com': [PUBLIC_V4], 'cdn.example.org': [OTHER_PUBLIC_V4]})
    page = fetch('https://example.com/', resolve=resolve, transport=mock)
    assert page.url == 'https://cdn.example.org/page'
    assert resolve.calls == [('example.com', 443), ('cdn.example.org', 443)]
    assert str(mock.requests[1].url) == f'https://{OTHER_PUBLIC_V4}/page'
    assert mock.requests[1].extensions['sni_hostname'] == 'cdn.example.org'


def test_a_redirect_into_a_private_address_is_refused_before_it_is_requested():
    def handler(request):
        return httpx.Response(302, headers={'location': 'http://router.lan/'})

    mock = transport(handler)
    table = {'example.com': [PUBLIC_V4], 'router.lan': ['192.168.1.1']}
    refused('https://example.com/', 'not a public address', table=table, transport=mock)
    assert len(mock.requests) == 1


def test_a_redirect_to_a_private_ip_literal_or_bad_scheme_is_refused():
    for location, reason in [
        ('http://169.254.169.254/latest/meta-data/', 'not a public address'),
        ('file:///etc/passwd', 'only http and https'),
        ('https://admin:pw@example.com/', 'user name or password'),
        ('https://example.com:2375/', 'port'),
    ]:
        refused(
            'https://example.com/', reason, lambda request, loc=location: httpx.Response(302, headers={'location': loc})
        )


@pytest.mark.parametrize('status', [301, 302, 303, 307, 308])
def test_every_redirect_status_is_followed(status):
    def handler(request):
        return httpx.Response(status, headers={'location': '/b'}) if request.url.path == '/a' else html()

    assert fetch('https://example.com/a', handler).url == 'https://example.com/b'


def test_redirects_are_capped():
    # Three allowed: /0 -> /1 -> /2 -> /3 is served; one more hop is refused.
    def handler(request):
        n = int(request.url.path[1:])
        return httpx.Response(302, headers={'location': f'/{n + 1}'}) if n < 3 else html()

    assert fetch('https://example.com/0', handler, limits=FetchLimits(max_redirects=3)).url == 'https://example.com/3'
    mock = transport(lambda request: httpx.Response(302, headers={'location': '/again'}))
    refused('https://example.com/0', 'too many redirects', transport=mock, limits=FetchLimits(max_redirects=3))
    assert len(mock.requests) == 4  # the first request and three followed hops


def test_a_redirect_without_a_location_is_refused():
    refused('https://example.com/', 'redirect', lambda request: httpx.Response(302))


# --- the response ---------------------------------------------------------------------------------------------


def test_an_error_status_is_refused_with_its_code():
    refused('https://example.com/', '404', lambda request: httpx.Response(404, headers={'content-type': 'text/html'}))


@pytest.mark.parametrize('content_type', ['application/pdf', 'image/png', 'application/json', 'text/plain', ''])
def test_only_web_pages_are_accepted(content_type):
    headers = {'content-type': content_type} if content_type else {}
    refused(
        'https://example.com/',
        'not a web page',
        lambda request: httpx.Response(200, headers=headers, stream=httpx.ByteStream(b'x')),
    )


def test_a_body_at_the_limit_is_kept_and_one_byte_over_is_refused():
    limits = FetchLimits(max_bytes=10)
    assert fetch('https://example.com/', lambda request: html(b'0123456789'), limits=limits).body == b'0123456789'
    refused('https://example.com/', 'larger than', lambda request: html(b'0123456789A'), limits=limits)


def test_a_declared_length_over_the_limit_is_refused_before_reading():
    def handler(request):
        return httpx.Response(
            200, headers={'content-type': 'text/html', 'content-length': '11'}, stream=httpx.ByteStream(b'0' * 11)
        )

    refused('https://example.com/', 'larger than', handler, limits=FetchLimits(max_bytes=10))


def test_an_endless_body_is_cut_off_at_the_limit():
    # The stream never ends, so this only returns if the fetcher stops reading once past the limit.
    def handler(request):
        return httpx.Response(200, headers={'content-type': 'text/html'}, content=itertools.repeat(b'x' * 1000))

    refused('https://example.com/', 'larger than', handler, limits=FetchLimits(max_bytes=5000))


def test_a_gzip_bomb_is_refused_on_its_decoded_size():
    # 1,000,000 zero bytes gzip to about 1 KB: small on the wire, far over a 10,000-byte limit decoded.
    bomb = gzip.compress(b'\0' * 1_000_000)
    assert len(bomb) < 10_000
    handler = lambda request: html(bomb, **{'content-encoding': 'gzip'})  # noqa: E731
    refused('https://example.com/', 'larger than', handler, limits=FetchLimits(max_bytes=10_000))


@pytest.mark.parametrize('encoding', ['br', 'zstd', 'gzip, gzip', 'compress'])
def test_an_encoding_it_did_not_ask_for_is_refused(encoding):
    refused('https://example.com/', 'encoding', lambda request: html(b'abc', **{'content-encoding': encoding}))


def test_a_corrupt_gzip_body_is_refused():
    refused('https://example.com/', 'could not be decoded', lambda r: html(b'not gzip', **{'content-encoding': 'gzip'}))


def test_a_timeout_is_refused_in_plain_words():
    def handler(request):
        raise httpx.ReadTimeout('slow')

    refused('https://example.com/', 'took too long', handler)


def test_the_whole_fetch_has_a_deadline_even_if_each_read_is_quick():
    # A fake clock that moves 4 s per reading: the 10 s total runs out while the body trickles in.
    ticks = itertools.count(step=4)

    def handler(request):
        return httpx.Response(200, headers={'content-type': 'text/html'}, content=itertools.repeat(b'x', 100))

    refused(
        'https://example.com/',
        'took too long',
        handler,
        clock=lambda: next(ticks),
        limits=FetchLimits(total_timeout_s=10),
    )


def test_a_site_that_cannot_be_reached_is_refused():
    def handler(request):
        raise httpx.ConnectError('refused')

    refused('https://example.com/', 'could not connect', handler)


def test_server_text_echoed_into_an_error_is_truncated():
    long_type = 'text/' + 'x' * 500
    handler = lambda request: httpx.Response(200, headers={'content-type': long_type}, stream=httpx.ByteStream(b'x'))  # noqa: E731
    error = refused('https://example.com/', 'not a web page', handler)
    # 100 characters of the media type and an ellipsis, inside the fixed wording around it.
    assert 'text/' + 'x' * 95 + '…' in str(error)
    assert 'x' * 96 not in str(error)


# --- the hard deadline ----------------------------------------------------------------------------------------


def test_a_slow_resolver_is_cut_off_at_the_deadline():
    release = threading.Event()

    def hanging(host, port):
        release.wait(10)
        return [PUBLIC_V4]

    start = time.monotonic()
    try:
        refused('https://example.com/', 'took too long', resolve=hanging, limits=FetchLimits(total_timeout_s=0.3))
    finally:
        release.set()
    assert time.monotonic() - start < 2


def test_a_redirect_hop_is_not_resolved_once_the_deadline_has_passed():
    now = [0.0]

    def handler(request):
        now[0] = 31.0  # the first hop used up the whole 30 s
        return httpx.Response(302, headers={'location': 'https://cdn.example.org/'})

    resolve = resolver({'example.com': [PUBLIC_V4], 'cdn.example.org': [OTHER_PUBLIC_V4]})
    refused('https://example.com/', 'took too long', handler, resolve=resolve, clock=lambda: now[0])
    assert resolve.calls == [('example.com', 443)]


# --- through httpx's real transport, over a fake network ------------------------------------------------------


class FakeStream(httpcore.NetworkStream):
    """A connection that serves `chunks` one read at a time, logging what httpcore does with it."""

    def __init__(self, backend: 'FakeNetwork', chunks: list[bytes]):
        self.backend, self.chunks = backend, list(chunks)

    def read(self, max_bytes, timeout=None):
        self.backend.log.append(('read', timeout))
        self.backend.on_read()
        return self.chunks.pop(0) if self.chunks else b''

    def write(self, buffer, timeout=None):
        self.backend.log.append(('write', buffer, timeout))

    def close(self):
        self.backend.log.append(('close',))

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        self.backend.log.append(('tls', server_hostname, ssl_context.check_hostname, ssl_context.verify_mode, timeout))
        self.backend.on_tls()
        return self

    def get_extra_info(self, info):
        return None


class FakeNetwork(httpcore.NetworkBackend):
    """A network backend handing out one scripted connection per connect, in order. No sockets."""

    def __init__(self, *connections: list[bytes], on_read=lambda: None, on_connect=lambda: None, on_tls=lambda: None):
        self.connections, self.log = list(connections), []
        self.on_read, self.on_connect, self.on_tls = on_read, on_connect, on_tls

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.log.append(('connect', host, port, timeout))
        self.on_connect()
        return FakeStream(self, self.connections.pop(0))

    def events(self, kind: str) -> list[tuple]:
        return [entry for entry in self.log if entry[0] == kind]


OK_RESPONSE = b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 4\r\n\r\ncake'


def test_the_real_transport_connects_to_the_vetted_ip_with_host_and_sni_and_a_verified_certificate():
    network = FakeNetwork([OK_RESPONSE])
    page = fetch_page('https://example.com/r', resolve=resolver({'example.com': [PUBLIC_V4]}), network=network)

    assert page.body == b'cake'
    (connect,) = network.events('connect')
    assert connect[1:3] == (PUBLIC_V4, 443)
    # TLS is negotiated for the site's name, with the certificate checked against it.
    assert [entry[:4] for entry in network.events('tls')] == [('tls', 'example.com', True, ssl.CERT_REQUIRED)]
    sent = b''.join(entry[1] for entry in network.events('write'))
    assert sent.startswith(b'GET /r HTTP/1.1\r\n')
    assert b'\r\nHost: example.com\r\n' in sent


def test_every_hop_gets_its_own_connection_and_tls_handshake():
    # Both names resolve to the same address. A pooled connection would carry the request for b.example over
    # the TLS session authenticated as a.example, so b.example's certificate would never be checked.
    redirect = b'HTTP/1.1 302 Found\r\nLocation: https://b.example/\r\nContent-Length: 0\r\n\r\n'
    # The first connection could serve both answers. Two things keep it from being reused: each hop has its own
    # transport, and an unread redirect body closes its connection. This fails only if both are lost.
    network = FakeNetwork([redirect, OK_RESPONSE], [OK_RESPONSE])
    table = {'a.example': [PUBLIC_V4], 'b.example': [PUBLIC_V4]}

    page = fetch_page('https://a.example/', resolve=resolver(table), network=network)

    assert page.url == 'https://b.example/'
    assert [entry[1:3] for entry in network.events('connect')] == [(PUBLIC_V4, 443), (PUBLIC_V4, 443)]
    assert [entry[1] for entry in network.events('tls')] == ['a.example', 'b.example']


def test_headers_trickling_in_are_cut_off_at_the_total_deadline():
    # Each read takes 0.2 s on a fake clock and brings one more header line, so no single read is slow; the
    # 1 s total allows five reads (0.2 s each) and refuses the sixth. Each read may wait at most
    # min(0.5 s per read, the time left): 0.5, 0.5, 0.5, 0.4, 0.2.
    now = [0.0]

    def tick():
        now[0] += 0.2

    head = b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n'
    network = FakeNetwork([head, *[b'X-Pad: a\r\n'] * 50, b'\r\n'], on_read=tick)
    limits = FetchLimits(timeout_s=0.5, total_timeout_s=1.0)

    with pytest.raises(FetchError, match='took too long'):
        fetch_page(
            'http://example.com/',
            limits=limits,
            resolve=resolver({'example.com': [PUBLIC_V4]}),
            network=network,
            clock=lambda: now[0],
        )

    assert [timeout for _, timeout in network.events('read')] == pytest.approx([0.5, 0.5, 0.5, 0.4, 0.2])
    assert network.events('connect')[0][3] == pytest.approx(0.5)


def test_an_https_fetch_caps_the_connect_handshake_writes_and_reads_by_the_time_left():
    # Fake clock: connecting takes 0.3 s, the TLS handshake 0.3 s, each read 0.2 s, writes no time; 1 s in all.
    # httpx is given min(10 s, 1 s) = 1 s per operation, and each is cut to the time left:
    # connect 1.0 (then at 0.3), handshake 0.7 (then at 0.6), every write 0.4, reads 0.4 (then at 0.8) and
    # 0.2 (then at 1.0); the third read is refused.
    now = [0.0]

    def advance(seconds):
        def tick():
            now[0] += seconds

        return tick

    head = b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n'
    network = FakeNetwork(
        [head, *[b'X-Pad: a\r\n'] * 50],
        on_connect=advance(0.3),
        on_tls=advance(0.3),
        on_read=advance(0.2),
    )

    with pytest.raises(FetchError, match='took too long'):
        fetch_page(
            'https://example.com/',
            limits=FetchLimits(timeout_s=10, total_timeout_s=1.0),
            resolve=resolver({'example.com': [PUBLIC_V4]}),
            network=network,
            clock=lambda: now[0],
        )

    assert [entry[3] for entry in network.events('connect')] == pytest.approx([1.0])
    assert [entry[4] for entry in network.events('tls')] == pytest.approx([0.7])
    writes = [entry[2] for entry in network.events('write')]
    assert writes and writes == pytest.approx([0.4] * len(writes))
    assert [timeout for _, timeout in network.events('read')] == pytest.approx([0.4, 0.2])


def test_the_real_transport_goes_through_the_deadline_network(monkeypatch):
    connects = []
    original = fetcher._DeadlineNetwork.connect_tcp

    def spy(self, host, port, *args, **kwargs):
        connects.append((host, port))
        return original(self, host, port, *args, **kwargs)

    monkeypatch.setattr(fetcher._DeadlineNetwork, 'connect_tcp', spy)
    client, guard = fetcher._client(None, FakeNetwork([OK_RESPONSE]), fetcher._Deadline(100.0, lambda: 0.0))
    assert isinstance(client._transport._pool._network_backend, fetcher._DeadlineNetwork)
    assert client._transport._pool._network_backend is guard
    client.close()

    fetch_page(
        'http://example.com/', resolve=resolver({'example.com': [PUBLIC_V4]}), network=FakeNetwork([OK_RESPONSE])
    )
    assert connects == [(PUBLIC_V4, 80)]


def test_a_connection_that_bypassed_the_deadline_network_is_refused(monkeypatch):
    # As if a new httpcore renamed the pool's backend attribute: the pool connects through the raw network,
    # and the deadline is silently gone. The fetch must notice and refuse rather than carry on unguarded.
    network = FakeNetwork([OK_RESPONSE])

    def create_connection(self, origin):
        return httpcore.HTTPConnection(origin=origin, ssl_context=self._ssl_context, network_backend=network)

    monkeypatch.setattr(httpcore.ConnectionPool, 'create_connection', create_connection)
    with pytest.raises(FetchError, match='time limit could not be enforced'):
        fetch_page('http://example.com/', resolve=resolver({'example.com': [PUBLIC_V4]}), network=network)
    assert network.events('connect')  # it did connect, unguarded, which is what was caught


def test_a_pool_without_the_expected_backend_attribute_is_refused(monkeypatch):
    original = httpcore.ConnectionPool.__init__

    def renamed(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self._backend_v2 = self.__dict__.pop('_network_backend')

    monkeypatch.setattr(httpcore.ConnectionPool, '__init__', renamed)
    network = FakeNetwork([OK_RESPONSE])
    with pytest.raises(FetchError, match='time limit could not be enforced'):
        fetch_page('http://example.com/', resolve=resolver({'example.com': [PUBLIC_V4]}), network=network)
    assert network.events('connect') == []


# --- malformed names, echoed hosts, lookups in flight ---------------------------------------------------------


@pytest.mark.parametrize(
    'url', ['https://a..b.com/', 'https://' + 'a' * 64 + '.com/', 'https://' + 'a.' * 127 + 'com/']
)
def test_a_malformed_host_name_is_refused_before_any_lookup(url):
    resolve = resolver({})
    refused(url, 'not a valid web address', resolve=resolve)
    assert resolve.calls == []


def test_a_resolver_failing_in_an_unexpected_way_is_reported_as_not_found():
    def broken(host, port):
        raise UnicodeError('label too long')

    refused('https://example.com/', 'could not find the site example.com', resolve=broken)


def test_a_long_host_from_a_redirect_is_cut_short_in_the_error():
    long_host = '.'.join(['a' * 60] * 4)  # 243 characters, every label legal
    handler = lambda request: httpx.Response(302, headers={'location': f'https://{long_host}/'})  # noqa: E731
    table = {'example.com': [PUBLIC_V4], long_host: ['10.0.0.1']}
    error = refused('https://example.com/', 'is not a public address', handler, table=table)
    assert long_host[:100] + '…' in str(error)
    assert long_host[:101] not in str(error)


def test_photo_lookups_that_hang_leave_room_for_a_page(monkeypatch):
    # Two captures at four photos at once, from hosts whose lookups never end: the next page is still found.
    monkeypatch.setattr(fetcher, '_LOOKUPS', threading.BoundedSemaphore(8))
    monkeypatch.setattr(fetcher, '_PHOTO_LOOKUPS', threading.BoundedSemaphore(4))
    release, asked = threading.Event(), []

    def hanging(host, port):
        asked.append(host)
        release.wait(10)
        return [PUBLIC_V4]

    def photo():
        with pytest.raises(FetchError, match='took too long'):
            fetch_image('https://photos.example/a.png', resolve=hanging, limits=FetchLimits(total_timeout_s=0.3))

    fetches = [threading.Thread(target=photo) for _ in range(8)]
    try:
        for thread in fetches:
            thread.start()
        for thread in fetches:
            thread.join(5)
        assert len(asked) == 4  # given up on, and still running
        assert fetch('https://example.com/').body == b'<html>cake</html>'
    finally:
        release.set()


def test_a_photo_waits_for_its_turn_to_look_up_its_site(monkeypatch):
    monkeypatch.setattr(fetcher, '_PHOTO_LOOKUPS', threading.BoundedSemaphore(1))
    png = lambda request: httpx.Response(200, headers={'content-type': 'image/png'}, stream=httpx.ByteStream(b'x'))  # noqa: E731
    found = []

    def slow(host, port):
        time.sleep(0.05)
        return [PUBLIC_V4]

    def photo():
        image = fetch_image(
            'https://photos.example/a.png', resolve=slow, limits=FetchLimits(), transport=httpx.MockTransport(png)
        )
        found.append(image.body)

    fetches = [threading.Thread(target=photo) for _ in range(3)]
    for thread in fetches:
        thread.start()
    for thread in fetches:
        thread.join(5)
    assert found == [b'x'] * 3


def test_lookups_still_running_are_capped(monkeypatch):
    # Two slots: two lookups that hang past their deadline keep theirs, so a third fetch is refused at once.
    assert fetcher.MAX_LOOKUPS == 8
    monkeypatch.setattr(fetcher, '_LOOKUPS', threading.BoundedSemaphore(2))
    release = threading.Event()

    def hanging(host, port):
        release.wait(10)
        return [PUBLIC_V4]

    try:
        for _ in range(2):
            refused('https://example.com/', 'took too long', resolve=hanging, limits=FetchLimits(total_timeout_s=0.1))
        refused('https://example.com/', 'too many lookups', resolve=hanging)
    finally:
        release.set()
    # Once the hung lookups end, their slots are free again.
    for _ in range(100):
        if fetcher._LOOKUPS.acquire(blocking=False):
            fetcher._LOOKUPS.release()
            break
        time.sleep(0.02)
    fetch('https://example.com/')
