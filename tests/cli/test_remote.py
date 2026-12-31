"""Acceptance tests for `agentos remote` (docs/PLAN.md, SRV 36 to 38)."""

import asyncio
import json
import unicodedata
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network
from pathlib import Path

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st
from textual.widgets import Static

from agentos.cli.approval import ApprovalScreen
from agentos.cli.commands import USAGE
from agentos.cli.remote import (
    ApprovalsApp,
    RemoteError,
    check_url,
    open_client,
    remote_add,
    remote_approvals,
    remote_run,
)
from agentos.cli.startup import Env
from agentos.core.audit import AuditEvent
from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId
from agentos.core.models import ModelResponse, ToolCall
from tests.server.harness import Server, serving
from tests.support.asgi_stream import StreamingAsgi
from tests.support.keychain import FakeKeychain
from tests.support.model import calls, says
from tests.support.terminal import Terminal

pytestmark = pytest.mark.anyio

URL = "http://10.0.0.5:8765"
ESC = chr(0x1B)
RLO = chr(0x202E)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def desktop(tmp_path: Path, transport: httpx.AsyncBaseTransport, *answers: str) -> Terminal:
    """A scripted terminal in an empty folder, with the server reached through `transport`."""
    folder = tmp_path / "desktop"
    folder.mkdir(exist_ok=True)
    term = Terminal(folder, *answers)
    term.remote = transport  # type: ignore[attr-defined]
    return term


def env_of(term: Terminal) -> Env:
    return replace(term.env(), remote_transport=term.remote)  # type: ignore[attr-defined]


async def pair(
    tmp_path: Path, server: Server, kind: DeviceKind = DeviceKind.DEVICE, name: str = "desktop"
) -> Terminal:
    """A terminal that has run `agentos remote add` against the server."""
    term = desktop(
        tmp_path, StreamingAsgi(server.app), server.devices.create_pairing_code(name, kind)
    )
    assert await remote_add(env_of(term), URL) == 0
    return term


def stored_token(term: Terminal) -> str:
    (value,) = term.keychain.items.values()
    return str(json.loads(value)["token"])


def read_file_then_say(
    path: Path, final: str = "the file says hello"
) -> tuple[ModelResponse, ModelResponse]:
    return (calls(ToolCall("c1", "read_file", {"path": str(path)})), says(final))


def sse(events: list[tuple[str, dict[str, object]]]) -> bytes:
    return "".join(
        f"id: {i}\nevent: {kind}\ndata: {json.dumps(data)}\n\n"
        for i, (kind, data) in enumerate(events, 1)
    ).encode()


def scripted_server(
    task: TaskId, events: list[tuple[str, dict[str, object]]]
) -> httpx.MockTransport:
    """A server that only says what the test scripts, to check what the client does with it."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/events":
            return httpx.Response(200, content=sse(events))
        assert request.url.path == "/tasks"
        return httpx.Response(202, json={"id": str(task)})

    return httpx.MockTransport(handle)


def logged_in(tmp_path: Path, transport: httpx.AsyncBaseTransport, url: str = URL) -> Terminal:
    term = desktop(tmp_path, transport)
    term.keychain = FakeKeychain(
        {("agentos-remote", "server"): json.dumps({"url": url, "token": "tok"})}
    )
    return term


def no_hiding_characters(text: str) -> bool:
    return all(c == "\n" or unicodedata.category(c) not in {"Cc", "Cf", "Co", "Cs"} for c in text)


# SRV 36: pairing


async def test_srv_36_add_pairs_with_the_code_and_keeps_the_token_in_the_keychain_only(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path / "home") as s:
        term = await pair(tmp_path, s)
        token = stored_token(term)
        assert token
        assert token not in term.printed
        assert "paired" in term.printed
        assert list((tmp_path / "desktop").rglob("*")) == []  # no file anywhere
        # the saved server address and token work: a task can be sent with them
        assert (await open_client(env_of(term)).get("/tasks")).status_code == 200


async def test_srv_36_a_wrong_code_pairs_nothing_and_says_so(tmp_path: Path) -> None:
    async with serving(tmp_path / "home") as s:
        term = desktop(tmp_path, StreamingAsgi(s.app), "WRONGCODE")
        assert await remote_add(env_of(term), URL) == 1
        assert term.keychain.items == {}
        assert "code" in "".join(term.err)


async def test_srv_36_a_code_made_for_a_client_is_refused_and_nothing_is_kept(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path / "home") as s:
        code = s.devices.create_pairing_code("tool", DeviceKind.CLIENT)
        term = desktop(tmp_path, StreamingAsgi(s.app), code)
        assert await remote_add(env_of(term), URL) == 1
        assert term.keychain.items == {}
        assert "--kind device" in "".join(term.err)


async def test_srv_36_with_no_keychain_the_token_is_not_printed_or_written_anywhere(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path / "home") as s:
        term = desktop(
            tmp_path, StreamingAsgi(s.app), s.devices.create_pairing_code("desk", DeviceKind.DEVICE)
        )
        term.keychain = FakeKeychain(absent=True)
        assert await remote_add(env_of(term), URL) == 1
        assert "keychain" in "".join(term.err)
        assert list((tmp_path / "desktop").rglob("*")) == []
        # the server's only copy of the token is the one the client held, and it is gone
        assert s.devices.list_devices()[0].name == "desk"


async def test_srv_36_the_code_is_asked_for_without_echo(tmp_path: Path) -> None:
    async with serving(tmp_path / "home") as s:
        term = desktop(tmp_path, StreamingAsgi(s.app))
        env = replace(env_of(term), ask=_never)
        term.answers.append("WRONGCODE")
        await remote_add(env, URL)
        assert term.answers == []  # the code was read, with the no-echo prompt


def _never(_prompt: str) -> str:
    raise AssertionError("the pairing code must not be read with an echoing prompt")


# SRV 37: run


async def test_srv_37_run_sends_the_task_follows_it_and_prints_the_reply(tmp_path: Path) -> None:
    note = tmp_path / "work" / "note.txt"
    note.parent.mkdir()
    note.write_text("hello")
    async with serving(
        tmp_path / "home",
        *read_file_then_say(note),
        allowed=note.parent,
    ) as s:
        term = await pair(tmp_path, s)
        assert await remote_run(env_of(term), "what is in the note?") == 0
        assert term.out[1:] == ["the file says hello"]  # after the pairing line
        assert "read_file" in "".join(term.err)  # the tool shows as it does in the chat


async def test_srv_37_the_task_is_a_command_from_the_desktop_device(tmp_path: Path) -> None:
    async with serving(tmp_path / "home", says("done")) as s:
        term = await pair(tmp_path, s, name="my-mac")
        assert await remote_run(env_of(term), "hi") == 0
        task = next(t for t in s.runtime.tasks.recent(s.runtime.user, 5))
        assert task.input == "hi"
        assert task.origin.sender is not None
        assert task.origin.sender.name == "my-mac"


async def test_srv_37_every_piece_of_server_text_is_escaped_before_it_is_shown(
    tmp_path: Path,
) -> None:
    task = TaskId.new()
    hostile = f"{ESC}[31mred{RLO}drowssap"
    events: list[tuple[str, dict[str, object]]] = [
        (
            "tool_started",
            {
                "task": str(task),
                "agent": "main",
                "step": 1,
                "call": "c",
                "tool": f"t{ESC}",
                "summary": hostile,
            },
        ),
        (
            "tool_finished",
            {
                "task": str(task),
                "agent": "main",
                "step": 1,
                "call": "c",
                "tool": "t",
                "ok": True,
                "brief": hostile,
            },
        ),
        (
            "task_finished",
            {
                "task": str(task),
                "agent": "main",
                "step": 1,
                "status": "succeeded",
                "reply": hostile,
            },
        ),
    ]
    term = logged_in(tmp_path, scripted_server(task, events))
    assert await remote_run(env_of(term), "go") == 0
    assert no_hiding_characters(term.printed)
    assert "red" in term.printed  # still readable, just not active


async def test_srv_37_a_failed_task_shows_its_escaped_reason_and_exits_1(tmp_path: Path) -> None:
    task = TaskId.new()
    events: list[tuple[str, dict[str, object]]] = [
        (
            "task_finished",
            {
                "task": str(task),
                "agent": "main",
                "step": 1,
                "status": "failed",
                "reason": f"bad{ESC}[0m",
            },
        ),
    ]
    term = logged_in(tmp_path, scripted_server(task, events))
    assert await remote_run(env_of(term), "go") == 1
    assert "bad" in "".join(term.err)
    assert no_hiding_characters(term.printed)


async def test_srv_37_events_of_other_tasks_are_not_shown(tmp_path: Path) -> None:
    task, other = TaskId.new(), TaskId.new()
    events: list[tuple[str, dict[str, object]]] = [
        (
            "task_finished",
            {
                "task": str(other),
                "agent": "main",
                "step": 1,
                "status": "succeeded",
                "reply": "NOT MINE",
            },
        ),
        (
            "task_finished",
            {"task": str(task), "agent": "main", "step": 1, "status": "succeeded", "reply": "mine"},
        ),
    ]
    term = logged_in(tmp_path, scripted_server(task, events))
    assert await remote_run(env_of(term), "go") == 0
    assert term.out == ["mine"]


async def test_srv_37_a_stream_that_ends_early_says_the_task_may_still_run(tmp_path: Path) -> None:
    task = TaskId.new()
    term = logged_in(tmp_path, scripted_server(task, []))
    assert await remote_run(env_of(term), "go") == 1
    assert str(task) in "".join(term.err)


async def test_srv_37_a_waiting_approval_points_to_the_approvals_command(tmp_path: Path) -> None:
    task = TaskId.new()
    events: list[tuple[str, dict[str, object]]] = [
        (
            "approval_asked",
            {
                "task": str(task),
                "agent": "main",
                "step": 1,
                "call": "c",
                "tool": "shell",
                "summary": "rm",
                "reason": "r",
            },
        ),
        ("task_finished", {"task": str(task), "agent": "main", "step": 1, "status": "cancelled"}),
    ]
    term = logged_in(tmp_path, scripted_server(task, events))
    assert await remote_run(env_of(term), "go") == 130
    assert "agentos remote approvals" in "".join(term.err)


async def test_srv_37_without_pairing_it_says_to_run_add_first(tmp_path: Path) -> None:
    async with serving(tmp_path / "home") as s:
        term = desktop(tmp_path, StreamingAsgi(s.app))
        assert await remote_run(env_of(term), "hi") == 1
        assert "agentos remote add" in "".join(term.err)


async def test_srv_37_a_revoked_desktop_is_told_to_pair_again(tmp_path: Path) -> None:
    async with serving(tmp_path / "home", says("x")) as s:
        term = await pair(tmp_path, s)
        s.devices.revoke("desktop")
        assert await remote_run(env_of(term), "hi") == 1
        assert "agentos remote add" in "".join(term.err)
        assert stored_token(term) not in term.printed


# SRV 38: approvals


def delete_then_say(target: Path) -> tuple[ModelResponse, ModelResponse]:
    return (calls(ToolCall("c1", "delete_file", {"path": str(target)})), says("all done"))


async def dialog_up(app: ApprovalsApp, pilot: object) -> None:
    for _ in range(200):
        if isinstance(app.screen, ApprovalScreen):
            return
        await pilot.pause(0.05)  # type: ignore[attr-defined]
    raise AssertionError("the dialog never appeared")


def waiting_server(tmp_path: Path) -> AbstractAsyncContextManager[Server]:
    target = tmp_path / "work" / "old.txt"
    target.parent.mkdir()
    target.write_text("x")
    return serving(
        tmp_path / "home",
        *delete_then_say(target),
        approvals=True,
        allowed=target.parent,
    )


def answers_in_audit(s: Server, task: str) -> list[AuditEvent]:
    return [
        e for e in s.runtime.audit.for_task(TaskId.parse(task)) if e.kind == "approval_answered"
    ]


async def test_srv_38_the_pointer_starts_on_no_so_enter_alone_never_approves(
    tmp_path: Path,
) -> None:
    async with waiting_server(tmp_path) as s:
        term = await pair(tmp_path, s)
        task = await s.send(s.pair_directly("phone"), "clean up")
        app = ApprovalsApp(open_client(env_of(term)))
        async with app.run_test(size=(100, 40)) as pilot:
            await dialog_up(app, pilot)
            await pilot.press("enter")  # No, and then it asks why
            await pilot.press("enter")  # sends the answer with no comment
            ended = await s.ended(s.pair_directly("watcher"), task)
        assert ended["reply"] == "all done"  # the model was told no and went on
        (answer,) = answers_in_audit(s, task)
        assert answer.detail["answer"] == "denied"
        assert answer.detail["channel"] == "desktop"
        assert answer.detail["device"] == "desktop"


async def test_srv_38_a_yes_from_the_keyboard_is_sent_on_the_desktop_channel(
    tmp_path: Path,
) -> None:
    async with waiting_server(tmp_path) as s:
        term = await pair(tmp_path, s)
        task = await s.send(s.pair_directly("phone"), "clean up")
        app = ApprovalsApp(open_client(env_of(term)))
        async with app.run_test(size=(100, 40)) as pilot:
            await dialog_up(app, pilot)
            await pilot.press("y")
            await s.ended(s.pair_directly("watcher"), task)
        (answer,) = answers_in_audit(s, task)
        assert (answer.detail["answer"], answer.detail["channel"]) == ("approved", "desktop")


async def test_srv_38_a_request_someone_else_already_answered_changes_nothing_and_says_so(
    tmp_path: Path,
) -> None:
    async with waiting_server(tmp_path) as s:
        term = await pair(tmp_path, s)
        phone = s.pair_directly("phone")
        task = await s.send(phone, "clean up")
        app = ApprovalsApp(open_client(env_of(term)))
        async with app.run_test(size=(100, 40)) as pilot:
            await dialog_up(app, pilot)
            (waiting,) = (await s.request("GET", "/approvals", phone)).json()["approvals"]
            await s.request(
                "POST",
                f"/approvals/{waiting['id']}",
                phone,
                json={"answer": "deny", "channel": "phone"},
            )
            await pilot.press("y")
            await s.ended(phone, task)
            await pilot.pause(0.2)
        assert [e.detail["answer"] for e in answers_in_audit(s, task)] == ["denied"]
        assert any("already" in note for note in app.notes)


async def test_srv_38_with_nothing_waiting_it_says_so(tmp_path: Path) -> None:
    async with serving(tmp_path / "home") as s:
        term = await pair(tmp_path, s)
        assert await remote_approvals(env_of(term)) == 0
        assert "nothing" in "".join(term.out)


async def test_srv_38_a_refused_token_is_told_to_pair_again(tmp_path: Path) -> None:
    async with serving(tmp_path / "home") as s:
        term = await pair(tmp_path, s)
        s.devices.revoke("desktop")
        assert await remote_approvals(env_of(term)) == 1
        assert "agentos remote add" in "".join(term.err)


async def test_srv_38_the_stored_address_is_checked_again_before_anything_is_sent(
    tmp_path: Path,
) -> None:
    sent: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(500)

    term = logged_in(tmp_path, httpx.MockTransport(handle), url="http://example.com")
    for command in (remote_run(env_of(term), "hi"), remote_approvals(env_of(term))):
        assert await command == 1
    assert sent == []
    assert "private" in "".join(term.err)


# SRV 38: which addresses may be used without TLS

_NETWORKS = [
    IPv4Network("127.0.0.0/8"),
    IPv4Network("100.64.0.0/10"),
    IPv4Network("10.0.0.0/8"),
    IPv4Network("172.16.0.0/12"),
    IPv4Network("192.168.0.0/16"),
    IPv6Network("::1/128"),
    IPv6Network("fc00::/7"),
]


def allowed(url: str) -> bool:
    try:
        check_url(url)
    except RemoteError:
        return False
    return True


@given(st.ip_addresses(v=4) | st.ip_addresses(v=6), st.integers(1024, 65535))
def test_srv_38_plain_http_is_allowed_only_to_loopback_tailscale_and_private_addresses(
    address: IPv4Address | IPv6Address, port: int
) -> None:
    host = f"[{address}]" if address.version == 6 else str(address)
    expected = any(address.version == n.version and address in n for n in _NETWORKS)
    assert allowed(f"http://{host}:{port}") is expected


@given(st.ip_addresses(v=4) | st.ip_addresses(v=6))
def test_srv_38_https_is_allowed_to_any_address(address: IPv4Address | IPv6Address) -> None:
    host = f"[{address}]" if address.version == 6 else str(address)
    assert allowed(f"https://{host}")


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "http://localhost.evil.com",
        "http://10.0.0.5.evil.com",
        "http://0.0.0.0",
        "http://169.254.169.254",
        "http://user:pw@10.0.0.5",
        "ftp://10.0.0.5",
        "10.0.0.5",
        "http://",
        "http://10.0.0.5:99999",
    ],
)
def test_srv_38_unsafe_or_malformed_addresses_are_refused(url: str) -> None:
    assert not allowed(url)


@pytest.mark.parametrize(
    "url",
    ["http://localhost:8765", "http://127.0.0.1", "https://box.example.com", "http://100.100.1.2"],
)
def test_srv_38_loopback_and_https_addresses_are_accepted(url: str) -> None:
    assert allowed(url)


def test_srv_38_the_address_is_kept_without_a_trailing_slash_or_query() -> None:
    assert check_url("https://box.example.com/api/?x=1#y") == "https://box.example.com/api"


async def test_srv_38_add_refuses_a_plain_http_address_before_asking_for_a_code(
    tmp_path: Path,
) -> None:
    term = desktop(tmp_path, httpx.MockTransport(lambda r: httpx.Response(500)))
    assert await remote_add(env_of(term), "http://example.com") == 1
    assert term.answers == []
    assert term.keychain.items == {}


def test_srv_38_the_usage_lists_the_remote_commands() -> None:
    for line in ("agentos remote add URL", "agentos remote run TEXT", "agentos remote approvals"):
        assert line in USAGE


def test_srv_38_a_refused_address_exits_without_touching_the_keychain(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    assert term.run("remote", "add", "http://example.com") == 1
    assert term.keychain.calls == []


# What the client shows for each kind of event and each kind of trouble


def event(task: TaskId, kind: str, **fields: object) -> tuple[str, dict[str, object]]:
    return kind, {"task": str(task), "agent": "main", "step": 1, **fields}


async def test_srv_37_tools_are_shown_with_what_they_did_and_whether_it_worked(
    tmp_path: Path,
) -> None:
    task = TaskId.new()
    events = [
        event(task, "tool_started", call="c1", tool="read_file", summary="read /w/a.txt"),
        event(task, "tool_finished", call="c1", tool="read_file", ok=True, brief="12 bytes"),
        event(task, "tool_started", call="c2", tool="shell", summary="run ls"),
        event(task, "tool_finished", call="c2", tool="shell", ok=False, brief="no such folder"),
        event(task, "task_finished", status="failed", reason="gave up"),
    ]
    term = logged_in(tmp_path, scripted_server(task, events))
    assert await remote_run(env_of(term), "go") == 1
    assert term.err[1:] == [
        "read_file(read /w/a.txt)",
        "  12 bytes",
        "shell(run ls)",
        "  failed: no such folder",
        "the task failed: gave up",
    ]
    assert term.out == []


async def test_srv_37_keep_alives_and_malformed_events_are_ignored(tmp_path: Path) -> None:
    task = TaskId.new()
    good = sse([event(task, "task_finished", status="succeeded", reply="fine")])
    body = (
        b": keep-alive\n\n"
        b"event: tool_started\ndata: not json\n\n"
        b"event: tool_started\ndata: [1, 2]\n\n"
        b"data: {}\n\n"
        b"event: model_text\n\n" + good
    )

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/events":
            return httpx.Response(200, content=body)
        return httpx.Response(202, json={"id": str(task)})

    term = logged_in(tmp_path, httpx.MockTransport(handle))
    assert await remote_run(env_of(term), "go") == 0
    assert term.out == ["fine"]
    assert term.err == [f"task {task}"]


@pytest.mark.parametrize(
    ("status", "body", "shown"),
    [
        (503, {"error": f"busy{ESC}[0m"}, "503"),
        (429, {"error": "today's spend limit is reached"}, "wait"),
        (400, {"error": "send a JSON object"}, "send a JSON object"),
    ],
)
async def test_srv_37_a_refused_task_says_why_with_the_servers_words_escaped(
    tmp_path: Path, status: int, body: dict[str, str], shown: str
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/events":
            return httpx.Response(200, content=b"")
        return httpx.Response(status, json=body)

    term = logged_in(tmp_path, httpx.MockTransport(handle))
    assert await remote_run(env_of(term), "go") == 1
    assert shown in "".join(term.err)
    assert no_hiding_characters(term.printed)


async def test_srv_37_an_unreachable_server_is_reported_without_details(tmp_path: Path) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("secret-host-detail", request=request)

    term = logged_in(tmp_path, httpx.MockTransport(handle))
    assert await remote_run(env_of(term), "go") == 1
    assert "could not reach" in "".join(term.err)
    assert "secret-host-detail" not in term.printed


async def test_srv_37_a_reply_with_no_task_id_is_not_trusted(tmp_path: Path) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/events":
            return httpx.Response(200, content=b"")
        return httpx.Response(202, json={"id": "not-an-id"})

    term = logged_in(tmp_path, httpx.MockTransport(handle))
    assert await remote_run(env_of(term), "go") == 1
    assert "unexpected" in "".join(term.err)


@pytest.mark.parametrize("saved", ["not json", "{}", '{"url": "http://10.0.0.5"}', "[1]"])
async def test_srv_37_a_damaged_saved_pairing_says_to_pair_again(
    tmp_path: Path, saved: str
) -> None:
    term = desktop(tmp_path, httpx.MockTransport(lambda r: httpx.Response(500)))
    term.keychain = FakeKeychain({("agentos-remote", "server"): saved})
    assert await remote_run(env_of(term), "go") == 1
    assert "agentos remote add" in "".join(term.err)


async def test_srv_37_a_keychain_that_fails_is_reported_without_its_own_words(
    tmp_path: Path,
) -> None:
    term = desktop(tmp_path, httpx.MockTransport(lambda r: httpx.Response(500)))
    term.keychain = FakeKeychain(error=RuntimeError("backend says secret-detail"))
    assert await remote_run(env_of(term), "go") == 1
    assert "keychain" in "".join(term.err)
    assert "secret-detail" not in term.printed


async def test_srv_36_a_keychain_that_keeps_the_wrong_value_is_an_error(tmp_path: Path) -> None:
    async with serving(tmp_path / "home") as s:
        term = desktop(
            tmp_path, StreamingAsgi(s.app), s.devices.create_pairing_code("d", DeviceKind.DEVICE)
        )
        term.keychain = FakeKeychain(corrupts=True)
        assert await remote_add(env_of(term), URL) == 1
        assert "keychain" in "".join(term.err)


async def test_srv_36_a_keychain_that_fails_to_write_does_not_leak_its_words(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path / "home") as s:
        term = desktop(
            tmp_path, StreamingAsgi(s.app), s.devices.create_pairing_code("d", DeviceKind.DEVICE)
        )
        term.keychain = FakeKeychain(error=RuntimeError("backend says secret-detail"))
        assert await remote_add(env_of(term), URL) == 1
        assert "secret-detail" not in term.printed


async def test_srv_36_with_no_terminal_it_asks_for_nothing(tmp_path: Path) -> None:
    term = desktop(tmp_path, httpx.MockTransport(lambda r: httpx.Response(500)), "CODE")
    term.interactive = False
    assert await remote_add(env_of(term), URL) == 1
    assert term.answers == ["CODE"]
    assert "terminal" in "".join(term.err)


@pytest.mark.parametrize(
    ("status", "body", "shown"),
    [
        (429, {}, "wait"),
        (409, {"error": "cannot pair this device"}, "cannot pair"),
        (200, {"name": "x"}, "unexpected"),
    ],
)
async def test_srv_36_a_server_that_will_not_pair_says_why(
    tmp_path: Path, status: int, body: dict[str, str], shown: str
) -> None:
    term = desktop(tmp_path, httpx.MockTransport(lambda r: httpx.Response(status, json=body)), "C")
    assert await remote_add(env_of(term), URL) == 1
    assert shown in "".join(term.err)
    assert term.keychain.items == {}


async def test_srv_36_the_code_is_sent_without_stray_spaces(tmp_path: Path) -> None:
    seen: list[bytes] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(401)

    term = desktop(tmp_path, httpx.MockTransport(handle), "  ABCD2345 \n")
    await remote_add(env_of(term), URL)
    assert json.loads(seen[0]) == {"code": "ABCD2345"}


async def test_srv_36_an_unreachable_server_is_reported_without_details(tmp_path: Path) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("secret-host-detail", request=request)

    term = desktop(tmp_path, httpx.MockTransport(handle), "CODE")
    assert await remote_add(env_of(term), URL) == 1
    assert "could not reach" in "".join(term.err)
    assert "secret-host-detail" not in term.printed


async def test_srv_38_approvals_for_an_unreachable_server_exit_1(tmp_path: Path) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    term = logged_in(tmp_path, httpx.MockTransport(handle))
    assert await remote_approvals(env_of(term)) == 1
    assert "could not reach" in "".join(term.err)


async def test_srv_38_a_server_that_sends_a_broken_list_is_not_trusted(tmp_path: Path) -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"approvals": [{"id": 1}]}))
    term = logged_in(tmp_path, transport)
    assert await remote_approvals(env_of(term)) == 1
    assert "unexpected" in "".join(term.err)


async def test_srv_38_each_waiting_request_gets_its_own_dialog_and_its_own_answer(
    tmp_path: Path,
) -> None:
    first, second = tmp_path / "work" / "a.txt", tmp_path / "work" / "b.txt"
    first.parent.mkdir()
    first.write_text("a")
    second.write_text("b")
    replies = (
        calls(ToolCall("c1", "delete_file", {"path": str(first)})),
        calls(ToolCall("c2", "delete_file", {"path": str(second)})),
        says("done"),
        says("done"),
    )
    async with serving(tmp_path / "home", *replies, approvals=True, allowed=first.parent) as s:
        term = await pair(tmp_path, s)
        phone = s.pair_directly("phone")
        one = await s.send(phone, "first")
        while len((await s.request("GET", "/approvals", phone)).json()["approvals"]) < 1:
            await asyncio.sleep(0.01)
        two = await s.send(phone, "second")
        while len((await s.request("GET", "/approvals", phone)).json()["approvals"]) < 2:
            await asyncio.sleep(0.01)
        app = ApprovalsApp(open_client(env_of(term)))
        async with app.run_test(size=(100, 40)) as pilot:
            await dialog_up(app, pilot)
            await pilot.press("enter", "enter")  # No
            while not answers_in_audit(s, one):
                await pilot.pause(0.05)
            await dialog_up(app, pilot)
            await pilot.press("y")
            await s.ended(phone, two)
            await pilot.pause(0.2)
        assert [e.detail["answer"] for e in answers_in_audit(s, one)] == ["denied"]
        assert [e.detail["answer"] for e in answers_in_audit(s, two)] == ["approved"]
        assert app.notes == ["denied", "approved"]


async def test_srv_38_a_comment_with_a_denial_reaches_the_model(tmp_path: Path) -> None:
    async with waiting_server(tmp_path) as s:
        term = await pair(tmp_path, s)
        task = await s.send(s.pair_directly("phone"), "clean up")
        app = ApprovalsApp(open_client(env_of(term)))
        async with app.run_test(size=(100, 40)) as pilot:
            await dialog_up(app, pilot)
            await pilot.press("n", *"keep it", "enter")
            await s.ended(s.pair_directly("watcher"), task)
        (answer,) = answers_in_audit(s, task)
        assert answer.detail["comment"] == "keep it"


async def test_srv_38_ctrl_c_in_the_dialog_leaves_the_request_waiting(tmp_path: Path) -> None:
    async with waiting_server(tmp_path) as s:
        term = await pair(tmp_path, s)
        phone = s.pair_directly("phone")
        task = await s.send(phone, "clean up")
        app = ApprovalsApp(open_client(env_of(term)))
        async with app.run_test(size=(100, 40)) as pilot:
            await dialog_up(app, pilot)
            await pilot.press("ctrl+c")
            await pilot.pause(0.3)
        assert answers_in_audit(s, task) == []
        assert (await s.request("GET", "/approvals", phone)).json()["approvals"]
        assert app.failed
        assert any("waiting" in note for note in app.notes)


async def test_srv_37_a_reply_is_printed_with_its_layout_and_a_cancel_says_so(
    tmp_path: Path,
) -> None:
    task = TaskId.new()
    reply = "line one\nC:\\dir\ttabbed"
    term = logged_in(
        tmp_path,
        scripted_server(task, [event(task, "task_finished", status="succeeded", reply=reply)]),
    )
    assert await remote_run(env_of(term), "go") == 0
    assert term.out == [reply]
    stopped = logged_in(
        tmp_path, scripted_server(task, [event(task, "task_finished", status="cancelled")])
    )
    assert await remote_run(env_of(stopped), "go") == 130
    assert stopped.err[-1] == "the task was cancelled"


async def test_srv_37_an_event_with_a_missing_or_wrong_field_still_shows_without_failing(
    tmp_path: Path,
) -> None:
    task = TaskId.new()
    events = [
        event(task, "tool_started", tool="read_file", summary=5),
        event(task, "tool_finished", ok="yes", brief=None),
        event(task, "task_finished", status="succeeded", reply=7),
    ]
    term = logged_in(tmp_path, scripted_server(task, events))
    assert await remote_run(env_of(term), "go") == 0
    assert term.err[1:] == ["read_file()", "  failed: "]


async def test_srv_37_an_error_with_no_explanation_is_still_reported(tmp_path: Path) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/events":
            return httpx.Response(200, content=b"")
        return httpx.Response(500, text="oops")

    term = logged_in(tmp_path, httpx.MockTransport(handle))
    assert await remote_run(env_of(term), "go") == 1
    assert term.err == ["the server refused (500)"]


@pytest.mark.parametrize(
    "url",
    ["http://user@10.0.0.5", "http://:pw@10.0.0.5"],
)
def test_srv_38_an_address_with_a_user_name_or_password_is_refused(url: str) -> None:
    assert not allowed(url)


@pytest.mark.parametrize(
    "url",
    ["http://10.0.0.5:8765", "http://[::1]:8765", "https://[2001:db8::1]", "http://127.0.0.1"],
)
def test_srv_38_the_address_comes_back_with_its_port_and_brackets(url: str) -> None:
    assert check_url(url) == url


def approval_item(**fields: str) -> dict[str, str]:
    return {
        "id": "01990000-0000-7000-8000-000000000001",
        "task": str(TaskId.new()),
        "tool": "shell",
        "summary": "run ls",
        "reason": "runs a command",
        "agent": "main",
    } | fields


def listing(items: list[dict[str, str]], answered: int = 200) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"approvals": items})
        return httpx.Response(answered, json={"result": "x", "error": "nope"})

    return httpx.MockTransport(handle)


def shown(app: ApprovalsApp, selector: str) -> str:
    return str(app.screen.query_one(selector, Static).render())


async def test_srv_38_the_dialog_shows_the_servers_request_with_its_text_escaped(
    tmp_path: Path,
) -> None:
    item = approval_item(summary=f"rm -rf ~ {ESC}[2J{RLO}", agent="inbox")
    app = ApprovalsApp(open_client(env_of(logged_in(tmp_path, listing([item])))))
    async with app.run_test(size=(100, 40)) as pilot:
        await dialog_up(app, pilot)
        assert shown(app, "#title") == "shell"
        assert "rm -rf ~" in shown(app, "#action")
        assert no_hiding_characters(shown(app, "#action"))
        assert "inbox" in str(app.screen.query(Static)[1].render())
        assert "runs a command" in str(app.screen.query(Static)[3].render())
        await pilot.press("escape")
    assert app.notes == ["denied"]


async def test_srv_38_a_request_that_stays_listed_after_an_answer_is_asked_only_once(
    tmp_path: Path,
) -> None:
    app = ApprovalsApp(open_client(env_of(logged_in(tmp_path, listing([approval_item()])))))
    async with app.run_test(size=(100, 40)) as pilot:
        await dialog_up(app, pilot)
        await pilot.press("y")
        await pilot.pause(0.5)
        assert not isinstance(app.screen, ApprovalScreen)  # no second dialog for the same request
    assert app.notes == ["approved"]
    assert not app.failed


@pytest.mark.parametrize("answered", [404, 409])
async def test_srv_38_an_answer_the_server_says_came_too_late_changes_nothing(
    tmp_path: Path, answered: int
) -> None:
    app = ApprovalsApp(
        open_client(env_of(logged_in(tmp_path, listing([approval_item()], answered))))
    )
    async with app.run_test(size=(100, 40)) as pilot:
        await dialog_up(app, pilot)
        await pilot.press("y")
        await pilot.pause(0.5)
    assert app.notes == ["already answered, or no longer waiting: nothing was changed"]
    assert not app.failed


async def test_srv_38_an_answer_the_server_refuses_is_reported_and_ends_the_session(
    tmp_path: Path,
) -> None:
    app = ApprovalsApp(open_client(env_of(logged_in(tmp_path, listing([approval_item()], 500)))))
    async with app.run_test(size=(100, 40)) as pilot:
        await dialog_up(app, pilot)
        await pilot.press("y")
        await pilot.pause(0.5)
    assert app.notes == ["the server refused (500): nope"]
    assert app.failed


async def test_srv_38_approvals_without_a_pairing_says_to_run_add_first(tmp_path: Path) -> None:
    term = desktop(tmp_path, httpx.MockTransport(lambda r: httpx.Response(500)))
    assert await remote_approvals(env_of(term)) == 1
    assert "agentos remote add" in "".join(term.err)


def decided_late(body: dict[str, str]) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"approvals": [approval_item()]})
        return httpx.Response(409, json=body)

    return httpx.MockTransport(handle)


@pytest.mark.parametrize(
    ("body", "note"),
    [
        ({"result": "already_decided", "answered_on": "phone"}, "already answered on the phone"),
        ({"result": "already_decided", "answered_on": "cli"}, "already answered in the terminal"),
        ({"result": "already_decided", "answered_on": "web"}, "already answered in the browser"),
        (
            {"result": "already_decided", "answered_on": "desktop"},
            "already answered on the desktop",
        ),
        ({"result": "ended"}, "expired"),
    ],
)
async def test_mob_8_a_late_answer_says_where_it_was_answered_or_that_it_expired(
    tmp_path: Path, body: dict[str, str], note: str
) -> None:
    app = ApprovalsApp(open_client(env_of(logged_in(tmp_path, decided_late(body)))))
    async with app.run_test(size=(100, 40)) as pilot:
        await dialog_up(app, pilot)
        await pilot.press("y")
        await pilot.pause(0.5)
    assert app.notes == [f"{note}: nothing was changed"]


async def test_mob_8_text_the_server_sends_as_the_channel_is_not_shown_raw(
    tmp_path: Path,
) -> None:
    body = {"result": "already_decided", "answered_on": f"{ESC}[2J{RLO}phone"}
    app = ApprovalsApp(open_client(env_of(logged_in(tmp_path, decided_late(body)))))
    async with app.run_test(size=(100, 40)) as pilot:
        await dialog_up(app, pilot)
        await pilot.press("y")
        await pilot.pause(0.5)
    (note,) = app.notes
    assert no_hiding_characters(note)
    assert "nothing was changed" in note
