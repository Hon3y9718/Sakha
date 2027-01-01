"""Acceptance tests for `agentos connect google`, `disconnect google`, `connect drive-folder` and
`connect calendar-ical` (docs/PLAN.md, GMCP 10, 11, 12, 13)."""

import asyncio
import base64
import hashlib
import json
import sqlite3
import tempfile
import tomllib
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentos.cli.googlecmd import connect_calendar_ical, connect_google, disconnect_google
from agentos.tools.googleauth import CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN
from tests.support.keychain import FakeKeychain
from tests.support.terminal import DEVELOPMENT, Terminal, configured

# Scope names are written here (tests are not scanned) and never in src or the fixtures.
SCOPE = "https://www.googleapis.com/auth/"
GMAIL_READ = SCOPE + "gmail.readonly"
CAL_EVENTS_READ = SCOPE + "calendar.events.readonly"
CAL_LIST_READ = SCOPE + "calendar.calendarlist.readonly"
CLIENT_ID_TEXT = "1234-client-id.apps.example"
CLIENT_SECRET_TEXT = "GOCSPX-client-secret-ZZZ999"
REFRESH_TEXT = "fake-refresh-token-BBBB2222"
ACCESS_TEXT = "fake-access-token-AAAA1111"
QUICK_SETUP = "docs/setup/google-oauth.md"
HOSTS = (
    "accounts.google.com",
    "oauth2.googleapis.com",
    "gmailmcp.googleapis.com",
    "drivemcp.googleapis.com",
    "calendarmcp.googleapis.com",
)
ICAL = "https://calendar.google.com/calendar/ical/me%40example.com/private-abc123token/basic.ics"
ICS = "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Lunch\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"


class FakeGoogle:
    """Google's token, revoke and MCP addresses behind one mock transport; records the hosts."""

    def __init__(self, *, revoke_status: int = 200, grant: list[str] | None = None) -> None:
        self.hosts: list[str] = []
        self.requested: list[str] = []
        self.grant = grant  # None: grant what was asked
        self.revoke_status = revoke_status
        self.revoked: list[str] = []
        self.calls: list[tuple[str, str]] = []  # host, tool
        self.client: tuple[str, str] = (CLIENT_ID_TEXT, CLIENT_SECRET_TEXT)
        self.challenge = ""
        self.redirect = ""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        self.hosts.append(host)
        if host == "oauth2.googleapis.com":
            if request.url.path == "/revoke":
                self.revoked.append(request.content.decode())
                return httpx.Response(self.revoke_status, json={})
            form = parse_qs(request.content.decode())
            verifier = form.get("code_verifier", [""])[0].encode()
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier).digest()).rstrip(b"=")
            right = {
                "grant_type": ["authorization_code"],
                "code": ["4/code-1"],
                "redirect_uri": [self.redirect],
                "client_id": [self.client[0]],
                "client_secret": [self.client[1]],
            }
            if challenge.decode() != self.challenge or any(
                form.get(k) != v for k, v in right.items()
            ):
                return httpx.Response(400, json={"error": "invalid_grant"})
            granted = self.requested if self.grant is None else self.grant
            return httpx.Response(
                200,
                json={
                    "access_token": ACCESS_TEXT,
                    "expires_in": 3599,
                    "refresh_token": REFRESH_TEXT,
                    "scope": " ".join(granted),
                },
            )
        if request.headers.get("authorization") != f"Bearer {ACCESS_TEXT}":
            return httpx.Response(401)
        message = json.loads(request.content)
        if "id" not in message:
            return httpx.Response(202)
        match message["method"]:
            case "initialize":
                result: dict[str, object] = {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "serverInfo": {"name": host, "version": "1"},
                }
            case "tools/list":
                names = ["list_labels", "list_recent_files", "list_calendars", "create_draft"]
                result = {
                    "tools": [
                        {"name": n, "description": "x", "inputSchema": {"type": "object"}}
                        for n in names
                    ]
                }
            case _:
                assert message["params"]["arguments"] == {}
                self.calls.append((host, message["params"]["name"]))
                result = {"content": [{"type": "text", "text": f"result from {host}"}]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})


class Browser:
    """A browser stand-in: when opened, it sends Google's redirect to the local listener."""

    def __init__(self, google: FakeGoogle, *, state: str | None = None) -> None:
        self.google = google
        self.state = state
        self.opened: list[str] = []
        self.tasks: list[asyncio.Task[None]] = []

    def __call__(self, url: str) -> bool:
        query = parse_qs(urlsplit(url).query)
        self.opened.append(url)
        self.google.requested = query["scope"][0].split()
        self.google.challenge = query["code_challenge"][0]
        self.google.redirect = query["redirect_uri"][0]
        port = urlsplit(query["redirect_uri"][0]).port
        state = self.state or query["state"][0]
        self.tasks.append(asyncio.get_running_loop().create_task(self._visit(port or 0, state)))
        return True

    async def _visit(self, port: int, state: str) -> None:
        _, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(f"GET /?code=4%2Fcode-1&state={state} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        await writer.drain()
        writer.close()


def home(tmp_path: Path, *answers: str) -> Terminal:
    term = configured(tmp_path)
    term.keychain = FakeKeychain()
    term.answers = list(answers)
    return term


def secret_in_store(term: Terminal, name: str) -> str | None:
    return term.keychain.items.get(("agentos", name))


def servers(term: Terminal) -> dict[str, dict[str, object]]:
    found = tomllib.loads((term.agentos / "config.toml").read_text()).get("connectors", {})
    return found.get("mcp", {})  # type: ignore[no-any-return]


def audit_text(term: Terminal) -> str:
    with sqlite3.connect(term.agentos / "agentos.db") as db:
        return "\n".join(db.iterdump())


def everything_on_disk(term: Terminal) -> str:
    return "\n".join(
        path.read_bytes().decode("latin-1") for path in term.home.rglob("*") if path.is_file()
    )


def connect(
    term: Terminal, google: FakeGoogle, options: list[str] | None = None
) -> tuple[int, Browser]:
    browser = Browser(google)
    code = connect_google(
        term.env(), options or [], opener=browser, http=httpx.MockTransport(google)
    )
    return code, browser


# the answers of the walk: hosts yes, services, no changes, save yes, id, secret, config yes
WALK = ("y", "gmail calendar", "n", "y", CLIENT_ID_TEXT, CLIENT_SECRET_TEXT, "y")


def test_gmcp_10_connect_says_which_hosts_it_contacts_and_contacts_none_when_declined(
    tmp_path: Path,
) -> None:
    term = home(tmp_path, "n")
    google = FakeGoogle()
    code, browser = connect(term, google)
    assert code == 1
    assert google.hosts == []
    assert browser.opened == []
    assert all(host in term.printed for host in HOSTS)
    assert secret_in_store(term, REFRESH_TOKEN) is None
    assert "connectors" not in (term.agentos / "config.toml").read_text()


def test_gmcp_10_connect_with_no_one_to_ask_contacts_nothing(tmp_path: Path) -> None:
    term = home(tmp_path)
    term.interactive = False
    google = FakeGoogle()
    code, browser = connect(term, google)
    assert code == 1
    assert google.hosts == []
    assert browser.opened == []


def test_gmcp_10_connect_signs_in_saves_the_secrets_and_writes_the_chosen_servers(
    tmp_path: Path,
) -> None:
    term = home(tmp_path, *WALK)
    google = FakeGoogle()
    code, browser = connect(term, google)
    assert code == 0, term.printed
    assert QUICK_SETUP in term.printed
    assert secret_in_store(term, CLIENT_ID) == CLIENT_ID_TEXT
    assert secret_in_store(term, CLIENT_SECRET) == CLIENT_SECRET_TEXT
    assert secret_in_store(term, REFRESH_TOKEN) == REFRESH_TEXT
    chosen = servers(term)
    assert set(chosen) == {"google-gmail", "google-calendar"}
    assert chosen["google-gmail"]["oauth"] == "google"
    assert chosen["google-gmail"]["scopes"] == [GMAIL_READ]
    assert chosen["google-calendar"]["scopes"] == [CAL_LIST_READ, CAL_EVENTS_READ]
    assert chosen["google-gmail"]["url"] == "https://gmailmcp.googleapis.com/mcp/v1self"
    assert "S256" in browser.opened[0]
    assert set(google.hosts) <= {*HOSTS}


def test_gmcp_11_each_chosen_server_is_checked_with_one_read_call_and_the_result_shown(
    tmp_path: Path,
) -> None:
    term = home(tmp_path, *WALK)
    google = FakeGoogle()
    connect(term, google)
    assert google.calls == [
        ("gmailmcp.googleapis.com", "list_labels"),
        ("calendarmcp.googleapis.com", "list_calendars"),
    ]
    assert "result from gmailmcp.googleapis.com" in term.printed
    assert "4 tools" in term.printed
    assert "granted" in term.printed
    assert GMAIL_READ in term.printed


def test_gmcp_11_a_scope_google_did_not_grant_is_named(tmp_path: Path) -> None:
    term = home(tmp_path, *WALK)
    google = FakeGoogle(grant=[GMAIL_READ, CAL_LIST_READ])
    code, _ = connect(term, google)
    assert code == 1
    assert f"not granted: {CAL_EVENTS_READ}" in term.printed
    assert "not granted: " + GMAIL_READ not in term.printed


def test_gmcp_10_a_client_file_gives_the_id_and_secret_without_a_prompt(tmp_path: Path) -> None:
    file = tmp_path / "client.json"
    file.write_text(
        json.dumps(
            {"installed": {"client_id": CLIENT_ID_TEXT, "client_secret": CLIENT_SECRET_TEXT}}
        )
    )
    term = home(tmp_path, "y", "gmail", "n", "y", "y")
    code, _ = connect(term, FakeGoogle(), ["--client-file", str(file)])
    assert code == 0, term.printed
    assert secret_in_store(term, CLIENT_ID) == CLIENT_ID_TEXT
    assert secret_in_store(term, CLIENT_SECRET) == CLIENT_SECRET_TEXT
    assert CLIENT_SECRET_TEXT not in term.printed
    assert CLIENT_SECRET_TEXT not in everything_on_disk(term).replace(file.read_text(), "")


def test_gmcp_10_a_client_file_may_hold_a_web_client(tmp_path: Path) -> None:
    file = tmp_path / "client.json"
    file.write_text(
        json.dumps({"web": {"client_id": CLIENT_ID_TEXT, "client_secret": CLIENT_SECRET_TEXT}})
    )
    term = home(tmp_path, "y", "gmail", "n", "y", "y")
    code, _ = connect(term, FakeGoogle(), ["--client-file", str(file)])
    assert code == 0, term.printed
    assert secret_in_store(term, CLIENT_SECRET) == CLIENT_SECRET_TEXT


def test_gmcp_10_a_file_that_is_not_a_client_file_is_refused_plainly_and_not_echoed(
    tmp_path: Path,
) -> None:
    file = tmp_path / "other.json"
    file.write_text(json.dumps({"private_key": "PRIVATE-KEY-CONTENT-12345", "installed": 5}))
    term = home(tmp_path, "y", "gmail", "n", "y")
    google = FakeGoogle()
    code, browser = connect(term, google, ["--client-file", str(file)])
    assert code == 1
    assert "client" in term.printed
    assert "PRIVATE-KEY-CONTENT-12345" not in term.printed
    assert secret_in_store(term, CLIENT_ID) is None
    assert browser.opened == []


@pytest.mark.parametrize("content", ["not json at all", None], ids=["not json", "missing"])
def test_gmcp_10_a_file_that_is_missing_or_not_json_is_refused_plainly(
    tmp_path: Path, content: str | None
) -> None:
    path = tmp_path / "client.json"
    if content is not None:
        path.write_text(content)
    term = home(tmp_path, "y", "gmail", "n", "y")
    code, _ = connect(term, FakeGoogle(), ["--client-file", str(path)])
    assert code == 1
    assert secret_in_store(term, CLIENT_ID) is None


def test_gmcp_15_a_sign_in_that_comes_back_with_the_wrong_state_saves_no_token(
    tmp_path: Path,
) -> None:
    term = home(tmp_path, *WALK)
    google = FakeGoogle()
    browser = Browser(google, state="forged")
    code = connect_google(term.env(), [], opener=browser, http=httpx.MockTransport(google))
    assert code == 1
    assert secret_in_store(term, REFRESH_TOKEN) is None


secrets_text = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=16, max_size=24)


@settings(
    max_examples=6, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(client_id=secrets_text, client_secret=secrets_text)
def test_gmcp_10_the_secret_typed_is_never_in_output_logs_audit_or_config(
    client_id: str, client_secret: str
) -> None:
    if client_id == client_secret:
        return
    with tempfile.TemporaryDirectory() as folder:
        term = home(Path(folder), "y", "gmail", "n", "y", client_id, client_secret, "y")
        google = FakeGoogle()
        google.client = (client_id, client_secret)
        code, _ = connect(term, google)
        assert code == 0
        for secret in (client_secret, REFRESH_TEXT, ACCESS_TEXT):
            assert secret not in term.printed
            assert secret not in audit_text(term)
            assert secret not in everything_on_disk(term)
        assert client_id not in term.printed.replace(client_secret, "")


def test_gmcp_10_allowing_changes_asks_for_the_write_scopes_too(tmp_path: Path) -> None:
    term = home(tmp_path, "y", "gmail", "y", "y", CLIENT_ID_TEXT, CLIENT_SECRET_TEXT, "y")
    code, _ = connect(term, FakeGoogle())
    assert code == 0, term.printed
    chosen = servers(term)["google-gmail"]
    assert chosen["scopes"] == [GMAIL_READ, SCOPE + "gmail.compose"]
    assert chosen["enabled"] is True


def test_gmcp_10_all_three_services_can_be_named_and_a_wrong_name_is_asked_again(
    tmp_path: Path,
) -> None:
    term = home(tmp_path, "y", "mail", "gmail, drive calendar", "n", "y", "x" * 9, "y" * 9, "y")
    google = FakeGoogle()
    google.client = ("x" * 9, "y" * 9)
    code, _ = connect(term, google)
    assert code == 0, term.printed
    assert set(servers(term)) == {"google-gmail", "google-drive", "google-calendar"}
    assert "Pick from" in term.printed


def test_gmcp_10_a_value_that_cannot_be_a_secret_is_asked_for_again(tmp_path: Path) -> None:
    term = home(tmp_path, "y", "gmail", "n", "y", "short", CLIENT_ID_TEXT, CLIENT_SECRET_TEXT, "y")
    code, _ = connect(term, FakeGoogle())
    assert code == 0, term.printed
    assert secret_in_store(term, CLIENT_ID) == CLIENT_ID_TEXT


def test_gmcp_10_a_second_run_does_not_ask_for_the_client_again_or_rewrite_a_server(
    tmp_path: Path,
) -> None:
    term = home(tmp_path, *WALK)
    google = FakeGoogle()
    assert connect(term, google)[0] == 0
    term.answers = ["y", "gmail", "n", "y"]
    assert connect(term, google)[0] == 0, term.printed
    assert "already in the config" in term.printed


def client_file(tmp_path: Path, content: object, name: str = "client.json") -> Path:
    path = tmp_path / name
    path.write_text(content if isinstance(content, str) else json.dumps(content))
    return path


def test_gmcp_10_a_client_file_replaces_a_client_already_saved_and_may_be_a_relative_path(
    tmp_path: Path,
) -> None:
    term = home(tmp_path, "y", "gmail", "n", "y", "y")
    term.keychain.items[("agentos", CLIENT_ID)] = "old-client-id-0000"
    term.keychain.items[("agentos", CLIENT_SECRET)] = "old-client-secret-0000"
    client_file(
        tmp_path, {"installed": {"client_id": CLIENT_ID_TEXT, "client_secret": CLIENT_SECRET_TEXT}}
    )
    code, _ = connect(term, FakeGoogle(), ["--client-file", "client.json"])
    assert code == 0, term.printed
    assert secret_in_store(term, CLIENT_ID) == CLIENT_ID_TEXT


@pytest.mark.parametrize(
    "content",
    [
        {"installed": {"client_id": "a", "client_secret": "b"}},
        {"installed": {"client_id": CLIENT_ID_TEXT, "client_secret": 12345678}},
        {"installed": {"client_id": 12345678, "client_secret": CLIENT_SECRET_TEXT}},
        {"installed": {"client_id": CLIENT_ID_TEXT}},
        ["installed"],
    ],
    ids=["too short", "number secret", "number id", "no secret", "a list"],
)
def test_gmcp_10_a_client_file_with_values_that_cannot_be_used_is_refused(
    tmp_path: Path, content: object
) -> None:
    path = client_file(tmp_path, content)
    term = home(tmp_path, "y", "gmail", "n", "y")
    code, _ = connect(term, FakeGoogle(), ["--client-file", str(path)])
    assert code == 1
    assert secret_in_store(term, CLIENT_ID) is None


@pytest.mark.parametrize(("size", "code"), [(64 * 1024, 0), (64 * 1024 + 1, 1)])
def test_gmcp_10_a_client_file_is_read_up_to_64_kib_and_no_further(
    tmp_path: Path, size: int, code: int
) -> None:
    body = json.dumps({"web": {"client_id": CLIENT_ID_TEXT, "client_secret": CLIENT_SECRET_TEXT}})
    path = client_file(tmp_path, body + " " * (size - len(body)))
    term = home(tmp_path, "y", "gmail", "n", "y", "y")
    assert connect(term, FakeGoogle(), ["--client-file", str(path)])[0] == code


def test_gmcp_10_connect_google_with_an_unknown_option_is_a_usage_error(tmp_path: Path) -> None:
    term = home(tmp_path)
    assert term.run("connect", "google", "--bogus") == 2
    assert term.out == []


def test_gmcp_10_adding_a_server_is_audited_with_its_scopes_and_host(tmp_path: Path) -> None:
    term = home(tmp_path, *WALK)
    connect(term, FakeGoogle())
    text = audit_text(term)
    assert "connector_added" in text
    assert GMAIL_READ in text
    assert "gmailmcp.googleapis.com" in text


# GMCP 12


def connected(tmp_path: Path, google: FakeGoogle) -> Terminal:
    term = home(tmp_path, *WALK)
    assert connect(term, google)[0] == 0
    term.out.clear()
    term.err.clear()
    return term


def test_gmcp_12_disconnect_revokes_at_google_and_deletes_the_three_secrets(
    tmp_path: Path,
) -> None:
    google = FakeGoogle()
    term = connected(tmp_path, google)
    term.answers = ["y"]
    code = disconnect_google(term.env(), http=httpx.MockTransport(google))
    assert code == 0
    assert len(google.revoked) == 1
    assert REFRESH_TEXT in google.revoked[0]
    for name in (CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN):
        assert secret_in_store(term, name) is None
    assert set(servers(term)) == {"google-gmail", "google-calendar"}
    assert REFRESH_TEXT not in term.printed


def test_gmcp_12_a_failed_revoke_is_said_plainly_and_the_secrets_are_still_deleted(
    tmp_path: Path,
) -> None:
    google = FakeGoogle()
    term = connected(tmp_path, google)
    google.revoke_status = 400
    term.answers = ["y"]
    code = disconnect_google(term.env(), http=httpx.MockTransport(google))
    assert code == 1
    assert "did not confirm the revoke" in term.printed
    for name in (CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN):
        assert secret_in_store(term, name) is None


def test_gmcp_12_declining_disconnect_changes_nothing(tmp_path: Path) -> None:
    google = FakeGoogle()
    term = connected(tmp_path, google)
    term.answers = ["n"]
    assert disconnect_google(term.env(), http=httpx.MockTransport(google)) == 1
    assert google.revoked == []
    assert secret_in_store(term, REFRESH_TOKEN) == REFRESH_TEXT


def test_gmcp_12_after_disconnect_the_servers_are_listed_as_not_connected(
    tmp_path: Path,
) -> None:
    google = FakeGoogle()
    term = connected(tmp_path, google)
    assert term.run("connectors", "list") == 0
    assert "not connected" not in term.printed
    term.answers = ["y"]
    disconnect_google(term.env(), http=httpx.MockTransport(google))
    term.out.clear()
    assert term.run("connectors", "list") == 0
    assert term.out
    assert all("not connected" in line for line in term.out)


def test_gmcp_12_both_commands_are_audited_without_a_secret(tmp_path: Path) -> None:
    google = FakeGoogle()
    term = connected(tmp_path, google)
    term.answers = ["y"]
    disconnect_google(term.env(), http=httpx.MockTransport(google))
    text = audit_text(term)
    assert "google_disconnected" in text
    assert "wizard_started" in text
    for secret in (CLIENT_ID_TEXT, CLIENT_SECRET_TEXT, REFRESH_TEXT, ACCESS_TEXT):
        assert secret not in text


# GMCP 13


def test_gmcp_13_drive_folder_allows_a_local_folder_to_be_read_and_touches_no_google(
    tmp_path: Path,
) -> None:
    term = home(tmp_path, "y")
    (tmp_path / "work" / "Drive").mkdir()
    folder = str(tmp_path / "work" / "Drive")
    assert term.run("connect", "drive-folder", folder) == 0, term.printed
    assert "no Google" in term.printed
    term.out.clear()
    assert term.run("folders") == 0
    assert any(folder in line and "read" in line for line in term.out)


def test_gmcp_13_drive_folder_declined_changes_nothing(tmp_path: Path) -> None:
    term = home(tmp_path, "n")
    (tmp_path / "work" / "Drive").mkdir()
    assert term.run("connect", "drive-folder", str(tmp_path / "work" / "Drive")) == 1
    term.out.clear()
    assert term.run("folders") == 0
    assert not any("Drive" in line for line in term.out)


def ical(
    tmp_path: Path,
    *answers: str,
    status: int = 200,
    body: str | list[bytes] = ICS,
    headers: dict[str, str] | None = None,
) -> tuple[int, Terminal, list[httpx.Request]]:
    term = home(tmp_path, *answers)
    seen: list[httpx.Request] = []

    async def pieces() -> AsyncIterator[bytes]:
        for piece in body:
            yield piece if isinstance(piece, bytes) else piece.encode()

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if isinstance(body, str):
            return httpx.Response(status, text=body, headers=headers)
        return httpx.Response(status, content=pieces(), headers=headers)

    code = connect_calendar_ical(term.env(), [], http=httpx.MockTransport(handler))
    return code, term, seen


def test_gmcp_13_calendar_ical_reads_the_feed_keeps_the_address_secret_and_never_shows_it(
    tmp_path: Path,
) -> None:
    code, term, seen = ical(tmp_path, "y", ICAL)
    assert code == 0, term.printed
    assert [r.url.host for r in seen] == ["calendar.google.com"]
    assert "1 event(s)" in term.printed
    assert "calendar.google.com" in term.printed
    stored = [v for (_, name), v in term.keychain.items.items() if "ICAL" in name]
    assert stored == [ICAL]
    assert "private-abc123token" not in term.printed
    assert "private-abc123token" not in audit_text(term)
    assert "private-abc123token" not in (term.agentos / "config.toml").read_text()


def test_gmcp_13_calendar_ical_declined_contacts_nothing(tmp_path: Path) -> None:
    code, term, seen = ical(tmp_path, "n")
    assert code == 1
    assert seen == []
    assert not any("ICAL" in name for (_, name) in term.keychain.items)


@pytest.mark.parametrize(
    "address",
    [
        "http://calendar.google.com/calendar/ical/x/private-abc123token/basic.ics",
        "https://calendar.google.com.evil.example/calendar/ical/x/private-abc123token/basic.ics",
        "https://user@calendar.google.com/calendar/ical/x/private-abc123token/basic.ics",
        "https://www.googleapis.com/calendar/v3/calendars/x/events",
        "https://calendar.google.com/other/path/with/private-abc123token",
        "not a url at all but long enough",
    ],
)
def test_gmcp_13_calendar_ical_refuses_an_address_that_is_not_a_private_feed_on_the_calendar_host(
    tmp_path: Path, address: str
) -> None:
    code, term, seen = ical(tmp_path, "y", address, address, address)
    assert code == 1
    assert seen == []
    assert not any("ICAL" in name for (_, name) in term.keychain.items)


def test_gmcp_13_calendar_ical_does_not_follow_a_redirect_and_saves_nothing(
    tmp_path: Path,
) -> None:
    code, term, seen = ical(tmp_path, "y", ICAL, status=302)
    assert code == 1
    assert len(seen) == 1
    assert not any("ICAL" in name for (_, name) in term.keychain.items)
    assert "private-abc123token" not in term.printed


def test_gmcp_13_calendar_ical_refuses_an_answer_that_is_not_a_calendar(tmp_path: Path) -> None:
    code, term, _ = ical(tmp_path, "y", ICAL, body="<html>sign in</html>")
    assert code == 1
    assert not any("ICAL" in name for (_, name) in term.keychain.items)


def test_gmcp_13_connect_with_an_unknown_target_says_what_is_allowed(tmp_path: Path) -> None:
    term = home(tmp_path)
    assert term.run("connect", "frobnicate") == 2
    assert "google" in term.printed
    assert "calendar-ical" in term.printed


def test_gmcp_13_calendar_ical_does_not_follow_a_redirect_to_another_host(tmp_path: Path) -> None:
    code, _, seen = ical(
        tmp_path, "y", ICAL, status=302, headers={"location": "https://evil.example/steal"}
    )
    assert code == 1
    assert [r.url.host for r in seen] == ["calendar.google.com"]


def test_gmcp_13_calendar_ical_reads_a_feed_that_arrives_in_pieces(tmp_path: Path) -> None:
    event = b"BEGIN:VEVENT\r\nEND:VEVENT\r\n"
    code, term, _ = ical(
        tmp_path, "y", ICAL, body=[b"BEGIN:VCALENDAR\r\n", event, event, b"END:VCALENDAR"]
    )
    assert code == 0, term.printed
    assert "2 event(s)" in term.printed


@pytest.mark.parametrize(("size", "code"), [(8 * 1024 * 1024, 0), (8 * 1024 * 1024 + 1, 1)])
def test_gmcp_13_calendar_ical_reads_at_most_8_mib(tmp_path: Path, size: int, code: int) -> None:
    head = b"BEGIN:VCALENDAR\r\n"
    result, _, _ = ical(tmp_path, "y", ICAL, body=[head, b" " * (size - len(head))])
    assert result == code


def test_gmcp_12_disconnect_also_deletes_the_saved_calendar_feed_address(tmp_path: Path) -> None:
    google = FakeGoogle()
    term = connected(tmp_path, google)
    term.keychain.items[("agentos", "AGENTOS_GOOGLE_ICAL_URL")] = ICAL
    term.answers = ["y"]
    assert disconnect_google(term.env(), http=httpx.MockTransport(google)) == 0
    assert secret_in_store(term, "AGENTOS_GOOGLE_ICAL_URL") is None
    assert "calendar feed address" in term.printed
    assert "private-abc123token" not in term.printed


def audit_rows(term: Terminal, kind: str) -> list[tuple[str, dict[str, object]]]:
    with sqlite3.connect(term.agentos / "agentos.db") as db:
        found = db.execute(
            "SELECT outcome, detail FROM audit_events WHERE kind = ? ORDER BY seq", (kind,)
        ).fetchall()
    return [(outcome, json.loads(detail)) for outcome, detail in found]


def test_gmcp_10_a_second_run_adds_the_servers_that_are_missing_and_keeps_the_ones_there(
    tmp_path: Path,
) -> None:
    term = home(tmp_path, *WALK[:1], "gmail", "n", "y", CLIENT_ID_TEXT, CLIENT_SECRET_TEXT, "y")
    google = FakeGoogle()
    assert connect(term, google)[0] == 0, term.printed
    term.answers = ["y", "gmail calendar", "n", "y"]
    assert connect(term, google)[0] == 0, term.printed
    assert set(servers(term)) == {"google-gmail", "google-calendar"}


def test_gmcp_10_each_server_added_is_audited_with_its_host_and_scopes(tmp_path: Path) -> None:
    term = home(tmp_path, *WALK)
    connect(term, FakeGoogle())
    rows = audit_rows(term, "connector_added")
    assert [outcome for outcome, _ in rows] == ["ok", "ok"]
    gmail = rows[0][1]
    assert gmail == {
        "connector": "google-gmail",
        "kind": "url",
        "hosts": ["gmailmcp.googleapis.com"],
        "scopes": [GMAIL_READ],
    }


def test_gmcp_11_a_server_that_cannot_be_checked_fails_the_run_and_the_others_are_still_checked(
    tmp_path: Path,
) -> None:
    google = FakeGoogle()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "gmailmcp.googleapis.com" and request.url.path.startswith("/mcp"):
            return httpx.Response(500)
        return google(request)

    term = home(tmp_path, *WALK)
    browser = Browser(google)
    code = connect_google(term.env(), [], opener=browser, http=httpx.MockTransport(handler))
    assert code == 1
    assert "google-gmail: could not be checked" in term.printed
    assert "google-calendar: " in term.printed
    assert ("calendarmcp.googleapis.com", "list_calendars") in google.calls


def test_gmcp_12_a_secret_that_cannot_be_deleted_does_not_stop_the_others_being_deleted(
    tmp_path: Path,
) -> None:
    google = FakeGoogle()
    term = connected(tmp_path, google)

    class Stubborn(FakeKeychain):
        def delete_password(self, service: str, username: str, /) -> None:
            if username == CLIENT_ID:
                raise RuntimeError("keychain says no")
            super().delete_password(service, username)

    term.keychain = Stubborn(term.keychain.items)
    term.answers = ["y"]
    disconnect_google(term.env(), http=httpx.MockTransport(google))
    assert secret_in_store(term, REFRESH_TOKEN) is None
    assert secret_in_store(term, CLIENT_SECRET) is None
    assert "keychain says no" not in term.printed


def test_gmcp_12_a_secret_that_comes_from_a_dotenv_file_is_not_deleted_and_is_said_so(
    tmp_path: Path,
) -> None:
    google = FakeGoogle()
    term = home(tmp_path, *WALK)
    (term.agentos / "config.toml").write_text(DEVELOPMENT)
    (tmp_path / ".env").write_text("AGENTOS_GOOGLE_ICAL_URL=" + ICAL + "\n")
    assert connect(term, google)[0] == 0
    term.out.clear()
    term.answers = ["y"]
    disconnect_google(term.env(), http=httpx.MockTransport(google))
    assert "AGENTOS_GOOGLE_ICAL_URL comes from your environment or a .env file" in term.printed
    assert "private-abc123token" not in term.printed


def test_gmcp_12_disconnect_audits_the_names_it_deletes_and_a_failed_revoke(
    tmp_path: Path,
) -> None:
    google = FakeGoogle(revoke_status=400)
    term = connected(tmp_path, google)
    term.answers = ["y"]
    disconnect_google(term.env(), http=httpx.MockTransport(google))
    (outcome, detail), *_ = audit_rows(term, "google_disconnected")
    assert outcome == "ok"
    assert detail == {
        "secrets": [CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN, "AGENTOS_GOOGLE_ICAL_URL"]
    }
    assert audit_rows(term, "google_revoke_failed") == [("error", {})]


def test_gmcp_13_drive_folder_asks_for_the_folder_when_none_is_given(tmp_path: Path) -> None:
    term = home(tmp_path, str(tmp_path / "work" / "Drive"), "y")
    (tmp_path / "work" / "Drive").mkdir()
    assert term.run("connect", "drive-folder") == 0, term.printed
    assert "Drive" in term.printed


def test_gmcp_13_drive_folder_takes_one_path_and_a_wrong_one_is_refused(tmp_path: Path) -> None:
    term = home(tmp_path)
    assert term.run("connect", "drive-folder", "a", "b") == 2
    assert term.run("connect", "drive-folder", str(tmp_path / "missing")) == 1
    assert "is not a folder" in term.printed


def test_gmcp_13_calendar_ical_says_what_was_wrong_with_an_address_and_asks_again(
    tmp_path: Path,
) -> None:
    code, term, _ = ical(tmp_path, "y", "https://example.org/" + "x" * 30, ICAL)
    assert code == 0, term.printed
    assert "not a private iCal address" in term.printed


def test_gmcp_13_calendar_ical_reads_a_feed_that_starts_with_blank_space(tmp_path: Path) -> None:
    code, term, _ = ical(tmp_path, "y", ICAL, body="\r\n  " + ICS)
    assert code == 0, term.printed


def test_gmcp_13_calendar_ical_says_the_status_google_gave_and_audits_the_host(
    tmp_path: Path,
) -> None:
    code, term, _ = ical(tmp_path, "y", ICAL, status=503)
    assert code == 1
    assert "status 503" in term.printed
    assert audit_rows(term, "calendar_ical_added") == [
        ("ok", {"host": "calendar.google.com"}),
        ("error", {"host": "calendar.google.com"}),
    ]


def test_gmcp_13_calendar_ical_says_when_google_cannot_be_reached(tmp_path: Path) -> None:
    term = home(tmp_path, "y", ICAL)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    code = connect_calendar_ical(term.env(), [], http=httpx.MockTransport(handler))
    assert code == 1
    assert "could not reach Google (ConnectError)" in term.printed


def test_gmcp_13_calendar_ical_reads_the_feed_with_one_get_of_the_address_given(
    tmp_path: Path,
) -> None:
    _, _, seen = ical(tmp_path, "y", ICAL)
    assert [(r.method, str(r.url)) for r in seen] == [("GET", ICAL)]


def test_gmcp_10_a_client_kept_in_a_dotenv_file_is_not_asked_for_again(tmp_path: Path) -> None:
    google = FakeGoogle()
    term = home(tmp_path, "y", "gmail", "n", "y")
    (term.agentos / "config.toml").write_text(DEVELOPMENT)
    (tmp_path / ".env").write_text(
        f"{CLIENT_ID}={CLIENT_ID_TEXT}\n{CLIENT_SECRET}={CLIENT_SECRET_TEXT}\n"
    )
    assert connect(term, google)[0] == 0, term.printed
    assert term.answers == []
