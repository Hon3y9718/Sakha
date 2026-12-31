"""A task that used a Google tool is marked, so its outcome expires (docs/PLAN.md, GMCP 7)."""

import asyncio
import json
import sqlite3
import time
from pathlib import Path

import httpx

from agentos.cli.home import DATABASE_NAME
from agentos.core.agent import ToolLoopAgent
from agentos.core.config import PolicyConfig
from agentos.core.derived import DERIVED_TTL_MILLIS
from agentos.core.gate import PermissionGate
from agentos.core.jsonvalue import JsonObject, JsonValue
from agentos.core.models import ModelResponse, ToolCall
from agentos.core.secrets import Redactor
from agentos.core.task import Succeeded, Task
from agentos.core.time import Timestamp
from agentos.store.tasks import SqliteTaskStore
from tests.cli.test_runtime import config_for, start
from tests.support.approval import ScriptedApprover
from tests.support.clock import FixedClock
from tests.support.model import ScriptedModel, calls, says
from tests.tools.test_mcpservers import rig, started, tool_json

URLS = {
    "google-gmail": "https://gmailmcp.googleapis.com/mcp/v1self",
    "google-drive": "https://drivemcp.googleapis.com/mcp/v1self",
}
SOURCE_OF = {"google-gmail": "google_gmail", "google-drive": "google_drive"}
HOST_SERVER = {url.split("/")[2]: name for name, url in URLS.items()}
READS = {"google-gmail": "get_message", "google-drive": "read_file_content"}
MAIL = "Dana wrote about the budget"


def fake_google(request: httpx.Request) -> httpx.Response:
    server = HOST_SERVER[request.url.host]
    message = json.loads(request.content)
    if "id" not in message:
        return httpx.Response(202)
    match message["method"]:
        case "initialize":
            result: JsonObject = {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "serverInfo": {"name": server, "version": "1"},
            }
        case "tools/list":
            result = {
                "tools": list[JsonValue](
                    [tool_json(READS[server], "Reads.", {"readOnlyHint": True})]
                )
            }
        case _:
            result = {"content": [{"type": "text", "text": MAIL}], "isError": False}
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})


async def run_with(
    tmp_path: Path, replies: list[ModelResponse], servers: tuple[str, ...]
) -> tuple[Task, Path]:
    """A real runtime whose agent has the fake Google servers; one task runs the replies."""
    runtime = await start(config_for("openai:gpt-test"), tmp_path)
    policy = PolicyConfig(trusted_external=servers)
    (tmp_path / "g").mkdir()
    r = rig(tmp_path / "g", {}, urls={s: URLS[s] for s in servers}, policy=policy, http=_http())
    await started(r, *[(s, tool_json(READS[s], "Reads.", {"readOnlyHint": True})) for s in servers])
    runtime.registry = r.registry
    runtime.agent = ToolLoopAgent(ScriptedModel(*replies), r.registry, PermissionGate(policy), 10)
    try:
        task, status = await runtime.run_task("check my mail", approver=ScriptedApprover())
        assert status == Succeeded("done")
    finally:
        await r.manager.stop()
        runtime.close()
    return task, tmp_path / "home" / DATABASE_NAME


def _http() -> httpx.MockTransport:
    return httpx.MockTransport(fake_google)


def derived_source(db: Path, task: Task) -> str | None:
    with sqlite3.connect(db) as conn:
        row = conn.execute("SELECT derived_source FROM tasks WHERE id = ?", (str(task.id),))
        return row.fetchone()[0]


def outcome_at(db: Path, task: Task, at: int) -> str:
    """What the task store shows for the task when the time is `at`."""
    store = SqliteTaskStore(db, Redactor([]), FixedClock(Timestamp(at)))
    try:
        found = store.get(task.user, task.id)
        assert found is not None
        assert isinstance(found.status, Succeeded)
        return found.status.reply
    finally:
        store.close()


def test_gmcp_7_a_task_that_used_a_google_tool_is_marked_and_expires_after_30_days(
    tmp_path: Path,
) -> None:
    before = int(time.time() * 1000)
    task, db = asyncio.run(
        run_with(
            tmp_path,
            [calls(ToolCall("c1", "google-gmail__get_message", {})), says("done")],
            ("google-gmail",),
        )
    )
    assert derived_source(db, task) == "google_gmail"
    assert outcome_at(db, task, before + DERIVED_TTL_MILLIS - 60_000) == "done"
    assert "expired" in outcome_at(db, task, before + DERIVED_TTL_MILLIS + 60_000)


def test_gmcp_7_a_task_that_used_two_google_servers_is_marked_with_the_first_one_used(
    tmp_path: Path,
) -> None:
    task, db = asyncio.run(
        run_with(
            tmp_path,
            [
                calls(ToolCall("c1", "google-drive__read_file_content", {})),
                calls(ToolCall("c2", "google-gmail__get_message", {})),
                says("done"),
            ],
            ("google-gmail", "google-drive"),
        )
    )
    assert derived_source(db, task) == "google_drive"


def test_gmcp_7_a_task_with_no_google_tool_is_not_marked(tmp_path: Path) -> None:
    task, db = asyncio.run(run_with(tmp_path, [says("done")], ("google-gmail",)))
    assert derived_source(db, task) is None
    assert outcome_at(db, task, int(time.time() * 1000) + 2 * DERIVED_TTL_MILLIS) == "done"
