"""Acceptance tests for asking about, and keeping, a blocked address (docs/PLAN.md, NET 8 to 10)."""

from pathlib import Path
from typing import Any

from textual.screen import Screen
from textual.widgets import Static

from agentos.cli.approval import ApprovalScreen
from agentos.cli.confirm import ConfirmScreen
from agentos.core.config import parse_config
from tests.support.chat import CONFIG, Chat, drive, until
from tests.support.replies import InOrder, text_reply, tool_call_reply

FETCH = tool_call_reply("shell", command="curl blocked.example")
DONE = text_reply("Fetched it.")
EXPECTED = "blocked.example:443"


def on_screen(chat: Chat, kind: type[Screen[Any]]) -> bool:
    return isinstance(chat.app.screen, kind)


def screen_words(chat: Chat) -> str:
    return " ".join(str(widget.render()) for widget in chat.app.screen.query(Static))


async def start(chat: Chat, text: str = "fetch it") -> None:
    await chat.write(text)
    await chat.press("enter")


async def answer(chat: Chat, kind: type[Screen[Any]], key: str) -> str:
    """Waits for a screen of this kind, notes what it says, and presses a key on it."""
    await until(lambda: on_screen(chat, kind), chat)
    words = screen_words(chat)
    await chat.press(key)
    return words


async def run_shell_and_allow(chat: Chat, domain_key: str = "1") -> None:
    """Sends a message whose command asks about blocked.example:443, approving the command."""
    await start(chat)
    await answer(chat, ApprovalScreen, "1")  # the command itself
    await answer(chat, ApprovalScreen, domain_key)  # the blocked address


def allowed_in(chat: Chat) -> tuple[str, ...]:
    return parse_config(chat.config_path.read_text()).shell.allowed_domains


def transport(*pairs: int) -> InOrder:
    return InOrder(*[FETCH, DONE] * (pairs[0] if pairs else 1))


# NET 2 and 7: what the question shows


def test_net_2_the_question_names_the_exact_address_and_why(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await start(chat)
        await answer(chat, ApprovalScreen, "1")
        words = await answer(chat, ApprovalScreen, "escape")
        assert "let this command connect to blocked.example:443" in words
        assert "the sandbox blocked this address" in words
        assert "your own machine or network" not in words
        await chat.settle()

    drive(tmp_path, scenario, transport(), runner="ask")


def test_net_7_an_address_on_your_own_network_is_asked_with_the_warning(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await start(chat)
        await answer(chat, ApprovalScreen, "1")
        words = await answer(chat, ApprovalScreen, "escape")
        assert "connect to 127.0.0.1:8080" in words
        assert "this is an address on your own machine or network" in words
        await chat.settle()

    replies = InOrder(tool_call_reply("shell", command="127.0.0.1 8080"), DONE)
    drive(tmp_path, scenario, replies, runner="ask_command")


# NET 8, 9, 10: keeping it


def test_net_8_after_an_allowed_address_the_user_is_asked_to_keep_it_and_yes_writes_it_down(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        before = chat.config_path.read_text()
        await run_shell_and_allow(chat)
        words = await answer(chat, ConfirmScreen, "1")
        assert EXPECTED in words
        assert "allowed_domains" in words
        assert str(chat.config_path) in words
        await chat.settle()
        await until(lambda: any("Added" in t for t in chat.texts("notice")), chat)
        assert allowed_in(chat) == (EXPECTED,)
        assert chat.config_path.read_text().startswith(before)
        assert any(EXPECTED in t and "Added" in t for t in chat.texts("notice"))
        (task,) = chat.runtime.tasks.recent(chat.runtime.user, 1)
        events = chat.runtime.audit.for_task(task.id)
        trail = [e for e in events if e.kind.startswith("config_change")]
        assert [(e.kind, e.actor.kind, e.actor.name, e.outcome) for e in trail] == [
            ("config_change_requested", "user", "cli", "ok"),
            ("config_changed", "user", "cli", "ok"),
        ]
        assert trail[-1].detail == {"setting": "shell.allowed_domains", "added": EXPECTED}

    drive(tmp_path, scenario, transport(), runner="ask")


def test_net_8_no_leaves_the_config_alone_and_the_same_address_is_not_asked_about_again(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        before = chat.config_path.read_text()
        await run_shell_and_allow(chat)
        await answer(chat, ConfirmScreen, "2")
        await chat.settle()
        assert chat.config_path.read_text() == before
        assert not any("Added" in t for t in chat.texts("notice"))
        await run_shell_and_allow(chat)
        await chat.settle()
        await chat.pilot.pause(0.3)
        assert not on_screen(chat, ConfirmScreen)
        assert chat.config_path.read_text() == before

    drive(tmp_path, scenario, transport(2), runner="ask")


def test_net_8_escape_on_the_question_is_no(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        before = chat.config_path.read_text()
        await run_shell_and_allow(chat)
        await answer(chat, ConfirmScreen, "escape")
        await chat.settle()
        assert chat.config_path.read_text() == before

    drive(tmp_path, scenario, transport(), runner="ask")


def test_net_8_an_address_the_user_refused_is_never_offered(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await run_shell_and_allow(chat, "escape")
        await chat.settle()
        await chat.pilot.pause(0.3)
        assert not on_screen(chat, ConfirmScreen)
        assert allowed_in(chat) == ()

    drive(tmp_path, scenario, transport(), runner="ask")


def test_net_8_an_address_on_your_own_network_can_be_allowed_once_but_is_never_offered(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await start(chat)
        await answer(chat, ApprovalScreen, "1")
        await answer(chat, ApprovalScreen, "1")
        await chat.settle()
        await chat.pilot.pause(0.3)
        assert not on_screen(chat, ConfirmScreen)
        assert allowed_in(chat) == ()

    replies = InOrder(tool_call_reply("shell", command="127.0.0.1 8080"), DONE)
    drive(tmp_path, scenario, replies, runner="ask_command")


def test_net_8_an_address_already_in_the_config_is_not_offered(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await run_shell_and_allow(chat)
        await chat.settle()
        await chat.pilot.pause(0.3)
        assert not on_screen(chat, ConfirmScreen)

    config = CONFIG + f'[shell]\nallowed_domains = ["{EXPECTED}"]\n'
    drive(tmp_path, scenario, transport(), runner="ask", config=config)


def test_net_9_a_config_that_cannot_be_changed_gives_a_red_line_and_nothing_else_happens(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await run_shell_and_allow(chat)
        await until(lambda: on_screen(chat, ConfirmScreen), chat)
        chat.config_path.write_text("this is [not toml")
        await chat.press("1")
        await chat.settle()
        await until(lambda: bool(chat.texts("error")), chat)
        assert "config.toml" in chat.texts("error")[-1]
        assert "left as it was" in chat.texts("error")[-1]
        assert chat.config_path.read_text() == "this is [not toml"
        assert not any("Added" in t for t in chat.texts("notice"))
        assert chat.app.is_running
        (task,) = chat.runtime.tasks.recent(chat.runtime.user, 1)
        changes = [e for e in chat.runtime.audit.for_task(task.id) if e.kind == "config_changed"]
        assert [e.outcome for e in changes] == ["error"]

    drive(tmp_path, scenario, transport(), runner="ask")


def test_net_10_nothing_is_recorded_when_the_answer_is_no(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await run_shell_and_allow(chat)
        await answer(chat, ConfirmScreen, "n")
        await chat.settle()
        (task,) = chat.runtime.tasks.recent(chat.runtime.user, 1)
        kinds = [e.kind for e in chat.runtime.audit.for_task(task.id)]
        assert "config_changed" not in kinds
        assert kinds.count("approval_requested") == 2  # the command and the address

    drive(tmp_path, scenario, transport(), runner="ask")
