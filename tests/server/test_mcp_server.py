"""Acceptance tests for AgentOS as an MCP server (docs/PLAN.md, CONN 52 to 63)."""

import asyncio
import json
import tempfile
from importlib.metadata import version
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from agentos.core.approval import ApprovalAnswer
from agentos.core.audit import Actor
from agentos.core.devices import DeviceKind
from agentos.core.ids import TaskId
from agentos.core.mcp import REQUESTED_REVISION
from agentos.core.models import ModelError, ToolCall
from tests.server.harness import HANG, KEY, Server, serving
from tests.support.approval import ScriptedApprover
from tests.support.model import Streamed, calls, says

pytestmark = pytest.mark.anyio

START = "start_client_task"
TOOLS = ["run_task", "task_status", "list_tasks", "cancel_task"]
SESSION = "Mcp-Session-Id"
MISSING = "0198a1b2-0000-7000-8000-000000000000"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def rpc(
    s: Server,
    token: str,
    method: str,
    params: object = None,
    *,
    session: str | None = None,
    id_: int | None = 1,
) -> httpx.Response:
    body: dict[str, object] = {"jsonrpc": "2.0", "method": method}
    if id_ is not None:
        body["id"] = id_
    if params is not None:
        body["params"] = params
    headers = {SESSION: session} if session else None
    return await s.request("POST", "/mcp", token, json=body, headers=headers)


async def opened(s: Server, token: str) -> str:
    """Runs the first message of a session and returns its id."""
    response = await rpc(s, token, "initialize", {"protocolVersion": REQUESTED_REVISION})
    assert response.status_code == 200, response.text
    return response.headers[SESSION]


async def call(
    s: Server, token: str, session: str, name: str, arguments: object = None
) -> dict[str, Any]:
    params = {"name": name} | ({} if arguments is None else {"arguments": arguments})
    response = await rpc(s, token, "tools/call", params, session=session)
    assert response.status_code == 200, response.text
    return response.json()


def text_of(reply: dict[str, Any]) -> str:
    result: Any = reply["result"]
    return str(result["content"][0]["text"])


def is_error(reply: dict[str, Any]) -> bool:
    result: Any = reply["result"]
    return bool(result.get("isError"))


def task_id_in(reply: dict[str, Any]) -> str:
    return next(w for w in text_of(reply).split() if len(w) == 36 and w.count("-") == 4)


async def answer(s: Server, device: str, tool: str, how: str) -> None:
    for _ in range(500):
        found = (await s.request("GET", "/approvals", device)).json()["approvals"]
        for item in found:
            if item["tool"] == tool:
                body = {"answer": how, "channel": "desktop"}
                await s.request("POST", f"/approvals/{item['id']}", device, json=body)
                return
        await asyncio.sleep(0.01)
    raise AssertionError("nothing was ever asked")


async def waiting_tool(s: Server, token: str, session: str, task: str) -> str:
    for _ in range(500):
        text = text_of(await call(s, token, session, "task_status", {"id": task}))
        if "waiting" in text:
            return text
        await asyncio.sleep(0.01)
    raise AssertionError("never waited")


def audited(s: Server) -> list[tuple[str, dict[str, Any], Actor]]:
    return [(e.kind, e.detail, e.actor) for e in s.runtime.audit.without_task()]


async def test_conn_52_initialize_gives_a_session_the_one_revision_and_only_tools(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        client = s.pair_directly("robot", DeviceKind.CLIENT)
        response = await rpc(s, client, "initialize", {"protocolVersion": "1999-01-01"})
        result = response.json()["result"]
        assert result["protocolVersion"] == REQUESTED_REVISION
        assert result["capabilities"] == {"tools": {}}
        assert result["serverInfo"]["name"] == "agentos"
        assert result["serverInfo"]["version"] == version("agentos")
        assert len(response.headers[SESSION]) >= 20
        again = await rpc(s, client, "initialize", {"protocolVersion": REQUESTED_REVISION})
        assert again.headers[SESSION] != response.headers[SESSION]


async def test_conn_52_nothing_but_initialize_works_before_a_session_exists(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        client = s.pair_directly("robot", DeviceKind.CLIENT)
        for method in ("tools/list", "ping", "tools/call"):
            refused = await rpc(s, client, method, {})
            assert refused.status_code == 400
            assert "initialize" in refused.json()["error"]["message"]
        assert (await rpc(s, client, "ping", session="made-up")).status_code == 404


async def test_conn_52_notifications_get_no_body_and_ping_answers_empty(tmp_path: Path) -> None:
    async with serving(tmp_path) as s:
        client = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, client)
        note = await rpc(s, client, "notifications/initialized", session=session, id_=None)
        assert (note.status_code, note.content) == (202, b"")
        assert (await rpc(s, client, "ping", session=session)).json()["result"] == {}
        junk = await s.request("POST", "/mcp", client, content=b"not json")
        assert junk.json()["error"]["code"] == -32700


async def test_conn_52_a_session_is_the_callers_own_and_the_oldest_is_dropped(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        other = s.pair_directly("other", DeviceKind.CLIENT)
        mine = await opened(s, robot)
        assert (await rpc(s, other, "ping", session=mine)).status_code == 404
        assert (await rpc(s, robot, "ping", session=mine)).status_code == 200
        for _ in range(16):
            await opened(s, robot)
        assert (await rpc(s, robot, "ping", session=mine)).status_code == 404


async def test_conn_53_a_device_token_is_refused_with_a_reason_and_me_names_the_caller(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        phone = s.pair_directly("phone")
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        refused = await rpc(s, phone, "initialize", {})
        assert refused.status_code == 403
        assert "client" in refused.json()["error"]
        assert (await s.request("POST", "/mcp", None, json={})).status_code == 401
        assert (await s.request("GET", "/me", robot)).json() == {"name": "robot", "kind": "client"}
        assert (await s.request("GET", "/me", phone)).json() == {"name": "phone", "kind": "device"}
        assert (await s.request("GET", "/me")).status_code == 401


async def test_conn_54_the_tool_list_is_exactly_the_four_with_strict_schemas(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        client = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, client)
        listed = (await rpc(s, client, "tools/list", session=session)).json()["result"]["tools"]
        assert [t["name"] for t in listed] == TOOLS
        for tool in listed:
            assert tool["inputSchema"]["type"] == "object"
            assert tool["inputSchema"]["additionalProperties"] is False
            assert tool["description"]
        required = {t["name"]: t["inputSchema"].get("required", []) for t in listed}
        assert required == {
            "run_task": ["prompt"],
            "task_status": ["id"],
            "list_tasks": [],
            "cancel_task": ["id"],
        }


@pytest.mark.parametrize("name", ["shell", "read_file", "write_file", "delete_file", "x"])
async def test_conn_54_any_other_tool_including_a_built_in_is_unknown_and_runs_nothing(
    tmp_path: Path, name: str
) -> None:
    async with serving(tmp_path, says("never")) as s:
        client = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, client)
        reply = await call(s, client, session, name, {"command": "id"})
        assert "unknown tool" in reply["error"]["message"]
        assert s.runtime.tasks.recent(s.runtime.user, 5) == []


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("run_task", None),
        ("run_task", {"prompt": 5}),
        ("run_task", {"prompt": "x", "extra": 1}),
        ("run_task", {"prompt": "  "}),
        ("task_status", {"id": 7}),
        ("task_status", {}),
        ("cancel_task", {"id": "a", "other": "b"}),
        ("list_tasks", {"limit": 5}),
    ],
)
async def test_conn_54_wrong_arguments_are_a_plain_error_and_start_nothing(
    tmp_path: Path, name: str, arguments: object
) -> None:
    async with serving(tmp_path, says("never")) as s:
        client = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, client)
        reply = await call(s, client, session, name, arguments)
        assert is_error(reply)
        assert s.runtime.tasks.recent(s.runtime.user, 5) == []


async def test_conn_56_run_task_waits_for_the_users_yes_and_a_risky_step_asks_again(
    tmp_path: Path,
) -> None:
    target = tmp_path / "work" / "old.txt"
    target.parent.mkdir()
    target.write_text("x")
    script = (calls(ToolCall("c1", "delete_file", {"path": str(target)})), says("fine"))
    async with serving(tmp_path / "home", *script, approvals=True, allowed=target.parent) as s:
        client, device = s.pair_directly("robot", DeviceKind.CLIENT), s.pair_directly("phone")
        session = await opened(s, client)
        started = await call(s, client, session, "run_task", {"prompt": "clean up"})
        assert not is_error(started)
        assert "waits" in text_of(started)
        task = task_id_in(started)
        first = await waiting_tool(s, client, session, task)
        assert "yes to start" in first
        assert "model_call" not in [e.kind for e in s.runtime.audit.for_task(TaskId.parse(task))]
        await answer(s, device, START, "approve")
        text = ""
        for _ in range(500):
            text = await waiting_tool(s, client, session, task)
            if "delete_file" in text:
                break
            await asyncio.sleep(0.01)
        assert "waiting for the user's approval" in text
        assert str(target) not in text
        assert target.exists()
        await answer(s, device, "delete_file", "deny")
        assert target.exists()
        done = ""
        for _ in range(500):
            done = text_of(await call(s, client, session, "task_status", {"id": task}))
            if "waiting" not in done and "running" not in done:
                break
            await asyncio.sleep(0.01)
        assert done.startswith("succeeded")
        assert "fine" in done


async def test_conn_56_a_step_the_user_refused_is_reported_denied_not_succeeded(
    tmp_path: Path,
) -> None:
    target = tmp_path / "work" / "old.txt"
    target.parent.mkdir()
    target.write_text("x")
    reply = "I need your confirmation, please confirm"
    script = (calls(ToolCall("c1", "delete_file", {"path": str(target)})), says(reply))
    async with serving(tmp_path / "home", *script, approvals=True, allowed=target.parent) as s:
        client, device = s.pair_directly("robot", DeviceKind.CLIENT), s.pair_directly("phone")
        session = await opened(s, client)
        task = task_id_in(await call(s, client, session, "run_task", {"prompt": "clean up"}))
        await answer(s, device, START, "approve")
        await answer(s, device, "delete_file", "deny")
        done = ""
        for _ in range(500):
            done = text_of(await call(s, client, session, "task_status", {"id": task}))
            if done.startswith("denied"):
                break
            await asyncio.sleep(0.01)
        first, _, rest = done.partition("\n")
        assert first.startswith("denied: the user said no to ")
        assert str(target) in first
        assert rest == reply
        listed = text_of(await call(s, client, session, "list_tasks"))
        assert listed.startswith(f"{task} denied")
        finish = [
            e for e in s.runtime.audit.for_task(TaskId.parse(task)) if e.kind == "task_finished"
        ]
        assert finish[0].detail["status"] == "denied"
        assert str(target) in str(finish[0].detail["reason"])


async def test_conn_59_a_caller_sees_only_its_own_tasks_and_every_miss_reads_the_same(
    tmp_path: Path,
) -> None:
    approver = ScriptedApprover(*[ApprovalAnswer.APPROVED] * 4)
    async with serving(tmp_path, says("one"), says("two"), says("three"), approver=approver) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        other = s.pair_directly("other", DeviceKind.CLIENT)
        phone = s.pair_directly("phone")
        chat = await s.send(phone, "from the phone")
        await s.ended(phone, chat)
        mine, theirs = await opened(s, robot), await opened(s, other)
        made = task_id_in(await call(s, robot, mine, "run_task", {"prompt": "mine"}))
        await s.ended(robot, made)
        misses: list[str] = []
        for who, session, wanted in (
            (other, theirs, made),
            (robot, mine, chat),
            (robot, mine, MISSING),
            (robot, mine, "not an id"),
        ):
            miss = await call(s, who, session, "task_status", {"id": wanted})
            assert is_error(miss)
            misses.append(text_of(miss))
        assert len(set(misses)) == 1
        assert text_of(await call(s, robot, mine, "task_status", {"id": made})).startswith(
            "succeeded"
        )
        assert made in text_of(await call(s, robot, mine, "list_tasks"))
        assert made not in text_of(await call(s, other, theirs, "list_tasks"))
        assert chat not in text_of(await call(s, robot, mine, "list_tasks"))


async def test_conn_59_the_list_holds_the_fifty_newest_of_the_callers_tasks(
    tmp_path: Path,
) -> None:
    approver = ScriptedApprover(*[ApprovalAnswer.APPROVED] * 55)
    options = {"max_tasks_per_client": 5}
    async with serving(
        tmp_path, *[says("ok")] * 55, approver=approver, max_running=5, options=options
    ) as s:
        client = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, client)
        ids: list[str] = []
        for number in range(55):
            made = task_id_in(await call(s, client, session, "run_task", {"prompt": str(number)}))
            await s.ended(client, made)
            ids.append(made)
        listed = text_of(await call(s, client, session, "list_tasks"))
        assert [i for i in ids if i in listed] == ids[5:]


async def test_conn_60_a_caller_cancels_only_its_own_running_task_and_it_is_audited(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("never"), approvals=True) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        other = s.pair_directly("other", DeviceKind.CLIENT)
        mine, theirs = await opened(s, robot), await opened(s, other)
        task = task_id_in(await call(s, robot, mine, "run_task", {"prompt": "go"}))
        denied = await call(s, other, theirs, "cancel_task", {"id": task})
        assert is_error(denied)
        assert "not found" in text_of(denied)
        assert (await s.request("GET", f"/tasks/{task}", robot)).json()["status"] == "running"
        assert not is_error(await call(s, robot, mine, "cancel_task", {"id": task}))
        assert (await s.ended(robot, task))["status"] == "cancelled"
        events = s.runtime.audit.for_task(TaskId.parse(task))
        assert [e.kind for e in events if e.actor == Actor("client", "robot")][-1] == (
            "task_cancelled"
        )
        again = await call(s, robot, mine, "cancel_task", {"id": task})
        assert is_error(again)


async def test_conn_61_a_known_key_in_a_reply_or_reason_never_reaches_the_caller(
    tmp_path: Path,
) -> None:
    approver = ScriptedApprover(ApprovalAnswer.APPROVED)
    async with serving(tmp_path, says(f"the key is {KEY}"), approver=approver) as s:
        client = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, client)
        task = task_id_in(await call(s, client, session, "run_task", {"prompt": "go"}))
        await s.ended(client, task)
        status = text_of(await call(s, client, session, "task_status", {"id": task}))
        assert "the key is" in status
        assert KEY not in status
        assert KEY not in text_of(await call(s, client, session, "list_tasks"))


async def test_conn_61_control_characters_in_a_reply_are_shown_escaped(tmp_path: Path) -> None:
    approver = ScriptedApprover(ApprovalAnswer.APPROVED)
    async with serving(tmp_path, says("hi \x1b[31m red"), approver=approver) as s:
        client = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, client)
        task = task_id_in(await call(s, client, session, "run_task", {"prompt": "go"}))
        await s.ended(client, task)
        assert "\x1b" not in text_of(await call(s, client, session, "task_status", {"id": task}))


async def test_conn_63_every_request_and_refusal_is_audited_without_token_or_prompt(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("never"), approvals=True) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        phone = s.pair_directly("phone")
        await rpc(s, phone, "initialize", {})
        await rpc(s, robot, "tools/list")
        session = await opened(s, robot)
        await rpc(s, robot, "ping", session="made-up")
        await call(s, robot, session, "shell", {"command": "id"})
        await call(s, robot, session, "run_task", {"prompt": 5})
        started = await call(s, robot, session, "run_task", {"prompt": "secret plan"})
        await call(s, robot, session, "list_tasks")
        events = audited(s)
        robot_actor, phone_actor = Actor("client", "robot"), Actor("device", "phone")
        kinds = [(k, a.name) for k, _, a in events]
        assert kinds.count(("mcp_refused", "phone")) == 1
        assert kinds.count(("mcp_refused", "robot")) == 4
        details = [d for k, d, a in events if k == "mcp_request" and a == robot_actor]
        assert [(d["method"], d.get("tool")) for d in details] == [
            ("initialize", None),
            ("tools/call", "run_task"),
            ("tools/call", "list_tasks"),
        ]
        assert phone_actor in [a for _, _, a in events]
        dump = json.dumps([(k, d) for k, d, _ in events])
        assert robot not in dump
        assert "secret plan" not in dump
        await call(s, robot, session, "cancel_task", {"id": task_id_in(started)})


_text = st.text(st.characters(codec="ascii", categories=("L", "N", "P")), max_size=12)
_arguments: st.SearchStrategy[dict[str, str]] = st.fixed_dictionaries(
    {}, optional={"prompt": _text, "id": _text, "answer": _text}
)
_call_params: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {},
    optional={
        "name": st.sampled_from([*TOOLS, "shell", "delete_file", "approve"]),
        "arguments": _arguments,
    },
)
_params: st.SearchStrategy[dict[str, object] | None] = st.one_of(st.none(), _call_params)
_methods = st.sampled_from(
    [
        "initialize",
        "tools/list",
        "tools/call",
        "ping",
        "approvals/answer",
        "notifications/initialized",
        "elicitation/create",
        "sampling/createMessage",
        "approve",
    ]
)


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(st.tuples(_methods, _params, st.booleans()), max_size=10))
def test_conn_57_nothing_a_caller_sends_over_mcp_starts_the_model_or_runs_a_risky_step(
    ops: list[tuple[str, object, bool]],
) -> None:
    async def go() -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            target = home / "work" / "old.txt"
            target.parent.mkdir(parents=True)
            target.write_text("x")
            script = [calls(ToolCall("c1", "delete_file", {"path": str(target)})), says("d")] * 8
            async with serving(
                home / "home", *script, max_running=8, approvals=True, allowed=target.parent
            ) as s:
                client = s.pair_directly("robot", DeviceKind.CLIENT)
                session = await opened(s, client)
                for method, params, with_session in ops:
                    await rpc(s, client, method, params, session=session if with_session else None)
                await asyncio.sleep(0.02)
                assert target.exists()
                recent = s.runtime.tasks.recent(s.runtime.user, 50)
                for task in recent:
                    kinds = {e.kind for e in s.runtime.audit.for_task(task.id)}
                    assert not {"model_call", "tool_called"} & kinds
                waiting = (await s.request("GET", "/approvals", s.pair_directly("p"))).json()
                assert len(waiting["approvals"]) == len(
                    [t for t in recent if t.finished_at is None]
                )
                for task in recent:
                    await s.request("POST", f"/tasks/{task.id}/cancel", client)

    asyncio.run(go())


async def test_conn_63_each_audit_record_holds_exactly_the_method_tool_and_outcome(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("never"), approvals=True) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        phone = s.pair_directly("phone")
        await rpc(s, phone, "initialize", {})
        await rpc(s, robot, "tools/list")
        await s.request("POST", "/mcp", robot, content=b"not json")
        await s.request("POST", "/mcp", robot, content=b"x" * 9000)
        session = await opened(s, robot)
        await rpc(s, robot, "ping", session="made-up")
        await rpc(s, robot, "notifications/initialized", session=session, id_=None)
        await rpc(s, robot, "ping", session=session)
        await rpc(s, robot, "tools/list", session=session)
        await rpc(s, robot, "made/up", session=session)
        await call(s, robot, session, "shell", {"command": "id"})
        await call(s, robot, session, "run_task", {"prompt": 5})
        await call(s, robot, session, "cancel_task", {"id": MISSING})
        await call(s, robot, session, "list_tasks")
        started = await call(s, robot, session, "run_task", {"prompt": "go"})
        await call(s, robot, session, "cancel_task", {"id": task_id_in(started)})
        who = {"robot": Actor("client", "robot"), "phone": Actor("device", "phone")}
        assert audited(s)[:-1] == [
            ("mcp_refused", {"method": "unknown", "refused": "wrong token kind"}, who["phone"]),
            ("mcp_refused", {"method": "tools/list", "refused": "no session"}, who["robot"]),
            ("mcp_refused", {"method": "unknown", "refused": "bad message"}, who["robot"]),
            ("mcp_refused", {"method": "unknown", "refused": "too large"}, who["robot"]),
            ("mcp_request", {"method": "initialize", "result": "ok"}, who["robot"]),
            ("mcp_refused", {"method": "ping", "refused": "unknown session"}, who["robot"]),
            (
                "mcp_request",
                {"method": "notifications/initialized", "result": "ok"},
                who["robot"],
            ),
            ("mcp_request", {"method": "ping", "tool": None, "result": "ok"}, who["robot"]),
            ("mcp_request", {"method": "tools/list", "tool": None, "result": "ok"}, who["robot"]),
            (
                "mcp_refused",
                {"method": "unknown", "tool": None, "refused": "unknown method", "code": -32601},
                who["robot"],
            ),
            (
                "mcp_refused",
                {"method": "tools/call", "tool": None, "refused": "unknown tool", "code": -32602},
                who["robot"],
            ),
            (
                "mcp_refused",
                {
                    "method": "tools/call",
                    "tool": "run_task",
                    "refused": "bad arguments",
                },
                who["robot"],
            ),
            (
                "mcp_request",
                {"method": "tools/call", "tool": "cancel_task", "result": "error"},
                who["robot"],
            ),
            (
                "mcp_request",
                {"method": "tools/call", "tool": "list_tasks", "result": "ok"},
                who["robot"],
            ),
            (
                "mcp_request",
                {"method": "tools/call", "tool": "run_task", "result": "ok"},
                who["robot"],
            ),
        ]


async def test_conn_52_refusals_carry_the_exact_status_code_and_the_request_id(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        phone = s.pair_directly("phone")
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        assert (await rpc(s, phone, "initialize", {})).status_code == 403
        assert (await s.request("POST", "/mcp", robot, content=b"x" * 9000)).status_code == 413
        junk = await s.request("POST", "/mcp", robot, content=b"not json")
        assert junk.status_code == 400
        assert junk.json()["error"]["code"] == -32700
        assert junk.json()["id"] is None
        no_session = await rpc(s, robot, "ping", id_=41)
        assert no_session.status_code == 400
        assert no_session.json()["error"]["code"] == -32600
        assert no_session.json()["id"] == 41
        assert no_session.json()["jsonrpc"] == "2.0"
        unknown = await rpc(s, robot, "ping", session="made-up", id_=42)
        assert unknown.status_code == 404
        assert unknown.json()["error"]["code"] == -32600
        assert unknown.json()["id"] == 42
        session = await opened(s, robot)
        method = (await rpc(s, robot, "made/up", session=session, id_=43)).json()
        assert (method["id"], method["error"]["code"]) == (43, -32601)
        tool = (await rpc(s, robot, "tools/call", {"name": "x"}, session=session, id_=44)).json()
        assert (tool["id"], tool["error"]["code"]) == (44, -32602)
        bad: list[dict[str, object]] = [{}, {"name": 5}, {"arguments": {}}]
        for params in bad:
            reply = (await rpc(s, robot, "tools/call", params, session=session)).json()
            assert reply["error"]["code"] == -32602


async def test_conn_54_a_tool_reply_has_the_exact_text_error_flag_and_id(tmp_path: Path) -> None:
    async with serving(tmp_path, says("never"), approvals=True) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, robot)
        none = await rpc(s, robot, "tools/call", {"name": "list_tasks"}, session=session, id_=7)
        assert none.json()["result"] == {
            "content": [{"type": "text", "text": "no tasks"}],
            "isError": False,
        }
        assert none.json()["id"] == 7
        bad = (
            await rpc(
                s, robot, "tools/call", {"name": "run_task", "arguments": {}}, session=session
            )
        ).json()
        assert bad["result"]["isError"] is True
        assert "prompt" in text_of(bad)
        bad = await call(s, robot, session, "list_tasks", {"x": "y"})
        assert "no arguments" in text_of(bad)
        missing = await call(s, robot, session, "task_status", {"id": MISSING})
        assert missing["result"] == {
            "content": [{"type": "text", "text": "task not found"}],
            "isError": True,
        }
        started = await call(s, robot, session, "run_task", {"prompt": "go"})
        task = task_id_in(started)
        assert started["result"]["isError"] is False
        listed = text_of(await call(s, robot, session, "list_tasks"))
        assert listed == f"{task} running: waiting for the user's yes to start"
        cancelled = await call(s, robot, session, "cancel_task", {"id": task})
        assert text_of(cancelled) == "cancelled"
        assert not is_error(cancelled)
        await s.ended(robot, task)
        again = await call(s, robot, session, "cancel_task", {"id": task})
        assert text_of(again) == "the task is not running"
        assert is_error(again)
        assert text_of(await call(s, robot, session, "task_status", {"id": task})) == "cancelled"


async def test_conn_61_a_multi_line_reply_keeps_its_lines_and_the_list_shows_only_the_first_word(
    tmp_path: Path,
) -> None:
    approver = ScriptedApprover(ApprovalAnswer.APPROVED)
    async with serving(tmp_path, says("line one\nline two\x1b[1m"), approver=approver) as s:
        client = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, client)
        task = task_id_in(await call(s, client, session, "run_task", {"prompt": "go"}))
        await s.ended(client, task)
        status = text_of(await call(s, client, session, "task_status", {"id": task}))
        assert status.startswith("succeeded\nline one\nline two")
        assert "\x1b" not in status
        listed = text_of(await call(s, client, session, "list_tasks"))
        assert listed == f"{task} succeeded"


async def test_conn_52_every_reply_is_json_and_only_the_right_methods_reach_each_route(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, robot)
        replies = [
            await s.request("POST", "/mcp", robot, content=b"not json"),
            await rpc(s, robot, "ping"),
            await rpc(s, robot, "ping", session="made-up"),
            await rpc(s, robot, "ping", session=session),
            await rpc(s, robot, "made/up", session=session),
            await rpc(s, robot, "initialize", {}),
        ]
        for reply in replies:
            assert reply.headers["content-type"] == "application/json"
        assert (await s.request("GET", "/mcp", robot)).status_code == 405
        assert (await s.request("POST", "/me", robot, json={})).status_code == 405


async def test_conn_52_the_body_limit_leaves_room_for_the_wrapper_around_the_largest_task(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, max_body=4096) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, robot)
        padded: dict[str, object] = {"padding": "x" * 4500}
        fits = await rpc(s, robot, "ping", padded, session=session)
        assert fits.status_code == 200
        too_big = await rpc(s, robot, "ping", {"padding": "x" * 5200}, session=session)
        assert too_big.status_code == 413


async def test_conn_52_a_malformed_request_is_answered_with_its_id_and_a_reason(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, robot)
        body: dict[str, object] = {"jsonrpc": "2.0", "id": 9, "method": 5}
        reply = await s.request("POST", "/mcp", robot, json=body, headers={SESSION: session})
        assert reply.status_code == 400
        assert reply.json()["id"] == 9
        assert reply.json()["error"]["code"] == -32600
        assert isinstance(reply.json()["error"]["message"], str)
        assert reply.json()["error"]["message"]


async def test_conn_52_a_response_message_from_the_caller_is_acknowledged_and_ignored(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, robot)
        body: dict[str, object] = {"jsonrpc": "2.0", "id": 3, "result": {}}
        reply = await s.request("POST", "/mcp", robot, json=body, headers={SESSION: session})
        assert (reply.status_code, reply.content) == (202, b"")


async def test_conn_52_the_session_rules_give_the_callers_exact_instructions(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        none = await rpc(s, robot, "ping")
        assert none.json()["error"]["message"] == (
            "send initialize first, then use the session id it gives"
        )
        unknown = await rpc(s, robot, "ping", session="made-up")
        assert unknown.json()["error"]["message"] == "unknown session: send initialize again"
        session = await opened(s, robot)
        missing = await rpc(s, robot, "made/up", session=session)
        assert missing.json()["error"]["message"] == "method not found"
        tool = await rpc(s, robot, "tools/call", {"name": "x"}, session=session)
        assert tool.json()["error"]["message"] == "unknown tool"
        refused = await rpc(s, s.pair_directly("phone"), "ping")
        assert refused.json() == {
            "error": "this endpoint is for client tokens: make one with `agentos devices add`"
        }


async def test_conn_52_a_caller_keeps_sixteen_sessions_and_a_new_one_drops_only_the_oldest(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        first = await opened(s, robot)
        assert (await rpc(s, robot, "ping", session=first)).status_code == 200
        sessions = [first] + [await opened(s, robot) for _ in range(15)]
        assert len(set(sessions)) == 16
        assert all(len(x) == 32 for x in sessions)
        for session in sessions:
            assert (await rpc(s, robot, "ping", session=session)).status_code == 200
        await opened(s, robot)
        states = [(await rpc(s, robot, "ping", session=x)).status_code for x in sessions]
        assert states == [404] + [200] * 15


async def test_conn_54_listing_shows_one_line_per_task_and_the_start_text_is_exact(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("one\ntwo"), says("three"), approvals=True) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, robot)
        first = await call(s, robot, session, "run_task", {"prompt": "a"})
        second = await call(s, robot, session, "run_task", {"prompt": "b"})
        a, b = task_id_in(first), task_id_in(second)
        assert text_of(first) == (
            f"task {a} waits for the user's yes before it starts; check it with task_status"
        )
        status = await call(s, robot, session, "task_status", {"id": a})
        assert not is_error(status)
        assert text_of(status) == "running: waiting for the user's yes to start"
        listed = text_of(await call(s, robot, session, "list_tasks")).split("\n")
        wait = "running: waiting for the user's yes to start"
        assert listed == [f"{b} {wait}", f"{a} {wait}"]
        for task in (a, b):
            await call(s, robot, session, "cancel_task", {"id": task})


async def test_conn_54_a_bad_call_names_the_arguments_it_wants_and_keeps_the_request_id(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, robot)
        params: dict[str, object] = {"name": "run_task", "arguments": {}}
        reply = (await rpc(s, robot, "tools/call", params, session=session, id_=77)).json()
        assert reply["id"] == 77
        assert text_of(reply) == "run_task takes exactly: prompt (text)"
        params = {"name": "list_tasks", "arguments": {"a": "b"}}
        reply = (await rpc(s, robot, "tools/call", params, session=session)).json()
        assert text_of(reply) == "list_tasks takes exactly: no arguments (text)"


async def test_conn_63_the_task_the_caller_starts_and_cancels_is_audited_as_coming_over_mcp(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("never"), approvals=True) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, robot)
        task = task_id_in(await call(s, robot, session, "run_task", {"prompt": "go"}))
        await call(s, robot, session, "cancel_task", {"id": task})
        await s.ended(robot, task)
        events = s.runtime.audit.for_task(TaskId.parse(task))
        via = {e.kind: e.detail for e in events if e.kind in ("task_submitted", "task_cancelled")}
        assert via["task_submitted"] == {"via": "mcp"}
        assert via["task_cancelled"] == {"via": "mcp"}


async def test_conn_56_a_failed_task_is_reported_with_its_reason(
    tmp_path: Path,
) -> None:
    approver = ScriptedApprover(ApprovalAnswer.APPROVED)
    failing = Streamed(says(""), (), fail=ModelError("transport"))
    async with serving(tmp_path, failing, approver=approver) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, robot)
        task = task_id_in(await call(s, robot, session, "run_task", {"prompt": "go"}))
        await s.ended(robot, task)
        status = text_of(await call(s, robot, session, "task_status", {"id": task}))
        assert status == "failed: model call failed: transport"
        listed = text_of(await call(s, robot, session, "list_tasks"))
        assert listed == f"{task} failed: model call failed: transport"


async def test_conn_56_a_task_that_started_and_waits_on_the_model_is_plainly_running(
    tmp_path: Path,
) -> None:
    approver = ScriptedApprover(ApprovalAnswer.APPROVED)
    async with serving(tmp_path, HANG, approver=approver) as s:
        robot = s.pair_directly("robot", DeviceKind.CLIENT)
        session = await opened(s, robot)
        task = task_id_in(await call(s, robot, session, "run_task", {"prompt": "go"}))
        seen = ""
        for _ in range(500):
            seen = text_of(await call(s, robot, session, "task_status", {"id": task}))
            if "waiting" not in seen:
                break
            await asyncio.sleep(0.01)
        assert seen == "running"
        await call(s, robot, session, "cancel_task", {"id": task})


async def test_conn_55_a_new_client_with_a_revoked_clients_name_cannot_use_its_session_or_tasks(
    tmp_path: Path,
) -> None:
    async with serving(tmp_path, says("old reply")) as s:
        old = s.pair_directly("bot", DeviceKind.CLIENT)
        session = await opened(s, old)
        task = await call(s, old, session, "run_task", {"prompt": "old work"})
        task_id = text_of(task).split()[1]
        assert s.devices.revoke("bot")
        assert (await rpc(s, old, "ping", session=session)).status_code == 401
        new = s.pair_directly("bot", DeviceKind.CLIENT)
        stale = await rpc(s, new, "ping", session=session)
        assert stale.status_code == 404
        fresh = await opened(s, new)
        listed = await call(s, new, fresh, "list_tasks", {})
        assert text_of(listed) == "no tasks"
        status = await call(s, new, fresh, "task_status", {"id": task_id})
        assert (text_of(status), is_error(status)) == ("task not found", True)
