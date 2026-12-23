"""The `/` commands: which there are, completing a name, and reading a message as a command."""

from __future__ import annotations

import re

COMMANDS: tuple[tuple[str, str], ...] = (
    ("help", "show the commands and keys"),
    ("exit", "leave AgentOS"),
    ("quit", "leave AgentOS"),
    ("clear", "start a new conversation and clear the screen"),
    ("status", "show the model, folders, tools and where the key came from"),
    ("keys", "add an API key (used from the next start)"),
    ("audit", "show what happened in a task (the last one if no id is given)"),
    ("tasks", "list the most recent tasks"),
    ("logs", "show what the last task logged"),
    ("model", "choose the provider and model (or /model provider:name)"),
)
_NAMES = frozenset(name for name, _ in COMMANDS)
_PARTIAL = re.compile(r"/[A-Za-z]*")
_COMMAND = re.compile(r"/([A-Za-z]+)(?:\s+(.*))?", re.DOTALL)


def complete(text: str) -> list[tuple[str, str]]:
    """The commands (name, description) a half-typed `/name` could mean."""
    if not _PARTIAL.fullmatch(text):
        return []
    start = text[1:].lower()
    return [(name, description) for name, description in COMMANDS if name.startswith(start)]


def parse(text: str) -> tuple[str, str] | None:
    """`(name, arguments)` if the message is a command; None if it is a normal message."""
    found = _COMMAND.fullmatch(text)
    if found is None:
        return None
    return found.group(1).lower(), (found.group(2) or "").strip()


def is_known(name: str) -> bool:
    """Whether `name` is one of the commands."""
    return name in _NAMES


def unknown_notice(name: str) -> str:
    """What to say about a command name that does not exist."""
    known = ", ".join(f"/{known}" for known, _ in COMMANDS)
    return f"There is no /{name} command. The commands are: {known}."


def help_text() -> list[str]:
    """The lines `/help` shows."""
    lines = ["Commands:"]
    lines += [f"  /{name:<7} {description}" for name, description in COMMANDS]
    lines += [
        "Keys:",
        "  Enter sends; \\ then Enter, Ctrl+J, Shift+Enter or Alt+Enter add a line",
        "  Esc interrupts a running task",
        "  Ctrl+C interrupts, then clears the box, then (pressed twice) exits",
        "  Ctrl+D on an empty box (pressed twice) exits",
        "  Up and Down bring back what you sent before",
        "Do not paste an API key into the chat: what you type is saved in the history. "
        "Use /keys instead.",
    ]
    return lines
