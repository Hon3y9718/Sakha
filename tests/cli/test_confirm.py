"""Acceptance tests for the confirm screen (docs/PLAN.md, NET 8)."""

import asyncio
from collections.abc import Awaitable, Callable

from textual import events
from textual.app import App, ComposeResult
from textual.pilot import Pilot
from textual.widgets import OptionList, Static

from agentos.cli.approval import POINTER
from agentos.cli.confirm import ConfirmScreen

RLO = chr(0x202E)


class Host(App[None]):
    """A bare app for the screen to sit on, in the terminal's own colours like the real one."""

    def __init__(self) -> None:
        super().__init__(ansi_color=True)
        self.answers: list[bool] = []

    def got(self, result: bool | None) -> None:
        if result is not None:
            self.answers.append(result)

    def compose(self) -> ComposeResult:
        yield Static("the chat")


def shown(app: App[None], selector: str) -> str:
    return str(app.screen.query_one(selector, Static).render())


def run(
    scenario: Callable[[Host, Pilot[None]], Awaitable[None]],
    title: str = "Allow this address for good?",
    question: str = "Add example.com:443 to allowed_domains in config.toml?",
) -> list[bool]:
    async def go() -> list[bool]:
        app = Host()
        async with app.run_test(size=(100, 30)) as pilot:
            app.push_screen(ConfirmScreen(title, question), app.got)
            await pilot.pause(0.2)
            await scenario(app, pilot)
            await pilot.pause(0.2)
            return app.answers

    return asyncio.run(go())


async def nothing(app: Host, pilot: Pilot[None]) -> None:
    assert isinstance(app.screen, ConfirmScreen)


def test_net_8_the_screen_shows_what_it_asks_and_both_choices_with_the_pointer_on_no() -> None:
    async def scenario(app: Host, pilot: Pilot[None]) -> None:
        assert shown(app, "#title") == "Allow this address for good?"
        assert shown(app, "#question") == "Add example.com:443 to allowed_domains in config.toml?"
        choices = app.screen.query_one("#choices", OptionList)
        labels = [str(choices.get_option_at_index(i).prompt) for i in range(2)]
        assert "1. Yes" in labels[0]
        assert "2. No" in labels[1]
        assert POINTER not in labels[0]
        assert POINTER in labels[1]
        assert choices.highlighted == 1
        await pilot.press("escape")

    assert run(scenario) == [False]


def test_net_8_one_and_y_say_yes_in_any_case() -> None:
    for key in ("1", "y", "Y"):

        async def scenario(app: Host, pilot: Pilot[None], key: str = key) -> None:
            await pilot.press(key)

        assert run(scenario) == [True], key


def test_net_8_two_n_and_escape_say_no() -> None:
    for key in ("2", "n", "N", "escape", "ctrl+c"):

        async def scenario(app: Host, pilot: Pilot[None], key: str = key) -> None:
            await pilot.press(key)

        assert run(scenario) == [False], key


def test_net_8_enter_alone_never_says_yes() -> None:
    async def scenario(app: Host, pilot: Pilot[None]) -> None:
        await pilot.press("enter")

    assert run(scenario) == [False]


def test_net_8_enter_says_yes_only_after_the_user_moved_the_pointer_there_themselves() -> None:
    async def scenario(app: Host, pilot: Pilot[None]) -> None:
        await pilot.press("up")
        assert app.screen.query_one("#choices", OptionList).highlighted == 0
        await pilot.press("enter")

    assert run(scenario) == [True]


def test_net_8_a_paste_and_other_keys_are_never_an_answer() -> None:
    async def scenario(app: Host, pilot: Pilot[None]) -> None:
        app.post_message(events.Paste("1\ny\n"))
        await pilot.press("x", "space", "tab")
        await pilot.pause(0.1)
        assert isinstance(app.screen, ConfirmScreen)
        assert app.answers == []
        await pilot.press("n")

    assert run(scenario) == [False]


def test_net_8_hiding_characters_and_markup_in_the_text_are_shown_inert() -> None:
    async def scenario(app: Host, pilot: Pilot[None]) -> None:
        question = shown(app, "#question")
        assert RLO not in question
        assert "\\u{202E}" in question
        assert "[bold red]x[/bold red]" in question
        await pilot.press("n")

    run(scenario, question=f"Add a{RLO}b [bold red]x[/bold red] to the list?")
