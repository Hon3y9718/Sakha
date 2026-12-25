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
        "setup",
        "agentos setup [--check]",
        "first-run setup: model, key, allowed folders, sandbox check",
        wizard=True,
    ),
    CliCommand(
        "doctor", "agentos doctor", "check the setup and say what to run to fix each problem"
    ),
    CliCommand("serve", "agentos serve", "run the headless server"),
    CliCommand(
        "devices",
        "agentos devices add NAME --kind device|client | list | revoke NAME",
        "pair a device (prints a one-time code), list paired devices, or stop one",
    ),
    CliCommand("monitor", "agentos monitor", "show the server's figures"),
    CliCommand("remote", "agentos remote add URL", "pair this computer with a server"),
    CliCommand(
        "remote", "agentos remote run TEXT", "send a task to the paired server and follow it"
    ),
    CliCommand(
        "remote", "agentos remote approvals", "answer the requests waiting on the paired server"
    ),
    CliCommand(
        "orders",
        "agentos orders [list | add NAME SCHEDULE TEXT | pause NAME|--all | resume|delete NAME]",
        "list standing orders, add one (asks first), or pause, resume or remove",
    ),
    CliCommand(
        "connectors",
        "agentos connectors [list | add NAME ... | enable|disable|remove NAME | off --all | secret NAME]",  # noqa: E501
        "list, add (asks first), turn on or off, remove outside tool servers, or set their secrets",
    ),
    CliCommand(
        "eval",
        "agentos eval [--runs N] [--save] [--live --model PROVIDER:NAME --max-tokens N [--record]]",
        "run the eval cases from their recorded replies, or live against a model (costs money)",
    ),
    CliCommand(
        "folders",
        "agentos folders [add PATH [--read] | remove PATH]",
        "list, add or remove the folders AgentOS may use (add is read and write unless --read)",
    ),
    CliCommand(
        "config",
        "agentos config show | config path | config validate | config set NAME VALUE",
        "list every setting with its source, print the file's path, check it line by line, "
        "or change one plain setting",
    ),
    CliCommand(
        "debug",
        "agentos debug export [--task ID | --last N | --device NAME | --since TIME] [--full] "
        "[--out FILE]",
        "write one zip that says how and why each step happened (never uploaded)",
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
