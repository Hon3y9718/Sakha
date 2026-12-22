"""The `agentos` command: parses the arguments and runs the plain commands."""

from __future__ import annotations

import asyncio
import getpass
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import keyring
from send2trash import send2trash

from agentos.cli.chat import run_chat
from agentos.cli.format import audit_lines, task_lines
from agentos.cli.home import (
    DATABASE_NAME,
    HomeError,
    read_config,
)
from agentos.cli.keys import add_key
from agentos.cli.runtime import StartupError, build_runtime
from agentos.cli.setup import SetupAborted
from agentos.cli.startup import Env, Startup, open_home, secret_store, start_up
from agentos.core.approval import ApprovalAnswer, ApprovalDecision, ApprovalRequest, UserChannel
from agentos.core.audit import AuditError
from agentos.core.config import ConfigError, parse_config
from agentos.core.escape import escape_for_display
from agentos.core.ids import TaskId, TaskIdError, UserId
from agentos.core.secrets import Redactor
from agentos.core.task import Failed, Succeeded, Task, TaskError, TaskStatus, TaskStoreError
from agentos.models.http import HttpxTransport
from agentos.store.audit import SqliteAuditLog
from agentos.store.tasks import SqliteTaskStore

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


async def _work(env: Env, started: Startup, text: str) -> tuple[Task, TaskStatus]:
    runtime = await build_runtime(
        started.config,
        home=started.home,
        user_home=env.user_home,
        key=started.key,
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


def run_cli(argv: Sequence[str], env: Env) -> int:
    """Runs one command and returns the exit code."""
    try:
        match list(argv):
            case ["help" | "--help" | "-h"]:
                env.out(USAGE)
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
