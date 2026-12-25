"""Refuse a request sent to a name that is not this server's: DNS rebinding (#356).

The browser keeps other sites' pages from reading the app's answers by comparing names. A site can point a name of its
own (`elsewhere.example`) at this machine once its page is open, and then page and app share one name, `Origin` and
all. What the page cannot choose is the `Host` the browser sends: the name and port in the page's own address.

So a name is refused when anyone could have registered it and the browser connected straight to this server:

- **Names nobody else can point here** are always answered: IP addresses, `localhost`, a name without a dot, and the
  suffixes in `_SAFE_SUFFIXES`.
- **Another port than this server's own** means the browser connected to something else, which passed the request on:
  `tailscale serve`, another proxy, the Vite dev server. Over HTTPS the browser has checked the name there against the
  certificate; a rebound page always names this server's port. X-Forwarded-* headers prove nothing: a page can set them.
- **With a certificate of our own** (the mkcert fallback) every browser has checked the name already, so nothing is
  refused.

What is left is a name of the owner's own used on this server's own port over plain HTTP: RECIPEASY_ALLOWED_HOSTS.
"""

import ipaddress
import logging
import re
from collections.abc import Iterable

from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

log = logging.getLogger(__name__)

_HOST = re.compile(r'(\[[0-9a-f:.]+\]|[a-z0-9._-]+)(?::([0-9]{1,5}))?', re.ASCII | re.IGNORECASE)

# Nobody on the internet can register these, or choose what address one has. `.ts.net` names are Tailscale's own, for
# a tailnet's machines and its Funnel relays; the others are reserved for the machine or its local network (RFC 6761,
# 6762 and 8375, and ICANN's `.internal`).
_SAFE_SUFFIXES = ('.localhost', '.local', '.home.arpa', '.internal', '.ts.net')


def _is_safe(name: str) -> bool:
    if '.' not in name and ':' not in name:
        return True
    if name.endswith(_SAFE_SUFFIXES):
        return True
    try:
        ipaddress.ip_address(name.strip('[]'))
    except ValueError:
        return False
    return True


class HostCheck:
    """Answer 400 to a request for a name this server does not go by, whatever its path and whoever is signed in."""

    def __init__(self, app: ASGIApp, *, allowed: Iterable[str]) -> None:
        self.app = app
        self.allowed = frozenset(allowed)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http' or self._answers_to(scope):
            await self.app(scope, receive, send)
            return
        host = Headers(scope=scope).get('host', '')
        log.warning('Refused a request for the host %r', host)
        name = host.rpartition(':')[0] or host
        detail = (
            f'Recipeasy does not answer to the name "{name}". If it is an address of your own for Recipeasy, add it to '
            'RECIPEASY_ALLOWED_HOSTS in the .env file on the server, and restart Recipeasy.'
        )
        await JSONResponse(status_code=400, content={'detail': detail})(scope, receive, send)

    def _answers_to(self, scope: Scope) -> bool:
        host = Headers(scope=scope).get('host')
        if host is None:
            return True  # HTTP/1.0, so a script: every browser sends one
        if (parsed := _HOST.fullmatch(host)) is None:
            return False
        name = parsed[1].lower().removesuffix('.')
        if _is_safe(name) or name in self.allowed:
            return True
        # The port of the socket the request came in on. Without one in the Host the browser used its scheme's own,
        # and a browser that connected straight to this server did so over plain HTTP.
        _, own_port = scope.get('server') or (None, None)
        return int(parsed[2] or 80) != own_port
