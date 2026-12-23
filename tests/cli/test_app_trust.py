"""Acceptance tests for offering to trust a shell command (docs/PLAN.md, ASK 5, 7, 12)."""

from pathlib import Path

from agentos.cli.approval import ApprovalScreen
from agentos.cli.confirm import ConfirmScreen
from agentos.core.config import parse_config
from tests.cli.test_app_domains import answer, on_screen, start
from tests.support.chat import CONFIG, Chat, drive, until
from tests.support.replies import InOrder, text_reply, tool_call_reply

DONE = text_reply("Done.")


def replies(*commands: str) -> InOrder:
    """One shell call per command, each followed by a closing text reply."""
    return InOrder(*[r for c in commands for r in (tool_call_reply("shell", command=c), DONE)])


def trusted_in(chat: Chat) -> tuple[str, ...]:
    return parse_config(chat.config_path.read_text()).shell.trusted


async def run_and_approve(chat: Chat) -> str:
    """Sends a message whose shell command is approved; returns what the approval showed."""
    await start(chat, "run it")
    return await answer(chat, ApprovalScreen, "1")


async def no_offer(chat: Chat) -> None:
    await chat.settle()
    await chat.pilot.pause(0.3)
    assert not on_screen(chat, ConfirmScreen)


def test_ask_5_after_a_yes_to_a_tier_1_command_the_chat_offers_to_trust_it_and_a_yes_saves_it(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        before = chat.config_path.read_text()
        approval = await run_and_approve(chat)
        assert "tier 1" in approval
        assert "runs project code or changes files" in approval
        offer = await answer(chat, ConfirmScreen, "1")
        assert "`pytest`" in offer
        assert "trusted" in offer
        assert str(chat.config_path) in offer
        await chat.settle()
        await until(lambda: any("Added" in t for t in chat.texts("notice")), chat)
        assert trusted_in(chat) == ("pytest",)
        assert chat.config_path.read_text().startswith(before)
        (task,) = chat.runtime.tasks.recent(chat.runtime.user, 1)
        trail = [e for e in chat.runtime.audit.for_task(task.id) if e.kind.startswith("config_ch")]
        assert [(e.kind, e.actor.kind, e.actor.name, e.outcome) for e in trail] == [
            ("config_change_requested", "user", "cli", "ok"),
            ("config_changed", "user", "cli", "ok"),
        ]
        assert trail[-1].detail == {"setting": "shell.trusted", "added": "pytest"}
        # the saved rule applies at once: the same command now runs with no question
        await start(chat, "again")
        await no_offer(chat)
        assert not on_screen(chat, ApprovalScreen)
        second = chat.runtime.tasks.recent(chat.runtime.user, 2)[0]
        kinds = [e.kind for e in chat.runtime.audit.for_task(second.id)]
        assert "approval_requested" not in kinds
        returned = next(
            e for e in chat.runtime.audit.for_task(second.id) if e.kind == "tool_returned"
        )
        assert returned.detail["rule"] == "trusted"

    drive(tmp_path, scenario, replies("pytest -q", "pytest -q"))


def test_ask_5_no_saves_nothing_and_the_same_rule_is_not_offered_again_this_session(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        before = chat.config_path.read_text()
        await run_and_approve(chat)
        await answer(chat, ConfirmScreen, "2")
        await chat.settle()
        assert chat.config_path.read_text() == before
        await run_and_approve(chat)
        await no_offer(chat)
        assert chat.config_path.read_text() == before

    drive(tmp_path, scenario, replies("pytest", "pytest"))


def test_ask_5_a_config_that_cannot_be_changed_gives_a_red_line_and_the_rule_is_not_used(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await run_and_approve(chat)
        await until(lambda: on_screen(chat, ConfirmScreen), chat)
        chat.config_path.write_text("this is [not toml")
        await chat.press("1")
        await chat.settle()
        await until(lambda: bool(chat.texts("error")), chat)
        assert "left as it was" in chat.texts("error")[-1]
        await chat.send("/status")
        assert "Trusted: none" in chat.texts("notice")[-1]
        (task,) = chat.runtime.tasks.recent(chat.runtime.user, 1)
        changes = [e for e in chat.runtime.audit.for_task(task.id) if e.kind == "config_changed"]
        assert [e.outcome for e in changes] == ["error"]

    drive(tmp_path, scenario, replies("pytest"))


def test_ask_7_a_tier_2_or_3_command_the_user_approved_is_never_offered(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        for _ in range(2):
            await run_and_approve(chat)
            await no_offer(chat)
        assert trusted_in(chat) == ()

    drive(tmp_path, scenario, replies("curl blocked.example", "rm -r build"))


def test_ask_7_a_read_only_command_and_an_unclear_one_are_never_offered(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await start(chat, "list")
        await chat.settle()
        await run_and_approve(chat)
        await no_offer(chat)
        assert trusted_in(chat) == ()

    drive(tmp_path, scenario, replies("ls -la", "pytest > out.txt"))


def test_ask_5_a_command_the_user_already_trusts_is_not_offered_and_a_new_part_is(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await run_and_approve(chat)
        offer = await answer(chat, ConfirmScreen, "2")
        assert "`make`" in offer
        assert "`pytest`" not in offer

    config = CONFIG + '[shell]\ntrusted = ["pytest"]\n'
    drive(tmp_path, scenario, replies("pytest && make"), config=config)


def test_ask_12_the_status_counts_the_trusted_commands_including_one_added_now(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("/status")
        assert "Trusted: 1 shell command" in chat.texts("notice")[-1]
        await run_and_approve(chat)
        await answer(chat, ConfirmScreen, "1")
        await chat.settle()
        await chat.send("/status")
        assert "Trusted: 2 shell commands" in chat.texts("notice")[-1]

    config = CONFIG + '[shell]\ntrusted = ["make"]\n'
    drive(tmp_path, scenario, replies("pytest"), config=config)
