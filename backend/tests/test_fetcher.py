"""The safe URL fetcher: only public http(s) addresses, pinned to the vetted IP, with every limit enforced.

No test touches the network: DNS is a fake resolver and HTTP is an `httpx.MockTransport`, both injected.
"""

import gzip
import itertools
import zlib

import httpx
import pytest

from recipeasy.fetcher import FetchError, FetchLimits, fetch_page, is_public_address

PUBLIC_V4 = '93.184.216.34'
PUBLIC_V6 = '2606:2800:220:1::1'
OTHER_PUBLIC_V4 = '151.101.1.69'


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
