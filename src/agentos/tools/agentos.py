"""The tools that run AgentOS's own jobs from chat: server, devices, settings, doctor, logs.

Each takes the same functions the matching command runs, so a chat and the command do the same
thing. None can approve anything (invariant 8): a risky action waits for the user's answer, and
changes are refused for tasks that came from a client, a standing order or a sub-agent.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable

from agentos.core.approval import ApprovalDecision
from agentos.core.audit import Actor
from agentos.core.devices import DeviceKind, DeviceNameError, DeviceStoreError
from agentos.core.escape import escape_for_display
from agentos.core.jsonvalue import JsonObject
from agentos.core.settings import SettingError, entry, settable_names
from agentos.core.task import Channel, UserCommand
from agentos.core.tools import (
    BuiltIn,
    Refused,
    Risk,
    Risky,
    Safe,
    Tool,
    ToolError,
    ToolOutput,
    ToolSource,
    call_context,
    user_display,
)

MAX_LOG_LINES = 200
DEFAULT_LOG_LINES = 50
KEYS_REFUSAL = "keys are typed in a hidden field: run agentos keys, or Settings > Keys on the web"
CONSOLE_STOP = "stop it from the console: agentos stop"
_KEY_WORDS = re.compile(r"key|secret|token|password", re.IGNORECASE)
_CHAT = Actor("user", "chat")  # who a change from the terminal chat is recorded as


def _who(what: str) -> Actor | Refused:
    """Who a change is made for, or a refusal when this task may not make it."""
    running = call_context.get()
    if running is None:
        return Refused(f"{what} only from a task the user started")
    if running.agent != "main":
        return Refused(f"a sub-agent cannot {what}")
    origin = running.origin
    if not isinstance(origin, UserCommand):
        return Refused(f"a standing order cannot {what}")
    if origin.channel is Channel.CLI:
        return _CHAT
    sender = origin.sender
    if sender is None or sender.kind is not DeviceKind.DEVICE:
        return Refused(f"a client cannot {what}")
    return Actor("device", sender.name)


def _action(args: JsonObject, allowed: tuple[str, ...]) -> str | Refused:
    action = args.get("action")
    if isinstance(action, str) and action in allowed:
        return action
    return Refused(f"action must be one of: {', '.join(allowed)}")


def _checked(tool: Tool, args: JsonObject) -> None:
    """Runs only what the gate would let run: a refused call raises here too."""
    if isinstance(risk := tool.assess(args), Refused):
        raise ToolError(risk.reason)


def _output(text: str) -> ToolOutput:
    return ToolOutput(text, text)


class _BuiltInTool:
    source: ToolSource = BuiltIn()


class AgentosServerTool(_BuiltInTool):
    """Shows, starts or stops the background server, as `agentos status`, `serve` and `stop` do."""

    name = "agentos_server"
    description = (
        "Show, start or stop the AgentOS background server. action is status, start or stop. "
        "Start and stop ask the user first. A task that came through the server cannot stop it: "
        "tell the user to run agentos stop on the console."
    )

    def __init__(
        self, status: Callable[[], str], start: Callable[[], str], stop: Callable[[Actor], str]
    ) -> None:
        self._status, self._start, self._stop = status, start, stop
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {"action": {"type": "string", "enum": ["status", "start", "stop"]}},
            "required": ["action"],
        }

    def assess(self, args: JsonObject) -> Risk:
        action = _action(args, ("status", "start", "stop"))
        if isinstance(action, Refused):
            return action
        if action == "status":
            return Safe()
        who = _who(f"{action} the server")
        if isinstance(who, Refused):
            return who
        if action == "stop" and who.kind == "device":
            return Refused(CONSOLE_STOP)
        return Risky(f"{action}s the AgentOS server")

    def describe(self, args: JsonObject) -> str:
        return f"{args.get('action')} the AgentOS server"

    async def run(self, args: JsonObject) -> ToolOutput:
        _checked(self, args)
        action = args["action"]
        if action == "status":
            return _output(self._status())
        if action == "start":
            return _output(await asyncio.to_thread(self._start))  # waits for the server
        who = _who("stop the server")
        assert isinstance(who, Actor)  # `_checked` refused anything else
        return _output(await asyncio.to_thread(self._stop, who))


class AgentosDevicesTool(_BuiltInTool):
    """Lists or revokes paired devices, as `agentos devices` does. Pairing is not offered."""

    name = "agentos_devices"
    description = (
        "List the paired devices, or revoke one by name (the user is asked first). "
        "action is list or revoke."
    )

    def __init__(
        self, list_devices: Callable[[], str], revoke: Callable[[Actor, str], str]
    ) -> None:
        self._list = list_devices
        self._revoke = revoke
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "revoke"]},
                "name": {"type": "string", "description": "The device to revoke."},
            },
            "required": ["action"],
        }

    def assess(self, args: JsonObject) -> Risk:
        action = _action(args, ("list", "revoke"))
        if isinstance(action, Refused):
            return action
        if action == "list":
            return Safe()
        who = _who("revoke a device")
        if isinstance(who, Refused):
            return who
        if not isinstance(args.get("name"), str):
            return Refused("revoke needs the name of the device")
        return Risky("cuts off a paired device")

    def describe(self, args: JsonObject) -> str:
        return f"revoke the paired device {escape_for_display(str(args.get('name')))}"

    async def run(self, args: JsonObject) -> ToolOutput:
        _checked(self, args)
        if args["action"] == "list":
            return _output(self._list())
        who = _who("revoke a device")
        assert isinstance(who, Actor)  # `_checked` refused anything else
        return _output(self._revoke(who, str(args["name"])))


class AgentosPairTool(_BuiltInTool):
    """Makes a pairing code and shows it to the user alone; the model is told only that it did."""

    name = "agentos_pair"
    description = (
        "Pair a new device or client. Needs name and kind (device or client). The user is asked "
        "first, every time. The one-time code is shown to the user only and you never see it: "
        "do not ask for it or guess it."
    )

    def __init__(self, pair: Callable[[Actor, str, DeviceKind], tuple[str, ...]]) -> None:
        self._pair = pair
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "The name of the new device."},
                "kind": {"type": "string", "enum": ["device", "client"]},
            },
            "required": ["name", "kind"],
        }

    def assess(self, args: JsonObject) -> Risk:
        who = _who("pair a device")
        if isinstance(who, Refused):
            return who
        if user_display.get() is None:
            return Refused(
                "there is no private place to show the code here: run agentos devices add NAME "
                "on the console"
            )
        if not isinstance(args.get("name"), str) or args.get("kind") not in ("device", "client"):
            return Refused("pair needs a name and a kind (device or client)")
        return Risky("makes a code that lets a new device in")

    def describe(self, args: JsonObject) -> str:
        return f"pair a new {args.get('kind')} named {escape_for_display(str(args.get('name')))}"

    async def run(self, args: JsonObject) -> ToolOutput:
        _checked(self, args)
        who = _who("pair a device")
        show = user_display.get()
        assert isinstance(who, Actor)  # `_checked` refused anything else
        assert show is not None
        name = str(args["name"])
        try:
            lines = self._pair(who, name, DeviceKind(str(args["kind"])))
        except (DeviceNameError, DeviceStoreError) as error:
            raise ToolError(str(error)) from None
        for line in lines:
            show(line)
        return _output(
            f"a one-time code for {escape_for_display(name)} was shown to the user only; "
            "tell them to enter it on the new device"
        )


class AgentosConfigTool(_BuiltInTool):
    """Shows or changes settings, as `agentos config` and the web settings page do."""

    name = "agentos_config"
    description = (
        "Show settings (keys only as set or not set) or change one. action is get or set. "
        "set takes name and value and asks the user first. Keys are typed by the user in a "
        "hidden field, never here. The listen address and mode are changed on the console."
    )

    def __init__(
        self,
        show: Callable[[str | None], str],
        current: Callable[[str], str],
        change: Callable[[Actor, str, str], str],
        widening_text: Callable[[str, str], str],
        widen: Callable[[Actor, str, str, ApprovalDecision], str],
    ) -> None:
        self._show = show
        self._current = current
        self._change = change
        self._widening_text = widening_text
        self._widen = widen
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["get", "set"]},
                "name": {"type": "string", "description": "The setting, for example model."},
                "value": {"type": "string", "description": "The new value, for set."},
            },
            "required": ["action"],
        }

    def assess(self, args: JsonObject) -> Risk:
        action = _action(args, ("get", "set"))
        if isinstance(action, Refused):
            return action
        if action == "get":
            return Safe()
        who = _who("change settings")
        if isinstance(who, Refused):
            return who
        name, value = args.get("name"), args.get("value")
        if not isinstance(name, str) or not isinstance(value, str):
            return Refused("set needs a name and a value, both text")
        shown = escape_for_display(name)
        keyish = name == "secrets" or name.startswith("secrets.")
        if keyish or (name not in settable_names() and _KEY_WORDS.search(name)):
            return Refused(KEYS_REFUSAL)
        try:
            found = entry(name)
        except SettingError:
            return Refused(f"{shown} is not a setting AgentOS has")
        if found.console_only:
            return Refused(
                f"{shown} can be changed only on the console: edit the config file there, "
                "or run agentos config set"
            )
        if name in settable_names():
            return Risky("changes a setting")
        if found.tier == "widens":
            try:
                self._widening_text(name, value)
            except ToolError as error:
                return Refused(str(error))
            return Risky("widens what AgentOS may do")
        return Refused(
            f"{shown} cannot be changed from chat: change it by hand in the config file "
            "on the console"
        )

    def describe(self, args: JsonObject) -> str:
        name, value = str(args.get("name")), str(args.get("value"))
        if name in settable_names():
            old = escape_for_display(self._current(name))
            return f"change {escape_for_display(name)} from {old} to {escape_for_display(value)}"
        return self._widening_text(name, value)

    async def run(self, args: JsonObject) -> ToolOutput:
        _checked(self, args)
        if args["action"] == "get":
            name = args.get("name")
            return _output(self._show(name if isinstance(name, str) else None))
        who = _who("change settings")
        assert isinstance(who, Actor)  # `_checked` refused anything else
        name, value = str(args["name"]), str(args["value"])
        if name in settable_names():
            return _output(self._change(who, name, value))
        running = call_context.get()
        if running is None or running.approval is None:
            raise ToolError("this change was not approved, so nothing was changed")
        return _output(self._widen(who, name, value, running.approval))


class AgentosDoctorTool(_BuiltInTool):
    """Checks the setup, as `agentos doctor` does."""

    name = "agentos_doctor"
    description = "Check the AgentOS setup and list what needs fixing. Read-only."

    def __init__(self, doctor: Callable[[], str]) -> None:
        self._doctor = doctor
        self.input_schema: JsonObject = {"type": "object", "properties": {}}

    def assess(self, args: JsonObject) -> Risk:
        return Safe()

    def describe(self, args: JsonObject) -> str:
        return "check the AgentOS setup"

    async def run(self, args: JsonObject) -> ToolOutput:
        return _output(await asyncio.to_thread(self._doctor))  # its sandbox check runs its own loop


class AgentosLogsTool(_BuiltInTool):
    """Reads the newest log lines, as `agentos logs` does."""

    name = "agentos_logs"
    description = (
        f"Read the newest AgentOS log lines (limit up to {MAX_LOG_LINES}, default "
        f"{DEFAULT_LOG_LINES}). The user is asked first."
    )

    def __init__(self, logs: Callable[[int], str]) -> None:
        self._logs = logs
        self.input_schema: JsonObject = {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": MAX_LOG_LINES}},
        }

    @staticmethod
    def _limit(args: JsonObject) -> int | None:
        limit = args.get("limit", DEFAULT_LOG_LINES)
        if isinstance(limit, int) and not isinstance(limit, bool) and 1 <= limit <= MAX_LOG_LINES:
            return limit
        return None

    def assess(self, args: JsonObject) -> Risk:
        if self._limit(args) is None:
            return Refused(f"limit must be a whole number from 1 to {MAX_LOG_LINES}")
        return Risky("reads the AgentOS logs")

    def describe(self, args: JsonObject) -> str:
        return f"read the last {self._limit(args)} AgentOS log lines"

    async def run(self, args: JsonObject) -> ToolOutput:
        _checked(self, args)
        return _output(self._logs(self._limit(args) or DEFAULT_LOG_LINES))
