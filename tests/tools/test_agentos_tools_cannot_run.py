"""What must not run from chat: the exact tools and actions (docs/PLAN.md, SELF 5)."""

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

import pytest

from agentos.cli.owntools import own_tools
from agentos.cli.secrets import LayeredSecretStore
from agentos.core.devices import DeviceKind
from agentos.core.jsonvalue import JsonObject
from agentos.core.secrets import Redactor
from agentos.core.settings import REGISTRY, settable_names
from agentos.core.task import Channel, Sender, UserCommand
from agentos.core.time import SystemClock
from agentos.core.tools import CallContext, Refused, Risky, Tool, call_context, user_display
from agentos.store.audit import SqliteAuditLog
from tests.support.keychain import FakeKeychain
from tests.support.terminal import configured

CHAT = UserCommand(Channel.CLI)
PHONE = UserCommand(Channel.API, Sender("phone", DeviceKind.DEVICE))


@pytest.fixture
def tools(tmp_path: Path) -> Generator[dict[str, Tool]]:
    term = configured(tmp_path)
    store = LayeredSecretStore(
        environ={}, dotenv=None, keychain=FakeKeychain(absent=True), warn=lambda _text: None
    )
    audit = SqliteAuditLog(term.agentos / "agentos.db", Redactor([]))
    yield {t.name: t for t in own_tools(term.env(), term.agentos, store)(audit, SystemClock())}
    audit.close()


@contextmanager
def from_chat(origin: UserCommand = CHAT) -> Generator[None]:
    token = call_context.set(CallContext(origin, "main"))
    display = user_display.set(lambda _text: None)
    try:
        yield
    finally:
        user_display.reset(display)
        call_context.reset(token)


def properties(tool: Tool) -> dict[str, dict[str, list[str]]]:
    return cast("dict[str, dict[str, list[str]]]", tool.input_schema["properties"])


def test_self_5_the_agentos_tools_and_their_actions_are_exactly_these(
    tools: dict[str, Tool],
) -> None:
    shape = {
        name: {
            field: sorted(spec.get("enum", [])) for field, spec in sorted(properties(tool).items())
        }
        for name, tool in tools.items()
    }
    assert shape == {
        "agentos_server": {"action": ["start", "status", "stop"]},
        "agentos_devices": {"action": ["list", "revoke"], "name": []},
        "agentos_pair": {"kind": ["client", "device"], "name": []},
        "agentos_config": {"action": ["get", "set"], "name": [], "value": []},
        "agentos_doctor": {},
        "agentos_logs": {"limit": []},
    }


@pytest.mark.parametrize(
    "action",
    [
        "approve", "deny", "answer", "keys", "setup", "listen", "foreground", "monitor", "eval",
        "add", "run", "approvals", "export", "delete", "clear", "install", "update", "upgrade",
    ],
)  # fmt: skip
def test_self_5_actions_that_must_not_run_from_chat_are_refused_by_every_tool(
    tools: dict[str, Tool], action: str
) -> None:
    with from_chat():
        for name, tool in tools.items():
            if "action" in properties(tool):
                assert isinstance(tool.assess({"action": action, "name": "x"}), Refused), name


def test_self_5_no_tool_takes_a_command_to_run_so_nothing_interactive_or_endless_can_start(
    tools: dict[str, Tool],
) -> None:
    taken = {field for tool in tools.values() for field in properties(tool)}
    assert taken <= {"action", "name", "kind", "value", "limit"}


def test_self_5_every_setting_only_the_console_may_change_is_refused_from_chat(
    tools: dict[str, Tool],
) -> None:
    console = [e.name for e in REGISTRY if e.console_only]
    assert {"server.listen", "mode"} <= set(console)
    assert not set(console) & set(settable_names())
    with from_chat():
        for name in console:
            args: JsonObject = {"action": "set", "name": name, "value": "x"}
            assert isinstance(tools["agentos_config"].assess(args), Refused), name


@pytest.mark.parametrize("name", ["secrets", "secrets.openai", "openai_api_key", "my_token"])
def test_self_5_typing_a_secret_is_refused_with_where_to_type_it(
    tools: dict[str, Tool], name: str
) -> None:
    with from_chat():
        refused = tools["agentos_config"].assess(
            {"action": "set", "name": name, "value": "sk-live-0123456789abcdef"}
        )
    assert isinstance(refused, Refused)
    assert "agentos keys" in refused.reason


def test_self_5_stop_is_asked_from_the_terminal_chat_and_refused_from_a_phone(
    tools: dict[str, Tool],
) -> None:
    with from_chat(CHAT):
        assert isinstance(tools["agentos_server"].assess({"action": "stop"}), Risky)
    with from_chat(PHONE):
        assert isinstance(tools["agentos_server"].assess({"action": "stop"}), Refused)
