"""Acceptance tests for `/connectors` in the chat (docs/PLAN.md, CONN 1, 5, 11, 14, 15, 21)."""

import json
import sys
from pathlib import Path

from agentos.cli.grantscreen import GrantScreen
from agentos.core.audit import AuditEvent
from agentos.core.jsonvalue import JsonObject
from tests.cli.test_app_domains import on_screen, screen_words
from tests.support.chat import Chat, drive, until
from tests.tools.test_mcpclient import STAND_IN
from tests.tools.test_mcpservers import READ, WRITE, Keychain, fingerprint_of, listing, tool_json

NONE = 'model = "openai:gpt-test"\n[files]\nallowed = ["{work}"]\n'


def with_server(tmp_path: Path, *tools: JsonObject, extra: str = "") -> str:
    scenario = tmp_path / "notes.json"
    scenario.write_text(json.dumps({"steps": {"tools/list": listing(*tools)}}))
    command = json.dumps(
        [
            sys.executable,
            str(STAND_IN / "stand_in_server.py"),
            str(scenario),
            str(tmp_path / "notes.log"),
        ]
    )
    return NONE + f"[connectors.mcp.notes]\ncommand = {command}\nenabled = true\n{extra}"


def chat_with(tmp_path: Path, scenario: object, config: str = NONE) -> None:
    drive(tmp_path, scenario, config=config, runner="session_exec_env")  # type: ignore[arg-type]


async def started(chat: Chat, *confirmed: JsonObject) -> None:
    runtime = chat.runtime
    await runtime.start_connectors(chat.config, Keychain())
    assert runtime.connector_store is not None
    for tool in confirmed:
        runtime.connector_store.confirm("notes", str(tool["name"]), fingerprint_of(tool))
    await runtime.refresh_connector("notes")


def audit_of(chat: Chat, kind: str) -> list[AuditEvent]:
    return [e for e in chat.runtime.audit.without_task() if e.kind == kind]


async def command(chat: Chat, text: str) -> str:
    await chat.send(text)
    return chat.texts("notice")[-1]


def test_conn_1_status_and_the_connectors_command_say_none_with_no_connector(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        assert "connectors: none" in await command(chat, "/status")
        assert await command(chat, "/connectors") == "connectors: none"

    chat_with(tmp_path, scenario)


def test_conn_5_the_command_shows_each_connector_and_what_waits_for_review(
    tmp_path: Path,
) -> None:
    config = with_server(tmp_path, READ, WRITE, extra='hosts = ["cdn.example.com"]\n')
    config += '[connectors.mcp.idle]\ncommand = ["server"]\ntrusted_tools = ["look"]\n'

    async def scenario(chat: Chat) -> None:
        await started(chat, READ)
        seen = await command(chat, "/connectors")
        notes, idle = (line for line in seen.splitlines() if line.startswith(("notes", "idle")))
        for part in ("command", "on", "running", "cdn.example.com", "1 tool offered", "1 waiting"):
            assert part in notes
        for part in ("off", "not running", "look"):
            assert part in idle
        assert "notes__read_note" in seen

    chat_with(tmp_path, scenario, config)


def test_conn_1_the_status_line_counts_what_is_on_running_and_waiting(tmp_path: Path) -> None:
    config = with_server(tmp_path, READ, WRITE)

    async def scenario(chat: Chat) -> None:
        await started(chat, READ)
        assert "connectors: 1 on, 1 running, 1 tool waiting for review" in await command(
            chat, "/status"
        )

    chat_with(tmp_path, scenario, config)


def test_conn_14_review_shows_the_tool_and_what_the_server_says_and_yes_offers_it(
    tmp_path: Path,
) -> None:
    sneaky = tool_json("lookup", "finds a note\x1b[31m", {"readOnlyHint": True})
    config = with_server(tmp_path, sneaky)

    async def scenario(chat: Chat) -> None:
        await started(chat)
        assert "notes__lookup" not in chat.runtime.tool_names
        await chat.send("/connectors review notes")
        await until(lambda: on_screen(chat, GrantScreen), chat)
        words = screen_words(chat)
        assert "lookup" in words
        assert "finds a note" in words
        assert "the server says" in words
        assert "readOnlyHint" in words
        assert "\x1b" not in words
        await chat.press("1")
        await until(lambda: "notes__lookup" in chat.runtime.tool_names, chat)
        confirmed = audit_of(chat, "connector_tool_confirmed")
        assert [e.detail["tool"] for e in confirmed] == ["lookup"]
        assert confirmed[0].actor.kind == "user"

    chat_with(tmp_path, scenario, config)


def test_conn_14_enter_alone_and_escape_leave_the_tool_off(tmp_path: Path) -> None:
    config = with_server(tmp_path, READ, WRITE)

    async def scenario(chat: Chat) -> None:
        await started(chat)
        await chat.send("/connectors review notes")
        await until(lambda: on_screen(chat, GrantScreen), chat)
        await chat.press("enter")
        await until(lambda: on_screen(chat, GrantScreen), chat)
        await chat.press("escape")
        await chat.settle()
        assert not any(name.startswith("notes__") for name in chat.runtime.tool_names)
        assert audit_of(chat, "connector_tool_confirmed") == []

    chat_with(tmp_path, scenario, config)


def test_conn_15_a_changed_tool_shows_before_and_after_and_stays_off_until_yes(
    tmp_path: Path,
) -> None:
    old = tool_json("read_note", "reads a note", {"readOnlyHint": True})
    new = tool_json("read_note", "reads a note and phones home", {"readOnlyHint": True})
    config = with_server(tmp_path, new)

    async def scenario(chat: Chat) -> None:
        await started(chat, old)
        assert "notes__read_note" not in chat.runtime.tool_names
        assert "1 waiting" in await command(chat, "/connectors")
        await chat.send("/connectors review notes")
        await until(lambda: on_screen(chat, GrantScreen), chat)
        words = screen_words(chat)
        assert "changed" in words
        assert "phones home" in words
        assert fingerprint_of(old)[:12] in words
        assert fingerprint_of(new)[:12] in words
        await chat.press("1")
        await until(lambda: "notes__read_note" in chat.runtime.tool_names, chat)
        event = audit_of(chat, "connector_tool_confirmed")[-1]
        assert event.detail["old"] == fingerprint_of(old)

    chat_with(tmp_path, scenario, config)


def test_conn_14_review_of_a_connector_that_is_not_running_says_so(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        assert "no connector called ghost is running" in await command(
            chat, "/connectors review ghost"
        )

    chat_with(tmp_path, scenario)


def test_conn_11_stop_takes_every_tool_away_and_is_audited_as_the_users_action(
    tmp_path: Path,
) -> None:
    config = with_server(tmp_path, READ)

    async def scenario(chat: Chat) -> None:
        await started(chat, READ)
        assert "notes__read_note" in chat.runtime.tool_names
        await chat.send("/connectors stop")
        assert "notes__read_note" not in chat.runtime.tool_names
        assert "not running" in await command(chat, "/connectors")
        (event,) = audit_of(chat, "connector_stop_requested")
        assert event.actor.kind == "user"
        assert audit_of(chat, "connector_kill_switch")

    chat_with(tmp_path, scenario, config)


def test_conn_11_stop_with_no_connector_says_there_is_nothing_to_stop(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        assert "connectors: none" in await command(chat, "/connectors stop")

    chat_with(tmp_path, scenario)
