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
from agentos.cli.configcmd import config_path, config_set, config_show, config_validate
from agentos.cli.debugexport import debug_export
from agentos.cli.devices import devices_add, devices_list, devices_revoke, monitor
from agentos.cli.foldergrants import FolderCommand
from agentos.cli.format import audit_lines, log_lines, task_lines
from agentos.cli.home import (
    DATABASE_NAME,
    HomeError,
    read_config,
)
from agentos.cli.keys import add_key
from agentos.cli.logs import LEVEL_NAMES
from agentos.cli.orders import run_orders
from agentos.cli.remote import remote_add, remote_approvals, remote_run
from agentos.cli.runtime import StartupError, build_runtime, find_key
from agentos.cli.serve import serve
from agentos.cli.startup import Env, Startup, load_config, open_home, secret_store, start_up
from agentos.cli.usage import CLI_COMMANDS, USAGE, command_usage, suggestion
from agentos.cli.wizards import doctor, doctor_lines, run_wizard_command, setup_wizard
from agentos.core.approval import ApprovalAnswer, ApprovalDecision, ApprovalRequest, UserChannel
from agentos.core.audit import AuditError
from agentos.core.config import Config, ConfigError, parse_config
from agentos.core.devices import DeviceKind, DeviceNameError, DeviceStoreError
from agentos.core.escape import escape_for_display
from agentos.core.ids import TaskId, TaskIdError, UserId
from agentos.core.models import DEFAULT_MODEL, ModelSpec, ModelSpecError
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


def _log_options(options: Sequence[str]) -> tuple[TaskId | None, str | None, int] | None:
    """`--task`, `--level` and `--limit`, each at most once; None if anything is wrong."""
    if len(options) % 2:
        return None
    given: dict[str, str] = {}
    for name, value in zip(options[::2], options[1::2], strict=True):
        if name in given or name not in ("--task", "--level", "--limit"):
            return None
        given[name] = value
    level = given.get("--level")
    limit = given.get("--limit", str(DEFAULT_LOGS))
    if (level is not None and level.lower() not in LEVEL_NAMES) or not _is_limit(limit):
        return None
    try:
        task = TaskId.parse(given["--task"]) if "--task" in given else None
    except TaskIdError:
        return None
    return task, level, int(limit)


def _logs(env: Env, options: Sequence[str]) -> int:
    parsed = _log_options(options)
    if parsed is None:
        env.err(USAGE)
        return 2
    task, level, limit = parsed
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
    return 0 if saved else 1


def _folders(env: Env, words: Sequence[str]) -> int:
    home = open_home(env)
    config = load_config(home)
    log = SqliteAuditLog(home / DATABASE_NAME, Redactor([]))
    try:
        store = GrantStore(
            home, user_home=env.user_home, user=UserId.local(), clock=SystemClock(), audit=log
        )
        command = FolderCommand(
            store,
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


def run_cli(argv: Sequence[str], env: Env) -> int:
    """Runs one command and returns the exit code."""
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
            case ["setup", *options]:
                redactor = Redactor([])
                return run_wizard_command(setup_wizard(env, redactor), env, options, redactor)
            case ["doctor"]:
                return doctor(env)
            case ["config", "show"]:
                return config_show(env)
            case ["config", "path"]:
                return config_path(env)
            case ["config", "validate"]:
                return config_validate(env)
            case ["config", "set", *words]:
                return config_set(env, words, USAGE)
            case ["serve"]:
                return serve(env, os.geteuid())
            case ["devices", "add", name, "--kind", ("device" | "client") as kind]:
                return devices_add(env, name, DeviceKind(kind))
            case ["devices", "list"]:
                return devices_list(env)
            case ["devices", "revoke", name]:
                return devices_revoke(env, name)
            case ["monitor"]:
                return monitor(env)
            case ["orders", *words]:
                return run_orders(env, words)
            case ["debug", "export", *options]:
                return debug_export(env, options, USAGE)
            case ["eval", *options]:
                return _eval(env, options)
            case ["remote", "add", url]:
                return asyncio.run(remote_add(env, url))
            case ["remote", "run", text]:
                return asyncio.run(remote_run(env, text))
            case ["remote", "approvals"]:
                return asyncio.run(remote_approvals(env))
            case _:
                env.err(USAGE)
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


def _eval_options(options: Sequence[str]) -> _EvalOptions | None:
    """The `eval` options, each at most once; None if anything is wrong."""
    flags = {name for name in options if name in ("--live", "--record", "--save")}
    rest = [o for o in options if o not in flags]
    if len(flags) != sum(o in flags for o in options) or len(rest) % 2:
        return None
    given: dict[str, str] = {}
    for name, value in zip(rest[::2], rest[1::2], strict=True):
        if name in given or name not in ("--model", "--max-tokens", "--runs"):
            return None
        given[name] = value
    runs, max_tokens = given.get("--runs", str(DEFAULT_EVAL_RUNS)), given.get("--max-tokens")
    try:
        model = ModelSpec.parse(given["--model"]) if "--model" in given else None
    except ModelSpecError:
        return None
    live = "--live" in flags
    if (
        (live and (model is None or max_tokens is None))
        or ("--record" in flags and not live)
        or not _is_limit(runs, MAX_EVAL_RUNS)
        or (max_tokens is not None and not _is_limit(max_tokens, MAX_EVAL_TOKENS))
    ):
        return None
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
    if parsed is None:
        env.err(USAGE)
        return 2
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
        out=print,
        err=lambda text: print(text, file=sys.stderr),
        keychain=keyring,
        transport=HttpxTransport(MODEL_TIMEOUT_SECS),
        trash=send2trash,
    )
    try:
        return run_cli(sys.argv[1:], env)
    except KeyboardInterrupt:
        return INTERRUPTED
