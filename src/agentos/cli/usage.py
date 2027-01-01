"""The `agentos` commands as one table, and the usage text built from it."""

from __future__ import annotations

import difflib
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CliCommand:
    """One `agentos` command: its name, how it is typed, what it does and whether it is a wizard."""

    name: str
    usage: str
    text: str
    example: str
    wizard: bool = False


CLI_COMMANDS: tuple[CliCommand, ...] = (
    CliCommand(
        "run",
        "agentos run TEXT",
        "do one task and print the reply (TEXT - reads stdin)",
        'agentos run "summarise my notes"',
    ),
    CliCommand(
        "tasks",
        "agentos tasks [--limit N]",
        "list the most recent tasks",
        "agentos tasks --limit 5",
    ),
    CliCommand(
        "audit",
        "agentos audit TASK_ID",
        "show what happened in one task",
        "agentos audit 0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b",
    ),
    CliCommand(
        "logs",
        "agentos logs [--task ID] [--level LEVEL] [--limit N]",
        "show what was logged (newest last, 50 by default)",
        "agentos logs --level error --limit 20",
    ),
    CliCommand("keys", "agentos keys", "add an API key", "agentos keys", wizard=True),
    CliCommand(
        "setup",
        "agentos setup [--check]",
        "first-run setup: model, key, allowed folders, sandbox check",
        "agentos setup --check",
        wizard=True,
    ),
    CliCommand(
        "doctor",
        "agentos doctor",
        "check the setup and say what to run to fix each problem",
        "agentos doctor",
    ),
    CliCommand(
        "serve",
        "agentos serve [--foreground | --logs]",
        "start the server in the background, or run it here (--foreground), or show its log",
        "agentos serve --logs",
    ),
    CliCommand("stop", "agentos stop", "stop the background server", "agentos stop"),
    CliCommand(
        "status", "agentos status", "say whether the server runs, and where", "agentos status"
    ),
    CliCommand(
        "devices",
        "agentos devices add NAME --kind device|client | list | revoke NAME",
        "pair a device (prints a one-time code), list paired devices, or stop one",
        "agentos devices add phone --kind device",
    ),
    CliCommand(
        "pair",
        "agentos pair NAME [--server URL]",
        "pair a phone: shows a code and a QR code, then waits until it is paired",
        "agentos pair phone --server http://100.101.102.103:8765",
        wizard=True,
    ),
    CliCommand("monitor", "agentos monitor", "show the server's figures", "agentos monitor"),
    CliCommand(
        "remote",
        "agentos remote add URL",
        "pair this computer with a server",
        "agentos remote add https://agentos.example.com",
    ),
    CliCommand(
        "remote",
        "agentos remote run TEXT",
        "send a task to the paired server and follow it",
        'agentos remote run "check my calendar"',
    ),
    CliCommand(
        "remote",
        "agentos remote approvals",
        "answer the requests waiting on the paired server",
        "agentos remote approvals",
    ),
    CliCommand(
        "remote",
        "agentos remote config show | set NAME VALUE | key PROVIDER",
        "see or change the paired server's settings, or set a provider key (typed hidden)",
        "agentos remote config set model openai:gpt-4.1",
    ),
    CliCommand(
        "mcp",
        "agentos mcp",
        "let another agent use AgentOS over stdio (token in AGENTOS_CALLER_TOKEN)",
        "agentos mcp",
    ),
    CliCommand(
        "orders",
        "agentos orders [list | add NAME SCHEDULE TEXT | pause NAME|--all | resume|delete NAME]",
        "list standing orders, add one (asks first), or pause, resume or remove",
        "agentos orders pause --all",
    ),
    CliCommand(
        "connectors",
        "agentos connectors [list | add NAME ... | enable|disable|remove NAME | off --all | secret NAME]",  # noqa: E501
        "list, add (asks first), turn on or off, remove outside tool servers, or set their secrets",
        "agentos connectors list",
    ),
    CliCommand(
        "connect",
        "agentos connect google [--client-file PATH] | drive-folder [PATH] | calendar-ical",
        "connect Google (sign-in), or a synced Drive folder or a calendar address with no sign-in",
        "agentos connect google --client-file ~/Downloads/client.json",
        wizard=True,
    ),
    CliCommand(
        "disconnect",
        "agentos disconnect google",
        "end the Google sign-in at Google and delete its secrets here",
        "agentos disconnect google",
    ),
    CliCommand(
        "eval",
        "agentos eval [--runs N] [--save] [--live --model PROVIDER:NAME --max-tokens N [--record]]",
        "run the eval cases from their recorded replies, or live against a model (costs money)",
        "agentos eval --runs 3 --save",
    ),
    CliCommand(
        "folders",
        "agentos folders [add PATH [--read] | remove PATH | reset]",
        "list, add or remove the folders AgentOS may use, or offer the default read folders again "
        "(add is read and write unless --read)",
        "agentos folders add ~/Documents --read",
    ),
    CliCommand(
        "config",
        "agentos config show | config path | config validate | config diff | config set NAME VALUE "
        "| config reset NAME",
        "list every setting with its source, print the file's path, check it line by line, "
        "list what differs from the defaults, or change or reset one plain setting",
        "agentos config diff",
    ),
    CliCommand(
        "debug",
        "agentos debug export [--task ID | --last N | --device NAME | --since TIME] [--full] "
        "[--out FILE]",
        "write one zip that says how and why each step happened (never uploaded)",
        "agentos debug export --last 5 --out debug.zip",
    ),
    CliCommand(
        "uninstall",
        "agentos uninstall [--yes] [--keep-audit PATH]",
        "list, then delete all AgentOS data, keychain entries and the uv tool install",
        "agentos uninstall --keep-audit audit-copy.db",
    ),
    CliCommand(
        "help",
        "agentos help [TOPIC]",
        "show this text, or one topic from the catalogue",
        "agentos help tools",
    ),
)
HELP_TOPICS = "commands, wizards, tools, features, setup, or a name"


def _usage() -> str:
    lines = [f"usage: {'agentos':<26} open the chat"]
    lines += [f"       {c.usage:<26} {c.text}" for c in CLI_COMMANDS]
    lines.append(f"topics for help: {HELP_TOPICS}")
    return "\n".join(lines)


USAGE = _usage()


def command_usage(name: str) -> str:
    """The usage rows, description and example of one command in the table."""
    rows = [c for c in CLI_COMMANDS if c.name == name]
    lines = [f"usage: {c.usage}\n       {c.text}\n       example: {c.example}" for c in rows]
    return "\n".join(lines)


def suggestion(word: str) -> str | None:
    """The command name closest to a mistyped `word`, if any is close."""
    close = difflib.get_close_matches(word.lower(), [c.name for c in CLI_COMMANDS], n=1, cutoff=0.8)
    return close[0] if close else None


class UsageError(Exception):
    """A known command got wrong arguments; `reason` says what, in plain words (not yet escaped)."""

    def __init__(self, command: str, reason: str) -> None:
        super().__init__(reason)
        self.command = command
        self.reason = reason


def option_values(command: str, words: Sequence[str], allowed: Sequence[str]) -> dict[str, str]:
    """The `--name value` pairs in `words`, each at most once; raises `UsageError` otherwise."""
    given: dict[str, str] = {}
    for index in range(0, len(words), 2):
        name = words[index]
        if name not in allowed:
            raise UsageError(command, f"unknown option for {command}: {name}")
        if name in given:
            raise UsageError(command, f"{name} was given twice")
        if index + 1 == len(words) or not words[index + 1]:
            raise UsageError(command, f"{name} needs a value")
        given[name] = words[index + 1]
    return given


def number_reason(option: str, most: int) -> str:
    """The one line for a number option that is not a whole number from 1 to `most`."""
    return f"{option} must be a whole number from 1 to {most}"


_SUBCOMMANDS = {
    "devices": ("add", "list", "revoke"),
    "remote": ("add", "run", "approvals"),
    "config": ("show", "path", "validate", "diff", "set", "reset"),
    "debug": ("export",),
    "folders": ("add", "remove", "reset"),
    "orders": ("list", "add", "pause", "resume", "delete"),
    "connectors": ("list", "add", "enable", "disable", "remove", "off", "secret"),
}
# (command, subcommand or None) -> (options that take a value, options that stand alone)
_OPTIONS: dict[tuple[str, str | None], tuple[tuple[str, ...], tuple[str, ...]]] = {
    ("tasks", None): (("--limit",), ()),
    ("logs", None): (("--task", "--level", "--limit"), ()),
    ("setup", None): ((), ("--check",)),
    ("serve", None): ((), ("--foreground", "--logs")),
    ("uninstall", None): (("--keep-audit",), ("--yes",)),
    ("eval", None): (("--model", "--max-tokens", "--runs"), ("--live", "--record", "--save")),
    ("debug", "export"): (("--task", "--last", "--device", "--since", "--out"), ("--full",)),
    ("devices", "add"): (("--kind",), ()),
    ("folders", "add"): ((), ("--read",)),
    ("orders", "pause"): ((), ("--all",)),
    (
        "connectors",
        "add",
    ): (("--url", "--host", "--read", "--write", "--secret", "--timeout"), ()),
    ("connectors", "off"): ((), ("--all",)),
}
_CHOICES = {"--kind": ("device", "client")}
_TOP_OPTIONS = ("--help", "-h", "--version", "-V")


def matchable_words() -> list[str]:
    """Every command word, subcommand word and option name that matches in any casing."""
    words = [c.name for c in CLI_COMMANDS] + list(_TOP_OPTIONS)
    for valued, alone in _OPTIONS.values():
        words += [*valued, *alone]
    for subs in _SUBCOMMANDS.values():
        words += subs
    return words


def _canonical(word: str, names: Sequence[str]) -> str:
    """The name in `names` that `word` matches in any casing, else `word` unchanged."""
    lowered = word.lower()
    return next((name for name in names if name.lower() == lowered), word)


def normalise(argv: Sequence[str]) -> list[str]:
    """`argv` with command words and option names in their exact spelling; values untouched."""
    words = list(argv)
    if not words:
        return words
    commands = dict.fromkeys(c.name for c in CLI_COMMANDS)
    words[0] = _canonical(words[0], (*commands, *_TOP_OPTIONS))
    name = words[0]
    if name not in commands:
        return words
    if len(words) == 2:
        words[1] = _canonical(words[1], ("--help", "-h"))
        if words[1] in ("--help", "-h"):
            return words
    sub = None
    if len(words) > 1 and name in _SUBCOMMANDS:
        words[1] = sub = _canonical(words[1], _SUBCOMMANDS[name])
    valued, alone = _OPTIONS.get((name, sub), ((), ()))
    index = 2 if name in _SUBCOMMANDS else 1
    while index < len(words) and words[index] != "--":
        words[index] = word = _canonical(words[index], (*valued, *alone))
        if word in valued and index + 1 < len(words):
            index += 1
            if word in _CHOICES:
                words[index] = _canonical(words[index], _CHOICES[word])
        index += 1
    return words
