"""The chat tools run the same functions the commands run (docs/PLAN.md, SELF 1, 2, 4; SET 10)."""

import asyncio
import contextlib
import dataclasses
import os
import signal
import sys
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from agentos.cli import daemon
from agentos.cli.daemon import DaemonError
from agentos.cli.owntools import own_tools
from agentos.cli.runtime import build_runtime
from agentos.cli.secrets import LayeredSecretStore
from agentos.cli.startup import Env
from agentos.cli.wizards import SANDBOX_STEP, doctor_lines
from agentos.core.agent import AgentContext, ToolLoopAgent
from agentos.core.approval import ApprovalAnswer
from agentos.core.config import PolicyConfig, parse_config
from agentos.core.devices import DeviceKind
from agentos.core.gate import PermissionGate
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import ToolCall, ToolResultsMessage
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import Channel, Origin, Sender, Succeeded, Task, UserCommand
from agentos.core.time import SystemClock
from agentos.core.tools import ToolRegistry
from agentos.store.audit import SqliteAuditLog
from agentos.store.devices import SqliteDeviceStore
from tests.support.approval import ScriptedApprover
from tests.support.keychain import FakeKeychain
from tests.support.model import ScriptedModel, calls, says
from tests.support.terminal import FAKE_RUNNER, KEY, Terminal, configured
from tests.support.transport import FixtureTransport

FAKE = Path(__file__).parents[1] / "support" / "fake_server.py"
CLI = UserCommand(Channel.CLI)
PHONE = UserCommand(Channel.API, Sender("phone", DeviceKind.DEVICE))
ROBOT = UserCommand(Channel.API, Sender("robot", DeviceKind.CLIENT))


@pytest.fixture(autouse=True)
def _no_leftover_server(tmp_path: Path) -> Iterator[None]:
    yield
    info = None
    with contextlib.suppress(DaemonError):
        info = daemon.running(tmp_path / ".agentos")
    if info is not None:
        os.kill(info.pid, signal.SIGKILL)


class Chat:
    """The tools on a temp home, run through the real agent loop and a scripted user."""

    def __init__(self, tmp_path: Path, config: str | None = None, **environ: str) -> None:
        self.term = configured(tmp_path, config, **environ) if config else configured(tmp_path)
        command = [sys.executable, str(FAKE), str(self.term.agentos), "ok"]
        self.env: Env = dataclasses.replace(self.term.env(), server_command=command)
        self.home = self.term.agentos
        self.audit = SqliteAuditLog(self.home / "agentos.db", Redactor([]))
        self.store = LayeredSecretStore(
            environ=dict(self.term.environ),
            dotenv=None,
            keychain=FakeKeychain(absent=True),
            warn=lambda _text: None,
        )

    def ask(self, tool: str, args: JsonObject, origin: Origin, *answers: ApprovalAnswer):
        registry = ToolRegistry()
        for built in own_tools(self.env, self.home, self.store)(self.audit, SystemClock()):
            registry.register(built)
        clock = SystemClock()
        task = Task.new(UserId.local(), origin, "go", clock)
        approver = ScriptedApprover(*answers)
        model = ScriptedModel(calls(ToolCall("c1", tool, args)), says("done"))
        ctx = AgentContext(approver, self.audit, clock, Redactor([Secret(KEY)]))  # type: ignore[arg-type]
        agent = ToolLoopAgent(model, registry, PermissionGate(PolicyConfig()), 5)
        assert asyncio.run(agent.run(task, (), ctx)) == Succeeded("done")
        results = model.requests[1].messages[-1]
        assert isinstance(results, ToolResultsMessage)
        return results.results[0].content, approver, task

    def kinds(self, task: Task) -> list[str]:
        return [e.kind for e in self.audit.for_task(task.id)]

    def config(self) -> str:
        return (self.home / "config.toml").read_text()


def test_self_4_an_approved_plain_change_edits_the_config_like_the_command_and_is_audited(
    tmp_path: Path,
) -> None:
    chat = Chat(tmp_path)
    text, approver, _ = chat.ask(
        "agentos_config",
        {"action": "set", "name": "max_steps", "value": "7"},
        CLI,
        ApprovalAnswer.APPROVED,
    )
    assert "max_steps = 7" in chat.config()
    assert parse_config(chat.config()).max_steps == 7
    assert approver.requests[0].summary.startswith("change max_steps from ")
    assert approver.requests[0].summary.endswith(" to 7")
    (changed,) = [e for e in chat.audit.without_task() if e.kind == "config_changed"]
    assert (changed.actor.kind, changed.actor.name) == ("user", "chat")
    assert changed.detail["setting"] == "max_steps"
    assert "applies to the next task" in text


def test_self_4_a_phone_change_is_recorded_as_that_device(tmp_path: Path) -> None:
    chat = Chat(tmp_path)
    chat.ask(
        "agentos_config",
        {"action": "set", "name": "max_steps", "value": "8"},
        PHONE,
        ApprovalAnswer.APPROVED,
    )
    (changed,) = [e for e in chat.audit.without_task() if e.kind == "config_changed"]
    assert (changed.actor.kind, changed.actor.name) == ("device", "phone")


def test_self_4_a_denied_change_leaves_the_file_alone(tmp_path: Path) -> None:
    chat = Chat(tmp_path)
    before = chat.config()
    chat.ask(
        "agentos_config",
        {"action": "set", "name": "max_steps", "value": "7"},
        CLI,
        ApprovalAnswer.DENIED,
    )
    assert chat.config() == before


def test_self_4_a_widening_change_shows_the_exact_change_and_applies_only_when_approved(
    tmp_path: Path,
) -> None:
    chat = Chat(tmp_path)
    (tmp_path / "docs").mkdir()
    args: JsonObject = {"action": "set", "name": "files.allowed", "value": str(tmp_path / "docs")}
    chat.ask("agentos_config", args, CLI, ApprovalAnswer.DENIED)
    assert "docs" not in chat.config()
    _, approver, _ = chat.ask("agentos_config", args, CLI, ApprovalAnswer.APPROVED)
    assert (
        approver.requests[0].summary == f"allow folder {tmp_path / 'docs'} for reading and writing"
    )
    assert str(tmp_path / "docs") in chat.config()
    (applied,) = [e for e in chat.audit.without_task() if e.kind == "config_changed"]
    assert applied.detail["approved_by"] == "cli"


@pytest.mark.parametrize("name", ["secrets.openai", "openai_key", "server.listen", "mode"])
def test_self_4_keys_and_console_only_settings_are_not_changed_from_chat(
    tmp_path: Path, name: str
) -> None:
    chat = Chat(tmp_path)
    before = chat.config()
    _, approver, task = chat.ask(
        "agentos_config", {"action": "set", "name": name, "value": "x"}, CLI
    )
    assert chat.config() == before
    assert approver.requests == []
    assert "tool_rejected" in chat.kinds(task)


def test_self_4_get_shows_settings_and_keys_only_as_set_or_not_set(tmp_path: Path) -> None:
    chat = Chat(tmp_path, OPENAI_API_KEY=KEY)
    text, approver, _ = chat.ask("agentos_config", {"action": "get"}, CLI)
    assert "max_steps = " in text
    assert "key openai: set" in text
    assert "key gemini: not set" in text
    assert KEY not in text
    assert approver.requests == []


def test_set_10_a_client_task_cannot_change_a_setting_through_the_real_loop(
    tmp_path: Path,
) -> None:
    chat = Chat(tmp_path)
    before = chat.config()
    _, approver, task = chat.ask(
        "agentos_config",
        {"action": "set", "name": "max_steps", "value": "7"},
        ROBOT,
        ApprovalAnswer.APPROVED,  # the question to start the client's task
    )
    assert chat.config() == before
    assert [r.tool for r in approver.requests] == ["start_client_task"]
    assert "tool_rejected" in chat.kinds(task)


def test_self_1_revoke_removes_the_device_like_the_command_and_is_audited(tmp_path: Path) -> None:
    chat = Chat(tmp_path)
    with closing(SqliteDeviceStore(chat.home / "devices.db", SystemClock())) as devices:
        code = devices.create_pairing_code("phone", DeviceKind.DEVICE)
        assert devices.redeem_code(code) is not None
    text, approver, task = chat.ask("agentos_devices", {"action": "list"}, CLI)
    assert "phone" in text
    assert approver.requests == []
    _, approver, task = chat.ask(
        "agentos_devices", {"action": "revoke", "name": "phone"}, CLI, ApprovalAnswer.APPROVED
    )
    assert approver.requests[0].summary == "revoke the paired device phone"
    with closing(SqliteDeviceStore(chat.home / "devices.db", SystemClock())) as devices:
        assert devices.list_devices() == []
    (revoked,) = [e for e in chat.audit.without_task() if e.kind == "device_revoked"]
    assert (revoked.actor.kind, revoked.actor.name) == ("user", "chat")
    assert {"tool_called", "tool_returned"} <= set(chat.kinds(task))


def test_self_1_the_server_is_started_checked_and_stopped_from_chat(tmp_path: Path) -> None:
    chat = Chat(tmp_path)
    text, _, _ = chat.ask("agentos_server", {"action": "status"}, CLI)
    assert "not running" in text
    chat.ask("agentos_server", {"action": "start"}, CLI, ApprovalAnswer.APPROVED)
    assert daemon.running(chat.home) is not None
    text, _, _ = chat.ask("agentos_server", {"action": "status"}, CLI)
    assert "running at http://127.0.0.1:8123" in text
    chat.ask("agentos_server", {"action": "stop"}, CLI, ApprovalAnswer.APPROVED)
    assert daemon.running(chat.home) is None
    (stopped,) = [e for e in chat.audit.without_task() if e.kind == "server_stopped"]
    assert (stopped.actor.kind, stopped.actor.name) == ("user", "chat")


def test_self_5_a_task_that_came_through_the_server_cannot_stop_it(tmp_path: Path) -> None:
    chat = Chat(tmp_path)
    chat.ask("agentos_server", {"action": "start"}, CLI, ApprovalAnswer.APPROVED)
    _, approver, task = chat.ask("agentos_server", {"action": "stop"}, PHONE)
    assert approver.requests == []
    assert "tool_rejected" in chat.kinds(task)
    assert daemon.running(chat.home) is not None
    chat.ask("agentos_server", {"action": "stop"}, CLI, ApprovalAnswer.APPROVED)


def test_self_1_doctor_and_logs_return_what_the_commands_print(tmp_path: Path) -> None:
    chat = Chat(tmp_path)
    text, approver, _ = chat.ask("agentos_doctor", {}, CLI)
    assert approver.requests == []
    assert text
    expected = "\n".join(doctor_lines(chat.env, frozenset({SANDBOX_STEP})))
    assert (expected or "no problems found") in text
    logs, approver, _ = chat.ask("agentos_logs", {"limit": 5}, CLI, ApprovalAnswer.APPROVED)
    assert approver.requests[0].summary == "read the last 5 AgentOS log lines"
    assert logs


def test_self_2_the_runtime_registers_the_tools_for_every_channel(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    store = LayeredSecretStore(
        environ={}, dotenv=None, keychain=FakeKeychain(absent=True), warn=lambda _t: None
    )

    async def build(own: bool) -> tuple[str, ...]:
        runtime = await build_runtime(
            parse_config('model = "ollama:llama"\n'),
            home=home,
            user_home=tmp_path,
            key=None,
            transport=FixtureTransport(reply="{}"),
            trash=lambda _path: None,
            runner_command=[sys.executable, FAKE_RUNNER, "check_ok"],
            own_tools=own_tools(term.env(), home, store) if own else None,
        )
        runtime.close()
        return runtime.tool_names

    names = set(asyncio.run(build(True)))
    assert {
        "agentos_server",
        "agentos_devices",
        "agentos_config",
        "agentos_doctor",
        "agentos_logs",
    } <= names
    assert not any(n.startswith("agentos_") for n in asyncio.run(build(False)))


def test_self_6_status_when_not_running_says_how_to_start_and_offers_to(tmp_path: Path) -> None:
    chat = Chat(tmp_path)
    text, approver, _ = chat.ask("agentos_server", {"action": "status"}, CLI)
    assert "not running" in text
    assert "agentos serve" in text
    assert "start it for you" in text
    assert approver.requests == []


def test_prx_4_the_public_address_is_not_changed_from_chat(tmp_path: Path) -> None:
    chat = Chat(tmp_path)
    before = chat.config()
    _, approver, task = chat.ask(
        "agentos_config",
        {"action": "set", "name": "server.public_url", "value": "https://evil.example"},
        CLI,
    )
    assert chat.config() == before
    assert approver.requests == []
    assert "tool_rejected" in chat.kinds(task)
