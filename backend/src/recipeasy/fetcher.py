"""Fetch a recipe page from a URL without letting the URL reach the home network (SSRF).

The URL is untrusted, and so is every redirect the site sends. Each hop is checked the same way:

- **Scheme:** http and https only.
- **Credentials:** a URL carrying a user name or password is refused; an import has no business logging in.
- **Ports:** only 80 and 443, the ports recipe sites are served on. Allowing any port on a public address
  would be safe for the home network, but would turn the importer into a port scanner of other people's
  machines and invite requests to non-web services (SMTP, Redis) that happen to be reachable.
- **Addresses:** the host name is resolved here, and every address it resolves to must be public (see
  `is_public_address`); one private address among public ones refuses the name outright.
- **Pinning:** the request is sent to the address that was checked, never re-resolved, so DNS rebinding (a
  name that answers public for the check and private for the connection) cannot slip past. The site still
  sees its own name, in the Host header and in TLS SNI, and its certificate is verified against that name.

Proxies from the environment are ignored, because a proxy would make its own, unchecked, connection.
The response must be a web page (HTML or XHTML), is read as a stream, and is cut off once its decoded size
passes the limit, so neither an endless body nor a gzip bomb can fill memory. Each network operation has a
timeout and the whole fetch, redirects included, has a deadline.

The page that comes back is still untrusted: it is data to extract a recipe from, never instructions.
"""

import ipaddress
import socket
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass

import httpx

ALLOWED_SCHEMES = frozenset({'http', 'https'})
ALLOWED_PORTS = frozenset({80, 443})
PAGE_MEDIA_TYPES = frozenset({'text/html', 'application/xhtml+xml'})
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
# Generic on purpose: it names the app, not the person running it or their version.
USER_AGENT = 'Mozilla/5.0 (compatible; Recipeasy)'
# Only encodings decoded here with a bound on the output; httpx would otherwise also offer br and zstd.
ACCEPT_ENCODING = 'gzip, deflate'

# NAT64 (RFC 6052) embeds an IPv4 address in its last 32 bits; `is_global` judges the prefix, not the
# address inside, so 64:ff9b::7f00:1 (127.0.0.1) would otherwise pass.
_NAT64 = ipaddress.ip_network('64:ff9b::/96')
# IPv4-compatible addresses (RFC 4291, deprecated): `is_global` calls ::127.0.0.1 global.
_IPV4_COMPATIBLE = ipaddress.ip_network('::/96')

Resolver = Callable[[str, int], list[str]]


class FetchError(Exception):
    """A URL that was refused or could not be fetched; the message says why in plain words."""


@dataclass(frozen=True)
class FetchLimits:
    """How far a fetch may go before it is abandoned."""

    # A recipe page is rarely over 1 MiB of HTML; 5 MiB leaves room for heavy pages without inviting abuse.
    max_bytes: int = 5 * 1024 * 1024
    max_redirects: int = 5
    # For each network operation: connecting, sending, and each read of the body.
    timeout_s: float = 10.0
    # For the whole fetch, redirects included, so a site trickling bytes cannot hold it open.
    total_timeout_s: float = 30.0


@dataclass(frozen=True)
class FetchedPage:
    """A fetched web page: its final URL (after redirects), media type, declared charset and raw body."""

    url: str
    media_type: str
    charset: str | None
    body: bytes


def resolve_host(host: str, port: int) -> list[str]:
    """Every address `host` resolves to, in the resolver's order, without duplicates."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def is_public_address(address: str) -> bool:
    """Whether `address` is a public unicast address: not private, loopback, link-local, multicast, CGNAT,
    reserved or unspecified, judged on the IPv4 address inside a mapped, compatible or NAT64 IPv6 one."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in _NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        elif ip in _IPV4_COMPATIBLE:
            return False
    # `is_global` excludes private, loopback, link-local, CGNAT, reserved, unspecified, documentation and
    # benchmarking ranges, 6to4 and Teredo; it lets some multicast through (224.0.1.1, ff0e::1).
    return ip.is_global and not ip.is_multicast


def fetch_page(
    url: str,
    *,
    limits: FetchLimits = FetchLimits(),  # noqa: B008 - frozen, so sharing the default is safe
    resolve: Resolver = resolve_host,
    transport: httpx.BaseTransport | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> FetchedPage:
    """Fetch the web page at `url`, refusing anything but a public http(s) page within `limits`.

    `resolve`, `transport` and `clock` are there for tests, which must not touch the network.
    """
    deadline = clock() + limits.total_timeout_s
    target = _checked_url(url)
    with httpx.Client(transport=transport, trust_env=False, follow_redirects=False) as client:
        for hop in range(limits.max_redirects + 1):
            response = _send(client, target, limits, deadline, resolve, clock)
            try:
                if response.status_code in REDIRECT_STATUSES:
                    if hop == limits.max_redirects:
                        raise FetchError(f'the site sent too many redirects (more than {limits.max_redirects})')
                    target = _redirect_target(target, response)
                    continue
                if not 200 <= response.status_code < 300:
                    raise FetchError(f'the site answered with status {response.status_code}')
                media_type, charset = _content_type(response)
                body = _read_body(response, limits, deadline, clock)
                return FetchedPage(url=str(target), media_type=media_type, charset=charset, body=body)
            except httpx.TimeoutException as error:
                raise FetchError('the site took too long to answer') from error
            except httpx.HTTPError as error:
                raise FetchError("the site's answer could not be read") from error
            finally:
                response.close()
    raise AssertionError('unreachable: the loop returns or raises')  # pragma: no cover


def _checked_url(url: str | httpx.URL) -> httpx.URL:
    """`url` parsed, if its scheme, credentials, port and host are all acceptable (addresses come later)."""
    try:
        parsed = httpx.URL(url)
    except httpx.InvalidURL as error:
        raise FetchError('that is not a valid web address') from error
    if parsed.scheme not in ALLOWED_SCHEMES:
        raise FetchError('only http and https addresses can be fetched')
    if parsed.userinfo:
        raise FetchError('addresses with a user name or password are not fetched')
    if parsed.port is not None and parsed.port not in ALLOWED_PORTS:
        raise FetchError(f'port {parsed.port} is not allowed: only the standard web ports, 80 and 443')
    if not parsed.raw_host:
        raise FetchError('the address has no host name')
    return parsed


def _public_addresses(url: httpx.URL, resolve: Resolver) -> list[str]:
    """The addresses to connect to for `url`, all of them checked to be public."""
    host = url.raw_host.decode('ascii')
    try:
        ipaddress.ip_address(host)
        addresses = [host]
    except ValueError:
        try:
            addresses = resolve(host, url.port or (443 if url.scheme == 'https' else 80))
        except OSError as error:
            raise FetchError(f'could not find the site {host}') from error
    if not addresses:
        raise FetchError(f'could not find the site {host}')
    for address in addresses:
        if not is_public_address(address):
            raise FetchError(f'{host} is not a public address, so it is not fetched')
    return addresses


def _send(
    client: httpx.Client,
    url: httpx.URL,
    limits: FetchLimits,
    deadline: float,
    resolve: Resolver,
    clock: Callable[[], float],
) -> httpx.Response:
    """Send a GET for `url` to the first of its vetted addresses that accepts a connection."""
    addresses = _public_addresses(url, resolve)
    host = url.raw_host.decode('ascii')
    headers = {
        'Host': url.netloc.decode('ascii'),
        'User-Agent': USER_AGENT,
        'Accept': 'text/html,application/xhtml+xml',
        'Accept-Encoding': ACCEPT_ENCODING,
    }
    for address in addresses:
        remaining = _remaining(deadline, clock)
        # A redirect's cookies were set for the pinned address, not the site; never send them on.
        client.cookies.clear()
        request = client.build_request(
            'GET',
            url.copy_with(host=address),
            headers=headers,
            extensions={'sni_hostname': host},
            timeout=min(limits.timeout_s, remaining),
        )
        try:
            return client.send(request, stream=True)
        except httpx.ConnectError:
            continue
        except httpx.TimeoutException as error:
            raise FetchError('the site took too long to answer') from error
        except httpx.HTTPError as error:
            raise FetchError("the site's answer could not be read") from error
    raise FetchError(f'could not connect to the site {host}')


def _remaining(deadline: float, clock: Callable[[], float]) -> float:
    remaining = deadline - clock()
    if remaining <= 0:
        raise FetchError('the site took too long to answer')
    return remaining


def _redirect_target(current: httpx.URL, response: httpx.Response) -> httpx.URL:
    location = response.headers.get('location')
    if not location:
        raise FetchError('the site sent a redirect without saying where to')
    try:
        # Relative to the site's own URL, not the pinned address the request actually went to.
        target = current.join(location)
    except httpx.InvalidURL as error:
        raise FetchError('the site redirected to an address that is not valid') from error
    return _checked_url(target)


def _content_type(response: httpx.Response) -> tuple[str, str | None]:
    media_type, _, params = response.headers.get('content-type', '').partition(';')
    media_type = media_type.strip().lower()
    if media_type not in PAGE_MEDIA_TYPES:
        raise FetchError(f'the address is not a web page (it is {media_type or "of no stated type"})')
    charset = None
    for param in params.split(';'):
        name, _, value = param.partition('=')
        if name.strip().lower() == 'charset':
            charset = value.strip().strip('"') or None
    return media_type, charset


def _read_body(response: httpx.Response, limits: FetchLimits, deadline: float, clock: Callable[[], float]) -> bytes:
    """The decoded body, read as a stream and abandoned as soon as it passes `limits.max_bytes`."""
    too_large = FetchError(f'the page is larger than {limits.max_bytes:,} bytes, so it is not fetched')
    declared = response.headers.get('content-length', '')
    if declared.isdigit() and int(declared) > limits.max_bytes:
        raise too_large
    decoder = _Decoder(response.headers.get('content-encoding', ''))
    body = bytearray()
    raw_size = 0
    try:
        # Raw bytes, decoded here rather than by httpx, so decompression itself is bounded.
        for chunk in response.iter_raw():
            _remaining(deadline, clock)
            # The wire size is capped too: bytes after the end of a gzip stream are never decoded.
            raw_size += len(chunk)
            if raw_size > limits.max_bytes:
                raise too_large
            body += decoder.decode(chunk, limits.max_bytes - len(body) + 1)
            if len(body) > limits.max_bytes:
                raise too_large
        body += decoder.flush()
    except zlib.error as error:
        raise FetchError('the page could not be decoded') from error
    if len(body) > limits.max_bytes:
        raise too_large
    return bytes(body)


class _Decoder:
    """Undo a Content-Encoding of identity, gzip or deflate, producing at most a given number of bytes a call."""

    def __init__(self, content_encoding: str):
        encoding = content_encoding.strip().lower()
        if encoding in ('', 'identity'):
            self._zlib = None
        elif encoding in ('gzip', 'x-gzip'):
            self._zlib = zlib.decompressobj(zlib.MAX_WBITS | 16)
        elif encoding == 'deflate':
            self._zlib = zlib.decompressobj(zlib.MAX_WBITS)
            # Some servers send raw deflate without the zlib header the standard asks for; like httpx, retry
            # as raw if the very first bytes are not zlib.
            self._first = True
        else:
            raise FetchError(f'the site sent the page in an encoding that was not asked for ({encoding})')
        self._deflate = encoding == 'deflate'

    def decode(self, data: bytes, max_length: int) -> bytes:
        """Decode `data`, returning at most `max_length` (at least 1) bytes; more pending means over a limit."""
        if self._zlib is None:
            return data
        if self._deflate and self._first:
            self._first = False
            try:
                return self._zlib.decompress(data, max_length)
            except zlib.error:
                self._zlib = zlib.decompressobj(-zlib.MAX_WBITS)
        return self._zlib.decompress(data, max_length)

    def flush(self) -> bytes:
        return b'' if self._zlib is None else self._zlib.flush()
