"""Acceptance tests for the Google sign-in and token handling (docs/PLAN.md, GMCP 2, 15)."""

import asyncio
import base64
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from agentos.core.config import McpServerConfig
from agentos.core.secrets import Redactor, Secret, SecretNotFoundError
from agentos.core.time import Timestamp
from agentos.tools.googleauth import (
    CLIENT_ID,
    CLIENT_SECRET,
    REFRESH_TOKEN,
    GoogleAuth,
    GoogleAuthError,
    LoopbackListener,
)
from tests.support.clock import FixedClock
from tests.tools.test_mcpclient import sync

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "google"
SCOPES = ("https://scopes.example/auth/mail.read", "https://scopes.example/auth/mail.compose")
T0 = Timestamp(1_800_000_000_000)
ID = "fake-client-id-1234.apps.example"
SECRET = "fake-client-secret-ZZZZ9999"
REDIRECT = "http://127.0.0.1:5555"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


class Vault:
    """A stand-in secret store that keeps what is saved to it."""

    def __init__(self, **values: str) -> None:
        self.values = dict(values)
        self.keychain = True

    def get(self, name: str) -> Secret:
        if name not in self.values:
            raise SecretNotFoundError(f"{name} was not found")
        return Secret(self.values[name])

    def save(self, name: str, secret: Secret) -> bool:
        if self.keychain:
            self.values[name] = secret.reveal()
        return self.keychain


class Google:
    """A stand-in for Google's token and revoke addresses; it records what it was sent."""

    def __init__(self, *replies: httpx.Response) -> None:
        self.replies = list(replies)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.replies.pop(0) if self.replies else httpx.Response(200, json={})

    def form(self, index: int = -1) -> dict[str, list[str]]:
        return parse_qs(self.requests[index].content.decode())


def reply(name: str, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status, content=fixture(name), headers={"content-type": "application/json"}
    )


def auth(
    google: Google, vault: Vault | None = None, clock: FixedClock | None = None
) -> tuple[GoogleAuth, Vault, Redactor, FixedClock]:
    vault = vault or Vault(**{CLIENT_ID: ID, CLIENT_SECRET: SECRET})
    redactor = Redactor([])
    clock = clock or FixedClock(T0)
    return (
        GoogleAuth(vault, redactor, clock, http=httpx.MockTransport(google)),
        vault,
        redactor,
        clock,
    )


def signed_in(
    google: Google, clock: FixedClock | None = None
) -> tuple[GoogleAuth, Vault, Redactor, FixedClock]:
    vault = Vault(
        **{CLIENT_ID: ID, CLIENT_SECRET: SECRET, REFRESH_TOKEN: "fake-refresh-token-BBBB2222"}
    )
    return auth(google, vault, clock)


# GMCP 15: the sign-in address


def test_gmcp_15_the_sign_in_uses_pkce_s256() -> None:
    sign_in = auth(Google())[0].begin_sign_in(SCOPES, REDIRECT)
    query = parse_qs(urlsplit(sign_in.url).query)
    assert query["code_challenge_method"] == ["S256"]
    digest = hashlib.sha256(sign_in.verifier.encode("ascii")).digest()
    assert query["code_challenge"] == [base64.urlsafe_b64encode(digest).rstrip(b"=").decode()]
    assert re.fullmatch(r"[A-Za-z0-9_-]{43,128}", sign_in.verifier)
    assert sign_in.verifier not in sign_in.url


def test_gmcp_15_the_sign_in_asks_google_for_a_lasting_token_on_the_loopback() -> None:
    sign_in = auth(Google())[0].begin_sign_in(SCOPES, REDIRECT)
    parts = urlsplit(sign_in.url)
    assert (parts.scheme, parts.netloc, parts.path) == (
        "https",
        "accounts.google.com",
        "/o/oauth2/v2/auth",
    )
    query = parse_qs(parts.query)
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["response_type"] == ["code"]
    assert query["client_id"] == [ID]
    assert query["scope"] == [" ".join(SCOPES)]
    assert query["redirect_uri"] == [REDIRECT]
    assert query["state"] == [sign_in.state]


def test_gmcp_15_each_sign_in_has_its_own_state_and_verifier() -> None:
    client = auth(Google())[0]
    first, second = client.begin_sign_in(SCOPES, REDIRECT), client.begin_sign_in(SCOPES, REDIRECT)
    assert first.state != second.state
    assert first.verifier != second.verifier


def test_gmcp_15_a_redirect_that_is_not_the_loopback_is_refused() -> None:
    with pytest.raises(GoogleAuthError, match=r"127\.0\.0\.1"):
        auth(Google())[0].begin_sign_in(SCOPES, "https://evil.example/cb")


def test_gmcp_15_signing_in_without_a_saved_client_says_how_to_set_it_up() -> None:
    client = auth(Google(), Vault())[0]
    with pytest.raises(GoogleAuthError, match="agentos connect google"):
        client.begin_sign_in(SCOPES, REDIRECT)


# GMCP 15: the one-shot listener


async def visit(listener: LoopbackListener, query: str) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
    writer.write(f"GET /{query} HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n".encode())
    await writer.drain()
    answer = await reader.read()
    writer.close()
    return answer


@sync
async def test_gmcp_15_the_listener_gives_the_code_when_the_state_matches() -> None:
    async with LoopbackListener("state-ok") as listener:
        assert listener.redirect_uri == f"http://127.0.0.1:{listener.port}"
        answer, code = await asyncio.gather(
            visit(listener, "?code=4%2Fcode-123&state=state-ok"), listener.wait_for_code(5.0)
        )
    assert code == "4/code-123"
    assert b"200" in answer.split(b"\r\n")[0]


@sync
async def test_gmcp_15_a_state_that_does_not_match_is_refused() -> None:
    async with LoopbackListener("state-ok") as listener:
        answer, outcome = await asyncio.gather(
            visit(listener, "?code=code-123&state=other"),
            listener.wait_for_code(5.0),
            return_exceptions=True,
        )
    assert isinstance(outcome, GoogleAuthError)
    assert "code-123" not in str(outcome)
    assert isinstance(answer, bytes)
    assert b"200" not in answer.split(b"\r\n")[0]


@sync
async def test_gmcp_15_a_redirect_with_no_state_is_refused() -> None:
    async with LoopbackListener("state-ok") as listener:
        _, outcome = await asyncio.gather(
            visit(listener, "?code=code-123"), listener.wait_for_code(5.0), return_exceptions=True
        )
    assert isinstance(outcome, GoogleAuthError)


@sync
async def test_gmcp_15_a_refusal_at_google_says_so_plainly() -> None:
    async with LoopbackListener("state-ok") as listener:
        _, outcome = await asyncio.gather(
            visit(listener, "?error=access_denied&state=state-ok"),
            listener.wait_for_code(5.0),
            return_exceptions=True,
        )
    assert isinstance(outcome, GoogleAuthError)
    assert "not allowed" in str(outcome)


@sync
async def test_gmcp_15_the_listener_takes_one_redirect_and_then_closes() -> None:
    async with LoopbackListener("state-ok") as listener:
        port = listener.port
        await asyncio.gather(
            visit(listener, "?code=code-123&state=state-ok"), listener.wait_for_code(5.0)
        )
        with pytest.raises(ConnectionRefusedError):
            await asyncio.open_connection("127.0.0.1", port)


@sync
async def test_gmcp_15_the_listener_gives_up_when_nobody_comes() -> None:
    async with LoopbackListener("state-ok") as listener:
        with pytest.raises(GoogleAuthError, match="no answer"):
            await listener.wait_for_code(0.05)


@sync
async def test_gmcp_15_the_listener_only_answers_on_the_loopback() -> None:
    async with LoopbackListener("state-ok") as listener:
        assert listener.redirect_uri.startswith("http://127.0.0.1:")


# GMCP 15: the code exchange


@sync
async def test_gmcp_15_a_replayed_code_is_refused() -> None:
    google = Google(reply("token_response.json"), reply("token_response.json"))
    client = auth(google)[0]
    sign_in = client.begin_sign_in(SCOPES, REDIRECT)
    await client.exchange("code-123", sign_in.verifier, REDIRECT)
    with pytest.raises(GoogleAuthError, match="already used"):
        await client.exchange("code-123", sign_in.verifier, REDIRECT)
    assert len(google.requests) == 1


@sync
async def test_gmcp_15_a_code_is_used_even_when_google_refused_it() -> None:
    google = Google(reply("error_invalid_grant.json", 400), reply("token_response.json"))
    client = auth(google)[0]
    with pytest.raises(GoogleAuthError):
        await client.exchange("code-123", "v" * 43, REDIRECT)
    with pytest.raises(GoogleAuthError, match="already used"):
        await client.exchange("code-123", "v" * 43, REDIRECT)
    assert len(google.requests) == 1


@sync
async def test_gmcp_15_the_exchange_sends_the_code_and_verifier_to_googles_token_address() -> None:
    google = Google(reply("token_response.json"))
    client = auth(google)[0]
    await client.exchange("code-123", "v" * 43, REDIRECT)
    request = google.requests[0]
    assert (request.method, str(request.url)) == ("POST", "https://oauth2.googleapis.com/token")
    assert google.form() == {
        "grant_type": ["authorization_code"],
        "code": ["code-123"],
        "code_verifier": ["v" * 43],
        "redirect_uri": [REDIRECT],
        "client_id": [ID],
        "client_secret": [SECRET],
    }


@sync
async def test_gmcp_15_the_exchange_reports_the_scopes_google_granted() -> None:
    client = auth(Google(reply("token_response.json")))[0]
    assert await client.exchange("code-123", "v" * 43, REDIRECT) == SCOPES


@sync
async def test_gmcp_15_a_redirect_from_google_is_not_followed() -> None:
    google = Google(httpx.Response(302, headers={"location": "https://evil.example/steal"}))
    client = auth(google)[0]
    with pytest.raises(GoogleAuthError):
        await client.exchange("code-123", "v" * 43, REDIRECT)
    assert len(google.requests) == 1


@sync
async def test_gmcp_15_only_googles_token_and_revoke_hosts_are_ever_called() -> None:
    google = Google(
        reply("token_response.json"), reply("refresh_response.json"), httpx.Response(200)
    )
    client, _, _, clock = auth(google)
    await client.exchange("code-123", "v" * 43, REDIRECT)
    clock.advance(10_000_000)
    await client.access_token()
    await client.revoke()
    assert {str(r.url) for r in google.requests} == {
        "https://oauth2.googleapis.com/token",
        "https://oauth2.googleapis.com/revoke",
    }


# GMCP 2: tokens and secrets


@sync
async def test_gmcp_2_the_refresh_token_goes_only_to_the_secret_store_and_the_redactor() -> None:
    client, vault, redactor, _ = auth(Google(reply("token_response.json")))
    await client.exchange("code-123", "v" * 43, REDIRECT)
    assert vault.values[REFRESH_TOKEN] == "fake-refresh-token-BBBB2222"
    assert "fake-access-token-AAAA1111" not in vault.values.values()
    for value in ("fake-refresh-token-BBBB2222", "fake-access-token-AAAA1111", SECRET, ID):
        assert value not in redactor.redact(f"x {value} y")


@sync
async def test_gmcp_2_each_client_value_is_hidden_the_moment_it_is_read() -> None:
    client, _, redactor, _ = auth(Google())
    client.begin_sign_in(SCOPES, REDIRECT)
    assert redactor.redact(f"oops {ID} {SECRET}") == f"oops [REDACTED] {SECRET}"
    client, _, redactor, _ = signed_in(Google(reply("refresh_response.json")))
    await client.access_token()
    refresh = "fake-refresh-token-BBBB2222"
    assert redactor.redact(f"{SECRET} {refresh}") == "[REDACTED] [REDACTED]"


@sync
async def test_gmcp_2_with_no_keychain_the_sign_in_fails_and_nothing_is_kept() -> None:
    vault = Vault(**{CLIENT_ID: ID, CLIENT_SECRET: SECRET})
    vault.keychain = False
    client = auth(Google(reply("token_response.json")), vault)[0]
    with pytest.raises(GoogleAuthError, match="keychain"):
        await client.exchange("code-123", "v" * 43, REDIRECT)
    assert REFRESH_TOKEN not in vault.values
    with pytest.raises(GoogleAuthError, match="agentos connect google"):
        await client.access_token()


@sync
async def test_gmcp_2_an_answer_with_no_refresh_token_is_refused() -> None:
    answer = json.loads(fixture("refresh_response.json"))
    client = auth(Google(httpx.Response(200, json=answer)))[0]
    with pytest.raises(GoogleAuthError, match="refresh token"):
        await client.exchange("code-123", "v" * 43, REDIRECT)


@sync
async def test_gmcp_2_the_access_token_is_reused_until_it_is_about_to_expire() -> None:
    google = Google(reply("refresh_response.json"), reply("refresh_response.json"))
    client, _, _, clock = signed_in(google)
    first = await client.access_token()
    clock.advance(3_000_000)  # 50 minutes into a 59 minute token
    assert await client.access_token() == first
    assert len(google.requests) == 1
    clock.advance(550_000)  # inside the last minute
    await client.access_token()
    assert len(google.requests) == 2


@sync
async def test_gmcp_2_a_refresh_sends_the_refresh_token_and_client_to_googles_token_address() -> (
    None
):
    google = Google(reply("refresh_response.json"))
    client = signed_in(google)[0]
    assert await client.access_token() == "fake-access-token-CCCC3333"
    assert str(google.requests[0].url) == "https://oauth2.googleapis.com/token"
    assert google.form() == {
        "grant_type": ["refresh_token"],
        "refresh_token": ["fake-refresh-token-BBBB2222"],
        "client_id": [ID],
        "client_secret": [SECRET],
    }


@sync
async def test_gmcp_2_renew_gets_a_new_token_even_when_the_old_one_is_still_valid() -> None:
    google = Google(reply("refresh_response.json"), reply("refresh_response.json"))
    client = signed_in(google)[0]
    await client.access_token()
    await client.renew()
    assert len(google.requests) == 2


@sync
async def test_gmcp_2_an_expired_sign_in_says_to_connect_again_and_never_echoes_google() -> None:
    client, _, redactor, _ = signed_in(Google(reply("error_invalid_grant.json", 400)))
    with pytest.raises(GoogleAuthError) as caught:
        await client.access_token()
    assert "agentos connect google" in str(caught.value)
    assert "expired or revoked" not in str(caught.value)
    assert redactor.redact(str(caught.value)) == str(caught.value)


@sync
async def test_gmcp_2_an_unknown_error_from_google_is_a_status_and_nothing_else() -> None:
    body = f"internal failure for {SECRET}"
    client = signed_in(Google(httpx.Response(503, text=body)))[0]
    with pytest.raises(GoogleAuthError) as caught:
        await client.access_token()
    assert str(caught.value) == "Google refused the request (status 503)"


@sync
async def test_gmcp_2_an_answer_that_is_not_a_token_is_refused_plainly() -> None:
    client = signed_in(Google(httpx.Response(200, text="<html>hello</html>")))[0]
    with pytest.raises(GoogleAuthError, match="not a token"):
        await client.access_token()


@sync
async def test_gmcp_2_no_answer_from_google_is_said_plainly() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(f"timed out for {request.url}")

    client = GoogleAuth(
        Vault(
            **{CLIENT_ID: ID, CLIENT_SECRET: SECRET, REFRESH_TOKEN: "fake-refresh-token-BBBB2222"}
        ),
        Redactor([]),
        FixedClock(T0),
        http=httpx.MockTransport(down),
    )
    with pytest.raises(GoogleAuthError) as caught:
        await client.access_token()
    assert str(caught.value) == "could not reach Google (ConnectTimeout)"


@sync
async def test_gmcp_2_revoke_sends_the_refresh_token_to_googles_revoke_address() -> None:
    google = Google(httpx.Response(200))
    client = signed_in(google)[0]
    await client.revoke()
    assert str(google.requests[0].url) == "https://oauth2.googleapis.com/revoke"
    assert google.form() == {"token": ["fake-refresh-token-BBBB2222"]}


@sync
async def test_gmcp_2_a_failed_revoke_is_said_plainly_and_forgets_the_access_token() -> None:
    google = Google(
        reply("refresh_response.json"),
        httpx.Response(400, text="bad token"),
        reply("refresh_response.json"),
    )
    client = signed_in(google)[0]
    await client.access_token()
    with pytest.raises(GoogleAuthError, match="revoke"):
        await client.revoke()
    await client.access_token()
    assert len(google.requests) == 3  # the old access token was not kept


TEXT = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=12, max_size=40
)


@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(secret=TEXT, refresh=TEXT, access=TEXT, status=st.sampled_from([200, 400, 401, 500]))
def test_gmcp_2_no_secret_or_token_appears_in_config_logs_or_errors(
    secret: str,
    refresh: str,
    access: str,
    status: int,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    values = (secret, refresh, access)
    assume(not any(a in b for a in values for b in values if a is not b) and len(set(values)) == 3)
    caplog.clear()
    echo = " ".join(values)

    def google(request: httpx.Request) -> httpx.Response:
        if status == 200 and b"authorization_code" in request.content:
            tokens = {"access_token": access, "expires_in": 3600, "refresh_token": refresh}
            return httpx.Response(200, json={**tokens, "scope": echo})
        return httpx.Response(status, json={"error": "invalid_grant", "error_description": echo})

    vault = Vault(**{CLIENT_ID: ID, CLIENT_SECRET: secret})
    client = GoogleAuth(vault, Redactor([]), FixedClock(T0), http=httpx.MockTransport(google))
    config = tmp_path / "config.toml"
    config.write_text('[connectors.mcp.google-gmail]\noauth = "google"\nscopes = ["x"]\n')
    errors: list[str] = []
    for step in (
        lambda: client.exchange("code-1", "v" * 43, REDIRECT),
        lambda: client.exchange("code-2", "v" * 43, REDIRECT),
        client.access_token,
        client.renew,
        client.revoke,
    ):
        try:
            asyncio.run(step())
        except GoogleAuthError as error:
            errors.append(str(error))
    visible = [config.read_text(), *(r.getMessage() for r in caplog.records), *errors]
    assert not [t for t in visible for value in values if value in t]
    assert errors or status == 200


# GMCP 2: a server marked as signed in with Google


def server_config(**fields: object) -> McpServerConfig:
    base: dict[str, object] = {"url": "https://gmailmcp.googleapis.com/mcp/v1", "oauth": "google"}
    return McpServerConfig.model_validate({"scopes": list(SCOPES), **base, **fields})


def test_gmcp_2_a_google_server_may_be_marked_as_signed_in_with_google() -> None:
    config = server_config()
    assert (config.oauth, config.scopes) == ("google", SCOPES)


@pytest.mark.parametrize(
    "fields",
    [
        {"url": "https://mcp.example/api"},  # not a Google MCP host
        {"url": "https://oauth2.googleapis.com/token"},  # a Google host that is not an MCP server
        {"url": None, "command": ["node"]},  # a local server
        {"scopes": []},  # no scopes to ask for
        {"oauth": "github"},
        {"scopes": ["has space"]},
        {"scopes": ["http://scopes.example/auth/x"]},
        {"secrets": {"AGENTOS_TOKEN": "Authorization"}},  # a second way to sign in
    ],
)
def test_gmcp_2_sign_in_with_google_is_refused_anywhere_but_a_google_mcp_https_address(
    fields: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        server_config(**fields)


def test_gmcp_2_scopes_without_a_google_sign_in_are_refused() -> None:
    with pytest.raises(ValidationError):
        McpServerConfig.model_validate({"url": "https://mcp.example/api", "scopes": list(SCOPES)})


@pytest.mark.parametrize(
    "redirect",
    [
        "https://127.0.0.1:5555",
        "http://localhost:5555",
        "http://127.0.0.1",
        "http://evil.example",
    ],
)
def test_gmcp_15_each_part_of_the_loopback_redirect_is_checked(redirect: str) -> None:
    with pytest.raises(GoogleAuthError, match=r"127\.0\.0\.1"):
        auth(Google())[0].begin_sign_in(SCOPES, redirect)


@sync
async def test_gmcp_2_a_token_is_renewed_from_the_last_minute_on() -> None:
    google = Google(reply("refresh_response.json"), reply("refresh_response.json"))
    client, _, _, clock = signed_in(google)
    await client.access_token()
    clock.advance(3_599_000 - 60_001)
    await client.access_token()
    assert len(google.requests) == 1
    clock.advance(1)
    await client.access_token()
    assert len(google.requests) == 2


@sync
@pytest.mark.parametrize(
    "answer",
    [
        {"expires_in": 3599},
        {"access_token": "fake-access-token-DDDD4444"},
        {"access_token": "fake-access-token-DDDD4444", "expires_in": "3599"},
        {"access_token": "fake-access-token-DDDD4444", "expires_in": True},
    ],
)
async def test_gmcp_2_an_answer_without_a_token_and_a_lifetime_is_refused(
    answer: dict[str, object],
) -> None:
    client = signed_in(Google(httpx.Response(200, json=answer)))[0]
    with pytest.raises(GoogleAuthError, match="not a token"):
        await client.access_token()


@sync
async def test_gmcp_15_an_exchange_without_a_scope_list_reports_none_granted() -> None:
    answer = json.loads(fixture("token_response.json"))
    del answer["scope"]
    client = auth(Google(httpx.Response(200, json=answer)))[0]
    assert await client.exchange("code-123", "v" * 43, REDIRECT) == ()


@sync
async def test_gmcp_2_an_error_code_that_is_not_text_is_only_a_status() -> None:
    client = signed_in(Google(httpx.Response(400, json={"error": ["invalid_grant"]})))[0]
    with pytest.raises(GoogleAuthError) as caught:
        await client.access_token()
    assert str(caught.value) == "Google refused the request (status 400)"


@sync
async def test_gmcp_15_the_browser_is_told_plainly_whether_the_sign_in_was_taken() -> None:
    async with LoopbackListener("state-ok") as listener:
        taken, _ = await asyncio.gather(
            visit(listener, "?code=code-123&state=state-ok"), listener.wait_for_code(5.0)
        )
    async with LoopbackListener("state-ok") as listener:
        refused, _ = await asyncio.gather(
            visit(listener, "?code=code-123&state=other"),
            listener.wait_for_code(5.0),
            return_exceptions=True,
        )
    assert isinstance(refused, bytes)
    assert taken.startswith(b"HTTP/1.1 200 OK\r\n")
    assert refused.startswith(b"HTTP/1.1 400 Bad Request\r\n")
    for answer in (taken, refused):
        head, _, body = answer.partition(b"\r\n\r\n")
        assert f"Content-Length: {len(body)}".encode() in head


@sync
@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("?code=code-123", "state"),
        ("?state=state-ok", "code"),
        ("?code=a%20b&state=state-ok", "code"),
    ],
)
async def test_gmcp_15_a_redirect_missing_the_state_or_a_usable_code_is_refused_for_that_reason(
    query: str, reason: str
) -> None:
    async with LoopbackListener("state-ok") as listener:
        _, outcome = await asyncio.gather(
            visit(listener, query), listener.wait_for_code(2.0), return_exceptions=True
        )
    assert isinstance(outcome, GoogleAuthError)
    assert reason in str(outcome)


@sync
async def test_gmcp_15_a_request_that_is_not_a_redirect_is_refused_not_crashed() -> None:
    async with LoopbackListener("state-ok") as listener:
        reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
        writer.write(b"garbage\r\n")
        await writer.drain()
        with pytest.raises(GoogleAuthError, match="state"):
            await listener.wait_for_code(2.0)
        writer.close()
        await reader.read()
