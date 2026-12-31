"""Who may talk to the web interface: the host check, the forged-request check, the headers."""

from __future__ import annotations

import hmac
import ipaddress
import logging
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import parse_qs

from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from agentos.core.logctx import log_event

_events = logging.getLogger("agentos.events")

MAX_FORM_BYTES = 64 * 1024
PUBLIC_ORIGIN = (
    "agentos.public_origin"  # set by the guard on a request that came by the public host
)

_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; "
    "connect-src 'self'; manifest-src 'self'; form-action 'self'; frame-ancestors 'none'; "
    "base-uri 'none'"
)
SECURITY_HEADERS = [
    (b"content-security-policy", _CSP.encode()),
    (b"x-frame-options", b"DENY"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"same-origin"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"permissions-policy", b"microphone=(), camera=(), geolocation=()"),
]
_HEADER_NAMES = {name for name, _ in SECURITY_HEADERS}


@dataclass(frozen=True, slots=True)
class WebSettings:
    """The address and port the server listens on, and the https address a proxy serves it at."""

    host: str
    port: int
    public_url: str = ""

    @property
    def public_host(self) -> str:
        """The proxy's host name, or an empty text when there is no public address."""
        return self.public_url.removeprefix("https://")


def _authority(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def _allowed_hosts(settings: WebSettings) -> frozenset[str]:
    names = {settings.host}
    try:
        if ipaddress.ip_address(settings.host).is_loopback:
            names |= {"localhost", "127.0.0.1"}
    except ValueError:
        pass  # a name, not an address: only itself
    own = {_authority(name, settings.port) for name in names}
    return frozenset(own | {settings.public_host} if settings.public_url else own)


def log_refusal(address: str, reason: str) -> None:
    """Counts one refused request in the logs: the address and the reason, nothing else."""
    log_event(_events, "web_refused", logging.WARNING, address=address, reason=reason)


def _refuse(address: str, reason: str, status: int) -> Response:
    log_refusal(address, reason)
    return Response(status_code=status)


class Guard:
    """Plain ASGI middleware: refuses a wrong `Host` and adds the security headers to every
    response, without holding any of a streamed response back."""

    def __init__(self, app: ASGIApp, settings: WebSettings) -> None:
        self._app = app
        self._allowed = _allowed_hosts(settings)
        self._public_host = settings.public_host

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def secured(message: Message) -> None:
            if message["type"] == "http.response.start":
                kept = [(k, v) for k, v in message["headers"] if k.lower() not in _HEADER_NAMES]
                message = {**message, "headers": [*kept, *SECURITY_HEADERS]}
            await send(message)

        hosts = [value for name, value in scope["headers"] if name == b"host"]
        host = hosts[0].decode("latin-1").lower() if len(hosts) == 1 else None
        if host is not None and host in self._allowed:
            if host == self._public_host:
                scope[PUBLIC_ORIGIN] = f"https://{host}"  # the proxy's TLS is the origin people see
            await self._app(scope, receive, secured)
            return
        client = scope.get("client")
        refusal = _refuse(client[0] if client else "unknown", "host", 421)
        await refusal(scope, receive, secured)


class FormTokens:
    """The per-session form token: an HMAC of the session cookie under a key made at start-up.

    The token is worked out again each time it is needed; it is never stored or logged.
    """

    def __init__(self) -> None:
        self._key = secrets.token_bytes(32)

    def issue(self, cookie: str) -> str:
        return hmac.new(self._key, cookie.encode(), sha256).hexdigest()


async def read_form(request: Request, limit: int = MAX_FORM_BYTES) -> dict[str, str]:
    """The fields of a URL-encoded form body; a body over `limit` bytes counts as empty."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            return {}
    fields = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
    return {name: values[-1] for name, values in fields.items()}


def check_post(request: Request, form: Mapping[str, str], expected_token: str) -> Response | None:
    """None if the POST may go on; else the 403 to send, after logging why.

    It needs an `Origin` equal to this server's own origin (`https://` and the public host
    when the request came that way) and the session's form token in the
    form's `form_token` field.
    """
    address = request.client.host if request.client else "unknown"
    host = request.headers.get("host")
    own = request.scope.get(PUBLIC_ORIGIN) or f"{request.url.scheme}://{host}".lower()
    if host is None or request.headers.get("origin") != own:
        return _refuse(address, "origin", 403)
    sent = form.get("form_token", "")
    if not hmac.compare_digest(sent.encode(), expected_token.encode()):
        return _refuse(address, "form_token", 403)
    return None
