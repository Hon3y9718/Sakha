"""Acceptance tests for the onboarding questions on a screen (docs/PLAN.md, ONBS 1 to 8)."""

import asyncio
import dataclasses
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from textual.app import App
from textual.pilot import Pilot
from textual.widgets import Input, OptionList, Static

from agentos.cli.onboardingscreen import (
    ConfirmApp,
    KeyApp,
    ProviderApp,
    ScreenPrompts,
    use_screen,
)
from agentos.cli.startup import start_up
from agentos.core.models import DEFAULT_MODEL, Provider
from tests.support.keychain import FakeKeychain
from tests.support.screens import ScriptedKeys
from tests.support.terminal import KEY, Terminal

PROVIDERS = list(Provider)
HEADING = "Which provider will you use?"
TERMINAL = {"TERM": "xterm-256color"}


def drive[T](app: ProviderApp | ConfirmApp | KeyApp, scenario: Callable[..., Awaitable[T]]) -> T:
    async def run() -> T:
        async with app.run_test(size=(100, 30)) as pilot:
            return await scenario(app, pilot)

    return asyncio.run(run())


def text_on(app: ProviderApp | ConfirmApp | KeyApp) -> str:
    return " ".join(str(w.render()) for w in app.query(Static))


# ONBS 1


def test_onbs_1_enter_alone_takes_the_default_provider() -> None:
    app = ProviderApp(HEADING, PROVIDERS, DEFAULT_MODEL.provider)

    async def scenario(app: ProviderApp, pilot: Pilot[str | None]) -> None:
        assert app.query_one(OptionList).highlighted == PROVIDERS.index(DEFAULT_MODEL.provider)
        await pilot.press("enter")

    drive(app, scenario)
    assert app.return_value == DEFAULT_MODEL.provider.value


def test_onbs_1_arrow_keys_move_and_enter_picks() -> None:
    app = ProviderApp(HEADING, PROVIDERS, PROVIDERS[0])

    async def scenario(app: ProviderApp, pilot: Pilot[str | None]) -> None:
        await pilot.press("down", "down", "enter")

    drive(app, scenario)
    assert app.return_value == PROVIDERS[2].value


def test_onbs_1_a_mouse_click_picks_a_provider() -> None:
    app = ProviderApp(HEADING, PROVIDERS, PROVIDERS[0])

    async def scenario(app: ProviderApp, pilot: Pilot[str | None]) -> None:
        await pilot.click(OptionList, offset=(2, 1))

    drive(app, scenario)
    assert app.return_value == PROVIDERS[1].value


# ONBS 2


def test_onbs_2_the_key_is_typed_into_a_hidden_field_and_never_drawn() -> None:
    app = KeyApp("Paste the key")
    seen: list[str] = []

    async def scenario(app: KeyApp, pilot: Pilot[str | None]) -> None:
        await pilot.press(*KEY)
        box = app.query_one(Input)
        assert box.password
        seen.append(text_on(app) + app.export_screenshot())
        await pilot.press("enter")

    drive(app, scenario)
    assert app.return_value == KEY
    assert KEY not in seen[0]
    assert KEY[:12] not in seen[0]


def test_onbs_2_the_screen_forgets_the_key_once_it_is_taken() -> None:
    app = KeyApp("Paste the key")

    async def scenario(app: KeyApp, pilot: Pilot[str | None]) -> str:
        await pilot.press(*KEY, "enter")
        return app.query_one(Input).value

    assert drive(app, scenario) == ""


def test_onbs_2_enter_with_no_key_is_the_empty_answer_that_means_another_provider() -> None:
    app = KeyApp("Paste the key")

    async def scenario(app: KeyApp, pilot: Pilot[str | None]) -> None:
        await pilot.press("enter")

    drive(app, scenario)
    assert app.return_value == ""


# ONBS 3


@pytest.mark.parametrize(
    ("keys", "answer"),
    [
        (["1"], "yes"),
        (["y"], "yes"),
        (["2"], "no"),
        (["n"], "no"),
        (["3"], "skip"),
        (["s"], "skip"),
        (["enter"], "no"),  # Enter alone never saves a key
        (["up", "enter"], "yes"),
        (["down", "enter"], "skip"),
    ],
)
def test_onbs_3_the_confirm_choices_work_by_key(keys: list[str], answer: str) -> None:
    app = ConfirmApp("Save the key?")

    async def scenario(app: ConfirmApp, pilot: Pilot[str | None]) -> None:
        await pilot.press(*keys)

    drive(app, scenario)
    assert app.return_value == answer


def test_onbs_3_a_click_on_a_choice_answers_it() -> None:
    app = ConfirmApp("Save the key?")

    async def scenario(app: ConfirmApp, pilot: Pilot[str | None]) -> None:
        await pilot.click(OptionList, offset=(2, 2))

    drive(app, scenario)
    assert app.return_value == "skip"


@pytest.mark.parametrize("key", ["escape", "ctrl+c"])
@pytest.mark.parametrize(
    "make",
    [
        lambda: ProviderApp(HEADING, PROVIDERS, PROVIDERS[0]),
        lambda: ConfirmApp("Go?"),
        lambda: KeyApp("Key"),
    ],
)
def test_onbs_3_escape_or_ctrl_c_gives_no_answer(
    make: Callable[[], ProviderApp | ConfirmApp | KeyApp], key: str
) -> None:
    app = make()

    async def scenario(app: ProviderApp, pilot: Pilot[str | None]) -> None:
        await pilot.press(key)

    drive(app, scenario)
    assert app.return_value is None


def test_onbs_3_escape_ends_the_setup_with_no_key_saved(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    screen_env(term, ScreenPrompts(ScriptedKeys(["enter"], ["escape"])))
    with pytest.raises(KeyboardInterrupt):
        term.run("setup")
    assert term.keychain.items == {}


# ONBS 4

ALL_ON = {"TERM": "xterm-256color"}


@pytest.mark.parametrize(
    ("environ", "stdin", "stdout", "expected"),
    [
        (ALL_ON, True, True, True),
        (ALL_ON, False, True, False),
        (ALL_ON, True, False, False),
        ({}, True, True, False),
        ({"TERM": ""}, True, True, False),
        ({"TERM": "dumb"}, True, True, False),
        ({**ALL_ON, "NO_COLOR": "1"}, True, True, False),
        ({**ALL_ON, "CI": "true"}, True, True, False),
        ({**ALL_ON, "NO_COLOR": ""}, True, True, True),
    ],
)
def test_onbs_4_the_screen_is_used_only_on_a_full_terminal(
    environ: dict[str, str], stdin: bool, stdout: bool, expected: bool
) -> None:
    assert use_screen(environ, stdin, stdout) is expected


# helpers for 5 to 8


def screen_env(term: Terminal, prompts: ScreenPrompts) -> Terminal:
    def refuse(prompt: str) -> str:
        raise AssertionError(f"the plain prompt ran: {prompt}")

    term.env = lambda env=term.env: dataclasses.replace(  # type: ignore[method-assign]
        env(), ask=refuse, ask_secret=refuse, prompts=prompts
    )
    return term


def saved(term: Terminal) -> tuple[str, dict[tuple[str, str], str]]:
    return (term.agentos / "config.toml").read_text(), dict(term.keychain.items)


# ONBS 5


def test_onbs_5_the_key_reaches_only_the_keychain(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    term.keychain = FakeKeychain(error=RuntimeError(f"keychain echoes {KEY}"))
    screen_env(term, ScreenPrompts(ScriptedKeys(["enter"], ["y"], [*KEY, "enter"])))
    term.run("setup")
    assert KEY not in term.printed
    for path in term.agentos.iterdir():
        if path.is_file():
            assert KEY.encode() not in path.read_bytes()


def test_onbs_5_a_saved_key_is_only_in_the_keychain(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    screen_env(term, ScreenPrompts(ScriptedKeys(["enter"], ["y"], [*KEY, "enter"])))
    assert term.run("setup") == 0
    assert KEY in term.keychain.items.values()
    assert KEY not in term.printed
    for path in term.agentos.iterdir():
        if path.is_file():
            assert KEY.encode() not in path.read_bytes()


# ONBS 6


def test_onbs_6_names_shown_on_the_screen_have_no_control_characters() -> None:
    nasty = "own\x1b[31m\x07\nprovider"
    for app in (
        ProviderApp(nasty, PROVIDERS, PROVIDERS[0]),
        ConfirmApp(nasty),
        KeyApp(nasty),
    ):

        async def scenario(app: ProviderApp, pilot: Pilot[str | None]) -> None:
            words = text_on(app)
            assert "\x1b" not in words
            assert "\x07" not in words
            assert "own" in words

        drive(app, scenario)


# ONBS 7


def plain_run(tmp_path: Path, *answers: str) -> tuple[str, dict[tuple[str, str], str]]:
    term = Terminal(tmp_path, *answers)
    assert term.run("setup") == 0
    return saved(term)


def screen_run(tmp_path: Path, *screens: list[str]) -> tuple[str, dict[tuple[str, str], str]]:
    term = Terminal(tmp_path)
    script = ScriptedKeys(*screens)
    screen_env(term, ScreenPrompts(script))
    assert term.run("setup") == 0
    return saved(term)


def test_onbs_7_a_scripted_run_gives_the_same_config_and_keychain_as_the_plain_path(
    tmp_path: Path,
) -> None:
    plain = plain_run(tmp_path / "plain", "openai", "y", KEY)
    screen = screen_run(tmp_path / "screen", ["enter"], ["y"], [*KEY, "enter"])
    assert screen == plain


def test_onbs_7_skipping_a_provider_goes_back_to_the_list_like_the_plain_path(
    tmp_path: Path,
) -> None:
    other = Provider.GEMINI
    plain = plain_run(tmp_path / "plain", "openai", "y", "", other.value, KEY)
    steps = PROVIDERS.index(other) - PROVIDERS.index(DEFAULT_MODEL.provider)
    downs = ["down" if steps > 0 else "up"] * abs(steps)
    screen = screen_run(tmp_path / "screen", ["enter"], ["s"], [*downs, "enter"], [*KEY, "enter"])
    assert screen == plain
    assert other.value in screen[0]


def test_onbs_7_the_questions_come_in_the_same_order_as_the_plain_path(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    script = ScriptedKeys(["enter"], ["y"], [*KEY, "enter"])
    screen_env(term, ScreenPrompts(script))
    term.run("setup")
    assert script.opened == ["ProviderApp", "ConfirmApp", "KeyApp"]


# ONBS 8


def test_onbs_8_the_first_run_asks_on_the_screen_then_goes_on(tmp_path: Path) -> None:
    term = Terminal(tmp_path)
    script = ScriptedKeys(["enter"], ["y"], [*KEY, "enter"])
    screen_env(term, ScreenPrompts(script))
    started = start_up(term.env())
    assert script.opened == ["ProviderApp", "ConfirmApp", "KeyApp"]
    assert started.key is not None
    assert started.key.reveal() == KEY


# The answers of the screens become the same answers the plain prompts give (ONBS 3, 7)


def scripted(*answers: str | None) -> tuple[ScreenPrompts, list[str]]:
    asked: list[str] = []
    remaining = list(answers)

    def run(app: App[str | None]) -> str | None:
        asked.append(type(app).__name__)
        return remaining.pop(0)

    return ScreenPrompts(run), asked


@pytest.mark.parametrize(("answer", "said"), [("yes", True), ("no", False), ("skip", True)])
def test_onbs_3_the_confirm_answers_yes_for_yes_and_skip_and_no_for_no(
    answer: str, said: bool
) -> None:
    prompts, _ = scripted(answer)
    assert prompts.confirm("Save it?") is said


def test_onbs_3_skip_answers_the_next_key_question_empty_without_asking_and_only_once() -> None:
    prompts, asked = scripted("skip", KEY)
    prompts.confirm("Save it?")
    assert prompts.secret("Key: ") == ""
    assert asked == ["ConfirmApp"]
    assert prompts.secret("Key: ") == KEY
    assert asked == ["ConfirmApp", "KeyApp"]


def test_onbs_3_a_key_question_with_no_skip_asks_the_screen() -> None:
    prompts, asked = scripted(KEY)
    assert prompts.secret("Key: ") == KEY
    assert asked == ["KeyApp"]


def ask_confirm(prompts: ScreenPrompts) -> object:
    return prompts.confirm("Save it?")


def ask_secret(prompts: ScreenPrompts) -> object:
    return prompts.secret("Key: ")


def ask_provider(prompts: ScreenPrompts) -> object:
    return prompts.provider("Which?", PROVIDERS, PROVIDERS[0])


@pytest.mark.parametrize("ask", [ask_confirm, ask_secret, ask_provider])
def test_onbs_3_a_cancelled_question_ends_the_run_with_nothing_answered(
    ask: Callable[[ScreenPrompts], object],
) -> None:
    prompts, _ = scripted(None)
    with pytest.raises(KeyboardInterrupt):
        ask(prompts)
