"""Acceptance tests for the chat screen (docs/PLAN.md, APP 1 to 19), driving the real app."""

import json
from pathlib import Path

import pytest
from textual import events
from textual.widgets import Input, Markdown, OptionList

from agentos.cli.app import ChatApp
from agentos.cli.approval import ApprovalScreen
from agentos.cli.keyscreen import KeyScreen
from agentos.cli.slash import COMMANDS
from agentos.core.task import Cancelled
from tests.support.chat import KEY, Chat, drive, until
from tests.support.keychain import FakeKeychain
from tests.support.replies import FailsOnce, Held, InOrder, text_reply, tool_call_reply
from tests.support.transport import FixtureTransport

HELLO = text_reply("Hello!")
HIDING = chr(0x202E)
NBSP = chr(0x00A0)


def body_text(transport: FixtureTransport, index: int) -> str:
    return json.dumps(transport.sent[index].body)


# APP 1, 2, 11: the screen


def test_app_1_the_screen_opens_with_the_welcome_the_input_box_and_the_hint_line(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        (kind, welcome), *rest = chat.blocks()
        assert kind == "welcome"
        assert rest == []
        for fact in ("Welcome to AgentOS", "openai:gpt-test", "production", tmp_path.name):
            assert fact in welcome
        assert chat.text_of("#hint-left") == "? for shortcuts"  # type: ignore[union-attr]
        assert chat.text_of("#hint-right") == (  # type: ignore[union-attr]
            "production · openai:gpt-test"
        )
        assert chat.app.focused is chat.prompt
        assert chat.prompt.text == ""
        assert chat.app.busy is False

    drive(tmp_path, scenario)


def test_app_2_what_startup_noticed_is_in_the_welcome(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        assert "The shell tool is off" in chat.blocks()[0][1]

    drive(tmp_path, scenario, runner="check_old")

    async def no_folder(chat: Chat) -> None:
        assert "No folder is allowed" in chat.blocks()[0][1]

    second = tmp_path / "second"
    second.mkdir()
    no_grants = "[access]\nworkspace_created = true\ndefault_reads = false\n"
    drive(second, no_folder, config='model = "openai:gpt-test"\n' + no_grants)


# APP 3: typing


def test_app_3_enter_sends_and_the_box_is_emptied(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("say hello")
        assert chat.prompt.text == ""
        assert [kind for kind, _ in chat.blocks()] == ["welcome", "user", "reply"]
        assert chat.texts("user") == ["> say hello"]
        assert chat.texts("reply") == ["Hello!"]
        assert chat.app.tasks_run == 1

    drive(tmp_path, scenario)


def test_app_3_typed_keys_reach_the_box_and_enter_sends_them(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.press("h", "i")
        assert chat.prompt.text == "hi"
        await chat.press("enter")
        await chat.settle()
        assert chat.texts("user") == ["> hi"]

    drive(tmp_path, scenario)


@pytest.mark.parametrize("key", ["ctrl+j", "alt+enter"])
def test_app_3_these_keys_add_a_line_and_send_nothing(key: str, tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("a")
        await chat.press(key)
        await chat.write("b")
        assert chat.prompt.text == "a\nb"
        assert chat.app.busy is False

    transport = drive(tmp_path, scenario)
    assert transport.sent == []


def test_app_3_a_backslash_then_enter_adds_a_line_in_place_of_the_backslash(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("a\\")
        await chat.press("enter")
        await chat.write("b")
        assert chat.prompt.text == "a\nb"

    assert drive(tmp_path, scenario).sent == []


def test_app_3_a_multi_line_paste_arrives_intact_and_is_not_sent(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        chat.app.post_message(events.Paste("one\ntwo\n\nthree"))
        await chat.pilot.pause()
        assert chat.prompt.text == "one\ntwo\n\nthree"

    assert drive(tmp_path, scenario).sent == []


def test_app_3_the_box_grows_with_its_lines_up_to_eight(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("one line")
        one = chat.prompt.size.height
        await chat.write("\nx" * 3)
        four = chat.prompt.size.height
        await chat.write("\nx" * 20)
        many = chat.prompt.size.height
        assert (one, four, many) == (1, 4, 8)

    drive(tmp_path, scenario)


# APP 4: a turn


def test_app_4_a_tool_call_shows_a_line_and_its_result_and_then_the_reply(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        (chat.work / "a.txt").write_text("hello file")
        await chat.send("read a.txt")
        assert [kind for kind, _ in chat.blocks()] == ["welcome", "user", "tool", "result", "reply"]
        (tool,) = chat.texts("tool")
        assert "read_file" in tool
        assert "a.txt" in tool
        assert chat.texts("reply") == ["It says hello."]
        (result,) = chat.app.query(".result")
        assert not result.has_class("bad")

    drive(
        tmp_path,
        scenario,
        InOrder(tool_call_reply("read_file", path="a.txt"), text_reply("It says hello.")),
    )


def test_app_4_a_failed_tool_call_has_a_result_marked_bad_and_the_task_goes_on(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("read it")
        (result,) = chat.app.query(".result")
        assert result.has_class("bad")
        assert chat.texts("reply") == ["Sorry."]

    drive(
        tmp_path,
        scenario,
        InOrder(tool_call_reply("read_file", path="missing.txt"), text_reply("Sorry.")),
    )


def test_app_4_a_failed_task_shows_one_red_error_line(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("hi")
        (error,) = chat.texts("error")
        assert "model call failed" in error
        assert chat.texts("reply") == []
        assert chat.app.busy is False

    drive(tmp_path, scenario, FixtureTransport(status=500, reply="{}"))


def test_app_4_a_reply_is_markdown_and_keeps_its_text(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("hi")
        assert chat.app.query(Markdown)
        assert chat.texts("reply") == ["# Title\n\n- one\n- two"]

    drive(tmp_path, scenario, FixtureTransport(reply=text_reply("# Title\n\n- one\n- two")))


def test_app_4_a_link_shows_its_address_and_clicking_it_opens_nothing(tmp_path: Path) -> None:
    opened: list[str] = []

    class Recording(ChatApp):
        def open_url(self, url: str, *, new_tab: bool = True) -> None:
            opened.append(url)

    async def scenario(chat: Chat) -> None:
        await chat.send("hi")
        assert chat.texts("reply") == ["see the docs (https://example.com/a)"]
        markdown = chat.app.query_one(".reply Markdown", Markdown)
        markdown.post_message(Markdown.LinkClicked(markdown, "https://example.com/a"))
        await chat.pilot.pause()
        assert opened == []

    drive(
        tmp_path,
        scenario,
        FixtureTransport(reply=text_reply("see [the docs](https://example.com/a)")),
        app_class=Recording,
    )


def test_app_4_hostile_text_is_drawn_inert_and_markup_is_not_interpreted(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("read it")
        (tool,) = chat.texts("tool")
        assert "[red]x[/red]" in tool
        (reply,) = chat.texts("reply")
        assert "\x1b" not in reply
        assert HIDING not in reply
        assert "\\u{001B}" in reply
        assert "\\u{202E}" in reply

    drive(
        tmp_path,
        scenario,
        InOrder(
            tool_call_reply("read_file", path="[red]x[/red]"),
            text_reply("a\x1b[31mb" + HIDING),
        ),
    )


# APP 5: working


def test_app_5_while_a_task_runs_the_working_line_shows_and_another_message_is_queued(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("first")
        await chat.press("enter")
        await until(lambda: chat.app.busy, chat)
        activity = chat.text_of("#activity")
        assert "Working" in activity
        assert "esc to interrupt" in activity
        chat.clock.now += 7
        await chat.pilot.pause(0.3)
        assert "(7s" in chat.text_of("#activity")
        await chat.write("second")
        await chat.press("enter")
        assert chat.prompt.text == ""  # queued, not lost
        assert len(chat.texts("queued")) == 1
        assert chat.texts("user") == ["> first"]
        held.release.set()
        await until(lambda: chat.texts("user") == ["> first", "> second"], chat)
        await chat.settle()
        assert chat.text_of("#activity") == ""  # type: ignore[union-attr]
        assert chat.texts("reply") == ["Hello!", "Hello!"]

    held = Held(HELLO)
    drive(tmp_path, scenario, held)


# APP 6: approvals and cancelling


def test_app_6_an_approval_opens_the_dialog_and_one_approves_it(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        victim = chat.work / "old.txt"
        victim.write_text("bye")
        await chat.write("delete old.txt")
        await chat.press("enter")
        await until(lambda: isinstance(chat.app.screen, ApprovalScreen), chat)
        await chat.press("1")
        await chat.settle()
        assert len(chat.trashed) == 1
        assert chat.texts("reply") == ["Deleted."]

    drive(
        tmp_path,
        scenario,
        InOrder(tool_call_reply("delete_file", path="old.txt"), text_reply("Deleted.")),
    )


def test_app_6_escape_in_the_dialog_denies_and_the_file_stays(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        victim = chat.work / "old.txt"
        victim.write_text("bye")
        await chat.write("delete old.txt")
        await chat.press("enter")
        await until(lambda: isinstance(chat.app.screen, ApprovalScreen), chat)
        await chat.press("escape")
        await chat.settle()
        assert chat.trashed == []
        assert victim.exists()
        assert chat.texts("reply") == ["Left it."]

    drive(
        tmp_path,
        scenario,
        InOrder(tool_call_reply("delete_file", path="old.txt"), text_reply("Left it.")),
    )


@pytest.mark.parametrize("key", ["escape", "ctrl+c"])
def test_app_6_these_keys_interrupt_a_running_task_which_is_recorded_as_cancelled(
    key: str, tmp_path: Path
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("slow one")
        await chat.press("enter")
        await until(lambda: chat.app.busy, chat)
        await chat.press(key)
        await chat.settle()
        assert chat.texts("interrupted") == ["Interrupted"]
        assert chat.text_of("#activity") == ""  # type: ignore[union-attr]
        (recorded,) = chat.runtime.tasks.recent(chat.runtime.user, 5)
        assert recorded.status == Cancelled()
        held.release.set()
        await chat.send("again")  # the app carries on
        assert chat.texts("reply") == ["Hello!"]
        assert chat.app.is_running

    held = Held(HELLO)
    drive(tmp_path, scenario, held)


def test_app_6_control_c_in_the_dialog_cancels_the_whole_task(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        (chat.work / "old.txt").write_text("bye")
        await chat.write("delete old.txt")
        await chat.press("enter")
        await until(lambda: isinstance(chat.app.screen, ApprovalScreen), chat)
        await chat.press("ctrl+c")
        await chat.settle()
        assert chat.trashed == []
        assert chat.texts("interrupted") == ["Interrupted"]

    drive(tmp_path, scenario, InOrder(tool_call_reply("delete_file", path="old.txt"), HELLO))


# APP 7: memory


def test_app_7_later_messages_see_the_earlier_ones_and_clear_forgets_them(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("my name is Ada")
        await chat.send("what is my name")
        assert "my name is Ada" in body_text(transport, 1)
        assert "Hello!" in body_text(transport, 1)
        await chat.send("/clear")
        assert [kind for kind, _ in chat.blocks()] == ["welcome"]
        await chat.send("who am I")
        assert "Ada" not in body_text(transport, 2)

    transport = FixtureTransport(reply=HELLO)
    drive(tmp_path, scenario, transport)


# APP 8: history


def test_app_8_up_and_down_walk_what_was_sent_and_return_to_the_draft(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("one")
        await chat.send("two")
        await chat.write("draft")
        await chat.press("up")
        assert chat.prompt.text == "two"
        await chat.press("up")
        assert chat.prompt.text == "one"
        await chat.press("down")
        assert chat.prompt.text == "two"
        await chat.press("down")
        assert chat.prompt.text == "draft"

    drive(tmp_path, scenario)


def test_app_8_in_a_message_of_several_lines_up_moves_the_cursor_before_it_walks_history(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("older")
        await chat.write("a\nb")
        await chat.press("up")
        assert chat.prompt.text == "a\nb"
        await chat.press("up")
        assert chat.prompt.text == "older"

    drive(tmp_path, scenario)


def test_app_8_history_is_still_there_in_the_next_session(tmp_path: Path) -> None:
    async def first(chat: Chat) -> None:
        await chat.send("remember me")

    async def second(chat: Chat) -> None:
        await chat.press("up")
        assert chat.prompt.text == "remember me"

    drive(tmp_path, first)
    drive(tmp_path, second)


# APP 9: slash commands


def test_app_9_typing_a_slash_opens_the_menu_and_more_letters_narrow_it(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        menu = chat.app.query_one("#menu", OptionList)
        assert not menu.display
        await chat.write("/")
        assert menu.display
        assert menu.option_count == len(COMMANDS)
        await chat.write("st")
        assert menu.option_count == 1
        assert "status" in str(menu.get_option_at_index(0).prompt)
        await chat.press("backspace", "backspace", "backspace")
        await chat.write("x")
        assert not menu.display

    drive(tmp_path, scenario)


def test_app_9_tab_completes_the_highlighted_command(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("/sta")
        await chat.press("tab")
        assert chat.prompt.text.startswith("/status")

    drive(tmp_path, scenario)


def test_app_9_enter_on_a_half_typed_command_runs_the_highlighted_one(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("/sta")
        await chat.press("enter")
        await chat.settle()
        assert any("openai:gpt-test" in text for text in chat.texts("notice"))

    drive(tmp_path, scenario)


def test_app_9_help_lists_the_commands_and_so_does_a_question_mark_on_an_empty_box(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("/help")
        (notice,) = chat.texts("notice")
        for name, _ in COMMANDS:
            assert f"/{name}" in notice
        await chat.send("/clear")
        await chat.press("question_mark")
        assert chat.prompt.text == ""
        assert "/status" in chat.texts("notice")[0]
        await chat.write("what?")
        assert chat.prompt.text == "what?"

    drive(tmp_path, scenario)


def test_app_9_status_tasks_audit_and_model_show_their_facts(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("/tasks")
        assert chat.texts("notice")[-1] == "no tasks yet"
        await chat.send("/audit")
        assert "no task" in chat.texts("notice")[-1]
        await chat.send("do the thing")
        await chat.send("/status")
        status = chat.texts("notice")[-1]
        assert "openai:gpt-test" in status
        assert str(chat.work) in status
        assert "1 this session" in status
        assert "environment" in status
        assert KEY not in status
        await chat.send("/tasks")
        assert "do the thing" in chat.texts("notice")[-1]
        await chat.send("/audit")
        assert "task_started" in chat.texts("notice")[-1]
        task_id = chat.texts("notice")[-2].split()[0]
        await chat.send(f"/audit {task_id}")
        assert "task_finished" in chat.texts("notice")[-1]
        await chat.send("/audit nonsense")
        assert chat.texts("notice")[-1] == "no task with that id"
        await chat.send("/model openai:gpt-test")
        assert "Already using openai:gpt-test" in chat.texts("notice")[-1]

    drive(tmp_path, scenario)


def test_app_9_an_unknown_command_is_named_and_a_path_is_sent_to_the_agent(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("/frobnicate")
        assert "/frobnicate" in chat.texts("notice")[-1]
        assert transport.sent == []
        await chat.send("/etc/passwd what is it")
        assert "/etc/passwd what is it" in body_text(transport, 0)

    transport = FixtureTransport(reply=HELLO)
    drive(tmp_path, scenario, transport)


@pytest.mark.parametrize("command", ["/exit", "/quit"])
def test_app_9_exit_and_quit_leave(command: str, tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write(command)
        await chat.press("enter")
        await until(lambda: not chat.app.is_running, chat)

    drive(tmp_path, scenario)


# APP 10: the keys that leave


def test_app_10_control_c_at_an_idle_prompt_clears_the_draft_and_twice_quickly_leaves(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("a draft")
        await chat.press("ctrl+c")
        assert chat.prompt.text == ""
        assert chat.app.is_running
        assert any("again" in text for text in chat.texts("notice"))
        chat.clock.now += 1.5
        await chat.press("ctrl+c")
        await until(lambda: not chat.app.is_running, chat)

    drive(tmp_path, scenario)


def test_app_10_a_second_control_c_after_two_seconds_does_not_leave(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.press("ctrl+c")
        assert len(chat.texts("notice")) == 1
        chat.clock.now += 2.5
        await chat.press("ctrl+c")
        await chat.pilot.pause(0.2)
        assert chat.app.is_running
        assert len(chat.texts("notice")) == 2  # asked again: the first press had timed out

    drive(tmp_path, scenario)


def test_app_10_control_d_on_an_empty_box_twice_quickly_leaves_but_not_when_slow(
    tmp_path: Path,
) -> None:
    async def slow(chat: Chat) -> None:
        await chat.press("ctrl+d")
        assert len(chat.texts("notice")) == 1
        chat.clock.now += 1.0
        await chat.press("ctrl+d")
        await chat.pilot.pause(0.2)
        assert chat.app.is_running
        assert len(chat.texts("notice")) == 2

    drive(tmp_path, slow)

    async def quick(chat: Chat) -> None:
        await chat.press("ctrl+d")
        chat.clock.now += 0.5
        await chat.press("ctrl+d")
        await until(lambda: not chat.app.is_running, chat)

    drive(tmp_path, quick)


def test_app_10_control_d_with_text_deletes_a_character_and_does_not_leave(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.write("abc")
        await chat.press("home", "ctrl+d", "ctrl+d")
        assert chat.prompt.text == "c"
        assert chat.app.is_running

    drive(tmp_path, scenario)


# APP 13: nothing a task does can break the app


def test_app_13_an_unexpected_error_in_a_task_is_one_red_line_and_the_app_carries_on(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("first")
        assert "stopped unexpectedly" in chat.texts("error")[0]
        assert chat.app.busy is False
        assert chat.text_of("#activity") == ""  # type: ignore[union-attr]
        await chat.send("second")
        assert chat.texts("reply") == ["Hello!"]

    drive(tmp_path, scenario, FailsOnce(HELLO))


def test_app_13_a_records_failure_is_one_red_line_and_nothing_ran(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        chat.runtime.tasks.close()
        await chat.send("hello")
        (error,) = chat.texts("error")
        assert "records" in error
        assert chat.app.busy is False
        assert chat.app.is_running

    transport = drive(tmp_path, scenario)
    assert transport.sent == []


# APP 14: /keys


def test_app_14_keys_saves_a_key_without_ever_drawing_it_or_putting_it_in_the_history(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("/keys")
        assert isinstance(chat.app.screen, KeyScreen)
        await chat.press("enter")  # the first provider in the list
        box = chat.app.screen.query_one(Input)
        assert box.password
        box.value = KEY
        assert KEY not in chat.screen_text()
        await chat.press("enter")
        assert not isinstance(chat.app.screen, KeyScreen)
        assert chat.keychain.items == {("agentos", "ANTHROPIC_API_KEY"): KEY}
        assert "next start" in chat.texts("notice")[-1]
        assert KEY not in chat.screen_text()
        assert all(KEY not in entry for entry in chat.history.entries)

    drive(tmp_path, scenario)


def test_app_14_a_wrong_key_shape_is_refused_up_to_three_times_and_nothing_is_saved(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("/keys")
        await chat.press("enter")
        for _ in range(2):
            chat.app.screen.query_one(Input).value = "short"
            await chat.press("enter")
            assert isinstance(chat.app.screen, KeyScreen)
        chat.app.screen.query_one(Input).value = "short"
        await chat.press("enter")
        assert not isinstance(chat.app.screen, KeyScreen)
        assert chat.keychain.items == {}
        assert "Nothing was saved" in chat.texts("notice")[-1]

    drive(tmp_path, scenario)


def test_app_14_escape_leaves_the_key_screen_and_saves_nothing(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("/keys")
        await chat.press("escape")
        assert not isinstance(chat.app.screen, KeyScreen)
        assert chat.keychain.items == {}

    drive(tmp_path, scenario)


def test_app_14_with_no_keychain_the_key_is_not_kept_and_the_screen_says_how_to_set_it(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("/keys")
        await chat.press("enter")
        chat.app.screen.query_one(Input).value = KEY
        await chat.press("enter")
        notice = chat.texts("notice")[-1]
        assert "no keychain" in notice.lower()
        assert "ANTHROPIC_API_KEY" in notice
        assert KEY not in notice

    drive(tmp_path, scenario, keychain=FakeKeychain(absent=True))


# APP 15: the window changes size


@pytest.mark.parametrize("size", [(50, 20), (80, 24), (237, 50)])
def test_app_15_every_part_stays_inside_the_window_at_any_width(
    size: tuple[int, int], tmp_path: Path
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("hello")
        width, height = size
        for selector in ("#welcome", "#hint-left", "#hint-right", "#activity"):
            widget = chat.app.query_one(selector)
            assert widget.region.right <= width, selector
        box = chat.app.query_one("#inputbox")
        assert box.region.width > 10
        assert box.region.right <= width
        assert box.region.bottom <= height
        assert chat.app.query_one("#hint-right").region.bottom <= height

    drive(tmp_path, scenario, size=size)


# APP 17: hiding characters in what you type


def test_app_17_hiding_characters_are_removed_on_send_and_the_notice_says_how_many(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("hi" + HIDING + " there" + NBSP + "x")
        assert HIDING not in body_text(transport, 0)
        assert "hi there x" in body_text(transport, 0)
        assert chat.texts("user") == ["> hi there x"]
        assert any("2" in text and "hid" in text for text in chat.texts("notice"))

    transport = FixtureTransport(reply=HELLO)
    drive(tmp_path, scenario, transport)


# LOG 6 and 8: the log in the chat


def test_log_6_slash_logs_shows_what_the_last_task_logged(tmp_path: Path) -> None:
    async def scenario(chat: Chat) -> None:
        await chat.send("/logs")
        assert chat.texts("notice")[-1] == "no task to show yet"
        await chat.send("do the thing")
        await chat.send("/logs")
        lines = chat.texts("notice")[-1].splitlines()
        assert [line.split()[3] for line in lines] == ["task", "agent_step", "model_call", "task"]

    drive(tmp_path, scenario)


def test_log_8_a_log_that_stops_working_is_said_once_and_the_chat_carries_on(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        assert chat.runtime.logs is not None
        chat.runtime.logs.handler.close()  # the log goes away under the running app
        await chat.send("first")
        await chat.send("second")
        said = [text for text in chat.texts("notice") if "log" in text.lower()]
        assert len(said) == 1
        assert chat.texts("reply") == ["Hello!", "Hello!"]
        assert chat.app.is_running

    drive(tmp_path, scenario)


def test_app_3_a_question_mark_typed_in_a_fast_burst_lands_where_it_was_typed(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        text = "what is 7 times 8? ok? yes"
        names = {" ": "space", "?": "question_mark"}
        for char in text:
            chat.app.post_message(events.Key(names.get(char, char), char))
        await chat.pilot.pause(0.5)
        assert chat.prompt.text == text
        assert chat.texts("notice") == []  # no help was shown: the box was not empty

    drive(tmp_path, scenario)


def test_app_9_a_question_mark_typed_first_in_a_burst_still_shows_the_help_and_the_rest_is_kept(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        names = {" ": "space", "?": "question_mark"}
        for char in "?abc":
            chat.app.post_message(events.Key(names.get(char, char), char))
        await chat.pilot.pause(0.5)
        assert chat.prompt.text == "abc"
        assert "/status" in chat.texts("notice")[0]

    drive(tmp_path, scenario)


def test_app_3_enter_at_the_end_of_a_fast_burst_sends_everything_typed_before_it(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        text = "what is 7 times 8? reply with only the number"
        names = {" ": "space", "?": "question_mark"}
        for char in text:
            chat.app.post_message(events.Key(names.get(char, char), char))
        chat.app.post_message(events.Key("enter", "\r"))
        await chat.pilot.pause(0.3)
        await chat.settle()
        assert chat.texts("user") == [f"> {text}"]
        assert chat.prompt.text == ""

    drive(tmp_path, scenario)


def test_app_3_a_new_line_key_in_a_fast_burst_lands_between_the_right_letters(
    tmp_path: Path,
) -> None:
    async def scenario(chat: Chat) -> None:
        for key, char in [("a", "a"), ("b", "b"), ("ctrl+j", "\n"), ("c", "c"), ("d", "d")]:
            chat.app.post_message(events.Key(key, char))
        await chat.pilot.pause(0.3)
        assert chat.prompt.text == "ab\ncd"

    drive(tmp_path, scenario)
