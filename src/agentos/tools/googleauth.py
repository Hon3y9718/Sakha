"""Signing in to Google with the user's own OAuth client, and keeping the tokens safe.

The client ID, client secret and refresh token live only in the secret store and join the redactor
the moment they are read or received. The access token lives in memory only. This module names
three hosts: Google's sign-in page, its token address and its revoke address. Nothing Google sends
back is repeated in an error: a failure is reduced to a plain reason.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import re
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import TracebackType
from typing import Protocol, Self
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from agentos.core.secrets import Redactor, Secret, SecretError, SecretNotFoundError, SecretStore
from agentos.core.time import Clock

CLIENT_ID = "AGENTOS_GOOGLE_CLIENT_ID"
CLIENT_SECRET = "AGENTOS_GOOGLE_CLIENT_SECRET"
REFRESH_TOKEN = "AGENTOS_GOOGLE_REFRESH_TOKEN"

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"

EXPIRY_MARGIN_MS = 60_000  # a token this close to its end is renewed first
MAX_REQUEST_BYTES = 8192
_CODE = re.compile(r"[A-Za-z0-9._~/\-]{1,2048}")
_SIGN_IN_AGAIN = "run `agentos connect google`"
_REASONS = {
    "invalid_grant": f"Google no longer accepts this sign-in; {_SIGN_IN_AGAIN}",
    "invalid_client": f"Google did not accept the client ID or secret; {_SIGN_IN_AGAIN}",
}
_PAGE = (
    "HTTP/1.1 {status}\r\nContent-Type: text/plain; charset=utf-8\r\nConnection: close\r\n"
    "Content-Length: {length}\r\n\r\n{body}"
)


class GoogleAuthError(Exception):
    """The sign-in or a token step failed. The message is plain and holds no secret or reply."""


class Vault(SecretStore, Protocol):
    """A secret store that can also save: the keychain end of `LayeredSecretStore`."""

    def save(self, name: str, secret: Secret, /) -> bool:
        """Saves to the keychain; False if this machine has none."""
        ...


@dataclass(frozen=True)
class SignIn:
    """One sign-in attempt: the address to open, and what must come back with the code."""

    url: str
    state: str
    verifier: str = field(repr=False)


class LoopbackListener:
    """A listener on 127.0.0.1 that waits for the one redirect from Google and then closes."""

    def __init__(self, state: str) -> None:
        self._state = state
        self._server: asyncio.Server | None = None
        self._outcome = asyncio.get_running_loop().create_future()
        self.port = 0

    @property
    def redirect_uri(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def expect(self, state: str) -> None:
        """Replaces the state to wait for: the sign-in's own state is known only once a port is."""
        self._state = state

    async def __aenter__(self) -> Self:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        await self._close()

    async def wait_for_code(self, timeout: float) -> str:
        """The code from the one redirect; raises if it was refused or never came."""
        try:
            async with asyncio.timeout(timeout):
                code: str = await asyncio.shield(self._outcome)
        except TimeoutError:
            raise GoogleAuthError("no answer came from the browser in time") from None
        finally:
            await self._close()
        return code

    async def _close(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.close()
            await server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            try:
                async with asyncio.timeout(5.0):
                    head = await reader.readuntil(b"\r\n")
            except asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError:
                return  # a connection that never sent a request is not the redirect
            if self._outcome.done():
                return
            status, body = "400 Bad Request", "Sign-in was refused. Go back to the terminal."
            query = self._query(head.decode("ascii", errors="replace"))
            state = query.get("state", [""])[0]
            # a request with the wrong state is not Google's answer: keep waiting for it
            if hmac.compare_digest(state.encode(), self._state.encode()):
                try:
                    self._outcome.set_result(self._code(query))
                    status, body = "200 OK", "Signed in. You can close this tab."
                except GoogleAuthError as error:
                    self._outcome.set_exception(error)
            writer.write(_PAGE.format(status=status, length=len(body), body=body).encode("ascii"))
            with contextlib.suppress(ConnectionError):
                await writer.drain()
        finally:
            writer.close()
            if self._outcome.done() and self._server is not None:
                self._server.close()  # not awaited: it would wait for this very connection

    @staticmethod
    def _query(request_line: str) -> dict[str, list[str]]:
        parts = request_line.split(" ")
        return parse_qs(urlsplit(parts[1]).query) if len(parts) == 3 else {}

    @staticmethod
    def _code(query: dict[str, list[str]]) -> str:
        if "error" in query:
            raise GoogleAuthError("Google says access was not allowed")
        code = query.get("code", [""])[0]
        if not _CODE.fullmatch(code):
            raise GoogleAuthError("the sign-in came back without a usable code")
        return code


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class GoogleAuth:
    """The OAuth client for one user: sign-in, access token, refresh and revoke."""

    def __init__(
        self,
        vault: Vault,
        redactor: Redactor,
        clock: Clock,
        *,
        http: httpx.AsyncBaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._vault = vault
        self._redactor = redactor
        self._clock = clock
        self._http = http
        self._timeout = timeout
        self._used_codes = set[str]()
        self._access: str | None = None  # memory only
        self._expires_ms = 0
        self._lock = asyncio.Lock()

    def begin_sign_in(self, scopes: Sequence[str], redirect_uri: str) -> SignIn:
        """The address to open and the secrets that must match when Google answers."""
        parts = urlsplit(redirect_uri)
        if parts.scheme != "http" or parts.hostname != "127.0.0.1" or parts.port is None:
            raise GoogleAuthError("the sign-in must come back to http://127.0.0.1")
        verifier, state = _b64(secrets.token_bytes(48)), _b64(secrets.token_bytes(24))
        query = urlencode(
            {
                "client_id": self._read(CLIENT_ID),
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(scopes),
                "state": state,
                "code_challenge": _b64(hashlib.sha256(verifier.encode("ascii")).digest()),
                "code_challenge_method": "S256",
                "access_type": "offline",
                "prompt": "consent",
            }
        )
        return SignIn(f"{AUTH_URL}?{query}", state, verifier)

    async def exchange(self, code: str, verifier: str, redirect_uri: str) -> tuple[str, ...]:
        """Trades the code for tokens, saves the refresh token; returns the scopes granted."""
        if code in self._used_codes:
            raise GoogleAuthError("this sign-in code was already used")
        self._used_codes.add(code)
        async with self._lock:
            answer = await self._post(
                TOKEN_URL,
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "code_verifier": verifier,
                    "redirect_uri": redirect_uri,
                    "client_id": self._read(CLIENT_ID),
                    "client_secret": self._read(CLIENT_SECRET),
                },
            )
            refresh = self._received(answer.get("refresh_token"))
            if refresh is None:
                raise GoogleAuthError(
                    f"Google gave no refresh token; remove the app's access in your Google "
                    f"account and {_SIGN_IN_AGAIN}"
                )
            self._keep_access(answer)
            if not self._vault.save(REFRESH_TOKEN, Secret(refresh)):
                self._access = None
                raise GoogleAuthError("this machine has no keychain to keep the refresh token in")
        scope = answer.get("scope")
        return tuple(scope.split()) if isinstance(scope, str) else ()

    async def access_token(self) -> str:
        """The access token, renewed first if it is missing or about to end."""
        async with self._lock:
            if self._access is not None and self._clock.now().millis < (
                self._expires_ms - EXPIRY_MARGIN_MS
            ):
                return self._access
            return await self._refresh()

    async def renew(self) -> str:
        """A new access token now, because Google refused the one in use."""
        async with self._lock:
            return await self._refresh()

    async def revoke(self) -> None:
        """Asks Google to end the sign-in; the saved tokens are the caller's to delete."""
        async with self._lock:
            self._access = None
            await self._post(REVOKE_URL, {"token": self._read(REFRESH_TOKEN)}, revoking=True)

    async def _refresh(self) -> str:
        answer = await self._post(
            TOKEN_URL,
            {
                "grant_type": "refresh_token",
                "refresh_token": self._read(REFRESH_TOKEN),
                "client_id": self._read(CLIENT_ID),
                "client_secret": self._read(CLIENT_SECRET),
            },
        )
        return self._keep_access(answer)

    def _keep_access(self, answer: Mapping[str, object]) -> str:
        token, lifetime = self._received(answer.get("access_token")), answer.get("expires_in")
        if token is None or not isinstance(lifetime, int) or isinstance(lifetime, bool):
            raise GoogleAuthError("Google's answer was not a token")
        self._access = token
        self._expires_ms = self._clock.now().millis + lifetime * 1000
        return token

    def _received(self, value: object) -> str | None:
        """A token Google sent, in the redactor before anyone else sees it; None if absent."""
        if not isinstance(value, str):
            return None
        try:
            self._redactor.add(Secret(value))
        except SecretError:
            raise GoogleAuthError("Google's answer was not a token") from None
        return value

    def _read(self, name: str) -> str:
        try:
            secret = self._vault.get(name)
        except SecretNotFoundError:
            raise GoogleAuthError(f"Google is not set up; {_SIGN_IN_AGAIN}") from None
        self._redactor.add(secret)
        return secret.reveal()

    async def _post(
        self, url: str, form: Mapping[str, str], *, revoking: bool = False
    ) -> dict[str, object]:
        try:
            async with httpx.AsyncClient(
                transport=self._http, timeout=self._timeout, follow_redirects=False
            ) as client:
                reply = await client.post(url, data=form)
                body = await reply.aread()
        except httpx.HTTPError as error:
            raise GoogleAuthError(f"could not reach Google ({type(error).__name__})") from None
        if reply.status_code != 200:
            if revoking:
                raise GoogleAuthError("Google did not confirm the revoke")
            raise GoogleAuthError(_reason(reply.status_code, body))
        if revoking:
            return {}
        try:
            answer = json.loads(body)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise GoogleAuthError("Google's answer was not a token")
        return {str(k): v for k, v in answer.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]


def _reason(status: int, body: bytes) -> str:
    """A fixed sentence for the error code Google named, else only the status."""
    try:
        named = json.loads(body).get("error")
    except ValueError, AttributeError:
        named = None
    if isinstance(named, str) and named in _REASONS:
        return _REASONS[named]
    return f"Google refused the request (status {status})"
