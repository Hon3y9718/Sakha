"""Acceptance tests for AgentOS as an MCP server (docs/PLAN.md, CONN 52 to 63)."""

import asyncio
import json
import tempfile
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
from agentos.core.models import ToolCall
from tests.server.harness import KEY, Server, serving
from tests.support.approval import ScriptedApprover
from tests.support.model import calls, says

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
        assert result["serverInfo"]["version"]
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
