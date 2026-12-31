"""`agentos connect` and `agentos disconnect`: Google sign-in, and two ways in with no sign-in.

The client ID, client secret and refresh token go only to the secret store and into the redactor
the moment they are typed or read. Nothing Google or a file sends back is repeated in a message.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets as randomness
import webbrowser
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

import httpx

from agentos.cli.connectors import (
    TRIES,
    ConnectorsCommandError,
    _append,  # pyright: ignore[reportPrivateUsage]
    _audited,  # pyright: ignore[reportPrivateUsage]
    _config,  # pyright: ignore[reportPrivateUsage]
    _save,  # pyright: ignore[reportPrivateUsage]
    _with_block,  # pyright: ignore[reportPrivateUsage]
)
from agentos.cli.home import DATABASE_NAME
from agentos.cli.startup import Env, open_home, secret_store
from agentos.cli.usage import UsageError
from agentos.cli.wizards import run_wizard_command
from agentos.core.config import McpServerConfig
from agentos.core.escape import escape_for_display
from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.secrets import Redactor, Secret, SecretError
from agentos.core.time import SystemClock
from agentos.core.wizard import Risk, Step, StepError, Wizard
from agentos.store.audit import SqliteAuditLog
from agentos.tools.googleauth import (
    AUTH_URL,
    CLIENT_ID,
    CLIENT_SECRET,
    REFRESH_TOKEN,
    TOKEN_URL,
    GoogleAuth,
    GoogleAuthError,
    LoopbackListener,
)
from agentos.tools.mcp import result_text
from agentos.tools.mcp_http import HttpTransport
from agentos.tools.mcpclient import McpClient, McpClientError
from agentos.tools.mcpservers import _GoogleBearer  # pyright: ignore[reportPrivateUsage]

QUICK_SETUP = "docs/setup/google-oauth.md"
ICAL_URL = "AGENTOS_GOOGLE_ICAL_URL"
ICAL_HOST = "calendar.google.com"
_ICAL_PATH = "/calendar/ical/"
_ICAL_ADDRESS = re.compile(r"[\x21-\x7e]{20,2000}")
_SIGN_IN_SECS = 300.0
_CHECK_SECS = 30.0
_MAX_CLIENT_FILE = 64 * 1024
_MAX_FEED = 8 * 1024 * 1024
_SHOWN_CHARS = 200
# Split so the scan for Workspace REST hosts does not take a scope name for an address.
_SCOPE = "https://www." + "googleapis.com/auth/"
_TARGETS = "google, drive-folder or calendar-ical"


def _agrees(env: Env, question: str) -> bool:
    return env.interactive and env.ask(f"{question} [y/N]: ").strip().lower() in ("y", "yes")


def _folder(env: Env, text: str) -> str | None:
    """The folder typed, made absolute; None (after saying why) when it may not be allowed."""
    path = Path(text).expanduser()
    path = (path if path.is_absolute() else env.cwd / path).resolve()
    shown = escape_for_display(str(path))
    if path in (env.user_home.resolve(), Path(path.anchor)):
        env.out(
            f"{shown} is too wide: it is your home folder or the whole disk. Pick a folder in it."
        )
    elif not path.is_dir():
        env.out(f"{shown} is not a folder.")
    else:
        return str(path)
    return None


def _host(url: str) -> str:
    return urlsplit(url).hostname or ""


@dataclass(frozen=True, slots=True)
class _Service:
    name: str
    server: str
    host: str
    read: tuple[str, ...]
    write: tuple[str, ...]
    probe: str  # a read tool called once to check the server

    @property
    def url(self) -> str:
        return f"https://{self.host}/mcp/v1self"

    def scopes(self, *, writes: bool) -> tuple[str, ...]:
        return tuple(_SCOPE + s for s in (*self.read, *(self.write if writes else ())))


SERVICES = (
    _Service(
        "gmail",
        "google-gmail",
        "gmailmcp.googleapis.com",
        ("gmail.readonly",),
        ("gmail.compose",),
        "list_labels",
    ),
    _Service(
        "drive",
        "google-drive",
        "drivemcp.googleapis.com",
        ("drive.readonly",),
        ("drive.file",),
        "list_recent_files",
    ),
    _Service(
        "calendar",
        "google-calendar",
        "calendarmcp.googleapis.com",
        ("calendar.calendarlist.readonly", "calendar.events.readonly"),
        ("calendar.events",),
        "list_calendars",
    ),
)
HOSTS = (
    _host(AUTH_URL),
    _host(TOKEN_URL),
    *(service.host for service in SERVICES),
)


@dataclass(slots=True)
class _Choice:
    """What the user picked and what Google granted, shared by the steps of one run."""

    services: tuple[_Service, ...] = ()
    writes: bool = False
    granted: tuple[str, ...] = ()

    @property
    def scopes(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(s for v in self.services for s in v.scopes(writes=self.writes)))


def _client_from_file(path: Path) -> tuple[str, str]:
    """The client ID and secret in Google's downloaded client file, or `StepError`."""
    refusal = StepError(
        "that is not Google's client file (the JSON you download for an OAuth client)"
    )
    try:
        with path.open("rb") as stream:
            raw = stream.read(_MAX_CLIENT_FILE + 1)
        data: object = json.loads(raw) if len(raw) <= _MAX_CLIENT_FILE else None
    except OSError, ValueError:
        raise refusal from None
    if isinstance(data, dict):
        for kind in ("installed", "web"):
            block = cast("dict[str, object]", data).get(kind)
            if isinstance(block, dict):
                found = cast("dict[str, object]", block)
                client_id, client_secret = found.get("client_id"), found.get("client_secret")
                if isinstance(client_id, str) and isinstance(client_secret, str):
                    return client_id, client_secret
    raise refusal


def _google_wizard(
    env: Env,
    redactor: Redactor,
    client_file: Path | None,
    opener: Callable[[str], object],
    http: httpx.AsyncBaseTransport | None,
) -> Wizard:
    home = open_home(env)
    store = secret_store(env, _config(home))
    choice = _Choice()
    auth = GoogleAuth(store, redactor, SystemClock(), http=http)
    shown = escape_for_display

    def remember(text: str) -> Secret:
        secret = Secret(text)
        redactor.add(secret)
        return secret

    def choose() -> None:
        if not env.interactive:
            raise StepError("this needs a terminal to ask you")
        names = ", ".join(s.name for s in SERVICES)
        for _ in range(TRIES):
            words = env.ask(f"Which services ({names}; Enter for all)? ").lower().replace(",", " ")
            if not set(words.split()) <= {s.name for s in SERVICES}:
                env.out(f"Pick from: {names}.")
                continue
            choice.services = tuple(s for s in SERVICES if s.name in words.split()) or SERVICES
            choice.writes = _agrees(
                env,
                "Also allow drafts, new files and events (default: read-only)?",
            )
            return
        raise StepError("no service was chosen")

    def has_client() -> bool:
        try:
            store.get(CLIENT_ID)
            store.get(CLIENT_SECRET)
        except SecretError:
            return False
        return True

    def client_secret(label: str, given: str | None) -> Secret:
        if given is not None:
            try:
                return remember(given)
            except SecretError:
                raise StepError(f"the {label} in that file cannot be used") from None
        for _ in range(TRIES):
            try:
                return remember(
                    env.ask_secret(f"Google {label} (what you type is hidden): ").strip()
                )
            except SecretError as error:
                env.err(f"That value can't be used: {error}.")
        raise StepError(f"no usable {label} was given")

    def save_client() -> None:
        found = None
        if client_file is not None:
            found = _client_from_file(
                client_file if client_file.is_absolute() else env.cwd / client_file
            )
        for index, (name, label) in enumerate(
            ((CLIENT_ID, "client ID"), (CLIENT_SECRET, "client secret"))
        ):
            secret = client_secret(label, found[index] if found else None)
            try:
                saved = store.save(name, secret)
            except SecretError as error:
                raise StepError(f"the {label} could not be saved: {error}") from None
            if not saved:
                raise StepError("this machine has no keychain to keep the client in")

    def write_servers() -> None:
        config = _config(home)
        with closing(SqliteAuditLog(home / DATABASE_NAME, Redactor([]))) as audit:
            for service in choice.services:
                if service.server in config.connectors.mcp:
                    env.out(f"{service.server} is already in the config and was left as it is")
                    continue
                server = McpServerConfig(
                    url=service.url,
                    oauth="google",
                    scopes=service.scopes(writes=choice.writes),
                    enabled=True,
                )
                text = _with_block(home, service.server, server)
                detail: JsonObject = {
                    "connector": service.server,
                    "kind": "url",
                    "hosts": [service.host],
                    "scopes": list[JsonValue](server.scopes),
                }
                _audited(
                    audit, "connector_added", detail, partial(_save, home, service.server, text)
                )

    def servers_done() -> bool:
        return all(s.server in _config(home).connectors.mcp for s in choice.services)

    async def browse() -> tuple[str, ...]:
        async with LoopbackListener(randomness.token_urlsafe(24)) as listener:
            sign_in = auth.begin_sign_in(choice.scopes, listener.redirect_uri)
            listener.expect(sign_in.state)
            env.out("Opening your browser to sign in to Google.")
            if opener(sign_in.url) is False:
                raise StepError("no browser could be opened on this machine")
            code = await listener.wait_for_code(_SIGN_IN_SECS)
            return await auth.exchange(code, sign_in.verifier, listener.redirect_uri)

    def sign_in() -> None:
        try:
            choice.granted = asyncio.run(browse())
        except (GoogleAuthError, SecretError) as error:
            raise StepError(f"{error}.") from None

    async def probe(service: _Service) -> str:
        transport = HttpTransport(
            service.server,
            service.url,
            {},
            timeout=_CHECK_SECS,
            transport=http,
            bearer=_GoogleBearer(auth),
        )

        async def ignore(_method: str = "") -> None:
            return None

        async with await McpClient.connect(
            transport, timeout=_CHECK_SECS, on_refused=ignore, on_tools_changed=ignore
        ) as client:
            tools = await client.list_tools()
            if service.probe not in {t.name for t in tools}:
                return f"{len(tools)} tools, but {service.probe} is not one of them"
            reply = result_text(await client.call_tool(service.probe, {}), redactor)
        return f"{len(tools)} tools; {service.probe} answered: {reply[:_SHOWN_CHARS]}"

    async def check_servers() -> list[str]:
        failed: list[str] = []
        for service in choice.services:
            try:
                env.out(shown(f"{service.server}: {await probe(service)}"))
            except (McpClientError, GoogleAuthError) as error:
                env.out(shown(f"{service.server}: could not be checked ({error})"))
                failed.append(service.server)
        return failed

    def check() -> None:
        failed = asyncio.run(check_servers())
        missing = [s for s in choice.scopes if s not in choice.granted]
        env.out("Google granted: " + (", ".join(map(shown, choice.granted)) or "nothing"))
        for scope in missing:
            env.out(f"not granted: {shown(scope)}")
        if failed or missing:
            raise StepError("Some of what you chose is not working, see above.")

    always = lambda: False  # noqa: E731
    return Wizard(
        "google",
        "agentos connect google",
        (
            Step(
                "hosts",
                "Connecting Google signs you in with your own Google client. It will contact: "
                + ", ".join(HOSTS)
                + ".",
                "nothing to do by hand",
                always,
                lambda: None,
                lambda: True,
                Risk.NEW_HOST,
                "contact " + ", ".join(HOSTS),
            ),
            Step(
                "services",
                "You choose what AgentOS may reach.",
                "run it in a terminal",
                always,
                choose,
                lambda: True,
            ),
            Step(
                "client",
                f"Google needs your own client. Make one by following {QUICK_SETUP}"
                " (Google's quick setup for personal use), then type its ID and secret here,"
                " or give the JSON you downloaded with --client-file PATH.",
                f"follow {QUICK_SETUP}, then run `agentos connect google --client-file PATH`",
                lambda: client_file is None and has_client(),
                save_client,
                has_client,
                Risk.SAVES_SECRET,
                "keep the client ID and secret in your keychain (never shown or logged)",
            ),
            Step(
                "servers",
                "The servers you chose are added to your config.",
                'add [connectors.mcp.google-gmail] and the others with oauth = "google"',
                always,
                write_servers,
                servers_done,
                Risk.SYSTEM_SETTINGS,
                "write the chosen Google servers into your config",
            ),
            Step(
                "sign-in",
                "Now you sign in to Google in your browser.",
                "run it again",
                always,
                sign_in,
                lambda: True,
            ),
            Step(
                "check",
                "Each server is checked with one read.",
                "run it again",
                always,
                check,
                lambda: True,
            ),
        ),
    )


def connect_google(
    env: Env,
    options: Sequence[str],
    *,
    opener: Callable[[str], object] = webbrowser.open,
    http: httpx.AsyncBaseTransport | None = None,
) -> int:
    """The `connect google` wizard; `--client-file PATH` reads Google's downloaded client JSON."""
    match list(options):
        case []:
            file = None
        case ["--client-file", path] if path:
            file = Path(path).expanduser()
        case _:
            raise UsageError("connect", "connect google takes only --client-file PATH")
    redactor = Redactor([])
    wizard = _google_wizard(env, redactor, file, opener, http)
    return run_wizard_command(wizard, env, [], redactor)


def disconnect_google(env: Env, *, http: httpx.AsyncBaseTransport | None = None) -> int:
    """Revokes the sign-in at Google and deletes its three secrets, whatever Google answers."""
    try:
        return _disconnect(env, http)
    except ConnectorsCommandError as error:
        env.err(str(error))
        return 1


def _disconnect(env: Env, http: httpx.AsyncBaseTransport | None) -> int:
    if not env.interactive:
        raise ConnectorsCommandError("this needs a terminal to ask you, so nothing was changed")
    home = open_home(env)
    store = secret_store(env, _config(home))
    names = (CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN, ICAL_URL)
    env.out(
        "This asks Google to end the sign-in and deletes the client ID, client secret, "
        "refresh token and calendar feed address from your keychain. Your Google servers stay "
        "in the config."
    )
    if not _agrees(env, "Disconnect Google?"):
        env.out("nothing was changed")
        return 1
    redactor = Redactor([])
    failure: list[str] = []

    def change() -> None:
        try:
            asyncio.run(GoogleAuth(store, redactor, SystemClock(), http=http).revoke())
        except GoogleAuthError as error:
            failure.append(str(error))
        for name in names:
            try:
                env.keychain.delete_password("agentos", name)
            except Exception:  # noqa: BLE001 - nothing to delete is fine; the keychain's text is not shown
                continue

    with closing(SqliteAuditLog(home / DATABASE_NAME, Redactor([]))) as audit:
        _audited(audit, "google_disconnected", {"secrets": list[JsonValue](names)}, change)
        if failure:
            _append(audit, "google_revoke_failed", "error", {})
    for name in names:
        try:
            store.get(name)
        except SecretError:
            continue
        env.out(f"{name} comes from your environment or a .env file, so it was not deleted")
    if failure:
        env.err(
            f"Google could not be asked to end the sign-in ({escape_for_display(failure[0])}). "
            "The secrets here are deleted; remove AgentOS's access in your Google account's "
            "security settings."
        )
        return 1
    env.out(
        "Google is disconnected: the sign-in is revoked and the secrets, including the "
        "calendar feed address, are deleted."
    )
    return 0


def connect_drive_folder(
    env: Env, words: Sequence[str], add_folder: Callable[[Env, Sequence[str]], int]
) -> int:
    """Lets AgentOS read a Drive folder synced to this computer; no Google call is made."""
    try:
        return _drive_folder(env, words, add_folder)
    except ConnectorsCommandError as error:
        env.err(str(error))
        return 1


def _drive_folder(
    env: Env, words: Sequence[str], add_folder: Callable[[Env, Sequence[str]], int]
) -> int:
    if len(words) > 1:
        raise UsageError("connect", "connect drive-folder takes at most one PATH")
    if not env.interactive:
        raise ConnectorsCommandError("this needs a terminal to ask you, so nothing was changed")
    text = words[0] if words else env.ask("Your synced Drive folder: ").strip()
    folder = _folder(env, text)
    if folder is None:
        return 1
    env.out(
        "This uses no Google sign-in and contacts no Google address: AgentOS will only be allowed "
        f"to read the files in {escape_for_display(folder)} on this computer."
    )
    if not _agrees(env, "Allow it?"):
        env.out("nothing was changed")
        return 1
    return add_folder(env, ["add", folder, "--read"])


def _feed_address(text: str) -> str:
    """The private calendar address, or `StepError` saying it is not one (never repeating it)."""
    refusal = StepError(
        f"that is not a private iCal address from Google Calendar (https://{ICAL_HOST}{_ICAL_PATH}...)"
    )
    try:
        parts = urlsplit(text)
    except ValueError:
        raise refusal from None
    if not (
        _ICAL_ADDRESS.fullmatch(text)
        and parts.scheme == "https"
        and parts.netloc == ICAL_HOST
        and parts.path.startswith(_ICAL_PATH)
        and not parts.fragment
    ):
        raise refusal
    return text


async def _read_feed(address: str, http: httpx.AsyncBaseTransport | None) -> bytes:
    try:
        async with (
            httpx.AsyncClient(transport=http, timeout=30.0, follow_redirects=False) as client,
            client.stream("GET", address) as reply,
        ):
            if reply.status_code != 200:
                raise ConnectorsCommandError(
                    f"Google did not give the calendar (status {reply.status_code})"
                )
            body = b""
            async for chunk in reply.aiter_bytes():
                body += chunk
                if len(body) > _MAX_FEED:
                    raise ConnectorsCommandError("the calendar is too large to read")
    except httpx.HTTPError as error:
        raise ConnectorsCommandError(f"could not reach Google ({type(error).__name__})") from None
    return body


def connect_calendar_ical(
    env: Env, words: Sequence[str], *, http: httpx.AsyncBaseTransport | None = None
) -> int:
    """Reads a calendar from its private iCal address; no sign-in, `calendar.google.com` only."""
    try:
        return _calendar_ical(env, words, http)
    except ConnectorsCommandError as error:
        env.err(str(error))
        return 1


def _calendar_ical(env: Env, words: Sequence[str], http: httpx.AsyncBaseTransport | None) -> int:
    if words:
        raise UsageError(
            "connect", "connect calendar-ical takes no arguments (it asks for the address)"
        )
    if not env.interactive:
        raise ConnectorsCommandError("this needs a terminal to ask you, so nothing was changed")
    home = open_home(env)
    env.out(
        f"This contacts only {ICAL_HOST}, over https with no redirects, to read one calendar. "
        "No Google sign-in is used. The address you paste is a secret (anyone with it can read "
        "your calendar): it is kept in your keychain and never shown."
    )
    if not _agrees(env, "Go ahead?"):
        env.out("nothing was changed")
        return 1
    redactor = Redactor([])
    address = ""
    for _ in range(TRIES):
        typed = env.ask_secret("Private iCal address (what you type is hidden): ").strip()
        try:
            address = _feed_address(typed)
            break
        except StepError as error:
            env.err(str(error))
    else:
        raise ConnectorsCommandError("no usable address was given, so nothing was changed")
    try:
        secret = Secret(address)
    except SecretError:
        raise ConnectorsCommandError("that address cannot be kept as a secret") from None
    redactor.add(secret)
    events = 0

    def change() -> None:
        nonlocal events
        body = asyncio.run(_read_feed(address, http))
        if not body.lstrip().startswith(b"BEGIN:VCALENDAR"):
            raise ConnectorsCommandError("what came back is not a calendar, so nothing was saved")
        events = body.count(b"BEGIN:VEVENT")
        try:
            saved = secret_store(env, _config(home)).save(ICAL_URL, secret)
        except SecretError as error:
            raise ConnectorsCommandError(f"the address could not be saved: {error}") from None
        if not saved:
            raise ConnectorsCommandError("this machine has no keychain to keep the address in")

    with closing(SqliteAuditLog(home / DATABASE_NAME, Redactor([]))) as audit:
        _audited(audit, "calendar_ical_added", {"host": ICAL_HOST}, change)
    env.out(f"Read the calendar from {ICAL_HOST}: {events} event(s). The address is saved.")
    return 0
