"""The `agentos` command: parses the arguments and runs the plain commands."""

from __future__ import annotations

import asyncio
import getpass
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import keyring
from send2trash import send2trash

from agentos.cli.catalogue import about_text
from agentos.cli.chat import run_chat
from agentos.cli.configcmd import (
    config_diff,
    config_path,
    config_reset,
    config_set,
    config_show,
    config_validate,
)
from agentos.cli.connectors import run_connectors
from agentos.cli.debugexport import debug_export
from agentos.cli.devices import devices_add, devices_list, devices_revoke, monitor
from agentos.cli.foldergrants import FOLDERS_USAGE, FolderCommand
from agentos.cli.foldergrants import usage_reason as folders_reason
from agentos.cli.format import audit_lines, log_lines, task_lines
from agentos.cli.googlecmd import (
    connect_calendar_ical,
    connect_drive_folder,
    connect_google,
    disconnect_google,
)
from agentos.cli.home import (
    DATABASE_NAME,
    HomeError,
    read_config,
)
from agentos.cli.keys import add_key
from agentos.cli.logs import LEVEL_NAMES
from agentos.cli.mcp import run_mcp
from agentos.cli.onboardingscreen import ScreenPrompts, use_screen
from agentos.cli.orders import run_orders
from agentos.cli.pair import pair
from agentos.cli.remote import remote_add, remote_approvals, remote_config, remote_run
from agentos.cli.runtime import StartupError, build_runtime, find_key
from agentos.cli.serve import serve, serve_background, serve_logs, server_status, stop_server
from agentos.cli.startup import (
    Env,
    Startup,
    load_config,
    open_home,
    secret_store,
    start_up,
    write_first_config,
)
from agentos.cli.uninstall import run_uninstall
from agentos.cli.usage import (
    CLI_COMMANDS,
    USAGE,
    UsageError,
    command_usage,
    normalise,
    number_reason,
    option_values,
    suggestion,
)
from agentos.cli.wizards import defaults_line, doctor, doctor_lines, run_setup
from agentos.core.approval import ApprovalAnswer, ApprovalDecision, ApprovalRequest, UserChannel
from agentos.core.audit import AuditError
from agentos.core.config import Config, ConfigError, default_secret_name, parse_config
from agentos.core.devices import DeviceKind, DeviceNameError, DeviceStoreError
from agentos.core.escape import escape_for_display
from agentos.core.ids import TaskId, TaskIdError, UserId
from agentos.core.models import DEFAULT_MODEL, ModelSpec, ModelSpecError, Provider
from agentos.core.orders import OrderStoreError
from agentos.core.secrets import Redactor
from agentos.core.task import Failed, Succeeded, Task, TaskError, TaskStatus, TaskStoreError
from agentos.core.time import SystemClock
from agentos.evals.cases import CaseError, load_cases
from agentos.evals.report import (
    SavedRunError,
    dropped_categories,
    exit_code,
    last_run,
    render,
    save_run,
)
from agentos.evals.run import Live, run_cases
from agentos.models.http import HttpxTransport
from agentos.store.audit import SqliteAuditLog
from agentos.store.grants import GrantStore
from agentos.store.logs import LogStoreError, SqliteLogHandler
from agentos.store.tasks import SqliteTaskStore

DEFAULT_TASKS = 20
DEFAULT_EVAL_RUNS = 3
MAX_EVAL_RUNS = 5
MAX_EVAL_TOKENS = 10**12
DEFAULT_LOGS = 50
MAX_TASKS = 1000
INTERRUPTED = 130
MODEL_TIMEOUT_SECS = 60.0


class NoApprover:
    """Answers every request with no, because `agentos run` has nobody to ask."""

    channel = UserChannel.CLI

    async def request(self, request: ApprovalRequest) -> ApprovalDecision:
        """Refuses."""
        return ApprovalDecision(ApprovalAnswer.NO_APPROVER, request.user, self.channel)


def _tasks(env: Env, limit: int) -> int:
    store = SqliteTaskStore(open_home(env) / DATABASE_NAME, Redactor([]))
    try:
        for line in task_lines(store.recent(UserId.local(), limit)):
            env.out(line)
    finally:
        store.close()
    return 0


def _audit(env: Env, text: str) -> int:
    log = SqliteAuditLog(open_home(env) / DATABASE_NAME, Redactor([]))
    try:
        try:
            events = log.for_task(TaskId.parse(text))
        except TaskIdError:
            events = []
        for line in audit_lines(events):
            env.out(line)
    finally:
        log.close()
    if not events:
        env.err("no task with that id")
        return 1
    return 0


def _log_options(options: Sequence[str]) -> tuple[TaskId | None, str | None, int]:
    """`--task`, `--level` and `--limit`, each at most once; raises `UsageError` if wrong."""
    given = option_values("logs", options, ("--task", "--level", "--limit"))
    level = given.get("--level")
    if level is not None and level.lower() not in LEVEL_NAMES:
        raise UsageError("logs", f"bad value for --level: {level} ({', '.join(LEVEL_NAMES)})")
    limit = given.get("--limit", str(DEFAULT_LOGS))
    if not _is_limit(limit):
        raise UsageError("logs", number_reason("--limit", MAX_TASKS))
    try:
        task = TaskId.parse(given["--task"]) if "--task" in given else None
    except TaskIdError:
        raise UsageError(
            "logs", f"bad value for --task: {given['--task']} (not a task id)"
        ) from None
    return task, level, int(limit)


def _logs(env: Env, options: Sequence[str]) -> int:
    task, level, limit = _log_options(options)
    handler = SqliteLogHandler(open_home(env) / DATABASE_NAME, Redactor([]))
    try:
        for line in log_lines(handler.recent(task, level, limit)):
            env.out(line)
    finally:
        handler.close()
    return 0


def _keys(env: Env) -> int:
    home = open_home(env)
    text = read_config(home)
    names = parse_config(text).secrets if text is not None else {}
    saved = add_key(
        secret_store(env, None),
        names,
        ask=env.ask,
        ask_secret=env.ask_secret,
        say=env.out,
        interactive=env.interactive,
    )
    if saved is not None and text is None:
        provider = next(p for p in Provider if default_secret_name(p) == saved)
        write_first_config(env, home, provider)
    return 0 if saved else 1


def _folders(env: Env, words: Sequence[str]) -> int:
    if (reason := folders_reason(words)) is not None:
        env.err(escape_for_display(reason))
        env.err(FOLDERS_USAGE)
        return 2
    home = open_home(env)
    config = load_config(home)
    log = SqliteAuditLog(home / DATABASE_NAME, Redactor([]))
    try:
        store = GrantStore(
            home, user_home=env.user_home, user=UserId.local(), clock=SystemClock(), audit=log
        )
        command = FolderCommand(
            store,
            home=home,
            user_home=env.user_home,
            cwd=env.cwd,
            configured=config.files.allowed,
            live=None,
        )
        worked, lines = command.run(words)
    finally:
        log.close()
    for line in lines:
        (env.out if worked else env.err)(line)
    return 0 if worked else 2


async def _work(env: Env, started: Startup, text: str) -> tuple[Task, TaskStatus]:
    runtime = await build_runtime(
        started.config,
        home=started.home,
        user_home=env.user_home,
        key=started.key,
        transport=env.transport,
        trash=env.trash,
        runner_command=env.runner_command,
        log_level=started.log_level,
    )
    try:
        for notice in runtime.notices:
            env.err(notice)
        return await runtime.run_task(text, approver=NoApprover())
    finally:
        runtime.close()


def _run(env: Env, text: str) -> int:
    if text == "-":
        text = env.read_stdin()
    started = start_up(env)
    task, status = asyncio.run(_work(env, started, text))
    env.err(f"task {task.id}")
    match status:
        case Succeeded(reply):
            env.out(escape_for_display(reply, keep_layout=True))
            return 0
        case Failed(reason):
            env.err(f"the task failed: {escape_for_display(reason)}")
            return 1
        case _:
            env.err("the task was cancelled")
            return INTERRUPTED


_COMMAND_NAMES = frozenset(c.name for c in CLI_COMMANDS)
_DISPATCHED = _COMMAND_NAMES | frozenset({"--help", "-h", "--version", "-V"})


def _wrong_arguments(name: str, rest: Sequence[str]) -> str:
    """The one line saying what is wrong with the arguments of a command that has fixed shapes."""
    first = rest[0] if rest else ""
    match name, list(rest):
        case "run", _:
            return "run takes one TEXT (put it in quotes)"
        case "audit", _:
            return "audit takes one TASK_ID"
        case "tasks", ["--limit"]:
            return "--limit needs a number"
        case "tasks", ["--limit", _]:
            return number_reason("--limit", MAX_TASKS)
        case "tasks", [option, *_] if option.startswith("-"):
            return f"unknown option for tasks: {option}"
        case "tasks", _:
            return "tasks takes only --limit N"
        case "setup", _:
            return f"unknown option for setup: {first}"
        case "serve", [option, *_] if option.startswith("-"):
            return f"unknown option for serve: {option}"
        case "serve", _:
            return "serve takes only --foreground or --logs"
        case "help", _:
            return "help takes at most one TOPIC"
        case "connect", _:
            return "connect needs google, drive-folder or calendar-ical"
        case "disconnect", _:
            return "disconnect takes only google"
        case "pair", []:
            return "pair needs a NAME"
        case "pair", [_, *words] if any(w.startswith("--kind") for w in words):
            return "pair makes codes for devices only; pair a program with agentos devices add NAME --kind client"  # noqa: E501
        case "pair", _:
            return "pair takes NAME and an optional --server URL"
        case "devices", []:
            return "devices needs add, list or revoke"
        case "devices", ["add", _, "--kind", kind] if len(rest) == 4:
            return f"bad value for --kind: {kind} (device or client)"
        case "devices", ["add", _] | ["add", _, "--kind"]:
            return "devices add needs --kind device or --kind client"
        case "devices", ["add", *_]:
            return "devices add takes NAME --kind device|client"
        case "devices", ["revoke", *_]:
            return "devices revoke takes one NAME"
        case "devices", ["list", *_]:
            return "devices list takes no arguments"
        case "devices", _:
            return f"unknown action for devices: {first}"
        case "remote", []:
            return "remote needs add, run, approvals or config"
        case "remote", ["add", *_]:
            return "remote add takes one URL"
        case "remote", ["run", *_]:
            return "remote run takes one TEXT (put it in quotes)"
        case "remote", ["approvals", *_]:
            return "remote approvals takes no arguments"
        case "remote", ["config", *_]:
            return "remote config takes show, set NAME VALUE or key PROVIDER"
        case "remote", _:
            return f"unknown action for remote: {first}"
        case "config", []:
            return "config needs show, path, validate, diff, set or reset"
        case "config", ["reset", *_]:
            return "config reset takes one NAME"
        case "config", ["show" | "path" | "validate" | "diff", *_]:
            return f"config {first} takes no arguments"
        case "config", _:
            return f"unknown action for config: {first}"
        case "debug", []:
            return "debug needs export"
        case "debug", _:
            return f"unknown action for debug: {first}"
        case _:
            return f"{name} takes no arguments"


def _config_words(words: list[str]) -> bool:
    return (
        words in (["show"],)
        or (len(words) == 3 and words[0] == "set")
        or (len(words) == 2 and words[0] == "key")
    )


def run_cli(argv: Sequence[str], env: Env) -> int:
    """Runs one command and returns the exit code."""
    argv = normalise(argv)
    try:
        if argv and argv[0] not in _DISPATCHED:
            env.err(f"unknown command: {escape_for_display(argv[0])}")
            close = suggestion(argv[0])
            env.err(f"did you mean {close}?\n{command_usage(close)}" if close else USAGE)
            return 2
        match list(argv):
            case ["--version" | "-V"]:
                env.out(f"agentos {version('agentos')}")
                return 0
            case [name, "--help" | "-h"] if name in _COMMAND_NAMES:
                env.out(command_usage(name))
                return 0
            case ["help" | "--help" | "-h"]:
                env.out(USAGE)
                return 0
            case ["help", topic]:
                found = doctor_lines(env) if topic.strip().lower() == "setup" else []
                env.out(about_text(topic, "\n".join(found or ["no problems found"])))
                return 0
            case [] if env.interactive:
                return run_chat(env)
            case ["run", text]:
                return _run(env, text)
            case ["tasks"]:
                return _tasks(env, DEFAULT_TASKS)
            case ["tasks", "--limit", number] if _is_limit(number):
                return _tasks(env, int(number))
            case ["audit", task_id]:
                return _audit(env, task_id)
            case ["logs", *options]:
                return _logs(env, options)
            case ["keys"]:
                return _keys(env)
            case ["folders", *words]:
                return _folders(env, words)
            case ["setup", *options] if all(option == "--check" for option in options):
                code = run_setup(env, options, Redactor([]))
                if code == 0 and not options:
                    env.out(defaults_line(env))
                return code
            case ["doctor"]:
                return doctor(env)
            case ["config", "show"]:
                return config_show(env)
            case ["config", "path"]:
                return config_path(env)
            case ["config", "validate"]:
                return config_validate(env)
            case ["config", "diff"]:
                return config_diff(env)
            case ["config", "reset", name]:
                return config_reset(env, name)
            case ["config", "set", *words]:
                return config_set(env, words)
            case ["serve"]:
                return serve_background(env, os.geteuid())
            case ["serve", "--foreground"]:
                return serve(env, os.geteuid())
            case ["serve", "--logs"]:
                return serve_logs(env)
            case ["stop"]:
                return stop_server(env)
            case ["uninstall", *words]:
                return run_uninstall(env, words)
            case ["status"]:
                return server_status(env)
            case ["devices", "add", name, "--kind", ("device" | "client") as kind]:
                return devices_add(env, name, DeviceKind(kind))
            case ["devices", "list"]:
                return devices_list(env)
            case ["devices", "revoke", name]:
                return devices_revoke(env, name)
            case ["pair", name] if not name.startswith("-"):
                return pair(env, name, None)
            case ["pair", name, "--server", url] if not name.startswith("-"):
                return pair(env, name, url)
            case ["monitor"]:
                return monitor(env)
            case ["connectors", *words]:
                return run_connectors(env, words)
            case ["connect", "google", *options]:
                return connect_google(env, options)
            case ["connect", "drive-folder", *words]:
                return connect_drive_folder(env, words, _folders)
            case ["connect", "calendar-ical", *words]:
                return connect_calendar_ical(env, words)
            case ["disconnect", "google"]:
                return disconnect_google(env)
            case ["orders", *words]:
                return run_orders(env, words)
            case ["debug", "export", *options]:
                return debug_export(env, options)
            case ["eval", *options]:
                return _eval(env, options)
            case ["mcp"]:
                return asyncio.run(run_mcp(env, sys.stdin))
            case ["remote", "add", url]:
                return asyncio.run(remote_add(env, url))
            case ["remote", "run", text]:
                return asyncio.run(remote_run(env, text))
            case ["remote", "approvals"]:
                return asyncio.run(remote_approvals(env))
            case ["remote", "config", *words] if _config_words(words):
                return asyncio.run(remote_config(env, words))
            case [name, *rest] if name in _COMMAND_NAMES:
                raise UsageError(name, _wrong_arguments(name, rest))
            case _:
                env.err(USAGE)
                return 2
    except UsageError as error:
        env.err(escape_for_display(error.reason))
        env.err(command_usage(error.command))
        return 2
    except (StartupError, HomeError, ConfigError) as error:
        env.err(str(error))
        return 2
    except DeviceNameError as error:
        env.err(str(error))
        return 2
    except TaskError as error:
        env.err(f"cannot run that: {error}")
        return 2
    except (TaskStoreError, AuditError, LogStoreError, DeviceStoreError, OrderStoreError) as error:
        env.err(f"the records could not be used: {error}")
        return 1


@dataclass(frozen=True, slots=True)
class _EvalOptions:
    live: bool
    record: bool
    save: bool
    model: ModelSpec | None
    max_tokens: int | None
    runs: int


def _eval_options(options: Sequence[str]) -> _EvalOptions:
    """The `eval` options, each at most once; raises `UsageError` if anything is wrong."""
    flags = [name for name in options if name in ("--live", "--record", "--save")]
    for name in set(flags):
        if flags.count(name) > 1:
            raise UsageError("eval", f"{name} was given twice")
    rest = [o for o in options if o not in flags]
    given = option_values("eval", rest, ("--model", "--max-tokens", "--runs"))
    runs, max_tokens = given.get("--runs", str(DEFAULT_EVAL_RUNS)), given.get("--max-tokens")
    try:
        model = ModelSpec.parse(given["--model"]) if "--model" in given else None
    except ModelSpecError:
        raise UsageError(
            "eval", f"bad value for --model: {given['--model']} (use PROVIDER:NAME)"
        ) from None
    live = "--live" in flags
    if live and (model is None or max_tokens is None):
        raise UsageError("eval", "--live needs --model and --max-tokens")
    if "--record" in flags and not live:
        raise UsageError("eval", "--record needs --live")
    if not _is_limit(runs, MAX_EVAL_RUNS):
        raise UsageError("eval", number_reason("--runs", MAX_EVAL_RUNS))
    if max_tokens is not None and not _is_limit(max_tokens, MAX_EVAL_TOKENS):
        raise UsageError("eval", number_reason("--max-tokens", MAX_EVAL_TOKENS))
    return _EvalOptions(
        live,
        "--record" in flags,
        "--save" in flags,
        model,
        int(max_tokens) if max_tokens is not None else None,
        int(runs),
    )


def _eval(env: Env, options: Sequence[str]) -> int:
    parsed = _eval_options(options)
    root = env.cwd / "evals"
    try:
        cases = load_cases(root / "cases")
    except CaseError as error:
        env.err(str(error))
        return 2
    if not cases:
        env.err(f"no eval cases found in {escape_for_display(str(root / 'cases'))}")
        return 2
    spec = parsed.model or DEFAULT_MODEL
    mode = "live" if parsed.live else "offline"
    live = None
    if parsed.live:
        config = Config.model_validate({"model": str(spec)})
        found = find_key(config, secret_store(env, config))
        live = Live(env.transport, found[0] if found else None, parsed.record)
    results = asyncio.run(
        run_cases(
            cases,
            fixtures=root / "fixtures",
            spec=spec,
            runs=parsed.runs,
            live=live,
            max_tokens=parsed.max_tokens,
            warn=lambda line: env.err(f"warning: {escape_for_display(line)}"),
        )
    )
    try:
        previous = last_run(root / "results", spec, mode)
    except SavedRunError as error:
        env.err(escape_for_display(str(error)))
        return 2
    before = previous.results if previous is not None else None
    env.out(render(results, before))
    dropped = dropped_categories(results, before or ())
    if parsed.save:
        save_run(root / "results", spec, mode, SystemClock().now(), results)
    return exit_code(results, dropped)


def _is_limit(text: str, most: int = MAX_TASKS) -> bool:
    return text.isascii() and text.isdecimal() and len(text) <= 18 and 0 < int(text) <= most


def main() -> int:
    """Entry point for the `agentos` command."""
    env = Env(
        environ=os.environ,
        user_home=Path.home(),
        cwd=Path.cwd(),
        interactive=sys.stdin.isatty(),
        ask=input,
        ask_secret=getpass.getpass,
        read_stdin=sys.stdin.read,
        out=lambda text: print(text, flush=True),
        err=lambda text: print(text, file=sys.stderr),
        keychain=keyring,
        transport=HttpxTransport(MODEL_TIMEOUT_SECS),
        trash=send2trash,
        prompts=ScreenPrompts()
        if use_screen(os.environ, sys.stdin.isatty(), sys.stdout.isatty())
        else None,
    )
    try:
        return run_cli(sys.argv[1:], env)
    except KeyboardInterrupt:
        return INTERRUPTED
