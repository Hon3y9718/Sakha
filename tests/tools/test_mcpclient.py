"""Acceptance tests for the MCP client over the sandbox runner (PLAN: CONN, ELI, HANDS 13)."""

import asyncio
import functools
import json
import os
import sys
import time
from collections.abc import Callable, Coroutine
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.tools.mcpclient import McpClient, McpClientError, StdioTransport, Transport
from agentos.tools.runner import RunnerClient, SessionRequest
from tests.tools.test_runner import CONFIG, ENV, FAKE, refuse

STAND_IN = Path(__file__).resolve().parents[1] / "fixtures" / "mcp" / "stand_in"


def sync[**P](test: Callable[P, Coroutine[object, object, None]]) -> Callable[P, None]:
    """Runs an async test to the end; the suite has no async plugin."""

    @functools.wraps(test)
    def run(*args: P.args, **kwargs: P.kwargs) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


class Seen:
    """What the client reports to its caller."""

    def __init__(self) -> None:
        self.refused: list[str] = []
        self.changed = 0

    async def on_refused(self, method: str) -> None:
        self.refused.append(method)

    async def on_changed(self) -> None:
        self.changed += 1


async def started(
    scenario: str,
    tmp_path: Path,
    *,
    timeout: float = 10.0,
    grace_secs: float = 2.0,
    seen: Seen | None = None,
    elicit: Callable[[JsonValue], Coroutine[object, object, JsonObject]] | None = None,
) -> McpClient:
    """A client talking to the stand-in server through the stand-in runner."""
    seen = seen or Seen()
    command = [sys.executable, FAKE, "session_exec", str(tmp_path / "pids")]
    argv = (
        sys.executable,
        str(STAND_IN / "stand_in_server.py"),
        str(STAND_IN / f"{scenario}.json"),
        str(tmp_path / "log"),
    )
    request = SessionRequest("s1", argv, "/nonexistent/cwd", {"PATH": "/usr/bin"}, CONFIG)
    session = await RunnerClient(command, ENV, grace_secs=grace_secs).open_session(
        request, on_domain=refuse
    )
    return await McpClient.connect(
        StdioTransport(session),
        timeout=timeout,
        elicit=elicit,
        on_refused=seen.on_refused,
        on_tools_changed=seen.on_changed,
    )


def received(tmp_path: Path) -> list[str]:
    return (tmp_path / "log").read_text().splitlines()


def method_calls(tmp_path: Path) -> list[str]:
    return [
        line
        for line in received(tmp_path)
        if line == "initialize" or ("/" in line and ":" not in line)
    ]


def server_pid(tmp_path: Path) -> int:
    lines = (tmp_path / "pids").read_text().splitlines()
    return int(next(line for line in lines if line.startswith("command")).split()[1])


def gone(pid: int) -> bool:
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


@sync
async def test_conn_10_start_lists_tools_and_calls_one(tmp_path: Path) -> None:
    async with await started("happy", tmp_path) as client:
        assert (client.server_name, client.server_version) == ("stand-in-driver", "1.2.3")
        tools = await client.list_tools()
        assert [(t.name, t.description) for t in tools] == [
            ("click", "Click a point"),
            ("screenshot", ""),
        ]
        assert tools[0].input_schema == {
            "type": "object",
            "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}},
        }
        assert tools[0].annotations == {"readOnlyHint": False}
        assert tools[1].annotations == {}
        result = await client.call_tool("click", {"x": 1, "y": 2})
        assert result == {"content": [{"type": "text", "text": "clicked"}], "isError": False}
    assert method_calls(tmp_path) == [
        "initialize",
        "notifications/initialized",
        "tools/list",
        "tools/call",
    ]
    assert 'call:{"arguments": {"x": 1, "y": 2}, "name": "click"}' in received(tmp_path)
    assert "list:{}" in received(tmp_path)  # no cursor on the first page


@sync
async def test_conn_10_every_page_of_the_tool_list_is_read(tmp_path: Path) -> None:
    async with await started("pages", tmp_path) as client:
        assert [t.name for t in await client.list_tools()] == ["one", "two"]


@sync
async def test_conn_10_a_tool_list_that_never_ends_is_an_error(tmp_path: Path) -> None:
    client = await started("endless_pages", tmp_path, grace_secs=0.2)
    with pytest.raises(McpClientError, match="too many pages"):
        await client.list_tools()


@sync
async def test_conn_10_a_tool_list_that_is_not_understood_is_an_error(tmp_path: Path) -> None:
    client = await started("bad_tools", tmp_path, grace_secs=0.2)
    with pytest.raises(McpClientError, match="tool list"):
        await client.list_tools()


@pytest.mark.parametrize("scenario", ["happy", "rev_new"])
@sync
async def test_conn_6_asks_for_the_newest_revision_and_accepts_the_two_it_knows(
    scenario: str, tmp_path: Path
) -> None:
    async with await started(scenario, tmp_path) as client:
        assert client.revision == ("2025-06-18" if scenario == "happy" else "2025-11-25")
    asked = [line for line in received(tmp_path) if line.startswith("init:")]
    assert json.loads(asked[0].removeprefix("init:"))["protocolVersion"] == "2025-11-25"


@sync
async def test_conn_6_a_server_that_says_nothing_about_itself_is_still_accepted(
    tmp_path: Path,
) -> None:
    async with await started("no_info", tmp_path) as client:
        assert (client.revision, client.server_name, client.server_version) == (
            "2025-06-18",
            "",
            "",
        )


@sync
async def test_conn_6_a_server_that_names_no_revision_is_refused(tmp_path: Path) -> None:
    with pytest.raises(McpClientError, match="revision none"):
        await started("no_revision", tmp_path, grace_secs=0.2)


@sync
async def test_conn_6_any_other_revision_stops_the_server_with_a_plain_reason(
    tmp_path: Path,
) -> None:
    with pytest.raises(McpClientError, match="revision 2024-11-05") as caught:
        await started("rev_unknown", tmp_path, grace_secs=0.2)
    assert "\x1b" not in str(caught.value)
    assert gone(server_pid(tmp_path))


@sync
async def test_eli_1_a_server_that_may_not_ask_is_told_of_no_client_capabilities(
    tmp_path: Path,
) -> None:
    async with await started("happy", tmp_path):
        pass
    asked = [line for line in received(tmp_path) if line.startswith("init:")]
    assert json.loads(asked[0].removeprefix("init:"))["capabilities"] == {}


@sync
async def test_hands_13_a_tool_error_result_comes_back_as_the_server_sent_it(
    tmp_path: Path,
) -> None:
    async with await started("tool_error", tmp_path) as client:
        result = await client.call_tool("click", {})
    assert result["isError"] is True


@sync
async def test_hands_13_a_protocol_error_raises_a_readable_escaped_message(tmp_path: Path) -> None:
    async with await started("rpc_error", tmp_path) as client:
        with pytest.raises(McpClientError, match="bad arguments") as caught:
            await client.call_tool("click", {})
        assert "\x1b" not in str(caught.value)
        assert "\u202e" not in str(caught.value)
        assert await client.list_tools()  # one failed call does not end the connection


@sync
async def test_hands_13_a_slow_server_times_out_is_told_to_cancel_and_is_stopped(
    tmp_path: Path,
) -> None:
    client = await started("hang", tmp_path, timeout=0.5, grace_secs=0.2)
    with pytest.raises(McpClientError, match="in time"):
        await client.call_tool("click", {})
    assert "notifications/cancelled" in received(tmp_path)
    assert gone(server_pid(tmp_path))
    with pytest.raises(McpClientError, match="closed"):
        await client.call_tool("click", {})


@pytest.mark.parametrize("scenario", ["oversize", "malformed", "wrong_id", "crash"])
@sync
async def test_hands_13_a_broken_reply_fails_the_call_and_closes_the_client(
    scenario: str, tmp_path: Path
) -> None:
    client = await started(scenario, tmp_path, grace_secs=0.2)
    with pytest.raises(McpClientError):
        await client.call_tool("click", {})
    seen = received(tmp_path)
    for later in (client.list_tools(), client.call_tool("click", {})):
        with pytest.raises(McpClientError, match="closed"):
            await later
    assert received(tmp_path) == seen  # nothing was sent to the dead server
    assert seen.count("tools/call") == 1  # and the call was not tried again
    assert gone(server_pid(tmp_path))


@sync
async def test_conn_12_requests_from_the_server_are_refused_reported_and_start_nothing(
    tmp_path: Path,
) -> None:
    seen = Seen()
    async with await started("requests", tmp_path, seen=seen) as client:
        result = await client.call_tool("click", {})
    assert result["content"] == [{"type": "text", "text": "done"}]
    assert seen.refused == [
        "sampling/createMessage",
        "roots/list",
        "something/else",
        "elicitation/create",
    ]
    assert seen.changed == 1
    answers = {
        json.loads(line.removeprefix("answer:"))["id"]: json.loads(line.removeprefix("answer:"))
        for line in received(tmp_path)
        if line.startswith("answer:")
    }
    assert answers[77]["error"]["code"] == -32601
    assert answers[80]["error"]["code"] == -32601
    assert answers[81]["result"] == {}  # a ping is answered, not refused
    assert set(answers) == {77, 78, 79, 80, 81}


@sync
async def test_eli_1_a_question_from_an_allowed_server_goes_to_the_caller_and_the_answer_back(
    tmp_path: Path,
) -> None:
    seen = Seen()
    asked: list[JsonValue] = []

    async def elicit(params: JsonValue) -> JsonObject:
        asked.append(params)
        return {"action": "decline"}

    async with await started("requests", tmp_path, seen=seen, elicit=elicit) as client:
        await client.call_tool("click", {})
    assert [p["message"] for p in asked if isinstance(p, dict)] == ["Pick one"]
    assert "elicitation/create" not in seen.refused
    answers = [
        json.loads(line.removeprefix("answer:"))
        for line in received(tmp_path)
        if line.startswith("answer:")
    ]
    assert {"jsonrpc": "2.0", "id": 80, "result": {"action": "decline"}} in answers
    init = next(line for line in received(tmp_path) if line.startswith("init:"))
    capabilities = json.loads(init.removeprefix("init:"))["capabilities"]
    assert capabilities == {"elicitation": {"form": {}, "url": {}}}


@sync
async def test_eli_1_the_call_time_limit_does_not_run_while_the_user_is_asked(
    tmp_path: Path,
) -> None:
    async def elicit(params: JsonValue) -> JsonObject:
        await asyncio.sleep(1.2)
        return {"action": "accept"}

    async with await started("requests", tmp_path, timeout=0.8, elicit=elicit) as client:
        result = await client.call_tool("click", {})
    assert result["content"] == [{"type": "text", "text": "done"}]


@sync
async def test_hands_13_closing_stops_a_server_that_ignores_its_input_closing(
    tmp_path: Path,
) -> None:
    client = await started("ignores_close", tmp_path, grace_secs=0.2)
    began = time.monotonic()
    await client.close()
    await client.close()  # safe twice
    assert time.monotonic() - began < 5
    assert gone(server_pid(tmp_path))


@sync
async def test_conn_10_a_message_that_is_too_big_to_send_is_an_error_and_not_sent(
    tmp_path: Path,
) -> None:
    async with await started("happy", tmp_path) as client:
        with pytest.raises(McpClientError, match="too big"):
            await client.call_tool("click", {"x": "a" * (1024 * 1024)})
        assert await client.list_tools()  # the connection is still good
    assert method_calls(tmp_path).count("tools/call") == 0


class Scripted:
    """A transport that answers initialize and then replays one tools/list reply."""

    def __init__(self, tools: JsonValue) -> None:
        self._tools = tools
        self._out: asyncio.Queue[bytes] = asyncio.Queue()

    async def send(self, data: bytes) -> None:
        message = json.loads(data)
        if "id" in message:
            result: JsonValue = {"protocolVersion": "2025-06-18"}
            if message["method"] == "tools/list":
                result = {"tools": self._tools}
            await self._out.put(
                json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}).encode()
            )

    async def receive(self) -> bytes:
        return await self._out.get()

    def use_revision(self, revision: str) -> None:
        pass

    async def close(self) -> None:
        pass


json_values: st.SearchStrategy[JsonValue] = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=8),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=8), inner, max_size=3)
    ),
    max_leaves=10,
)
tool_items = st.dictionaries(
    st.sampled_from(["name", "description", "inputSchema", "annotations"]), json_values, max_size=4
)


@given(st.lists(tool_items | json_values, max_size=4))
def test_conn_10_any_tool_list_gives_tools_or_the_clients_error(items: list[JsonValue]) -> None:
    async def attempt() -> None:
        transport: Transport = Scripted(items)

        async def nothing(_: str = "") -> None: ...

        client = await McpClient.connect(
            transport, timeout=2.0, on_refused=nothing, on_tools_changed=nothing
        )
        try:
            tools = await client.list_tools()
        except McpClientError:
            return
        assert len(tools) == len(items)
        assert all(isinstance(t.name, str) and isinstance(t.annotations, dict) for t in tools)

    asyncio.run(attempt())
