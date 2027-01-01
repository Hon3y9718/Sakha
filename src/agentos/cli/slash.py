"""The `/` commands: which there are, completing a name, and reading a message as a command."""

from __future__ import annotations

import re
from collections.abc import Sequence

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
    ("skills", "list, install and manage skills (/skills install <folder or .zip>)"),
    (
        "folders",
        "list, add, remove or reset the folders AgentOS may use (/folders add PATH [--read])",
    ),
    ("agents", "show or hide the agents panel (Ctrl+A)"),
    (
        "orders",
        "list, add, pause, resume, delete; stop pauses all and cancels runs",
    ),
    ("connectors", "show outside tool servers; review tools; stop stops them all"),
)
_NAMES = frozenset(name for name, _ in COMMANDS)
WIZARDS = frozenset(
    {"keys", "model", "skills", "folders"}
)  # the commands that walk the user through steps
_PARTIAL = re.compile(r"/[A-Za-z]*")
_COMMAND = re.compile(r"/([A-Za-z]+)(?:\s+(.*))?", re.DOTALL)
_SKILL_PARTIAL = re.compile(r"/[A-Za-z0-9-]*")
_SKILL_CALL = re.compile(r"/([a-z0-9]+(?:-[a-z0-9]+)*)(?:\s+(.*))?", re.DOTALL | re.IGNORECASE)


def complete(text: str) -> list[tuple[str, str]]:
    """The commands (name, description) a half-typed `/name` could mean."""
    if not _PARTIAL.fullmatch(text):
        return []
    start = text[1:].lower()
    return [(name, description) for name, description in COMMANDS if name.startswith(start)]


def complete_with_skills(
    text: str, skills: Sequence[tuple[str, str, str]]
) -> list[tuple[str, str]]:
    """`complete`, then the skills (name, description, argument hint) after the built-ins.

    A skill whose name is a built-in command is left out: the built-in wins.
    """
    listed = complete(text)
    if not _SKILL_PARTIAL.fullmatch(text):
        return listed
    start = text[1:].lower()
    for name, description, hint in skills:
        if name.startswith(start) and name not in _NAMES:
            listed.append((name, f"{hint}  {description}" if hint else description))
    return listed


def parse_skill_call(text: str) -> tuple[str, str] | None:
    """`(skill name, prompt)` if the message starts like `/name prompt`; None otherwise."""
    found = _SKILL_CALL.fullmatch(text)
    if found is None:
        return None
    return found.group(1).lower(), (found.group(2) or "").strip()


def parse(text: str) -> tuple[str, str] | None:
    """`(name, arguments)` if the message is a command; None if it is a normal message."""
    found = _COMMAND.fullmatch(text)
    if found is None:
        return None
    return found.group(1).lower(), (found.group(2) or "").strip()


def builtin_names() -> frozenset[str]:
    """The names of the built-in commands."""
    return _NAMES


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
    lines += [f"  /{name:<10} {description}" for name, description in COMMANDS]
    lines += [
        "Keys:",
        "  Enter sends; \\ then Enter, Ctrl+J, Shift+Enter or Alt+Enter add a line",
        "  Esc interrupts a running task",
        "  Ctrl+A shows or hides the agents panel; Up, Down and Enter there pick an agent",
        "  Ctrl+C interrupts, then clears the box, then (pressed twice) exits",
        "  Ctrl+D on an empty box (pressed twice) exits",
        "  Up and Down bring back what you sent before; Ctrl+R searches them",
        "  Ctrl+O shows every tool call in full",
        "  @ and part of a path lists files (Tab inserts the path); nothing is read",
        "  Enter while a task runs queues the message (at most 5)",
        "  !command runs a shell command yourself, then asks if the agent may see the output",
        "Do not paste an API key into the chat: what you type is saved in the history. "
        "Use /keys instead.",
    ]
    return lines
