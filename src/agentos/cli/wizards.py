"""Setup wizards: the registry, running one, and `agentos doctor`."""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Sequence

from agentos.cli.home import DATABASE_NAME, prepare_home, resolve_home
from agentos.cli.keys import add_key
from agentos.cli.runtime import StartupError, find_key
from agentos.cli.startup import Env, load_config, open_home, secret_store
from agentos.core.audit import Actor, AuditEvent, Outcome
from agentos.core.escape import escape_for_display
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.secrets import Redactor, Secret, SecretError
from agentos.core.time import SystemClock
from agentos.core.wizard import (
    Recorder,
    Risk,
    Step,
    StepError,
    Wizard,
    WizardStatus,
    check_wizard,
    run_wizard,
)
from agentos.store.audit import SqliteAuditLog

CHECK = "--check"


def _home_is_private(env: Env) -> bool:
    home = resolve_home(env.environ, env.user_home)
    # Nothing to protect until the folder exists; with it there, this creates nothing.
    return not home.exists() or not prepare_home(home)


def _home_wizard(env: Env) -> Wizard:
    home = resolve_home(env.environ, env.user_home)
    fix = f"run chmod 700 on {home} and chmod 600 on the files in it"

    def do() -> None:
        raise StepError(fix)

    step = Step(
        "private folder",
        "The AgentOS folder holds your records, so only you should be able to read it.",
        fix,
        lambda: _home_is_private(env),
        do,
        lambda: _home_is_private(env),
    )
    return Wizard("home", None, (step,))


def _key_wizard(env: Env, redactor: Redactor) -> Wizard:
    home = resolve_home(env.environ, env.user_home)

    def has_key() -> bool:
        config = load_config(home)
        try:
            find_key(config, secret_store(env, config))
        except StartupError:
            return False
        return True

    def ask_secret(prompt: str) -> str:
        text = env.ask_secret(prompt)
        with contextlib.suppress(SecretError):  # add_key refuses the same text and asks again
            redactor.add(Secret(text))
        return text

    def save_key() -> None:
        config = load_config(home)
        saved = add_key(
            secret_store(env, config),
            config.secrets,
            ask=env.ask,
            ask_secret=ask_secret,
            say=lambda text: env.out(redactor.redact(text)),
            interactive=env.interactive,
            provider=config.model.provider,
        )
        if saved is None:
            raise StepError("no key was saved")

    step = Step(
        "key",
        "The model you use needs an API key, which is kept in your keychain.",
        "add the key for the configured model",
        has_key,
        save_key,
        has_key,
        Risk.SAVES_SECRET,
        "save the key you type in your keychain",
    )
    return Wizard("key", "agentos keys", (step,))


def registry(env: Env, redactor: Redactor | None = None) -> list[Wizard]:
    """Every wizard that exists, each able to say whether its work is done."""
    return [_home_wizard(env), _key_wizard(env, redactor or Redactor([]))]


class _EnvScreen:
    def __init__(self, env: Env) -> None:
        self._env = env

    def say(self, text: str) -> None:
        self._env.out(text)

    def confirm(self, question: str) -> bool:
        if not self._env.interactive:
            return False
        return self._env.ask(f"{question} [y/N]: ").strip().lower() in ("y", "yes")


def _recorder(log: SqliteAuditLog, user: UserId) -> Recorder:
    clock = SystemClock()

    def record(kind: str, outcome: Outcome, detail: JsonObject) -> None:
        log.append(
            AuditEvent(
                id=uuid.uuid7(),
                at=clock.now(),
                user=user,
                task=None,
                actor=Actor("user", "cli"),
                kind=kind,
                outcome=outcome,
                detail=detail,
            )
        )

    return record


def run_wizard_command(
    wizard: Wizard, env: Env, options: Sequence[str], redactor: Redactor | None = None
) -> int:
    """Runs one wizard (or only its checks with `--check`) and returns the exit code.

    A step that saves a secret, contacts a new host, installs or changes settings always asks.
    """
    if any(option != CHECK for option in options):
        env.err(f"usage: {wizard.command or wizard.name} [{CHECK}]")
        return 2
    if CHECK in options:
        report = check_wizard(wizard)
        for line in report.lines():
            env.out(line)
        return 0 if report.ok else 1
    log = SqliteAuditLog(open_home(env) / DATABASE_NAME, Redactor([]))
    try:
        result = run_wizard(
            wizard, _EnvScreen(env), redactor or Redactor([]), _recorder(log, UserId.local())
        )
    finally:
        log.close()
    return 0 if result.status is WizardStatus.DONE else 1


def doctor(env: Env) -> int:
    """Checks every wizard's steps and says which command fixes each problem. Changes nothing."""
    problems = 0
    for wizard in registry(env):
        for step in check_wizard(wizard).steps:
            if step.done:
                continue
            problems += 1
            env.out(f"problem: {escape_for_display(step.name)}")
            env.out(f"  fix: {escape_for_display(step.fix)}")
            if wizard.command:
                env.out(f"  or run: {escape_for_display(wizard.command)}")
    if problems == 0:
        env.out("no problems found")
    return 1 if problems else 0
