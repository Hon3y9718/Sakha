"""The `agentos` command: parses the arguments and runs the plain commands."""

from __future__ import annotations

import asyncio
import getpass
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import keyring
from send2trash import send2trash

from agentos.cli.format import audit_lines, task_lines
from agentos.cli.home import (
    CONFIG_NAME,
    DATABASE_NAME,
    HomeError,
    prepare_home,
    read_config,
    resolve_home,
    write_config,
)
from agentos.cli.keys import add_key
from agentos.cli.runtime import StartupError, build_runtime, find_key, key_name
from agentos.cli.secrets import Keychain, LayeredSecretStore, dotenv_path_for
from agentos.cli.setup import SetupAborted, example_config, run_setup
from agentos.core.approval import ApprovalAnswer, ApprovalDecision, ApprovalRequest, UserChannel
from agentos.core.audit import AuditError
from agentos.core.config import Config, ConfigError, parse_config
from agentos.core.escape import escape_for_display
from agentos.core.ids import TaskId, TaskIdError, UserId
from agentos.core.secrets import Redactor, Secret
from agentos.core.task import Failed, Succeeded, Task, TaskError, TaskStatus, TaskStoreError
from agentos.models.http import HttpTransport, HttpxTransport
from agentos.store.audit import SqliteAuditLog
from agentos.store.tasks import SqliteTaskStore
from agentos.tools.writes import Trash

DEFAULT_TASKS = 20
MAX_TASKS = 1000
INTERRUPTED = 130
MODEL_TIMEOUT_SECS = 60.0

USAGE = """usage: agentos                    open the chat
       agentos run TEXT           do one task and print the reply (TEXT - reads standard input)
       agentos tasks [--limit N]  list the most recent tasks
       agentos audit TASK_ID      show what happened in one task
       agentos keys               add an API key
       agentos help               show this text"""


@dataclass(frozen=True, slots=True)
class Env:
    """Everything the command touches outside itself, so tests can stand in for it."""

    environ: Mapping[str, str]
    user_home: Path
    cwd: Path
    interactive: bool
    ask: Callable[[str], str]
    ask_secret: Callable[[str], str]
    read_stdin: Callable[[], str]
    out: Callable[[str], None]
    err: Callable[[str], None]
    keychain: Keychain
    transport: HttpTransport
    trash: Trash
    runner_command: Sequence[str] | None = None


class NoApprover:
    """Answers every request with no, because `agentos run` has nobody to ask."""

    channel = UserChannel.CLI

    async def request(self, request: ApprovalRequest) -> ApprovalDecision:
        """Refuses."""
        return ApprovalDecision(ApprovalAnswer.NO_APPROVER, request.user, self.channel)


def _home(env: Env) -> Path:
    home = resolve_home(env.environ, env.user_home)
    for warning in prepare_home(home):
        env.err(warning)
    return home


def _config(env: Env, home: Path) -> Config:
    text = read_config(home)
    if text is None:
        if not env.interactive:
            raise StartupError(
                f"there is no {home / CONFIG_NAME}. Create it, for example:\n{example_config()}"
            )
        env.err("No config yet, so a few questions first.")
        text = run_setup(ask=env.ask, say=env.err, user_home=env.user_home)
        write_config(home, text)
        env.err(f"Saved {home / CONFIG_NAME}.")
    return parse_config(text)


def _store(env: Env, config: Config | None) -> LayeredSecretStore:
    dotenv = dotenv_path_for(config.mode, env.cwd) if config else None
    return LayeredSecretStore(
        environ=env.environ, dotenv=dotenv, keychain=env.keychain, warn=env.err
    )


def _key(env: Env, config: Config) -> Secret | None:
    store = _store(env, config)
    try:
        found = find_key(config, store)
    except StartupError:
        if not env.interactive:
            raise
        add_key(
            store,
            config.secrets,
            ask=env.ask,
            ask_secret=env.ask_secret,
            say=env.err,
            interactive=True,
            provider=config.model.provider,
        )
        found = find_key(config, store)
    if found is not None:
        env.err(f"using {key_name(config)} from {found[1]}")
    return found[0] if found else None


def _tasks(env: Env, limit: int) -> int:
    store = SqliteTaskStore(_home(env) / DATABASE_NAME, Redactor([]))
    try:
        for line in task_lines(store.recent(UserId.local(), limit)):
            env.out(line)
    finally:
        store.close()
    return 0


def _audit(env: Env, text: str) -> int:
    log = SqliteAuditLog(_home(env) / DATABASE_NAME, Redactor([]))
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


def _keys(env: Env) -> int:
    home = _home(env)
    text = read_config(home)
    names = parse_config(text).secrets if text is not None else {}
    saved = add_key(
        _store(env, None),
        names,
        ask=env.ask,
        ask_secret=env.ask_secret,
        say=env.out,
        interactive=env.interactive,
    )
    return 0 if saved else 1


async def _work(
    env: Env, config: Config, home: Path, key: Secret | None, text: str
) -> tuple[Task, TaskStatus]:
    runtime = await build_runtime(
        config,
        home=home,
        user_home=env.user_home,
        key=key,
        transport=env.transport,
        trash=env.trash,
        runner_command=env.runner_command,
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
    home = _home(env)
    config = _config(env, home)
    key = _key(env, config)
    task, status = asyncio.run(_work(env, config, home, key, text))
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


def run_cli(argv: Sequence[str], env: Env) -> int:
    """Runs one command and returns the exit code."""
    try:
        match list(argv):
            case ["help" | "--help" | "-h"]:
                env.out(USAGE)
                return 0
            case ["run", text]:
                return _run(env, text)
            case ["tasks"]:
                return _tasks(env, DEFAULT_TASKS)
            case ["tasks", "--limit", number] if _is_limit(number):
                return _tasks(env, int(number))
            case ["audit", task_id]:
                return _audit(env, task_id)
            case ["keys"]:
                return _keys(env)
            case _:
                env.err(USAGE)
                return 2
    except (StartupError, HomeError, ConfigError, SetupAborted) as error:
        env.err(str(error))
        return 2
    except TaskError as error:
        env.err(f"cannot run that: {error}")
        return 2
    except (TaskStoreError, AuditError) as error:
        env.err(f"the records could not be used: {error}")
        return 1


def _is_limit(text: str) -> bool:
    return text.isascii() and text.isdecimal() and 0 < int(text) <= MAX_TASKS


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
