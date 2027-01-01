"""Pairing from chat makes a real code and keeps it out of every record (docs/PLAN.md, SELF 3)."""

import asyncio
import re
from pathlib import Path

from agentos.cli.owntools import own_tools
from agentos.cli.secrets import LayeredSecretStore
from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.approval import ApprovalAnswer
from agentos.core.config import PolicyConfig
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ToolCall
from agentos.core.secrets import Redactor
from agentos.core.task import Channel, Succeeded, Task, UserCommand
from agentos.core.time import SystemClock
from agentos.core.tools import ToolRegistry, user_display
from agentos.store.audit import SqliteAuditLog
from tests.support.approval import ScriptedApprover
from tests.support.keychain import FakeKeychain
from tests.support.model import ScriptedModel, calls, says
from tests.support.terminal import configured


def test_self_3_a_chat_pairing_shows_the_real_code_to_the_user_and_keeps_it_in_no_file_or_reply(
    tmp_path: Path,
) -> None:
    term = configured(tmp_path)
    store = LayeredSecretStore(
        environ={}, dotenv=None, keychain=FakeKeychain(absent=True), warn=lambda _text: None
    )
    audit = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    clock = SystemClock()
    registry = ToolRegistry()
    for tool in own_tools(term.env(), term.agentos, store)(audit, clock):
        registry.register(tool)
    task = Task.new(UserId.local(), UserCommand(Channel.CLI), "pair my tablet", clock)
    args: JsonObject = {"name": "tablet", "kind": "device"}
    model = ScriptedModel(calls(ToolCall("c1", "agentos_pair", args)), says("done"))
    ctx = AgentContext(ScriptedApprover(ApprovalAnswer.APPROVED), audit, clock, Redactor([]))  # type: ignore[arg-type]
    shown: list[str] = []
    token = user_display.set(shown.append)
    try:
        agent = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), 5)
        assert asyncio.run(agent.run(task, (), ctx)) == Succeeded("done")
    finally:
        user_display.reset(token)
    match = re.search(r"pairing code for tablet: (\S+)", "\n".join(shown))
    assert match is not None
    code = match.group(1)
    assert code not in "\n".join(str(r.messages) for r in model.requests)
    for path in term.agentos.rglob("*"):
        if path.is_file():
            assert code.encode() not in path.read_bytes(), path.name
    started = [e for e in audit.without_task() if e.kind == "device_pairing_started"]
    assert [(e.actor.name, e.detail["name"]) for e in started] == [("chat", "tablet")]
    audit.close()
