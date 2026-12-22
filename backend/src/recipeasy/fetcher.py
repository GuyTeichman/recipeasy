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
- **One connection per hop:** each hop gets a fresh transport, so a connection opened (and authenticated by
  TLS) for one host is never reused for another host that happens to share its address.

Proxies from the environment are ignored, because a proxy would make its own, unchecked, connection.
The response must be a web page (HTML or XHTML), is read as a stream, and is cut off once its decoded size
passes the limit, so neither an endless body nor a gzip bomb can fill memory.

**Time.** Each network operation has a timeout, and the whole fetch has a hard deadline covering DNS,
connecting, the TLS handshake, the response headers and the body, across every redirect. It is enforced on
the socket itself (every read and write may wait only for the time left), because httpx's own timeouts apply
per read and restart on each one, so a server sending a header byte every few seconds would otherwise hold a
fetch for as long as it liked. DNS has no timeout of its own, so it runs on a helper thread that is abandoned
at the deadline.

`fetch_page` blocks (on DNS, the network and the deadline) for up to `FetchLimits.total_timeout_s`: call it from
a sync route, which FastAPI runs in a threadpool, or through `run_in_threadpool`, never directly from async code.

The page that comes back is still untrusted: it is data to extract a recipe from, never instructions.
"""

import ipaddress
import socket
import threading
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass

import httpcore
import httpx

ALLOWED_SCHEMES = frozenset({'http', 'https'})
ALLOWED_PORTS = frozenset({80, 443})
PAGE_MEDIA_TYPES = frozenset({'text/html', 'application/xhtml+xml'})
# A page's own photo of the dish (#220): only what the photo pipeline takes. It sniffs the bytes again anyway.
# `image/jpg` and `image/pjpeg` are what some servers call a JPEG; the photo pipeline reads the bytes, not the label.
IMAGE_MEDIA_TYPES = frozenset({'image/jpeg', 'image/jpg', 'image/pjpeg', 'image/png', 'image/webp'})
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
# Generic on purpose: it names the app, not the person running it or their version.
USER_AGENT = 'Mozilla/5.0 (compatible; Recipeasy)'
# Only encodings decoded here with a bound on the output; httpx would otherwise also offer br and zstd.
ACCEPT_ENCODING = 'gzip, deflate'
# Text from the server (its Content-Type) quoted in an error is cut to this many characters.
MAX_ECHOED_CHARS = 100
# DNS lookups that may run at once, abandoned ones included (see `_resolve_by`); past it a fetch is refused,
# so a resolver that hangs cannot pile up threads without bound.
MAX_LOOKUPS = 8
_LOOKUPS = threading.BoundedSemaphore(MAX_LOOKUPS)
# How many of those may be for photos: a page names many, and hosts that never resolve must leave room for the next
# page. Past it a photo waits its turn, since it is only ever offered and has its own time limit.
_PHOTO_LOOKUPS = threading.BoundedSemaphore(4)
_UNGUARDED = 'the fetch was stopped because its time limit could not be enforced'

# NAT64 (RFC 6052) embeds an IPv4 address in its last 32 bits; `is_global` judges the prefix, not the
# address inside, so 64:ff9b::7f00:1 (127.0.0.1) would otherwise pass.
_NAT64 = ipaddress.ip_network('64:ff9b::/96')
# Ranges `is_global` calls global although nothing public should be reached through them: IPv4-compatible
# (RFC 4291, deprecated; ::127.0.0.1), IPv4-translated (RFC 2765, SIIT; ::ffff:0:7f00:1) and the deprecated
# 6to4 relay anycast prefix (RFC 7526), and segment-routing SIDs (RFC 9602, 5f00::/16), which are not hosts.
# Site-local IPv6 (fec0::/10) is refused through `is_site_local`.
_REFUSED = (
    ipaddress.ip_network('::/96'),
    ipaddress.ip_network('::ffff:0:0:0/96'),
    ipaddress.ip_network('192.88.99.0/24'),
    ipaddress.ip_network('5f00::/16'),
)

Resolver = Callable[[str, int], list[str]]
Clock = Callable[[], float]


class FetchError(Exception):
    """A URL that was refused or could not be fetched; the message says why in plain words."""


@dataclass(frozen=True)
class FetchLimits:
    """How far a fetch may go before it is abandoned."""

    # A recipe page is rarely over 1 MiB of HTML; 5 MiB leaves room for heavy pages without inviting abuse.
    max_bytes: int = 5 * 1024 * 1024
    max_redirects: int = 5
    # For each network operation: connecting, the TLS handshake, sending, and each read.
    timeout_s: float = 10.0
    # For the whole fetch, DNS and redirects included, so a site trickling bytes cannot hold it open.
    total_timeout_s: float = 30.0


@dataclass(frozen=True)
class _Kind:
    """What a fetch is for: the types it takes, what it asks for, and what it calls one in an error."""

    media_types: frozenset[str]
    accept: str
    noun: str


_PAGE = _Kind(PAGE_MEDIA_TYPES, 'text/html,application/xhtml+xml', 'web page')
_IMAGE = _Kind(IMAGE_MEDIA_TYPES, 'image/jpeg,image/png,image/webp', 'image')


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
    """Whether `address` is a public unicast address: not private, loopback, link-local, site-local, multicast,
    CGNAT, reserved or unspecified, judged on the IPv4 address inside a mapped or NAT64 IPv6 one."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        # A zone id ties the address to one network interface of this machine; no public site needs one.
        if ip.scope_id is not None or ip.is_site_local:
            return False
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in _NAT64:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if any(ip in network for network in _REFUSED if network.version == ip.version):
        return False
    # `is_global` excludes private, loopback, link-local, CGNAT, reserved, unspecified, documentation and
    # benchmarking ranges, 6to4 and Teredo; it lets some multicast through (224.0.1.1, ff0e::1).
    return ip.is_global and not ip.is_multicast


def fetch_page(
    url: str,
    *,
    limits: FetchLimits = FetchLimits(),  # noqa: B008 - frozen, so sharing the default is safe
    resolve: Resolver = resolve_host,
    clock: Clock = time.monotonic,
    network: httpcore.NetworkBackend | None = None,
    transport: httpx.BaseTransport | None = None,
) -> FetchedPage:
    """Fetch the web page at `url`, refusing anything but a public http(s) page within `limits`. Blocks.

    `resolve`, `clock`, `network` (a fake httpcore network under httpx's real transport) and `transport` (an
    `httpx.MockTransport`, replacing the real one) are there for tests, which must not touch the network.
    """
    return _fetch(url, _PAGE, limits, resolve, clock, network, transport)


def fetch_image(
    url: str,
    *,
    limits: FetchLimits,
    resolve: Resolver = resolve_host,
    clock: Clock = time.monotonic,
    network: httpcore.NetworkBackend | None = None,
    transport: httpx.BaseTransport | None = None,
) -> FetchedPage:
    """Fetch the JPEG, PNG or WebP image at `url` (#220), with every rule `fetch_page` keeps: only public addresses,
    each redirect checked again, `limits` on bytes and time. Blocks. The body is untrusted: the photo pipeline
    checks and re-encodes it before anything keeps it."""
    return _fetch(url, _IMAGE, limits, resolve, clock, network, transport)


def _fetch(
    url: str,
    kind: _Kind,
    limits: FetchLimits,
    resolve: Resolver,
    clock: Clock,
    network: httpcore.NetworkBackend | None,
    transport: httpx.BaseTransport | None,
) -> FetchedPage:
    deadline = _Deadline(clock() + limits.total_timeout_s, clock)
    target = _checked_url(url)
    for hop in range(limits.max_redirects + 1):
        client, guard = _client(transport, network, deadline)
        with client:
            response = _send(client, guard, target, limits, deadline, resolve, kind)
            try:
                if response.status_code in REDIRECT_STATUSES:
                    if hop == limits.max_redirects:
                        raise FetchError(f'the site sent too many redirects (more than {limits.max_redirects})')
                    target = _redirect_target(target, response)
                    continue
                if not 200 <= response.status_code < 300:
                    raise FetchError(f'the site answered with status {response.status_code}')
                media_type, charset = _content_type(response, kind)
                body = _read_body(response, limits, deadline, kind.noun)
                return FetchedPage(url=str(target), media_type=media_type, charset=charset, body=body)
            except httpx.TimeoutException as error:
                raise FetchError('the site took too long to answer') from error
            except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError) as error:
                raise FetchError("the site's answer could not be read") from error
            finally:
                # Closing the client drops the connection too, unread redirect body and all.
                response.close()
    raise AssertionError('unreachable: the loop returns or raises')  # pragma: no cover


class _Deadline:
    """The moment the whole fetch must be over, by `clock`."""

    def __init__(self, at: float, clock: Clock):
        self.at, self.clock = at, clock

    def remaining(self) -> float:
        """Seconds left; past the deadline, a `FetchError`."""
        remaining = self.at - self.clock()
        if remaining <= 0:
            raise FetchError('the site took too long to answer')
        return remaining

    def cap(self, timeout: float | None, timeout_error: type[Exception]) -> float:
        """`timeout` cut to the time left, for one network operation; past the deadline, `timeout_error`."""
        remaining = self.at - self.clock()
        if remaining <= 0:
            raise timeout_error('the total time limit for the fetch was reached')
        return remaining if timeout is None else min(timeout, remaining)


class _DeadlineNetwork(httpcore.NetworkBackend):
    """An httpcore network whose every connect, handshake, read and write waits only for the time left."""

    def __init__(self, inner: httpcore.NetworkBackend, deadline: _Deadline):
        self._inner, self._deadline = inner, deadline
        # Set on every connect, so `_send` can check that the pool really went through this network.
        self.used = False

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.used = True
        timeout = self._deadline.cap(timeout, httpcore.ConnectTimeout)
        stream = self._inner.connect_tcp(host, port, timeout, local_address, socket_options)
        return _DeadlineStream(stream, self._deadline)

    def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise httpcore.ConnectError('unix sockets are never fetched')

    def sleep(self, seconds):
        self._inner.sleep(seconds)


class _DeadlineStream(httpcore.NetworkStream):
    def __init__(self, inner: httpcore.NetworkStream, deadline: _Deadline):
        self._inner, self._deadline = inner, deadline

    def read(self, max_bytes, timeout=None):
        return self._inner.read(max_bytes, self._deadline.cap(timeout, httpcore.ReadTimeout))

    def write(self, buffer, timeout=None):
        self._inner.write(buffer, self._deadline.cap(timeout, httpcore.WriteTimeout))

    def close(self):
        self._inner.close()

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        timeout = self._deadline.cap(timeout, httpcore.ConnectTimeout)
        return _DeadlineStream(self._inner.start_tls(ssl_context, server_hostname, timeout), self._deadline)

    def get_extra_info(self, info):
        return self._inner.get_extra_info(info)


def _client(
    transport: httpx.BaseTransport | None, network: httpcore.NetworkBackend | None, deadline: _Deadline
) -> tuple[httpx.Client, _DeadlineNetwork | None]:
    """A client for one hop (a fresh transport, so no connection is shared between hops), and the deadline
    network its connections must go through (None for a test's mock transport, which has no network)."""
    guard = None
    if transport is None:
        transport = httpx.HTTPTransport(retries=0)
        # httpx has no public way to choose httpcore's network; its connection pool reads this private attribute
        # when it opens a connection. Should a new httpcore rename it, assigning would only create a dead
        # attribute, so fail closed twice over: here if the attribute is gone, and in `_send` if a connection
        # was made without going through `guard`.
        pool = transport._pool
        if '_network_backend' not in vars(pool):
            raise FetchError(_UNGUARDED)
        guard = _DeadlineNetwork(network or pool._network_backend, deadline)
        pool._network_backend = guard
    return httpx.Client(transport=transport, trust_env=False, follow_redirects=False), guard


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
    if not _is_valid_host(parsed.raw_host.decode('ascii')):
        raise FetchError('that is not a valid web address')
    return parsed


def _is_valid_host(host: str) -> bool:
    """Whether `host` is an IP address or a DNS name of legal shape: at most 253 characters, labels of 1-63."""
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    name = host.removesuffix('.')
    return 0 < len(name) <= 253 and all(0 < len(label) <= 63 for label in name.split('.'))


def _public_addresses(url: httpx.URL, resolve: Resolver, deadline: _Deadline, *, photo: bool) -> list[str]:
    """The addresses to connect to for `url`, all of them checked to be public."""
    host = url.raw_host.decode('ascii')
    try:
        ipaddress.ip_address(host)
        addresses = [host]
    except ValueError:
        port = url.port or (443 if url.scheme == 'https' else 80)
        addresses = _resolve_by(resolve, host, port, deadline, photo=photo)
    if not addresses:
        raise FetchError(f'could not find the site {_echo(host)}')
    for address in addresses:
        if not is_public_address(address):
            raise FetchError(f'{_echo(host)} is not a public address, so it is not fetched')
    return addresses


def _resolve_by(resolve: Resolver, host: str, port: int, deadline: _Deadline, *, photo: bool) -> list[str]:
    """`resolve(host, port)`, given up on at the deadline.

    The lookup runs on a daemon thread because `getaddrinfo` cannot be interrupted; an abandoned lookup ends
    by itself when the system resolver gives up, and its answer is dropped. At most `MAX_LOOKUPS` run at once, a photo's
    within `_PHOTO_LOOKUPS` too.
    """
    lookups, photo_lookups = _LOOKUPS, _PHOTO_LOOKUPS  # an abandoned lookup gives back the very slots it took
    if photo and not photo_lookups.acquire(timeout=deadline.remaining()):
        raise FetchError('the site took too long to answer')

    def release() -> None:
        lookups.release()
        if photo:
            photo_lookups.release()

    if not lookups.acquire(blocking=False):
        if photo:
            photo_lookups.release()
        raise FetchError('too many lookups are already in progress; try again shortly')
    outcome: list = []

    def run() -> None:
        try:
            outcome.append(resolve(host, port))
        except Exception as error:  # noqa: BLE001 - anything the resolver raises means the name was not found
            outcome.append(error)
        finally:
            release()

    worker = threading.Thread(target=run, name='resolve', daemon=True)
    try:
        worker.start()
    except BaseException:
        release()
        raise
    worker.join(max(deadline.at - deadline.clock(), 0))
    if not outcome:
        raise FetchError('the site took too long to answer')
    if isinstance(outcome[0], Exception):
        raise FetchError(f'could not find the site {_echo(host)}') from outcome[0]
    return outcome[0]


def _send(
    client: httpx.Client,
    guard: _DeadlineNetwork | None,
    url: httpx.URL,
    limits: FetchLimits,
    deadline: _Deadline,
    resolve: Resolver,
    kind: _Kind,
) -> httpx.Response:
    """Send a GET for `url` to the first of its vetted addresses that accepts a connection."""
    deadline.remaining()  # a redirect hop is not even resolved once the time is up
    addresses = _public_addresses(url, resolve, deadline, photo=kind is _IMAGE)
    host = url.raw_host.decode('ascii')
    headers = {
        'Host': url.netloc.decode('ascii'),
        'User-Agent': USER_AGENT,
        'Accept': kind.accept,
        'Accept-Encoding': ACCEPT_ENCODING,
    }
    for address in addresses:
        try:
            request = client.build_request(
                'GET',
                url.copy_with(host=address),
                headers=headers,
                extensions={'sni_hostname': host},
                timeout=min(limits.timeout_s, deadline.remaining()),
            )
            response = client.send(request, stream=True)
        except httpx.ConnectError:
            continue
        except httpx.TimeoutException as error:
            raise FetchError('the site took too long to answer') from error
        except (httpx.HTTPError, httpx.InvalidURL, httpx.StreamError) as error:
            raise FetchError("the site's answer could not be read") from error
        # Each hop has a fresh pool, so its one connection must have been opened through `guard`.
        if guard is not None and not guard.used:
            response.close()
            raise FetchError(_UNGUARDED)
        return response
    raise FetchError(f'could not connect to the site {_echo(host)}')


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


def _echo(text: str) -> str:
    """Server-controlled `text`, cut short enough to quote in an error message."""
    return text if len(text) <= MAX_ECHOED_CHARS else text[:MAX_ECHOED_CHARS] + '…'


def _content_type(response: httpx.Response, kind: _Kind) -> tuple[str, str | None]:
    media_type, _, params = response.headers.get('content-type', '').partition(';')
    media_type = media_type.strip().lower()
    if media_type not in kind.media_types:
        article = 'an' if kind.noun[0] in 'aeiou' else 'a'
        stated = _echo(media_type) or 'of no stated type'
        raise FetchError(f'the address is not {article} {kind.noun} (it is {stated})')
    charset = None
    for param in params.split(';'):
        name, _, value = param.partition('=')
        if name.strip().lower() == 'charset':
            charset = value.strip().strip('"') or None
    return media_type, charset


def _read_body(response: httpx.Response, limits: FetchLimits, deadline: _Deadline, noun: str = 'web page') -> bytes:
    """The decoded body, read as a stream and abandoned as soon as it passes `limits.max_bytes`."""
    what = 'page' if noun == 'web page' else noun
    too_large = FetchError(f'the {what} is larger than {limits.max_bytes:,} bytes, so it is not fetched')
    declared = response.headers.get('content-length', '')
    if declared.isdigit() and int(declared) > limits.max_bytes:
        raise too_large
    decoder = _Decoder(response.headers.get('content-encoding', ''))
    body = bytearray()
    raw_size = 0
    try:
        # Raw bytes, decoded here rather than by httpx, so decompression itself is bounded.
        for chunk in response.iter_raw():
            deadline.remaining()
            # The wire size is capped too: bytes after the end of a gzip stream are never decoded.
            raw_size += len(chunk)
            if raw_size > limits.max_bytes:
                raise too_large
            body += decoder.decode(chunk, limits.max_bytes - len(body) + 1)
            if len(body) > limits.max_bytes:
                raise too_large
        body += decoder.flush()
    except zlib.error as error:
        raise FetchError(f'the {what} could not be decoded') from error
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
