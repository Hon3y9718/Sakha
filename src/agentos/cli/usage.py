"""The `agentos` commands as one table, and the usage text built from it."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CliCommand:
    """One `agentos` command: its name, how it is typed, what it does and whether it is a wizard."""

    name: str
    usage: str
    text: str
    wizard: bool = False


CLI_COMMANDS: tuple[CliCommand, ...] = (
    CliCommand("run", "agentos run TEXT", "do one task and print the reply (TEXT - reads stdin)"),
    CliCommand("tasks", "agentos tasks [--limit N]", "list the most recent tasks"),
    CliCommand("audit", "agentos audit TASK_ID", "show what happened in one task"),
    CliCommand(
        "logs",
        "agentos logs [--task ID] [--level LEVEL] [--limit N]",
        "show what was logged (newest last, 50 by default)",
    ),
    CliCommand("keys", "agentos keys", "add an API key", wizard=True),
    CliCommand(
        "folders",
        "agentos folders [add PATH [--read] | remove PATH]",
        "list, add or remove the folders AgentOS may use (add is read and write unless --read)",
    ),
    CliCommand("help", "agentos help [TOPIC]", "show this text, or one topic from the catalogue"),
)
HELP_TOPICS = "commands, wizards, tools, features, setup, or a name"


def _usage() -> str:
    lines = [f"usage: {'agentos':<26} open the chat"]
    lines += [f"       {c.usage:<26} {c.text}" for c in CLI_COMMANDS]
    lines.append(f"topics for help: {HELP_TOPICS}")
    return "\n".join(lines)


USAGE = _usage()
