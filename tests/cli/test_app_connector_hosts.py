"""Acceptance tests for keeping a host a connector asked for (docs/TODO.md item 174, KH)."""

import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from textual.screen import Screen
from textual.widgets import Static

from agentos.cli.confirm import ConfirmScreen
from agentos.core.audit import AuditEvent
from agentos.core.config import parse_config
from agentos.core.jsonvalue import JsonObject
from agentos.core.time import Timestamp
from agentos.models.http import HttpResponse
from agentos.tools.mcpservers import ACTOR
from tests.support.chat import CONFIG, Chat, drive, until
from tests.support.replies import InOrder, text_reply

# A home that has already had its workspace and default folders, so they are not written mid-test.
ACCESS_SETTLED = "[access]\nworkspace_created = true\ndefault_reads = false\n"

NOTES = '[connectors.mcp.notes]\ncommand = ["server"]\n'
ASKED = (("notes", "cdn.example.com", 443), ("notes", "127.0.0.1", 8080))


class Asking(InOrder):
    """A model whose first reply comes after the connector asked for hosts, as in a real task."""

    def __init__(self, asks: tuple[tuple[str, str, int], ...] = ASKED) -> None:
        super().__init__(text_reply("Done."))
        self.chat: Chat | None = None
        self.asks = asks

    async def post_json(
        self, url: str, headers: Mapping[str, str], body: JsonObject
    ) -> HttpResponse:
        if self.chat is not None and self.asks:
            audit = self.chat.runtime.audit
            for connector, host, port in self.asks:
                detail: JsonObject = {
                    "connector": connector,
                    "host": host,
                    "port": port,
                    "allowed": True,
                }
                audit.append(
                    AuditEvent(
                        uuid.uuid7(),
                        self.chat.runtime.clock.now(),
                        self.chat.runtime.user,
                        None,
                        ACTOR,
                        "connector_host_asked",
                        "ok",
                        detail,
                    )
                )
            audit.append(
                AuditEvent(
                    uuid.uuid7(),
                    Timestamp(1),
                    self.chat.runtime.user,
                    None,
                    ACTOR,
                    "connector_host_asked",
                    "ok",
                    {"connector": "notes", "host": "ancient.example", "port": 443, "allowed": True},
                )
            )
            self.asks = ()
        return await super().post_json(url, headers, body)


def on_confirm(chat: Chat) -> bool:
    return isinstance(chat.app.screen, ConfirmScreen)


def words(chat: Chat) -> str:
    screen: Screen[Any] = chat.app.screen
    return " ".join(str(widget.render()) for widget in screen.query(Static))


def hosts(chat: Chat) -> tuple[str, ...]:
    return parse_config(chat.config_path.read_text()).connectors.mcp["notes"].hosts


async def ask_task(chat: Chat, transport: Asking) -> None:
    transport.chat = chat
    await chat.write("go")
    await chat.press("enter")


def test_kh_4_a_host_allowed_for_a_connector_is_offered_and_yes_writes_it_to_its_hosts(
    tmp_path: Path,
) -> None:
    transport = Asking()

    async def scenario(chat: Chat) -> None:
        before = chat.config_path.read_text()
        await ask_task(chat, transport)
        await until(lambda: on_confirm(chat), chat)
        shown = words(chat)
        assert "Always allow cdn.example.com:443 for the connector notes?" in shown
        assert "This adds it to its hosts in" in shown
        assert str(chat.config_path) in shown
        await chat.press("1")
        await chat.settle()
        await until(lambda: any("Added" in t for t in chat.texts("notice")), chat)
        assert hosts(chat) == ("cdn.example.com:443",)
        assert chat.config_path.read_text().startswith(before)
        (task,) = chat.runtime.tasks.recent(chat.runtime.user, 1)
        trail = [e for e in chat.runtime.audit.for_task(task.id) if e.kind.startswith("config_")]
        assert [(e.kind, e.actor.kind, e.actor.name, e.outcome) for e in trail] == [
            ("config_change_requested", "user", "cli", "ok"),
            ("config_changed", "user", "cli", "ok"),
        ]
        assert trail[-1].detail["added"] == "cdn.example.com:443"
        assert not on_confirm(
            chat
        )  # the address on the user's own network and the old one are not offered

    drive(tmp_path, scenario, transport, config=CONFIG + ACCESS_SETTLED + NOTES)


def test_kh_4_no_and_escape_leave_the_config_alone_and_the_host_is_not_asked_again(
    tmp_path: Path,
) -> None:
    transport = Asking()

    async def scenario(chat: Chat) -> None:
        before = chat.config_path.read_text()
        await ask_task(chat, transport)
        await until(lambda: on_confirm(chat), chat)
        await chat.press("escape")
        await chat.settle()
        assert chat.config_path.read_text() == before
        assert not any("Added" in t for t in chat.texts("notice"))
        transport.asks = (("notes", "cdn.example.com", 443),)
        await ask_task(chat, transport)
        await chat.settle()
        await chat.pilot.pause(0.3)
        assert not on_confirm(chat)
        (first, second) = chat.runtime.tasks.recent(chat.runtime.user, 2)
        for task in (first, second):
            kinds = [e.kind for e in chat.runtime.audit.for_task(task.id)]
            assert "config_changed" not in kinds

    drive(tmp_path, scenario, transport, config=CONFIG + NOTES)


def test_kh_4_a_host_already_in_the_connectors_hosts_is_not_offered(tmp_path: Path) -> None:
    transport = Asking()

    async def scenario(chat: Chat) -> None:
        await ask_task(chat, transport)
        await chat.settle()
        await chat.pilot.pause(0.3)
        assert not on_confirm(chat)

    drive(
        tmp_path, scenario, transport, config=CONFIG + NOTES + 'hosts = ["cdn.example.com:443"]\n'
    )


def test_kh_4_a_host_for_a_connector_that_is_not_in_the_config_is_not_offered(
    tmp_path: Path,
) -> None:
    transport = Asking((("gone", "cdn.example.com", 443),))

    async def scenario(chat: Chat) -> None:
        await ask_task(chat, transport)
        await chat.settle()
        await chat.pilot.pause(0.3)
        assert not on_confirm(chat)

    drive(tmp_path, scenario, transport, config=CONFIG + NOTES)


def test_kh_4_a_config_that_cannot_be_changed_gives_a_red_line_and_nothing_else_happens(
    tmp_path: Path,
) -> None:
    transport = Asking()

    async def scenario(chat: Chat) -> None:
        await ask_task(chat, transport)
        await until(lambda: on_confirm(chat), chat)
        chat.config_path.write_text("this is [not toml")
        await chat.press("1")
        await chat.settle()
        await until(lambda: bool(chat.texts("error")), chat)
        assert "left as it was" in chat.texts("error")[-1]
        assert chat.config_path.read_text() == "this is [not toml"
        (task,) = chat.runtime.tasks.recent(chat.runtime.user, 1)
        changes = [e for e in chat.runtime.audit.for_task(task.id) if e.kind == "config_changed"]
        assert [e.outcome for e in changes] == ["error"]

    drive(tmp_path, scenario, transport, config=CONFIG + NOTES)
