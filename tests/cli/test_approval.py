"""Acceptance tests for the approval dialog and approver (docs/PLAN.md, APR 4-9)."""

import asyncio
import uuid
from collections.abc import Awaitable, Callable

import pytest
from textual import events
from textual.app import App, ComposeResult
from textual.widgets import Input, OptionList, Static

from agentos.cli.approval import ApprovalScreen, TerminalApprover
from agentos.core.approval import ApprovalAnswer, ApprovalDecision, ApprovalRequest, UserChannel
from agentos.core.ids import TaskId, UserId

RLO = chr(0x202E)


class Host(App[None]):
    """A bare app for the dialog to sit on, in the terminal's own colours like the real one."""

    def __init__(self) -> None:
        super().__init__(ansi_color=True)

    def compose(self) -> ComposeResult:
        yield Static("the chat")


def make_request(
    summary: str = "run in /Users/me/work: ls",
    *,
    tool: str = "shell",
    agent: str = "main",
    reason: str = "runs a shell command",
) -> ApprovalRequest:
    return ApprovalRequest(uuid.uuid7(), TaskId.new(), UserId.local(), tool, summary, reason, agent)


def shown(app: App[None], selector: str) -> str:
    return str(app.screen.query_one(selector, Static).render())


async def with_dialog(
    scenario: Callable[[App[None], object, asyncio.Task[ApprovalDecision]], Awaitable[None]],
    request: ApprovalRequest | None = None,
    size: tuple[int, int] = (100, 40),
) -> None:
    app = Host()
    approver = TerminalApprover(app)
    async with app.run_test(size=size) as pilot:
        task = asyncio.create_task(approver.request(request or make_request()))
        await pilot.pause(0.3)
        await scenario(app, pilot, task)


def run(scenario: Callable[..., Awaitable[None]], **kwargs: object) -> None:
    asyncio.run(with_dialog(scenario, **kwargs))  # type: ignore[arg-type]


# APR 4: what the dialog shows


def test_apr_4_the_dialog_shows_the_tool_agent_escaped_action_reason_and_choices() -> None:
    request = make_request(
        f"run in /w: ls\nrm -rf ~ {RLO} [bold red]x[/bold red]",
        tool="shell",
        agent="inbox",
        reason="runs a shell command",
    )

    async def scenario(app: App[None], pilot: object, task: asyncio.Task[ApprovalDecision]) -> None:
        assert isinstance(app.screen, ApprovalScreen)
        assert shown(app, "#title") == "shell"
        assert "inbox wants to:" in str(app.screen.query(Static)[1].render())
        action = shown(app, "#action")
        assert action == "run in /w: ls\\nrm -rf ~ \\u{202E} [bold red]x[/bold red]"
        assert RLO not in action
        assert "Why it asks: runs a shell command" in str(app.screen.query(Static)[3].render())
        assert shown(app, "#question") == "Do you want to proceed?"
        choices = app.screen.query_one("#choices", OptionList)
        assert choices.highlighted == 1
        assert str(choices.get_option("no").prompt).startswith(
            "\N{HEAVY RIGHT-POINTING ANGLE QUOTATION MARK ORNAMENT} 2."
        )
        assert str(choices.get_option("yes").prompt) == "  1. Yes"
        task.cancel()

    run(scenario, request=request)


def test_apr_4_a_ten_kilobyte_command_is_shown_in_full_and_the_dialog_scrolls() -> None:
    summary = "echo " + "abcdefghij" * 1000

    async def scenario(app: App[None], pilot: object, task: asyncio.Task[ApprovalDecision]) -> None:
        assert shown(app, "#action") == summary
        scroll = app.screen.query_one("#action-scroll")
        assert scroll.max_scroll_y > 0
        await press_all(pilot, ["pagedown"])
        assert scroll.scroll_y > 0
        await press_all(pilot, ["pageup"])
        assert scroll.scroll_y == 0
        task.cancel()

    run(scenario, request=make_request(summary), size=(100, 24))


# APR 5: the keys


async def press_all(pilot: object, keys: list[str]) -> None:
    for key in keys:
        await pilot.press(key)  # type: ignore[attr-defined]
        await pilot.pause(0.03)  # type: ignore[attr-defined]


def decide(keys: list[str], comment: str = "") -> tuple[ApprovalAnswer, str | None]:
    result: list[ApprovalDecision] = []

    async def scenario(app: App[None], pilot: object, task: asyncio.Task[ApprovalDecision]) -> None:
        head = [k for k in keys if k != "<comment>"]
        for key in keys:
            if key == "<comment>":
                await pilot.press(*comment)  # type: ignore[attr-defined]
                await pilot.pause(0.05)  # type: ignore[attr-defined]
            else:
                await press_all(pilot, [key])
        del head
        result.append(await asyncio.wait_for(task, 5))

    run(scenario)
    return result[0].answer, result[0].comment


@pytest.mark.parametrize(
    ("keys", "comment", "expected"),
    [
        (["1"], "", (ApprovalAnswer.APPROVED, None)),
        (["y"], "", (ApprovalAnswer.APPROVED, None)),
        (["Y"], "", (ApprovalAnswer.APPROVED, None)),
        (["escape"], "", (ApprovalAnswer.DENIED, None)),
        (["ctrl+c"], "", (ApprovalAnswer.CANCELLED, None)),
        (["2", "enter"], "", (ApprovalAnswer.DENIED, None)),
        (["n", "enter"], "", (ApprovalAnswer.DENIED, None)),
        (
            ["2", "<comment>", "enter"],
            "use the other folder",
            (ApprovalAnswer.DENIED, "use the other folder"),
        ),
        (
            ["n", "<comment>", "enter"],
            "  spaces around  ",
            (ApprovalAnswer.DENIED, "spaces around"),
        ),
        (["2", "<comment>", "escape"], "never mind", (ApprovalAnswer.DENIED, None)),
        (["enter", "enter"], "", (ApprovalAnswer.DENIED, None)),
        (["up", "enter"], "", (ApprovalAnswer.APPROVED, None)),
        (["up", "down", "enter", "enter"], "", (ApprovalAnswer.DENIED, None)),
        (["down", "enter"], "", (ApprovalAnswer.APPROVED, None)),  # the pointer wraps round
        (["down", "up", "enter", "enter"], "", (ApprovalAnswer.DENIED, None)),
    ],
)
def test_apr_5_each_key_gives_its_answer(
    keys: list[str], comment: str, expected: tuple[ApprovalAnswer, str | None]
) -> None:
    assert decide(keys, comment) == expected


def test_apr_5_the_comment_box_takes_at_most_500_characters_typed_or_pasted() -> None:
    async def scenario(app: App[None], pilot: object, task: asyncio.Task[ApprovalDecision]) -> None:
        await press_all(pilot, ["2"])
        app.post_message(events.Paste("x" * 520))
        await pilot.pause(0.2)  # type: ignore[attr-defined]
        await press_all(pilot, ["enter"])
        decision = await asyncio.wait_for(task, 5)
        assert decision.answer is ApprovalAnswer.DENIED
        assert decision.comment == "x" * 500

    run(scenario)


@pytest.mark.parametrize(
    "key", ["x", "space", "a", "tab", "left", "right", "ctrl+d", "f1", "3", "0"]
)
def test_apr_5_any_other_key_does_nothing(key: str) -> None:
    async def scenario(app: App[None], pilot: object, task: asyncio.Task[ApprovalDecision]) -> None:
        await press_all(pilot, [key])
        assert not task.done()
        assert isinstance(app.screen, ApprovalScreen)
        await press_all(pilot, ["escape"])
        assert (await asyncio.wait_for(task, 5)).answer is ApprovalAnswer.DENIED

    run(scenario)


# APR 6: only the user's own key presses and mouse presses answer


def test_apr_6_a_highlight_that_lands_on_yes_without_the_user_never_approves() -> None:
    async def scenario(app: App[None], pilot: object, task: asyncio.Task[ApprovalDecision]) -> None:
        app.screen.query_one("#choices", OptionList).highlighted = 0
        await press_all(pilot, ["enter"])
        assert not task.done()
        assert app.screen.query_one("#why", Input).display
        await press_all(pilot, ["enter"])
        assert (await asyncio.wait_for(task, 5)) == ApprovalDecision(
            ApprovalAnswer.DENIED, task.result().user, UserChannel.CLI, None
        )

    run(scenario)


@pytest.mark.parametrize("text", ["y", "1", "yes\n", "approve"])
def test_apr_6_pasted_text_never_answers(text: str) -> None:
    async def scenario(app: App[None], pilot: object, task: asyncio.Task[ApprovalDecision]) -> None:
        app.post_message(events.Paste(text))
        await pilot.pause(0.2)  # type: ignore[attr-defined]
        assert not task.done()
        task.cancel()

    run(scenario)


def test_apr_6_a_click_elsewhere_does_nothing_and_a_pointer_resting_on_yes_does_not_arm_enter() -> (
    None
):
    async def scenario(app: App[None], pilot: object, task: asyncio.Task[ApprovalDecision]) -> None:
        await pilot.click("#title")  # type: ignore[attr-defined]
        await pilot.click("#action")  # type: ignore[attr-defined]
        await pilot.hover("#choices", offset=(3, 0))  # type: ignore[attr-defined]
        await pilot.pause(0.1)  # type: ignore[attr-defined]
        assert not task.done()
        await press_all(pilot, ["enter", "enter"])
        assert (await asyncio.wait_for(task, 5)).answer is ApprovalAnswer.DENIED

    run(scenario)


def test_apr_6_clicking_yes_with_the_mouse_approves() -> None:
    async def scenario(app: App[None], pilot: object, task: asyncio.Task[ApprovalDecision]) -> None:
        await pilot.click("#choices", offset=(3, 0))  # type: ignore[attr-defined]
        assert (await asyncio.wait_for(task, 5)).answer is ApprovalAnswer.APPROVED

    run(scenario)


# APR 8: several requests, one at a time


def test_apr_8_requests_are_shown_one_at_a_time_in_order_with_a_count_of_those_waiting() -> None:
    async def scenario() -> None:
        app = Host()
        approver = TerminalApprover(app)
        async with app.run_test(size=(100, 40)) as pilot:
            first = asyncio.create_task(approver.request(make_request("first action", agent="a")))
            await pilot.pause(0.2)
            second = asyncio.create_task(approver.request(make_request("second action", agent="b")))
            third = asyncio.create_task(approver.request(make_request("third action", agent="c")))
            await pilot.pause(0.2)
            assert shown(app, "#action") == "first action"
            assert shown(app, "#waiting") == "2 more waiting"
            await press_all(pilot, ["1"])
            assert (await asyncio.wait_for(first, 5)).answer is ApprovalAnswer.APPROVED
            await pilot.pause(0.2)
            assert shown(app, "#action") == "second action"
            assert shown(app, "#waiting") == "1 more waiting"
            await press_all(pilot, ["escape"])
            await pilot.pause(0.2)
            assert shown(app, "#action") == "third action"
            assert not app.screen.query_one("#waiting").display
            await press_all(pilot, ["ctrl+c"])
            assert (await asyncio.wait_for(second, 5)).answer is ApprovalAnswer.DENIED
            assert (await asyncio.wait_for(third, 5)).answer is ApprovalAnswer.CANCELLED

    asyncio.run(scenario())


def test_apr_8_a_waiting_request_that_is_cancelled_is_dropped_and_its_dialog_never_shows() -> None:
    async def scenario() -> None:
        app = Host()
        approver = TerminalApprover(app)
        async with app.run_test(size=(100, 40)) as pilot:
            first = asyncio.create_task(approver.request(make_request("first action")))
            await pilot.pause(0.2)
            dropped = asyncio.create_task(approver.request(make_request("dropped action")))
            last = asyncio.create_task(approver.request(make_request("last action")))
            await pilot.pause(0.2)
            dropped.cancel()
            await pilot.pause(0.1)
            assert shown(app, "#waiting") == "1 more waiting"
            await press_all(pilot, ["1"])
            await asyncio.wait_for(first, 5)
            await pilot.pause(0.2)
            assert shown(app, "#action") == "last action"
            await press_all(pilot, ["1"])
            assert (await asyncio.wait_for(last, 5)).answer is ApprovalAnswer.APPROVED
            with pytest.raises(asyncio.CancelledError):
                await dropped

    asyncio.run(scenario())


def test_apr_8_a_request_cancelled_while_its_dialog_is_up_closes_the_dialog() -> None:
    async def scenario(app: App[None], pilot: object, task: asyncio.Task[ApprovalDecision]) -> None:
        assert isinstance(app.screen, ApprovalScreen)
        task.cancel()
        await pilot.pause(0.3)  # type: ignore[attr-defined]
        assert not isinstance(app.screen, ApprovalScreen)

    run(scenario)


# APR 9: no app, no terminal


def test_apr_9_with_no_running_app_the_answer_is_no_approver_at_once() -> None:
    approver = TerminalApprover(Host())
    request = make_request()
    decision = asyncio.run(asyncio.wait_for(approver.request(request), 2))
    assert decision == ApprovalDecision(ApprovalAnswer.NO_APPROVER, request.user, UserChannel.CLI)
    assert approver.channel is UserChannel.CLI


def test_apr_9_a_decision_names_the_user_who_was_asked() -> None:
    result: list[ApprovalDecision] = []

    async def scenario(app: App[None], pilot: object, task: asyncio.Task[ApprovalDecision]) -> None:
        await press_all(pilot, ["1"])
        result.append(await asyncio.wait_for(task, 5))

    request = make_request()
    run(scenario, request=request)
    assert result[0].user == request.user
    assert result[0].channel is UserChannel.CLI
