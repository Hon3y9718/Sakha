"""Setup wizards: the registry, running one, and `agentos doctor`."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Sequence
from pathlib import Path

from agentos.cli.configcmd import price_problem
from agentos.cli.home import (
    CONFIG_NAME,
    DATABASE_NAME,
    prepare_home,
    read_config,
    resolve_home,
    set_default_model,
)
from agentos.cli.keys import TRIES, add_key, choose_provider
from agentos.cli.onboarding import colour_on, done_line
from agentos.cli.runtime import StartupError, find_key
from agentos.cli.startup import Env, load_config, open_home, secret_store, write_first_config
from agentos.cli.workspace import workspace_problem
from agentos.core.audit import Actor, AuditEvent, Outcome
from agentos.core.config import ConfigError, parse_config
from agentos.core.escape import escape_for_display
from agentos.core.ids import UserId
from agentos.core.jsonvalue import JsonObject
from agentos.core.models import DEFAULT_MODEL, SUGGESTED_MODELS, ModelSpec, Provider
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
from agentos.tools.folders import AllowedFolders
from agentos.tools.runner import RunnerError
from agentos.tools.shell import start_shell

CHECK = "--check"
SANDBOX_STEP = "sandbox check"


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


def _ask_provider(env: Env) -> Provider | None:
    """The first question: which provider; Enter takes the default and its suggested model."""
    default = DEFAULT_MODEL
    heading = f"Which provider will you use? Enter for {default.provider.value} ({default.model})."
    if env.prompts is not None:
        return env.prompts.provider(heading, list(Provider), default.provider)
    return choose_provider(
        env.ask,
        env.out,
        list(Provider),
        heading,
        "Which provider? (number or name, Enter for the default, q to quit): ",
        default.provider,
    )


def _use_provider(env: Env, home: Path, provider: Provider) -> None:
    """Writes the default config for the provider (or points an existing one at it)."""
    write_first_config(env, home, provider)
    spec = ModelSpec(provider, SUGGESTED_MODELS[provider][0])
    if load_config(home, env).model != spec:
        set_default_model(home, spec)


def _key_step(env: Env, redactor: Redactor, *, may_skip: bool) -> Step:
    """The key step; with `may_skip`, Enter instead of a key goes back to the provider question."""
    home = resolve_home(env.environ, env.user_home)

    def has_key() -> bool:
        config = load_config(home, env)
        try:
            find_key(config, secret_store(env, config))
        except StartupError:
            return False
        return True

    pressed_enter = False

    def ask_secret(prompt: str) -> str:
        nonlocal pressed_enter
        text = (env.prompts.secret if env.prompts else env.ask_secret)(prompt)
        pressed_enter = not text.strip()
        with contextlib.suppress(SecretError):  # add_key refuses the same text and asks again
            redactor.add(Secret(text))
        return text

    def save_key() -> None:
        for _ in range(TRIES):
            config = load_config(home, env)
            saved = add_key(
                secret_store(env, config),
                config.secrets,
                ask=env.ask,
                ask_secret=ask_secret,
                say=lambda text: env.out(redactor.redact(text)),
                interactive=env.interactive,
                provider=config.model.provider,
                model=config.model,
                may_skip=may_skip,
                colour=colour_on(env.environ, env.interactive),
            )
            if saved is not None:
                return
            provider = _ask_provider(env) if may_skip and pressed_enter else None
            if provider is None:
                break
            _use_provider(env, home, provider)
            if has_key():
                return
        raise StepError("no key was saved")

    return Step(
        "key",
        "The model you use needs an API key, which is kept in your keychain.",
        "add the key for the configured model",
        has_key,
        save_key,
        has_key,
        Risk.SAVES_SECRET,
        "save the key you type in your keychain",
    )


def _key_wizard(env: Env, redactor: Redactor) -> Wizard:
    return Wizard("key", "agentos keys", (_key_step(env, redactor, may_skip=False),))


def _provider_step(env: Env) -> Step:
    home = resolve_home(env.environ, env.user_home)
    fix = f'write model = "provider:model" in {home / CONFIG_NAME}'

    def do() -> None:
        if not env.interactive:
            raise StepError(fix)
        provider = _ask_provider(env)
        if provider is None:
            raise StepError(fix)
        _use_provider(env, home, provider)

    def done() -> bool:
        return read_config(home) is not None

    return Step(
        "provider",
        "AgentOS needs to know which provider to talk to.",
        fix,
        done,
        do,
        done,
    )


def _sandbox_step(env: Env) -> Step:
    home = resolve_home(env.environ, env.user_home)

    def problem() -> str | None:
        config = load_config(home, env)
        if not config.shell.enabled:
            return None
        folders = AllowedFolders([], env.user_home, home)
        try:
            asyncio.run(
                start_shell(
                    folders,
                    config.shell,
                    home=env.user_home,
                    agentos_home=home,
                    runner_command=env.runner_command,
                )
            )
        except RunnerError as error:
            return str(error)
        finally:
            folders.close()
        return None

    def do() -> None:
        reason = problem()
        if reason is not None:
            raise StepError(f"The shell sandbox does not work here: {reason}.")

    def done() -> bool:
        return problem() is None

    return Step(
        SANDBOX_STEP,
        "Shell commands run in a sandbox; this checks that it works on this machine.",
        "see docs/design/shell.md for what the sandbox needs",
        done,
        do,
        done,
    )


def setup_wizard(env: Env, redactor: Redactor | None = None) -> Wizard:
    """The first-run wizard: provider, key, then the sandbox check (reported, never asked)."""
    key = _key_step(env, redactor or Redactor([]), may_skip=True)
    return Wizard("setup", "agentos setup", (_provider_step(env), key, _sandbox_step(env)))


def run_setup(env: Env, options: Sequence[str], redactor: Redactor) -> int:
    """Runs the setup wizard (or only its checks with `--check`) and returns the exit code."""
    return run_wizard_command(setup_wizard(env, redactor), env, options, redactor)


def defaults_line(env: Env) -> str:
    """The last line of a setup: the model and the defaults in use, and what to type next."""
    model = load_config(resolve_home(env.environ, env.user_home), env).model
    return done_line(model, colour=colour_on(env.environ, env.interactive))


def registry(env: Env, redactor: Redactor | None = None) -> list[Wizard]:
    """Every wizard that exists, each able to say whether its work is done."""
    redactor = redactor or Redactor([])
    return [_home_wizard(env), _key_wizard(env, redactor), setup_wizard(env, redactor)]


class _EnvScreen:
    def __init__(self, env: Env) -> None:
        self._env = env

    def say(self, text: str) -> None:
        self._env.out(text)

    def confirm(self, question: str) -> bool:
        if not self._env.interactive:
            return False
        if self._env.prompts is not None:
            return self._env.prompts.confirm(question)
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


def doctor_lines(env: Env, skip: frozenset[str] = frozenset()) -> list[str]:
    """The problems found, as lines (none when all is well); `skip` names steps to leave out."""
    lines: list[str] = []
    reported = set(skip)
    if problem := workspace_problem(env.user_home, resolve_home(env.environ, env.user_home)):
        lines.append(f"problem: {problem}")
    try:
        for wizard in registry(env):
            for step in check_wizard(wizard).steps:
                if step.done or step.name in reported:
                    continue
                reported.add(step.name)
                lines.append(f"problem: {escape_for_display(step.name)}")
                lines.append(f"  fix: {escape_for_display(step.fix)}")
                if wizard.command:
                    lines.append(f"  or run: {escape_for_display(wizard.command)}")
    except ConfigError as error:
        return [f"problem: {escape_for_display(line)}" for line in str(error).splitlines()]
    lines.extend(_price_lines(env))
    return lines


def _price_lines(env: Env) -> list[str]:
    text = read_config(resolve_home(env.environ, env.user_home))
    try:
        problem = price_problem(parse_config(text)) if text is not None else None
    except ConfigError:
        return []  # `agentos config validate` reports a broken file
    return [] if problem is None else [f"problem: {escape_for_display(problem)}"]


def doctor(env: Env) -> int:
    """Checks every wizard's steps and says which command fixes each problem. Changes nothing."""
    lines = doctor_lines(env)
    for line in lines or ["no problems found"]:
        env.out(line)
    return 1 if lines else 0
