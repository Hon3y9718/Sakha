"""Tests for the rules on what the agent may do on the user's Mac (HANDS 3 to 9)."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import cast

from hypothesis import given
from hypothesis import strategies as st

from agentos.core.hands import (
    NEVER_ALLOWED,
    Action,
    Click,
    Element,
    GetWindowState,
    LaunchApp,
    ListApps,
    PressKey,
    Scroll,
    ScrollDirection,
    TypeText,
    WindowState,
    approval_text,
    assess,
    check_still_front,
    outline,
)
from agentos.core.secrets import REDACTED, Redactor, Secret
from agentos.core.task import Channel, Origin, UserCommand
from agentos.core.tools import Refused, Risk, Risky, Safe

MAIL = "com.apple.mail"
USER = UserCommand(Channel.CLI)
SECRET = "hunter2-very-secret"
REDACTOR = Redactor([Secret(SECRET)])
NO_SECRETS = Redactor([])
HIDDEN = {"Cc", "Cf", "Zl", "Zp"}


@dataclass(frozen=True)
class FakeStandingOrder:
    name: str


STANDING = cast("Origin", FakeStandingOrder("daily"))


def el(
    ref: str = "e1",
    role: str = "AXButton",
    label: str = "OK",
    value: str = "",
    depth: int = 0,
    secure: bool = False,
) -> Element:
    return Element(ref=ref, role=role, label=label, value=value, depth=depth, secure=secure)


def state(*elements: Element, bundle: str = MAIL, title: str = "Inbox") -> WindowState:
    return WindowState(bundle_id=bundle, title=title, elements=elements)


def judge(
    action: Action,
    window: WindowState | None,
    *,
    origin: Origin = USER,
    allowed: frozenset[str] = frozenset({MAIL}),
) -> Risk:
    return assess(action, allowed=allowed, state=window, origin=origin, redactor=REDACTOR)


# HANDS 3: apps


def test_hands_3_app_not_in_allowed_set_is_refused_with_its_name() -> None:
    result = judge(GetWindowState("com.other.app"), None)
    assert isinstance(result, Refused)
    assert "com.other.app" in result.reason


def test_hands_3_reason_escapes_the_app_name() -> None:
    result = judge(GetWindowState("evil\x1b[2J"), None)
    assert isinstance(result, Refused)
    assert "\x1b" not in result.reason


def test_hands_3_never_allowed_list_has_the_agreed_apps() -> None:
    assert {
        "com.apple.Terminal",
        "com.googlecode.iterm2",
        "dev.warp.Warp-Stable",
        "com.mitchellh.ghostty",
        "net.kovidgoyal.kitty",
        "io.alacritty",
        "com.github.wez.wezterm",
        "com.apple.ScriptEditor2",
        "com.apple.Automator",
        "com.apple.shortcuts",
        "com.apple.keychainaccess",
        "com.apple.Passwords",
        "com.1password.1password",
        "com.agilebits.onepassword7",
        "com.bitwarden.desktop",
        "org.keepassxc.keepassxc",
        "com.apple.systempreferences",
    } == NEVER_ALLOWED


@given(st.sampled_from(sorted(NEVER_ALLOWED)), st.data())
def test_hands_3_never_allowed_app_is_refused_even_if_allowed_in_any_case(
    app: str, data: st.DataObject
) -> None:
    cased = "".join(data.draw(st.sampled_from([c.upper(), c.lower()])) for c in app)
    window = state(el(), bundle=cased)
    for action in (GetWindowState(cased), LaunchApp(cased), Click(cased, "e1")):
        assert isinstance(judge(action, window, allowed=frozenset({app, cased})), Refused)


def test_hands_3_allowed_app_matches_in_any_letter_case() -> None:
    assert isinstance(judge(GetWindowState("COM.APPLE.MAIL"), None), Safe)


# HANDS 5: which actions ask


def test_hands_5_list_apps_get_state_and_scroll_are_safe_in_allowed_apps() -> None:
    window = state(el())
    assert isinstance(judge(ListApps(), None), Safe)
    assert isinstance(judge(GetWindowState(MAIL), None), Safe)
    assert isinstance(judge(Scroll(MAIL, "e1", ScrollDirection.DOWN, 3), window), Safe)


def test_hands_5_click_type_key_and_launch_always_ask() -> None:
    window = state(el(), el("e2", "AXTextField", "Name"))
    for action in (
        Click(MAIL, "e1"),
        TypeText(MAIL, "e2", "hello"),
        PressKey(MAIL, "cmd+n"),
        LaunchApp(MAIL),
    ):
        assert isinstance(judge(action, window), Risky)


def test_hands_5_scroll_in_a_not_allowed_app_is_refused() -> None:
    action = Scroll("com.other", "e1", ScrollDirection.UP, 1)
    assert isinstance(judge(action, state(el(), bundle="com.other")), Refused)


@given(
    app=st.text(),
    role=st.text(),
    label=st.text(),
    title=st.text(),
    text=st.text(),
    keys=st.text(),
)
def test_hands_5_no_input_makes_a_state_changing_action_safe(
    app: str, role: str, label: str, title: str, text: str, keys: str
) -> None:
    window = state(el("e1", role, label), bundle=app, title=title)
    for action in (
        Click(app, "e1"),
        TypeText(app, "e1", text),
        PressKey(app, keys),
        LaunchApp(app),
    ):
        allowed_sets: list[frozenset[str]] = [frozenset({app}), frozenset(), frozenset({MAIL})]
        for allowed in allowed_sets:
            for origin in (USER, STANDING):
                assert not isinstance(judge(action, window, origin=origin, allowed=allowed), Safe)


# HANDS 6: flagged


def test_hands_6_flagged_word_in_label_is_marked() -> None:
    result = judge(Click(MAIL, "e1"), state(el(label="Send now")))
    assert isinstance(result, Risky)
    assert "flagged" in result.reason
    assert "'send'" in result.reason


def test_hands_6_flagged_word_in_role_is_marked() -> None:
    result = judge(Click(MAIL, "e1"), state(el(role="Delete")))
    assert isinstance(result, Risky)
    assert "flagged" in result.reason


def test_hands_6_flagged_word_in_window_title_is_marked() -> None:
    result = judge(Click(MAIL, "e1"), state(el(label="Yes"), title="Confirm purchase"))
    assert isinstance(result, Risky)
    assert "flagged" in result.reason


def test_hands_6_flag_ignores_case() -> None:
    result = judge(Click(MAIL, "e1"), state(el(label="PAY")))
    assert isinstance(result, Risky)
    assert "flagged" in result.reason


def test_hands_6_flag_matches_whole_words_only() -> None:
    result = judge(Click(MAIL, "e1"), state(el(label="Postpone")))
    assert isinstance(result, Risky)
    assert "flagged" not in result.reason


def test_hands_6_flag_word_next_to_punctuation_still_matches() -> None:
    result = judge(Click(MAIL, "e1"), state(el(label="Send_button (now)")))
    assert isinstance(result, Risky)
    assert "flagged" in result.reason


def test_hands_6_standing_order_marks_every_action_flagged_including_reads() -> None:
    window = state(el())
    for action in (ListApps(), GetWindowState(MAIL), Scroll(MAIL, "e1", ScrollDirection.UP, 1)):
        result = judge(action, window, origin=STANDING)
        assert isinstance(result, Risky)
        assert "flagged" in result.reason
        assert "standing order" in result.reason


def test_hands_6_scrolling_in_a_window_with_a_flagged_word_stays_safe() -> None:
    window = state(el(label="Send"), title="Delete everything")
    assert isinstance(judge(Scroll(MAIL, "e1", ScrollDirection.DOWN, 1), window), Safe)


def test_hands_6_user_command_is_not_marked_as_standing_order() -> None:
    result = judge(Click(MAIL, "e1"), state(el()))
    assert isinstance(result, Risky)
    assert "standing order" not in result.reason


def test_hands_6_standing_order_does_not_turn_a_refusal_into_a_question() -> None:
    assert isinstance(judge(GetWindowState("com.other"), None, origin=STANDING), Refused)


# HANDS 7: credentials


def test_hands_7_typing_into_a_secure_field_is_refused() -> None:
    window = state(el(role="AXSecureTextField", secure=True))
    result = judge(TypeText(MAIL, "e1", "hello"), window)
    assert isinstance(result, Refused)
    assert "password" in result.reason


def test_hands_7_typing_a_known_secret_is_refused() -> None:
    result = judge(TypeText(MAIL, "e1", f"my key {SECRET}"), state(el(role="AXTextField")))
    assert isinstance(result, Refused)
    assert SECRET not in result.reason


def test_hands_7_typing_ordinary_text_into_a_plain_field_asks() -> None:
    assert isinstance(judge(TypeText(MAIL, "e1", "hello"), state(el(role="AXTextField"))), Risky)


# HANDS 8: references


def test_hands_8_unknown_reference_is_refused_with_read_again() -> None:
    result = judge(Click(MAIL, "e9"), state(el("e1")))
    assert isinstance(result, Refused)
    assert "read the window again" in result.reason


def test_hands_8_no_state_read_yet_is_refused_with_read_again() -> None:
    for action in (Click(MAIL, "e1"), TypeText(MAIL, "e1", "x")):
        result = judge(action, None)
        assert isinstance(result, Refused)
        assert "read the window again" in result.reason


def test_hands_8_state_of_another_app_does_not_count() -> None:
    result = judge(Click(MAIL, "e1"), state(el("e1"), bundle="com.other"))
    assert isinstance(result, Refused)
    assert "read the window again" in result.reason


def test_hands_8_scroll_needs_a_known_reference() -> None:
    result = judge(Scroll(MAIL, "zz", ScrollDirection.DOWN, 1), state(el("e1")))
    assert isinstance(result, Refused)
    assert "read the window again" in result.reason


# HANDS 4: front window changed


def test_hands_4_same_allowed_app_still_in_front_is_fine() -> None:
    assert check_still_front(state(el()), state(el()), frozenset({MAIL})) is None


def test_hands_4_other_app_in_front_is_refused_with_read_again() -> None:
    result = check_still_front(state(el()), state(el(), bundle="com.other"), frozenset({MAIL}))
    assert isinstance(result, Refused)
    assert "read the window again" in result.reason


def test_hands_4_target_app_no_longer_allowed_is_refused() -> None:
    result = check_still_front(state(el()), state(el()), frozenset())
    assert isinstance(result, Refused)
    assert "read the window again" in result.reason


def test_hands_4_never_allowed_app_in_front_is_refused() -> None:
    term = "com.apple.Terminal"
    result = check_still_front(
        state(el(), bundle=term), state(el(), bundle=term), frozenset({term})
    )
    assert isinstance(result, Refused)


# HANDS 5: approval text


def test_hands_5_approval_names_app_window_element_and_exact_text() -> None:
    window = state(el("e2", "AXTextField", "Subject"), title="New message")
    line = approval_text(TypeText(MAIL, "e2", "hi there"), window, NO_SECRETS)
    for part in (MAIL, "New message", "AXTextField", "Subject", "hi there"):
        assert part in line


def test_hands_5_approval_shows_the_exact_keys() -> None:
    assert "cmd+shift+n" in approval_text(PressKey(MAIL, "cmd+shift+n"), None, NO_SECRETS)


def test_hands_5_approval_names_click_element_role_and_label() -> None:
    line = approval_text(Click(MAIL, "e1"), state(el(label="Send")), NO_SECRETS)
    assert "AXButton" in line
    assert "Send" in line
    assert "Inbox" in line


def test_hands_5_approval_ignores_the_state_of_another_app() -> None:
    line = approval_text(
        PressKey(MAIL, "cmd+n"), state(el(), bundle="com.other", title="Zed"), NO_SECRETS
    )
    assert "Zed" not in line


def test_hands_5_approval_for_an_unknown_reference_shows_it_masked() -> None:
    line = approval_text(Click(MAIL, f"x{SECRET}"), state(el()), REDACTOR)
    assert REDACTED in line
    assert SECRET not in line


def test_hands_5_approval_masks_a_secret_in_the_text() -> None:
    line = approval_text(TypeText(MAIL, "e1", f"a {SECRET} b"), state(el()), REDACTOR)
    assert REDACTED in line
    assert SECRET not in line


@given(st.text(), st.text(), st.text(), st.text())
def test_hands_5_approval_has_no_control_characters_or_secrets(
    label: str, title: str, text: str, keys: str
) -> None:
    window = state(el("e1", "AXTextField", label + SECRET), title=title + SECRET)
    for action in (
        Click(MAIL, "e1"),
        TypeText(MAIL, "e1", text + SECRET),
        PressKey(MAIL, keys + SECRET),
    ):
        line = approval_text(action, window, REDACTOR)
        assert SECRET not in line
        assert not any(unicodedata.category(c) in HIDDEN for c in line)


# HANDS 9: outline


def test_hands_9_outline_has_one_indented_line_per_element_with_role_label_value_ref() -> None:
    window = state(
        el("e1", "AXWindow", "Main"),
        el("e2", "AXTextField", "Name", value="Ada", depth=1),
    )
    lines = outline(window, NO_SECRETS).splitlines()
    parent = next(line for line in lines if "e1" in line)
    child = next(line for line in lines if "e2" in line)
    assert child.startswith(" ")
    assert not parent.startswith(" ")
    assert all(p in child for p in ("AXTextField", "Name", "Ada"))
    assert all(p in parent for p in ("AXWindow", "Main"))


def test_hands_9_secure_field_value_is_never_shown() -> None:
    window = state(el("e1", "AXSecureTextField", "Password", value="p4ssw0rd-shown", secure=True))
    assert "p4ssw0rd-shown" not in outline(window, NO_SECRETS)


def _many(n: int) -> WindowState:
    return state(*(el(f"e{i}", label="x") for i in range(n)))


def test_hands_9_exactly_400_elements_are_all_shown_with_no_cut_line() -> None:
    text = outline(_many(400), NO_SECRETS)
    assert "e399" in text
    assert "cut" not in text


def test_hands_9_element_401_is_cut_and_the_count_is_said() -> None:
    text = outline(_many(401), NO_SECRETS)
    assert "e399" in text
    assert "e400" not in text
    assert text.splitlines()[-1] == "[1 more element cut]"


def test_hands_9_outline_over_16_kb_stops_there_and_says_how_many_were_cut() -> None:
    window = state(*(el(f"e{i}", label="é" * 100) for i in range(300)))
    text = outline(window, NO_SECRETS)
    assert len(text.encode()) <= 16 * 1024
    shown = sum("AXButton" in line for line in text.splitlines())
    assert text.splitlines()[-1] == f"[{300 - shown} more elements cut]"


def test_hands_9_outline_of_exactly_16_kb_is_not_cut_but_one_byte_more_is() -> None:
    def build(n: int) -> str:
        return outline(state(el("e1"), el("e2", label="a" * n)), NO_SECRETS)

    n = 16 * 1024 - len(build(0).encode())
    exact = build(n)
    assert len(exact.encode()) == 16 * 1024
    assert "cut" not in exact
    assert build(n + 1).splitlines()[-1] == "[1 more element cut]"


def test_hands_9_the_cut_line_fits_inside_16_kb_too() -> None:
    def build(n: int, *more: Element) -> str:
        return outline(state(el("e1", label="a" * n), *more), NO_SECRETS)

    n = 16 * 1024 - 5 - len(build(0).encode())
    text = build(n, el("e2"))
    assert len(text.encode()) <= 16 * 1024
    assert text.splitlines()[-1].endswith("cut]")


def test_hands_9_outline_line_is_role_label_and_reference() -> None:
    assert outline(state(el("e1", "AXButton", "OK"), title="T"), NO_SECRETS).splitlines()[1:] == [
        'AXButton "OK" [e1]'
    ]


@given(
    st.lists(
        st.tuples(st.text(), st.text(), st.text(), st.text(), st.integers(-3, 50), st.booleans()),
        max_size=30,
    ),
    st.text(),
)
def test_hands_9_outline_has_no_control_characters_or_known_secrets(
    rows: list[tuple[str, str, str, str, int, bool]], title: str
) -> None:
    elements = tuple(
        Element(ref + SECRET, role + SECRET, label + SECRET, value + SECRET, depth, secure)
        for ref, role, label, value, depth, secure in rows
    )
    text = outline(WindowState(MAIL, title + SECRET, elements), REDACTOR)
    assert SECRET not in text
    assert len(text.encode()) <= 16 * 1024
    assert all(unicodedata.category(c) not in HIDDEN or c == "\n" for c in text)
