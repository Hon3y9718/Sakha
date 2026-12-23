"""OS control ("hands"): the contract, app rules, risk rule and text outline of a window.

Pure rules, no I/O. Only an adapter talks to the driver; everything else uses `Hands`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from agentos.core.escape import escape_for_display
from agentos.core.secrets import Redactor
from agentos.core.task import Origin, UserCommand
from agentos.core.tools import Refused, Risk, Risky, Safe

MAX_OUTLINE_ELEMENTS = 400
MAX_OUTLINE_BYTES = 16 * 1024
_MAX_TITLE_CHARS = 200

# Typing into these would run commands outside the sandbox or touch credentials.
NEVER_ALLOWED = frozenset(
    {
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
    }
)
_NEVER_FOLDED = frozenset(app.casefold() for app in NEVER_ALLOWED)

FLAG_WORDS = (
    "send",
    "buy",
    "pay",
    "order",
    "delete",
    "remove",
    "submit",
    "publish",
    "post",
    "share",
    "transfer",
    "confirm",
)
# Whole words: not inside a longer run of letters or digits ("postpone"); "_" counts as a break.
_FLAG = re.compile(
    r"(?<![^\W_])(" + "|".join(FLAG_WORDS) + r")(?![^\W_])",
    re.IGNORECASE,
)

READ_AGAIN = "read the window again"


class ScrollDirection(Enum):
    """Which way to scroll."""

    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"


@dataclass(frozen=True, slots=True)
class App:
    """An app on the machine."""

    bundle_id: str
    name: str


@dataclass(frozen=True, slots=True)
class Element:
    """One part of a window's interface, as the driver reports it."""

    ref: str
    role: str
    label: str
    value: str
    depth: int
    secure: bool  # a password field: its value is never read or typed into


@dataclass(frozen=True, slots=True)
class WindowState:
    """What one window looked like when it was read."""

    bundle_id: str
    title: str
    elements: tuple[Element, ...]


@dataclass(frozen=True, slots=True)
class ListApps:
    """List the apps that are open."""


@dataclass(frozen=True, slots=True)
class GetWindowState:
    """Read the front window of an app."""

    bundle_id: str


@dataclass(frozen=True, slots=True)
class Click:
    """Click an element, named by its reference from the last read."""

    bundle_id: str
    element: str


@dataclass(frozen=True, slots=True)
class TypeText:
    """Type text into an element."""

    bundle_id: str
    element: str
    text: str


@dataclass(frozen=True, slots=True)
class PressKey:
    """Press a key or key combination."""

    bundle_id: str
    keys: str


@dataclass(frozen=True, slots=True)
class Scroll:
    """Scroll an element."""

    bundle_id: str
    element: str
    direction: ScrollDirection
    amount: int


@dataclass(frozen=True, slots=True)
class LaunchApp:
    """Open an app."""

    bundle_id: str


type Action = ListApps | GetWindowState | Click | TypeText | PressKey | Scroll | LaunchApp


class Hands(Protocol):
    """The only way to the operating system. An adapter implements it for one driver."""

    async def list_apps(self) -> tuple[App, ...]:
        """The apps that are open."""
        ...

    async def get_window_state(self, action: GetWindowState) -> WindowState:
        """The front window of the app."""
        ...

    async def click(self, action: Click) -> None:
        """Clicks the element."""
        ...

    async def type_text(self, action: TypeText) -> None:
        """Types the text into the element."""
        ...

    async def press_key(self, action: PressKey) -> None:
        """Presses the keys."""
        ...

    async def scroll(self, action: Scroll) -> None:
        """Scrolls the element."""
        ...

    async def launch_app(self, action: LaunchApp) -> None:
        """Opens the app."""
        ...


def _show(text: str, redactor: Redactor) -> str:
    return escape_for_display(redactor.redact(text))


def _app_of(action: Action) -> str | None:
    return None if isinstance(action, ListApps) else action.bundle_id


def _check_app(bundle_id: str, allowed: frozenset[str]) -> Refused | None:
    folded = bundle_id.casefold()
    if folded in _NEVER_FOLDED or folded not in {a.casefold() for a in allowed}:
        return Refused(f"the app {escape_for_display(bundle_id)} is not allowed for OS control")
    return None


def _same_app(a: str, b: str) -> bool:
    return a.casefold() == b.casefold()


def _find(window: WindowState | None, bundle_id: str, ref: str) -> Element | None:
    if window is None or not _same_app(window.bundle_id, bundle_id):
        return None
    return next((e for e in window.elements if e.ref == ref), None)


def _flagged_word(*texts: str) -> str | None:
    for text in texts:
        if found := _FLAG.search(text):
            return found.group(1).lower()
    return None


def assess(
    action: Action,
    *,
    allowed: frozenset[str],
    state: WindowState | None,
    origin: Origin,
    redactor: Redactor,
) -> Risk:
    """How risky an action is, from the allowed apps, the last window read and where the task began.

    `state` is the last window state the agent read for the action's app, or None.
    """
    bundle_id = _app_of(action)
    if bundle_id is not None and (refused := _check_app(bundle_id, allowed)):
        return refused

    target: Element | None = None
    if isinstance(action, Click | TypeText | Scroll):
        target = _find(state, action.bundle_id, action.element)
        if target is None:
            return Refused(
                f"element {escape_for_display(action.element)} is not in the last read of "
                f"{escape_for_display(action.bundle_id)}; {READ_AGAIN}"
            )
    if isinstance(action, TypeText) and target is not None:
        if target.secure:
            return Refused("typing into a password field is never done")
        if redactor.redact(action.text) != action.text:
            return Refused("the text to type contains a secret, which is never typed")

    notes: list[str] = []
    if type(origin) is not UserCommand:
        notes.append("flagged: this task came from a standing order")
    if isinstance(action, Click) and target is not None and state is not None:
        word = _flagged_word(target.label, target.role, state.title)
        if word:
            notes.append(f"flagged: the click is on something that reads as '{word}'")

    if isinstance(action, ListApps | GetWindowState | Scroll) and not notes:
        return Safe()
    kind = type(action).__name__
    return Risky("; ".join([f"{kind} always needs your approval", *notes]))


def check_still_front(
    read: WindowState, latest: WindowState, allowed: frozenset[str]
) -> Refused | None:
    """Refuses when the window in front is no longer the app that was read, or is not allowed."""
    if not _same_app(read.bundle_id, latest.bundle_id) or _check_app(latest.bundle_id, allowed):
        return Refused(
            f"the front window is now {escape_for_display(latest.bundle_id)}, "
            f"not {escape_for_display(read.bundle_id)}; {READ_AGAIN}"
        )
    return None


def approval_text(action: Action, state: WindowState | None, redactor: Redactor) -> str:
    """The line the user sees when asked to approve an action: exact, escaped, secrets masked."""
    if isinstance(action, ListApps):
        return "list the open apps"
    app = _show(action.bundle_id, redactor)
    if isinstance(action, LaunchApp):
        return f"open the app {app}"
    window = state if state is not None and _same_app(state.bundle_id, action.bundle_id) else None
    where = f"{app}" if window is None else f'{app}, window "{_show(window.title, redactor)}"'
    if isinstance(action, PressKey):
        return f'press the keys "{_show(action.keys, redactor)}" in {where}'
    if isinstance(action, GetWindowState):
        return f"read the window of {where}"
    found = _find(window, action.bundle_id, action.element)
    what = (
        _show(action.element, redactor)
        if found is None
        else f'{_show(found.role, redactor)} "{_show(found.label, redactor)}"'
    )
    if isinstance(action, Click):
        return f"click {what} in {where}"
    if isinstance(action, TypeText):
        return f'type "{_show(action.text, redactor)}" into {what} in {where}'
    return f"scroll {action.direction.value} by {action.amount} on {what} in {where}"


def _plural(n: int) -> str:
    return f"{n} more element{'' if n == 1 else 's'}"


def outline(window: WindowState, redactor: Redactor) -> str:
    """The window as text for the model, capped in elements and bytes, with a line for the cut."""
    header = (
        f'Window "{_show(window.title, redactor)[:_MAX_TITLE_CHARS]}" '
        f"of {_show(window.bundle_id, redactor)}"
    )
    total = len(window.elements)
    reserve = len(f"\n[{_plural(total)} cut]".encode())
    lines = [header]
    used = len(header.encode())
    for i, element in enumerate(window.elements[:MAX_OUTLINE_ELEMENTS]):
        parts = [
            "  " * element.depth,
            _show(element.role, redactor),
            f' "{_show(element.label, redactor)}"',
            ""
            if element.secure or not element.value
            else f' value="{_show(element.value, redactor)}"',
            f" [{_show(element.ref, redactor)}]",
        ]
        line = "".join(parts)
        needed = used + 1 + len(line.encode()) + (reserve if i < total - 1 else 0)
        if needed > MAX_OUTLINE_BYTES:
            break
        lines.append(line)
        used += 1 + len(line.encode())
    cut = total - (len(lines) - 1)
    if cut:
        lines.append(f"[{_plural(cut)} cut]")
    return "\n".join(lines)
